"""Prices and the one cost definition (FEATURES § 20.2, 4.8 S003): kit/engine/prices.py holds the built-in dated
table, parses <kit home>/prices.conf (never sourced; refused when others can write it) and LOOPSTER_AGENT_PRICES, and
`cost_of` prices a metrics line by rules 1-5; the views sum with `sum_costs`."""
import datetime
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT / "engine"))
sys.path.insert(0, str(KIT))
import prices  # noqa: E402
import metrics as lm  # noqa: E402


def ts(day):
    return int(datetime.datetime.fromisoformat(day + "T12:00:00").timestamp())


TOK = {"input": 1_000_000, "output": 1_000_000, "cache_read": 1_000_000, "cache_write": 0}


class Table(unittest.TestCase):
    def test_builtin_covers_the_providers_and_is_well_formed(self):
        provs = {e["provider"] for e in prices.BUILTIN}
        self.assertTrue({"claude", "openai", "google", "deepseek", "qwen"} <= provs)
        for e in prices.BUILTIN:
            datetime.date.fromisoformat(e["date"])
            self.assertTrue(e["source"].startswith("https://"))
            for k in ("input", "output", "cache_read", "cache_write"):
                self.assertGreaterEqual(e[k], 0)

    def test_most_specific_match_and_layers(self):
        tbl = [[], [], list(prices.BUILTIN)]
        self.assertEqual(prices.lookup("google", "gemini-2.5-flash-lite-001", tbl=tbl)["input"], 0.1)
        self.assertEqual(prices.lookup("google", "gemini-2.5-flash-001", tbl=tbl)["input"], 0.3)
        self.assertEqual(prices.lookup("openai", "gpt-5-mini-2025", tbl=tbl)["output"], 2)
        self.assertIsNone(prices.lookup("openai", "gpt-unknown", tbl=tbl))
        conf, errs = prices.parse_conf("openai:gpt-5* = 9/9\n")
        self.assertEqual(errs, [])
        tbl = [prices.agent_entries("codex:gpt-5-mini=7/7"), conf, list(prices.BUILTIN)]
        self.assertEqual(prices.lookup("openai", "gpt-5-mini", tbl=tbl)["input"], 7)       # LOOPSTER_AGENT_PRICES wins
        self.assertEqual(prices.lookup("openai", "gpt-5-codex", tbl=tbl)["input"], 9)      # then prices.conf
        self.assertEqual(prices.lookup("google", "gemini-3-pro-x", tbl=tbl)["input"], 2)   # then built-in

    def test_dated_entries(self):
        conf, errs = prices.parse_conf("deepseek:deepseek-chat = 1/1 @2026-01-01\n"
                                       "deepseek:deepseek-chat = 2/2 @2026-06-01\n")
        self.assertEqual(errs, [])
        tbl = [[], conf]
        self.assertEqual(prices.lookup("deepseek", "deepseek-chat", "2026-03-01", tbl)["input"], 1)
        self.assertEqual(prices.lookup("deepseek", "deepseek-chat", "2026-06-01", tbl)["input"], 2)
        self.assertEqual(prices.lookup("deepseek", "deepseek-chat", "2025-01-01", tbl)["input"], 1)  # earliest

    def test_conf_bad_lines_reported_and_skipped(self):
        text = ("# comment\n\nopenai:gpt-5* = 1.25/10/0.125\nnonsense\nopenai:x = 1/2 @2026-13-40\n"
                "qwen:qwen3-coder-plus = 1/5/0.2/1.25 @2026-12-01  # trailing\n")
        entries, errs = prices.parse_conf(text)
        self.assertEqual([e["model"] for e in entries], ["gpt-5*", "qwen3-coder-plus"])
        self.assertEqual(entries[1]["cache_write"], 1.25)
        self.assertEqual(entries[1]["source"], "prices.conf line 6")
        self.assertEqual([e.split(":")[0] for e in errs], ["line 4", "line 5"])

    @unittest.skipIf(os.name == "nt", "POSIX mode bits")
    def test_conf_refused_when_writable_by_others(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "prices.conf")
            p.write_text("openai:gpt-5* = 9/9\n", encoding="utf-8")
            os.chmod(p, 0o600)
            self.assertEqual(len(prices.read_conf(str(p))["entries"]), 1)
            os.chmod(p, 0o666)
            r = prices.read_conf(str(p))
            self.assertEqual(r["entries"], [])
            self.assertIn("writable by other users", r["refused"])
            self.assertFalse(prices.read_conf(str(Path(d, "absent")))["exists"])

    def test_conf_is_never_sourced(self):
        with tempfile.TemporaryDirectory() as d:
            mark = Path(d, "ran")
            entries, errs = prices.parse_conf(f"$(touch {mark})\nopenai:gpt-5* = `touch {mark}`/1\n")
            self.assertEqual(entries, [])
            self.assertEqual(len(errs), 2)
            self.assertFalse(mark.exists())

    def test_example_parses(self):
        entries, errs = prices.parse_conf((KIT / "prices.conf.example").read_text(encoding="utf-8"))
        self.assertEqual((entries, errs), ([], []))  # every example line is a comment


class CostOf(unittest.TestCase):
    TBL = [[], [], list(prices.BUILTIN)]

    def test_rule1_recorded_cost_is_never_repriced(self):
        r = {"rung": "opus-high", "cost_usd": 2.5, "tokens": TOK, "ended": ts("2026-12-01")}
        self.assertEqual(prices.cost_of(r, self.TBL), {"usd": 2.5, "source": "reported", "price_date": None})
        r = {"rung": "codex:gpt-5-high", "cost_usd": 1.0, "cost_source": "priced", "price_date": "2026-01-01",
             "tokens": TOK}
        self.assertEqual(prices.cost_of(r, self.TBL)["usd"], 1.0)

    def test_rule2_local(self):
        r = {"rung": "codex:gpt-oss:20b", "provider": "local", "tokens": TOK, "cost_usd": 0.0, "cost_source": "local"}
        self.assertEqual(prices.cost_of(r, self.TBL)["source"], "local")
        self.assertEqual(prices.cost_of(r, self.TBL)["usd"], 0.0)

    def test_rule3_claude_without_reported_cost_stays_null(self):
        r = {"rung": "opus-high", "cost_usd": None, "tokens": TOK, "per_model": {"claude-opus-4-5": {"total": 9}}}
        self.assertEqual(prices.cost_of(r, self.TBL), {"usd": None, "source": "none", "price_date": None})

    def test_rule4_priced_from_table_by_model_id_then_model(self):
        r = {"rung": "gemini:flash", "cost_usd": 0.0, "cost_source": "none", "tokens": TOK, "ended": ts("2026-12-07"),
             "per_model": {"gemini-2.5-flash-lite": {"total": 5}}}
        c = prices.cost_of(r, self.TBL)
        self.assertEqual(c["source"], "priced")
        self.assertAlmostEqual(c["usd"], 0.1 + 0.4 + 0.01)          # model_id gemini-2.5-flash-lite
        r.pop("per_model")
        self.assertAlmostEqual(prices.cost_of(r, self.TBL)["usd"], 0.3 + 2.5 + 0.03)  # model alias flash
        self.assertEqual(prices.cost_of(r, self.TBL)["price_date"], prices.BUILTIN[0]["date"])

    def test_rule5_unknown_model_is_null(self):
        r = {"rung": "codex:gpt-unknown-9-high", "cost_usd": 0.0, "cost_source": "none", "tokens": TOK}
        self.assertIsNone(prices.cost_of(r, self.TBL)["usd"])

    def test_sum_costs(self):
        a = {"rung": "opus-high", "cost_usd": 1.0}
        b = {"rung": "opus-high", "cost_usd": None}
        s = prices.sum_costs([a, b], self.TBL)
        self.assertEqual((s["usd"], s["priced"], s["total"], s["partial"], s["text"]), (1.0, 1, 2, True, "$1.00*"))
        self.assertIn("1 of 2 attempts priced", s["tooltip"])
        self.assertEqual(prices.sum_costs([b], self.TBL)["text"], "n/a")
        loc = {"rung": "local:qwen3-coder:30b", "provider": "local", "cost_source": "local", "cost_usd": 0.0}
        self.assertEqual(prices.sum_costs([loc], self.TBL)["text"], "local")

    def test_loop_metrics_helpers_use_it(self):
        self.assertEqual(lm.cost_usd({"rung": "opus-high", "cost_usd": 2.0}), 2.0)
        self.assertIsNone(lm.cost_usd({"rung": "opus-high", "cost_usd": None}))
        self.assertTrue(lm.cost_sum([{"rung": "opus-high", "cost_usd": 2.0}, {"rung": "opus-high"}])["partial"])


class OpenRouterMakerPrice(unittest.TestCase):
    """4.11 S021: an OpenRouter model with no row of its own takes its maker's built-in list price."""
    TBL = [[], [], list(prices.BUILTIN)]

    def test_maker_row_with_name_forms_mapped(self):
        e = prices.lookup("openrouter", "anthropic/claude-sonnet-4.5", tbl=self.TBL)
        self.assertEqual((e["input"], e["output"], e["cache_read"]), (3, 15, 0.3))
        self.assertEqual(e["maker"], "Anthropic")
        self.assertIn("Anthropic list price", e["source"])
        self.assertEqual(prices.lookup("openrouter", "anthropic/claude-opus-4.5", tbl=self.TBL)["input"], 5)
        self.assertEqual(prices.lookup("openrouter", "anthropic/claude-opus-4", tbl=self.TBL)["input"], 15)
        self.assertEqual(prices.lookup("openrouter", "openai/gpt-5-mini", tbl=self.TBL)["input"], 0.25)
        self.assertEqual(prices.lookup("openrouter", "google/gemini-2.5-pro", tbl=self.TBL)["output"], 10)
        self.assertEqual(prices.lookup("openrouter", "qwen/qwen3-coder-plus", tbl=self.TBL)["output"], 5)
        self.assertEqual(prices.lookup("openrouter", "deepseek/deepseek-chat-v3.1", tbl=self.TBL)["input"], 0.28)

    def test_unknown_models_stay_unpriced(self):
        for m in ("anthropic/claude-3-haiku-9", "mistralai/mistral-large", "claude-sonnet-4.5", "x/y", ""):
            self.assertIsNone(prices.lookup("openrouter", m, tbl=self.TBL), m)
        self.assertIsNone(prices.lookup("qwen", "anthropic/claude-sonnet-4.5", tbl=self.TBL))

    def test_precedence_agent_prices_then_conf_then_maker(self):
        conf = {"entries": prices.parse_conf("openrouter:anthropic/claude-sonnet-4.5 = 4/20")[0]}
        tbl = prices.table(agent_prices="", conf=conf)
        self.assertEqual(prices.lookup("openrouter", "anthropic/claude-sonnet-4.5", tbl=tbl)["input"], 4)
        e = prices.lookup("openrouter", "anthropic/claude-sonnet-4.5",
                          tbl=[[{"provider": "openrouter", "model": "anthropic/claude-sonnet-4.5", "input": 9,
                                 "output": 9, "cache_read": 9, "cache_write": 9, "date": None,
                                 "source": "LOOPSTER_AGENT_PRICES"}]] + tbl)
        self.assertEqual(e["input"], 9)

    def test_cost_of_says_it_is_the_makers_list_price(self):
        r = {"rung": "qwen:anthropic/claude-sonnet-4.5", "provider": "openrouter", "cost_usd": 0.0,
             "cost_source": "none", "tokens": TOK, "ended": ts("2026-12-08")}
        c = prices.cost_of(r, self.TBL)
        self.assertEqual(c["source"], "priced")
        self.assertAlmostEqual(c["usd"], 3 + 15 + 0.3)
        self.assertEqual(c["price_basis"], "Anthropic list price")
        r["rung"] = "qwen:mistralai/mistral-large"
        self.assertEqual(prices.cost_of(r, self.TBL), {"usd": None, "source": "none", "price_date": None})


class Cli(unittest.TestCase):
    def test_prices_json_lists_sources(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "prices.conf")
            p.write_text("deepseek:deepseek-chat = 0.27/1.10/0.07 @2026-12-01\nbad\n", encoding="utf-8")
            os.chmod(p, stat.S_IRUSR | stat.S_IWUSR)
            env = dict(os.environ, LOOPSTER_HOME=d, LOOPSTER_AGENT_PRICES="codex:gpt-9=1/2")
            r = subprocess.run([sys.executable, "-B", str(KIT / "engine" / "prices.py"), "--json"], env=env,
                               capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            out = json.loads(r.stdout)
            srcs = [row["source"] for row in out["prices"]]
            self.assertEqual(srcs[0], "LOOPSTER_AGENT_PRICES")
            self.assertEqual(srcs[1], "prices.conf line 1")
            self.assertTrue(any(s.startswith("https://") for s in srcs))
            self.assertEqual(out["conf"]["errors"][0].split(":")[0], "line 2")
            r = subprocess.run([sys.executable, "-B", str(KIT / "engine" / "prices.py")], env=env,
                               capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0)
            self.assertIn("deepseek-chat", r.stdout)
            self.assertIn("line 2", r.stderr)


if __name__ == "__main__":
    unittest.main()
