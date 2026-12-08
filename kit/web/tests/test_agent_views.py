"""S013: the agent of each attempt in the views (FEATURES § 6.7, § 11.2). Metrics rows of a non-Claude attempt
carry `agent` (absent = claude), `fallback: true` (only when true), `cost_source` (absent = reported); the
rung is the full rung with its agent prefix (`stub:m1`); outcome `fallback_failed` is not a retry."""
import json
import os
import shutil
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
import dashboard  # noqa: E402
from engine import common  # noqa: E402

TASKS = """<!-- program: a-prog -->
# Loop tasks — a-prog

## Context loading

- read things

## T1 — Work

- [x] **S001** {rung:opus-high est:10m tok:1M} One. Verify: ok.
- [x] **S002** {rung:sonnet-medium est:10m tok:1M} Two. Verify: ok.
- [ ] **S003** {rung:opus-high est:10m tok:1M} Three. Verify: ok.
"""


def att(step, rung, outcome, started, cost, attempt=1, **extra):
    r = {"program": "a-prog", "step": step, "outcome": outcome, "secs": 300, "tokens_total": 1000,
         "rung": rung, "base_rung": "opus-high" if step == "S001" else "sonnet-medium", "cost_usd": cost,
         "started": started, "ended": started + 300, "attempt": attempt, "est_secs": 600, "est_tokens": 1000000,
         "est_source": "tag"}
    r.update(extra)
    return r


RECS = [
    att("S001", "opus-high", "done", 1000, 2.0),
    att("S002", "stub:m1", "fallback_failed", 2000, 0.0, agent="stub", fallback=True, cost_source="none",
        model="m1", effort=""),
    att("S002", "codex:gpt-6.2-sol-high", "done", 3000, 0.5, attempt=2, agent="codex", fallback=True,
        cost_source="priced", model="gpt-6.2-sol", effort="high"),
]


class AgentViewsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="loop-agent-views-")
        self.loop = os.path.join(self.tmp, "loopster")
        os.makedirs(os.path.join(self.loop, ".state"))
        with open(os.path.join(self.loop, "TASKS.md"), "w", encoding="utf-8") as f:
            f.write(TASKS)
        with open(os.path.join(self.loop, "metrics.jsonl"), "w", encoding="utf-8") as f:
            f.write("".join(json.dumps(r) + "\n" for r in RECS))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    # ---- the shared label
    def test_rung_label(self):
        self.assertEqual(common.rung_label("opus-high"), "opus · high")
        self.assertEqual(common.rung_label("fable"), "fable")
        self.assertEqual(common.rung_label("codex:gpt-6.2-sol-high"), "codex: gpt-6.2-sol · high")
        self.assertEqual(common.rung_label("stub:m1"), "stub: m1")
        self.assertEqual(common.rung_label("gemini:gemini-3-pro"), "gemini: gemini-3-pro")
        self.assertEqual(common.rung_label(""), "—")

    # ---- status.py
    def test_status_rows_per_full_rung_and_cost_dash(self):
        d = S.collect(self.loop, now=5000, runner_active=False, facts={})
        self.assertIn("stub:m1", d["rungs"])
        self.assertIn("codex:gpt-6.2-sol-high", d["rungs"])
        self.assertIsNone(d["rungs"]["stub:m1"]["cost"])          # cost_source=none: no cost, not $0
        self.assertAlmostEqual(d["rungs"]["codex:gpt-6.2-sol-high"]["cost"], 0.5)
        self.assertEqual(d["rungs"]["stub:m1"]["agent"], "stub")
        self.assertEqual(d["rungs"]["opus-high"]["agent"], "claude")
        self.assertEqual(d["retries"], 0)                          # fallback_failed is not a retry
        text = S.render(d)
        row = next(l for l in text.splitlines() if l.startswith("| custom | stub: m1 |"))
        self.assertEqual(row.split("|")[10].strip(), "—")         # Cost column (after Provider, Success %, Retry %)
        self.assertTrue(any(l.startswith("| openai | codex: gpt-6.2-sol · high |") for l in text.splitlines()))
        self.assertTrue(any(l.startswith("| claude | opus · high |") for l in text.splitlines()))

    def test_status_current_carries_agent(self):
        with open(os.path.join(self.loop, ".state", "current"), "w") as f:
            f.write("program=a-prog\nstep=S003\nrung=stub:m1\nbase_rung=opus-high\nattempt=1\nresumed=0\n"
                    "started=4000\nest_secs=600\nagent=stub\nfallback=1\n")
        d = S.collect(self.loop, now=4100, runner_active=True, facts={})
        self.assertEqual(d["current"]["agent"], "stub")
        self.assertTrue(d["current"]["fallback"])

    # ---- web model
    def test_step_attempts_show_agent_and_fallback(self):
        tree = model.build_tree(self.loop, runner_active=False, now=5000)
        prog = tree["programs"][0]
        rows = model.step_attempts(self.loop, prog, "S002")
        self.assertEqual([(a["attempt"], a["rung"], a["agent"], a["fallback"], a["outcome"]) for a in rows],
                         [(1, "stub:m1", "stub", True, "fallback_failed"),
                          (2, "codex:gpt-6.2-sol-high", "codex", True, "done")])
        self.assertIsNone(rows[0]["cost"])
        self.assertEqual(rows[1]["cost_source"], "priced")
        one = model.step_attempts(self.loop, prog, "S001")
        self.assertEqual((one[0]["agent"], one[0]["fallback"], one[0]["cost"]), ("claude", False, 2.0))

    def test_mix_groups_by_agent_then_rung(self):
        m = model.mix_hourly(RECS, now=3600 * 2)
        self.assertEqual(list(m["rungs"]), ["opus-high", "codex:gpt-6.2-sol-high", "stub:m1"])
        self.assertEqual(m["agents"], {"opus-high": "claude", "codex:gpt-6.2-sol-high": "codex", "stub:m1": "stub"})
        self.assertNotIn("agents", model.mix_hourly(RECS[:1], now=3600 * 2))  # Claude only: no new key
        self.assertEqual(sorted(["stub:m1", "sonnet-medium", "codex:x", "opus-high"], key=model.rung_group_key),
                         ["opus-high", "sonnet-medium", "codex:x", "stub:m1"])

    def test_log_line_agent_suffix(self):
        ev = model.parse_log_line("[2026-12-06 10:00:00 UTC] step done: S002 [a-prog] — 2/3 steps (67%), 4s; next: S003 · worker=w1 · agent=codex")
        self.assertEqual((ev["type"], ev["step"], ev["worker"], ev["agent"]), ("step_done", "S002", "w1", "codex"))

    # ---- dashboard.py
    def test_dashboard_rung_text(self):
        self.assertEqual(dashboard.rung_text("opus-high"), "opus · high")
        self.assertEqual(dashboard.rung_text("stub:m1", fallback=True), "stub: m1 · fallback")
        st = {"running": [
            {"id": "S002", "name": "Two", "worker": "w1", "rung": "stub:m1", "fallback": True, "started": 100,
             "est_secs": 600, "attempt": "1"},
            {"id": "S003", "name": "Three", "worker": "w2", "rung": "opus-high", "started": 100, "est_secs": 600,
             "attempt": "1"}]}
        lines = dashboard.running_lines(st, 200, lambda s: s)
        self.assertTrue(any("stub: m1 · fallback · attempt 1" in l for l in lines))
        self.assertTrue(any("opus · high · attempt 1" in l for l in lines))


if __name__ == "__main__":
    unittest.main()
