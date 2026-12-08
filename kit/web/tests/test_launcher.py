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
import server as web_server  # noqa: E402


class LauncherTest(unittest.TestCase):
    def setUp(self):
        self.state = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.state)
        for p in (mock.patch.dict(os.environ, {"LOOPSTER_WEB_STATE": self.state}),
                  mock.patch.object(web_server, "session_exists", return_value=False)):
            p.start()
            self.addCleanup(p.stop)

    def run_main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = web_server.main(list(argv))
        return code, out.getvalue()

    def test_start_refuses_held_port(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            port = s.getsockname()[1]
            with mock.patch.object(web_server, "_tmux") as tmux:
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
            f.write("%d 8799\n" % os.getpid())  # alive, but not a server.py server
        with mock.patch.object(web_server, "_is_server", return_value=False):
            self.assertEqual(self.run_main("--status")[0], 3)

    def test_stop_never_ends_another_state_folders_session(self):
        calls = []

        def tmux(*args):
            calls.append(args[0])
            out = "/somewhere/else\n" if args[0] == "display-message" else ""
            return web_server.subprocess.CompletedProcess(args, 0, out, "")

        with mock.patch.object(web_server, "session_exists", return_value=True), \
                mock.patch.object(web_server, "_tmux", side_effect=tmux):
            code, out = self.run_main("--stop")
        self.assertEqual(code, 1)
        self.assertIn("another state folder", out)
        self.assertNotIn("kill-session", calls)
        calls.clear()
        with mock.patch.object(web_server, "session_exists", return_value=True), \
                mock.patch.object(web_server, "_tmux", side_effect=lambda *a: web_server.subprocess.CompletedProcess(
                    a, 0, self.state + "\n" if a[0] == "display-message" else "", "")) as t:
            self.assertEqual(self.run_main("--stop")[0], 0)
        self.assertIn("kill-session", [c[0][0] for c in t.call_args_list])

    def test_urls_name_the_real_user_and_host(self):
        text = web_server.urls(8765)
        self.assertIn("http://127.0.0.1:8765/", text)
        self.assertIn("ssh -L 8765:127.0.0.1:8765 %s@%s" % (web_server.getpass.getuser(), socket.gethostname()), text)

    def test_ssh_hint_and_port_come_from_the_config(self):
        cfg = os.path.join(self.state, "config.env")
        with open(cfg, "w", encoding="utf-8") as f:
            f.write("LOOPSTER_SSH_HINT=me@example.org\nLOOPSTER_WEB_PORT=9123\n")
        with mock.patch.dict(os.environ, {"LOOPSTER_CONFIG": cfg}):
            os.environ.pop("LOOPSTER_SSH_HINT", None)
            os.environ.pop("LOOPSTER_WEB_PORT", None)
            self.assertIn("ssh -L 9123:127.0.0.1:9123 me@example.org", web_server.urls(9123))
            self.assertEqual(web_server.default_port(), 9123)
        with mock.patch.dict(os.environ, {"LOOPSTER_CONFIG": ""}):
            os.environ.pop("LOOPSTER_WEB_PORT", None)
            self.assertEqual(web_server.default_port(), 8765)

    def test_kit_home_follows_the_resolver(self):
        with mock.patch.dict(os.environ, {"LOOPSTER_HOME": self.state}):
            os.environ.pop("LOOPSTER_WEB_STATE", None)
            self.assertEqual(web_server.state_dir(), os.path.join(self.state, "web", "state"))


if __name__ == "__main__":
    unittest.main()


class RenamedServerTest(unittest.TestCase):
    """RENAME.md §§ 3, 6.2 item 7, 8: a server started before 4.9 (`loop-web.pid`, tmux `loop-web`) is still found,
    and setup restarts it as `loopster-web` with the same choices; `web/loop_web.py` runs server.py."""

    def setUp(self):
        self.state = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.state)
        p = mock.patch.dict(os.environ, {"LOOPSTER_WEB_STATE": self.state})
        p.start()
        self.addCleanup(p.stop)

    def put(self, name, text="4321 8799\n"):
        with open(os.path.join(self.state, name), "w") as f:
            f.write(text)

    def test_old_pid_file_is_read(self):
        self.put("loop-web.pid")
        with mock.patch.object(web_server, "_is_server", return_value=True):
            self.assertEqual(web_server.server_state(), (4321, 8799))
        self.put("loopster-web.pid", "4400 8800\n")
        with mock.patch.object(web_server, "_is_server", return_value=True):
            self.assertEqual(web_server.server_state(), (4400, 8800))

    def test_server_cmd_matches_new_and_old_names(self):
        self.assertTrue(web_server.SERVER_CMD.search("python3 -B /k/loopster/web/server.py --port 8765"))
        self.assertTrue(web_server.SERVER_CMD.search("python3 -B /k/loop-kit/web/loop_web.py --port 8765"))
        self.assertFalse(web_server.SERVER_CMD.search("python3 /srv/app/server.py"))

    def test_restart_renamed_reuses_the_old_choices(self):
        self.put("loop-web.pid")
        argv = ["python3", "-B", "/k/web/loop_web.py", "--port", "8799", "--pid-file", "x", "--log", "y",
                "--read-only", "--root", "/r1", "--root", "/r2", "--hub"]
        with mock.patch.object(web_server, "server_state", return_value=(4321, 8799)), \
                mock.patch.object(web_server, "_cmdline", return_value=argv), \
                mock.patch.object(web_server, "stop", return_value=0) as stop, \
                mock.patch.object(web_server, "start", return_value=0) as start:
            self.assertEqual(web_server.main(["--restart-renamed"]), 0)
        stop.assert_called_once_with()
        start.assert_called_once_with(8799, ["/r1", "/r2"], True, "")

    def test_restart_renamed_without_an_old_server_does_nothing(self):
        with mock.patch.object(web_server, "stop") as stop, mock.patch.object(web_server, "start") as start:
            self.assertEqual(web_server.main(["--restart-renamed"]), 0)
            self.put("loop-web.pid")
            with mock.patch.object(web_server, "server_state", return_value=None):
                self.assertEqual(web_server.main(["--restart-renamed"]), 0)
        stop.assert_not_called()
        start.assert_not_called()
        self.assertFalse(os.path.exists(os.path.join(self.state, "loop-web.pid")))

    def test_old_script_runs_the_server(self):
        import subprocess
        web = os.path.dirname(os.path.abspath(web_server.__file__))
        home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, home)
        env = dict(os.environ, LOOPSTER_HOME=home)
        r = subprocess.run([sys.executable, "-B", os.path.join(web, "loop_web.py"), "--token"], env=env,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("loopster web: stopped", r.stdout)
        self.assertIn('"loop_web.py" is now "server.py"', r.stderr)
