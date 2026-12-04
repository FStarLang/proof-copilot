#!/usr/bin/env python3
"""Check the PAL/F*/Z3 toolchain before spending a proof run on it.

Usage: pal_preflight.py [--z3-version VERSION] [--toolchain-script PATH] [--no-fstar]

Checks, in order:
  1. Z3 is on PATH (`z3-VERSION` when a version is given, otherwise `z3` or any `z3-*`);
  2. with --toolchain-script: the script sources cleanly in bash and leaves PAL_DIR (with a built
     PAL binary) and, if set, FSTAR_EXE pointing at existing files;
  3. F* ($FSTAR_EXE, or fstar.exe on PATH) discharges a trivial SMT goal. A missing or wrong Z3
     makes trivially true goals fail with "Forcing the guard failed (refl_typing_guard)" or
     "Z3 solver not found".
Exit status 0 when every check passes. Fix the environment and rerun if anything fails; do not
edit proofs to work around a failed preflight.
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
    return subprocess.run(command, capture_output=True, text=True, **kwargs)


def z3(version: str | None, report: Report) -> None:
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
