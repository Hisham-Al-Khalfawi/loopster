"""Scheduled controls engine (FEATURES § 12.6): kit/engine/scheduled.py and `controls.py schedule …`.

Fixture platforms live in temporary folders; no test reads or writes a real platform.
"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

WEB = Path(__file__).resolve().parent.parent
KIT = WEB.parent
sys.path.insert(0, str(KIT / "engine"))
sys.path.insert(0, str(KIT))
import controls  # noqa: E402
import scheduled  # noqa: E402

TASKS = """<!-- program: {slug} -->
# Tasks

## T1 — Things

- [x] **S001** {{rung:sonnet-medium}} first. Verify: true
- [ ] **S002** {{rung:sonnet-medium}} second. Verify: true
- [ ] **S003** {{rung:sonnet-medium}} third. Verify: true
- [~] **S004** {{rung:sonnet-medium}} deferred. Verify: true
"""

NOW = int(datetime(2026, 12, 6, 10, 0, tzinfo=timezone.utc).timestamp())   # 13:00 at GMT+3


def utc(*a):
    return int(datetime(*a, tzinfo=timezone.utc).timestamp())


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sched-test-"))
        self.home = self.tmp / "kit-home"
        self.home.mkdir()
        self.env = mock.patch.dict(os.environ, {"LOOPSTER_HOME": str(self.home), "LOOPSTER_TZ": "+3",
                                                "LOOPSTER_WEB_ROOTS": str(self.tmp / "projects"),
                                                "LOOPSTER_CONTROLS_ACTOR": "tester"})
        self.env.start()
        os.environ.pop("LOOPSTER_CONTROLS_SRC", None)
        self.live = mock.patch.object(scheduled, "_live_roots", lambda: [])   # no tmux / crontab of this machine
        self.live.start()
        self.a = self.platform("alpha", "prog-a")
        self.b = self.platform("beta", "prog-b")
        self.started = []
        self.start = mock.patch.object(scheduled, "run_start",
                                       lambda loop_dir: self.started.append(Path(loop_dir)) or (0, "started"))
        self.start.start()

    def tearDown(self):
        self.start.stop()
        self.live.stop()
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def platform(self, name, slug):
        loop = self.tmp / "projects" / name / "loopster"
        (loop / ".state").mkdir(parents=True)
        (loop / "runner.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        (loop / "TASKS.md").write_text(TASKS.format(slug=slug), encoding="utf-8")
        return loop

    def pid(self, loop):
        return scheduled.platform_id(os.path.realpath(str(loop.parent)))

    def tick(self, loop, sid):
        p = loop / "TASKS.md"
        p.write_text(p.read_text(encoding="utf-8").replace(f"- [ ] **{sid}**", f"- [x] **{sid}**"),
                     encoding="utf-8")

    def archive(self, loop, slug, stamp="20261206-1200"):
        d = loop / "archive" / f"{stamp}-{slug}"
        d.mkdir(parents=True)
        shutil.move(str(loop / "TASKS.md"), str(d / "TASKS.md"))
        (loop / "TASKS.md").write_text(TASKS.format(slug="next-prog"), encoding="utf-8")

    def rules(self, loop):
        return json.loads((loop / ".state" / "schedule.json").read_text(encoding="utf-8"))["rules"]


class TimeForms(Base):
    def test_epoch_iso_relative(self):
        self.assertEqual(scheduled.parse_time(str(NOW + 600), NOW), NOW + 600)
        self.assertEqual(scheduled.parse_time("2026-12-06T18:00:00+03:00", NOW), utc(2026, 12, 6, 15, 0))
        self.assertEqual(scheduled.parse_time("2026-12-06T15:00Z", NOW), utc(2026, 12, 6, 15, 0))
        self.assertEqual(scheduled.parse_time("+30m", NOW), NOW + 1800)
        self.assertEqual(scheduled.parse_time("+2h", NOW), NOW + 7200)

    def test_iso_without_zone_refused(self):
        with self.assertRaisesRegex(controls.ControlError, "zone"):
            scheduled.parse_time("2026-12-06T18:00", NOW)

    def test_hhmm_in_fixed_offset(self):
        self.assertEqual(scheduled.parse_time("14:00", NOW, tz="+3"), utc(2026, 12, 6, 11, 0))
        self.assertEqual(scheduled.parse_time("12:00", NOW, tz="+3"), utc(2026, 12, 7, 9, 0))   # past today: tomorrow
        self.assertEqual(scheduled.parse_time("14:00", NOW, tz="+05:30"), utc(2026, 12, 7, 8, 30))
        self.assertEqual(scheduled.parse_time("14:00", NOW), utc(2026, 12, 6, 11, 0))         # LOOPSTER_TZ=+3

    def test_hhmm_in_zone_across_dst(self):
        if scheduled.config._zone("Europe/Berlin") is None:
            self.skipTest("no zoneinfo data")
        now = utc(2026, 3, 28, 12, 0)                       # Saturday, CET (+1); DST starts Sunday 02:00
        self.assertEqual(scheduled.parse_time("10:00", now, tz="Europe/Berlin"), utc(2026, 3, 29, 8, 0))
        self.assertEqual(scheduled.parse_time("14:00", now, tz="Europe/Berlin"), utc(2026, 3, 28, 13, 0))

    def test_past_and_far_future_refused(self):
        for bad in (str(NOW - 60), "2026-12-01T00:00Z", "+0m", str(NOW + 31 * 86400), "+800h"):
            with self.assertRaises(controls.ControlError, msg=bad):
                scheduled.parse_time(bad, NOW, check=True)
        for bad in ("noon", "25:00", "12:60", "+5d", "1.5h", ""):
            with self.assertRaises(controls.ControlError, msg=bad):
                scheduled.parse_time(bad, NOW)

    def test_show_time_in_display_zone(self):
        self.assertEqual(scheduled.show_time(utc(2026, 12, 6, 15, 0), tz="+3"), "2026-12-06 18:00 GMT+3")


class AddRules(Base):
    def test_every_kind(self):
        a = self.a
        r1 = scheduled.add(a, "pause-at", ["18:00"], hours="2", now=NOW)
        self.assertEqual((r1["kind"], r1["at"], r1["pause"]), ("pause-at", utc(2026, 12, 6, 15, 0), {"hours": "2"}))
        r2 = scheduled.add(a, "pause-after-step", ["S002"], now=NOW)
        self.assertEqual((r2["step"], r2["program"], r2["pause"]), ("S002", "prog-a", {}))
        r3 = scheduled.add(a, "stop-after-step", ["S003"], now=NOW)
        r4 = scheduled.add(a, "resume-at", ["+2h"], now=NOW)
        r5 = scheduled.add(a, "start-at", [str(NOW + 600)], now=NOW)
        r6 = scheduled.add(a, "resume-after", [self.pid(self.b), "S002"], now=NOW)
        self.assertEqual((r6["watch"]["platform"], r6["watch"]["step"], r6["watch"]["program"]),
                         (self.pid(self.b), "S002", "prog-b"))
        r7 = scheduled.add(a, "resume-after", [self.pid(self.b), "prog-b"], now=NOW)
        self.assertEqual((r7["watch"].get("step"), r7["watch"]["program"]), (None, "prog-b"))
        rules = self.rules(a)
        self.assertEqual([r["id"] for r in rules], [r["id"] for r in (r1, r2, r3, r4, r5, r6, r7)])
        for r in rules:
            self.assertRegex(r["id"], r"^r[0-9a-f]{8}$")
            self.assertEqual((r["state"], r["by"], r["created"]), ("pending", "tester", NOW))
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE((a / ".state" / "schedule.json").stat().st_mode), 0o600)
        log = [e for e in controls.read_log(a) if e["kind"] == "schedule"]
        self.assertEqual([e["key"] for e in log], ["add"] * 7)
        self.assertEqual(log[0]["new"]["id"], r1["id"])
        self.assertIn(str(a.parent.resolve()), (self.home / "scheduler" / "platforms").read_text(encoding="utf-8"))

    def test_step_checks(self):
        a = self.a
        for args, msg in ((["S001"], "already done"), (["S009"], "not a step"), (["S004"], "deferred"),
                          (["s002"], "step id"), ([], "one step id")):
            with self.assertRaisesRegex(controls.ControlError, msg):
                scheduled.add(a, "pause-after-step", args, now=NOW)
        (a / ".state" / "current").write_text("program=prog-a\nstep=S002\nstarted=1\n", encoding="utf-8")
        scheduled.add(a, "stop-after-step", ["S002"], now=NOW)        # the running step is allowed

    def test_resume_after_checks(self):
        a, b = self.a, self.b
        cases = ((["nope-123456", "S002"], "no platform"), ([self.pid(a), "S002"], "this platform"),
                 ([self.pid(b), "S001"], "already done"), ([self.pid(b), "S009"], "not a step"),
                 ([self.pid(b), "other-prog"], "not active or queued"), ([self.pid(b)], "platform id and"))
        for args, msg in cases:
            with self.assertRaisesRegex(controls.ControlError, msg):
                scheduled.add(a, "resume-after", args, now=NOW)
        (b / "queue").mkdir()
        (b / "queue" / "002-later.md").write_text("<!-- program: later -->\n# x\n", encoding="utf-8")
        r = scheduled.add(a, "resume-after", [self.pid(b), "later"], now=NOW)
        self.assertEqual(r["watch"]["program"], "later")

    def test_options_duplicates_and_cap(self):
        a = self.a
        with self.assertRaisesRegex(controls.ControlError, "only for pause"):
            scheduled.add(a, "resume-at", ["+1h"], hours="2", now=NOW)
        with self.assertRaisesRegex(controls.ControlError, "one of"):
            scheduled.add(a, "pause-at", ["+1h"], hours="2", indefinite=True, now=NOW)
        with self.assertRaisesRegex(controls.ControlError, "after the pause starts"):
            scheduled.add(a, "pause-at", ["+2h"], until="+1h", now=NOW)
        with self.assertRaisesRegex(controls.ControlError, "hours"):
            scheduled.add(a, "pause-at", ["+1h"], hours="0.1", now=NOW)
        with self.assertRaisesRegex(controls.ControlError, "kind"):
            scheduled.add(a, "pause-soon", ["+1h"], now=NOW)
        r = scheduled.add(a, "pause-at", ["+1h"], until="+3h", note="lunch", now=NOW)
        self.assertEqual((r["pause"], r["note"]), ({"until": NOW + 3 * 3600}, "lunch"))
        with self.assertRaisesRegex(controls.ConflictError, "already scheduled"):
            scheduled.add(a, "pause-at", ["+1h"], until="+3h", now=NOW)
        for i in range(19):
            scheduled.add(a, "start-at", [f"+{i + 2}h"], now=NOW)
        with self.assertRaisesRegex(controls.ConflictError, "20 pending"):
            scheduled.add(a, "start-at", ["+30h"], now=NOW)

    def test_cancel_and_list(self):
        a = self.a
        r1 = scheduled.add(a, "pause-at", ["+1h"], now=NOW)
        r2 = scheduled.add(a, "start-at", ["+2h"], now=NOW)
        scheduled.add(a, "resume-at", ["+3h"], now=NOW)
        self.assertEqual([r["id"] for r in scheduled.cancel(a, r1["id"])], [r1["id"]])
        with self.assertRaisesRegex(controls.ConflictError, "no pending rule"):
            scheduled.cancel(a, r1["id"])
        with self.assertRaisesRegex(controls.ControlError, "rule id"):
            scheduled.cancel(a, "x; rm")
        self.assertEqual(len(scheduled.list_rules(a)), 2)
        self.assertEqual(len(scheduled.list_rules(a, all_=True)), 3)
        self.assertEqual(scheduled.next_rule(scheduled.list_rules(a))["id"], r2["id"])
        self.assertEqual(len(scheduled.cancel(a, all_=True)), 2)
        self.assertEqual(scheduled.list_rules(a), [])
        keys = [e["key"] for e in controls.read_log(a) if e["kind"] == "schedule"]
        self.assertEqual(keys.count("cancel"), 3)

    def test_history_trimmed_to_50(self):
        a = self.a
        for i in range(60):
            r = scheduled.add(a, "start-at", ["+1h"], now=NOW + i)
            scheduled.cancel(a, r["id"])
        scheduled.add(a, "start-at", ["+2h"], now=NOW)
        rules = self.rules(a)
        self.assertEqual(len(rules), 51)
        self.assertEqual(sum(r["state"] == "pending" for r in rules), 1)


class LiveRoots(unittest.TestCase):
    @unittest.skipIf(scheduled.os_compat.IS_WINDOWS, "tmux")
    def test_runner_sessions_old_and_new_names(self):
        """4.9 runners run as `loopster-<name>-<hash>`; a 4.x runner `loop-<name>-<hash>` still counts until 5.0."""
        out = "loopster-acme-abcdef\t/r/new\nloop-shop-123456\t/r/old\nloop-sched\t/r/sched\nwork\t/r/x\n"  # names: old
        fake = lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=out, stderr="")  # noqa: E731
        with mock.patch.object(scheduled.subprocess, "run", fake), \
                mock.patch.object(scheduled, "scheduler_dir", lambda: Path("/nonexistent-sched")):
            self.assertEqual(scheduled._live_roots(), ["/r/new", "/r/old"])


class Due(unittest.TestCase):
    def rule(self, kind, **kw):
        r = {"id": "r0000000" + str(len(kind) % 10), "kind": kind, "state": "pending"}
        r.update(kw)
        return r

    def test_table(self):
        t = 1_800_000_000
        cases = [
            (self.rule("pause-at", at=t + 60), {}, None),
            (self.rule("pause-at", at=t), {}, "fire"),
            (self.rule("resume-at", at=t - 3600), {}, "fire"),
            (self.rule("start-at", at=t - 13 * 3600), {}, "missed"),
            (self.rule("pause-after-step", step="S002"), {"pending": True}, None),
            (self.rule("pause-after-step", step="S002"), {"done": True}, "fire"),
            (self.rule("stop-after-step", step="S002"), {"gone": True}, "expired"),
            (self.rule("resume-after", watch={}), {"done": True}, "fire"),
            (self.rule("resume-after", watch={}), {"gone": True}, "expired"),
            (dict(self.rule("pause-at", at=t), state="fired"), {}, None),
        ]
        for rule, fact, want in cases:
            facts = {rule["id"]: next(iter(fact), None)} if fact else {}
            got = scheduled.due(t, {"rules": [rule], "facts": facts})
            self.assertEqual(got[0]["do"] if got else None, want, (rule, fact))

    def test_kinds_filter(self):
        t = 1_800_000_000
        rules = [self.rule("pause-at", at=t), dict(self.rule("start-at", at=t), id="r00000009")]
        got = scheduled.due(t, {"rules": rules, "facts": {}, "kinds": scheduled.START_KINDS})
        self.assertEqual([d["rule"]["kind"] for d in got], ["start-at"])


class Fire(Base):
    def test_pause_at_fires_once(self):
        r = scheduled.add(self.a, "pause-at", ["+1h"], hours="2", now=NOW)
        self.assertEqual(scheduled.fire(self.a, now=NOW + 1800), [])
        out = scheduled.fire(self.a, now=NOW + 3600)
        self.assertEqual(out[0]["line"], f"schedule fired: pause-at 2026-12-06 14:00 GMT+3 ({r['id']})")
        hold = controls._read_kv(self.a / ".state" / "owner_hold")
        self.assertEqual((hold["reason"], hold["until"]), (f"schedule {r['id']}", str(NOW + 3600 + 7200)))
        self.assertEqual(self.rules(self.a)[0]["state"], "fired")
        self.assertEqual(scheduled.fire(self.a, now=NOW + 3700), [])
        keys = [e["key"] for e in controls.read_log(self.a) if e["kind"] == "schedule"]
        self.assertEqual(keys, ["add", "fired"])

    def test_after_step_rules(self):
        p = scheduled.add(self.a, "pause-after-step", ["S002"], now=NOW)
        s = scheduled.add(self.a, "stop-after-step", ["S003"], now=NOW)
        self.assertEqual(scheduled.fire(self.a, now=NOW), [])
        self.tick(self.a, "S002")
        out = scheduled.fire(self.a, now=NOW + 5)
        self.assertEqual([o["rule"]["id"] for o in out], [p["id"]])
        self.assertEqual(controls._read_kv(self.a / ".state" / "owner_hold")["until"], "0")   # indefinite
        self.tick(self.a, "S003")
        scheduled.fire(self.a, now=NOW + 10)
        self.assertTrue(scheduled.stop_flag(self.a).exists())
        self.assertEqual([r["state"] for r in self.rules(self.a)], ["fired", "fired"])
        self.assertEqual(s["id"], self.rules(self.a)[1]["id"])

    def test_step_rule_fires_after_archive_and_expires_when_removed(self):
        p = scheduled.add(self.a, "pause-after-step", ["S003"], now=NOW)
        q = scheduled.add(self.a, "stop-after-step", ["S002"], now=NOW)
        self.tick(self.a, "S003")
        self.archive(self.a, "prog-a")
        out = {o["rule"]["id"]: o["do"] for o in scheduled.fire(self.a, now=NOW + 5)}
        self.assertEqual(out, {p["id"]: "fire", q["id"]: "expired"})
        self.assertEqual([r["state"] for r in self.rules(self.a)], ["fired", "expired"])
        self.assertFalse(scheduled.stop_flag(self.a).exists())

    def test_resume_at_releases_and_starts(self):
        controls.action_pause(self.a, indefinite=True)
        scheduled.add(self.a, "resume-at", ["+1h"], now=NOW)
        scheduled.fire(self.a, now=NOW + 3600)
        self.assertFalse((self.a / ".state" / "owner_hold").exists())
        self.assertEqual(self.started, [self.a])

    def test_start_kinds_leave_an_active_runner(self):
        controls.action_pause(self.a, indefinite=True)
        scheduled.add(self.a, "start-at", ["+1h"], now=NOW)
        with mock.patch.object(scheduled, "runner_active", lambda loop_dir: True):
            out = scheduled.fire(self.a, now=NOW + 3600)
        self.assertEqual(self.started, [])
        self.assertIn("runner already active", out[0]["result"])
        self.assertTrue((self.a / ".state" / "owner_hold").exists())        # start-at leaves a pause

    def test_missed_after_12h(self):
        r = scheduled.add(self.a, "start-at", ["+1h"], now=NOW)
        out = scheduled.fire(self.a, now=NOW + 3600 + 13 * 3600)
        self.assertEqual(out[0]["line"], f"schedule missed: start-at 2026-12-06 14:00 GMT+3 (13h late)")
        self.assertEqual(self.rules(self.a)[0]["state"], "missed")
        self.assertEqual(self.started, [])
        self.assertIn("missed", [e["key"] for e in controls.read_log(self.a) if e["kind"] == "schedule"])
        self.assertEqual(r["id"], self.rules(self.a)[0]["id"])

    def test_resume_after_step_and_program(self):
        r1 = scheduled.add(self.a, "resume-after", [self.pid(self.b), "S002"], now=NOW)
        r2 = scheduled.add(self.a, "resume-after", [self.pid(self.b), "prog-b"], now=NOW)
        before = (self.b / "TASKS.md").read_text(encoding="utf-8")
        self.assertEqual(scheduled.fire(self.a, now=NOW + 5), [])
        self.assertEqual((self.b / "TASKS.md").read_text(encoding="utf-8"), before)
        self.assertEqual(sorted(os.listdir(self.b / ".state")), [])              # nothing written there
        self.tick(self.b, "S002")
        self.assertEqual([o["rule"]["id"] for o in scheduled.fire(self.a, now=NOW + 10)], [r1["id"]])
        self.assertEqual(self.started, [self.a])
        self.tick(self.b, "S003")
        self.archive(self.b, "prog-b")
        self.assertEqual([o["rule"]["id"] for o in scheduled.fire(self.a, now=NOW + 20)], [r2["id"]])
        self.assertEqual(self.started, [self.a, self.a])

    def test_resume_after_program_with_older_archive_of_same_slug(self):
        self.archive(self.b, "prog-b", stamp="20261101-0000")
        (self.b / "TASKS.md").write_text(TASKS.format(slug="prog-b"), encoding="utf-8")
        scheduled.add(self.a, "resume-after", [self.pid(self.b), "prog-b"], now=NOW)
        self.assertEqual(scheduled.fire(self.a, now=NOW + 5), [])
        self.archive(self.b, "prog-b", stamp="20261206-1300")
        self.assertEqual(len(scheduled.fire(self.a, now=NOW + 10)), 1)

    def test_failed_action_is_recorded(self):
        scheduled.add(self.a, "pause-at", ["+1h"], until="+2h", now=NOW)
        out = scheduled.fire(self.a, now=NOW + int(2.5 * 3600))     # the pause's end has passed
        self.assertEqual(out[0]["rule"]["state"], "failed")
        self.assertEqual(self.rules(self.a)[0]["state"], "failed")
        self.assertIn("future", self.rules(self.a)[0]["result"])


@unittest.skipIf(os.name == "nt", "POSIX start.sh fixture")
class Cli(Base):
    def ctl(self, *args, check=True):
        env = dict(os.environ)
        r = subprocess.run([sys.executable, "-B", str(KIT / "controls.py"), "--loop-dir", str(self.a)] + list(args),
                           capture_output=True, text=True, env=env, timeout=60)
        if check:
            self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def test_add_list_cancel_due(self):
        self.assertIn("pause-after-step", self.ctl("schedule", "--help").stdout)
        self.assertIn("--indefinite", self.ctl("schedule", "add", "--help").stdout)
        out = self.ctl("schedule", "add", "pause-at", "+2h", "--hours", "1", "--note", "tea").stdout
        self.assertRegex(out, r"^schedule: added r[0-9a-f]{8} pause-at ")
        rules = json.loads(self.ctl("schedule", "list", "--json").stdout)["rules"]
        self.assertEqual((len(rules), rules[0]["note"]), (1, "tea"))
        r = self.ctl("schedule", "add", "pause-after-step", "S001", check=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("already done", r.stderr)
        out = self.ctl("schedule", "add", "start-at", "+1h").stdout
        self.assertIn("machine scheduler is not running", out)
        self.assertEqual(self.ctl("schedule", "due").stdout.strip(), "")
        due = self.ctl("schedule", "due", "--now", str(int(time.time()) + 3700)).stdout
        self.assertIn("start-at", due)
        self.assertEqual(self.ctl("schedule", "cancel", "--all").stdout.count("cancelled"), 2)

    def test_fire_once_under_two_callers(self):
        start = self.a / "start.sh"
        start.write_text('#!/bin/sh\necho x >> "$(dirname "$0")/started.txt"\n', encoding="utf-8")
        start.chmod(0o755)
        self.start.stop()
        try:
            scheduled.add(self.a, "start-at", ["+1h"])
            later = str(int(time.time()) + 3700)
            argv = [sys.executable, "-B", str(KIT / "controls.py"), "--loop-dir", str(self.a),
                    "schedule", "due", "--fire", "--now", later]
            procs = [subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                     for _ in range(2)]
            outs = [p.communicate(timeout=60)[0] for p in procs]
        finally:
            self.start.start()
        self.assertEqual(sum("schedule fired: start-at" in o for o in outs), 1, outs)
        self.assertEqual((self.a / "started.txt").read_text(encoding="utf-8"), "x\n")
        self.assertEqual(self.rules(self.a)[0]["state"], "fired")


class NextDisplay(Base):
    """S033: status (table and --steps), the dashboard, controls.py show and the tree show the next scheduled action."""

    def test_next_info(self):
        self.assertIsNone(scheduled.next_info(self.a))
        scheduled.add(self.a, "pause-after-step", ["S002"], now=NOW)
        n = scheduled.next_info(self.a)
        self.assertEqual((n["kind"], n["args"], n["at"], n["text"], n["pending"]),
                         ("pause-after-step", "S002", None, "pause after S002", 1))
        scheduled.add(self.a, "resume-at", [str(NOW + 3600)], now=NOW)
        n = scheduled.next_info(self.a)
        self.assertEqual((n["kind"], n["at"], n["pending"]), ("resume-at", NOW + 3600, 2))
        self.assertEqual(n["text"], "resume at 2026-12-06 14:00 GMT+3 (+1 more)")
        scheduled.add(self.b, "resume-after", [self.pid(self.a), "S003"], now=NOW)
        self.assertEqual(scheduled.next_info(self.b)["text"], f"resume after {self.pid(self.a)} S003")
        (self.a / ".state" / "schedule.json").write_text("{broken", encoding="utf-8")
        self.assertIsNone(scheduled.next_info(self.a))

    def test_status_dashboard_show_and_tree(self):
        import status
        import dashboard
        sys.path.insert(0, str(WEB))
        import model
        self.assertIsNone(status.controls_facts(str(self.a))["next_scheduled"])
        scheduled.add(self.a, "stop-after-step", ["S003"], now=NOW)
        c = status.controls_facts(str(self.a))
        self.assertEqual(c["next_scheduled"]["text"], "stop after S003")
        self.assertIn("next scheduled: stop after S003", status.controls_lines(c))
        self.assertEqual(dashboard.sched_text({"controls": c}), "next scheduled: stop after S003")
        scheduled.add(self.a, "pause-at", [str(NOW + 7200)], now=NOW)
        c = status.controls_facts(str(self.a))
        self.assertEqual(dashboard.sched_text({"controls": c}),
                         "next scheduled: pause at %s (+1 more)" % dashboard.at(NOW + 7200))
        d = status.collect(str(self.a), runner_active=False)
        self.assertIn("- **Next scheduled:** pause at 2026-12-06 15:00 GMT+3 (+1 more)", status.render_steps(d))
        self.assertIn("| Next scheduled | pause at 2026-12-06 15:00 GMT+3 (+1 more) |", status.render(d))
        view = controls.full_view(self.a)
        self.assertEqual(view["state"]["next_scheduled"]["kind"], "pause-at")
        tree = model.build_tree(str(self.a), runner_active=False)
        self.assertEqual(tree["next_scheduled"]["at"], NOW + 7200)


class ProblemKinds(Base):
    """S023b, FEATURES § 14.7: scheduled retry-now, resolve and skip write the § 14.7 request at their time."""

    def block(self, *sids):
        (self.a / ".state" / "blocked.json").write_text(json.dumps(
            {"program": "prog-a", "blocked": [{"step": s, "kind": "env_fault", "reason": "probe"} for s in sids]}),
            encoding="utf-8")

    def requests(self):
        d = self.a / ".state" / "requests"
        return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(d.glob("*.json"))] if d.is_dir() else []

    def test_add_checks_step_and_reason(self):
        E = controls.ControlError
        for kind, kw, text in (("skip", {"step": "S002"}, "skip needs --reason"),
                               ("resolve", {}, "resolve needs --step"),
                               ("skip", {"reason": "x"}, "skip needs --step"),
                               ("resolve", {"step": "s2"}, "bad step id"),
                               ("resolve", {"step": "S001"}, "S001 is already done"),
                               ("resolve", {"step": "S004"}, "S004 is deferred"),
                               ("skip", {"step": "S009", "reason": "x"}, "not a step of the active program"),
                               ("retry-now", {"reason": "x"}, "--reason is only for resolve and skip"),
                               ("pause-at", {"step": "S002"}, "--step is only for retry-now, resolve and skip"),
                               ("skip", {"step": "S002", "reason": "x" * 201}, "reason is longer than 200"),
                               ("skip", {"step": "S002", "reason": "<!-- x"}, "reason must not hold")):
            with self.assertRaises(E, msg=(kind, kw)) as cm:
                scheduled.add(self.a, kind, ["+1h"], now=NOW, **kw)
            self.assertIn(text, str(cm.exception))
        with self.assertRaises(E):
            scheduled.add(self.a, "skip", ["+1h"], hours="2", step="S002", reason="x", now=NOW)
        with self.assertRaises(E):
            scheduled.add(self.a, "retry-now", ["S002"], now=NOW)    # the time is the argument
        r = scheduled.add(self.a, "retry-now", ["+1h"], now=NOW)
        self.assertEqual((r["step"], scheduled.args_text(r)), (None, "at 2026-12-06 14:00 GMT+3"))
        s = scheduled.add(self.a, "skip", ["+1h"], step="S002", reason="probe broken", now=NOW)
        self.assertEqual((s["step"], s["reason"], scheduled.args_text(s)),
                         ("S002", "probe broken", "S002 at 2026-12-06 14:00 GMT+3"))
        v = scheduled.add(self.a, "resolve", ["+1h"], step="S003", now=NOW)
        self.assertEqual(v["reason"], None)
        with self.assertRaises(E):   # the same rule twice
            scheduled.add(self.a, "skip", ["+1h"], step="S002", reason="other words", now=NOW)
        log = [e for e in controls.read_log(self.a) if e["kind"] == "schedule" and e["key"] == "add"]
        self.assertEqual(log[1]["new"]["args"], "S002 at 2026-12-06 14:00 GMT+3")
        self.assertEqual(log[1]["new"]["reason"], "probe broken")

    def test_fire_writes_the_request_with_the_schedule_actor(self):
        self.block("S003")
        s = scheduled.add(self.a, "skip", ["+1h"], step="S002", reason="probe broken", now=NOW)
        v = scheduled.add(self.a, "resolve", ["+1h"], step="S003", reason="fixed the disk", now=NOW)
        t = scheduled.add(self.a, "retry-now", ["+2h"], step="S003", now=NOW)
        self.assertEqual(scheduled.fire(self.a, now=NOW + 1800), [])
        os.environ["LOOPSTER_CONTROLS_ACTOR"] = "someone-else"
        out = scheduled.fire(self.a, now=NOW + 3600)
        self.assertEqual([o["line"] for o in out],
                         [f"schedule fired: skip S002 at 2026-12-06 14:00 GMT+3 ({s['id']})",
                          f"schedule fired: resolve S003 at 2026-12-06 14:00 GMT+3 ({v['id']})"])
        reqs = self.requests()
        self.assertEqual(sorted((q["action"], json.dumps(q["args"], sort_keys=True), q["actor"], q["source"])
                                for q in reqs),
                         [("resolve", '{"reason": "fixed the disk", "step": "S003"}', "tester", "cli"),
                          ("skip", '{"reason": "probe broken", "step": "S002"}', "tester", "cli")])
        self.assertRegex(out[0]["result"], r"^request [0-9]{8}T[0-9.]+-[0-9a-f]{6} queued$")
        out = scheduled.fire(self.a, now=NOW + 7200)
        self.assertEqual(out[0]["do"], "fire")
        self.assertEqual([q["action"] for q in self.requests()].count("retry-now"), 1)
        self.assertEqual([r["state"] for r in self.rules(self.a)], ["fired", "fired", "fired"])
        audit = [e for e in controls.read_log(self.a) if e["kind"] == "request"]
        self.assertEqual({e["actor"] for e in audit}, {"tester"})

    def test_web_source_and_refusal_at_fire_time(self):
        os.environ["LOOPSTER_CONTROLS_SRC"] = "web"
        os.environ["LOOPSTER_CONTROLS_ACTOR"] = "web-abc123"
        v = scheduled.add(self.a, "resolve", ["+1h"], step="S002", now=NOW)
        r = scheduled.add(self.a, "retry-now", ["+1h"], now=NOW)
        out = scheduled.fire(self.a, now=NOW + 3600)
        self.assertEqual([o["line"] for o in out],
                         [f"schedule failed: resolve S002 at 2026-12-06 14:00 GMT+3 ({v['id']}): S002 is not blocked",
                          f"schedule failed: retry-now at 2026-12-06 14:00 GMT+3 ({r['id']}): nothing to retry: "
                          "no step is blocked and the runner does not wait"])
        self.assertEqual([x["state"] for x in self.rules(self.a)], ["failed", "failed"])
        self.assertEqual(self.rules(self.a)[0]["result"], "failed: S002 is not blocked")
        self.assertEqual(self.requests(), [])
        self.block("S002")
        scheduled.add(self.a, "resolve", ["+2h"], step="S002", now=NOW)
        scheduled.fire(self.a, now=NOW + 7200)
        q = self.requests()[0]
        self.assertEqual((q["action"], q["source"], q["actor"], q["args"]),
                         ("resolve", "web", "web-abc123", {"step": "S002", "reason": "owner resolved"}))

    def test_next_info_and_cli(self):
        scheduled.add(self.a, "skip", [str(NOW + 3600)], step="S002", reason="x", now=NOW)
        n = scheduled.next_info(self.a)
        self.assertEqual((n["kind"], n["args"], n["at"], n["text"]),
                         ("skip", "2026-12-06 14:00 GMT+3", NOW + 3600, "skip S002 at 2026-12-06 14:00 GMT+3"))
        scheduled.cancel(self.a, all_=True)
        scheduled.add(self.a, "retry-now", [str(NOW + 3600)], now=NOW)
        self.assertEqual(scheduled.next_info(self.a)["text"], "retry now at 2026-12-06 14:00 GMT+3")
        scheduled.cancel(self.a, all_=True)
        cli = Cli.ctl
        self.assertIn("retry-now", cli(self, "schedule", "--help").stdout)
        self.assertIn("--reason", cli(self, "schedule", "add", "--help").stdout)
        out = cli(self, "schedule", "add", "skip", "+1h", "--step", "S002", "--reason", "probe broken").stdout
        self.assertRegex(out, r"^schedule: added r[0-9a-f]{8} skip S002 at ")
        self.assertNotIn("machine scheduler", out)
        r = cli(self, "schedule", "add", "skip", "+2h", "--step", "S003", check=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("skip needs --reason", r.stderr)
        rows = json.loads(cli(self, "schedule", "list", "--json").stdout)["rules"]
        self.assertEqual((rows[0]["step"], rows[0]["reason"]), ("S002", "probe broken"))
        self.assertIn("skip S002 at", cli(self, "schedule", "list").stdout)


if __name__ == "__main__":
    unittest.main()
