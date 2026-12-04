#!/usr/bin/env python3
"""Check the PAL/F*/Z3 toolchain before spending a proof run on it.

What it does
  A missing or wrong Z3 does not produce a clear error in PAL/Pulse proofs: trivially true goals
  fail with "Forcing the guard failed (refl_typing_guard)" or "Failed to prove: x == x", and
  agents then spend hours editing correct proofs. This script checks the environment in a few
  seconds, and changes nothing:
  1. Z3: `z3-VERSION` is on PATH when --z3-version is given; otherwise `z3` or any `z3-*`.
     Prints the path and `--version` output.
  2. Toolchain script (only with --toolchain-script): the project's script sources cleanly in
     bash (a script that refuses an unpinned toolchain fails here), PAL_DIR contains a built
     `target/release/pal`, and FSTAR_EXE, if set, exists.
  3. SMT probe (skip with --no-fstar): F* ($FSTAR_EXE, the toolchain script's FSTAR_EXE, or
     fstar.exe on PATH) checks a two-line module whose lemma needs the SMT solver. Success means
     F* can reach a working Z3; a solver error is reported as an environment failure.

Usage
  pal_preflight.py [--z3-version VERSION] [--toolchain-script PATH] [--no-fstar]

Output and exit status
  One `ok`, `FAIL` (with a suggested fix) or `note` line per check, then `preflight: passed` or
  `preflight: FAILED`. Exit status 0 when every check passes, 1 otherwise. Fix the environment and
  rerun; do not edit proofs to work around a failed preflight.
"""

from __future__ import annotations

import argparse
import glob
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

PROBE = """module PalPreflight
let probe (x: int) (y: nat) : Lemma (requires x > 0) (ensures x + y > 0) = ()
"""


class Report:
    """Prints one line per check and remembers whether any check failed."""

    def __init__(self):
        self.failed = False

    def ok(self, message: str):
        print(f"ok    {message}")

    def fail(self, message: str, fix: str = ""):
        self.failed = True
        print(f"FAIL  {message}" + (f"\n      fix: {fix}" if fix else ""))

    def note(self, message: str):
        print(f"note  {message}")


def run(command, **kwargs) -> subprocess.CompletedProcess:
    """Run a command and capture its text output."""
    return subprocess.run(command, capture_output=True, text=True, **kwargs)


def z3(version: str | None, report: Report) -> None:
    """Check 1: the (versioned) Z3 binary is on PATH."""
    names = [f"z3-{version}"] if version else ["z3"]
    if not version:
        names += sorted({Path(p).name for d in os.environ.get("PATH", "").split(os.pathsep) if d
                         for p in glob.glob(os.path.join(d, "z3-*"))})
    for name in names:
        path = shutil.which(name)
        if path:
            result = run([path, "--version"], timeout=20)
            report.ok(f"{name} on PATH: {path} ({result.stdout.strip()})")
            return
    plain = shutil.which("z3")
    detail = f"; a plain 'z3' is at {plain}" if version and plain else ""
    report.fail(f"{names[0]} is not on PATH{detail}",
                "put the Z3 version your F* requires first on PATH (F* names it in 'Required version')")


def toolchain(script: Path, report: Report) -> dict:
    """Check 2: source the project's toolchain script and check PAL_DIR; return its FSTAR_EXE."""
    if not script.is_file():
        report.fail(f"toolchain script {script} does not exist")
        return {}
    result = run(["bash", "-c", f'source "{script}" >/dev/null && printf "%s\\n%s\\n" "${{PAL_DIR:-}}" "${{FSTAR_EXE:-}}"'],
                 cwd=Path.cwd(), timeout=60)
    if result.returncode:
        report.fail(f"{script} refused: " + (result.stderr.strip().splitlines() or ["?"])[-1],
                    "fix the environment it checks (pinned PAL/F* locations) and rerun")
        return {}
    pal_dir, fstar_exe = (result.stdout.splitlines() + ["", ""])[:2]
    report.ok(f"{script.name}: PAL_DIR={pal_dir or '?'} FSTAR_EXE={fstar_exe or '?'}")
    if pal_dir and not (Path(pal_dir) / "target" / "release" / "pal").exists():
        report.fail(f"no PAL binary at {pal_dir}/target/release/pal", "build PAL or point PAL_DIR at a built checkout")
    return {"fstar_exe": fstar_exe}


def fstar(executable: str, report: Report) -> None:
    """Check 3: F* proves a trivial lemma that needs the SMT solver."""
    if executable and not Path(executable).exists():
        report.fail(f"F* executable {executable} does not exist", "point FSTAR_EXE at an existing fstar.exe")
        return
    if not executable:
        executable = shutil.which("fstar.exe") or ""
        if not executable:
            report.note("no F* executable found (set FSTAR_EXE); skipping the SMT probe")
            return
    with tempfile.TemporaryDirectory(prefix="pal-preflight-") as directory:
        probe = Path(directory) / "PalPreflight.fst"
        probe.write_text(PROBE)
        try:
            result = run([executable, "--cache_dir", directory, str(probe)], cwd=directory, timeout=300)
        except subprocess.TimeoutExpired:
            report.fail("F* SMT probe timed out after 300 s", "check machine load and the Z3 on PATH")
            return
    output = (result.stdout + result.stderr).strip()
    if result.returncode == 0:
        report.ok("F* discharged a trivial SMT goal")
    elif "Z3" in output or "refl_typing_guard" in output or "solver" in output.lower():
        report.fail("F* could not run the SMT solver: " + output.splitlines()[-1][:200],
                    "put the Z3 version F* requires on PATH; proofs failing on trivially true goals are environment failures")
    else:
        report.fail("F* SMT probe failed: " + (output.splitlines() or ["?"])[-1][:200])


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point; returns 0 if every check passed."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--z3-version", help="require the versioned binary z3-VERSION")
    parser.add_argument("--toolchain-script", type=Path, help="project script that exports PAL_DIR/FSTAR_EXE")
    parser.add_argument("--no-fstar", action="store_true", help="skip the F* SMT probe")
    args = parser.parse_args(argv)
    report = Report()
    z3(args.z3_version, report)
    info = toolchain(args.toolchain_script, report) if args.toolchain_script else {}
    if not args.no_fstar:
        fstar(info.get("fstar_exe") or os.environ.get("FSTAR_EXE", ""), report)
    print("preflight: " + ("FAILED" if report.failed else "passed"))
    return 1 if report.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
