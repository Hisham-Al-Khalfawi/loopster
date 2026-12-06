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
            env = dict(os.environ, LOOP_PLAN_USAGE=out, LOOP_CONFIG=os.path.join(d, "none.env"))
            data = {"rate_limits": {"five_hour": {"used_percentage": 12}}, "model": {"display_name": "M"}}
            r = subprocess.run([sys.executable, "-B", str(KIT / "statusline.py")], input=json.dumps(data),
                               capture_output=True, text=True, encoding="utf-8", env=env)
            self.assertEqual(r.stdout.strip(), "M · 5h 12%")
            self.assertEqual(json.load(open(out, encoding="utf-8"))["five_hour"]["used_percentage"], 12)
        src = (KIT / "statusline.py").read_text(encoding="utf-8")
        self.assertIn("loop_os.replace(src, dst)", src)
        self.assertIn("_replace(tmp, OUT)", src)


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
