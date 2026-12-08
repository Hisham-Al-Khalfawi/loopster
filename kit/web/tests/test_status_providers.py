"""4.8 S014 (FEATURES § 19.4): status.py "Done by provider", "Done by provider · model · effort", "Done by account"
and "Done by person", their --json rows (`providers`, `accounts`, `people`; `rungs` entries gain provider, model,
effort, model_ids), the Cost label, and the dashboard's Providers line."""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, KIT)
import status as S  # noqa: E402
import dashboard  # noqa: E402

TASKS = """<!-- program: pv-prog -->
Queued-by: pv-owner
# Loop tasks — pv-prog

## T1 — Work

- [x] **S001** {rung:opus-high est:10m tok:1M} One. Verify: ok.
- [x] **S002** {rung:codex:gpt-6.2-sol-high est:10m tok:1M} Two. Verify: ok.
- [x] **S003** {rung:gemini:gemini-3-pro est:10m tok:1M} Three. Verify: ok.
- [ ] **S004** {rung:opus-high est:10m tok:1M} Four. Verify: ok.
"""


def att(step, rung, outcome, started, attempt=1, **extra):
    r = {"program": "pv-prog", "step": step, "outcome": outcome, "secs": 300, "tokens_total": 1000, "rung": rung,
         "base_rung": rung, "started": started, "ended": started + 300, "attempt": attempt, "est_secs": 600,
         "est_tokens": 1000000, "est_source": "tag"}
    r.update(extra)
    return r


RECS = [
    att("S001", "opus-high", "done", 1000, cost_usd=0.5, account="default", actor="pv-owner",
        per_model={"claude-opus-9": {"total": 1000}}),
    att("S002", "codex:gpt-6.2-sol-high", "no_progress", 2000, agent="codex", account="cx-team", actor="pv-owner"),
    att("S002", "codex:gpt-6.2-sol-high", "done", 3000, attempt=2, agent="codex", account="cx-team",
        actor="pv-owner"),
    att("S003", "gemini:gemini-3-pro", "done", 4000, agent="gemini", account="gm-home"),
]


class StatusProvidersTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="loop-status-pv-")
        self.loop = os.path.join(self.tmp, "loopster")
        os.makedirs(os.path.join(self.loop, ".state"))
        with open(os.path.join(self.loop, "TASKS.md"), "w", encoding="utf-8") as f:
            f.write(TASKS)
        with open(os.path.join(self.loop, "metrics.jsonl"), "w", encoding="utf-8") as f:
            f.write("".join(json.dumps(r) + "\n" for r in RECS))
        self.env = os.environ.get("LOOPSTER_WEB_STATE")
        os.environ["LOOPSTER_WEB_STATE"] = os.path.join(self.tmp, "state")
        self.d = S.collect(self.loop, now=9000, runner_active=False, facts={})

    def tearDown(self):
        if self.env is None:
            os.environ.pop("LOOPSTER_WEB_STATE", None)
        else:
            os.environ["LOOPSTER_WEB_STATE"] = self.env
        shutil.rmtree(self.tmp)

    def test_json_provider_rows(self):
        rows = {r["provider"]: r for r in self.d["providers"]}
        self.assertEqual(set(rows), {"claude", "openai", "google"})
        self.assertEqual((rows["openai"]["attempts"], rows["openai"]["steps"], rows["openai"]["retried_steps"],
                          rows["openai"]["finished"], rows["openai"]["counted"]), (2, 1, 1, 1, 2))
        self.assertAlmostEqual(rows["claude"]["cost_usd"], 0.5)
        self.assertEqual(rows["claude"]["name"], "Claude (Anthropic)")
        json.dumps(self.d)  # the --json dict stays serialisable

    def test_json_accounts_and_people(self):
        acc = {r["label"]: r for r in self.d["accounts"]}
        self.assertEqual(set(acc), {"default", "cx-team", "gm-home"})
        self.assertEqual((acc["cx-team"]["agent"], acc["cx-team"]["provider"], acc["cx-team"]["attempts"]),
                         ("codex", "openai", 2))
        ppl = {r["actor"]: r for r in self.d["people"]}
        # S003 has no actor: it counts for the program's Queued-by: person
        self.assertEqual(ppl["pv-owner"]["attempts"], 4)
        self.assertEqual(ppl["pv-owner"]["programs"]["count"], 1)

    def test_rung_entries_gain_identity(self):
        g = self.d["rungs"]["codex:gpt-6.2-sol-high"]
        self.assertEqual((g["provider"], g["model"], g["effort"]), ("openai", "gpt-6.2-sol", "high"))
        self.assertEqual((g["success_rate"], g["retry_rate"]), (0.5, 1.0))
        self.assertEqual(self.d["rungs"]["opus-high"]["model_ids"], ["claude-opus-9"])
        self.assertEqual(self.d["rungs"]["gemini:gemini-3-pro"]["provider"], "google")

    def test_markdown_sections_and_cost_label(self):
        text = S.render(self.d)
        lines = text.splitlines()
        heads = [x for x in lines if x.startswith("**Done")]
        self.assertEqual(heads[:6], ["**Done**", "**Done by provider**", "**Done by provider · model · effort**",
                                     "**Done by account**", "**Done by person**", "**Done steps**"])
        self.assertIn("| Provider | Attempts | Steps | Success % | Retry % | Time | Tokens | Cost | Read % |", lines)
        self.assertTrue(any(x.startswith("| Provider | Model · effort | Attempts | Steps done | Success % | Retry % |")
                            for x in lines))
        self.assertTrue(any(x.startswith("| openai | codex: gpt-6.2-sol · high | 2 | 1 | 50.0% | 100.0% |")
                            for x in lines), text)
        self.assertTrue(any(x.startswith("| cx-team (codex) | openai | 2 | 1 |") for x in lines), text)
        self.assertTrue(any(x.startswith("| pv-owner | 1 | 4 | 3 |") for x in lines), text)
        self.assertNotIn("Cost-eq.", text)
        gem = next(x for x in lines if x.startswith("| Google Gemini |"))
        self.assertEqual(gem.split("|")[8].strip(), "n/a")  # unpriced model: n/a, never $0

    def test_dashboard_providers_line(self):
        recs = [dict(r, tokens_total=t) for r, t in zip(RECS, (5000000, 600000, 500000, 2000))]
        recs.append({"rung": "qwen:qwen3-coder", "agent": "qwen", "tokens_total": 10})
        txt = dashboard.providers_text(recs)
        self.assertTrue(txt.startswith("claude 5.0M · $0.50 | openai 1.1M · "), txt)
        self.assertTrue(txt.endswith(" | +1"), txt)
        self.assertEqual(dashboard.providers_text([]), "")


if __name__ == "__main__":
    unittest.main()
