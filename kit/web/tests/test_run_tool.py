"""Tests for run.py (the parallel unit-test runner) and tests.map."""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import run  # noqa: E402
from slowmark import slow  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))


class MapTests(unittest.TestCase):
    def write_map(self, text):
        fd, p = tempfile.mkstemp(suffix=".map")
        with os.fdopen(fd, "w") as f:
            f.write(text)
        self.addCleanup(os.remove, p)
        return run.read_map(p)

    def test_groups_dash_all_and_first_match(self):
        rules = self.write_map("@g = test_a,test_b\n# comment\nsrc/x.py  @g,test_c\nsrc/*  -\ndocs/*  all\n")
        known = ["test_a", "test_b", "test_c", "test_d"]
        self.assertEqual(run.select(["src/x.py"], rules, known)[0], ["test_a", "test_b", "test_c"])
        self.assertEqual(run.select(["src/y.py"], rules, known)[0], [])
        self.assertEqual(run.select(["docs/a.md"], rules, known)[0], known)

    def test_unmapped_path_selects_every_module(self):
        rules = self.write_map("src/*  test_a\n")
        sel, notes = run.select(["other/file"], rules, ["test_a", "test_b"])
        self.assertEqual(sel, ["test_a", "test_b"])
        self.assertIn("not in tests.map", notes[0])

    def test_changed_test_module_selects_itself(self):
        rules = self.write_map("kit/web/tests/*  all\n")
        self.assertEqual(run.select(["kit/web/tests/test_b.py"], rules, ["test_a", "test_b"])[0], ["test_b"])

    def test_undefined_group_and_unknown_module_refused(self):
        with self.assertRaises(SystemExit):
            self.write_map("src/*  @nope\n")
        rules = self.write_map("src/*  test_zz\n")
        with self.assertRaises(SystemExit):
            run.select(["src/a"], rules, ["test_a"])

    def test_real_map_names_real_modules_and_covers_tracked_files(self):
        rules = run.read_map()
        known = run.modules()
        files = subprocess.run(["git", "-C", ROOT, "ls-files"], capture_output=True, text=True).stdout.split()
        if not files:
            self.skipTest("not in a git work tree")
        unmapped = [f for f in files if "not in tests.map" in " ".join(run.select([f], rules, known)[1])]
        self.assertEqual(unmapped, [], "add these paths to kit/web/tests/tests.map")
        # one runner file selects only its own test module
        self.assertEqual(run.select(["kit/web/tests/run.py"], rules, known)[0], ["test_run_tool"])


class UnitTests(unittest.TestCase):
    def test_units_split_classes_into_chunks(self):
        units = run.units_of("test_run_tool")
        ids = [i for _, chunk in units for i in chunk]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("test_run_tool.MapTests.test_unmapped_path_selects_every_module", ids)
        self.assertTrue(all(len(chunk) <= run.CHUNK_FIXED for _, chunk in units))

    def test_jobs_auto_is_cpu_count_at_most_8(self):
        self.assertEqual(run.jobs_value("auto"), max(1, min(8, os.cpu_count() or 1)))
        self.assertEqual(run.jobs_value("3"), 3)
        with self.assertRaises(ValueError):
            run.jobs_value("0")

    @slow
    def test_marked_slow(self):
        # run.py skips this one unless --all or --slow; `unittest discover` runs it
        self.assertNotEqual(os.environ.get("LOOPSTER_TESTS_SKIP_SLOW"), "1")


@unittest.skipIf(os.environ.get("LOOPSTER_RUN_TOOL_INNER") == "1", "inside a run.py started by these tests")
class CliTests(unittest.TestCase):
    """Runs run.py on small modules (never on this one: no recursion)."""

    def cli(self, *args):
        env = dict(os.environ, LOOPSTER_RUN_TOOL_INNER="1")
        return subprocess.run([sys.executable, "-B", os.path.join(HERE, "run.py"), *args], capture_output=True,
                              text=True, cwd=ROOT, env=env, timeout=120)

    def test_runs_modules_and_prints_times(self):
        r = self.cli("test_limit_time", "test_engine_common", "--jobs", "2")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("test_limit_time", r.stdout)
        self.assertIn("Slowest tests", r.stdout)
        self.assertRegex(r.stdout, r"Ran \d+ tests in [0-9.]+s \(wall time\)")
        self.assertTrue(r.stdout.rstrip().endswith("OK"))

    def test_bad_args_exit_2(self):
        self.assertEqual(self.cli("--jobs", "zero").returncode, 2)
        self.assertEqual(self.cli("test_no_such_module").returncode, 2)
        self.assertEqual(self.cli("--all", "--changed").returncode, 2)

    def test_list_and_changed_range(self):
        r = self.cli("--list")
        self.assertEqual(r.stdout.split(), run.modules())
        r = self.cli("--changed", "HEAD", "--list")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("--changed selects", r.stdout)
