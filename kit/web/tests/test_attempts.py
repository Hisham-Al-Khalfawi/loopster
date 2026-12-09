"""The attempt record (FEATURES § 20.1, 4.8 S002): kit/engine/attempts.py turns a rung, an agent and the agents.conf
object into provider, model and effort; `metrics.py record` writes agent, provider, model, model_id, effort,
account and actor on every new line (verify lines too); readers normalise old lines without rewriting them."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT / "engine"))
sys.path.insert(0, str(KIT))
import attempts  # noqa: E402
import agents  # noqa: E402

CONF = agents.parse_conf("""
[local]
type    = custom
command = opencode run --model ollama/{model} --file {prompt_file} "Go."
efforts = none
cost    = local

[mistral]
type     = custom
command  = mistral-run {model}
efforts  = low high
provider = mistral

[stub]
type    = custom
command = stub {model}

[ollama]
type = codex
oss  = ollama
""")
FIELDS = ("agent", "provider", "model", "model_id", "effort", "account", "actor")


class Identity(unittest.TestCase):
    def test_claude_rungs(self):
        self.assertEqual(attempts.identity("opus-high"),
                         {"agent": "claude", "provider": "claude", "model": "opus", "effort": "high"})
        self.assertEqual(attempts.identity("fable-xhigh", CONF)["effort"], "xhigh")
        self.assertEqual(attempts.identity("opus")["effort"], None)  # no effort: null, never the model word

    def test_codex_gemini(self):
        self.assertEqual(attempts.identity("codex:gpt-6.2-sol-high", CONF),
                         {"agent": "codex", "provider": "openai", "model": "gpt-6.2-sol", "effort": "high"})
        self.assertEqual(attempts.identity("codex:gpt-6.2-sol"),
                         {"agent": "codex", "provider": "openai", "model": "gpt-6.2-sol", "effort": None})
        self.assertEqual(attempts.identity("gemini:flash"),
                         {"agent": "gemini", "provider": "google", "model": "flash", "effort": None})
        self.assertEqual(attempts.identity("ollama:gpt-oss-high", CONF)["provider"], "local")  # codex with oss =

    def test_custom_agents(self):
        self.assertEqual(attempts.identity("local:qwen3-coder:30b", CONF),
                         {"agent": "local", "provider": "local", "model": "qwen3-coder:30b", "effort": None})
        self.assertEqual(attempts.identity("mistral:large-high", CONF),
                         {"agent": "mistral", "provider": "mistral", "model": "large", "effort": "high"})
        self.assertEqual(attempts.identity("stub:m1", CONF)["provider"], "custom")
        # an agent that is no longer in agents.conf: no effort split, provider custom
        self.assertEqual(attempts.identity("gone:m-high", {}),
                         {"agent": "gone", "provider": "custom", "model": "m-high", "effort": None})

    def test_qwen_provider(self):
        conf = {"deepseek": {"type": "qwen", "provider": "deepseek"}, "qwen": {"type": "qwen"}}
        self.assertEqual(attempts.provider_of("deepseek", conf), "deepseek")
        self.assertEqual(attempts.provider_of("qwen", conf), "qwen")
        self.assertEqual(attempts.provider_of("qwen", {}), "qwen")

    def test_bad_rung_never_raises(self):
        self.assertEqual(attempts.identity(""), {"agent": "claude", "provider": "claude", "model": "", "effort": None})
        self.assertEqual(attempts.identity("bad rung!")["agent"], "claude")

    def test_providers_table(self):
        ids = [p for p, _ in attempts.PROVIDERS]
        self.assertEqual(ids, ["claude", "openai", "google", "qwen", "deepseek", "openrouter", "local"])
        self.assertEqual(dict(attempts.PROVIDERS)["claude"], "Claude (Anthropic)")
        self.assertEqual(attempts.provider_name("mistral"), "mistral")


class Normalise(unittest.TestCase):
    def test_old_claude_line(self):
        rec = {"step": "S1", "rung": "opus-high", "model": "opus", "effort": "high", "outcome": "done",
               "per_model": {"claude-haiku-4-5": {"total": 10}, "claude-opus-5-5": {"total": 900}}}
        n = attempts.normalise(rec)
        self.assertEqual({k: n[k] for k in FIELDS},
                         {"agent": "claude", "provider": "claude", "model": "opus", "model_id": "claude-opus-5-5",
                          "effort": "high", "account": "default", "actor": "unknown"})
        self.assertNotIn("provider", rec)  # never rewritten in place
        self.assertEqual(n["outcome"], "done")

    def test_old_lines_without_model_or_per_model(self):
        n = attempts.normalise({"rung": "sonnet-medium"})
        self.assertEqual((n["model"], n["effort"], n["model_id"]), ("sonnet", "medium", "sonnet"))
        n = attempts.normalise({"rung": "codex:gpt-6.2-sol-high", "agent": "codex", "model": "gpt-6.2-sol",
                                "effort": ""}, CONF)
        self.assertEqual((n["provider"], n["effort"]), ("openai", None))
        n = attempts.normalise({"rung": "local:qwen3-coder:30b", "agent": "local"}, CONF)
        self.assertEqual((n["provider"], n["model"]), ("local", "qwen3-coder:30b"))
        n = attempts.normalise({})
        self.assertEqual((n["agent"], n["provider"], n["account"], n["actor"]), ("claude", "claude", "default", "unknown"))

    def test_new_line_kept(self):
        rec = {"rung": "opus-high", "agent": "claude", "provider": "claude", "model": "opus", "model_id": "x",
               "effort": "high", "account": "work", "actor": "web:t1:ops"}
        self.assertEqual({k: attempts.normalise(rec)[k] for k in FIELDS}, {k: rec[k] for k in FIELDS})


class Maker(unittest.TestCase):
    """4.11 S020: the maker of a model reached through OpenRouter, from the slug prefix; provider stays openrouter."""

    def test_maker_of(self):
        m = attempts.maker_of
        self.assertEqual(m("openrouter", "anthropic/claude-sonnet-4.5"), "Anthropic")
        self.assertEqual(m("openrouter", "openai/gpt-5"), "OpenAI")
        self.assertEqual(m("openrouter", "google/gemini-2.5-pro"), "Google")
        self.assertEqual(m("openrouter", "qwen/qwen3-coder"), "Qwen")
        self.assertEqual(m("openrouter", "deepseek/deepseek-chat"), "DeepSeek")
        self.assertEqual(m("openrouter", "meta-llama/llama-4"), "Meta")
        self.assertEqual(m("openrouter", "mistralai/devstral"), "Mistral")
        self.assertEqual(m("openrouter", "x-ai/grok-4"), "x-ai")        # unknown prefix as written
        self.assertIsNone(m("openrouter", "auto"))                       # no slug, no maker
        self.assertIsNone(m("openai", "anthropic/claude"))               # only OpenRouter has makers
        self.assertIsNone(m("claude", "opus"))

    def test_label(self):
        self.assertEqual(attempts.provider_label("openrouter", "Anthropic"), "OpenRouter · Anthropic")
        self.assertEqual(attempts.provider_label("openrouter", "Anthropic", short=True), "OpenRouter · Anthropic")
        self.assertEqual(attempts.provider_label("claude"), "Claude (Anthropic)")
        self.assertEqual(attempts.provider_label("claude", short=True), "Claude")

    def test_normalise_adds_maker(self):
        conf = agents.parse_conf("[or]\ntype = qwen\nprovider = openrouter\n")
        n = attempts.normalise({"rung": "or:anthropic/claude-sonnet-4.5", "agent": "or",
                                "model": "anthropic/claude-sonnet-4.5"}, conf)
        self.assertEqual((n["provider"], n["maker"]), ("openrouter", "Anthropic"))
        n = attempts.normalise({"rung": "opus-high"})
        self.assertNotIn("maker", n)                                     # old lines read as before
        rec = {"rung": "or:x/y", "agent": "or", "provider": "openrouter", "model": "x/y", "maker": "Kept"}
        self.assertEqual(attempts.normalise(rec, conf)["maker"], "Kept")


class Record(unittest.TestCase):
    """`metrics.py record` (both runners call it the same way) writes the seven fields on every new line."""

    def run_record(self, info, *pairs, conf=""):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "kit-home"
            home.mkdir()
            if conf:
                (home / "agents.conf").write_text(conf)
            ip = Path(d) / "info"
            ip.write_text("".join("%s=%s\n" % kv for kv in info.items()))
            env = dict(os.environ, LOOPSTER_HOME=str(home))
            subprocess.run([sys.executable, "-B", str(KIT / "metrics.py"), "record", d,
                            str(ip) if info else "-", *pairs], check=True, env=env)
            return [json.loads(x) for x in (Path(d) / "metrics.jsonl").read_text().splitlines()]

    def test_claude_attempt(self):
        usage = {"totals": {"total": 910}, "per_model": {"claude-haiku-4-5": {"total": 10},
                                                         "claude-opus-5-5": {"total": 900}}}
        rec, = self.run_record({"json": "1", "tokens_total": "910", "cost_usd": "1.5", "usage_json": json.dumps(usage)},
                               "program=p", "step=S1", "rung=opus-high", "model=opus", "effort=high", "outcome=done",
                               "account=default", "actor=unknown")
        self.assertEqual({k: rec[k] for k in FIELDS},
                         {"agent": "claude", "provider": "claude", "model": "opus", "model_id": "claude-opus-5-5",
                          "effort": "high", "account": "default", "actor": "unknown"})

    def test_custom_agent_attempt_and_defaults(self):
        rec, = self.run_record({"json": "0", "agent": "local", "cost_source": "local"},
                               "program=p", "step=S1", "rung=local:qwen3-coder:30b", "model=local:qwen3-coder:30b",
                               "effort=", "outcome=done", conf="[local]\ntype = custom\ncommand = x {model}\n"
                                                               "efforts = none\ncost = local\n")
        self.assertEqual({k: rec.get(k) for k in FIELDS},
                         {"agent": "local", "provider": "local", "model": "qwen3-coder:30b",
                          "model_id": "qwen3-coder:30b", "effort": None, "account": "default", "actor": "unknown"})
        self.assertEqual(rec["cost_source"], "local")

    def test_codex_attempt(self):
        rec, = self.run_record({}, "program=p", "step=S1", "rung=codex:gpt-6.2-sol-high", "outcome=done",
                               "account=work", "actor=alice")
        self.assertEqual({k: rec.get(k) for k in FIELDS},
                         {"agent": "codex", "provider": "openai", "model": "gpt-6.2-sol", "model_id": "gpt-6.2-sol",
                          "effort": "high", "account": "work", "actor": "alice"})

    def test_verify_line(self):
        rec, = self.run_record({}, "kind=verify", "program=p", "step=S1", "rung=sonnet-medium", "tokens_total=5",
                               "cost_usd=0.1", "secs=3", "result=pass", "account=default", "actor=unknown")
        self.assertEqual({k: rec.get(k) for k in FIELDS},
                         {"agent": "claude", "provider": "claude", "model": "sonnet", "model_id": "sonnet",
                          "effort": "medium", "account": "default", "actor": "unknown"})
        self.assertEqual(rec["kind"], "verify")


class Runners(unittest.TestCase):
    def test_both_runners_pass_account_and_actor(self):
        sh = (KIT / "runner.sh").read_text()
        self.assertGreaterEqual(sh.count('"account=$ATTEMPT_ACCOUNT" "actor=$ATTEMPT_ACTOR"'), 3)
        self.assertGreaterEqual(sh.count("  attempt_actor\n"), 3)  # the actor from Queued-by (§ 20.4, S005)
        ps = (KIT / "win" / "runner.ps1").read_text()
        self.assertGreaterEqual(ps.count("account = $script:ATTEMPT_ACCOUNT; actor = (attempt_actor)"), 3)


if __name__ == "__main__":
    unittest.main()
