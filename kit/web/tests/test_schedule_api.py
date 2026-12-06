"""Web schedule routes (FEATURES § 12.6, S035): GET /api/schedule, POST /api/action schedule-add,
schedule-cancel and scheduler-start, on the fixture platforms of test_controls_api only.

LOOP_KIT_HOME points into the temp folder, so `schedule add` notes its root in a temp scheduler list and the
machine scheduler is never started: scheduler-start runs a stand-in script (SCHEDULER_PY patched).
"""
import json
import os
import stat
import sys
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_controls_api as base  # noqa: E402

loop_web = base.loop_web


class ScheduleApiTest(base.ControlsApiBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()  # its env patch restores os.environ in tearDownClass
        os.environ["LOOP_KIT_HOME"] = str(cls.tmp / "kithome")
        os.environ.pop("CLAUDE_CONFIG_DIR", None)

    def tearDown(self):
        self.action(self.pid_new, "schedule-cancel", {"all": True})

    def sched(self, pid=None):
        return self.request("GET", "/api/schedule?p=" + (pid or self.pid_new))

    def pending(self):
        return [r for r in self.sched()[1]["rules"] if r["state"] == "pending"]

    def add(self, kind, args, **extra):
        a = {"kind": kind, "args": args}
        a.update(extra)
        return self.action(self.pid_new, "schedule-add", a)

    def test_empty_list(self):
        code, v = self.sched()
        self.assertEqual(code, 200, v)
        self.assertEqual([r for r in v["rules"] if r["state"] == "pending"], [])
        self.assertIsNone(v["next"])
        self.assertEqual(v["platform"], self.pid_new)
        self.assertIs(v["scheduler"]["running"], False)

    def test_add_step_rule_listed_and_audited(self):
        code, r = self.add("pause-after-step", ["S002"], hours="2")
        self.assertEqual(code, 200, r)
        self.assertEqual(r["rule"]["kind"], "pause-after-step")
        code, v = self.sched()
        self.assertEqual([x["kind"] for x in self.pending()], ["pause-after-step"])
        self.assertEqual(v["next"]["id"], r["rule"]["id"])
        log = [a for a in self.audit() if "schedule" in json.dumps(a)]
        self.assertTrue(log and base.ACTOR in json.dumps(log[-1]), log)

    def test_time_rule_and_scheduler_hint(self):
        at = int(time.time()) + 3600
        code, r = self.add("resume-at", [str(at)])
        self.assertEqual(code, 200, r)
        self.assertEqual(r["rule"]["at"], at)
        self.assertIs(r["scheduler_running"], False)
        code, r = self.add("pause-at", [str(at + 60)], until=str(at + 7200))
        self.assertEqual(code, 200, r)

    def test_duplicate_conflict_and_done_step(self):
        self.assertEqual(self.add("stop-after-step", ["S001"])[0], 200)
        code, r = self.add("stop-after-step", ["S001"])
        self.assertEqual(code, 409, r)
        code, r = self.add("stop-after-step", ["S999"])
        self.assertEqual(code, 400, r)

    def test_bad_input_refused_before_any_child(self):
        for kind, args, extra in (("rm-rf", ["S001"], {}), ("pause-after-step", ["S0;1"], {}),
                                  ("pause-at", ["-o"], {}), ("pause-at", ["$(id)"], {}),
                                  ("pause-after-step", ["S001", "S002"], {}), ("resume-after", ["x"], {}),
                                  ("pause-after-step", ["S001"], {"hours": "1", "until": "1999999999"}),
                                  ("stop-after-step", ["S001"], {"hours": "1"}),
                                  ("pause-at", ["+5m"], {"note": "x" * 200}), ("pause-at", "+5m", {})):
            with mock.patch.object(loop_web.Handler, "run_controls", side_effect=AssertionError("child ran")):
                code, r = self.add(kind, args, **extra)
            self.assertEqual(code, 400, (kind, args, extra, r))
        code, r = self.add("resume-after", [self.pid_new, "S001"])  # this platform: controls.py refuses it
        self.assertEqual(code, 400, r)

    def test_cancel(self):
        code, r = self.add("pause-after-step", ["S001"])
        rid = r["rule"]["id"]
        self.assertEqual(self.action(self.pid_new, "schedule-cancel", {"id": "r12;"})[0], 400)
        code, c = self.action(self.pid_new, "schedule-cancel", {"id": rid})
        self.assertEqual(code, 200, c)
        self.assertEqual(c["cancelled"], [rid])
        self.assertEqual(self.pending(), [])
        self.assertIn(rid, [x["id"] for x in self.sched()[1]["rules"] if x["state"] == "cancelled"])

    def test_token_required(self):
        code, r = self.request("POST", "/api/action", {"p": self.pid_new, "action": "schedule-add",
                                                         "args": {"kind": "pause-after-step", "args": ["S001"]}},
                               token=None)
        self.assertEqual(code, 401, r)

    def test_old_kit(self):
        code, v = self.sched(self.pid_old)
        self.assertEqual(code, 200, v)
        self.assertEqual(v["rules"], [])
        self.assertTrue(v["error"])
        code, r = self.action(self.pid_old, "schedule-add", {"kind": "pause-after-step", "args": ["S001"]})
        self.assertEqual(code, 409, r)

    def test_scheduler_start(self):
        fake = self.tmp / "fake_scheduler.py"
        fake.write_text("import sys\nprint('started ' + ' '.join(sys.argv[1:]))\n", encoding="utf-8")
        fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
        with mock.patch.object(loop_web, "SCHEDULER_PY", str(fake)):
            code, r = self.action(self.pid_new, "scheduler-start")
        self.assertEqual(code, 200, r)
        self.assertIn("started start", r["output"])


if __name__ == "__main__":
    unittest.main()
