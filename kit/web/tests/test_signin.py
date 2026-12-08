"""Claude Code sign-in expiry check (OWNER-UX § 6d.3, 4.7 S007): parsing, the 3-day warning, the daily
runner check with a fake clock and a fake `claude` that prints an expiry warning."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ENGINE = ROOT / "kit" / "engine"
sys.path.insert(0, str(ENGINE))
import signin  # noqa: E402

NOW = 1796600000            # a fixed clock (2026-12-06 ~22:53 UTC)
DAY = 86400


def fake_claude(d, out, rc=0):
    p = Path(d) / "claude"
    p.write_text("#!/bin/sh\nif [ \"$1 $2\" = 'auth status' ]; then cat <<'EOF'\n" + out + "\nEOF\nexit " + str(rc)
                 + "\nfi\nexit 0\n")
    p.chmod(p.stat().st_mode | stat.S_IXUSR)
    return str(p)


class Parse(unittest.TestCase):
    def test_iso_date(self):
        self.assertEqual(signin.parse_expiry("Your sign-in expires on 2026-12-08T00:00:00Z.", NOW), 1796688000)

    def test_relative_days(self):
        self.assertEqual(signin.parse_expiry("Warning: your login expires in 2 days", NOW), NOW + 2 * DAY)
        self.assertEqual(signin.parse_expiry("token will expire in 5 hours", NOW), NOW + 5 * 3600)

    def test_json_expires_at_ms_and_s(self):
        self.assertEqual(signin.parse_expiry(json.dumps({"loggedIn": True, "expiresAt": (NOW + DAY) * 1000}), NOW),
                         NOW + DAY)
        self.assertEqual(signin.parse_expiry(json.dumps({"auth": {"tokenExpiry": NOW + DAY}}), NOW), NOW + DAY)

    def test_expired(self):
        self.assertEqual(signin.parse_expiry("Your session has expired. Run /login.", NOW), NOW)

    def test_nothing(self):
        self.assertIsNone(signin.parse_expiry("Logged in as someone (claude.ai)", NOW))
        self.assertIsNone(signin.parse_expiry("", NOW))


class Assess(unittest.TestCase):
    def test_levels(self):
        self.assertEqual(signin.assess(None, NOW)["status"], "unknown")
        self.assertEqual(signin.assess(NOW + 10 * DAY, NOW)["status"], "ok")
        r = signin.assess(NOW + 2 * DAY, NOW)
        self.assertEqual(r["status"], "expiring")
        self.assertEqual(r["days_left"], 2)
        self.assertIn("claude setup-token", r["fix"])
        self.assertEqual(signin.assess(NOW - 1, NOW)["status"], "expired")
        self.assertEqual(signin.assess(NOW + 3 * DAY, NOW)["status"], "expiring")   # 3 days ahead warns
        self.assertEqual(signin.assess(NOW + 4 * DAY, NOW, warn_days=5)["status"], "expiring")


class Daily(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.loop = Path(self.t.name) / "loopster"
        (self.loop / ".state").mkdir(parents=True)

    def tearDown(self):
        self.t.cleanup()

    def run_cli(self, claude, now, *extra):
        r = subprocess.run([sys.executable, "-B", str(ENGINE / "signin.py"), "daily", "--loop", str(self.loop),
                            "--claude", claude, "--now", str(now), "--program", "demo", *extra],
                           capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout.strip().splitlines()

    def test_warns_once_a_day_and_once_per_expiry(self):
        claude = fake_claude(self.t.name, "Logged in.\nWarning: your sign-in expires in 2 days; run claude setup-token")
        rc, out = self.run_cli(claude, NOW)
        self.assertEqual(rc, 0)
        self.assertEqual(out[0].split()[0], "expiring")
        self.assertTrue(out[1].startswith("- 2026-12-06 · Claude Code sign-in expires"))
        self.assertIn("owner: run `claude setup-token`", out[1])
        st = json.loads((self.loop / ".state" / "signin.json").read_text())
        self.assertEqual(st["status"], "expiring")
        self.assertEqual(st["expires"], NOW + 2 * DAY)
        # same day: no second check
        self.assertEqual(self.run_cli(claude, NOW + 3600), (0, []))
        # next day: checked again, the same expiry is not warned twice
        rc, out = self.run_cli(claude, NOW + DAY + 60)
        self.assertEqual(out, [])
        self.assertEqual(json.loads((self.loop / ".state" / "signin.json").read_text())["checked"], NOW + DAY + 60)

    def test_far_expiry_and_unknown_are_quiet(self):
        claude = fake_claude(self.t.name, "Logged in. Sign-in expires in 30 days")
        self.assertEqual(self.run_cli(claude, NOW), (0, []))
        self.assertEqual(json.loads((self.loop / ".state" / "signin.json").read_text())["status"], "ok")
        claude = fake_claude(self.t.name, "Logged in.")
        self.assertEqual(self.run_cli(claude, NOW + 2 * DAY), (0, []))

    def test_missing_claude_is_quiet(self):
        rc, out = self.run_cli(str(Path(self.t.name) / "nope"), NOW)
        self.assertEqual((rc, out), (0, []))

    def test_state_helper(self):
        (self.loop / ".state" / "signin.json").write_text(json.dumps(
            {"checked": NOW, "expires": NOW + 2 * DAY, "status": "expiring"}))
        s = signin.state(str(self.loop), NOW + DAY)
        self.assertEqual(s["status"], "expiring")
        self.assertEqual(s["days_left"], 1)
        self.assertIsNone(signin.state(str(self.loop / "none"), NOW))
        # renewed (a later check found it far away): no warning
        (self.loop / ".state" / "signin.json").write_text(json.dumps(
            {"checked": NOW, "expires": NOW + 300 * DAY, "status": "ok"}))
        self.assertIsNone(signin.state(str(self.loop), NOW))


class Check(unittest.TestCase):
    def test_cli_check_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            claude = fake_claude(d, "Your sign-in expires in 1 day")
            r = subprocess.run([sys.executable, "-B", str(ENGINE / "signin.py"), "check", "--claude", claude,
                                "--now", str(NOW), "--json"], capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(json.loads(r.stdout)["status"], "expiring")
            claude = fake_claude(d, "Logged in")
            r = subprocess.run([sys.executable, "-B", str(ENGINE / "signin.py"), "check", "--claude", claude,
                                "--now", str(NOW)], capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0)
            self.assertIn("unknown", r.stdout)

    def test_non_executable_py_stand_in_runs(self):
        # the PowerShell self-test writes its stand-in claude with Set-Content (no execute bit)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "stand_in.py")
            with open(p, "w", encoding="utf-8") as f:
                f.write("print('Warning: your sign-in expires in 2 days')\n")
            os.chmod(p, 0o644)
            self.assertEqual(signin.check(p, NOW)["status"], "expiring")


if __name__ == "__main__":
    unittest.main()
