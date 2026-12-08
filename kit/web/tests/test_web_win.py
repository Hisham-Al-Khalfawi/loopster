"""server.py on Windows (WINDOWS § 5.8), run on any OS through forced os_compat.IS_WINDOWS and patched seams:
detached start without tmux, pid file with creation time, stop, token ACL, runner.pid, discovery."""
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server as web_server  # noqa: E402
import os_compat  # noqa: E402


def quiet(fn, *a, **kw):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = fn(*a, **kw)
    return code, out.getvalue()


class WinBase(unittest.TestCase):
    def setUp(self):
        self.state = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.state)
        for p in (mock.patch.dict(os.environ, {"LOOPSTER_WEB_STATE": self.state}),
                  mock.patch.object(os_compat, "IS_WINDOWS", True)):
            p.start()
            self.addCleanup(p.stop)


class WinLauncherTest(WinBase):
    def test_no_tmux_on_windows(self):
        with mock.patch.object(web_server, "_tmux", side_effect=AssertionError("tmux called")):
            self.assertFalse(web_server.session_exists())
            self.assertEqual(quiet(web_server.status)[0], 3)

    def test_server_state_checks_pid_and_creation_time(self):
        with open(os.path.join(self.state, "loop-web.pid"), "w", encoding="utf-8") as f:
            f.write("4242 8799 1234567\n")
        seen = []

        def alive(pid, created=None):
            seen.append((pid, created))
            return created == 1234567

        with mock.patch.object(os_compat, "pid_alive", side_effect=alive):
            self.assertEqual(web_server.server_state(), (4242, 8799))
        self.assertEqual(seen, [(4242, 1234567)])
        with mock.patch.object(os_compat, "pid_alive", return_value=False):
            self.assertIsNone(web_server.server_state())

    def test_start_spawns_a_detached_child_and_waits_for_the_pid_file(self):
        calls = []
        pid_file = os.path.join(self.state, "loop-web.pid")

        def popen(cmd, **kw):
            calls.append((cmd, kw))
            with open(pid_file, "w", encoding="utf-8") as f:
                f.write("4242 8799 99\n")
            return mock.Mock(pid=4242, poll=mock.Mock(return_value=None))

        with mock.patch.object(subprocess, "Popen", side_effect=popen), \
                mock.patch.object(web_server, "_tmux", side_effect=AssertionError("tmux called")), \
                mock.patch.object(web_server, "port_free", return_value=True), \
                mock.patch.object(web_server, "restrict_acl", return_value=True) as acl, \
                mock.patch.object(os_compat, "pid_alive", return_value=True):
            code, out = quiet(web_server.start, 8799, None)
        self.assertEqual(code, 0, out)
        self.assertIn("started (pid 4242", out)
        self.assertNotIn("tmux", out)
        cmd, kw = calls[0]
        flags = web_server.DETACHED_PROCESS | web_server.CREATE_NEW_PROCESS_GROUP | web_server.CREATE_NO_WINDOW
        self.assertEqual(kw["creationflags"], flags)
        self.assertEqual(kw["stdin"], subprocess.DEVNULL)
        self.assertTrue(kw.get("close_fds"))
        self.assertEqual(cmd[0], sys.executable)
        self.assertIn("--pid-file", cmd)
        self.assertIn("--log", cmd)
        self.assertNotIn("env", cmd[:1])
        self.assertTrue(acl.called)  # the token file got its owner-only ACL

    def test_start_reports_a_child_that_exits(self):
        with mock.patch.object(subprocess, "Popen", return_value=mock.Mock(pid=1, poll=mock.Mock(return_value=2))), \
                mock.patch.object(web_server, "port_free", return_value=True), \
                mock.patch.object(web_server, "restrict_acl", return_value=True):
            code, out = quiet(web_server.start, 8799, None)
        self.assertEqual(code, 1)
        self.assertIn("did not start", out)
        self.assertFalse(os.path.exists(os.path.join(self.state, "token")))

    def test_stop_terminates_the_recorded_server(self):
        with open(os.path.join(self.state, "loop-web.pid"), "w", encoding="utf-8") as f:
            f.write("4242 8799 99\n")
        alive = [True]
        with mock.patch.object(os_compat, "pid_alive", side_effect=lambda p, created=None: alive[0]), \
                mock.patch.object(web_server.os, "kill", side_effect=lambda p, s: alive.__setitem__(0, False)) as kill, \
                mock.patch.object(web_server, "_tmux", side_effect=AssertionError("tmux called")):
            code, out = quiet(web_server.stop)
        self.assertEqual((code, out.strip()), (0, "loopster web: stopped"))
        self.assertEqual(kill.call_args[0][0], 4242)
        self.assertFalse(os.path.exists(os.path.join(self.state, "loop-web.pid")))

    def test_pid_line_records_the_creation_time(self):
        with mock.patch.object(os_compat, "_win_process_created", return_value=777):
            self.assertEqual(web_server.pid_line(4242, 8799), "4242 8799 777\n")
        with mock.patch.object(os_compat, "IS_WINDOWS", False):
            self.assertEqual(web_server.pid_line(4242, 8799), "4242 8799\n")


class TokenAclTest(WinBase):
    def test_windows_token_file_gets_an_owner_only_acl(self):
        runs = []

        def run(cmd, **kw):
            runs.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        path = os.path.join(self.state, "token")
        with mock.patch.object(web_server.subprocess, "run", side_effect=run), \
                mock.patch.object(os_compat, "user_name", return_value="alice"):
            web_server.write_token(path, "secret-value")
        self.assertEqual(web_server.read_token(path), "secret-value")
        self.assertEqual(len(runs), 1)
        cmd = runs[0]
        self.assertEqual(cmd[0], "icacls")
        self.assertIn("/inheritance:r", cmd)
        self.assertIn("alice:(R,W)", cmd)
        self.assertNotIn("secret-value", " ".join(cmd))
        self.assertTrue(cmd[1].endswith(".tmp"))  # restricted before the token is written into it

    def test_failed_acl_removes_the_file(self):
        path = os.path.join(self.state, "token")
        with mock.patch.object(web_server.subprocess, "run",
                               return_value=subprocess.CompletedProcess([], 5, "", "denied")):
            with self.assertRaises(OSError):
                web_server.write_token(path, "secret-value")
        self.assertEqual(os.listdir(self.state), [])

    def test_posix_token_file_is_0600_without_icacls(self):
        path = os.path.join(self.state, "token")
        with mock.patch.object(os_compat, "IS_WINDOWS", False), \
                mock.patch.object(web_server.subprocess, "run", side_effect=AssertionError("icacls")):
            web_server.write_token(path, "x")
        if os.name != "nt":
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)


class WinRunnerAndDiscoveryTest(WinBase):
    def make_platform(self, base, name, script="runner.ps1"):
        root = os.path.join(base, name)
        os.makedirs(os.path.join(root, "loopster", ".state"))
        open(os.path.join(root, "loopster", script), "w", encoding="utf-8").close()
        return root

    def test_runner_active_reads_runner_pid_and_never_probes_the_lock(self):
        root = self.make_platform(self.state, "acme-shop")
        plat = web_server.Platform(root, ["scan"])
        with mock.patch.object(web_server.S, "runner_active", side_effect=AssertionError("lock probed")), \
                mock.patch.object(os_compat, "lock_probe", side_effect=AssertionError("lock probed")):
            self.assertFalse(plat.runner_active())  # no runner.pid
            with open(os.path.join(root, "loopster", ".state", "runner.pid"), "w", encoding="utf-8") as f:
                f.write("pid=4242\ncreated=1234567\n")
            with mock.patch.object(os_compat, "pid_alive", side_effect=lambda p, created=None:
                                   (p, created) == (4242, 1234567)):
                self.assertTrue(plat.runner_active())
            with mock.patch.object(os_compat, "pid_alive", return_value=False):
                self.assertFalse(plat.runner_active())

    def test_discovery_uses_roots_and_scheduled_tasks_not_tmux_or_cron(self):
        roots = os.path.join(self.state, "roots")
        a = self.make_platform(roots, "acme-shop")
        b = self.make_platform(os.path.join(self.state, "elsewhere"), "acme-api", "runner.sh")
        cmds = []

        def run(cmd):
            cmds.append(cmd[0])
            if cmd[0] in ("tmux", "crontab"):
                raise AssertionError(cmd[0])
            return b + "\r\n\r\n"

        with mock.patch.dict(os.environ, {"LOOPSTER_WEB_ROOTS": roots}), \
                mock.patch.object(web_server, "_run", side_effect=run):
            found = web_server.Registry().discover()
        self.assertEqual(found, {os.path.realpath(a): ["scan"], os.path.realpath(b): ["task"]})
        self.assertEqual(cmds, ["powershell"])

    def test_task_roots_parse_descriptions(self):
        self.assertEqual(web_server.task_roots("C:\\src\\acme-shop\r\n\r\nnot a path\n/x/y\n"),
                         ["C:\\src\\acme-shop", "/x/y"])


if __name__ == "__main__":
    unittest.main()
