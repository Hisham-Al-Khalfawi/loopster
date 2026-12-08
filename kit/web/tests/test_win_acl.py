"""Windows parity for T3 (S041): owner-only ACLs on the new machine files and the scheduler's start command.

`os_compat.private_dir` / `os_compat.owner_only` are the one seam: chmod on POSIX, icacls on Windows. The Windows
branch runs here with IS_WINDOWS forced on and icacls replaced by a recorder; the real icacls run is the
PowerShell self-test's `t3` section on Windows."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(KIT / "engine"))
import os_compat  # noqa: E402
import scheduled  # noqa: E402
import scheduler  # noqa: E402
import channels  # noqa: E402
import chat  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)
        self.calls = []
        env = mock.patch.dict(os.environ, {"LOOPSTER_HOME": str(self.d / "kh"),
                                           "LOOPSTER_WEB_STATE": str(self.d / "ws")})
        env.start()
        self.addCleanup(env.stop)
        os_compat._ACL_DIRS.clear()

    def windows(self, ok=True):
        def rec(argv):
            self.calls.append(argv)
            return ok
        for p in (mock.patch.object(os_compat, "IS_WINDOWS", True), mock.patch.object(os_compat, "_icacls", rec),
                  mock.patch.object(os_compat, "user_name", lambda: "alice")):
            p.start()
            self.addCleanup(p.stop)

    def granted(self, path):
        return [a for a in self.calls if Path(a[1]) == Path(path)]


class TestSeam(Base):
    def test_windows_folder_grant_is_inherited_owner_only(self):
        self.windows()
        d = os_compat.private_dir(self.d / "x" / "y")
        self.assertTrue(d.is_dir())
        self.assertEqual(self.calls, [["icacls", str(self.d / "x" / "y"), "/inheritance:r", "/grant:r",
                                       "alice:(OI)(CI)F"]])

    def test_windows_folder_acl_once_per_process(self):
        self.windows()
        os_compat.private_dir(self.d / "a")
        os_compat.private_dir(self.d / "a")
        self.assertEqual(len(self.calls), 1)

    def test_windows_failed_icacls_is_retried_next_time(self):
        self.windows(ok=False)
        os_compat.private_dir(self.d / "a")
        os_compat.private_dir(self.d / "a")
        self.assertEqual(len(self.calls), 2)

    def test_windows_file_grant(self):
        self.windows()
        f = self.d / "f"
        f.write_text("x")
        self.assertTrue(os_compat.owner_only(f))
        self.assertEqual(self.calls, [["icacls", str(f), "/inheritance:r", "/grant:r", "alice:F"]])

    @unittest.skipIf(os.name == "nt", "POSIX modes")
    def test_posix_modes_and_no_icacls(self):
        with mock.patch.object(os_compat, "_icacls", lambda a: self.fail("icacls on POSIX")):
            d = os_compat.private_dir(self.d / "p")
            f = d / "f"
            f.write_text("x")
            os_compat.owner_only(f)
        self.assertEqual(d.stat().st_mode & 0o777, 0o700)
        self.assertEqual(f.stat().st_mode & 0o777, 0o600)


class TestCallers(Base):
    def test_scheduler_folder(self):
        self.windows()
        scheduler._ensure_dir()
        self.assertTrue(self.granted(self.d / "kh" / "scheduler"))

    def test_schedule_add_platform_list_folder(self):
        self.windows()
        loop = self.d / "repo" / "loopster"
        loop.mkdir(parents=True)
        with mock.patch.object(os_compat, "lock", lambda p: _NoLock()), \
                mock.patch.object(os_compat, "replace", os.replace):
            scheduled._note_platform(loop)
        self.assertTrue(self.granted(self.d / "kh" / "scheduler"))
        self.assertTrue((self.d / "kh" / "scheduler" / "platforms").exists())

    def test_channels_folder(self):
        self.windows()
        channels._dir()
        self.assertTrue(self.granted(self.d / "ws" / "channels"))

    def test_chat_log_file(self):
        seen = []
        with mock.patch.object(os_compat, "owner_only", lambda p, folder=False: seen.append(Path(p).name) or True):
            chat.append_log(self.d / "repo", {"t": 1, "text": "hi"})
        self.assertIn("chat.jsonl.tmp", seen)
        self.assertTrue((self.d / "repo" / "loopster" / ".state" / "chat.jsonl").exists())


class _NoLock:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TestStartCommand(unittest.TestCase):
    def test_windows_uses_pwsh_start_ps1(self):
        with mock.patch.object(os_compat, "IS_WINDOWS", True), mock.patch.dict(os.environ, {"LOOPSTER_PWSH": ""}), \
                mock.patch.object(scheduled.shutil, "which", lambda n: None):
            argv = scheduled.start_argv(Path("C:/r/loopster"))
        self.assertEqual(argv[0], "pwsh")
        self.assertEqual(argv[1:3], ["-NoProfile", "-File"])
        self.assertEqual(Path(argv[-1]).name, "start.ps1")

    def test_loop_pwsh_override(self):
        with mock.patch.object(os_compat, "IS_WINDOWS", True), mock.patch.dict(os.environ, {"LOOPSTER_PWSH": "/x/pwsh"}):
            self.assertEqual(scheduled.start_argv(Path("r/loopster"))[0], "/x/pwsh")

    def test_posix_start_sh(self):
        with mock.patch.object(os_compat, "IS_WINDOWS", False):
            self.assertEqual(scheduled.start_argv(Path("r/loopster")), [str(Path("r/loopster/start.sh"))])


if __name__ == "__main__":
    unittest.main()
