"""Agent adapters kit/engine/agents/ (FEATURES § 6.2, § 6.4, § 6.9, S008): the rung syntax, agents.conf, the
Claude adapter's argv against the 3.x run_worker argv (golden), parse = loop_metrics extract, the usage-limit
rules moved into common.py, and the cli.py contract."""
import json
import os
import re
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
from agents import base, claude  # noqa: E402
import controls  # noqa: E402
import loop_metrics as lm  # noqa: E402

CLI = KIT / "engine" / "agents" / "cli.py"
CONF = """# machine agents
[codex]
type = codex

[local]
type    = custom
command = opencode run --model ollama/{model} --file {prompt_file} "Follow the loop worker instructions."
efforts = none   # no effort words

[ollama-codex]
type = codex
efforts = low medium
"""


class RungSyntax(unittest.TestCase):
    """§ 6.4: `[<agent>:]<model>[-<effort>]`, no prefix = claude."""

    def setUp(self):
        self.conf = agents.parse_conf(CONF)

    def test_parse_table(self):
        cases = {
            "opus-high": ("claude", "opus", "high"),
            "sonnet-medium": ("claude", "sonnet", "medium"),
            "claude:opus-xhigh": ("claude", "opus", "xhigh"),
            "codex:gpt-6.2-sol-high": ("codex", "gpt-6.2-sol", "high"),
            "codex:gpt-6.2-sol-ultra": ("codex", "gpt-6.2-sol", "ultra"),
            "codex:gpt-6.2-sol": ("codex", "gpt-6.2-sol", ""),
            "gemini:flash-lite": ("gemini", "flash-lite", ""),
            "gemini:pro": ("gemini", "pro", ""),
            "local:qwen3-coder:30b": ("local", "qwen3-coder:30b", ""),
            "local:qwen3-coder-high": ("local", "qwen3-coder-high", ""),
            "ollama-codex:gpt-oss-low": ("ollama-codex", "gpt-oss", "low"),
            "ollama-codex:gpt-oss-high": ("ollama-codex", "gpt-oss-high", ""),
        }
        for rung, want in cases.items():
            with self.subTest(rung=rung):
                self.assertEqual(agents.parse_rung(rung, self.conf), want)
                self.assertEqual(common.join_rung(*want), rung.replace("claude:", ""))

    def test_bad_rungs(self):
        for rung in ("", "opus high", "codex:gpt;rm", "codex:$(x)", "codex:`x`", "codex:", ":opus-high",
                     "Codex:gpt-high", "opus", "nobody:gpt-high", "a" * 101, "opus-high\n",
                     "codex:--yolo", "codex:-m-high", "gemini:--debug", "local:-x"):
            with self.subTest(rung=rung):
                with self.assertRaises(agents.AgentError):
                    agents.parse_rung(rung, self.conf)

    def test_conf_parse(self):
        self.assertEqual(self.conf["local"]["type"], "custom")
        self.assertIn("{prompt_file}", self.conf["local"]["command"])
        self.assertEqual(agents.efforts_of("local", self.conf), ())
        self.assertIsNone(agents.efforts_of("nobody", self.conf))
        for bad in ("key = v\n", "[x]\nnot a pair\n", "[x]\ntype = docker\n", "[Bad]\ntype = custom\n"):
            with self.subTest(bad=bad):
                with self.assertRaises(agents.AgentError):
                    agents.parse_conf(bad)

    def test_conf_from_kit_home_only(self):
        with tempfile.TemporaryDirectory() as d:
            old = os.environ.get("LOOP_KIT_HOME")
            os.environ["LOOP_KIT_HOME"] = d
            try:
                self.assertEqual(agents.load_conf(), {})
                Path(d, "agents.conf").write_text(CONF)
                self.assertEqual(agents.parse_rung("local:m"), ("local", "m", ""))
            finally:
                if old is None:
                    os.environ.pop("LOOP_KIT_HOME")
                else:
                    os.environ["LOOP_KIT_HOME"] = old

    def test_controls_ladder_accepts_prefixed_rungs(self):
        self.assertTrue(controls.RUNG_RE.match("opus-high"))
        self.assertTrue(controls.RUNG_RE.match("codex:gpt-6.2-sol-high"))
        self.assertTrue(controls.RUNG_RE.match("local:qwen3-coder:30b"))
        self.assertTrue(controls.RUNG_RE.match("gemini:flash-lite"))
        for bad in ("opus", "opus-max", "Opus-high", "codex:", "codex:a b", "codex:$(x)", ":x"):
            with self.subTest(bad=bad):
                self.assertFalse(controls.RUNG_RE.match(bad))

    def test_metrics_parse_tag_keeps_prefix(self):
        t = lm.parse_tag("- [ ] **S1** {rung:codex:gpt-6.2-sol-medium est:8m tok:1.5M} x")
        self.assertEqual(t, {"rung": "codex:gpt-6.2-sol-medium", "est": "8m", "tok": "1.5M"})
        self.assertEqual(lm.parse_tag("{rung:opus-high est:12m tok:3M}")["rung"], "opus-high")
        self.assertEqual(common.parse_tag("{rung:local:qwen3-coder:30b est:5m tok:1M}")["rung"],
                         "local:qwen3-coder:30b")


class ClaudeLaunch(unittest.TestCase):
    """Golden: the 3.x run_worker argv (run_loop.sh; the selftest checks the same strings on the live runner,
    sections lean, sandbox, escalation)."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.pf = os.path.join(self.d, "PROMPT.md")
        Path(self.pf).write_text("Do one step.\n\nThen exit.\n\n")
        self.a = agents.get("claude", {})

    def req(self, **kw):
        kw.setdefault("model", "sonnet")
        kw.setdefault("effort", "high")
        kw.setdefault("bin", ["claude"])
        return base.LaunchRequest(prompt_file=self.pf, workdir=self.d, **kw)

    def tail(self, launch):
        """The argv after `claude -p <prompt>`, as the selftest stub records it (`printf '<%s>' "${@:3}"`)."""
        argv = launch.argv
        i = argv.index("-p")
        return "".join(f"<{x}>" for x in argv[i + 2:])

    def test_plain(self):
        la = self.a.launch(self.req())
        self.assertEqual(la.argv[:3], ["claude", "-p", "Do one step.\n\nThen exit."])
        self.assertEqual(self.tail(la),
                         "<--dangerously-skip-permissions><--output-format><stream-json><--verbose><--model><sonnet>"
                         "<--effort><high>")
        self.assertIsNone(la.stdin)
        self.assertEqual(la.env, {})

    def test_resume(self):
        la = self.a.launch(self.req(model="opus", effort="xhigh", resume="sess-fable-1"))
        self.assertEqual(" ".join(la.argv[3:]),
                         "--dangerously-skip-permissions --resume sess-fable-1 --output-format stream-json --verbose "
                         "--model opus --effort xhigh")

    def test_model_selection_off(self):
        la = self.a.launch(self.req(model_selection=False))
        self.assertEqual(self.tail(la), "<--dangerously-skip-permissions><--output-format><stream-json><--verbose>")

    def test_no_python_no_stream_json(self):
        la = self.a.launch(self.req(structured=False))
        self.assertEqual(self.tail(la), "<--dangerously-skip-permissions><--model><sonnet><--effort><high>")

    def test_lean_settings(self):
        st = "/r/loop/.state/worker-settings.json"
        la = self.a.launch(self.req(extra_args=["--setting-sources", "", "--settings", st, "--strict-mcp-config",
                                                "--mcp-config", "/r/loop/.state/worker-mcp.json"],
                                    env={"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "LOOP_TURN_BUDGET": "50"}))
        self.assertEqual(la.argv[:5], ["env", "CLAUDE_CODE_DISABLE_AUTO_MEMORY=1", "LOOP_TURN_BUDGET=50", "claude",
                                       "-p"])
        self.assertEqual(self.tail(la),
                         "<--dangerously-skip-permissions><--output-format><stream-json><--verbose><--model><sonnet>"
                         f"<--effort><high><--setting-sources><><--settings><{st}><--strict-mcp-config>"
                         "<--mcp-config></r/loop/.state/worker-mcp.json>")

    def test_sandbox_wrap_and_drop(self):
        la = self.a.launch(self.req(wrap=["srt", "--settings", "/s.json", "--"], bin=["/usr/bin/claude"],
                                    skip_permissions=False))
        self.assertEqual(la.argv[:6], ["srt", "--settings", "/s.json", "--", "/usr/bin/claude", "-p"])
        self.assertNotIn("--dangerously-skip-permissions", la.argv)

    def test_prompt_on_stdin_windows(self):
        la = self.a.launch(self.req(prompt_on="stdin", bin=["node", "cli.js"]))
        self.assertEqual(la.argv[:4], ["node", "cli.js", "-p", "--dangerously-skip-permissions"])
        self.assertEqual(la.stdin, self.pf)
        self.assertEqual(la.cwd, self.d)

    def test_prompt_text_with_shell_characters_stays_one_element(self):
        Path(self.pf).write_text("a; rm -rf / $(x) `y` \"z\"\n")
        la = self.a.launch(self.req())
        self.assertEqual(la.argv[2], "a; rm -rf / $(x) `y` \"z\"")

    def test_runner_sources_still_build_this_argv(self):
        """If a runner changes its Claude argv, this adapter (and its golden strings) must follow."""
        sh = (KIT / "run_loop.sh").read_text()
        body = sh[sh.index("\nrun_worker() {"):]
        body = body[:body.index("\n}\n")]
        order = [body.index(s) for s in ('args+=(--resume "$resume")', "args+=(--output-format stream-json --verbose)",
                                          'args+=(--model "$model")', 'args+=(--effort "$effort")',
                                          'args+=(${WORKER_ARGS[@]+"${WORKER_ARGS[@]}"})')]
        self.assertEqual(order, sorted(order))
        self.assertIn('"${cmd[@]}" -p "$prompt" ${WORKER_SKIP[@]+"${WORKER_SKIP[@]}"} ${args[@]+"${args[@]}"}', body)
        self.assertIn('[ -n "$SANDBOX_BIN" ] && cmd=("$SANDBOX_BIN")\n  [ "${#WORKER_ENV[@]}" -gt 0 ] && cmd=(env '
                      '"${WORKER_ENV[@]}" "${cmd[@]}")\n  cmd=(${WORKER_WRAP[@]+"${WORKER_WRAP[@]}"} "${cmd[@]}")', body)
        ps = (KIT / "win" / "run_loop.ps1").read_text()
        body = ps[ps.index("function run_worker {"):]
        order = [body.index(s) for s in ("$a.Add('--resume')", "$a.Add('--output-format')", "$a.Add('--model')",
                                          "$a.Add('--effort')", "foreach ($x in $script:WORKER_ARGS) { $a.Add($x) }",
                                          "$psi.ArgumentList.Add('-p')",
                                          "$psi.ArgumentList.Add('--dangerously-skip-permissions')",
                                          "foreach ($x in $a) { $psi.ArgumentList.Add($x) }")]
        self.assertEqual(order, sorted(order))


class ClaudeParse(unittest.TestCase):
    RAW = "\n".join([
        json.dumps({"type": "system", "subtype": "init", "session_id": "s1"}),
        "stderr noise",
        json.dumps({"type": "result", "result": "All done.\nSTEP_DONE S001", "session_id": "s1", "num_turns": 7,
                    "is_error": False, "total_cost_usd": 1.25,
                    "usage": {"input_tokens": 10, "output_tokens": 20, "cache_read_input_tokens": 300,
                              "cache_creation_input_tokens": 40},
                    "modelUsage": {"claude-opus-5-5": {"inputTokens": 10, "outputTokens": 20,
                                                       "cacheReadInputTokens": 300,
                                                       "cacheCreationInputTokens": 40, "costUSD": 1.25}}}),
    ]) + "\n"

    def test_parse_matches_extract(self):
        d = tempfile.mkdtemp()
        raw, t1, i1, t2, i2 = (os.path.join(d, n) for n in ("raw", "t1", "i1", "t2", "i2"))
        Path(raw).write_text(self.RAW)
        lm.cmd_extract(raw, t1, i1)
        rc = subprocess.run([sys.executable, "-B", str(CLI), "parse", "--agent", "claude", "--raw", raw, "--txt", t2,
                             "--info", i2, "--json"], capture_output=True, text=True).returncode
        self.assertEqual(rc, 0)
        self.assertEqual(Path(t1).read_text(), Path(t2).read_text())
        self.assertEqual(Path(i2).read_text(), Path(i1).read_text() + "agent=claude\ncost_source=reported\n")
        r = claude.Claude().parse(self.RAW)
        self.assertEqual((r.session_id, r.turns, r.is_error, r.cost_usd, r.structured), ("s1", 7, False, 1.25, True))
        self.assertEqual(r.tokens["total"], 370)
        self.assertIn("STEP_DONE S001", r.text)
        info = r.info("claude")
        self.assertEqual(info["tokens_total"], "370")
        self.assertEqual(info["usage_json"], lm.read_info(i1)["usage_json"])

    def test_truncated_stream(self):
        r = claude.Claude().parse(self.RAW.splitlines()[0] + "\nkilled\n")
        self.assertFalse(r.structured)
        self.assertEqual(r.info("claude")["json"], "0")
        self.assertIn("killed", r.text)


class Limits(unittest.TestCase):
    """The 3.x usage_limit_hit ERE and limit_reset_seconds, now in common.py."""
    NOW = 1796479200          # 2026-12-05 14:00:00 UTC

    def test_hit_on_last_five_lines_only(self):
        self.assertTrue(common.usage_limit_hit("x\nClaude AI usage limit reached|1796500000\n"))
        self.assertTrue(common.usage_limit_hit("You've hit your session limit · resets 3pm (UTC)\n"))
        self.assertTrue(common.usage_limit_hit("API Error: Rate limit exceeded\n"))
        self.assertFalse(common.usage_limit_hit("usage limit\n" + "ok\n" * 5))
        self.assertTrue(common.usage_limit_hit("usage limit\n" + "ok\n" * 4))
        self.assertFalse(common.usage_limit_hit("all fine\nSTEP_DONE S001\n"))

    def test_reset_times(self):
        f = common.limit_reset_seconds
        self.assertEqual(f("You've hit your limit · resets 3pm (UTC)\n", self.NOW), 3600 + 60)
        self.assertEqual(f("limit reached, resets at 14:30 (UTC)\n", self.NOW), 1800 + 60)
        self.assertEqual(f("usage limit · resets 4:15pm\n", self.NOW), 8100 + 60)
        self.assertEqual(f("usage limit · resets 1pm (UTC)\n", self.NOW), 21600)        # tomorrow, capped at 6 h
        self.assertEqual(f("usage limit · resets 5pm (Europe/Berlin)\n", self.NOW), 7200 + 60)
        self.assertIsNone(f("usage limit reached\n", self.NOW))
        self.assertIsNone(f("usage limit · resets soon\n", self.NOW))

    def test_relative_resets(self):
        f = common.relative_reset_seconds
        self.assertEqual(f("Rate limit. Please try again in 2h 5m."), 7500 + 60)
        self.assertEqual(f("quota exhausted, retry in 45s"), 105)
        self.assertEqual(f("resets in 30 minutes"), 1860)
        self.assertEqual(f("try again in 9 hours"), 21600)
        self.assertIsNone(f("try again later"))

    def test_claude_adapter_limit(self):
        a = claude.Claude()
        self.assertEqual(a.limit("ok\n"), (False, None))
        hit, secs = a.limit("You've hit your limit · resets 3pm (UTC)\n")
        self.assertTrue(hit)
        self.assertIsInstance(secs, int)
        self.assertEqual(a.limit("usage limit reached\n"), (True, None))

    def test_bash_twin_agrees(self):
        """common.limit_reset_seconds agrees with run_loop.sh's GNU-date parser on the formats Claude prints."""
        sh = (KIT / "run_loop.sh").read_text()
        fn = re.search(r"\nlimit_reset_seconds\(\) \{.*?\n\}\n", sh, re.S).group(0)
        for msg in ("You've hit your limit · resets 3pm (UTC)", "limit · resets 11:30pm (UTC)",
                    "usage limit · resets 5am (Asia/Riyadh)"):
            with self.subTest(msg=msg):
                d = tempfile.mkdtemp()
                p = os.path.join(d, "t")
                Path(p).write_text(msg + "\n")
                out = subprocess.run(["bash", "-c", fn + '\nlimit_reset_seconds "$1"', "x", p],
                                     capture_output=True, text=True).stdout.strip()
                py = common.limit_reset_seconds(msg + "\n")
                self.assertTrue(out, "GNU date could not parse")
                self.assertLessEqual(abs(int(out) - py), 2)


class Cli(unittest.TestCase):
    def run_cli(self, *args, env=None):
        p = subprocess.run([sys.executable, "-B", str(CLI), *args], capture_output=True, text=True,
                           env={**os.environ, **(env or {})})
        return p.returncode, (json.loads(p.stdout) if p.stdout.strip().startswith("{") else p.stdout)

    def test_launch_contract(self):
        d = tempfile.mkdtemp()
        pf = os.path.join(d, "p.md")
        Path(pf).write_text("hello\n")
        rc, j = self.run_cli("launch", "--agent", "claude", "--model", "opus", "--effort", "high", "--prompt-file",
                             pf, "--workdir", d, "--out", os.path.join(d, "o"), "--bin", "claude",
                             "--arg=--settings", "--arg=/x.json", "--env", "A=1", "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(set(j), {"argv", "env", "stdin", "cwd", "effort", "notes"})   # S016b: effort, notes
        self.assertEqual(j["argv"], ["env", "A=1", "claude", "-p", "hello", "--dangerously-skip-permissions",
                                     "--output-format", "stream-json", "--verbose", "--model", "opus", "--effort",
                                     "high", "--settings", "/x.json"])
        rc, j = self.run_cli("launch", "--agent", "claude", "--prompt-file", pf, "--prompt-on", "stdin",
                             "--no-model-selection", "--model", "opus", "--json")
        self.assertEqual((rc, j["stdin"], j["argv"][-1]), (0, pf, "--verbose"))

    def test_errors_and_rung(self):
        with tempfile.TemporaryDirectory() as home:
            env = {"LOOP_KIT_HOME": home}
            self.assertEqual(self.run_cli("launch", "--agent", "nobody", "--prompt-file", "x", "--json",
                                          env=env)[0], 2)
            self.assertEqual(self.run_cli("launch", "--json", env=env)[0], 2)
            rc, j = self.run_cli("rung", "codex:gpt-6.2-sol-high", "--json", env=env)
            self.assertEqual((rc, j), (0, {"agent": "codex", "model": "gpt-6.2-sol", "effort": "high"}))
            self.assertEqual(self.run_cli("rung", "codex:$(x)", "--json", env=env)[0], 2)
            Path(home, "agents.conf").write_text(CONF)
            rc, j = self.run_cli("launch", "--agent", "local", "--prompt-file", "x", "--json", env=env)
            self.assertEqual((rc, j["argv"][:2]), (0, ["opencode", "run"]))     # custom adapter (S010)

    def test_limit_and_check(self):
        d = tempfile.mkdtemp()
        t = os.path.join(d, "t")
        Path(t).write_text("x\nYou've hit your limit · resets 3pm (UTC)\n")
        rc, j = self.run_cli("limit", "--agent", "claude", "--txt", t, "--rc", "1", "--json")
        self.assertEqual(rc, 0)
        self.assertTrue(j["hit"])
        self.assertIsInstance(j["reset_secs"], int)
        rc, j = self.run_cli("check", "--agent", "claude", "--json", env={"PATH": d})
        self.assertEqual(rc, 1)
        self.assertFalse(j["installed"])
        fake = Path(d, "claude")
        fake.write_text("#!/bin/sh\necho '2.1.333 (Claude Code)'\n")
        fake.chmod(0o755)
        rc, j = self.run_cli("check", "--agent", "claude", "--json", env={"PATH": d + os.pathsep + "/usr/bin:/bin"})
        self.assertEqual((rc, j["installed"], j["version"]), (0, True, "2.1.333 (Claude Code)"))


if __name__ == "__main__":
    unittest.main()
