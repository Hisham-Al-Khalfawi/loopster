"""Overview data (FEATURES § 19.2, 4.8 S008): kit/engine/overview.py hourly aggregates (incremental reads, filters,
bucket keys, sums equal to status.py --json), the hub dump's `overview` block, and GET /api/overview (access none;
an unmonitored project is never opened)."""
import builtins
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.dirname(HERE)
KIT = os.path.dirname(WEB)
for p in (WEB, KIT, os.path.join(KIT, "engine")):
    if p not in sys.path:
        sys.path.insert(0, p)
import hub  # noqa: E402
import server as web_server  # noqa: E402
import overview as ov  # noqa: E402
import status as S  # noqa: E402

T0 = 1796600000 // 3600 * 3600  # an hour boundary
TASKS = """<!-- program: demo -->
Queued-by: alice
# Loop tasks — demo

## T1 — Build

- [x] **S001** {rung:opus-medium est:10m tok:1M} First.
- [x] **S002** {rung:opus-medium est:10m tok:1M} Second.
- [ ] **S003** {rung:sonnet-low est:5m tok:1M} Third.
"""


def write(path, text, mode="w"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode, encoding="utf-8") as f:
        f.write(text)


def line(step, outcome, started, secs, tok, **kw):
    r = {"program": "demo", "step": step, "outcome": outcome, "started": started, "ended": started + secs,
         "secs": secs, "tokens_total": tok, "rung": kw.pop("rung", "opus-medium"), "attempt": 1}
    r.update(kw)
    return json.dumps(r) + "\n"


LINES = [
    line("S001", "no_progress", T0 + 100, 300, 1000, cost_usd=0.5),
    line("S001", "done", T0 + 1000, 600, 2000, cost_usd=1.0),
    line("S002", "limit", T0 + 4000, 60, 100, cost_usd=0.1),
    line("S002", "done", T0 + 7300, 600, 3000, rung="codex:gpt-5.2", agent="codex", provider="openai",
         model="gpt-5.2", account="cx", actor="bob", tokens={"input": 1000, "output": 2000}),
    json.dumps({"kind": "verify", "program": "demo", "step": "S002", "rung": "opus-medium", "started": T0 + 8000,
                "ended": T0 + 8100, "tokens_total": 500, "cost_usd": 0.25}) + "\n",
]


def platform(root, lines=LINES):
    write(os.path.join(root, "loopster", "runner.sh"), "#!/bin/sh\n")
    write(os.path.join(root, "loopster", "TASKS.md"), TASKS)
    write(os.path.join(root, "loopster", "metrics.jsonl"), "".join(lines))
    return os.path.join(root, "loopster")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="overview.")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.loop = platform(os.path.join(self.tmp, "alpha"))
        self.cache = os.path.join(self.tmp, "state", "overview", "alpha.json")

    def agg(self):
        a = ov.Aggregate(self.loop, self.cache)
        a.refresh()
        return a

    def filters(self, **q):
        return ov.parse_query(q, T0 + 20000)


class Buckets(Base):
    def test_keys_and_sums(self):
        a = self.agg()
        keys = sorted(a.buckets)
        self.assertIn((T0, "claude", "opus", "medium", "default", "alice"), keys)
        self.assertIn((T0 + 7200, "openai", "gpt-5.2", None, "cx", "bob"), keys)
        s = a.buckets[(T0, "claude", "opus", "medium", "default", "alice")]
        self.assertEqual((s["attempts"], s["counted"], s["finished"], s["secs"], s["tokens"]), (2, 2, 1, 900, 3000))
        self.assertAlmostEqual(s["cost_usd"], 1.5)
        lim = a.buckets[(T0 + 3600, "claude", "opus", "medium", "default", "alice")]
        self.assertEqual((lim["attempts"], lim["counted"]), (1, 0))  # a limit wait is not counted
        ver = a.buckets[(T0 + 7200, "claude", "opus", "medium", "default", "alice")]
        self.assertEqual((ver["attempts"], ver["tokens"], ver["cost_attempts"]), (0, 500, 1))  # verify: spend only
        # steps: S001 finished after two counted attempts (retried), S002 after one counted (limit not counted)
        self.assertEqual(sorted((k[0], n) for _t, k, n in a.facts), [("claude", 2), ("openai", 1)])

    def test_cache_file_is_private_and_reused(self):
        self.agg()
        self.assertEqual(os.stat(self.cache).st_mode & 0o777, 0o600)
        b = ov.Aggregate(self.loop, self.cache)
        b.refresh()
        self.assertEqual(b.reads, 0)  # nothing changed: the cache file answers
        self.assertEqual(len(b.buckets), len(self.agg().buckets))

    def test_incremental_and_rewrite(self):
        a = self.agg()
        self.assertEqual(a.reads, 1)
        self.assertFalse(a.refresh())
        self.assertEqual(a.reads, 1)
        write(os.path.join(self.loop, "metrics.jsonl"), line("S003", "done", T0 + 9000, 60, 70, rung="sonnet-low"), "a")
        with mock.patch.object(ov.json, "loads", wraps=json.loads) as loads:
            self.assertTrue(a.refresh())
        self.assertEqual(loads.call_count, 1)  # only the appended line is parsed
        self.assertIn((T0 + 7200, "claude", "sonnet", "low", "default", "alice"), a.buckets)
        write(os.path.join(self.loop, "metrics.jsonl"), LINES[0])  # rewritten shorter: rebuilt whole
        self.assertTrue(a.refresh())
        self.assertEqual(sum(s["attempts"] for s in a.buckets.values()), 1)
        self.assertEqual(a.facts, [])

    def test_partial_line_waits(self):
        a = self.agg()
        n = sum(s["attempts"] for s in a.buckets.values())
        write(os.path.join(self.loop, "metrics.jsonl"), line("S003", "done", T0 + 9000, 60, 70)[:-10], "a")
        a.refresh()
        self.assertEqual(sum(s["attempts"] for s in a.buckets.values()), n)


class Query(Base):
    def test_parse(self):
        f = self.filters()
        self.assertEqual((f["range"], f["until"] - f["since"], f["provider"]), ("7d", 7 * 86400, "all"))
        self.assertIsNone(self.filters(range="all")["since"])
        f = ov.parse_query({"from": ["2026-12-01"], "to": ["2026-12-01"]}, T0, lambda t: 3 * 3600)
        self.assertEqual(f["until"] - f["since"], 86400)
        for q, bad in (({"range": "1y"}, "range"), ({"provider": "a b"}, "provider"), ({"from": "12/01"}, "from"),
                       ({"zzz": "1"}, "zzz"), ({"range": ["7d", "30d"]}, "range")):
            with self.assertRaises(ValueError) as e:
                ov.parse_query(q, T0)
            self.assertEqual(e.exception.args[0], bad)

    def answer(self, **q):
        a = self.agg()
        f = self.filters(**q)
        st = S.collect(self.loop, runner_active=False, facts={})
        row = {"id": "alpha", "name": "alpha", "runner_active": False, "steps_done": 2, "steps_total": 3}
        card = ov.card("alpha", "alpha", "local", row, st, a, f)
        return ov.answer([("local", "alpha", "alpha", a)], [card], [], [], {}, f, T0 + 20000, {}, lambda t: 0), st

    def test_matches_status_json(self):
        out, st = self.answer(range="all")
        c = out["projects"][0]
        self.assertEqual((c["steps_done"], c["steps_total"], c["pace"], c["finish"]),
                         (st["steps_done"], st["steps_total"], st["pace"], st["eta_busy"]))
        self.assertEqual(c["tokens"], st["tokens_all"])
        self.assertAlmostEqual(c["cost"]["usd"], st["cost_all"])
        self.assertEqual(c["state"]["state"], "stopped")  # steps pending, no runner
        self.assertEqual(c["providers"], ["claude", "openai"])
        prov = {r["provider"]: r for r in out["providers"]}
        self.assertEqual(prov["claude"]["steps"] + prov["openai"]["steps"], st["steps_done"])
        self.assertEqual((prov["claude"]["retried_steps"], prov["openai"]["retried_steps"]), (1, 0))
        self.assertEqual(sum(r["attempts"] for r in out["models"]),
                         sum(1 for x in LINES if '"kind"' not in x))
        people = {r["actor"]: r for r in out["people"]}
        self.assertEqual((people["alice"]["attempts"], people["bob"]["attempts"]), (3, 1))
        self.assertEqual(people["bob"]["name"], "bob")
        acc = {r["label"]: r for r in out["accounts"]}
        self.assertEqual(acc["cx"]["projects"], ["alpha"])

    def test_filters_and_series(self):
        out, _st = self.answer(range="all", provider="openai")
        self.assertEqual([r["provider"] for r in out["providers"]], ["openai"])
        self.assertEqual(out["projects"][0]["providers"], ["claude", "openai"])  # cards: every provider
        out, _st = self.answer(range="24h")
        self.assertEqual(out["range"]["bucket"], "hour")
        ser = out["series"]
        self.assertEqual(len(ser["buckets"]), 25)  # now is mid-hour: both ends partial
        self.assertEqual(set(ser["by"]), set(ov.BREAKDOWNS))
        self.assertEqual(sum(sum(v["tokens"]) for v in ser["by"]["provider"].values()), 6600)
        out, _st = self.answer(range="30d")
        self.assertEqual(out["range"]["bucket"], "day")

    def test_other_series(self):
        a = ov.Source()
        for i in range(12):
            s = ov.new_sums()
            s["tokens"] = 100 + i
            a.buckets[(T0, "p%d" % i, "m", None, "default", "x")] = s
        f = self.filters(range="all")
        ser, _unit = ov.series([("local", "x", "x", a)], f, lambda t: 0, {})
        self.assertEqual(len(ser["by"]["provider"]), ov.SERIES_MAX + 1)
        self.assertEqual(sum(ser["by"]["provider"]["Other"]["tokens"]), 100 + 101 + 102 + 103)


class States(unittest.TestCase):
    def test_project_state(self):
        st = ov.project_state
        self.assertEqual(st({"steps_total": 3, "steps_done": 1})["state"], "stopped")
        self.assertEqual(st({"steps_total": 3, "steps_done": 1, "runner_active": True})["state"], "running")
        self.assertEqual(st({"steps_total": 3, "steps_done": 1, "hold": True})["state"], "paused")
        self.assertEqual(st({"steps_total": 3, "steps_done": 1, "runner_active": True, "stop_flag": True})["state"],
                         "stopping")
        self.assertEqual(st({"steps_total": 3, "steps_done": 1, "runner_active": True,
                             "wait": {"kind": "env"}})["state"], "stopped")
        self.assertEqual(st({"steps_total": 3, "steps_done": 3})["state"], "none")


class Dump(Base):
    def test_block_round_trip_through_check_dump(self):
        a = self.agg()
        row = {"id": "alpha", "name": "alpha", "runner_active": False, "steps_done": 2, "steps_total": 3}
        f = self.filters(range="all")
        card = ov.card("alpha", "alpha", "local", row, None, a, f)
        block = ov.dump_block([(card, a)], [{"label": "default", "agent": "claude", "provider": "claude", "note": "",
                                             "plan": None, "config_dir": "/x", "key_env": "K"}],
                              [{"actor": "alice", "programs": {"count": 1, "slugs": ["demo"]}, "controls": {}}], T0 + 20000)
        dump = {"dump": 1, "platforms": [row], "overview": block}
        out = hub.check_dump(json.loads(json.dumps(dump)))
        ovb = out["overview"]
        self.assertNotIn("config_dir", ovb["accounts"][0])
        self.assertNotIn("key_env", ovb["accounts"][0])
        src = ov.frozen(ovb["projects"][0])
        self.assertEqual(sum(s["tokens"] for s in src.buckets.values()), sum(s["tokens"] for s in a.buckets.values()))
        self.assertEqual(len(src.facts), 2)
        self.assertNotIn("overview", hub.check_dump({"dump": 1, "platforms": [row]}))  # an older kit
        self.assertIsNone(hub.check_overview({"projects": "x"}))


class Route(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="overview-web.")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.on = platform(os.path.join(self.tmp, "alpha"))
        self.off = platform(os.path.join(self.tmp, "beta"))
        env = mock.patch.dict(os.environ, {"LOOPSTER_WEB_STATE": os.path.join(self.tmp, "state")})
        env.start()
        self.addCleanup(env.stop)
        self.reg = web_server.Registry([os.path.dirname(self.on), os.path.dirname(self.off)])
        self.reg.set_monitored(web_server.platform_id(os.path.dirname(self.off)), False, "tester")

    def test_access_none(self):
        self.assertEqual(web_server.ROUTE_PERMS["GET /api/overview"], "none")
        self.assertIs(web_server.ROUTES["/api/overview"], web_server.Handler.api_overview)

    def test_unmonitored_never_opened(self):
        seen = []
        real_open, real_stat = builtins.open, os.stat

        def spy_open(path, *a, **k):
            seen.append(str(path))
            return real_open(path, *a, **k)

        def spy_stat(path, *a, **k):
            seen.append(str(path))
            return real_stat(path, *a, **k)
        f = ov.parse_query({"range": "all"}, T0 + 20000)
        with mock.patch.object(builtins, "open", spy_open), mock.patch.object(os, "stat", spy_stat):
            out = web_server.overview_answer(self.reg, None, f, now=T0 + 20000)
        beta = os.path.dirname(self.off)
        self.assertEqual([p for p in seen if p.startswith(beta + os.sep)], [])
        self.assertEqual(out["unmonitored"], 1)
        self.assertEqual([c["name"] for c in out["projects"]], ["alpha"])
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "state", "overview",
                                                    web_server.platform_id(os.path.dirname(self.on)) + ".json")))
        self.assertEqual(out["servers"][0]["name"], "local")

    def test_snapshot_rows(self):  # FEATURES § 19.3 (4.8 S013): the project page's all-history rows
        pid = web_server.platform_id(os.path.dirname(self.on))
        plat = self.reg.get(pid)
        snap = plat.snapshot()
        for k in ("providers", "models", "accounts", "people"):
            self.assertIsInstance(snap.get(k), list, k)
        prov = {r["provider"]: r for r in snap["providers"]}
        self.assertEqual(sorted(prov), ["claude", "openai"])
        self.assertEqual(prov["openai"]["tokens"], 3000)
        self.assertEqual(prov["openai"]["steps"], 1)
        now = int(web_server.time.time())
        f = ov.parse_query({"range": "all", "project": pid, "server": "local"}, now)
        out = web_server.overview_answer(self.reg, None, f, now=now)
        for k in ("providers", "models"):
            self.assertEqual(snap[k], out[k], k)  # one aggregate: the page and /api/overview agree
        worked = (lambda rows: [r for r in rows if r["attempts"]])
        self.assertEqual(worked(snap["people"]), worked(out["people"]))
        self.assertEqual({(m["provider"], m["model"], m["effort"]) for m in snap["models"]},
                         {("claude", "opus", "medium"), ("openai", "gpt-5.2", None)})
        self.assertEqual({a["label"] for a in snap["accounts"]}, {"default", "cx"})
        self.assertIn("bob", {p["actor"] for p in snap["people"]})

    def test_step_attempt_identity(self):  # § 19.3: step details show provider, model id, effort, account, actor
        pid = web_server.platform_id(os.path.dirname(self.on))
        _v, tree, _b = self.reg.get(pid).tree()
        key = tree["programs"][0]["key"]
        atts = self.reg.get(pid).step(key, "S002")["attempts"]
        last = atts[-1]
        self.assertEqual({k: last[k] for k in ("provider", "model", "model_id", "effort", "account", "actor")},
                         {"provider": "openai", "model": "gpt-5.2", "model_id": "gpt-5.2", "effort": None,
                          "account": "cx", "actor": "bob"})
        self.assertEqual(atts[0]["provider"], "claude")
        self.assertEqual(atts[0]["effort"], "medium")

    def test_monitoring_off_deletes_cache(self):
        f = ov.parse_query({}, T0 + 20000)
        web_server.overview_answer(self.reg, None, f, now=T0 + 20000)
        pid = web_server.platform_id(os.path.dirname(self.on))
        path = os.path.join(self.tmp, "state", "overview", pid + ".json")
        self.assertTrue(os.path.isfile(path))
        self.reg.set_monitored(pid, False, "tester")
        self.assertFalse(os.path.exists(path))

    def test_remote_block_and_older_kit(self):
        class Poller:
            def __init__(self, cards):
                self._c = cards

            def cards(self):
                return self._c
        a = ov.Aggregate(self.on)
        a.refresh()
        f = ov.parse_query({"range": "all"}, T0 + 20000)
        row = {"id": "rem1", "name": "rem", "runner_active": True, "steps_done": 1, "steps_total": 3}
        block = hub.check_overview(ov.dump_block([(ov.card("rem1", "rem", "local", row, None, a, f), a)], [], [], T0))
        old = {"name": "old", "ok": True, "kit_version": "4.7.0", "updated": T0, "platforms": [dict(row, id="o1")]}
        new = {"name": "new", "ok": True, "kit_version": "4.8.0", "updated": T0, "platforms": [row], "overview": block}
        out = web_server.overview_answer(self.reg, Poller([old, new]), f, now=T0 + 20000)
        byname = {(c["server"], c["id"]): c for c in out["projects"]}
        self.assertIsNone(byname[("old", "o1")]["tokens"])  # no statistics from a 4.7 remote
        # the page paints a remote card from its state facts (the summary row), never the dump's per-step facts
        self.assertEqual(byname[("new", "rem1")]["facts"]["runner_active"], True)
        self.assertEqual(byname[("new", "rem1")]["facts"]["steps_total"], 3)
        self.assertEqual(byname[("new", "rem1")]["tokens"], byname[("local", web_server.platform_id(
            os.path.dirname(self.on)))]["tokens"])
        self.assertEqual([s["statistics"] for s in out["servers"][1:]], [False, True])
        f = ov.parse_query({"server": "new", "range": "all"}, T0 + 20000)
        out = web_server.overview_answer(self.reg, Poller([old, new]), f, now=T0 + 20000)
        self.assertEqual([c["server"] for c in out["projects"]], ["new"])


if __name__ == "__main__":
    unittest.main()
