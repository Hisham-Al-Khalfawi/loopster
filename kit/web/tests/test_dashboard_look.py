"""dashboard.py look and help (OWNER-UX §§ 5, 6b; 4.9 S005): `--theme dark|light|auto` colours the whole screen
(auto = today's colours), `NO_COLOR` turns colour off, and the `?` key lists every key with a one-line hint from
its help record."""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT))
import dashboard as D  # noqa: E402

ESC = re.compile(r"\x1b\[[0-9;]*m")


class ThemeTests(unittest.TestCase):
    def setUp(self):
        self.saved = (D.USE_COLOR, D.STEP_PAINT)

    def tearDown(self):
        D.set_theme("dark")
        D.USE_COLOR, D.STEP_PAINT = self.saved

    def test_auto_and_dark_keep_todays_colours(self):
        for theme in ("auto", "dark"):
            D.set_theme(theme)
            self.assertEqual((D.HEAD, D.OK, D.BAD, D.WARN), (250, 71, 131, 137))
            self.assertEqual(D.C["program"], 67)
            self.assertEqual(D.C["tok_mix"], 103)

    def test_light_changes_every_screen_colour(self):
        dark = dict(D.C)
        D.set_theme("light")
        self.assertEqual(set(D.C), set(dark))
        for k in dark:
            self.assertNotEqual(D.C[k], dark[k], k)
        self.assertNotEqual(D.HEAD, 250)
        D.USE_COLOR = True
        self.assertIn("38;5;%dm" % D.HEAD, D.paint("x", D.HEAD))
        D.set_theme("dark")
        self.assertEqual(D.C, dark)

    def test_light_headings_are_dark_enough_for_white(self):
        D.set_theme("light")
        # 256-colour greys 232-255: a light background needs the dark end; 250 (today's heading grey) is unreadable.
        self.assertTrue(232 <= D.HEAD <= 240, D.HEAD)


class HelpTests(unittest.TestCase):
    def setUp(self):
        self.saved = D.USE_COLOR
        D.USE_COLOR = False

    def tearDown(self):
        D.USE_COLOR = self.saved

    def test_every_key_has_a_help_record(self):
        keys = " ".join(r["keys"] for r in D.HELP_KEYS)
        for k in ("p", "e", "j", "k", "↑", "↓", "space", "b", "PgDn", "PgUp", "g", "?", "q", "Ctrl-C"):
            self.assertIn(k, keys.split(), k)
        for r in D.HELP_KEYS:
            self.assertTrue(r["what"] and r["effect"], r)
            self.assertNotIn("\n", r["what"])

    def test_help_lists_each_key_with_its_one_line_hint(self):
        lines = D.help_lines(width=200)
        for r in D.HELP_KEYS:
            row = [ln for ln in lines if ln.startswith("  %-20s " % r["keys"])]
            self.assertEqual(len(row), 1, r["keys"])
            self.assertIn(r["what"], row[0])
        self.assertTrue(any("--theme" in ln for ln in lines))

    def test_help_lines_fit_the_width(self):
        for ln in D.help_lines(width=60):
            self.assertLessEqual(len(ln), 60, ln)


def fixture(root):
    loop = root / "loopster"
    loop.mkdir()
    for f in ("status.py", "metrics.py", "os_compat.py", "config.py"):
        (loop / f).write_bytes((KIT / f).read_bytes())
    (loop / "engine").symlink_to(KIT / "engine")
    (loop / "TASKS.md").write_text(
        "<!-- program: demo -->\n# Loopster tasks — demo\n\n## T1 — One\n\n"
        "- [x] **S001** {rung:opus-medium est:5m} First. Verify: true.\n"
        "- [ ] **S002** {rung:opus-medium est:5m} Second. Verify: true.\n", encoding="utf-8")
    (loop / "PROGRESS.md").write_text("# progress\n", encoding="utf-8")


class CliTests(unittest.TestCase):
    def run_once(self, *args, env_add=None):
        with tempfile.TemporaryDirectory() as tmp:
            fixture(Path(tmp))
            e = {k: v for k, v in os.environ.items() if k not in ("NO_COLOR", "FORCE_COLOR")}
            e.update(env_add or {})
            p = subprocess.run([sys.executable, "-B", str(KIT / "dashboard.py"), "--repo", tmp, "--once"] + list(args),
                               capture_output=True, text=True, env=e, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("LOOPSTER", p.stdout)
        return p.stdout

    def test_light_theme_runs_and_uses_light_colours(self):
        out = self.run_once("--theme", "light", "--color", "always")
        self.assertIn("\x1b[", out)
        self.assertNotIn("38;5;250m", out)  # today's light-grey heading would vanish on white

    def test_dark_theme_keeps_todays_heading(self):
        self.assertIn("38;5;250m", self.run_once("--theme", "dark", "--color", "always"))

    def test_header_says_loopster_not_loop(self):
        # S006 (RENAME § 7): no user-visible "loop" left in the header; the product name is LOOPSTER
        head = self.run_once().splitlines()[0]
        self.assertRegex(head, r"LOOPSTER  ·  \S+ DASHBOARD")
        self.assertNotRegex(head.replace("LOOPSTER", ""), r"(?i)\bloop\b")

    def test_no_color_and_pipe_print_no_escapes(self):
        self.assertIsNone(ESC.search(self.run_once("--theme", "light")))
        self.assertIsNone(ESC.search(self.run_once("--theme", "light", env_add={"NO_COLOR": "1"})))


if __name__ == "__main__":
    unittest.main()


class StepLineTests(unittest.TestCase):
    """The STEP section and the runner line say "between steps" only while a runner runs (2026-12-12): a stopped
    runner shows what runs next when Loopster starts again, or that nothing is left."""
    NOW = 1800000000

    def setUp(self):
        self.saved = D.USE_COLOR
        D.USE_COLOR = False

    def tearDown(self):
        D.USE_COLOR = self.saved

    def frame(self, **status):
        data = D.Data(tempfile.gettempdir(), None)
        data.status = dict({"program": "p", "current": None, "remaining_list": []}, **status)
        data.read_at = self.NOW
        return "\n".join(D.render(data, self.NOW, 120))

    def step_line(self, text):
        return next(l for l in text.split("\n") if "5  Step" in l)

    def test_running_runner_between_steps(self):
        t = self.frame(runner_active=True, remaining_list=[{"id": "S005", "name": "fifth"}])
        self.assertIn("between steps — next S005 · fifth", self.step_line(t))

    def test_stopped_runner_with_a_next_step(self):
        t = self.frame(runner_active=False, stop_flag=True, remaining_list=[{"id": "S013y12", "name": "decor"}])
        line = self.step_line(t)
        self.assertNotIn("between steps", line)
        self.assertIn("runner stopped — next S013y12 · decor", line)
        self.assertNotIn("stops after this step", t)
        self.assertIn("stop flag set: loopster/start.sh clears it", t)

    def test_stopped_runner_nothing_left(self):
        line = self.step_line(self.frame(runner_active=False, archived=True))
        self.assertNotIn("between steps", line)
        self.assertIn("nothing left to run", line)

    def test_stopped_runner_with_queued_programs(self):
        line = self.step_line(self.frame(runner_active=False, build={"programs_queued": 2}))
        self.assertIn("runner stopped — 2 programs queued", line)

    def test_running_runner_keeps_the_stop_flag_words(self):
        t = self.frame(runner_active=True, stop_flag=True, remaining_list=[{"id": "S005", "name": "fifth"}])
        self.assertIn("stop flag set: stops after this step", t)
