"""4.9 S014: tools/check_names.py finds user-visible old names (before the rename to Loopster) by kind, names the new
name, and honours its allowlist (alias files, tests, `names: old` markers, tools/names_allow.txt)."""
import contextlib
import importlib.util
import io
import os
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def load():
    spec = importlib.util.spec_from_file_location("check_names_t", os.path.join(ROOT, "tools", "check_names.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = load()


class CheckNamesTest(unittest.TestCase):
    def scan(self, path, text):
        return [(k, old, new) for _p, _n, k, old, new, _l in N.scan_text(path, text, [])]

    def test_kinds_and_new_names(self):
        f = self.scan("kit/x.sh", 'echo "run loop/start.sh"; LOOP_TZ=+3; loop-kit web; tail loop/loop.log\n')
        self.assertIn(("folder", "loop", "loopster"), f)
        self.assertIn(("setting", "LOOP_TZ", "LOOPSTER_TZ"), f)
        self.assertIn(("command", "loop-kit", "loopster"), f)
        self.assertIn(("file", "loop.log", "loopster.log"), f)
        f = self.scan("kit/y.py", 'H = "~/.claude/loop-kit/x"; K = "LOOP_KIT_HOME"; M = "LOOP_STUCK"\n')
        self.assertIn(("kit-home", "loop-kit", "loopster"), f)
        self.assertIn(("setting", "LOOP_KIT_HOME", "LOOPSTER_HOME"), f)
        self.assertIn(("marker", "LOOP_STUCK", "LOOPSTER_STUCK"), f)
        f = self.scan("kit/web/a.js", 'localStorage.getItem("loopweb.view"); var t = "loopWebToken";\n')
        self.assertIn(("storage", "loopweb.view", "loopster.view"), f)
        self.assertIn(("storage", "loopWebToken", "loopster.token"), f)

    def test_wording_only_in_prose(self):
        self.assertEqual(self.scan("kit/a.sh", "# the loop runs here\n"), [])  # a comment is not user-visible
        self.assertIn(("wording", "loop", "Loopster"), self.scan("kit/a.sh", 'echo "stop the loop"\n'))
        self.assertEqual(self.scan("docs/a.md", "```\nthe loop\n```\nUse `the loop` and Claude Code's /loop.\n"), [])
        self.assertIn(("wording", "loop guard", "repeat guard"), self.scan("docs/a.md", "The loop guard stops it.\n"))
        self.assertEqual(self.scan("kit/a.py", 'x = "an event loop"\n'), [])

    def test_markers_allow(self):
        self.assertEqual(self.scan("kit/a.sh", 'mv loop loopster  # names: old\n'), [])
        text = "<!-- names: old-begin -->\nloop-kit and loop/ still work.\n<!-- names: old-end -->\n"
        self.assertEqual(self.scan("docs/a.md", text), [])

    def test_collect_skips_alias_files_tests_and_old_file_marker(self):
        with tempfile.TemporaryDirectory() as d:
            files = {"kit/engine/aliases.py": "OLD = 'loop-kit'\n", "kit/web/tests/test_x.py": "LOOP_TZ\n",
                     "kit/bin/loop-kit": "# names: old-file\nexec loopster\n", "kit/run_loop.sh": "echo ok\n"}
            for p, t in files.items():
                os.makedirs(os.path.dirname(os.path.join(d, p)), exist_ok=True)
                with open(os.path.join(d, p), "w", encoding="utf-8") as f:
                    f.write(t)
            got = N.collect(d, sorted(files), [])
            self.assertEqual([(p, k, old, new) for p, _n, k, old, new, _l in got],
                             [("kit/run_loop.sh", "file", "run_loop.sh", "runner.sh")])

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "a.md"), "w", encoding="utf-8") as f:
                f.write("Loopster is running.\n")
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(N.main(["--root", d]), 0)
                with open(os.path.join(d, "b.md"), "w", encoding="utf-8") as f:
                    f.write("Stop the loop.\n")
                self.assertEqual(N.main(["--root", d, "--report"]), 1)
                self.assertEqual(N.main(["--kind", "nope"]), 2)
            self.assertIn("== wording: 1 in 1 files", out.getvalue())


if __name__ == "__main__":
    unittest.main()
