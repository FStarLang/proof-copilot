#!/usr/bin/env python3
"""Summarize PAL / F* output so an agent reads a page, not a log.

What it does
  Verification logs are long (hundreds of KB) and agents spent much of their budget reading and
  re-grepping them. This script reads a log (or stdin) and prints a short report:
  1. a status line: OK (modules verified, none failing), FAILED, or NO RESULT;
  2. the verified modules, when there are only a few;
  3. notable signals found anywhere in the log: Z3 missing, PAL translation summary, module
     timeouts, plus any project signals from --config;
  4. for each failing module: the error count and codes, and the first F* error block (trimmed),
     with the resource or predicate the prover could not establish ("cannot establish: X",
     taken from Pulse's "Cannot prove:" goal);
  5. hints: each failing error is matched against a table of known error patterns (first match
     wins, specific patterns first), and the most common hints are printed with the section of
     the `pal` skill that explains the fix.
  A module counts as failing if it has an error block or a make "..._cache/M.checked] Error"
  line and no later "Verified M" line.

Usage
  <check command> 2>&1 | pal_summarize.py -          summarize live output
  pal_summarize.py build/run.log [--module NAME]     only modules whose name starts with NAME
  pal_summarize.py LOG --all-errors                  every error block, not just the first per module
  pal_summarize.py LOG --context-lines N             lines kept per error block (default 14)
  pal_summarize.py LOG --config project.json         add project signals and hints:
      {"signals": [["label", "regex"]], "hints": [["regex", "hint", "section"]]}
      project hints are tried before the built-in ones.

Exit status
  1 if any module failed, 0 otherwise. Keep the full log on disk and open it only for the one
  error block you are working on.
"""

from __future__ import annotations

import argparse
from collections import Counter, OrderedDict
import json
from pathlib import Path
import re
import sys

ERROR = re.compile(r"^\* (Error|Warning) (\d+) at ([^\s(]+?)\((\d+),(\d+)-(\d+),(\d+)\):[ \t]*\n((?:[ \t]+\S.*(?:\n|$)){0,60})", re.M)
VERIFIED = re.compile(r"^Verified (\S+\.fsti?)(?: \((\d+)s\))?", re.M)
MAKE_FAIL = re.compile(r"_cache/([^\s/\]]+?\.fsti?)\.checked\] Error \d+")
DEMAND = re.compile(r"Cannot prove(?: any of)?:\s*\n?\s*\(?\s*([A-Za-z_][\w.']*)")
SIGNALS = [
    ("Z3 missing", re.compile(r"Z3 solver not found.*")),
    ("translation", re.compile(r"PAL translated .*|PAL error.*|translation failed.*", re.I)),
    ("module timeout", re.compile(r".*(?:killed after|timed out after) \d+ ?s.*", re.I)),
]
SUMMARY_LABELS = {"translation", "timing"}  # show only the last occurrence
# (pattern on error text, hint, skill section); first match wins, so specific patterns come first
HINTS = [
    (r"Z3 solver not found|refl_typing_guard", "if the failing goal is trivially true, check Z3 first: run pal_preflight.py", "§1 rule 1, preflight"),
    (r"no longer bind names|no longer takes a 'returns'", "removed F* syntax: write 'with e' / 'eliminate exists x. P with e'", "§8 Syntax notes"),
    (r"__pal_c_assert", "'assert (' in C annotation text: use 'assert pure (P)' or 'assert P'", "§6 C annotation text"),
    (r"Expected the definition of .* to precede|Error 233|declared further down the interface", ".fst definitions must follow .fsti order (run pal_lint.py)", "§7 Vocabulary modules"),
    (r"Identifier not found: (?:\w+_pts_to\w*|ptr_\w+|slice|len|forall\+)|Module name \w+ could not be resolved|Namespace .* cannot be found",
     "missing open / module abbreviation (abbreviations in the .fsti are not visible in the .fst)", "§7 Vocabulary modules"),
    (r"Identifier not found: (?:_Bool|u?int\d+_t|size_t)|got expression [01] of type Prims\.int", "C tokens in Pulse text: use $((_Bool)true), F* types or $type(T)", "§6 C annotation text"),
    (r"Expected expression of type Prims\.int got .* of type (?:Prims\.)?(?:prop|bool)|has type bool", "a line-final '/\\' in C became '/': run pal_lint.py", "§6 C annotation text"),
    (r"Leftover resources", "a resource is not consumed: missing post clause, release/forget, or a duplicate under another name", "§9.5 Field accesses and ownership"),
    (r"could not prove equality of[\s\S]*(?:\*\*|\bemp\b)", "slprop arguments compared up to syntax: bundle the frame in a named predicate", "§9.6 Frames, ** and emp"),
    (r"rewrite: could not prove equality|rename: could not prove", "pointer/term mismatch: bridge with one rewrite using a pure equality in scope", "§9.3 Shape bridges"),
    (r"Cannot prove:\s*\n?\s*(?:[\w.]+\.)?struct_\w+_pts_to", "PAL focuses through the whole struct: $scattered/$gathered, _plain, or gather first", "§9.5 Field accesses and ownership"),
    (r"Union_\w+\?|union_\w+_is_|_own_ok", "union access needs the active-arm fact and the whole union ownership", "§9.4 Unions and byte overlays"),
    (r"unresolved uvars|check relation with uvars|\?u\d+|\(\*\?u", "Pulse could not pick a witness: name it (with x. assert ...) or supply it (introduce exists* ... with / $witness)", "§11 Existentials and witnesses"),
    (r"SMT query timed out|rlimit", "structure first (opaque predicates, smaller lemmas); profile before raising limits", "§9.7 Failing or slow VCs"),
    (r"Cannot compose computations in this divergent block", "a caller of a divergent (stt_div) fn must itself be divergent", "§12 Ghost, total and divergent effects"),
    (r"effect GTot is not compatible|Expected a Total computation, but got Ghost|Expected a total term, got ghost", "ghost value in a total position: bind it with 'with v. assert' or make the helper GTot/ghost", "§12 Ghost, total and divergent effects"),
    (r"erased .* is not a subtype of the expected type", "$witness wraps args in hide: reveal erased args, pass a tuple for several", "§11 Existentials and witnesses"),
    (r"branches of a conditional must return the same type[\s\S]*squash", "a ghost block ending in a lemma call: append '; ()'", "§11 Existentials and witnesses"),
    (r"Identifier not found: val_\w+'", "val_X' is not bound for this out-parameter: state the out cell existentially", "§13 Out-parameters"),
    (r"is_valid \?u|drop_is_valid", "two live function pointers make drop_is_valid ambiguous: see the function-pointer note", "§14 Function pointers"),
    (r"Failed to prove: .*(?:fits|SizeT\.v .* - 1 >= 0|<> 0|Seq\.length)", "spec terms are typed without the requires: guard or use total helpers", "§5.2 Spec terms typed without requires"),
    (r"Subtyping check failed", "a refinement is not known at this point: state it in the requires or assert it before the call", "§9.7 Failing or slow VCs"),
]


def module_of(path: str) -> str:
    """File name of a module path from an error header."""
    return path.rsplit("/", 1)[-1]


def demand(block: str) -> str | None:
    """Head symbol of Pulse's unprovable goal (`Cannot prove: X ...`), unqualified."""
    match = DEMAND.search(block)
    return match.group(1).rsplit(".", 1)[-1] if match else None


def trim(block: str, lines: int) -> str:
    """First `lines` lines of an error block, noting how many were dropped."""
    rows = block.rstrip("\n").splitlines()
    kept = rows[:lines]
    if len(rows) > lines:
        kept.append(f"      ... {len(rows) - lines} more line(s)")
    return "\n".join(kept)


def summarize(text: str, module: str | None = None, all_errors: bool = False, context_lines: int = 14,
              signals=None, hints=None) -> str:
    """Build the report described in the module docstring from log `text`."""
    signals = SIGNALS + list(signals or [])
    hint_table = list(hints or []) + HINTS
    out = []
    errors = [m for m in ERROR.finditer(text) if m.group(1) == "Error"]
    if module:
        errors = [m for m in errors if module_of(m.group(3)).startswith(module)]
    verified = OrderedDict((name, seconds) for name, seconds in VERIFIED.findall(text))
    failing = OrderedDict()
    for match in errors:
        failing.setdefault(module_of(match.group(3)), []).append(match)
    for name in MAKE_FAIL.findall(text):
        failing.setdefault(name, [])
    if module:
        failing = OrderedDict((k, v) for k, v in failing.items() if k.startswith(module))
    still_failing = [name for name in failing if name not in verified]
    status = "FAILED" if still_failing else ("OK" if verified else "NO RESULT")
    out.append(f"status: {status}; verified {len(verified)} module(s); failing {len(still_failing)}; "
               f"{len(errors)} error block(s)")
    if verified and len(verified) <= 12:
        out.append("verified: " + ", ".join(f"{n} ({s}s)" if s else n for n, s in verified.items()))
    for label, pattern in signals:
        hits = [m.group(0).strip() for m in pattern.finditer(text)]
        if hits:
            last_only = label in SUMMARY_LABELS
            shown = hits[-1] if last_only else "; ".join(dict.fromkeys(hits[:4]))
            out.append(f"{label}: {shown[:300]}" + (f" (+{len(hits) - 4} more)" if len(hits) > 4 and not last_only else ""))
    hints = Counter()
    for name in still_failing:
        blocks = failing[name]
        codes = Counter(m.group(2) for m in blocks)
        out.append("")
        out.append(f"== {name}: {len(blocks)} error(s)" + (f" (codes {dict(codes)})" if blocks else " (make reported failure; no error text captured)"))
        for match in blocks if all_errors else blocks[:1]:
            block = match.group(8)
            wanted = demand(block)
            out.append(f"Error {match.group(2)} at line {match.group(4)}" + (f"; cannot establish: {wanted}" if wanted else ""))
            out.append(trim(block, context_lines))
        for match in blocks:
            for pattern, hint, section in hint_table:
                if re.search(pattern, match.group(0)):
                    hints[(hint, section)] += 1
                    break
    if re.search(r"Z3 solver not found", text):
        hints[(HINTS[0][1], HINTS[0][2])] += 1
    if hints:
        out.append("")
        out.append("hints (see the pal skill section):")
        for (hint, section), count in hints.most_common(6):
            out.append(f"- [{section}] {hint}" + (f" (x{count})" if count > 1 else ""))
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point; returns 1 if a module failed."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("log", help="log file, or - for stdin")
    parser.add_argument("--module", help="only modules whose name starts with this")
    parser.add_argument("--all-errors", action="store_true")
    parser.add_argument("--context-lines", type=int, default=14)
    parser.add_argument("--config", type=Path, help="JSON with extra 'signals' and 'hints'")
    args = parser.parse_args(argv)
    signals, hints = [], []
    if args.config:
        config = json.loads(args.config.read_text())
        signals = [(label, re.compile(pattern)) for label, pattern in config.get("signals", [])]
        hints = [tuple(item) for item in config.get("hints", [])]
    text = sys.stdin.read() if args.log == "-" else Path(args.log).read_text(errors="replace")
    summary = summarize(text, args.module, args.all_errors, args.context_lines, signals, hints)
    print(summary)
    return 1 if summary.startswith("status: FAILED") else 0


if __name__ == "__main__":
    raise SystemExit(main())
