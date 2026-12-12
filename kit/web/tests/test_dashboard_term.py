"""dashboard.py terminal layer (WINDOWS.md § 5.7): key input, ANSI enabling and size on POSIX and Windows.

The Windows branches run here with dashboard.IS_WINDOWS forced on and msvcrt / kernel32 replaced by fakes;
the POSIX branch runs for real on a pseudo-terminal."""
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT))
import dashboard  # noqa: E402


class FakeMsvcrt:
    """kbhit/getwch over a queue of characters, like the console input buffer."""

    def __init__(self, chars=""):
        self.buf = list(chars)

    def kbhit(self):
        return bool(self.buf)

    def getwch(self):
        return self.buf.pop(0)


class FakeKernel32:
    def __init__(self, mode=0x0003, ok=True):
        self.mode, self.ok, self.set_to = mode, ok, None

    def GetStdHandle(self, n):
        assert n == -11, "STD_OUTPUT_HANDLE"
        return 7

    def GetConsoleMode(self, handle, ref):
        if not self.ok:
            return 0
        ref._obj.value = self.mode
        return 1

    def SetConsoleMode(self, handle, mode):
        self.set_to = mode
        return 1


class ImportTest(unittest.TestCase):
    def test_no_posix_terminal_modules_at_module_top(self):
        code = ("import sys\n"
                "for m in ('termios','tty','curses','fcntl'): sys.modules[m] = None\n"
                "sys.path.insert(0, %r)\nimport dashboard\nprint('ok')\n" % str(KIT))
        r = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "ok", r.stderr)
        # select is POSIX-only for consoles (subprocess imports it itself, so it cannot be blocked above)
        top = [l for l in (KIT / "dashboard.py").read_text(encoding="utf-8").splitlines() if l.startswith("import ")]
        self.assertFalse([l for l in top if l.split()[1] in ("select", "termios", "tty", "curses", "msvcrt")], top)


class WindowsKeysTest(unittest.TestCase):
    def keys(self, chars):
        return dashboard.WindowsKeys(FakeMsvcrt(chars))

    def test_plain_keys(self):
        k = self.keys("qp j")
        self.assertEqual([k.read(0.01) for _ in range(4)], ["q", "p", " ", "j"])

    def test_no_key_waits_and_returns_none(self):
        k = self.keys("")
        with mock.patch.object(dashboard.time, "sleep") as sl:
            self.assertIsNone(k.read(0.1))
        self.assertTrue(sl.called)

    def test_special_keys_map_to_ansi_sequences(self):
        for prefix in ("\x00", "\xe0"):
            k = self.keys(prefix + "H" + prefix + "P" + prefix + "I" + prefix + "Q")
            self.assertEqual([k.read(0.01) for _ in range(4)], ["\x1b[A", "\x1b[B", "\x1b[5~", "\x1b[6~"])

    def test_unknown_special_key_is_ignored(self):
        k = self.keys("\xe0;")
        self.assertEqual(k.read(0.01), "")

    def test_ctrl_c_raises_keyboard_interrupt(self):
        with self.assertRaises(KeyboardInterrupt):
            self.keys("\x03").read(0.01)

    def test_restore_is_harmless(self):
        self.keys("").restore()


class OpenKeysTest(unittest.TestCase):
    def test_not_a_tty_gives_none(self):
        stdin = mock.Mock()
        stdin.isatty.return_value = False
        self.assertIsNone(dashboard.open_keys(stdin))

    def test_windows_tty_gives_windows_keys(self):
        stdin = mock.Mock()
        stdin.isatty.return_value = True
        with mock.patch.object(dashboard, "IS_WINDOWS", True), \
                mock.patch.object(dashboard, "_msvcrt", return_value=FakeMsvcrt("q")):
            k = dashboard.open_keys(stdin)
        self.assertIsInstance(k, dashboard.WindowsKeys)
        self.assertEqual(k.read(0.01), "q")

    @unittest.skipIf(os.name == "nt", "pty/termios are POSIX only")
    def test_posix_tty_reads_keys_and_restores_mode(self):
        import pty
        import termios
        master, slave = pty.openpty()
        try:
            before = termios.tcgetattr(slave)
            stdin = os.fdopen(slave, "r", closefd=False)
            k = dashboard.open_keys(stdin)
            self.assertIsInstance(k, dashboard.PosixKeys)
            self.assertFalse(termios.tcgetattr(slave)[3] & termios.ICANON, "cbreak: no line buffering")
            self.assertIsNone(k.read(0.01))
            os.write(master, b"\x1b[B")
            self.assertEqual(k.read(1.0), "\x1b[B")
            k.restore()
            # macOS sets PENDIN (retype pending input) on its own after a mode change: compare without it
            def mode(a):
                a = list(a)
                a[3] &= ~getattr(termios, "PENDIN", 0)
                return a
            self.assertEqual(mode(termios.tcgetattr(slave)), mode(before))
        finally:
            os.close(master)
            os.close(slave)


class AnsiTest(unittest.TestCase):
    def test_posix_needs_nothing(self):
        with mock.patch.object(dashboard, "IS_WINDOWS", False):
            self.assertTrue(dashboard.enable_ansi())

    def test_windows_sets_virtual_terminal_processing(self):
        k = FakeKernel32(mode=0x0003)
        with mock.patch.object(dashboard, "IS_WINDOWS", True), mock.patch.object(dashboard, "_kernel32", return_value=k):
            self.assertTrue(dashboard.enable_ansi())
        self.assertEqual(k.set_to, 0x0003 | 0x0004)

    def test_windows_already_on_is_left_alone(self):
        k = FakeKernel32(mode=0x0007)
        with mock.patch.object(dashboard, "IS_WINDOWS", True), mock.patch.object(dashboard, "_kernel32", return_value=k):
            self.assertTrue(dashboard.enable_ansi())
        self.assertIsNone(k.set_to)

    def test_windows_no_console_gives_false(self):
        k = FakeKernel32(ok=False)
        with mock.patch.object(dashboard, "IS_WINDOWS", True), mock.patch.object(dashboard, "_kernel32", return_value=k):
            self.assertFalse(dashboard.enable_ansi())
        with mock.patch.object(dashboard, "IS_WINDOWS", True), mock.patch.object(dashboard, "_kernel32", return_value=None):
            self.assertFalse(dashboard.enable_ansi())


class SizeTest(unittest.TestCase):
    def test_env_and_fallback(self):
        with mock.patch.dict(os.environ, {"COLUMNS": "90", "LINES": "30"}):
            self.assertEqual(tuple(dashboard.term_size()), (90, 30))
        env = {k: v for k, v in os.environ.items() if k not in ("COLUMNS", "LINES")}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(dashboard.os, "get_terminal_size", side_effect=OSError):
            self.assertEqual(tuple(dashboard.term_size()), (110, 40))


class StatuslineTest(unittest.TestCase):
    def test_cache_written_through_loop_os_replace_with_lf(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "plan-usage.json")
            env = dict(os.environ, LOOPSTER_PLAN_USAGE=out, LOOPSTER_CONFIG=os.path.join(d, "none.env"))
            data = {"rate_limits": {"five_hour": {"used_percentage": 12}}, "model": {"display_name": "M"}}
            r = subprocess.run([sys.executable, "-B", str(KIT / "statusline.py")], input=json.dumps(data),
                               capture_output=True, text=True, encoding="utf-8", env=env)
            self.assertEqual(r.stdout.strip(), "M · 5h 12%")
            self.assertEqual(json.load(open(out, encoding="utf-8"))["five_hour"]["used_percentage"], 12)
        src = (KIT / "statusline.py").read_text(encoding="utf-8")
        self.assertIn("os_compat.replace(src, dst)", src)
        self.assertIn("_replace(tmp, OUT)", src)


class UsageDataTest(unittest.TestCase):
    """OWNER-UX § 1 (4.5 S001): the status line stores every rate-limit window; usage_view builds the Usage rows."""

    def run_statusline(self, data):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "plan-usage.json")
            env = dict(os.environ, LOOPSTER_PLAN_USAGE=out, LOOPSTER_CONFIG=os.path.join(d, "none.env"))
            subprocess.run([sys.executable, "-B", str(KIT / "statusline.py")], input=json.dumps(data),
                           capture_output=True, text=True, encoding="utf-8", env=env, check=True)
            if not os.path.exists(out):
                return None
            with open(out, encoding="utf-8") as f:
                return json.load(f)

    def test_every_window_is_stored_sanitised(self):
        rec = self.run_statusline({"rate_limits": {
            "five_hour": {"used_percentage": 37, "resets_at": 2000000000},
            "seven_day": {"used_percentage": 22, "resets_at": 2000300000},
            "spend_limit": {"used_percentage": 104.5, "resets_at": 2000600000, "used_usd": 52.1,
                            "limit_usd": 50, "period": "monthly", "note": "x" * 41, "nested": {"a": 1},
                            "flag": True},
            "seven_day_opus": {"used_percentage": 5},
            "junk": "not a window"}})
        self.assertEqual(rec["five_hour"], {"used_percentage": 37, "resets_at": 2000000000})  # old readers
        self.assertEqual(rec["seven_day"]["used_percentage"], 22)
        self.assertIsInstance(rec["updated"], int)
        rl = rec["rate_limits"]
        self.assertEqual(sorted(rl), ["five_hour", "seven_day", "seven_day_opus", "spend_limit"])
        self.assertEqual(rl["spend_limit"], {"used_percentage": 104.5, "resets_at": 2000600000, "used_usd": 52.1,
                                             "limit_usd": 50, "period": "monthly"})

    def test_spend_limit_alone_is_stored(self):
        rec = self.run_statusline({"rate_limits": {"spend_limit": {"used_percentage": 3}}})
        self.assertEqual(rec["rate_limits"], {"spend_limit": {"used_percentage": 3}})
        self.assertNotIn("five_hour", rec)

    def test_no_rate_limits_writes_nothing(self):
        self.assertIsNone(self.run_statusline({"model": {"display_name": "M"}}))

    def run_sessions(self, *inputs):
        """Each input is one session's status-line call, in order, all writing the same plan-usage.json."""
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "plan-usage.json")
            env = dict(os.environ, LOOPSTER_PLAN_USAGE=out, LOOPSTER_CONFIG=os.path.join(d, "none.env"))
            for data in inputs:
                subprocess.run([sys.executable, "-B", str(KIT / "statusline.py")], input=json.dumps(data),
                               capture_output=True, text=True, encoding="utf-8", env=env, check=True)
            with open(out, encoding="utf-8") as f:
                return json.load(f)

    def test_idle_session_does_not_roll_usage_back(self):
        # The page's usage reading jumped between 88% and 96%. Three open sessions
        # wrote the file in turn; the idle ones still had the figures of their last reply.
        week, five = 2000300000, 2000000000
        fresh = {"rate_limits": {"five_hour": {"used_percentage": 53, "resets_at": five},
                                 "seven_day": {"used_percentage": 96, "resets_at": week}}}
        idle = {"rate_limits": {"five_hour": {"used_percentage": 23, "resets_at": five},
                                "seven_day": {"used_percentage": 93, "resets_at": week}}}
        older = {"rate_limits": {"seven_day": {"used_percentage": 88, "resets_at": week}}}  # 5h window gone
        rec = self.run_sessions(fresh, idle, older)
        self.assertEqual(rec["seven_day"], {"used_percentage": 96, "resets_at": week})
        self.assertEqual(rec["five_hour"], {"used_percentage": 53, "resets_at": five})
        self.assertEqual(rec["rate_limits"]["seven_day"]["used_percentage"], 96)
        self.assertEqual(rec["rate_limits"]["five_hour"]["used_percentage"], 53)

    def test_higher_reading_in_the_same_window_wins(self):
        week = 2000300000
        rec = self.run_sessions({"rate_limits": {"seven_day": {"used_percentage": 88, "resets_at": week}}},
                                {"rate_limits": {"seven_day": {"used_percentage": 97, "resets_at": week}}})
        self.assertEqual(rec["seven_day"]["used_percentage"], 97)

    def test_new_window_replaces_the_old_one(self):
        # after a reset the figure drops: the later resets_at is the newer window, even with a lower figure
        rec = self.run_sessions({"rate_limits": {"seven_day": {"used_percentage": 96, "resets_at": 2000300000}}},
                                {"rate_limits": {"seven_day": {"used_percentage": 4, "resets_at": 2000904800}}})
        self.assertEqual(rec["seven_day"], {"used_percentage": 4, "resets_at": 2000904800})
        # and a session still holding the old window does not bring it back
        rec = self.run_sessions({"rate_limits": {"seven_day": {"used_percentage": 4, "resets_at": 2000904800}}},
                                {"rate_limits": {"seven_day": {"used_percentage": 96, "resets_at": 2000300000}}})
        self.assertEqual(rec["seven_day"], {"used_percentage": 4, "resets_at": 2000904800})

    def test_window_past_its_reset_is_not_kept(self):
        rec = self.run_sessions({"rate_limits": {"five_hour": {"used_percentage": 70, "resets_at": 1000},
                                                 "seven_day": {"used_percentage": 50, "resets_at": 2000300000}}},
                                {"rate_limits": {"seven_day": {"used_percentage": 51, "resets_at": 2000300000}}})
        self.assertNotIn("five_hour", rec)
        self.assertNotIn("five_hour", rec["rate_limits"])

    def test_usage_view_rows_labels_and_order(self):
        now = 1000000
        rec = {"updated": now - 180, "rate_limits": {
            "seven_day_opus": {"used_percentage": 5, "resets_at": now + 50},
            "spend_limit": {"used_percentage": 24.8, "resets_at": now + 90, "used_usd": 12.4, "limit_usd": 50,
                            "period": "monthly"},
            "seven_day": {"used_percentage": 22, "resets_at": now + 70},
            "five_hour": {"used_percentage": 37, "resets_at": now + 60}}}
        u = dashboard.usage_view(rec, now)
        self.assertTrue(u["available"])
        self.assertEqual(u["age"], 180)
        self.assertFalse(u["stale"])
        self.assertEqual([r["key"] for r in u["rows"]], ["five_hour", "seven_day", "spend_limit", "seven_day_opus"])
        labels = [(r["label"], r["sub"]) for r in u["rows"]]
        self.assertEqual(labels, [("Current session", None), ("Weekly limits", "All models"),
                                  ("Spend limit", "$12.40 of $50.00 this month"), ("Seven day opus", None)])
        self.assertEqual(u["rows"][0]["used_percentage"], 37)
        self.assertFalse(any(r["expired"] for r in u["rows"]))

    def test_usage_view_expired_stale_and_legacy_record(self):
        now = 1000000
        u = dashboard.usage_view({"updated": now - 31 * 60, "five_hour": {"used_percentage": 90, "resets_at": now - 1},
                                  "seven_day": {"used_percentage": 40, "resets_at": now + 10}}, now)
        self.assertTrue(u["stale"])
        self.assertIn("status line", u["stale_note"])
        first = u["rows"][0]
        self.assertTrue(first["expired"])
        self.assertIsNone(first["used_percentage"])  # the old figure is not shown
        self.assertEqual(u["rows"][1]["used_percentage"], 40)

    def test_usage_view_not_available(self):
        for rec in (None, {}, {"updated": 5, "rate_limits": {}}):
            u = dashboard.usage_view(rec, 1000)
            self.assertFalse(u["available"])
            self.assertEqual(u["rows"], [])
            self.assertIn("statusline.py", u["hint"])


class BrandTest(unittest.TestCase):
    """4.3 S004 (OWNER-UX § 6c): the compact text logo heads the screen; `?` shows the logo, version, author."""

    def test_compact_logo_is_one_short_ascii_line(self):
        self.assertLessEqual(len(dashboard.LOGO_LINE), 24)
        self.assertTrue(dashboard.LOGO_LINE.isascii())
        self.assertIn("LOOPSTER", dashboard.LOGO_LINE)
        import status
        self.assertEqual(status.LOGO_LINE, dashboard.LOGO_LINE)

    def test_help_view_has_logo_credit_and_every_key(self):
        with mock.patch.dict(os.environ, {"NO_COLOR": "1"}):
            text = "\n".join(dashboard.help_lines())
        self.assertIn("|____\\___/", text)
        self.assertIn("Loopster", text)
        self.assertIn("by " + dashboard.AUTHOR, text)
        for key in ("p", "e", "?", "q  Ctrl-C"):
            self.assertIn("  %-20s " % key, text)

    def test_version_flag_names_loopster_and_author(self):
        r = subprocess.run([sys.executable, "-B", str(KIT / "dashboard.py"), "--version"],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.startswith("Loopster "), r.stdout)
        self.assertIn("by " + dashboard.AUTHOR, r.stdout)


if __name__ == "__main__":
    unittest.main()
