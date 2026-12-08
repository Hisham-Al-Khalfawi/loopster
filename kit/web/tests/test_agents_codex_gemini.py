"""Codex CLI and Gemini CLI adapters (FEATURES § 6.1, § 6.3, § 6.9, S009): argv per sandbox mode, parse on
fixtures written from the documented samples (Codex non-interactive page and exec_events.rs, Gemini headless.md
and types.ts), truncated streams, failures, exit codes 53 / 42, limit messages with and without a reset time,
check() with fake binaries, and the cli.py contract. No real agent is called."""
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
import common  # noqa: E402
import agents  # noqa: E402
from agents import base, codex, gemini  # noqa: E402

CLI = KIT / "engine" / "agents" / "cli.py"

# developers.openai.com/codex/noninteractive "--json" sample, plus the usage fields of exec_events.rs.
CODEX_OK = "\n".join([
    '{"type":"thread.started","thread_id":"0199a213-81c0-7800-8aa1-bbab2a035a53"}',
    '{"type":"turn.started"}',
    '{"type":"item.started","item":{"id":"item_1","type":"command_execution","command":"bash -lc ls",'
    '"status":"in_progress"}}',
    '{"type":"item.completed","item":{"id":"item_1","type":"command_execution","command":"bash -lc ls",'
    '"aggregated_output":"docs\\nsdk\\n","exit_code":0,"status":"completed"}}',
    '{"type":"item.completed","item":{"id":"item_2","type":"reasoning","text":"**Listing the repo**"}}',
    '{"type":"item.completed","item":{"id":"item_3","type":"agent_message",'
    '"text":"Repo contains docs, sdk, and examples directories.\\nSTEP_DONE S001"}}',
    '{"type":"turn.completed","usage":{"input_tokens":24763,"cached_input_tokens":24448,'
    '"output_tokens":122,"reasoning_output_tokens":64}}',
]) + "\n"
CODEX_FAILED = "\n".join([
    '{"type":"thread.started","thread_id":"t-2"}',
    '{"type":"turn.started"}',
    '{"type":"error","message":"stream disconnected before completion"}',
    '{"type":"turn.failed","error":{"message":"You\'ve hit your usage limit. Upgrade to Pro or try again in '
    '2 hours 5 minutes."}}',
]) + "\n"
# packages/core/src/output/types.ts JsonStreamEvent shapes.
GEMINI_OK = "\n".join([
    '{"type":"init","timestamp":"2026-12-05T10:00:00.000Z","session_id":"g-123","model":"gemini-2.5-flash"}',
    '{"type":"message","timestamp":"2026-12-05T10:00:00.100Z","role":"user","content":"Follow the loop"}',
    '{"type":"message","timestamp":"2026-12-05T10:00:01.000Z","role":"assistant","content":"Done the ","delta":true}',
    '{"type":"message","timestamp":"2026-12-05T10:00:01.100Z","role":"assistant","content":"step.","delta":true}',
    '{"type":"tool_use","timestamp":"2026-12-05T10:00:02.000Z","tool_name":"run_shell_command","tool_id":"t1",'
    '"parameters":{"command":"git status"}}',
    '{"type":"tool_result","timestamp":"2026-12-05T10:00:03.000Z","tool_id":"t1","status":"success","output":""}',
    '{"type":"message","timestamp":"2026-12-05T10:00:04.000Z","role":"assistant","content":"STEP_DONE S001",'
    '"delta":false}',
    '{"type":"result","timestamp":"2026-12-05T10:00:05.000Z","status":"success","stats":{"total_tokens":1500,'
    '"input_tokens":1200,"output_tokens":300,"cached":200,"input":1000,"duration_ms":5000,"tool_calls":1,'
    '"models":{"gemini-2.5-flash":{"total_tokens":1500,"input_tokens":1200,"output_tokens":300,"cached":200,'
    '"input":1000}}}}',
]) + "\n"
GEMINI_QUOTA = "\n".join([
    '{"type":"init","timestamp":"t","session_id":"g-9","model":"gemini-2.5-pro"}',
    '{"type":"error","timestamp":"t","severity":"error","message":"[API Error: 429 RESOURCE_EXHAUSTED] Quota '
    'exceeded for quota metric. Please retry in 45s."}',
    '{"type":"result","timestamp":"t","status":"error","error":{"type":"FatalTurnLimitedError",'
    '"message":"Quota exceeded"},"stats":{"total_tokens":0,"input_tokens":0,"output_tokens":0,"cached":0,'
    '"input":0,"duration_ms":10,"tool_calls":0,"models":{}}}',
]) + "\n"


def req(**kw):
    d = dict(prompt_file="/w/loopster/.state/prompt.md", model="gpt-6.2-sol", effort="high", workdir="/w", out="/w/o")
    d.update(kw)
    return base.LaunchRequest(**d)


class CodexLaunch(unittest.TestCase):
    def test_argv_every_sandbox_mode(self):
        for mode in ("off", "process", "container", "repo", "strict"):
            ln = codex.Codex().launch(req(sandbox=mode))
            self.assertEqual(ln.argv, ["codex", "exec", "--json", "--cd", "/w", "-m", "gpt-6.2-sol", "-c",
                                       'model_reasoning_effort="high"',
                                       "--dangerously-bypass-approvals-and-sandbox", "-"], mode)
            self.assertEqual((ln.stdin, ln.cwd), ("/w/loopster/.state/prompt.md", "/w"))

    def test_no_effort_wrap_extras_env_oss(self):
        ln = codex.Codex(oss="ollama").launch(req(model="gpt-oss:20b", effort="", wrap=["srt", "--settings", "s"],
                                                  extra_args=["--add-dir", "/tmp/x"], env={"A": "1"}))
        self.assertEqual(ln.argv, ["srt", "--settings", "s", "codex", "exec", "--json", "--cd", "/w", "-m",
                                   "gpt-oss:20b", "--oss", "--local-provider", "ollama",
                                   "--dangerously-bypass-approvals-and-sandbox", "--add-dir", "/tmp/x", "-"])
        self.assertEqual(ln.env, {"A": "1"})
        with self.assertRaises(ValueError):
            codex.Codex(oss="vllm")

    def test_prompt_never_in_argv(self):
        d = tempfile.mkdtemp()
        pf = os.path.join(d, "p.md")
        Path(pf).write_text("STEP $(rm -rf ~) `x`; secret task text\n")
        for ad in (codex.Codex(), gemini.Gemini()):
            ln = ad.launch(req(prompt_file=pf))
            self.assertFalse(any("secret task text" in a for a in ln.argv), ad.name)
            self.assertEqual(ln.stdin, pf)


class CodexParse(unittest.TestCase):
    def test_documented_sample(self):
        r = codex.Codex().parse(CODEX_OK)
        self.assertTrue(r.structured)
        self.assertEqual((r.session_id, r.turns, r.is_error), ("0199a213-81c0-7800-8aa1-bbab2a035a53", 1, False))
        self.assertEqual(r.tokens, {"input": 315, "output": 122, "cache_read": 24448, "cache_write": 0,
                                    "reasoning": 64, "total": 24885})
        self.assertIn("STEP_DONE S001", r.text)
        self.assertNotIn("Listing the repo", r.text)
        self.assertEqual((r.cost_usd, r.cost_source), (0.0, "none"))
        info = r.info("codex")
        self.assertEqual((info["json"], info["tokens_total"], info["agent"], info["cost_source"], info["num_turns"]),
                         ("1", "24885", "codex", "none", "1"))

    def test_turns_summed_and_cache_write(self):
        raw = CODEX_OK + '{"type":"turn.completed","usage":{"input_tokens":100,"cached_input_tokens":10,' \
                         '"cache_write_input_tokens":20,"output_tokens":5,"reasoning_output_tokens":0}}\n'
        r = codex.Codex().parse(raw)
        self.assertEqual(r.turns, 2)
        self.assertEqual((r.tokens["input"], r.tokens["cache_write"], r.tokens["total"]), (385, 20, 24990))

    def test_failed_and_recovered(self):
        r = codex.Codex().parse(CODEX_FAILED)
        self.assertTrue(r.is_error)
        self.assertIn("usage limit", r.text)
        r = codex.Codex().parse(CODEX_FAILED + '{"type":"turn.completed","usage":{"input_tokens":1,'
                                               '"cached_input_tokens":0,"output_tokens":1}}\n')
        self.assertFalse(r.is_error)

    def test_truncated_and_plain_text(self):
        r = codex.Codex().parse(CODEX_OK.splitlines()[0] + '\n{"type":"item.comp')
        self.assertTrue(r.structured)
        self.assertEqual((r.turns, r.tokens["total"]), (0, 0))
        self.assertIn('{"type":"item.comp', r.text)
        r = codex.Codex().parse("codex: command not found\n")
        self.assertFalse(r.structured)
        self.assertEqual(r.info("codex"), {"json": "0", "agent": "codex", "cost_source": "none"})
        self.assertEqual(codex.Codex(oss="ollama").parse(CODEX_OK).cost_source, "local")

    def test_nonzero_exit_is_error(self):
        self.assertTrue(codex.Codex().parse_rc(CODEX_OK, 1).is_error)
        self.assertFalse(codex.Codex().parse_rc(CODEX_OK, 0).is_error)


class CodexLimit(unittest.TestCase):
    def test_relative_reset(self):
        r = codex.Codex().parse(CODEX_FAILED)
        self.assertEqual(codex.Codex().limit(r.text), (True, 2 * 3600 + 5 * 60 + 60))

    def test_clock_reset(self):
        now = 1796500000
        text = "x\nYou've hit your usage limit. Upgrade to Plus or try again at 3:05 PM.\n"
        secs = codex.clock_reset_seconds(text, now=now)
        self.assertIsInstance(secs, int)
        self.assertTrue(60 < secs <= common.LIMIT_CAP_SECS)
        hit, secs = codex.Codex().limit(text)
        self.assertTrue(hit)
        self.assertIsInstance(secs, int)

    def test_no_reset_and_no_hit(self):
        self.assertEqual(codex.Codex().limit("error: 429 Too Many Requests\n"), (True, None))
        self.assertEqual(codex.Codex().limit("rate limit hit long ago\n1\n2\n3\n4\n5\n"), (False, None))
        self.assertEqual(codex.Codex().limit("STEP_DONE S001\n"), (False, None))

    def test_env_fault(self):
        self.assertEqual(codex.Codex().env_fault("", 127), "agent")
        self.assertEqual(codex.Codex().env_fault("error: unexpected argument '--full-auto' found", 2), "agent")
        self.assertIsNone(codex.Codex().env_fault("tests failed", 1))


class GeminiLaunch(unittest.TestCase):
    def test_argv_every_sandbox_mode(self):
        for mode in ("off", "process", "container", "repo", "strict"):
            ln = gemini.Gemini().launch(req(model="flash-lite", effort="", sandbox=mode))
            self.assertEqual(ln.argv, ["gemini", "-o", "stream-json", "--approval-mode", "yolo", "--skip-trust",
                                       "-m", "flash-lite", "-p", gemini.PROMPT_ARG], mode)
            self.assertEqual((ln.stdin, ln.cwd), ("/w/loopster/.state/prompt.md", "/w"))
            self.assertNotIn("--yolo", ln.argv)

    def test_wrap_bin_extras(self):
        ln = gemini.Gemini().launch(req(model="pro", effort="", wrap=["srt"], bin=["/opt/gemini"],
                                        extra_args=["--include-directories", "/x"]))
        self.assertEqual(ln.argv[:3], ["srt", "/opt/gemini", "-o"])
        self.assertEqual(ln.argv[-4:], ["--include-directories", "/x", "-p", gemini.PROMPT_ARG])


class GeminiParse(unittest.TestCase):
    def test_types_ts_sample(self):
        r = gemini.Gemini().parse(GEMINI_OK)
        self.assertTrue(r.structured)
        self.assertEqual((r.session_id, r.is_error, r.turns), ("g-123", False, 1))
        self.assertEqual(r.tokens, {"input": 1000, "output": 300, "cache_read": 200, "cache_write": 0,
                                    "reasoning": 0, "total": 1500})
        self.assertEqual(list(r.per_model), ["gemini-2.5-flash"])
        self.assertEqual(r.per_model["gemini-2.5-flash"]["cache_read"], 200)
        self.assertEqual(r.text, "Done the step.\nSTEP_DONE S001\n")
        self.assertNotIn("Follow the loop", r.text)
        self.assertEqual(r.info("gemini")["usage_json"],
                         json.dumps({"totals": r.tokens, "per_model": r.per_model}, separators=(",", ":")))

    def test_error_result_and_exit_codes(self):
        r = gemini.Gemini().parse(GEMINI_QUOTA)
        self.assertTrue(r.is_error)
        self.assertIn("RESOURCE_EXHAUSTED", r.text)
        self.assertTrue(gemini.Gemini().parse_rc(GEMINI_OK, 1).is_error)
        r53 = gemini.Gemini().parse_rc(GEMINI_OK.replace('"status":"success"', '"status":"error"'), 53)
        self.assertTrue(r53.is_error)
        self.assertIsNone(gemini.Gemini().env_fault("", 53))       # turn limit: no marker, 3.x no-progress
        self.assertEqual(gemini.Gemini().env_fault("Unknown argument", 42), "agent")
        self.assertEqual(gemini.Gemini().env_fault("", 127), "agent")
        self.assertIsNone(gemini.Gemini().env_fault("", 1))

    def test_truncated_stream(self):
        r = gemini.Gemini().parse("\n".join(GEMINI_OK.splitlines()[:4]) + "\n{\"type\":\"res")
        self.assertTrue(r.structured)
        self.assertTrue(r.is_error)                                  # no result event
        self.assertEqual(r.tokens["total"], 0)
        self.assertIn("Done the step.", r.text)
        self.assertFalse(gemini.Gemini().parse("Loaded cached credentials.\n").structured)


class GeminiLimit(unittest.TestCase):
    def test_quota_with_and_without_reset(self):
        r = gemini.Gemini().parse(GEMINI_QUOTA)
        self.assertEqual(gemini.Gemini().limit(r.text), (True, 45 + 60))
        self.assertEqual(gemini.Gemini().limit("Error: 429 Too Many Requests\n"), (True, None))
        self.assertEqual(gemini.Gemini().limit("STEP_DONE S001\n"), (False, None))


class Registry(unittest.TestCase):
    def test_get_builtins_and_conf(self):
        conf = agents.parse_conf("[ollama-codex]\ntype = codex\noss = ollama\nefforts = low medium\n"
                                 "[g2]\ntype = gemini\ncommand = npx @google/gemini-cli\n[bad]\ntype = codex\n"
                                 "oss = vllm\n")
        self.assertIsInstance(agents.get("codex", conf={}), codex.Codex)
        self.assertIsInstance(agents.get("gemini", conf={}), gemini.Gemini)
        a = agents.get("ollama-codex", conf=conf)
        self.assertEqual((a.name, a.oss), ("ollama-codex", "ollama"))
        g = agents.get("g2", conf=conf)
        self.assertEqual(g.launch(req(model="pro", effort="")).argv[:3], ["npx", "@google/gemini-cli", "-o"])
        with self.assertRaises(agents.AgentError):
            agents.get("bad", conf=conf)


class Check(unittest.TestCase):
    def test_fake_binaries(self):
        d = tempfile.mkdtemp()
        for ad, exe, ver in ((codex.Codex(), "codex", "codex-cli 0.174.0"), (gemini.Gemini(), "gemini", "0.72.0")):
            self.assertFalse(ad.check(which=lambda x: None)["installed"])
            fake = Path(d, exe)
            fake.write_text(f"#!/bin/sh\necho '{ver}'\n")
            fake.chmod(0o755)
            r = ad.check(which=lambda x, p=str(fake): p if x == exe else None)
            self.assertEqual((r["installed"], r["version"], r["reason"]), (True, ver, ""))
            old = Path(d, exe + "-old")
            old.write_text("#!/bin/sh\necho 'unknown option' >&2\nexit 2\n")
            old.chmod(0o755)
            r = ad.check(which=lambda x, p=str(old): p)
            self.assertEqual((r["installed"], r["reason"]), (True, f"{exe} --version exited 2"))


class Cli(unittest.TestCase):
    def run_cli(self, *args):
        with tempfile.TemporaryDirectory() as home:
            p = subprocess.run([sys.executable, "-B", str(CLI), *args], capture_output=True, text=True,
                               env={**os.environ, "LOOPSTER_HOME": home})
        return p.returncode, (json.loads(p.stdout) if p.stdout.strip().startswith("{") else p.stdout)

    def test_launch_parse_limit(self):
        d = tempfile.mkdtemp()
        pf, raw, txt, info = (os.path.join(d, n) for n in ("p.md", "raw", "txt", "info"))
        Path(pf).write_text("prompt\n")
        rc, j = self.run_cli("launch", "--agent", "codex", "--model", "gpt-6.2-sol", "--effort", "medium",
                             "--prompt-file", pf, "--workdir", d, "--json")
        self.assertEqual((rc, j["argv"][0], j["argv"][-1], j["stdin"], j["cwd"]), (0, "codex", "-", pf, d))
        Path(raw).write_text(GEMINI_OK)
        rc, _ = self.run_cli("parse", "--agent", "gemini", "--raw", raw, "--txt", txt, "--info", info, "--rc", "0")
        self.assertEqual(rc, 0)
        kv = dict(line.split("=", 1) for line in Path(info).read_text().splitlines())
        self.assertEqual((kv["agent"], kv["cost_source"], kv["is_error"], kv["tokens_total"], kv["session_id"]),
                         ("gemini", "none", "0", "1500", "g-123"))
        self.assertIn("STEP_DONE S001", Path(txt).read_text())
        Path(raw).write_text(CODEX_FAILED)
        self.run_cli("parse", "--agent", "codex", "--raw", raw, "--txt", txt, "--info", info)
        rc, j = self.run_cli("limit", "--agent", "codex", "--txt", txt, "--rc", "1", "--json")
        self.assertEqual((rc, j), (0, {"hit": True, "reset_secs": 7560}))


if __name__ == "__main__":
    unittest.main()
