"""The `loopster` command (FEATURES § 8.1, § 8.7): help, the argv each wrapper passes, --repo, errors."""
import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
CLI = KIT / "engine" / "cli.py"
sys.path.insert(0, str(KIT / "engine"))
import cli as loopkit  # noqa: E402

PY_FAKE = """import json, os, sys
with open(os.environ["LK_REC"], "w") as f:
    json.dump({"script": os.path.abspath(__file__), "argv": sys.argv[1:], "cwd": os.getcwd()}, f)
"""
SH_FAKE = """#!/usr/bin/env bash
python3 -c 'import json, os, sys; json.dump({"script": sys.argv[1], "argv": sys.argv[2:], "cwd": os.getcwd()}, open(os.environ["LK_REC"], "w"))' "$0" "$@"
"""


sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from slowmark import slow  # noqa: E402  (run.py skips it unless --all or --slow)


def put(path, text, exe=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    if exe:
        path.chmod(path.stat().st_mode | stat.S_IXUSR)


class LoopKitCli(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lk-cli-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.kit = self.tmp / "home" / "loopster"
        for rel in ("engine/doctor.py", "engine/capacity.py", "engine/init_wizard.py", "engine/templates.py", "engine/notify.py", "engine/hub.py",
                    "engine/accounts.py", "engine/sessions.py", "engine/cloud.py", "engine/scheduler.py", "engine/tokens.py",
                    "engine/sandbox.py", "demo/make_demo.py", "web/server.py"):
            put(self.kit / rel, PY_FAKE)
        put(self.kit / "VERSION", "4.1.0\n")
        for name in ("uninstall.sh", "setup.sh"):
            put(self.kit / name, SH_FAKE, exe=True)
        self.repo = self.tmp / "proj"
        (self.repo / "sub").mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        for rel in ("status.py", "dashboard.py", "controls.py"):
            put(self.repo / "loopster" / rel, PY_FAKE)
        put(self.repo / "loopster" / "start.sh", SH_FAKE, exe=True)
        put(self.repo / "loopster" / "start.ps1", "# fake\n")
        put(self.repo / "loopster" / "KIT_VERSION", "4.0.0\n")
        self.rec = self.tmp / "rec.json"
        pw = self.tmp / "fakepwsh"
        put(pw, SH_FAKE, exe=True)
        self.env = dict(os.environ, LK_REC=str(self.rec), LOOPSTER_PWSH=str(pw))
        self.env.pop("LOOPSTER_PYTHON", None)

    def lk(self, *args, shell="bash", cwd=None):
        r = subprocess.run([sys.executable, "-B", str(CLI), "--kit", str(self.kit), "--shell", shell, *args],
                           cwd=str(cwd or self.repo / "sub"), env=self.env, capture_output=True, text=True,
                           timeout=60)
        return r

    def called(self, *args, shell="bash", cwd=None):
        if self.rec.exists():
            self.rec.unlink()
        r = self.lk(*args, shell=shell, cwd=cwd)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(self.rec.read_text())

    def assertCall(self, rec, script, argv, cwd=None):
        self.assertEqual(Path(rec["script"]).resolve(), Path(script).resolve())
        self.assertEqual(rec["argv"], argv)
        if cwd is not None:
            self.assertEqual(Path(rec["cwd"]).resolve(), Path(cwd).resolve())

    # --- help and errors ---------------------------------------------------------------------------
    def test_help_lists_every_subcommand(self):
        want = ["doctor", "capacity", "init", "new", "templates", "demo", "web", "hub", "accounts", "prices", "sessions", "cloud", "chat", "token", "start", "stop", "status", "steps",
                "problems", "gate", "deps", "brief", "knowledge", "adopt", "pitfalls", "dashboard", "controls", "tiers", "schedule", "scheduler", "notify", "sandbox", "update", "uninstall", "version"]
        self.assertEqual([s.name for s in loopkit.SUBCOMMANDS], want)
        for shell in ("bash", "pwsh"):
            out = self.lk("--help", shell=shell).stdout
            listed = [ln.split()[0] for ln in out.splitlines() if ln.startswith("  ")]
            self.assertEqual(listed, want, shell)
        self.assertEqual(self.lk(shell="bash").returncode, 0)

    def test_unknown_subcommand_exits_2(self):
        r = self.lk("frobnicate")
        self.assertEqual(r.returncode, 2)
        self.assertIn("unknown subcommand 'frobnicate'", r.stderr)

    def test_missing_script_says_so(self):
        (self.kit / "engine" / "doctor.py").unlink()
        r = self.lk("doctor")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not installed in this kit version", r.stderr)

    # --- machine wrappers ----------------------------------------------------------------------------
    def test_machine_wrappers(self):
        e = self.kit / "engine"
        self.assertCall(self.called("doctor", "--json"), e / "doctor.py", ["--json"])
        self.assertCall(self.called("capacity", "--json"), e / "capacity.py", ["show", "--repo", str(self.repo), "--json"])
        self.assertCall(self.called("capacity", "fit", "--mem", "3G", "--max", "4"), e / "capacity.py",
                        ["fit", "--mem", "3G", "--max", "4"])
        self.assertCall(self.called("init", "/x", "--yes"), e / "init_wizard.py", ["/x", "--yes"])
        self.assertCall(self.called("new", "--template", "feature", "--set", "GOAL=x"), e / "templates.py",
                        ["new", "--template", "feature", "--set", "GOAL=x"])
        self.assertCall(self.called("templates"), e / "templates.py", ["list"])
        self.assertCall(self.called("templates", "show", "docs"), e / "templates.py", ["show", "docs"])
        d = self.kit / "demo" / "make_demo.py"
        self.assertCall(self.called("demo", "--port", "8799"), d, ["serve", "--port", "8799"])
        self.assertCall(self.called("demo", "build", "--out", "/o"), d, ["build", "--out", "/o"])
        w = self.kit / "web" / "server.py"
        self.assertCall(self.called("web"), w, [])
        self.assertCall(self.called("web", "start", "--read-only"), w, ["--start", "--read-only"])
        for a in ("stop", "status", "token"):
            self.assertCall(self.called("web", a), w, ["--" + a])
        h = self.kit / "engine" / "hub.py"
        self.assertCall(self.called("hub", "key", "--remote-os", "windows"), h, ["key", "--remote-os", "windows"])
        self.assertCall(self.called("hub", "test", "/h.conf"), h, ["test", "/h.conf"])
        self.assertCall(self.called("hub", "allow", "--hub", "hubA", "--read", "x"), h,
                        ["allow", "--hub", "hubA", "--read", "x"])
        self.assertCall(self.called("hub", "forget", "--hub", "hubA"), h, ["forget", "--hub", "hubA"])
        self.assertCall(self.called("hub", "start"), w, ["--start", "--hub"])
        self.assertCall(self.called("hub", "start", "/h.conf", "--port", "8799"), w,
                        ["--start", "--hub", "/h.conf", "--port", "8799"])
        self.assertEqual(self.lk("hub", "shell").returncode, 2)
        a = self.kit / "engine" / "accounts.py"
        self.assertCall(self.called("accounts", "add", "work", "~/.claude-work"), a, ["add", "work", "~/.claude-work"])
        self.assertCall(self.called("accounts", "--help"), a, ["--help"])
        self.assertCall(self.called("token", "revoke", "t0123abcd"), self.kit / "engine" / "tokens.py",
                        ["revoke", "t0123abcd"])
        cl = self.kit / "engine" / "cloud.py"
        self.assertCall(self.called("cloud", "send", "session_01AbCdEfGh", "hi"), cl,
                        ["send", "session_01AbCdEfGh", "hi"])
        sc = self.kit / "engine" / "scheduler.py"
        self.assertCall(self.called("scheduler", "start"), sc, ["start"])
        self.assertCall(self.called("scheduler", "boot", "on"), sc, ["boot", "on"])
        se = self.kit / "engine" / "sessions.py"
        self.assertCall(self.called("sessions", "--account", "work", "--all", "--json"), se,
                        ["--account", "work", "--all", "--json"])
        self.assertCall(self.called("sessions", "hooks", "install", "--account", "work", "--dry-run"), se,
                        ["hooks", "install", "--account", "work", "--dry-run"])
        self.assertCall(self.called("uninstall", "--yes"), self.kit / "uninstall.sh", ["--yes"])

    def test_sandbox_and_notify(self):
        s, loop = self.kit / "engine" / "sandbox.py", str((self.repo / "loopster").resolve())
        self.assertCall(self.called("sandbox", "check", "--json"), s, ["check", "--loop-dir", loop, "--json"])
        self.assertCall(self.called("sandbox", "build"), s, ["image", "build", "--loop-dir", loop])
        self.assertCall(self.called("sandbox", "token", "set"), s, ["token", "set"])
        self.assertEqual(self.lk("sandbox").returncode, 2)
        n = self.kit / "engine" / "notify.py"
        self.assertCall(self.called("notify", "status", "--json"), n, ["--loop", loop, "status", "--json"])
        own = self.repo / "loopster" / "engine" / "notify.py"       # the platform's own copy wins
        put(own, PY_FAKE)
        self.assertCall(self.called("notify", "test", "--channel", "ntfy"), own,
                        ["--loop", loop, "test", "--channel", "ntfy"])
        # S024: the help shows `notify setup|test|status [<channel>]`, so `test <channel>` works too
        self.assertCall(self.called("notify", "test", "telegram"), own,
                        ["--loop", loop, "test", "--channel", "telegram"])

    # --- platform wrappers and --repo ----------------------------------------------------------------
    def test_platform_wrappers_use_git_top_level(self):
        lp = self.repo / "loopster"
        self.assertCall(self.called("status", "--json"), lp / "status.py", ["--json"], cwd=self.repo)
        self.assertCall(self.called("steps"), lp / "status.py", ["--steps"], cwd=self.repo)
        self.assertCall(self.called("dashboard", "--once"), lp / "dashboard.py", ["--once"], cwd=self.repo)
        self.assertCall(self.called("controls", "show", "--json"), lp / "controls.py", ["show", "--json"])
        # S032: `loopster schedule …` is `controls.py schedule …`; --project is the same as --repo
        self.assertCall(self.called("schedule", "list", "--json"), lp / "controls.py", ["schedule", "list", "--json"])
        self.assertCall(self.called("schedule", "add", "start-at", "+1h", "--project", str(self.repo)),
                        lp / "controls.py", ["schedule", "add", "start-at", "+1h"], cwd=self.repo)
        self.assertCall(self.called("start"), lp / "start.sh", [], cwd=self.repo)
        self.assertCall(self.called("stop"), lp / "start.sh", ["--stop"], cwd=self.repo)

    def test_repo_option_and_errors(self):
        lp = self.repo / "loopster"
        other = self.tmp / "elsewhere"
        other.mkdir()
        self.assertCall(self.called("status", "--repo", str(self.repo / "sub"), cwd=other), lp / "status.py", [])
        self.assertCall(self.called("start", f"--repo={self.repo}", cwd=other), lp / "start.sh", [])
        r = self.lk("status", cwd=other)
        self.assertEqual(r.returncode, 2)
        self.assertIn("not inside a git repository", r.stderr)
        r = self.lk("status", "--repo", str(self.tmp / "missing"))
        self.assertEqual(r.returncode, 2)
        bare = self.tmp / "bare"
        subprocess.run(["git", "init", "-q", str(bare)], check=True)
        r = self.lk("steps", "--repo", str(bare))
        self.assertEqual(r.returncode, 2)
        self.assertIn("has no loopster/ folder", r.stderr)
        old = self.tmp / "old"                       # a 4.x platform that install has not moved yet: loop/ only
        subprocess.run(["git", "init", "-q", str(old)], check=True)
        put(old / "loop" / "status.py", PY_FAKE)
        self.assertCall(self.called("status", "--repo", str(old)), old / "loop" / "status.py", [])
        self.assertEqual(self.lk("status", "--repo").returncode, 2)

    def test_stop_help_prints_usage_and_stops_nothing(self):
        for flag in ("--help", "-h"):
            if self.rec.exists():
                self.rec.unlink()
            r = self.lk("stop", flag)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("usage: loopster stop", r.stdout)
            self.assertFalse(self.rec.exists(), "stop --help must not call start.sh --stop")
        r = self.lk("stop", "--now")
        self.assertEqual(r.returncode, 2)
        self.assertIn("stop", r.stderr)
        self.assertFalse(self.rec.exists())

    def test_pwsh_uses_the_ps1_scripts(self):
        rec = self.called("stop", shell="pwsh")
        self.assertEqual(rec["argv"], ["-NoProfile", "-File", str((self.repo / "loopster" / "start.ps1").resolve()),
                                       "-Stop"])
        put(self.kit / "uninstall.ps1", "# fake\n")
        rec = self.called("uninstall", "--yes", shell="pwsh")
        self.assertEqual(rec["argv"], ["-NoProfile", "-File", str(self.kit / "uninstall.ps1"), "-Yes"])

    # --- update and version ---------------------------------------------------------------------------
    def test_update_from_recorded_source_dir_and_tarball(self):
        src = self.tmp / "src"
        put(src / "setup.sh", SH_FAKE, exe=True)
        put(self.kit / "SOURCE", str(src) + "\n")
        self.assertCall(self.called("update", "--no-test"), src / "setup.sh", ["--no-test"], cwd=src)
        other = self.tmp / "other"
        put(other / "loopster-4.1.0" / "setup.sh", SH_FAKE, exe=True)
        rec = self.called("update", "--from", str(other))
        self.assertTrue(rec["script"].endswith("loopster-4.1.0/setup.sh"))
        tgz = self.tmp / "rel.tar.gz"
        with tarfile.open(tgz, "w:gz") as tf:
            tf.add(other / "loopster-4.1.0", arcname="loopster-4.1.0")
        rec = self.called("update", "--from", str(tgz))
        self.assertTrue(rec["script"].endswith("loopster-4.1.0/setup.sh"))
        self.assertNotEqual(Path(rec["script"]).parent, other / "loopster-4.1.0")
        (self.kit / "SOURCE").unlink()
        r = self.lk("update")
        self.assertEqual(r.returncode, 1)
        self.assertIn("--from", r.stderr)

    def test_uninstall_platform_is_refused_with_a_hint(self):
        r = self.lk("uninstall", "--platform", str(self.repo))
        self.assertEqual(r.returncode, 1)
        self.assertIn("loopster stop --repo", r.stderr)

    def test_version_shows_kit_and_platform(self):
        out = self.lk("version").stdout.splitlines()
        self.assertEqual(out[0], "Loopster 4.1.0 (Hisham Al-Khalfawi)")
        self.assertIn("Loopster 4.0.0  (older than the kit)", out[1])
        out = self.lk("--version", cwd=self.tmp).stdout.splitlines()
        self.assertEqual(out, ["Loopster 4.1.0 (Hisham Al-Khalfawi)"])

    # --- the shell launchers ---------------------------------------------------------------------------
    def test_bash_launcher_through_a_path_link(self):
        link = self.tmp / "bin" / "loopster"
        link.parent.mkdir()
        link.symlink_to(KIT / "bin" / "loopster")
        r = subprocess.run(["bash", str(link), "--help"], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("usage: loopster <subcommand>", r.stdout)
        self.assertEqual(r.stderr, "")
        for s in loopkit.SUBCOMMANDS:
            self.assertIn("  " + s.name, r.stdout)
        r = subprocess.run(["bash", str(link), "nope"], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 2)
        self.assertIn("loopster: unknown subcommand", r.stderr)

    def test_old_bash_launcher_is_an_alias_with_a_daily_notice(self):
        link = self.tmp / "bin" / "loop-kit"
        link.parent.mkdir()
        link.symlink_to(KIT / "bin" / "loop-kit")
        home = self.tmp / "kh"
        home.mkdir()
        env = dict(os.environ, LOOPSTER_HOME=str(home))
        notice = 'Loopster: "loop-kit" is now "loopster"; the old name works until Loopster 5.0.'
        r = subprocess.run(["bash", str(link), "--help"], capture_output=True, text=True, timeout=60, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("usage: loopster <subcommand>", r.stdout)
        self.assertEqual(r.stderr.strip(), notice)
        r = subprocess.run(["bash", str(link), "--help"], capture_output=True, text=True, timeout=60, env=env)
        self.assertEqual(r.stderr, "")                     # once per day
        self.assertIn("loop-kit", json.loads((home / "alias-notices.json").read_text()))

    @unittest.skipUnless(shutil.which("pwsh"), "PowerShell 7 not installed")
    @slow
    def test_pwsh_launcher_help(self):
        r = subprocess.run(["pwsh", "-NoProfile", "-File", str(KIT / "bin" / "loopster.ps1"), "--help"],
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("usage: loopster.ps1", r.stdout)
        for s in loopkit.SUBCOMMANDS:
            self.assertIn("  " + s.name, r.stdout)


if __name__ == "__main__":
    unittest.main()
