#!/usr/bin/env python3
"""Lint PAL annotations and hand-written F*/Pulse modules for mistakes that cost proof runs.

Usage:
  pal_lint.py [PATH ...]          lint the given .c/.h/.fst/.fsti files (or directories)
  pal_lint.py --git [REF]         lint files changed since REF (default HEAD) plus untracked ones

Each finding is `path:line: LEVEL CODE message`. Exit status 1 if any error was found.
Runs in well under a second per file; use it before running PAL/F*.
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
    path: Path
    line: int
    level: str
    code: str
    message: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.level} {self.code} {self.message}"


def line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def strip_comments_c(text: str) -> str:
    """Blank out C comments and string literals, preserving offsets."""
    def blank(match):
        return re.sub(r"[^\n]", " ", match.group(0))
    return re.sub(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"', blank, text, flags=re.S)


def strip_comments_fstar(text: str) -> str:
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
    seen, result = set(), []
    for match in pattern.finditer(text):
        if match.group(1) not in seen:
            seen.add(match.group(1))
            result.append((match.group(1), match.start()))
    return result


def lint_fstar(path: Path, text: str) -> list[Finding]:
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
    def git(*args):
        return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.split("\0")
    root = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                               check=True).stdout.strip())
    names = set(git("diff", "--name-only", "-z", ref)) | set(git("ls-files", "--others", "--exclude-standard", "-z"))
    return sorted(root / name for name in names if name and Path(name).suffix in C_SUFFIXES | FSTAR_SUFFIXES
                  and (root / name).is_file())


def expand(paths: list[str]) -> list[Path]:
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
