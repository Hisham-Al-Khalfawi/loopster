"""Launcher (--start/--stop/--status) without a real tmux session: refusal and stopped paths."""
import contextlib
import io
import os
import shutil
import socket
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import loop_web  # noqa: E402


class LauncherTest(unittest.TestCase):
    def setUp(self):
        self.state = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.state)
        for p in (mock.patch.dict(os.environ, {"LOOP_WEB_STATE": self.state}),
                  mock.patch.object(loop_web, "session_exists", return_value=False)):
            p.start()
            self.addCleanup(p.stop)

    def run_main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = loop_web.main(list(argv))
        return code, out.getvalue()

    def test_start_refuses_held_port(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            port = s.getsockname()[1]
            with mock.patch.object(loop_web, "_tmux") as tmux:
                code, out = self.run_main("--start", "--port", str(port))
        self.assertEqual(code, 1)
        self.assertIn("port %d is already in use" % port, out)
        tmux.assert_not_called()
        self.assertEqual(os.listdir(self.state), [])

    def test_status_stopped(self):
        code, out = self.run_main("--status")
        self.assertEqual(code, 3)
        self.assertIn("stopped", out)

    def test_stale_pid_is_not_running(self):
        with open(os.path.join(self.state, "loop-web.pid"), "w", encoding="utf-8") as f:
            f.write("%d 8799\n" % os.getpid())  # alive, but not a loop_web.py server
        with mock.patch.object(loop_web, "_is_server", return_value=False):
            self.assertEqual(self.run_main("--status")[0], 3)

    def test_stop_never_ends_another_state_folders_session(self):
        calls = []

        def tmux(*args):
            calls.append(args[0])
            out = "/somewhere/else\n" if args[0] == "display-message" else ""
            return loop_web.subprocess.CompletedProcess(args, 0, out, "")

        with mock.patch.object(loop_web, "session_exists", return_value=True), \
                mock.patch.object(loop_web, "_tmux", side_effect=tmux):
            code, out = self.run_main("--stop")
        self.assertEqual(code, 1)
        self.assertIn("another state folder", out)
        self.assertNotIn("kill-session", calls)
        calls.clear()
        with mock.patch.object(loop_web, "session_exists", return_value=True), \
                mock.patch.object(loop_web, "_tmux", side_effect=lambda *a: loop_web.subprocess.CompletedProcess(
                    a, 0, self.state + "\n" if a[0] == "display-message" else "", "")) as t:
            self.assertEqual(self.run_main("--stop")[0], 0)
        self.assertIn("kill-session", [c[0][0] for c in t.call_args_list])

    def test_urls_name_the_real_user_and_host(self):
        text = loop_web.urls(8765)
        self.assertIn("http://127.0.0.1:8765/", text)
        self.assertIn("ssh -L 8765:127.0.0.1:8765 %s@%s" % (loop_web.getpass.getuser(), socket.gethostname()), text)

    def test_ssh_hint_and_port_come_from_the_config(self):
        cfg = os.path.join(self.state, "config.env")
        with open(cfg, "w", encoding="utf-8") as f:
            f.write("LOOP_SSH_HINT=me@example.org\nLOOP_WEB_PORT=9123\n")
        with mock.patch.dict(os.environ, {"LOOP_CONFIG": cfg}):
            os.environ.pop("LOOP_SSH_HINT", None)
            os.environ.pop("LOOP_WEB_PORT", None)
            self.assertIn("ssh -L 9123:127.0.0.1:9123 me@example.org", loop_web.urls(9123))
            self.assertEqual(loop_web.default_port(), 9123)
        with mock.patch.dict(os.environ, {"LOOP_CONFIG": ""}):
            os.environ.pop("LOOP_WEB_PORT", None)
            self.assertEqual(loop_web.default_port(), 8765)

    def test_kit_home_follows_the_resolver(self):
        with mock.patch.dict(os.environ, {"LOOP_KIT_HOME": self.state}):
            os.environ.pop("LOOP_WEB_STATE", None)
            self.assertEqual(loop_web.state_dir(), os.path.join(self.state, "web", "state"))


if __name__ == "__main__":
    unittest.main()
