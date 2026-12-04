"""Tests for the PAL skill's helper scripts (lint, log summary, preflight)."""

from __future__ import annotations

import contextlib
import io
import os
from pathlib import Path
import stat
import sys
import tempfile
import textwrap
import unittest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import pal_lint  # noqa: E402
import pal_preflight  # noqa: E402
import pal_summarize  # noqa: E402


def write(directory: Path, name: str, text: str) -> Path:
    path = directory / name
    path.write_text(textwrap.dedent(text))
    return path


def codes(findings) -> list[str]:
    return [finding.code for finding in findings]


class LintCAnnotations(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)

    def tearDown(self):
        self.directory.cleanup()

    def test_line_final_conjunction_is_an_error_but_not_in_comments(self):
        path = write(self.root, "a.c", """\
            int f(int x)
                _requires(x > 0 /\\
                          x < 10)
            /* a comment may end with /\\ */
            { return x; }
            """)
        findings = pal_lint.lint(path)
        self.assertEqual(codes(findings), ["PAL001"])
        self.assertEqual(findings[0].line, 2)

    def test_assert_with_parenthesis_in_ghost_text(self):
        path = write(self.root, "a.c", """\
            void f(int *p) {
                _ghost_stmt(assert (p_ok $(p)));
                _ghost_stmt(assert pure (p_ok $(p)));
                _ghost_stmt(with v. assert int32_t_pts_to $(p) 1.0R v;);
                _ghost_stmt(assert_norm (1 == 1));
                _assert(*p > 0);
            }
            """)
        self.assertEqual(codes(pal_lint.lint(path)), ["PAL002"])

    def test_c_tokens_warn_only_outside_antiquotations(self):
        path = write(self.root, "a.c", """\
            void f(int *p) {
                _ghost_stmt(Ready.intro $(p) $((_Bool)true) $type(uint64_t));
                _ghost_stmt(Ready.intro $(p) true);
                _ghost_stmt(Ready.width (x: uint64_t));
            }
            """)
        findings = pal_lint.lint(path)
        self.assertEqual(codes(findings), ["PAL003", "PAL004"])
        self.assertTrue(all(finding.level == "warning" for finding in findings))
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(pal_lint.main([str(path)]), 0)


class LintVocabularyModules(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)

    def tearDown(self):
        self.directory.cleanup()

    def test_definitions_must_follow_interface_order(self):
        write(self.root, "M_Pal.fsti", """\
            module M_Pal
            val first : int
            ghost fn second (x: int) requires emp ensures emp
            """)
        path = write(self.root, "M_Pal.fst", """\
            module M_Pal
            ghost fn second (x: int) requires emp ensures emp { () }
            let first = 1
            """)
        findings = pal_lint.lint(path)
        self.assertEqual(codes(findings), ["PAL011"])
        self.assertIn("'first' first", findings[0].message)

    def test_interface_only_abbreviation_used_in_implementation(self):
        write(self.root, "M_Pal.fsti", "module M_Pal\nmodule W = Shared_Helpers\nval f : int\n")
        missing = write(self.root, "M_Pal.fst", "module M_Pal\nlet f = W.size\n")
        self.assertEqual(codes(pal_lint.lint(missing)), ["PAL012"])
        repeated = write(self.root, "M_Pal.fst", "module M_Pal\nmodule W = Shared_Helpers\nlet f = W.size\n")
        self.assertEqual(pal_lint.lint(repeated), [])

    def test_removed_introduce_eliminate_forms_but_not_qualified_names(self):
        path = write(self.root, "M_Pal.fst", """\
            module M_Pal
            let a (p q: prop) = introduce p ==> q with h. ()
            let b (p: int -> prop) = eliminate exists x. p x returns True with h. ()
            let c () = introduce forall (x: int). x == x
              with FStar.Classical.move_requires (fun _ -> ()) x
            """)
        findings = pal_lint.lint(path)
        self.assertEqual(sorted(finding.line for finding in findings if finding.code == "PAL010"), [2, 3, 3])


FAILING_LOG = """\
PAL translated 3 files whole and 1 in part, with no errors.
Verified Struct_x.fst (3s)
* Error 228 at /w/build/pal-core/Func_f.fst(40,2-40,9):
  - Tactic failed
  - Cannot prove:
      Struct_x.struct__x_pts_to var_S
        (*?u12*)_
  - In the context:
      uint32_t_pts_to (var_S +! offsetof_Count) 1.0R c
make: *** [/w/scripts/verify.mk:75: /w/build/pal-core/_cache/Func_f.fst.checked] Error 1
negatives: zero: 5 control(s) rejected
"""


class Summarize(unittest.TestCase):
    def test_failing_log_reports_module_demand_and_hint(self):
        summary = pal_summarize.summarize(FAILING_LOG)
        self.assertTrue(summary.startswith("status: FAILED; verified 1 module(s); failing 1"))
        self.assertIn("== Func_f.fst: 1 error(s)", summary)
        self.assertIn("cannot establish: struct__x_pts_to", summary)
        self.assertIn("§9.5", summary)

    def test_config_adds_project_signals_and_hints(self):
        signals = [("negatives", pal_summarize.re.compile(r"negatives: .*"))]
        hints = [(r"Cannot prove:\s*\n?\s*(?:[\w.]+\.)?struct__x_pts_to", "project hint", "project doc")]
        summary = pal_summarize.summarize(FAILING_LOG, signals=signals, hints=hints)
        self.assertIn("negatives: negatives: zero: 5 control(s) rejected", summary)
        self.assertIn("[project doc] project hint", summary)
        self.assertNotIn("negatives:", pal_summarize.summarize(FAILING_LOG))

    def test_passing_log_exits_zero_and_failing_log_one(self):
        with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False) as stream:
            stream.write("Verified A.fst (1s)\nVerified B.fsti (2s)\n")
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(pal_summarize.main([stream.name]), 0)
            self.assertIn("status: OK; verified 2", out.getvalue())
            Path(stream.name).write_text(FAILING_LOG)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(pal_summarize.main([stream.name]), 1)
        finally:
            os.unlink(stream.name)

    def test_missing_z3_is_flagged_even_without_a_failing_module(self):
        summary = pal_summarize.summarize("Z3 solver not found. Required version: 5.3.0\n")
        self.assertIn("Z3 missing", summary)
        self.assertIn("preflight", summary)


class Preflight(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.bin = Path(self.directory.name) / "bin"
        self.bin.mkdir()
        self.path = os.environ.get("PATH", "")

    def tearDown(self):
        os.environ["PATH"] = self.path
        self.directory.cleanup()

    def tool(self, name: str, body: str) -> Path:
        path = self.bin / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
        return path

    def preflight(self, *args: str) -> tuple[int, str]:
        os.environ["PATH"] = f"{self.bin}:/usr/bin:/bin"
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = pal_preflight.main(list(args))
        return code, out.getvalue()

    def test_passes_with_pinned_z3_and_working_fstar(self):
        self.tool("z3-9.9.9", 'echo "Z3 version 9.9.9"')
        fstar = self.tool("fstar.exe", "exit 0")
        os.environ["FSTAR_EXE"] = str(fstar)
        self.addCleanup(os.environ.pop, "FSTAR_EXE", None)
        code, out = self.preflight("--z3-version", "9.9.9")
        self.assertEqual(code, 0, out)
        self.assertIn("F* discharged a trivial SMT goal", out)

    def test_missing_z3_and_solver_failure_fail(self):
        fstar = self.tool("fstar.exe", 'echo "Z3 solver not found. Required version: 9.9.9"; exit 1')
        os.environ["FSTAR_EXE"] = str(fstar)
        self.addCleanup(os.environ.pop, "FSTAR_EXE", None)
        code, out = self.preflight("--z3-version", "9.9.9")
        self.assertEqual(code, 1)
        self.assertIn("z3-9.9.9 is not on PATH", out)
        self.assertIn("could not run the SMT solver", out)

    def test_toolchain_script_must_point_at_a_built_pal(self):
        self.tool("z3", 'echo "Z3 version 9.9.9"')
        script = Path(self.directory.name) / "toolchain.sh"
        script.write_text(f"export PAL_DIR={self.directory.name}/pal\n")
        code, out = self.preflight("--toolchain-script", str(script), "--no-fstar")
        self.assertEqual(code, 1)
        self.assertIn("no PAL binary", out)
        (Path(self.directory.name) / "pal/target/release").mkdir(parents=True)
        (Path(self.directory.name) / "pal/target/release/pal").write_text("")
        self.assertEqual(self.preflight("--toolchain-script", str(script), "--no-fstar")[0], 0)


if __name__ == "__main__":
    unittest.main()
