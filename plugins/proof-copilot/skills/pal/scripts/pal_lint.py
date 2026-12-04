#!/usr/bin/env python3
r"""Lint PAL annotations and hand-written F*/Pulse modules for mistakes that cost proof runs.

What it does
  Reads C sources/headers and F*/Pulse modules and reports, in milliseconds, mistakes that would
  otherwise surface only after a PAL translation and an F* run (often minutes each). Every rule
  comes from a failure that agents repeatedly hit while verifying real C code; the rules are
  purely textual, so the lint needs no toolchain and changes no files.

Rules for C (.c, .h). Comments and string literals are ignored. Rules PAL002-PAL004 look only
inside Pulse text (_ghost_stmt, _inline_pulse, _include_pulse) and skip antiquotations such as
$(e), $&(x), $type(T), $witness(..), which hold C rather than Pulse:
  PAL001 error    A line ends with `/\`. The C preprocessor joins backslash-newline, so the
                  conjunction becomes `/` (division) and F* reports a type error far away.
  PAL002 error    `assert (` in ghost text. C's assert macro expands it (`__pal_c_assert`), or
                  `with x. assert (P);` fails to parse. Use `assert pure (P)` or `assert P`.
  PAL003 warning  `true`, `false` or `bool` in Pulse text; <stdbool.h> may turn them into 1, 0
                  and _Bool. Pass C booleans as `$((_Bool)true)` or use a named constant.
  PAL004 warning  A C type name (uint64_t, size_t, _Bool) in Pulse text. Use the F* type or
                  $type(T).

Rules for F*/Pulse (.fst, .fsti). Comments are ignored:
  PAL010 error    Removed syntax: `introduce/eliminate ... with h. e` (hypothesis names are no
                  longer bound) and `eliminate exists ... returns`.
  PAL011 error    A .fst defines names in a different order than its .fsti declares them
                  (F* Error 233 "Expected the definition of X to precede Y").
  PAL012 error    A .fst uses a `module X = ...` abbreviation that only its .fsti declares;
                  abbreviations are not inherited by the implementation.

Usage
  pal_lint.py [PATH ...]          lint the given files; directories are searched recursively
                                  (paths containing /build/ are skipped)
  pal_lint.py --git [REF]         lint files changed since REF (default HEAD) plus untracked files
  pal_lint.py --errors-only ...   suppress warnings

Output and exit status
  One line per finding, `path:line: LEVEL CODE message`, and a count on stderr.
  Exit status 1 if any error was found, 0 otherwise (warnings never fail).
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import re
import subprocess
import sys

C_SUFFIXES = {".c", ".h"}
FSTAR_SUFFIXES = {".fst", ".fsti"}
PULSE_SPANS = ("_ghost_stmt", "_inline_pulse", "_include_pulse")
ANTIQUOTE = re.compile(r"\$(?:[A-Za-z_][\w-]*)?&?\(")
ASSERT_PAREN = re.compile(r"(?<![\w$.])assert\s*\(")
C_TYPE = re.compile(r"\b(?:u?int(?:8|16|32|64)_t|size_t|_Bool)\b")
REMOVED = [
    (re.compile(r"\beliminate\s+exists\b[^;]*?\breturns\b", re.S),
     "'eliminate exists ... returns' was removed; write 'eliminate exists x. P with e'"),
    (re.compile(r"\b(?:introduce|eliminate)\b[^;{}]*?\bwith\s+[A-Za-z_]\w*\s*\.(?=\s)", re.S),
     "'introduce'/'eliminate' no longer bind hypothesis names; write 'with e' instead of 'with h. e'"),
]
FSTI_DECL = re.compile(
    r"^(?:\[@@[^\]]*\]\s*)*(?:val|(?:(?:inline_for_extraction|noextract|unfold)\s+)*"
    r"(?:ghost\s+|atomic\s+|unobservable\s+)?fn)\s+([A-Za-z_][\w']*)", re.M)
FST_DEF = re.compile(
    r"^(?:\[@@[^\]]*\]\s*)*(?:(?:inline_for_extraction|noextract|unfold|irreducible|private|opaque_to_smt|"
    r"\[@@@?[^\]]*\])\s+)*(?:let(?:\s+rec)?|(?:ghost\s+|atomic\s+|unobservable\s+)?fn)\s+([A-Za-z_][\w']*)", re.M)
ABBREV = re.compile(r"^module\s+([A-Z]\w*)\s*=\s*([\w.]+)", re.M)


@dataclass
class Finding:
    """One lint result: location, level (error/warning), rule code and explanation."""

    path: Path
    line: int
    level: str
    code: str
    message: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.level} {self.code} {self.message}"


def line_of(text: str, offset: int) -> int:
    """1-based line number of a character offset."""
    return text.count("\n", 0, offset) + 1


def strip_comments_c(text: str) -> str:
    """Blank out C comments and string literals, preserving offsets."""
    def blank(match):
        return re.sub(r"[^\n]", " ", match.group(0))
    return re.sub(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"', blank, text, flags=re.S)


def strip_comments_fstar(text: str) -> str:
    """Blank out F* comments ((* *) and //), preserving offsets."""
    def blank(match):
        return re.sub(r"[^\n]", " ", match.group(0))
    text = re.sub(r"\(\*.*?\*\)", blank, text, flags=re.S)
    return re.sub(r"//[^\n]*", blank, text)


def balanced(text: str, start: int) -> int:
    """Index just after the parenthesis that closes the one at text[start]."""
    depth = 0
    for index in range(start, len(text)):
        if text[index] == "(":
            depth += 1
        elif text[index] == ")":
            depth -= 1
            if depth == 0:
                return index + 1
    return len(text)


def pulse_spans(code: str):
    """Yield (macro, start, end) for the argument text of each _ghost_stmt/_inline_pulse/_include_pulse."""
    for match in re.finditer(r"\b(" + "|".join(PULSE_SPANS) + r")\s*\(", code):
        open_paren = match.end() - 1
        yield match.group(1), open_paren + 1, balanced(code, open_paren) - 1


def without_antiquotes(span: str) -> str:
    """Blank out $(..), $&(..), $type(..), $field(..), $witness(..) and similar: they hold C, not Pulse."""
    out, index = list(span), 0
    while True:
        match = ANTIQUOTE.search(span, index)
        if not match:
            return "".join(out)
        end = balanced(span, match.end() - 1)
        for position in range(match.start(), end):
            if out[position] != "\n":
                out[position] = " "
        index = end


def lint_c(path: Path, text: str) -> list[Finding]:
    """Apply rules PAL001-PAL004 to a C source or header."""
    findings = []
    code = strip_comments_c(text)
    for number, line in enumerate(code.splitlines(), 1):
        if line.rstrip().endswith("/\\"):
            findings.append(Finding(path, number, "error", "PAL001",
                                    "line ends with '/\\': the C preprocessor splices backslash-newline, so the "
                                    "conjunction becomes '/' (division). Put '/\\' at the start of the next line"))
    for kind, start, end in pulse_spans(code):
        span = without_antiquotes(code[start:end])
        for match in ASSERT_PAREN.finditer(span):
            findings.append(Finding(path, line_of(code, start + match.start()), "error", "PAL002",
                                    f"'assert (' in {kind}: C's assert macro expands it (__pal_c_assert) or the "
                                    "parser rejects it. Write 'assert pure (P)' for a pure fact or "
                                    "'assert P' (no outer parentheses) for an slprop"))
        for match in re.finditer(r"\b(true|false|bool)\b", span):
            findings.append(Finding(path, line_of(code, start + match.start()), "warning", "PAL003",
                                    f"'{match.group(1)}' in {kind} text may be rewritten by <stdbool.h> "
                                    "(true->1, false->0, bool->_Bool) before PAL sees it; prefer a named "
                                    "constant/alias from a vocabulary module"))
        for match in C_TYPE.finditer(span):
            findings.append(Finding(path, line_of(code, start + match.start()), "warning", "PAL004",
                                    f"C type name '{match.group(0)}' in {kind} text; use the F* type "
                                    "(UInt64.t, SizeT.t, ...) or $type(T)"))
    return findings


def ordered_names(pattern: re.Pattern, text: str) -> list[tuple[str, int]]:
    """First occurrence of each name matched by `pattern`, in file order."""
    seen, result = set(), []
    for match in pattern.finditer(text):
        if match.group(1) not in seen:
            seen.add(match.group(1))
            result.append((match.group(1), match.start()))
    return result


def lint_fstar(path: Path, text: str) -> list[Finding]:
    """Apply PAL010 to an F* module, and PAL011/PAL012 when a .fst has a sibling .fsti."""
    findings = []
    code = strip_comments_fstar(text)
    for pattern, message in REMOVED:
        for match in pattern.finditer(code):
            findings.append(Finding(path, line_of(code, match.start()), "error", "PAL010", message))
    if path.suffix == ".fst":
        interface = path.with_suffix(".fsti")
        if interface.is_file():
            findings.extend(lint_pair(path, code, interface))
    return findings


def lint_pair(path: Path, code: str, interface: Path) -> list[Finding]:
    """Compare a .fst with its .fsti: definition order (PAL011) and abbreviations (PAL012)."""
    findings = []
    icode = strip_comments_fstar(interface.read_text(errors="replace"))
    declared = [name for name, _ in ordered_names(FSTI_DECL, icode)]
    defined = dict(ordered_names(FST_DEF, code))
    order = [(name, defined[name]) for name in declared if name in defined]
    for (first, first_at), (second, second_at) in zip(order, order[1:]):
        if second_at < first_at:
            findings.append(Finding(path, line_of(code, second_at), "error", "PAL011",
                                    f"'{second}' is defined before '{first}', but {interface.name} declares "
                                    f"'{first}' first; F* requires .fst definitions in .fsti order (Error 233)"))
            break
    local = {name for name, _ in ABBREV.findall(code)}
    for name, target in ABBREV.findall(icode):
        if name not in local:
            use = re.search(rf"(?<![\w.]){re.escape(name)}\.[A-Za-z_]", code)
            if use:
                findings.append(Finding(path, line_of(code, use.start()), "error", "PAL012",
                                        f"module abbreviation '{name}' ({target}) is declared only in "
                                        f"{interface.name}; repeat 'module {name} = {target}' in the .fst"))
    return findings


def lint(path: Path) -> list[Finding]:
    """Lint one file according to its suffix; other suffixes are ignored."""
    try:
        text = path.read_text(errors="replace")
    except OSError as error:
        return [Finding(path, 0, "error", "PAL000", f"cannot read: {error}")]
    if path.suffix in C_SUFFIXES:
        return lint_c(path, text)
    if path.suffix in FSTAR_SUFFIXES:
        return lint_fstar(path, text)
    return []


def changed_files(ref: str) -> list[Path]:
    """C and F* files changed since `ref` in the current git repository, plus untracked ones."""
    def git(*args):
        return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.split("\0")
    root = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                               check=True).stdout.strip())
    names = set(git("diff", "--name-only", "-z", ref)) | set(git("ls-files", "--others", "--exclude-standard", "-z"))
    return sorted(root / name for name in names if name and Path(name).suffix in C_SUFFIXES | FSTAR_SUFFIXES
                  and (root / name).is_file())


def expand(paths: list[str]) -> list[Path]:
    """Files from the command line; directories are searched recursively, skipping build output."""
    result = []
    for item in paths:
        path = Path(item)
        if path.is_dir():
            result.extend(sorted(p for p in path.rglob("*") if p.suffix in C_SUFFIXES | FSTAR_SUFFIXES
                                 and "/build/" not in str(p)))
        else:
            result.append(path)
    return result


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point; returns the exit status."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("paths", nargs="*")
    parser.add_argument("--git", nargs="?", const="HEAD", metavar="REF", help="lint files changed since REF")
    parser.add_argument("--errors-only", action="store_true", help="suppress warnings")
    args = parser.parse_args(argv)
    files = changed_files(args.git) if args.git else expand(args.paths)
    if not files:
        print("pal_lint: no .c/.h/.fst/.fsti files to check", file=sys.stderr)
        return 0
    findings = [finding for path in files for finding in lint(path)
                if not (args.errors_only and finding.level == "warning")]
    for finding in findings:
        print(finding)
    errors = sum(finding.level == "error" for finding in findings)
    print(f"pal_lint: {len(files)} file(s), {errors} error(s), {len(findings) - errors} warning(s)", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
