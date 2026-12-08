"""os_compat: the OS seams of the kit's Python tools (WINDOWS.md § 5), POSIX and Windows branches.

The Windows branches run here with os_compat.IS_WINDOWS forced on and the Windows APIs (msvcrt, ctypes
kernel32 calls) replaced by fakes; the POSIX branches run for real."""
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT))
import os_compat  # noqa: E402


class FakeMsvcrt:
    """msvcrt.locking on byte 0, shared by every fd that names the same file (like LockFile)."""
    LK_UNLCK, LK_LOCK, LK_NBLCK = 0, 1, 2

    def __init__(self):
        self.held = {}          # (dev, ino) -> fd
        self.calls = []

    def locking(self, fd, mode, nbytes):
        assert nbytes == 1 and os.lseek(fd, 0, os.SEEK_CUR) == 0, "lock must cover byte 0"
        self.calls.append(mode)
        st = os.fstat(fd)
        key = (st.st_dev, st.st_ino)
        if mode == self.LK_UNLCK:
            if self.held.get(key) != fd:
                raise PermissionError(13, "not locked")
            del self.held[key]
            return
        if key in self.held:
            raise OSError(36, "Resource deadlock avoided")
        self.held[key] = fd


class WindowsCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        self.ms = FakeMsvcrt()
        patches = [mock.patch.object(os_compat, "IS_WINDOWS", True),
                   mock.patch.object(os_compat, "_msvcrt", lambda: self.ms),
                   mock.patch.object(os_compat, "_fcntl", self._no_fcntl)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    @staticmethod
    def _no_fcntl():
        raise AssertionError("fcntl used on the Windows path")


class TestWindowsLocks(WindowsCase):
    def test_lock_takes_byte0_and_releases(self):
        p = self.d / "x.lock"
        with os_compat.lock(p) as a:
            self.assertTrue(a.ok)
            self.assertTrue(os_compat.lock_probe(p))
            with os_compat.lock(p, wait=0) as b:
                self.assertFalse(b.ok)
        self.assertFalse(os_compat.lock_probe(p))
        self.assertEqual(self.ms.held, {})
        self.assertIn(FakeMsvcrt.LK_NBLCK, self.ms.calls)
        self.assertIn(FakeMsvcrt.LK_UNLCK, self.ms.calls)

    def test_wait_gives_up_after_the_wait(self):
        p = self.d / "w.lock"
        with os_compat.lock(p), mock.patch.object(os_compat, "LOCK_POLL", 0.01):
            with os_compat.lock(p, wait=0.05) as b:
                self.assertFalse(b.ok)

    def test_blocking_wait_takes_it_once_released(self):
        p = self.d / "b.lock"
        a = os_compat.lock(p).__enter__()
        threading.Timer(0.1, a.__exit__, (None, None, None)).start()
        with mock.patch.object(os_compat, "LOCK_POLL", 0.01), os_compat.lock(p) as b:
            self.assertTrue(b.ok)

    def test_probe_of_missing_file_is_free_and_does_not_create_it(self):
        p = self.d / "none.lock"
        self.assertFalse(os_compat.lock_probe(p))
        self.assertFalse(p.exists())


class TestWindowsPids(WindowsCase):
    def test_pid_alive_uses_open_process_never_os_kill(self):
        with mock.patch.object(os_compat, "_win_pid_alive", side_effect=lambda pid: pid == 42), \
                mock.patch.object(os_compat.os, "kill", side_effect=AssertionError("os.kill on Windows")):
            self.assertTrue(os_compat.pid_alive(42))
            self.assertTrue(os_compat.pid_alive("42"))
            self.assertFalse(os_compat.pid_alive(43))
            self.assertFalse(os_compat.pid_alive(0))
            self.assertFalse(os_compat.pid_alive("x"))

    def test_created_time_must_match(self):
        with mock.patch.object(os_compat, "_win_pid_alive", return_value=True), \
                mock.patch.object(os_compat, "_win_process_created", return_value=133_000_000_000_000_000):
            self.assertTrue(os_compat.pid_alive(7, created=133_000_000_000_000_000))
            self.assertTrue(os_compat.pid_alive(7, created="133000000000005000"))   # within 1 ms
            self.assertFalse(os_compat.pid_alive(7, created=132_000_000_000_000_000))  # pid reused
            self.assertTrue(os_compat.pid_alive(7, created="junk"))                    # unreadable: pid only

    def test_created_unknown_counts_as_reused(self):
        with mock.patch.object(os_compat, "_win_pid_alive", return_value=True), \
                mock.patch.object(os_compat, "_win_process_created", return_value=None):
            self.assertFalse(os_compat.pid_alive(7, created=5))


class TestWindowsFiles(WindowsCase):
    def test_replace_retries_permission_error_then_succeeds(self):
        src, dst = self.d / "a", self.d / "b"
        src.write_bytes(b"x")
        real = os.replace
        seen = []

        def flaky(s, d):
            seen.append(1)
            if len(seen) < 3:
                raise PermissionError(13, "in use")
            real(s, d)
        with mock.patch.object(os_compat.os, "replace", flaky), mock.patch.object(os_compat, "REPLACE_DELAY", 0):
            os_compat.replace(src, dst)
        self.assertEqual(len(seen), 3)
        self.assertEqual(dst.read_bytes(), b"x")

    def test_replace_gives_up_after_the_retries(self):
        with mock.patch.object(os_compat.os, "replace", side_effect=PermissionError(13, "in use")) as r, \
                mock.patch.object(os_compat, "REPLACE_DELAY", 0):
            with self.assertRaises(PermissionError):
                os_compat.replace(self.d / "a", self.d / "b")
        self.assertEqual(r.call_count, os_compat.REPLACE_TRIES)

    def test_private_file_leaves_modes_alone(self):
        p = self.d / "f"
        p.write_text("x", encoding="utf-8")
        before = p.stat().st_mode
        with mock.patch.object(os_compat.os, "chmod", side_effect=AssertionError("chmod on Windows")):
            os_compat.private_file(p)
            fd = os.open(p, os.O_RDONLY)
            try:
                os_compat.private_file(fd)
            finally:
                os.close(fd)
        self.assertEqual(p.stat().st_mode, before)

    def test_utf8_stdio_reconfigures_pipes_not_consoles(self):
        class S(io.TextIOWrapper):
            def __init__(self, tty):
                super().__init__(io.BytesIO(), encoding="cp1252")
                self.tty = tty

            def isatty(self):
                return self.tty
        pipe, console = S(False), S(True)
        os_compat.utf8_stdio((pipe, console))
        self.assertEqual(pipe.encoding.lower().replace("-", ""), "utf8")
        self.assertEqual(console.encoding, "cp1252")
        pipe.write("· — ×")
        pipe.flush()
        self.assertEqual(pipe.buffer.getvalue().decode("utf-8"), "· — ×")

    def test_user_name_without_pwd(self):
        with mock.patch.object(os_compat.getpass, "getuser", return_value="winuser"):
            self.assertEqual(os_compat.user_name(), "winuser")


@unittest.skipIf(os.name == "nt", "POSIX only: os.kill(pid, 0) on Windows sends CTRL_C_EVENT to the test run")
class TestPosix(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)
        p = mock.patch.object(os_compat, "IS_WINDOWS", False)
        p.start()
        self.addCleanup(p.stop)

    def test_lock_is_flock_seen_by_another_process(self):
        p = self.d / ".lock"
        with os_compat.lock(p) as a:
            self.assertTrue(a.ok)
            r = subprocess.run(["flock", "-n", str(p), "true"])
            self.assertNotEqual(r.returncode, 0)
        self.assertEqual(subprocess.run(["flock", "-n", str(p), "true"]).returncode, 0)

    def test_probe_sees_a_flock_holder(self):
        p = self.d / ".lock"
        p.touch()
        holder = subprocess.Popen([sys.executable, "-c", "import fcntl, sys, time; f = open(sys.argv[1]); "
                                   "fcntl.flock(f, fcntl.LOCK_EX); print('held', flush=True); time.sleep(5)",
                                   str(p)], stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "held")
            self.assertTrue(os_compat.lock_probe(p))
        finally:
            holder.kill()
            holder.wait()
            holder.stdout.close()
        self.assertFalse(os_compat.lock_probe(p))

    def test_pid_alive_posix(self):
        self.assertTrue(os_compat.pid_alive(os.getpid()))
        child = subprocess.Popen(["true"])
        child.wait()
        self.assertFalse(os_compat.pid_alive(child.pid))
        self.assertFalse(os_compat.pid_alive(None))

    def test_write_text_is_lf_utf8_and_private_file_is_0600(self):
        p = self.d / "t.md"
        os_compat.write_text(p, "a · b\nc\n")
        self.assertEqual(p.read_bytes(), "a · b\nc\n".encode("utf-8"))
        os_compat.private_file(p)
        self.assertEqual(p.stat().st_mode & 0o777, 0o600)

    def test_utf8_stdio_is_a_no_op_on_posix(self):
        s = io.TextIOWrapper(io.BytesIO(), encoding="latin-1")
        os_compat.utf8_stdio((s,))
        self.assertEqual(s.encoding, "latin-1")


class TestToolsUseTheSeams(WindowsCase):
    """controls.py runs its Windows paths through os_compat: no fcntl import, no os.kill probe."""

    def test_controls_imports_without_fcntl(self):
        r = subprocess.run([sys.executable, "-B", "-c",
                            "import sys; sys.modules['fcntl'] = None; sys.path.insert(0, sys.argv[1]);"
                            "import controls, status, metrics; print('ok')", str(KIT)],
                           capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "ok", r.stderr)

    def test_runner_active_windows_is_a_lock_probe(self):
        import controls
        loop = self.d / "loopster"
        (loop / ".lock.d").mkdir(parents=True)
        (loop / ".lock.d" / "pid").write_text(str(os.getpid()), encoding="utf-8")
        self.assertFalse(controls.runner_active(loop))       # .lock.d is POSIX only
        with os_compat.lock(loop / ".lock"):
            self.assertTrue(controls.runner_active(loop))
        self.assertFalse(controls.runner_active(loop))

    def test_overlay_write_and_lock_on_windows(self):
        import controls
        loop = self.d / "loopster"
        with mock.patch.object(os_compat.os, "replace", wraps=os.replace) as rep:
            controls._atomic_write(loop / ".state" / "controls.json", {"a": "·"})
        self.assertTrue(rep.called)
        raw = (loop / ".state" / "controls.json").read_bytes()
        self.assertNotIn(b"\r", raw)
        self.assertEqual(json.loads(raw.decode("utf-8")), {"a": "·"})
        with controls._Locked(loop):
            self.assertTrue(os_compat.lock_probe(loop / ".state" / "controls.lock"))
        self.assertFalse(os_compat.lock_probe(loop / ".state" / "controls.lock"))

    def test_raw_opens_are_binary_on_windows(self):
        """os.open defaults to text mode on Windows (the CRT turns LF into CRLF on write): every os.open
        that writes data adds os_compat.O_BINARY (0 on POSIX)."""
        import controls
        sys.path.insert(0, str(KIT / "web"))
        import server as web_server
        mark, real_open, seen = 1 << 29, os.open, []

        def rec(path, flags, *a):
            seen.append((Path(path).name, bool(flags & mark)))
            return real_open(path, flags & ~mark, *a)
        loop = self.d / "loopster"
        (loop / ".state").mkdir(parents=True)
        env = {"LOOPSTER_WEB_STATE": str(self.d / "web"), "LOOPSTER_CONTROLS_ACTOR": "tester"}
        (self.d / "web").mkdir()
        with mock.patch.object(os_compat, "O_BINARY", mark), mock.patch.object(os, "open", rec), \
                mock.patch.dict(os.environ, env), mock.patch.object(web_server, "restrict_acl", lambda p: True):
            controls.audit(loop, "set", "K", None, "v")
            controls.policy_audit("K", None, "v")
            web_server.write_token(str(self.d / "web" / "token"), "abc")
        writes = [n for n, b in seen if not n.endswith(".lock")]
        self.assertTrue(writes)
        self.assertEqual([n for n, b in seen if not b and not n.endswith(".lock")], [], seen)


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------------------------------------- status facts

def no_bash(real_run):
    def run(cmd, *a, **kw):
        if cmd[0] == "bash":
            raise AssertionError("bash called")
        return real_run(cmd, *a, **kw)
    return run


class StatusFactsFixture(unittest.TestCase):
    """A git repository with a loopster/ folder; lib.sh is the kit's own, sourced with LOOPSTER_DIR set."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        self.loop = self.repo / "loopster"
        (self.loop / ".state").mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.git_dir = self.repo / ".git"
        with open(self.loop / "TASKS.md", "w", encoding="utf-8", newline="\n") as f:  # LF on Windows too
            f.write("<!-- program: demo-prog -->\n# Tasks\n\n## T1\n\n- [x] **S001** done\n- [ ] **S002** next\n")
        a = self.loop / "autostart.sh"
        a.write_text("#!/usr/bin/env bash\necho 'autostart: off (no crontab line)'\necho second\n", encoding="utf-8")
        a.chmod(0o755)
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("REPO_ROOT", "LOOPSTER_OWNER_QUEUE", "LOOPSTER_NO_FLOCK", "LOOPSTER_DIR")}
        self.env["LOOPSTER_DIR"] = str(self.loop)

    def write(self, rel, text):
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="\n") as f:  # LF on Windows (Path.write_text(newline=) is 3.10+)
            f.write(text)

    def bash(self, func="status_facts"):
        r = subprocess.run(["bash", "-c", '. "$1/lib.sh"; ' + func, "_", str(KIT)],
                           capture_output=True, text=True, env=self.env, timeout=30)
        return r.stdout

    def py_facts(self):
        out = io.StringIO()
        with mock.patch.object(os_compat, "IS_WINDOWS", False):
            os_compat.status_facts(self.loop, env=self.env, out=out)
        return out.getvalue()

    def same(self):
        b = self.bash()
        self.assertTrue(b.startswith("stop flag: "), b)
        self.assertEqual(self.py_facts(), b)
        return b

    def hold_lock(self):
        fd = os.open(self.loop / ".lock", os.O_RDWR | os.O_CREAT, 0o600)
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX)
        self.addCleanup(self._close, fd)
        return fd

    @staticmethod
    def _close(fd):
        try:
            os.close(fd)
        except OSError:
            pass


@unittest.skipIf(os.name == "nt", "compares with lib.sh (POSIX)")
class TestStatusFactsMatchLibSh(StatusFactsFixture):
    def test_plain(self):
        b = self.same()
        self.assertIn("autostart: off (no crontab line)\n", b)
        self.assertIn("owner queue: 0 line(s)\n", b)

    def test_stop_flag_deferred_and_owner_queue(self):
        (self.git_dir / "loop-stop").write_text("", encoding="utf-8")
        self.write("loopster/TASKS.md", "<!-- program: demo-prog -->\n- [~] **S003** a\n- [~] **S004b** b\n- [ ] **S005** c\n")
        self.write("loopster/OWNER_QUEUE.md", "# Owner queue\nIntro\n- one\n- two\r\n-three\n- four")
        b = self.same()
        self.assertIn("stop flag: set\n", b)
        self.assertIn("deferred: 2 (S003 S004b)\n", b)
        self.assertIn("owner queue: 3 line(s)\n", b)

    def test_models_conf_moves_the_owner_queue(self):
        self.write("loopster/models.conf", "# models\nexport LOOPSTER_OWNER_QUEUE='docs/my queue.md'\nLOOPSTER_FABLE=1\n")
        self.write("docs/my queue.md", "- a\n- b\n")
        self.assertIn("owner queue: 2 line(s)\n", self.same())
        self.write("loopster/models.conf", 'LOOPSTER_OWNER_QUEUE="docs/q2.md"  # moved\n')
        self.write("docs/q2.md", "- x\n")
        self.assertIn("owner queue: 1 line(s)\n", self.same())

    def test_env_owner_queue_and_repo_root(self):
        self.env["LOOPSTER_OWNER_QUEUE"] = "env-q.md"
        self.write("env-q.md", "- a\n- b\n- c\n")
        self.assertIn("owner queue: 3 line(s)\n", self.same())

    def test_wait_file_kinds(self):
        self.hold_lock()
        for wait, want in [("kind=hold\nuntil=0\nreason=owner hold\n", "waiting: owner hold until released\n"),
                           ("kind=hold\n", "waiting: hold until released\n"),
                           ("kind=window\nuntil=1796160000\nreason=run window\n",
                            "waiting: run window until 2026-12-01 21:20 UTC\n"),
                           ("kind=guard\nuntil=soon\n", "waiting: guard (no end time)\n")]:
            self.write("loopster/.state/wait", wait)
            self.assertIn(want, self.same())

    def test_usage_limit_and_env_fault_log_tails(self):
        self.hold_lock()
        self.write("loopster/.state/wait", "kind=usage\nuntil=1796160000\n")
        log = ("[2026-12-01 10:00:00 UTC] --- iteration 3 ---\n"
               "[2026-12-01 10:00:05 UTC] account usage limit reached; waiting 42 min (until 10:47 UTC), then retrying step S002 (wait 1).\n")
        self.write("loopster/loopster.log", log)
        self.assertIn("waiting: usage limit until 10:47 UTC\n", self.same())
        self.write("loopster/loopster.log", log + "noise line\n[2026-12-01 10:48:00 UTC] environment fault (network: ECONNRESET (x)); "
                   "waiting 2 min (until 10:50 UTC), then retrying step S002 on opus-high (wait 2).\n")
        self.assertIn("waiting: environment fault (network) until 10:50 UTC\n", self.same())
        self.write("loopster/loopster.log", log + "[2026-12-01 10:51:00 UTC] --- iteration 4 ---\n")
        self.assertNotIn("waiting:", self.same())

    def test_no_runner_no_waiting(self):
        self.write("loopster/.state/wait", "kind=hold\n")
        self.write("loopster/loopster.log", "[2026-12-01 10:00:05 UTC] account usage limit reached; waiting 4 min (until 10:47 UTC).\n")
        self.assertNotIn("waiting:", self.same())

    def test_interrupted_step(self):
        self.write("loopster/.state/current", "program=demo-prog\nstep=S002\nt=1\n")
        self.assertIn("interrupted: S002 (resumes on the next start)\n", self.same())
        self.write("loopster/.state/current", "program=other\nstep=S002\n")
        self.assertNotIn("interrupted", self.same())
        self.write("loopster/.state/current", "program=demo-prog\nstep=S002\n")
        self.hold_lock()
        self.assertNotIn("interrupted", self.same())

    def test_missing_autostart_and_tasks(self):
        (self.loop / "autostart.sh").unlink()
        (self.loop / "TASKS.md").unlink()
        self.assertIn("autostart: unknown\ndeferred: 0\n", self.same())

    def test_runner_active_flock_and_pid_dir(self):
        def both():
            b = subprocess.run(["bash", "-c", '. "$1/lib.sh"; loop_runner_active', "_", str(KIT)],
                               env=self.env).returncode == 0
            with mock.patch.object(os_compat, "IS_WINDOWS", False):
                self.assertEqual(os_compat.runner_active(self.loop, env=self.env), b)
            return b
        self.assertFalse(both())
        fd = self.hold_lock()
        self.assertTrue(both())
        self._close(fd)
        self.assertFalse(both())
        self.env["LOOPSTER_NO_FLOCK"] = "1"
        (self.loop / ".lock.d").mkdir()
        (self.loop / ".lock.d" / "pid").write_text(str(os.getpid()), encoding="utf-8")
        self.assertFalse(both())                      # alive, but not a runner.sh
        p = subprocess.Popen(["bash", "-c", "exec -a runner.sh sleep 30"])
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        import time as _t
        _t.sleep(0.3)
        (self.loop / ".lock.d" / "pid").write_text(str(p.pid), encoding="utf-8")
        self.assertTrue(both())

    def test_current_wait_matches(self):
        self.hold_lock()
        self.write("loopster/.state/wait", "kind=window\nuntil=1796160000\n")
        with mock.patch.object(os_compat, "IS_WINDOWS", False):
            py = os_compat.current_wait(self.loop, env=self.env)
        self.assertEqual(py + "\n", self.bash("current_wait"))


class TestStatusFactsWindows(StatusFactsFixture):
    """The Windows branch on any OS: msvcrt lock probe, autostart.ps1 through pwsh, no bash, no fcntl."""

    def setUp(self):
        super().setUp()
        self.ms = FakeMsvcrt()
        self.ran = []
        for p in [mock.patch.object(os_compat, "IS_WINDOWS", True),
                  mock.patch.object(os_compat, "_msvcrt", lambda: self.ms),
                  mock.patch.object(os_compat, "_fcntl", WindowsCase._no_fcntl),
                  mock.patch.object(os_compat, "_run_status_cmd", self.fake_run)]:
            p.start()
            self.addCleanup(p.stop)
        (self.loop / "autostart.ps1").write_text("# stub\n", encoding="utf-8")

    def fake_run(self, cmd):
        self.ran.append(cmd)
        return "autostart: on (Task Scheduler)\r\nmore\r\n"

    def facts(self):
        out = io.StringIO()
        os_compat.status_facts(self.loop, env=self.env, out=out)
        return out.getvalue()

    def test_autostart_is_ps1_and_lock_is_byte0(self):
        self.write("loopster/.state/current", "program=demo-prog\nstep=S002\n")
        b = self.facts()
        self.assertIn("autostart: on (Task Scheduler)\n", b)
        self.assertIn("interrupted: S002", b)
        cmd = self.ran[0]
        self.assertEqual(cmd[1:4], ["-NoProfile", "-NonInteractive", "-File"])
        self.assertEqual(Path(cmd[4]).name, "autostart.ps1")
        self.assertEqual(cmd[5], "status")
        with os_compat.lock(self.loop / ".lock"):
            self.assertTrue(os_compat.runner_active(self.loop, env=self.env))
            self.write("loopster/.state/wait", "kind=hold\n")
            b = self.facts()
        self.assertIn("waiting: hold until released\n", b)
        self.assertNotIn("interrupted", b)
        self.assertFalse(os_compat.runner_active(self.loop, env=self.env))

    def test_pid_dir_is_posix_only(self):
        (self.loop / ".lock.d").mkdir()
        (self.loop / ".lock.d" / "pid").write_text(str(os.getpid()), encoding="utf-8")
        self.env["LOOPSTER_NO_FLOCK"] = "1"
        self.assertFalse(os_compat.runner_active(self.loop, env=self.env))

    def test_missing_autostart_ps1_is_unknown(self):
        (self.loop / "autostart.ps1").unlink()
        self.assertIn("autostart: unknown\n", self.facts())
        self.assertEqual(self.ran, [])

    def test_status_py_uses_python_facts_on_windows(self):
        import status
        with mock.patch.object(status.subprocess, "run", side_effect=no_bash(subprocess.run)):
            facts = status.status_facts(self.loop)
            self.assertEqual(facts["autostart"], "on (Task Scheduler)")
            self.assertEqual(facts["owner queue"], "0 line(s)")
            self.assertFalse(status.runner_active(self.loop))


@unittest.skipIf(os.name == "nt", "POSIX only")
class TestStatusPyWithoutBash(StatusFactsFixture):
    def test_no_bash_uses_python(self):
        import status
        (self.git_dir / "loop-stop").write_text("", encoding="utf-8")
        with mock.patch.object(status.shutil, "which", lambda name: None), \
                mock.patch.object(status.subprocess, "run", side_effect=no_bash(subprocess.run)), \
                mock.patch.object(os_compat, "_run_status_cmd", lambda cmd: "autostart: off\n"):
            facts = status.status_facts(self.loop)
            self.assertEqual(facts["stop flag"], "set")
            self.assertEqual(facts["autostart"], "off")
            self.assertFalse(status.runner_active(self.loop))

    def test_with_bash_status_py_still_uses_lib_sh(self):
        import status
        with mock.patch.object(os_compat, "status_facts", side_effect=AssertionError("python facts used")):
            facts = status.status_facts(self.loop)
        self.assertEqual(facts["autostart"], "off (no crontab line)")


def bash_sourced(path, names):
    """{name: value} for the names that bash sets when it sources path (clean environment)."""
    script = ('. "$1" >/dev/null 2>&1; shift; for k; do if [ -n "${!k+x}" ]; then printf "%s=%s\\0" "$k" "${!k}"; fi; '
              'done')
    r = subprocess.run(["bash", "-c", script, "src", str(path), *sorted(names)], capture_output=True, text=True,
                       env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")}, timeout=30, check=True)
    return dict(x.split("=", 1) for x in r.stdout.split("\0") if x)


class TestReadModelsConf(unittest.TestCase):
    """read_models_conf (WINDOWS § 5.5): the documented models.conf subset, same keys and values as bash."""
    FIXTURES = {
        "quotes": 'A="double"\nB=\'single\'\nC=bare\nD="with space"\nE=\'it\'"\'"\'s\'\n'
                  'F="esc \\"q\\" \\\\ back"\nG=\'\'\nH=""\nI=\'a#b\'\nJ=a#b\nK="x # y"\nL=\'$HOME `x`\'\n',
        "export": 'export A=1\nexport B="two words"\n  export C=\'x\'\n\texport D=\n',
        "comments": '# comment\nA=1 # trailing\n   # indented\nB="v" #c\n\n\n#C=3\nD=4\t# tab\n',
        "crlf": 'A=1\r\nB="two"\r\n# c\r\n\r\nC=\'three\'\r\n',
        "unsupported": 'A=1\nif [ -n "$HOME" ]; then :; fi\necho hi >/dev/null\numask 022\nB=2\n',
    }

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)

    def write(self, name, text):
        p = self.d / name
        p.write_bytes(text.encode())
        return p

    @staticmethod
    def names(text):
        import re
        return set(re.findall(r"(?m)^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=", text))

    def compare(self, p, text):
        warns = []
        got = os_compat.read_models_conf(p, warn=warns.append)
        want = bash_sourced(p, self.names(text) | set(got))
        return got, want, warns

    @unittest.skipIf(os.name == "nt", "needs a POSIX bash (bash on Windows runners may be WSL's)")
    def test_template_same_as_bash(self):
        p = KIT / "models.conf.template"
        text = p.read_text(encoding="utf-8")
        got, want, warns = self.compare(p, text)
        self.assertGreater(len(got), 5)
        self.assertEqual(got, want)
        self.assertEqual(warns, [])

    @unittest.skipIf(os.name == "nt", "needs a POSIX bash (bash on Windows runners may be WSL's)")
    def test_fixtures_same_as_bash(self):
        for name, text in self.FIXTURES.items():
            with self.subTest(fixture=name):
                p = self.write(name + ".conf", text)
                got, _, warns = self.compare(p, text)
                # bash keeps the CR of a CRLF line in the value; the subset reads CRLF like LF (Windows editors)
                want = bash_sourced(self.write(name + ".lf", text.replace("\r\n", "\n")), self.names(text) | set(got))
                self.assertEqual(got, want)
                self.assertEqual(len(warns), 3 if name == "unsupported" else 0, warns)

    def test_unsupported_lines_one_warning_each(self):
        p = self.write("x.conf", 'A=1\nB=$(date)\nC="$HOME"\nD=a b\nE=`id`\nF=x;y\nG+=1\nif true; then H=1; fi\nI=2\n')
        warns = []
        got = os_compat.read_models_conf(p, warn=warns.append)
        self.assertEqual(got, {"A": "1", "I": "2"})
        self.assertEqual(len(warns), 7, warns)
        self.assertTrue(all("x.conf:" in w and "ignored" in w for w in warns), warns)
        self.assertIn("x.conf:2:", warns[0])
        # keys= still warns about every unsupported line, but returns only the asked names
        warns = []
        self.assertEqual(os_compat.read_models_conf(p, keys=("I",), warn=warns.append), {"I": "2"})
        self.assertEqual(len(warns), 7)
        # no warn callable: silent (status_facts)
        self.assertEqual(os_compat.read_models_conf(p, keys=("A",)), {"A": "1"})

    def test_missing_file(self):
        self.assertEqual(os_compat.read_models_conf(self.d / "none.conf", warn=self.fail), {})


class TestAutostartTask(WindowsCase):
    """autostart_task_enabled (controls.py on Windows): the \\loopster\\<runner name> task (or the 4.x one), real or LOOPSTER_SCHTASKS_FAKE."""
    ROOT = "C:/Users/dev/projects/acme shop"

    def test_runner_name_like_lib_ps1(self):
        import hashlib
        h = hashlib.sha1(self.ROOT.encode()).hexdigest()[:6]
        self.assertEqual(os_compat.runner_name(self.ROOT), "loopster-acme-shop-" + h)
        self.assertEqual(os_compat.runner_name("/x/a.b--"), "loopster-a-b-" + hashlib.sha1(b"/x/a.b--").hexdigest()[:6])

    def test_fake_dir(self):
        fake = self.d / "tasks"
        env = {"LOOPSTER_SCHTASKS_FAKE": str(fake)}
        self.assertFalse(os_compat.autostart_task_enabled(self.ROOT, env))
        fake.mkdir()
        f = fake / (os_compat.runner_name(self.ROOT) + ".json")
        f.write_text(json.dumps({"Name": "x", "Description": "C:/other"}), encoding="utf-8")
        self.assertFalse(os_compat.autostart_task_enabled(self.ROOT, env))
        f.write_text(json.dumps({"Name": "x", "Description": self.ROOT}), encoding="utf-8")
        self.assertTrue(os_compat.autostart_task_enabled(self.ROOT, env))
        f.write_text("not json", encoding="utf-8")
        self.assertFalse(os_compat.autostart_task_enabled(self.ROOT, env))
        # the 4.x task loop-<name>-<hash> counts until 5.0 (RENAME.md 6.1)  names: old
        old = fake / ("loop-" + os_compat.runner_name(self.ROOT)[len("loopster-"):] + ".json")
        old.write_text(json.dumps({"Name": "x", "Description": self.ROOT}), encoding="utf-8")
        self.assertTrue(os_compat.autostart_task_enabled(self.ROOT, env))

    def test_schtasks(self):
        calls = []
        xml = ('<?xml version="1.0" encoding="UTF-16"?>\r\n<Task xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">'
               '<RegistrationInfo><Description>%s</Description></RegistrationInfo></Task>\r\n')

        def run(argv):
            calls.append(argv)
            return out
        with mock.patch.object(os_compat, "_run_schtasks", run):
            out = (0, xml % "C:/Users/dev/projects/acme shop")
            self.assertTrue(os_compat.autostart_task_enabled(self.ROOT, {}))
            out = (0, xml % "C:/elsewhere")
            self.assertFalse(os_compat.autostart_task_enabled(self.ROOT, {}))
            out = (1, "ERROR: The system cannot find the file specified.")
            self.assertFalse(os_compat.autostart_task_enabled(self.ROOT, {}))
            self.assertEqual(calls[-1][3], "\\loop-kit\\loop-" + os_compat.runner_name(self.ROOT)[len("loopster-"):])  # names: old
            out = (0, xml % "C:/a &amp; b")
            self.assertTrue(os_compat.autostart_task_enabled("C:/a & b", {}))
        self.assertEqual(calls[0], ["schtasks", "/Query", "/TN", "\\loopster\\" + os_compat.runner_name(self.ROOT), "/XML"])
