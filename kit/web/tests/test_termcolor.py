"""Coloured step lines in the terminal (OWNER-UX § 6l Terminal, 4.9 S001): kit/engine/termcolor.py, the marks and
colours of `status.py --steps`, `dashboard.py` step lines and `controls.py gate list`."""
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(KIT / "engine"))
import termcolor as TC  # noqa: E402
import status as S  # noqa: E402
import dashboard as D  # noqa: E402

ESC = "\x1b["
MARK_RE = re.compile(r"\[(done|run|retry|halt|todo)\]$")


class Tty(io.StringIO):
    def isatty(self):
        return True


def vt_ok(_stream):
    return True


class DepthTests(unittest.TestCase):
    def test_auto_pipe_and_tty(self):
        self.assertEqual(TC.depth(io.StringIO(), "auto", {}, vt_ok), 0)
        self.assertEqual(TC.depth(Tty(), "auto", {"TERM": "xterm"}, vt_ok), 16)
        self.assertEqual(TC.depth(Tty(), "auto", {"TERM": "xterm-256color"}, vt_ok), 256)
        self.assertEqual(TC.depth(Tty(), "auto", {"COLORTERM": "truecolor"}, vt_ok), 24)
        self.assertEqual(TC.depth(Tty(), "auto", {"COLORTERM": "24bit"}, vt_ok), 24)
        self.assertEqual(TC.depth(Tty(), "auto", {"WT_SESSION": "x"}, vt_ok), 24)
        self.assertEqual(TC.depth(Tty(), "auto", {"TERM": "dumb"}, vt_ok), 0)

    def test_no_color_force_color_and_flag(self):
        self.assertEqual(TC.depth(Tty(), "auto", {"NO_COLOR": "1", "COLORTERM": "truecolor"}, vt_ok), 0)
        self.assertEqual(TC.depth(io.StringIO(), "auto", {"FORCE_COLOR": "1"}, vt_ok), 16)
        self.assertEqual(TC.depth(io.StringIO(), "auto", {"FORCE_COLOR": "2"}, vt_ok), 256)
        self.assertEqual(TC.depth(io.StringIO(), "auto", {"FORCE_COLOR": "3"}, vt_ok), 24)
        self.assertEqual(TC.depth(Tty(), "auto", {"FORCE_COLOR": "0"}, vt_ok), 0)
        self.assertEqual(TC.depth(io.StringIO(), "always", {"NO_COLOR": "1"}, vt_ok), 16)
        self.assertEqual(TC.depth(Tty(), "never", {"FORCE_COLOR": "3"}, vt_ok), 0)

    def test_force_color_takes_the_richer_depth(self):
        # S006: depths are 16 < 256 < 24-bit, not numbers to compare (FORCE_COLOR=3 on a 256-colour TERM is 24-bit)
        self.assertEqual(TC.depth(io.StringIO(), "auto", {"FORCE_COLOR": "3", "TERM": "xterm-256color"}, vt_ok), 24)
        self.assertEqual(TC.depth(io.StringIO(), "auto", {"FORCE_COLOR": "2", "COLORTERM": "truecolor"}, vt_ok), 24)
        self.assertEqual(TC.depth(io.StringIO(), "auto", {"FORCE_COLOR": "1", "TERM": "xterm-256color"}, vt_ok), 256)
        self.assertEqual(TC.depth(io.StringIO(), "auto", {"FORCE_COLOR": "2", "TERM": "xterm"}, vt_ok), 256)

    def test_force_color_switches_vt_on(self):
        # S006: FORCE_COLOR is a forced mode like --color always: Windows VT is switched on before colour is sent
        calls = []
        self.assertEqual(TC.depth(io.StringIO(), "auto", {"FORCE_COLOR": "1"}, lambda s: calls.append(s) or False), 16)
        self.assertEqual(len(calls), 1)

    def test_windows_without_vt_has_no_colour(self):
        self.assertEqual(TC.depth(Tty(), "auto", {"TERM": "xterm"}, lambda s: False), 0)


class PainterTests(unittest.TestCase):
    def test_levels_per_state(self):
        p24, p256, p16 = TC.Painter(24), TC.Painter(256), TC.Painter(16)
        self.assertEqual(p24.line("x", "done"), "\x1b[38;2;45;164;78mx\x1b[0m")
        self.assertEqual(p24.line("x", "run"), "\x1b[38;2;0;128;128mx\x1b[0m")
        self.assertEqual(p24.line("x", "retry"), "\x1b[38;2;227;179;0mx\x1b[0m")
        self.assertEqual(p24.line("x", "halt"), "\x1b[38;2;193;48;103mx\x1b[0m")
        for key, code in (("done", "32"), ("run", "36"), ("retry", "33"), ("halt", "35"), ("todo", "90")):
            self.assertEqual(p16.line("x", key), "\x1b[%smx\x1b[0m" % code)
        for key in TC.KEYS:
            self.assertRegex(p256.line("x", key), r"^\x1b\[38;5;\d+mx\x1b\[0m$")
        self.assertEqual(TC.nearest256("#008080"), 30)
        self.assertEqual(TC.Painter(0).line("x", "done"), "x")
        self.assertEqual(p16.line("x", "run", dim=True), "\x1b[2;36mx\x1b[0m")

    def test_light_theme_and_setting(self):
        light = TC.Painter(24, "light")
        self.assertNotEqual(light.colors["done"], TC.DEFAULTS["done"])
        self.assertNotEqual(light.colors["retry"], TC.DEFAULTS["retry"])
        self.assertEqual(light.colors["halt"], TC.DEFAULTS["halt"])
        own = TC.Painter(24, "light", "done:#112233, run:bad, halt:#ABCDEF, nope:#000000")
        self.assertEqual(own.colors["done"], "#112233")
        self.assertEqual(own.colors["run"], TC.DEFAULTS["run"])
        self.assertEqual(own.colors["halt"], "#abcdef")
        self.assertEqual(TC.setting({"LOOPSTER_STATUS_COLORS": "done:#000000"}), "done:#000000")

    def test_keys(self):
        self.assertEqual(TC.running_key("1"), "run")
        self.assertEqual(TC.running_key(2), "retry")
        self.assertEqual(TC.remaining_key({}), "todo")
        self.assertEqual(TC.remaining_key({"labels": ["held up by S002"]}), "todo")
        self.assertEqual(TC.remaining_key({"labels": ["blocked", "parked"]}), "halt")
        self.assertEqual(TC.gate_key({"status": "open"}), "halt")
        self.assertEqual(TC.gate_key({"status": "upcoming"}), "todo")
        self.assertEqual(TC.gate_key({"status": "done", "mark": "x"}), "done")
        self.assertTrue(TC.blink_dim("run", 11) and not TC.blink_dim("run", 12) and not TC.blink_dim("done", 11))


def steps_data(attempt=1, wait=None):
    return {"program": "p", "generated": 0, "runner_active": True, "archived": False, "wait": wait,
            "steps_done": 1, "steps_total": 4, "progress_steps": 0.25, "build": {},
            "current": {"id": "S002", "name": "Second", "rung": "opus-high", "attempt": attempt,
                        "elapsed": 60, "est_secs": 600},
            "running": [], "remaining_list": [
                {"id": "S003", "name": "Third", "rung": "opus-high", "est_secs": 600},
                {"id": "S004", "name": "Fourth", "rung": "opus-high", "est_secs": 600, "labels": ["blocked"]}],
            "deferred_ids": ["S009"]}


class StatusStepsTests(unittest.TestCase):
    def step_lines(self, text):
        return [ln for ln in text.splitlines() if "S00" in ln]

    def test_marks_always_present_without_colour(self):
        text = S.render_steps(steps_data())
        self.assertNotIn(ESC, text)
        lines = self.step_lines(text)
        self.assertEqual([MARK_RE.search(ln).group(1) for ln in lines], ["run", "todo", "halt", "halt"])
        self.assertIn("- **Running:** S002 — Second · opus · high, attempt 1 · 1m of ~10m [run]", lines)
        self.assertTrue(S.render_steps(steps_data(attempt=2)).count("[retry]") == 1)
        self.assertIn("[halt]", self.step_lines(S.render_steps(steps_data(wait="usage limit")))[0])

    def test_whole_line_coloured_per_state(self):
        text = S.render_steps(steps_data(attempt=2), paint=TC.Painter(16))
        lines = self.step_lines(text)
        self.assertTrue(lines[0].startswith("\x1b[33m- **Running:** S002") and lines[0].endswith("[retry]\x1b[0m"))
        self.assertTrue(lines[1].startswith("\x1b[90m  - S003") and lines[1].endswith("[todo]\x1b[0m"))
        self.assertTrue(lines[2].startswith("\x1b[35m  - S004"))
        self.assertTrue(lines[3].startswith("\x1b[35m- **Deferred:** S009"))
        self.assertFalse(any(ESC in ln for ln in text.splitlines() if "S00" not in ln))


def fixture(root):
    loop = root / "loopster"
    loop.mkdir()
    for f in ("status.py", "metrics.py", "os_compat.py", "config.py"):
        (loop / f).write_bytes((KIT / f).read_bytes())
    (loop / "engine").symlink_to(KIT / "engine")
    (loop / "TASKS.md").write_text("<!-- program: demo -->\n# Loopster tasks — demo\n\n## T1 — One\n\n"
                                   "- [x] **S001** {rung:opus-medium est:5m} First. Verify: true.\n"
                                   "- [ ] **S002** {rung:opus-medium est:5m} Second. Verify: true.\n", encoding="utf-8")
    (loop / "PROGRESS.md").write_text("# progress\n", encoding="utf-8")
    return loop


class StatusCliTests(unittest.TestCase):
    def run_status(self, *args, env=None):
        with tempfile.TemporaryDirectory() as tmp:
            loop = fixture(Path(tmp))
            e = {k: v for k, v in os.environ.items() if k not in ("NO_COLOR", "FORCE_COLOR")}
            e.update(env or {})
            p = subprocess.run([sys.executable, "-B", str(loop / "status.py"), "--steps", *args],
                               capture_output=True, text=True, env=e, cwd=tmp, timeout=60)
            self.assertEqual(p.returncode, 0, p.stderr)
            return p.stdout

    def test_pipe_has_no_escapes_and_always_colours(self):
        plain = self.run_status()
        self.assertNotIn(ESC, plain)
        self.assertRegex(plain, r"\n  - S002 — Second \(opus · medium, ~5m.*\) \[todo\]\n")
        self.assertIn("\x1b[", self.run_status("--color", "always"))
        self.assertIn("[todo]", self.run_status("--color", "always"))
        self.assertNotIn(ESC, self.run_status(env={"NO_COLOR": "1"}))
        self.assertIn(ESC, self.run_status(env={"FORCE_COLOR": "1"}))
        self.assertNotIn(ESC, self.run_status("--color=never", env={"FORCE_COLOR": "1"}))


class DashboardLineTests(unittest.TestCase):
    def setUp(self):
        self.saved = (D.USE_COLOR, D.STEP_PAINT)

    def tearDown(self):
        D.USE_COLOR, D.STEP_PAINT = self.saved

    def test_marks_and_blink(self):
        D.USE_COLOR, D.STEP_PAINT = False, None
        self.assertEqual(D.step_line("S001 · x", "run", 10), "S001 · x [run]")
        D.USE_COLOR, D.STEP_PAINT = True, TC.Painter(16)
        self.assertEqual(D.step_line("S001", "run", 10), "\x1b[36mS001 [run]\x1b[0m")
        self.assertEqual(D.step_line("S001", "run", 11), "\x1b[2;36mS001 [run]\x1b[0m")
        self.assertEqual(D.step_line("S001", "halt", 11), "\x1b[35mS001 [halt]\x1b[0m")
        self.assertEqual(D.running_key({"attempt": "3"}), "retry")
        self.assertEqual(D.running_key({"attempt": "1"}, {"wait": "usage limit"}), "halt")

    def test_pending_rows_keep_marks(self):
        D.USE_COLOR, D.STEP_PAINT = False, None
        rows = D.pending_lines([{"id": "S003", "rung": "opus-high", "est_secs": 60, "name": "Third"},
                                {"id": "S004", "rung": "opus-high", "est_secs": 60, "name": "Fourth",
                                 "labels": ["deferred"]}], 120, None, lambda s: s)
        body = [ln for ln in rows if "S00" in ln]
        self.assertTrue(body[0].endswith("Third [todo]") and body[1].endswith("Fourth [halt]"), body)
        self.assertFalse(any(ESC in ln for ln in rows))


if __name__ == "__main__":
    unittest.main()
