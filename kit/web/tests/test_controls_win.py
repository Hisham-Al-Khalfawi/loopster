"""controls.py without bash on Windows (WINDOWS § 5.5), through the injected platform flag os_compat.IS_WINDOWS:
models.conf through the subset parser, new_program.ps1 through pwsh, ERE through Git's grep.exe or Python re,
the autostart fact through Task Scheduler (LOOPSTER_SCHTASKS_FAKE), the user name through getpass. POSIX unchanged."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT))
import controls  # noqa: E402
import os_compat  # noqa: E402

REAL_RUN = subprocess.run


class WinCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="loopctlwin."))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "acme-shop"
        self.loop = self.root / "loopster"
        (self.loop / ".state").mkdir(parents=True)
        REAL_RUN(["git", "init", "-q", str(self.root)], check=True)
        self.root_s = REAL_RUN(["git", "-C", str(self.root), "rev-parse", "--show-toplevel"], capture_output=True,
                               text=True, check=True).stdout.strip()
        self.calls = []
        for p in [mock.patch.dict(os.environ, {"LOOPSTER_CONFIG": ""}),
                  mock.patch.object(os_compat, "IS_WINDOWS", True),
                  mock.patch.object(controls.subprocess, "run", self.run_guard),
                  mock.patch.object(controls, "_ERE_WARNED", False)]:
            p.start()
            self.addCleanup(p.stop)

    def run_guard(self, argv, *a, **kw):
        """Every subprocess of controls.py: bash is refused on the Windows path, pwsh is recorded."""
        self.calls.append(list(argv))
        if os.path.basename(str(argv[0])) in ("bash", "bash.exe", "sh"):
            raise AssertionError("bash called on the Windows path: %r" % (argv,))
        if str(argv[0]).endswith("pwsh"):
            return subprocess.CompletedProcess(argv, self.pwsh_rc, "pwsh says ok\n", "")
        return REAL_RUN(argv, *a, **kw)

    pwsh_rc = 0


class ModelsConfTests(WinCase):
    def test_models_conf_layer_parsed_not_sourced(self):
        marker = self.tmp / "marker"
        (self.loop / "models.conf").write_text(
            f'touch "{marker}"\nSTALL_LIMIT=5\nexport SOFT_LIMIT="25m"\r\nPAUSE_SECONDS=\'7\' # c\nNOT_A_KEY=1\n',
            encoding="utf-8")
        err = io.StringIO()
        with mock.patch.object(sys, "stderr", err):
            e = controls.effective(self.loop, environ={})
        self.assertEqual(e["STALL_LIMIT"], ("5", "models.conf"))
        self.assertEqual(e["SOFT_LIMIT"], ("25m", "models.conf"))
        self.assertEqual(e["PAUSE_SECONDS"], ("7", "models.conf"))
        self.assertFalse(marker.exists())
        self.assertEqual(err.getvalue().count("\n"), 1, err.getvalue())
        self.assertIn("models.conf:1:", err.getvalue())

    def test_owner_queue_path(self):
        (self.loop / "models.conf").write_text('LOOPSTER_OWNER_QUEUE="docs/Q.md"\n', encoding="utf-8")
        self.assertEqual(controls._owner_queue_rel(self.loop), "docs/Q.md")
        (self.loop / "models.conf").write_text('# none\n', encoding="utf-8")
        with mock.patch.dict(os.environ, {"LOOPSTER_OWNER_QUEUE": "loopster/OQ.md"}):
            self.assertEqual(controls._owner_queue_rel(self.loop), "loopster/OQ.md")
        self.assertEqual(controls._owner_queue_rel(self.loop), "loopster/OWNER_QUEUE.md")
        (self.loop / "models.conf").write_text('LOOPSTER_OWNER_QUEUE="../x.md"\n', encoding="utf-8")
        with self.assertRaises(controls.ControlError):
            controls._owner_queue_rel(self.loop)

    @unittest.skipIf(os.name == "nt", "needs a POSIX bash (bash on Windows runners may be WSL's)")
    def test_posix_still_sources_with_bash(self):
        (self.loop / "models.conf").write_text('STALL_LIMIT=$((2+3))\n', encoding="utf-8")
        with mock.patch.object(os_compat, "IS_WINDOWS", False), \
                mock.patch.object(controls.subprocess, "run", REAL_RUN):
            self.assertEqual(controls.effective(self.loop, environ={})["STALL_LIMIT"], ("5", "models.conf"))


class NewProgramTests(WinCase):
    def pwsh_argv(self):
        return [c for c in self.calls if str(c[0]).endswith("pwsh")]

    def test_needs_ps1(self):
        (self.loop / "new_program.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        with self.assertRaisesRegex(controls.ControlError, "new_program.ps1 is missing"):
            controls._run_new_program(self.loop, "demo", "x\n", True)
        with self.assertRaisesRegex(controls.ControlError, "new_program.ps1 is missing"):
            controls._check_step_line(self.loop, "- [ ] **S001** {rung:opus-medium est:5m tok:1M} x. Verify: true")

    def test_check_and_install_through_pwsh(self):
        script = self.loop / "new_program.ps1"
        script.write_text("# stub\n", encoding="utf-8")
        with mock.patch.object(controls.shutil, "which", lambda n: "/opt/pwsh/pwsh" if n == "pwsh" else None):
            rc, msg = controls._run_new_program(self.loop, "demo", "x\n", True)
            self.assertEqual((rc, msg), (0, "pwsh says ok"))
            controls._run_new_program(self.loop, "demo", "x\n", False)
            controls._check_step_line(self.loop, "- [ ] **S001** {rung:opus-medium est:5m tok:1M} x. Verify: true")
        head = ["/opt/pwsh/pwsh", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script)]
        a, b, c = self.pwsh_argv()
        self.assertEqual(a[:7], head)
        self.assertEqual(a[7], "-Check")
        self.assertEqual(len(a), 9)
        self.assertEqual(b[:7], head)
        self.assertEqual((b[7], b[9]), ("demo", "-NoStart"))
        self.assertEqual(c[:8], head + ["-Check"])
        self.pwsh_rc = 2
        with mock.patch.object(controls.shutil, "which", lambda n: None):
            with self.assertRaisesRegex(controls.ControlError, "new_program.ps1 refused the step"):
                controls._check_step_line(self.loop, "- [ ] **S001** {rung:opus-medium est:5m tok:1M} x. Verify: true")
        self.assertEqual(self.pwsh_argv()[-1][0], "pwsh")


class EreTests(WinCase):
    def git_tree(self):
        g = self.tmp / "Git"
        (g / "mingw64" / "libexec" / "git-core").mkdir(parents=True)
        (g / "usr" / "bin").mkdir(parents=True)
        (g / "usr" / "bin" / "grep.exe").symlink_to(shutil.which("grep"))
        return g

    def test_git_grep_exe(self):
        g = self.git_tree()
        with mock.patch.object(controls, "_git_exec_path", lambda: str(g / "mingw64" / "libexec" / "git-core")):
            controls._check_ere("usage limit|rate[[:space:]]+limit")
            with self.assertRaisesRegex(controls.ControlError, "invalid extended regex"):
                controls._check_ere("a(")
        self.assertEqual(self.calls[-1][0], str(g / "usr" / "bin" / "grep.exe"))

    def test_python_re_fallback_warns_once(self):
        err = io.StringIO()
        with mock.patch.object(controls, "_git_exec_path", lambda: ""), mock.patch.object(sys, "stderr", err):
            controls._check_ere("[[:digit:]]+ (min|hours?)")
            controls._check_ere("[^[:space:][:alpha:]]x{2,3}")
            for bad in ("a(", "[[:nope:]]", "x{3,1}"):
                with self.assertRaisesRegex(controls.ControlError, "invalid extended regex"):
                    controls._check_ere(bad)
        self.assertEqual(err.getvalue().count("warning"), 1, err.getvalue())
        self.assertFalse(any("grep" in str(c[0]) for c in self.calls))

    def test_posix_uses_grep(self):
        with mock.patch.object(os_compat, "IS_WINDOWS", False):
            controls._check_ere("a|b")
        self.assertEqual(self.calls[-1][:2], ["grep", "-E"])


class AutostartAndUserTests(WinCase):
    def test_autostart_from_fake_task(self):
        fake = self.tmp / "tasks"
        fake.mkdir()
        with mock.patch.dict(os.environ, {"LOOPSTER_SCHTASKS_FAKE": str(fake), "LOOPSTER_CRONTAB_BIN": "/nonexistent"}):
            self.assertFalse(controls.full_view(self.loop)["state"]["autostart"])
            (fake / (os_compat.runner_name(self.root_s) + ".json")).write_text(
                json.dumps({"Description": self.root_s}), encoding="utf-8")
            self.assertTrue(controls.full_view(self.loop)["state"]["autostart"])
        self.assertFalse(any("crontab" in str(c[0]) for c in self.calls))

    def test_autostart_from_crontab_tags(self):
        """POSIX: the 4.9 tag `# loopster <hash> <root>` counts, and the 4.x tag `# loop-kit …` still does."""
        for tag, want in (("loopster", True), ("loop-kit", True), ("other", False)):  # names: old
            line = "@reboot run # %s abcdef %s\n" % (tag, self.root_s)
            fake = lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=line, stderr="")  # noqa: E731
            with mock.patch.object(os_compat, "IS_WINDOWS", False), mock.patch.object(controls.subprocess, "run", fake):
                self.assertIs(controls._autostart_enabled(self.loop), want, tag)

    def test_user_name_through_getpass(self):
        with mock.patch.dict(os.environ, {"LOOPSTER_CONTROLS_ACTOR": ""}), \
                mock.patch.object(os_compat.getpass, "getuser", lambda: "winuser"):
            self.assertEqual(controls._actor(), "winuser")


if __name__ == "__main__":
    unittest.main()
