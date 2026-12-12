"""Server routes of the problems model and the dependency graph (FEATURES § 14.8, § 14.10; S017):
GET /api/problems, GET /api/deps (active, queued, archived, unknown key), the snapshot's `problems` and its change
check, /api/step `deps`, POST /api/action retry-now / resolve / skip with the admin token, a scoped token with and
without each permission and no token, hub dump rows with problem counts, and the new loopster.log event types.
Fixture platforms in a temp dir (test_controls_api), a temp LOOPSTER_HOME for tokens.json, a free port."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "engine"))
sys.path.insert(0, str(HERE))
import server as web_server  # noqa: E402
import model  # noqa: E402
import hub  # noqa: E402
import permissions  # noqa: E402
import tokens  # noqa: E402
import test_controls_api as base  # noqa: E402

TASKS = """<!-- program: demo -->
# Loop tasks — demo

## Context loading

- `cat loopster/RULES.md`.

## T1 — first

- [x] **S001** {rung:sonnet-high est:5m tok:1M} first step. Verify: true
- [ ] **S002** {rung:sonnet-high est:5m tok:1M par} second step. Verify: true
- [ ] **S003** {rung:sonnet-high est:5m tok:1M after:S002} third step. Verify: true
- [ ] **S004** {rung:sonnet-high est:5m tok:1M par} fourth step. Verify: true
- [ ] **S005** {rung:sonnet-high est:5m tok:1M after:S004} fifth step. Verify: true
"""
QUEUED = """<!-- program: other -->
# Loop tasks — other

## T1 — one

- [ ] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: true
- [ ] **S002** {rung:sonnet-high est:5m tok:1M} two. Verify: true
"""


def blocked_doc(*steps):
    rows = [{"step": s, "since": 1796544600, "clock_started": 1796544000, "waited": 300, "kind": "probe",
             "scope": "step", "fault": "probe:false", "reason": "probe `false` exited 1", "probe": "false",
             "parked": None, "last_check": 1796544700, "next_check": 1796545000, "checks": 1,
             "check_result": "probe exited 1", "held_up": ["S003"], "by": "runner"} for s in steps]
    return json.dumps({"version": 1, "program": "demo", "clocks": {}, "blocked": rows, "history": {}})


class ProblemsWebTest(base.ControlsApiBase):
    @classmethod
    def setUpClass(cls):
        cls.kithome = Path(tempfile.mkdtemp(prefix="loopkithome."))
        cls.khpatch = mock.patch.dict(os.environ, {"LOOPSTER_HOME": str(cls.kithome)})
        cls.khpatch.start()
        super().setUpClass()
        cls.store = tokens.Store(cls.kithome / "tokens.json")
        loop = cls.new / "loopster"
        (loop / "TASKS.md").write_text(TASKS, encoding="utf-8")
        (loop / "queue").mkdir(exist_ok=True)
        (loop / "queue" / "010-other.md").write_text(QUEUED, encoding="utf-8")
        arch = loop / "archive" / "2026-12-01-older"
        arch.mkdir(parents=True)
        (arch / "TASKS.md").write_text(QUEUED.replace("other", "older").replace("[ ]", "[x]"), encoding="utf-8")
        base.git(cls.new, "add", "-f", "loopster/TASKS.md")
        base.git(cls.new, "commit", "-qm", "fixture steps")
        # the old platform: a loop installed before 4.2 has no engine/problems.py
        os.remove(cls.old / "loopster" / "engine" / "problems.py")

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.khpatch.stop()
        shutil.rmtree(cls.kithome, True)

    def setUp(self):
        self.httpd.auth._bad.clear()
        self.httpd.auth._locked_until = None
        self.state(self.new, "blocked.json").write_text(blocked_doc("S002"), encoding="utf-8")
        req = self.state(self.new, "requests")
        if req.is_dir():
            shutil.rmtree(req)

    def get_json(self, path):
        return self.request("GET", path)

    # ---- read routes ---------------------------------------------------------------------------------------
    def test_problems_route(self):
        st, d = self.get_json("/api/problems?p=" + self.pid_new)
        self.assertEqual(st, 200, d)
        self.assertEqual((d["version"], d["program"]), (1, "demo"))
        p = next(x for x in d["problems"] if x["id"] == "blocked:S002")
        self.assertEqual((p["severity"], p["reason"]), ("red", "probe `false` exited 1"))
        self.assertIn("detail", p)
        self.assertGreaterEqual(d["counts"]["red"], 1)
        st, d = self.get_json("/api/problems?p=" + self.pid_old)
        self.assertEqual((st, d), (200, {"version": 1, "unsupported": "kit older than 4.2", "problems": []}))
        self.assertEqual(self.get_json("/api/problems?p=nosuch")[0], 404)

    def test_snapshot_carries_problems_without_detail(self):
        st, d = self.get_json("/api/snapshot?p=" + self.pid_new)
        self.assertEqual(st, 200)
        pr = d["problems"]
        self.assertEqual(set(pr), {"counts", "items"})
        self.assertIn("blocked:S002", [p["id"] for p in pr["items"]])
        self.assertTrue(all("detail" not in p for p in pr["items"]))
        self.assertEqual(pr["counts"]["red"], sum(1 for p in pr["items"] if p["severity"] == "red"))
        st, d = self.get_json("/api/snapshot?p=" + self.pid_old)
        self.assertEqual(d["problems"]["unsupported"], "kit older than 4.2")
        self.assertEqual(d["problems"]["items"], [])

    def test_platform_rows_carry_problem_counts(self):
        """S018: the overview's project cards show a red or amber dot with the count (red + amber)."""
        st, rows = self.get_json("/api/platforms")
        self.assertEqual(st, 200)
        new = next(r for r in rows if r["id"] == self.pid_new)
        self.assertGreaterEqual(new["problems"], 1)
        self.assertGreaterEqual(new["problems_red"], 1)
        old = next(r for r in rows if r["id"] == self.pid_old)
        self.assertNotIn("problems", old)

    def test_tree_status_has_no_problems(self):
        st, d = self.get_json("/api/tree?p=" + self.pid_new)
        self.assertNotIn("problems", d["status"])

    def test_deps_route(self):
        st, d = self.get_json("/api/deps?p=" + self.pid_new)
        self.assertEqual(st, 200, d)
        self.assertEqual((d["origin"], d["key"], d["program"]), ("active", "active:demo", "demo"))
        by = {s["id"]: s for s in d["steps"]}
        self.assertEqual(by["S002"]["display_state"], "blocked")
        self.assertEqual(by["S002"]["problem"], "blocked:S002")
        self.assertEqual(by["S003"]["held_by"], ["S002"])
        self.assertIsNone(by["S004"]["problem"])
        self.assertEqual(by["S001"]["display_state"], "done")
        self.assertIn(["S002", "S003"], d["edges"])
        self.assertEqual(self.get_json("/api/deps?p=%s&program=active:demo" % self.pid_new)[1]["steps"], d["steps"])
        st, q = self.get_json("/api/deps?p=%s&program=q:010-other" % self.pid_new)
        self.assertEqual((st, q["origin"], q["key"]), (200, "queued", "q:010-other"))
        self.assertEqual([s["display_state"] for s in q["steps"]], ["ready", "waiting"])
        self.assertTrue(all(s["problem"] is None for s in q["steps"]))
        st, a = self.get_json("/api/deps?p=%s&program=a:2026-12-01-older" % self.pid_new)
        self.assertEqual((st, a["origin"]), (200, "archived"))
        self.assertEqual({s["display_state"] for s in a["steps"]}, {"done"})
        self.assertEqual(self.get_json("/api/deps?p=%s&program=q:nosuch" % self.pid_new)[0], 404)
        self.assertEqual(self.get_json("/api/deps?p=%s&program=../x" % self.pid_new)[0], 400)
        # an older loop: the graph without live states or problems
        st, o = self.get_json("/api/deps?p=" + self.pid_old)
        self.assertEqual(st, 200, o)
        self.assertTrue(all(s["problem"] is None for s in o["steps"]))

    def test_step_deps(self):
        st, d = self.get_json("/api/step?p=%s&program=active:demo&step=S002" % self.pid_new)
        self.assertEqual(st, 200, d)
        self.assertEqual(d["deps"], {"kind": "par", "depends_on": [{"id": "S001", "state": "done"}],
                                     "holds_up": [{"id": "S003", "state": "waiting"}], "holds_up_total": 1,
                                     "problems": ["blocked:S002"]})
        d = self.get_json("/api/step?p=%s&program=active:demo&step=S003" % self.pid_new)[1]
        self.assertEqual(d["deps"]["depends_on"], [{"id": "S001", "state": "done"}, {"id": "S002", "state": "blocked"}])
        self.assertEqual((d["deps"]["holds_up"], d["deps"]["problems"]), ([], []))
        d = self.get_json("/api/step?p=%s&program=q:010-other&step=S002" % self.pid_new)[1]
        self.assertEqual(d["deps"]["kind"], "barrier")
        self.assertEqual(d["deps"]["depends_on"], [{"id": "S001", "state": "ready"}])

    def test_step_pitfalls_and_guard_fields(self):   # FEATURES § 18.3 (4.7 S018)
        d = self.get_json("/api/step?p=%s&program=active:demo&step=S004" % self.pid_new)[1]
        self.assertEqual(d["pitfalls"], [])                       # no knowledge files
        kdir = self.new / "loopster" / "knowledge"
        kdir.mkdir(exist_ok=True)
        facts = kdir / "facts.md"
        metrics = self.new / "loopster" / "metrics.jsonl"
        old_m = metrics.read_text(encoding="utf-8") if metrics.exists() else None
        try:
            facts.write_text("# Facts\n\n## Learned pitfalls {#k-pitfalls}\n\nlead\n\n"
                             "### `pytest` not found → `python3 -m pytest` {#k-pit-0a1b2c3d}\n\n"
                             "Learned: 2026-12-07 · confirmations 3 · evidence demo S004/1, S005/1, S002/2\n\n"
                             "- When: x.\n", encoding="utf-8")
            with open(metrics, "a", encoding="utf-8") as f:
                f.write(json.dumps({"program": "demo", "step": "S004", "attempt": 1, "rung": "sonnet-high",
                                    "outcome": "incomplete", "guard_nudges": 1, "guard_trigger": "repeat",
                                    "guard_looping": 1, "guard_stop": "note"}) + "\n")
            d = self.get_json("/api/step?p=%s&program=active:demo&step=S004" % self.pid_new)[1]
            self.assertEqual(d["pitfalls"], [{"anchor": "k-pit-0a1b2c3d", "title": "`pytest` not found → `python3 -m pytest`",
                                              "confirmations": 3, "learned": "2026-12-07", "in_topic": True}])
            a = [x for x in d["attempts"] if x.get("guard_trigger")]
            self.assertEqual([(x["guard_nudges"], x["guard_trigger"], x["guard_looping"], x["guard_stop"]) for x in a],
                             [(1, "repeat", 1, "note")])
        finally:
            shutil.rmtree(kdir, True)
            if old_m is None:
                metrics.unlink()
            else:
                metrics.write_text(old_m, encoding="utf-8")

    # ---- the change check ----------------------------------------------------------------------------------
    def test_new_problem_broadcasts_a_snapshot(self):
        plat = self.httpd.registry.get(self.pid_new)
        w = web_server.Watch(plat)
        client = web_server.Client()
        w.clients.add(client)
        self.state(self.new, "blocked.json").write_text(blocked_doc(), encoding="utf-8")
        w.start(plat.snapshot())
        self.assertFalse(w.tick())
        self.state(self.new, "blocked.json").write_text(blocked_doc("S002", "S004"), encoding="utf-8")
        self.assertTrue(w.tick())
        events = []
        while not client.q.empty():
            events.append(client.q.get_nowait())
        snaps = [json.loads(data) for ev, data in events if ev == "snapshot"]
        self.assertEqual(len(snaps), 1, events)
        self.assertIn("blocked:S004", [p["id"] for p in snaps[0]["problems"]["items"]])

    # ---- actions -------------------------------------------------------------------------------------------
    def test_actions_with_the_admin_token(self):
        # resolve first: without a runner it is applied at once (a pending retry-now or skip would queue it)
        code, r = self.action(self.pid_new, "resolve", {"step": "S1;x"})
        self.assertEqual((code, r["field"]), (400, "step"))
        code, r = self.action(self.pid_new, "resolve", {"step": "S002", "reason": "fixed the db"})
        self.assertEqual(code, 200, r)
        self.assertEqual(r["result"], "applied")
        left = json.loads(self.state(self.new, "blocked.json").read_text(encoding="utf-8"))
        self.assertEqual([b["step"] for b in left["blocked"]], [])
        code, r = self.action(self.pid_new, "resolve", {"step": "S002"})
        self.assertEqual((code, r["error"]), (400, "S002 is not blocked"))
        self.state(self.new, "blocked.json").write_text(blocked_doc("S002"), encoding="utf-8")
        code, r = self.action(self.pid_new, "retry-now", {"step": "S002"})
        self.assertIn(code, (200, 202), r)
        self.assertTrue(r["ok"])
        code, r = self.action(self.pid_new, "retry-now", {"step": "S004"})
        self.assertEqual((code, r["error"]), (400, "S004 is not blocked"))
        code, r = self.action(self.pid_new, "skip", {"step": "S004", "reason": "db down"})
        self.assertEqual((code, r["field"]), (400, "confirm"))
        code, r = self.action(self.pid_new, "skip", {"step": "S004"}, confirm="S004")
        self.assertEqual(code, 400, r)
        self.assertIn("reason", r["error"])
        code, r = self.action(self.pid_new, "skip", {"step": "S004", "reason": "db down"}, confirm="S004")
        self.assertEqual(code, 202, r)
        self.assertEqual(r["result"], "pending")
        actors = {e.get("actor") for e in self.audit() if e.get("key") in ("retry-now", "resolve", "skip")}
        self.assertIn(base.ACTOR, actors)
        self.assertTrue(all(a.startswith("web:") for a in actors), actors)  # every one sent from the web

    def test_actions_need_their_permission(self):
        _, secret = self.make("ops", ["request.retry-now"], platforms=[self.pid_new])
        for action, args, confirm in (("resolve", {"step": "S002"}, None),
                                      ("skip", {"step": "S004", "reason": "x"}, "S004")):
            body = {"p": self.pid_new, "action": action, "args": args}
            if confirm:
                body["confirm"] = confirm
            code, r = self.request("POST", "/api/action", body, token=secret)
            self.assertEqual((code, r["permission"]), (403, "request." + action))
            self.assertEqual(r["error"], "needs permission request." + action)
        code, r = self.request("POST", "/api/action", {"p": self.pid_new, "action": "retry-now",
                                                        "args": {"step": "S002"}}, token=secret)
        self.assertIn(code, (200, 202), r)
        code, r = self.request("POST", "/api/action", {"p": self.pid_new, "action": "retry-now",
                                                        "args": {"step": "S002"}}, token=None)
        self.assertEqual(code, 401)
        code, r = self.action(self.pid_old, "retry-now", {"step": "S002"})
        self.assertEqual(code, 409, r)

    def make(self, label, perms, **kw):
        entry, secret = self.store.create(label, perms, **kw)
        self.addCleanup(lambda: self.store.revoke(entry["id"]) if self.store.get(entry["id"])["state"] == "active"
                        else None)
        return entry, secret

    def test_permission_table(self):
        for a in ("retry-now", "resolve", "skip"):
            self.assertIn(a, web_server.FULL_ACTIONS)
            self.assertEqual(permissions.ACTION_PERM[a], "request." + a)
            self.assertIn(a, hub.ACTION_VERBS + hub.FULL_VERBS)  # hub verbs since 4.12 (HUB-REMOTE § 3.2)
        for r in ("GET /api/problems", "GET /api/deps"):
            self.assertEqual(web_server.ROUTE_PERMS[r], "none")

    # ---- hub -----------------------------------------------------------------------------------------------
    def test_hub_dump_rows(self):
        reg = self.httpd.registry
        row = web_server.dump_row(reg.get(self.pid_new), None)
        self.assertGreaterEqual(row["problems"], 1)
        self.assertGreaterEqual(row["problems_red"], 1)
        old = web_server.dump_row(reg.get(self.pid_old), None)
        self.assertNotIn("problems", old)
        self.assertIn("problems", hub.ROW_KEYS)
        self.assertIn("problems_red", hub.ROW_KEYS)
        dump = dict(web_server.dump_head(), platforms=[row, old])
        rows = hub.check_dump(json.loads(json.dumps(dump)))["platforms"]
        self.assertEqual((rows[0]["problems"], rows[0]["problems_red"]), (row["problems"], row["problems_red"]))
        self.assertNotIn("problems", rows[1])


class LogEventTypesTest(unittest.TestCase):
    LINES = [
        ("blocked: S010 — probe: probe `x` exited 2; waited 5 min (LOOPSTER_BLOCK_AFTER=5m); nothing to park", "blocked"),
        ("skip ahead: S012 (S010 blocked; held up: S011)", "skip_ahead"),
        ("blocked check: S010 — still failing (probe exited 2)", "blocked_check"),
        ("unblocked: S010 — probe passed; runs next", "unblocked"),
        ("waiting on blocked: S010 (held up: 2); next check in 4 min (until 10:05 UTC)", "waiting_blocked"),
        ("unpark: S010 — restored 3 files from loopster/parked/S010", "unpark"),
        ("unpark conflict: S010 — a.py; branch loopster/parked/S010 kept; starting clean", "unpark"),
        ("park failed: S010 — git refused; not skipping ahead", "park_failed"),
        ("same fault: S012 — probe as blocked S010; Loopster waits (not the step's fault)", "same_fault"),
        ("connection: down (api.anthropic.com https: timeout); Loopster waits, no step is blocked", "connection"),
        ("connection: back", "connection"),
    ]

    def test_types(self):
        for text, typ in self.LINES:
            ev = model.parse_log_line("[2026-12-06 10:00:00 UTC] " + text, "demo")
            self.assertEqual(ev["type"], typ, text)
            if typ != "connection":
                self.assertEqual(ev["step"], "S012" if text.startswith(("skip", "same")) else "S010", text)

    def test_guard_and_pitfall_types(self):   # FEATURES § 18.3 (4.7 S018)
        for text, typ, step in [
                ("loop guard: S010 looping (repeat: pytest, 4 times; 1 redirect)", "looping", "S010"),
                ("loop guard: S010 ending the attempt (repeat)", "looping", "S010"),
                ("pitfall learned: k-pit-0a1b2c3d — `pytest` not found → `python3 -m pytest` (3 confirmations: a)",
                 "pitfall_learned", None),
                ("pitfall dropped: k-pit-0a1b2c3d — `pytest` not found → `python3 -m pytest` (contradicted)",
                 "pitfall_dropped", None),
                ("pitfalls: facts.md has uncommitted changes; skipped", "other", None),
                ("loop guard: settings file missing; off", "other", None)]:
            ev = model.parse_log_line("[2026-12-06 10:00:00 UTC] " + text, "demo")
            self.assertEqual((ev["type"], ev.get("step")), (typ, step), text)

    def test_blocked_wait(self):
        lines = ["[2026-12-06 10:00:00 UTC] waiting on blocked: S010 (held up: 2); next check in 5 min (until 10:05 UTC)",
                 "[2026-12-06 10:05:00 UTC] waiting on blocked: S010 (held up: 2); next check in 5 min (until 10:10 UTC)",
                 "[2026-12-06 10:07:00 UTC] unblocked: S010 — probe passed; runs next"]
        evs = [model.parse_log_line(x, "demo") for x in lines]
        w = model.waits(evs, now=evs[-1]["t"] + 600)
        self.assertEqual(len(w), 1, w)
        self.assertEqual((w[0]["kind"], w[0]["from"], w[0]["to"], w[0]["open"]),
                         ("blocked", evs[0]["t"], evs[2]["t"], False))


if __name__ == "__main__":
    unittest.main()
