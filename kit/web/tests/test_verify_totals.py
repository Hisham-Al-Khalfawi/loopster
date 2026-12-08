"""S035c: verifier-session records (`kind: verify`) count in token and cost totals and the model mix
(FEATURES § 2.5) in status.py, dashboard.py and the web model, never in attempts, pace or calibration."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, KIT)
import model  # noqa: E402
import status as S  # noqa: E402
import metrics as lm  # noqa: E402

TASKS = """<!-- program: v-prog -->
# Loop tasks — v-prog

## Context loading

- read things

## T1 — Work

- [x] **S001** {rung:sonnet-medium est:10m tok:1M} One. Verify: ok.
- [x] **S002** {rung:opus-high est:10m tok:1M} Two. Verify: ok.
- [ ] **S003** {rung:opus-high est:10m tok:1M} Three. Verify: ok.
"""


def att(step, rung, secs, tokens, cost, started):
    return {"program": "v-prog", "step": step, "outcome": "done", "secs": secs, "tokens_total": tokens,
            "rung": rung, "base_rung": rung, "cost_usd": cost, "started": started, "ended": started + secs,
            "attempt": 1, "base_context": 30000, "est_secs": 600, "est_tokens": 1000000, "est_source": "tag"}


RECS = [
    att("S001", "sonnet-medium", 300, 1000, 1.0, 1000),
    att("S002", "opus-high", 600, 3000, 3.0, 2000),
    {"kind": "verify", "program": "v-prog", "step": "S002", "rung": "haiku-low", "tokens_total": 500,
     "cost_usd": 0.5, "secs": 40.0, "result": "pass", "ended": 2700},
]


class VerifyTotalsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="loop-verify-totals-")
        self.loop = os.path.join(self.tmp, "loopster")
        os.makedirs(self.loop)
        with open(os.path.join(self.loop, "TASKS.md"), "w", encoding="utf-8") as f:
            f.write(TASKS)
        with open(os.path.join(self.loop, "metrics.jsonl"), "w", encoding="utf-8") as f:
            f.write("".join(json.dumps(r) + "\n" for r in RECS))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_loop_metrics_spend_records(self):
        path = [os.path.join(self.loop, "metrics.jsonl")]
        self.assertEqual(len(lm.load_records(path)), 2)  # attempts only (calibration input unchanged)
        spend = lm.load_spend(path)
        self.assertEqual(sum(r["tokens_total"] for r in spend), 4500)
        cal = lm.calibration(self.loop, lm.load_records(path))
        self.assertEqual(cal["haiku-low"][2], "default")  # no history from the verifier record

    def test_status_totals_include_verify(self):
        st = S.collect(self.loop, now=5000, runner_active=False, facts={})
        self.assertEqual(st["tokens_all"], 4500)
        self.assertAlmostEqual(st["cost_all"], 4.5)
        self.assertEqual(st["verify_tokens"], 500)
        self.assertAlmostEqual(st["verify_cost"], 0.5)
        hl = st["rungs"]["haiku-low"]
        self.assertEqual((hl["attempts"], hl["done"], hl["tokens"]), (0, 0, 500))
        self.assertAlmostEqual(hl["pct_tokens"], 500 / 4500)
        self.assertEqual(sum(g["attempts"] for g in st["rungs"].values()), 2)
        self.assertEqual(st["done_tokens"], 4000)  # token ratio and pace: attempts only
        self.assertAlmostEqual(st["pace"], 1200 / 900)

    def test_web_tree_figures_include_verify(self):
        prog = model.build_tree(self.loop, runner_active=False, now=5000)["programs"][-1]
        fig = prog["figures"]
        self.assertEqual(fig["actual_tokens"], 4000)
        self.assertEqual(fig["verify_tokens"], 500)
        self.assertEqual(fig["tokens_total"], 4500)
        self.assertAlmostEqual(fig["cost"], 4.5)
        self.assertAlmostEqual(fig["token_ratio"], 4000 / 2000000)
        steps = [s for ph in prog["phases"] for s in ph["steps"]]
        self.assertEqual([s["attempts"] for s in steps[:2]], [1, 1])

    def test_web_series_include_verify(self):
        recs = lm.load_spend(lm.history_files(self.loop))
        by = {r["rung"]: r for r in model.cost_by_rung(recs, {"v-prog"})}
        self.assertAlmostEqual(by["haiku-low"]["cost"], 0.5)
        self.assertEqual(by["haiku-low"]["steps"], 0)

    def test_web_token_panel_counts_verify_outside_efficiency(self):
        import server as web_server
        st = {"program": "v-prog", "build": {"prefix": "v-"}}
        p = web_server.token_panel([dict(r) for r in RECS], st, None, 5000)
        self.assertEqual((p["spent"], p["sessions"]), (4500, 3))
        self.assertAlmostEqual(p["cost"], 4.5)
        self.assertAlmostEqual(p["efficiency"], 4000 / 2000000)
        self.assertEqual(dict(p["models"]).get("haiku"), 500)

    def test_dashboard_once_counts_verify(self):
        for name in ("status.py", "metrics.py", "os_compat.py"):
            shutil.copy(os.path.join(KIT, name), os.path.join(self.loop, name))
        out = subprocess.run([sys.executable, "-B", os.path.join(KIT, "dashboard.py"), "--repo", self.tmp, "--once"],
                             capture_output=True, text=True, encoding="utf-8", timeout=60,
                             env=dict(os.environ, NO_COLOR="1"))
        text = re.sub(r"\x1b\[[0-9;]*m", "", out.stdout)
        line = next((l for l in text.splitlines() if "Spent in total" in l), "")
        self.assertIn("$4.50", line, text[-2000:] + out.stderr[-2000:])
        self.assertIn("3 sessions", line)
        mix = next((l for l in text.splitlines() if "by model" in l), "")
        self.assertIn("haiku", mix)


if __name__ == "__main__":
    unittest.main()
