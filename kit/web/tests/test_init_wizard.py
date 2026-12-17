"""`loop-kit init` (kit/engine/init_wizard.py, FEATURES § 8.3): `--yes` + flags and scripted stdin answers write
the expected config.env and models.conf keys; a re-run with the same answers changes nothing; no terminal
without `--yes` exits 2 listing the flags. Runs the real install.sh and controls.py in temp folders, with a
fake crontab (never the real one) and a temp kit home."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
WIZ = KIT / "engine" / "init_wizard.py"

FAKE_CRONTAB = """#!/usr/bin/env bash
store="$(dirname "$0")/crontab.txt"
if [ "$1" = "-l" ]; then [ -f "$store" ] || { echo "no crontab for test" >&2; exit 1; }; cat "$store"
else cp "$1" "$store"; fi
"""


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


@unittest.skipIf(os.name == "nt", "POSIX only: runs kit/install.sh and loopster/autostart.sh")
class InitWizardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="initwiz."))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        cron = self.tmp / "bin" / "crontab"
        cron.parent.mkdir()
        cron.write_text(FAKE_CRONTAB, encoding="utf-8")
        cron.chmod(0o755)
        self.cron_store = cron.parent / "crontab.txt"
        self.home = self.tmp / "kithome"
        self.env = dict(os.environ, LOOPSTER_HOME=str(self.home), LOOPSTER_CRONTAB_BIN=str(cron),
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
                        GIT_COMMITTER_EMAIL="t@example.invalid", GIT_CONFIG_NOSYSTEM="1")
        for k in ("LOOPSTER_CONFIG", "LOOPSTER_DIR", "LOOPSTER_TZ", "CLAUDE_CONFIG_DIR"):
            self.env.pop(k, None)
        self.repo = self.tmp / "proj"
        self.repo.mkdir()

    def run_wiz(self, *args, stdin=""):
        return subprocess.run([sys.executable, "-B", str(WIZ), *args], input=stdin, capture_output=True,
                              text=True, env=self.env, cwd=str(self.tmp), timeout=180)

    def conf(self):
        text = (self.repo / "loopster" / "models.conf").read_text(encoding="utf-8")
        return {ln.split("=", 1)[0]: ln.split("=", 1)[1].strip('"') for ln in text.splitlines()
                if ln.startswith("LOOPSTER_") and "=" in ln}

    def test_no_terminal_without_yes_exits_2(self):
        r = self.run_wiz(str(self.repo))
        self.assertEqual(r.returncode, 2, r.stderr)
        for flag in ("--yes", "--install", "--sandbox", "--verify", "--notify", "--autostart", "--tz",
                     "--plan-review", "--parallel", "--questions", "--gate-strategy", "--gate-timeout",
                     "--tests-final", "--interactive"):
            self.assertIn(flag, r.stderr)
        self.assertFalse((self.repo / ".git").exists())
        self.assertFalse(self.home.exists())

    def test_yes_with_flags_then_rerun_is_idempotent(self):
        r = self.run_wiz("--yes", "--tz", "+03:00", "--notify", "desktop", "--autostart", "--sandbox", "off",
                         "--parallel", "2", str(self.repo))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((self.repo / "loopster" / "runner.sh").is_file())
        self.assertEqual((self.home / "config.env").read_text(encoding="utf-8"), "LOOPSTER_TZ=+03:00\n")
        c = self.conf()
        self.assertEqual((c["LOOPSTER_VERIFY"], c["LOOPSTER_NOTIFY"], c["LOOPSTER_NOTIFY_CHANNELS"], c["LOOPSTER_PARALLEL"]),
                         ("commands", "on", "desktop", "2"))
        self.assertNotIn("LOOPSTER_SANDBOX", c)          # off = the kit default: nothing to write
        self.assertNotIn("LOOPSTER_PLAN_REVIEW", c)
        self.assertNotIn("LOOPSTER_QUESTIONS", c)        # upfront = the kit default
        self.assertNotIn("LOOPSTER_GATE_STRATEGY", c)
        self.assertNotIn("LOOPSTER_TESTS_FINAL", c)      # off = the kit default
        self.assertIn("watchdog.sh", self.cron_store.read_text(encoding="utf-8"))
        self.assertIn("loopster notify setup desktop", r.stdout)
        self.assertNotIn("Recommended: turn on one notification channel", r.stdout)
        self.assertEqual(git(self.repo, "status", "--short"), "")
        head = git(self.repo, "rev-parse", "HEAD")
        cron = self.cron_store.read_text(encoding="utf-8")
        # re-run: the current values are the defaults, so --yes changes nothing
        r = self.run_wiz("--yes", str(self.repo))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Nothing changed", r.stdout)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
        self.assertEqual(self.cron_store.read_text(encoding="utf-8"), cron)
        self.assertEqual((self.home / "config.env").read_text(encoding="utf-8"), "LOOPSTER_TZ=+03:00\n")

    def test_scripted_answers(self):
        git(self.repo, "init", "-q")
        (self.home).mkdir()
        (self.home / "config.env").write_text("# mine\nLOOPSTER_WEB_PORT=8799\nLOOPSTER_TZ=local\n", encoding="utf-8")
        # install yes, sandbox off, verify full, notify none, autostart no, zone, plan review on,
        # steps at once: 65 is refused and asked again, then 3
        answers = "y\noff\nfull\n\nno\nEurope/Berlin\non\n65\n3\n"
        r = self.run_wiz("--interactive", "--repo", str(self.repo), stdin=answers)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("auto or a whole number from 1 to 64", r.stdout)
        c = self.conf()
        self.assertEqual((c["LOOPSTER_VERIFY"], c["LOOPSTER_PLAN_REVIEW"], c["LOOPSTER_PARALLEL"]), ("full", "on", "3"))
        self.assertNotIn("LOOPSTER_NOTIFY", c)
        # OWNER-UX § 6d.3 (4.7 S007): notifications stay off, but init recommends one channel (ntfy needs no account)
        self.assertIn("recommended ntfy", r.stdout)
        self.assertIn("Recommended: turn on one notification channel", r.stdout)
        self.assertIn("--notify ntfy", r.stdout)
        self.assertEqual((self.home / "config.env").read_text(encoding="utf-8"),
                         "# mine\nLOOPSTER_WEB_PORT=8799\nLOOPSTER_TZ=Europe/Berlin\n")
        self.assertFalse(self.cron_store.exists())

    def test_stage_gate_settings(self):
        # 9 planning questions: gates, then the strategy and (wait-then-default only) the timeout
        r = self.run_wiz("--yes", "--tz", "UTC", "--questions", "gates", "--gate-strategy", "wait-then-default",
                         "--gate-timeout", "6h", str(self.repo))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        c = self.conf()
        self.assertEqual(c.get("LOOPSTER_QUESTIONS"), "gates")
        self.assertEqual(c.get("LOOPSTER_GATE_TIMEOUT"), "6h")
        self.assertNotIn("LOOPSTER_GATE_STRATEGY", c)    # wait-then-default = the kit default
        r = self.run_wiz("--yes", "--gate-strategy", "continue", str(self.repo))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.conf().get("LOOPSTER_QUESTIONS"), self.conf().get("LOOPSTER_GATE_STRATEGY")),
                         ("gates", "continue"))
        # scripted: back to upfront; the strategy question is then not asked
        answers = "\n\n\n\n\n\n\nupfront\n"
        r = self.run_wiz("--interactive", "--repo", str(self.repo), stdin=answers)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.conf().get("LOOPSTER_QUESTIONS", "upfront"), "upfront")
        self.assertNotIn("When a stage's questions are open", r.stdout)
        r = self.run_wiz("--yes", "--gate-timeout", "30s", str(self.repo))
        self.assertEqual(r.returncode, 2)

    def test_tests_final(self):
        # 10 scheduled full test (OWNER-UX § 6n.1 item 5, 4.7 S008b): off is the default and writes nothing
        r = self.run_wiz("--yes", "--tz", "UTC", "--tests-final", "build", str(self.repo))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.conf().get("LOOPSTER_TESTS_FINAL"), "build")
        r = self.run_wiz("--yes", "--tests-final", "off", str(self.repo))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.conf().get("LOOPSTER_TESTS_FINAL", "off"), "off")
        self.assertEqual(self.run_wiz("--yes", "--tests-final", "always", str(self.repo)).returncode, 2)

    def test_no_install_writes_machine_key_only(self):
        git(self.repo, "init", "-q")
        r = self.run_wiz("--yes", "--no-install", "--tz", "UTC", "--repo", str(self.repo))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse((self.repo / "loopster").exists())
        self.assertEqual((self.home / "config.env").read_text(encoding="utf-8"), "LOOPSTER_TZ=UTC\n")

    def test_bad_flag_value_and_declined_git_init(self):
        r = self.run_wiz("--yes", "--no-install", "--tz", "Not/AZone", str(self.repo))
        self.assertEqual(r.returncode, 2)
        r = self.run_wiz("--yes", "--no-git-init", str(self.repo))
        self.assertEqual(r.returncode, 1)
        self.assertIn("not a git repository", r.stderr)
        self.assertFalse((self.repo / ".git").exists())
        for bad in ("0", "65", "many"):
            r = self.run_wiz("--yes", "--parallel", bad, str(self.repo))
            self.assertEqual(r.returncode, 2, bad)

    def test_parallel_automatic_is_the_default_and_a_number_stays(self):
        r = self.run_wiz("--yes", str(self.repo))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("LOOPSTER_PARALLEL", self.conf())     # auto = the kit default: nothing to write
        r = self.run_wiz("--yes", "--parallel", "1", str(self.repo))
        self.assertEqual(self.conf()["LOOPSTER_PARALLEL"], "1", r.stdout + r.stderr)
        r = self.run_wiz("--yes", str(self.repo))
        self.assertEqual(self.conf()["LOOPSTER_PARALLEL"], "1", r.stdout + r.stderr)
        r = self.run_wiz("--yes", "--parallel", "AUTO", str(self.repo))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.conf()["LOOPSTER_PARALLEL"], "auto")

    def test_parallel_of_an_older_loopster_stays_a_number(self):     # before 4.13: 1 to 8, default 1
        sys.path.insert(0, str(WIZ.parent))
        import init_wizard as W
        self.assertTrue(W.takes_auto(KIT))
        (self.repo / "controls.py").write_text('"LOOPSTER_PARALLEL": _k("Throughput", "int", "1", lo=1, hi=8)\n', encoding="utf-8")
        self.assertFalse(W.takes_auto(self.repo))
        self.assertEqual(W.parallel_old("8"), "8")
        for v in ("auto", "9", "0"):
            with self.assertRaises(ValueError):
                W.parallel_old(v)


if __name__ == "__main__":
    unittest.main()
