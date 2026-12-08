"""Reading and working time in the views (FEATURES § 17.4–17.5, S043): level sums and ratios, status.py tables and
--json, /api/tree step fields and level `rw` objects, /api/step per attempt. Numbers are computed by hand."""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import metrics as lm  # noqa: E402
import model  # noqa: E402
import status as S  # noqa: E402
from test_model import tasks, write  # noqa: E402

BETA = tasks("x-beta", """## T1 — Build

- [x] **S001** {rung:opus-high est:10m tok:1M} Beta one. Verify: ok.
- [x] **S002** {rung:sonnet-medium est:5m tok:1M} Beta two. Verify: ok.

## T2 — Later

- [ ] **S003** {rung:opus-high est:5m tok:1M} Beta three. Verify: ok.
""")


def rw(read_secs, work_secs, read_tokens, work_tokens, src="transcript", turns=(3, 4), orient=(10, 50)):
    return {"read_secs": read_secs, "work_secs": work_secs, "read_tokens": read_tokens, "work_tokens": work_tokens,
            "read_turns": turns[0], "work_turns": turns[1], "orient_secs": orient[0], "orient_tokens": orient[1],
            "rw_source": src}


def rec(step, sid, started, rung, outcome="done", **extra):
    r = {"program": "x-beta", "step": step, "session_id": sid, "started": started, "ended": started + 100,
         "secs": 100, "tokens_total": 1000, "rung": rung, "base_rung": rung, "outcome": outcome, "attempt": 1}
    r.update(extra)
    return r


class RwViews(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="loop-rw-views-")
        self.root = self.tmp
        lp = self.loop = os.path.join(self.tmp, "loopster")
        write(os.path.join(lp, "TASKS.md"), BETA)
        self.recs = [
            rec("S001", "a", 1000, "opus-high", outcome="no_progress", **rw(30, 70, 100, 300)),   # metrics line
            rec("S001", "b", 2000, "opus-high"),                                                  # sidecar row
            rec("S002", "c", 3000, "sonnet-medium", outcome="no_progress"),                       # nothing known
            rec("S002", "d", 4000, "sonnet-medium", **rw(None, None, 10, 30, "stream", orient=(None, 5))),
        ]
        write(os.path.join(lp, "metrics.jsonl"), "".join(json.dumps(r) + "\n" for r in self.recs))
        write(os.path.join(lp, "readwork.jsonl"), json.dumps(dict(
            {"v": 1, "session_id": "b", "started": 2000, "program": "x-beta", "step": "S001"},
            **rw(20, 80, 200, 400, turns=(2, 5), orient=(5, 20)))) + "\n")
        self.env = {k: os.environ.get(k) for k in ("CLAUDE_CONFIG_DIR", "LOOPSTER_WEB_STATE")}
        os.environ.update(CLAUDE_CONFIG_DIR=os.path.join(self.tmp, "cfg"), LOOPSTER_WEB_STATE=os.path.join(self.tmp, "state"))

    def tearDown(self):
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---- § 17.4 levels ----------------------------------------------------------------------------------
    def test_level_sums_counts_and_ratios(self):
        side = lm.load_sidecar(self.loop)
        s1 = lm.rw_level(self.recs[:2], side)
        self.assertEqual((s1["read_secs"], s1["work_secs"], s1["read_tokens"], s1["work_tokens"]), (50, 150, 300, 700))
        self.assertEqual((s1["orient_secs"], s1["orient_tokens"], s1["read_turns"], s1["work_turns"]), (15, 70, 5, 9))
        self.assertEqual((s1["attempts"], s1["rw_attempts"], s1["rw_timed"], s1["rw_source"]), (2, 2, 2, "transcript"))
        self.assertAlmostEqual(s1["read_pct_time"], 0.25)
        self.assertAlmostEqual(s1["read_pct_tokens"], 0.3)
        s2 = lm.rw_level(self.recs[2:], side)
        self.assertEqual((s2["read_secs"], s2["read_tokens"], s2["work_tokens"]), (None, 10, 30))
        self.assertEqual((s2["attempts"], s2["rw_attempts"], s2["rw_timed"], s2["rw_source"]), (2, 1, 0, "partial"))
        self.assertIsNone(s2["read_pct_time"])
        self.assertAlmostEqual(s2["read_pct_tokens"], 0.25)
        t1 = lm.rw_merge([s1, s2])        # ratios from the sums, never averaged
        self.assertEqual((t1["read_tokens"], t1["work_tokens"], t1["attempts"], t1["rw_attempts"]), (310, 730, 4, 3))
        self.assertAlmostEqual(t1["read_pct_tokens"], 310 / 1040)
        self.assertAlmostEqual(t1["read_pct_time"], 0.25)
        none = lm.rw_level([rec("S9", "zz", 1, "x")], {})
        self.assertEqual((none["rw_source"], none["read_secs"], none["read_pct_time"]), ("none", None, None))
        pend = lm.rw_level([rec("S9", "zz", 1, "x")], {}, pending=True)
        self.assertEqual(pend["rw_pending"], 1)
        self.assertIsNone(lm.rw_merge([])["rw_source"])

    # ---- status.py --------------------------------------------------------------------------------------
    def test_status_tables_and_json(self):
        d = S.collect(self.loop, runner_active=False, facts={})
        by = {x["id"]: x["rw"] for x in d["done_steps"]}
        self.assertEqual((by["S001"]["read_secs"], by["S001"]["work_tokens"]), (50, 700))
        self.assertEqual(by["S002"]["rw_source"], "partial")
        self.assertEqual((d["done_rw"]["read_tokens"], d["done_rw"]["attempts"]), (310, 4))
        self.assertEqual(d["rungs"]["opus-high"]["rw"]["read_secs"], 50)
        self.assertEqual(d["rungs"]["sonnet-medium"]["rw"]["read_tokens"], 10)
        self.assertEqual(d["build"]["rw"]["read_tokens"], 310)
        self.assertEqual(d["build"]["programs"][0]["rw"]["work_tokens"], 730)
        json.dumps(d, default=str)
        out = S.render(d, all_steps=True)
        for s in ("| Read · work | Read · work tok. | Read % |", "| Reading | Working | Read % |",
                  "| Reading · working time | 50s · 2m* |", "| Reading · working tokens | 310 · 730* |",
                  "| Read % (time · tokens) | 25 · 30* |", "| Orientation (time · tokens) | 15s · 75* |",
                  "| 50s · 2m | 300 · 700 | 25 · 30 |", "| n/a | 10 · 30* | n/a · 25* |", S.RW_NOTE):
            self.assertIn(s, out)

    # ---- web model and routes ---------------------------------------------------------------------------
    def test_tree_levels_and_pending(self):
        t = model.build_tree(self.loop, runner_active=False)          # metrics lines + sidecar
        p = t["programs"][0]
        steps = {s["id"]: s for ph in p["phases"] for s in ph["steps"]}
        self.assertEqual(steps["S001"]["rw"]["read_secs"], 50)
        self.assertEqual(steps["S003"]["rw"]["attempts"], 0)
        self.assertEqual(p["phases"][0]["rw"]["read_tokens"], 310)
        self.assertEqual(p["figures"]["rw"]["work_tokens"], 730)
        agg = model.aggregates(t, self.loop, now=10000)
        self.assertEqual((agg["rw"]["project"]["read_tokens"], agg["rw"]["build"]["read_tokens"]), (310, 310))
        # the web's lookup without "c": that attempt is not read yet ("…"); "a" comes from its metrics line
        web = {"b@2000": rw(20, 80, 200, 400), "d@4000": rw(None, None, 10, 30, "stream")}
        t = model.build_tree(self.loop, runner_active=False, rw=web)
        s2 = next(s for ph in t["programs"][0]["phases"] for s in ph["steps"] if s["id"] == "S002")
        self.assertEqual(s2["rw"]["rw_pending"], 1)
        att = model.step_attempts(self.loop, t["programs"][0], "S002", rw=web)
        self.assertEqual([a["rw_source"] for a in att], ["pending", "stream"])
        att = model.step_attempts(self.loop, t["programs"][0], "S001")
        self.assertEqual([(a["read_secs"], a["orient_tokens"], a["rw_source"]) for a in att],
                         [(30, 50, "transcript"), (20, 20, "transcript")])
        self.assertAlmostEqual(att[0]["read_pct_time"], 0.3)

    def test_api_tree_and_step(self):
        import server as web_server
        plat = web_server.Platform(self.root, ["arg"])
        _, _, body = plat.tree()
        wire = json.loads(body)
        f = wire["step_fields"]
        for k in ("read_secs", "work_secs", "read_tokens", "work_tokens", "rw_source"):
            self.assertIn(k, f)
        prog = wire["programs"][0]
        rows = {r[f.index("id")]: dict(zip(f, r)) for ph in prog["phases"] for r in ph["steps"]}
        self.assertEqual((rows["S001"]["read_secs"], rows["S001"]["rw_n"], rows["S001"]["rw_source"]), (50, 2, "transcript"))
        self.assertEqual(rows["S002"]["rw_source"], "partial")   # "c" has no transcript: computed as none
        self.assertEqual(rows["S003"]["rw_source"], None)
        self.assertEqual(prog["phases"][0]["rw"]["read_tokens"], 310)
        self.assertEqual(prog["figures"]["rw"]["read_tokens"], 310)
        self.assertEqual(wire["aggregates"]["rw"]["build"]["work_tokens"], 730)
        self.assertNotIn("secret", body.decode())
        st = plat.step(prog["key"], "S001")
        self.assertEqual([a["work_secs"] for a in st["attempts"]], [70, 80])
        self.assertEqual(st["row"]["rw"]["read_pct_tokens"], 0.3)


if __name__ == "__main__":
    unittest.main()
