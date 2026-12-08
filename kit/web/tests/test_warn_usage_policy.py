"""4.5 S009t: the plan-usage warning level is ONE machine value, the machine policy key `warn_usage_pct`
(<kit home>/policy.json, default 90, whole number 50–99, audited), not the per-project LOOPSTER_WARN_USAGE_PCT of
S009j. A LOOPSTER_WARN_USAGE_PCT set before (the loop's controls overlay, its models.conf, the machine config.env) is
read once as the policy value, only while the policy has none, with a line in the policy log."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

KIT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, KIT)
import controls as C  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="warnpct-"))
        self.loop = self.tmp / "repo" / "loopster"
        (self.loop / ".state").mkdir(parents=True)
        self.env = {"LOOPSTER_POLICY": str(self.tmp / "kit" / "policy.json"), "LOOPSTER_WEB_STATE": str(self.tmp / "state"),
                    "LOOPSTER_CONFIG": str(self.tmp / "config.env"), "LOOPSTER_HOME": str(self.tmp / "kit")}
        p = mock.patch.dict(os.environ, self.env)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def policy(self):
        return C.read_policy()[0]

    def log(self):
        return C.read_policy_log(50)


class Validation(Base):
    def test_range_and_type(self):
        self.assertEqual(C.WARN_USAGE_DEFAULT, 90)
        self.assertEqual(C.validate_policy({"warn_usage_pct": 75}), {"warn_usage_pct": 75})
        self.assertEqual(C.validate_policy({"warn_usage_pct": "60"}), {"warn_usage_pct": 60})
        for bad in (49, 100, 0, "x", True, 12.5, None, [90]):
            with self.assertRaises(C.ControlError, msg=repr(bad)):
                C.validate_policy({"warn_usage_pct": bad})

    def test_effective_value(self):
        self.assertEqual(C.warn_usage_pct(), 90)                       # no policy file: the default
        C.policy_set({"warn_usage_pct": 80})
        self.assertEqual(C.warn_usage_pct(), 80)
        self.assertEqual(C.warn_usage_pct({"warn_usage_pct": 70}), 70)
        self.assertEqual(C.warn_usage_pct({}), 90)
        e = self.log()[-1]
        self.assertEqual((e["key"], e["old"], e["new"]), ("warn_usage_pct", None, 80))

    def test_cli_show_set_unset(self):
        run = lambda *a: subprocess.run([sys.executable, "-B", os.path.join(KIT, "controls.py"), "--loop-dir",
                                         str(self.loop), "policy", *a], capture_output=True, text=True,
                                        env=dict(os.environ, **self.env), timeout=60)
        r = run("show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("warn_usage_pct=90 (default)", r.stdout)
        r = run("set", "warn_usage_pct", "120")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("50-99", r.stderr)
        r = run("set", "warn_usage_pct", "85")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.policy()["warn_usage_pct"], 85)
        self.assertIn("warn_usage_pct=85", run("show").stdout)
        self.assertEqual(json.loads(run("show", "--json").stdout)["warn_usage_pct"], 85)
        r = run("unset", "warn_usage_pct")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("warn_usage_pct", self.policy())

    def test_retired_setting(self):
        self.assertNotIn("LOOPSTER_WARN_USAGE_PCT", C.CATALOGUE)
        # an old overlay value is no error: the key moved to the machine policy
        C.overlay_path(self.loop).write_text(json.dumps({"version": C.OVERLAY_VERSION, "updated": 1,
                                                         "values": {"LOOPSTER_WARN_USAGE_PCT": "70"},
                                                         "overrides": {}}))
        _, errors = C.effective(self.loop, environ={}, with_errors=True)
        self.assertEqual([e for e in errors if "LOOPSTER_WARN_USAGE_PCT" in e], [])


class Migration(Base):
    def overlay(self, v):
        C.overlay_path(self.loop).write_text(json.dumps({"version": C.OVERLAY_VERSION, "updated": 1,
                                                         "values": {"LOOPSTER_WARN_USAGE_PCT": v}, "overrides": {}}))

    def test_from_models_conf_once(self):
        (self.loop / "models.conf").write_text('LOOPSTER_WARN_USAGE_PCT=75\n')
        line = C.migrate_warn_usage(self.loop)
        self.assertIn("75", line)
        self.assertEqual(self.policy()["warn_usage_pct"], 75)
        e = self.log()[-1]
        self.assertEqual((e["key"], e["new"], e["src"]), ("warn_usage_pct", 75, "migrate"))
        self.assertIn("models.conf", e["result"])
        # once: unset afterwards stays unset, a changed old value is not read again
        C.policy_set({"warn_usage_pct": None})
        (self.loop / "models.conf").write_text('LOOPSTER_WARN_USAGE_PCT=60\n')
        self.assertIsNone(C.migrate_warn_usage(self.loop))
        self.assertNotIn("warn_usage_pct", self.policy())

    def test_policy_value_wins(self):
        C.policy_set({"warn_usage_pct": 88})
        self.overlay("70")
        self.assertIsNone(C.migrate_warn_usage(self.loop))
        self.assertEqual(self.policy()["warn_usage_pct"], 88)

    def test_overlay_before_models_conf_and_machine_config(self):
        (self.loop / "models.conf").write_text('LOOPSTER_WARN_USAGE_PCT=75\n')
        Path(self.env["LOOPSTER_CONFIG"]).write_text("LOOPSTER_WARN_USAGE_PCT=65\n")
        self.overlay("70")
        self.assertIn("70", C.migrate_warn_usage(self.loop))
        self.assertEqual(self.policy()["warn_usage_pct"], 70)

    def test_machine_config_without_loop(self):
        Path(self.env["LOOPSTER_CONFIG"]).write_text("LOOPSTER_WARN_USAGE_PCT=65\n")
        self.assertIn("65", C.migrate_warn_usage(None))
        self.assertEqual(self.policy()["warn_usage_pct"], 65)

    def test_old_range_and_bad_values(self):
        self.overlay("100")                      # the old range ended at 100: kept as the highest level, 99
        C.migrate_warn_usage(self.loop)
        self.assertEqual(self.policy()["warn_usage_pct"], 99)

    def test_nothing_set_nothing_written(self):
        self.assertIsNone(C.migrate_warn_usage(self.loop))
        self.assertFalse(Path(self.env["LOOPSTER_POLICY"]).exists())
        (self.loop / "models.conf").write_text('LOOPSTER_WARN_USAGE_PCT=abc\n')
        self.assertIsNone(C.migrate_warn_usage(self.loop))
        self.assertNotIn("warn_usage_pct", self.policy())

    def test_runner_lines_migrate_and_stay_parseable(self):
        (self.loop / "models.conf").write_text('LOOPSTER_WARN_USAGE_PCT=72\n')
        r = subprocess.run([sys.executable, "-B", os.path.join(KIT, "controls.py"), "--loop-dir", str(self.loop),
                            "policy", "runner", "--platform", "repo-abc123"], capture_output=True, text=True,
                           env=dict(os.environ, **self.env), timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        keys = [ln.split("=", 1)[0] for ln in r.stdout.splitlines()]
        self.assertEqual(keys[:5], ["valid", "max", "rank", "weekly", "five_hour"])
        self.assertEqual(self.policy()["warn_usage_pct"], 72)


if __name__ == "__main__":
    unittest.main()
