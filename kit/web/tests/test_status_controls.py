"""S016: status figures for owner controls (kit/status.py collect(), tables, --steps; dashboard; snapshot)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.normpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, KIT)
sys.path.insert(0, os.path.join(HERE, ".."))
import status as S  # noqa: E402
import dashboard  # noqa: E402
import server as web_server  # noqa: E402

TASKS = """<!-- program: x-ctl -->
# Loop tasks — ctl

## T1 — First

Context: c.

- [x] **S001** {rung:sonnet-medium est:10m tok:1M} One. Verify: ok.
- [ ] **S002** {rung:opus-high est:5m tok:2M} Two. Verify: ok.
- [ ] **S003** {rung:opus-high est:5m tok:2M} Three. Verify: ok.
"""
HOLD_UNTIL = 1900000000
FACTS = {"stop flag": "not set", "autostart": "off", "deferred": "0", "owner queue": "0 line(s)"}


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


class StatusControlsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="loop-status-ctl-")
        self.loop = os.path.join(self.tmp, "loopster")
        write(os.path.join(self.loop, "TASKS.md"), TASKS)
        self.st = os.path.join(self.loop, ".state")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def add_controls(self):
        write(os.path.join(self.st, "controls.json"), json.dumps(
            {"version": 1, "updated": 1796000000, "values": {"SOFT_LIMIT": "20m", "LOOPSTER_CEILING_RUNG": "opus-high"},
             "overrides": {"x-ctl": {"S003": "sonnet-high", "T1": "opus-medium"}, "other": {"S009": "haiku-low"}}}))
        write(os.path.join(self.st, "owner_hold"), "until=%d\nreason=night\nby=cli\nt=1796000000\n" % HOLD_UNTIL)
        write(os.path.join(self.st, "wait"), "kind=hold\nuntil=%d\nreason=owner hold (night)\nsince=1796000000\n" % HOLD_UNTIL)
        write(os.path.join(self.st, "owner_stop_after_program"), "program=x-ctl\n")
        write(os.path.join(self.st, "requests", "20261201T000000.000000-abcdef.json"), json.dumps(
            {"id": "20261201T000000.000000-abcdef", "action": "note", "args": {"step": "S003"}, "source": "web",
             "created": 1796000100}))
        write(os.path.join(self.st, "controls.log"),
              json.dumps({"t": 1796000000, "src": "cli", "actor": "o", "kind": "set", "key": "SOFT_LIMIT",
                          "old": None, "new": "20m", "result": "ok", "id": None}) + "\n" +
              json.dumps({"t": 1796000200, "src": "web", "actor": "o", "kind": "set", "key": "LOOPSTER_CEILING_RUNG",
                          "old": None, "new": "opus-high", "result": "ok", "id": None}) + "\n")

    def collect(self, waiting=None):
        facts = dict(FACTS)
        if waiting:
            facts["waiting"] = waiting
        return S.collect(self.loop, runner_active=True, facts=facts, now=1796000300)

    def test_empty_overlay_changes_nothing(self):
        d = self.collect()
        c = d["controls"]
        self.assertEqual(c["overlay_count"], 0)
        self.assertIsNone(c["hold"])
        self.assertEqual(c["pending_count"], 0)
        self.assertIsNone(c["last_change"])
        self.assertIsNone(d["waiting_until"])
        self.assertNotIn("Controls", S.render(d))
        self.assertEqual(S.controls_lines(c), [])

    def test_collect_with_overlay(self):
        self.add_controls()
        d = self.collect(waiting="owner hold (night) until 2030-03-17 17:46 UTC")
        c = d["controls"]
        self.assertEqual(c["overlay_count"], 2)
        self.assertEqual(c["overlay"], {"SOFT_LIMIT": "20m", "LOOPSTER_CEILING_RUNG": "opus-high"})
        self.assertEqual(c["overrides"], {"S003": "sonnet-high", "T1": "opus-medium"})
        self.assertEqual(c["hold"]["until"], HOLD_UNTIL)
        self.assertEqual(c["hold"]["reason"], "night")
        self.assertEqual(c["wait"]["kind"], "hold")
        self.assertEqual(c["wait"]["until"], HOLD_UNTIL)
        self.assertEqual(c["stop_after_program"], "x-ctl")
        self.assertEqual(c["pending_count"], 1)
        self.assertEqual(c["pending"][0]["action"], "note")
        self.assertEqual(c["last_change"]["key"], "LOOPSTER_CEILING_RUNG")
        self.assertEqual(d["waiting_until"], HOLD_UNTIL)        # an epoch, as dashboard.at() and app.js expect
        text = S.render(d)
        self.assertIn("controls: 2 set", text)
        self.assertIn("owner hold (night) until 2030-03-17 17:46 UTC", text)
        self.assertIn("S003=sonnet-high", text)
        self.assertIn("Requests pending | 1 (note)", text)
        self.assertIn("LOOPSTER_CEILING_RUNG", text)
        self.assertIn("SOFT_LIMIT", json.dumps(d))

    def test_steps_view_untouched(self):
        a = S.render_steps(self.collect())
        self.add_controls()
        self.assertEqual(S.render_steps(self.collect()), a)

    def test_hold_line_without_runner(self):
        self.add_controls()
        r = subprocess.run([sys.executable, "-B", os.path.join(KIT, "status.py"), "--loop", self.loop],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("owner hold (night) until 2030-03-17 17:46 UTC", r.stdout)
        self.assertIn("controls: 2 set", r.stdout)
        r = subprocess.run([sys.executable, "-B", os.path.join(KIT, "status.py"), "--loop", self.loop, "--facts"],
                           capture_output=True, text=True, timeout=60)
        self.assertIn("hold: owner hold (night) until 2030-03-17 17:46 UTC", r.stdout)
        self.assertIn("controls: 2 set (", r.stdout)
        self.assertIn("requests pending: 1 (note)", r.stdout)
        self.assertIn("stop after program: x-ctl", r.stdout)

    def test_dashboard_runner_line_shows_reason(self):
        self.add_controls()
        d = self.collect(waiting="owner hold (night) until 2030-03-17 17:46 UTC")
        txt = dashboard.wait_text(d)
        self.assertIn("owner hold (night)", txt)
        d2 = dict(d, waiting_until=None, wait="waiting for a machine slot (2 of 2 busy) (no end time)")
        self.assertIn("machine slot", dashboard.wait_text(d2))
        self.assertIsNone(dashboard.wait_text(dict(d, waiting_until=None, wait=None)))

    def test_snapshot_carries_controls(self):
        self.assertIn("controls", web_server.SNAPSHOT_KEYS)


if __name__ == "__main__":
    unittest.main()
