"""Qwen Code adapter and OpenAI-compatible presets (FEATURES § 20.5, 4.8 S006): argv and environment with and
without a base_url, base_url and key_env rules, parse on fixtures written from Qwen Code 0.29.6's stream-json
adapter (system init, assistant messages, result with usage), errors, cut-off streams, limits, exit codes; the
registry (type qwen, rungs), providers, the key_env copy rule in accounts.launch_env (names only, a placeholder
for a local server), doctor's section checks, the presets in agents.conf.example, and a fake `qwen` script run
through cli.py launch and parse. No real agent is called and no key value appears in any output."""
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
import accounts  # noqa: E402
import agents  # noqa: E402
import attempts  # noqa: E402
from agents import base, qwen  # noqa: E402

CLI = KIT / "engine" / "agents" / "cli.py"
SENTINEL = "sk-SENTINEL-qwen-5d1a"

# Qwen Code 0.29.6 StreamJsonOutputAdapter shapes: buildSystemMessage, buildMessage, buildResultMessage.
QWEN_OK = "\n".join([
    '{"type":"system","subtype":"init","uuid":"q-1","session_id":"q-1","cwd":"/w","tools":["read_file"],'
    '"mcp_servers":[],"model":"deepseek-chat","permission_mode":"yolo","qwen_code_version":"0.29.6"}',
    '{"type":"assistant","uuid":"m1","session_id":"q-1","parent_tool_use_id":null,"message":{"id":"m1",'
    '"type":"message","role":"assistant","model":"deepseek-chat","content":[{"type":"tool_use","id":"c1",'
    '"name":"read_file","input":{"path":"loopster/TASKS.md"}}],"stop_reason":"tool_use","usage":{"input_tokens":700,'
    '"output_tokens":20}}}',
    '{"type":"user","uuid":"u1","session_id":"q-1","parent_tool_use_id":null,"message":{"role":"user",'
    '"content":[{"type":"tool_result","tool_use_id":"c1","content":"- [ ] **S001**"}]}}',
    '{"type":"assistant","uuid":"m2","session_id":"q-1","parent_tool_use_id":null,"message":{"id":"m2",'
    '"type":"message","role":"assistant","model":"deepseek-chat","content":[{"type":"text",'
    '"text":"Done and verified.\\nSTEP_DONE S001"}],"stop_reason":null,"usage":{"input_tokens":500,'
    '"output_tokens":280,"cache_read_input_tokens":200,"total_tokens":780}}}',
    '{"type":"result","subtype":"success","uuid":"r1","session_id":"q-1","is_error":false,"duration_ms":5100,'
    '"duration_api_ms":4000,"num_turns":2,"result":"Done and verified.\\nSTEP_DONE S001","usage":{"input_tokens":1200,'
    '"output_tokens":300,"cache_read_input_tokens":200,"total_tokens":1500},"permission_denials":[]}',
]) + "\n"
QWEN_ERR = "\n".join([
    '{"type":"system","subtype":"init","uuid":"q-2","session_id":"q-2","model":"qwen3-coder-plus"}',
    '{"type":"result","subtype":"error_during_execution","uuid":"r2","session_id":"q-2","is_error":true,'
    '"duration_ms":900,"duration_api_ms":0,"num_turns":0,"usage":{"input_tokens":0,"output_tokens":0},'
    '"permission_denials":[],"error":{"message":"[API Error: 429 Rate limit exceeded. Please try again in 30s.]"}}',
]) + "\n"
QWEN_CUT = "\n".join([
    '{"type":"system","subtype":"init","uuid":"q-3","session_id":"q-3","model":"qwen3-coder-plus"}',
    '{"type":"assistant","uuid":"m1","session_id":"q-3","message":{"model":"qwen3-coder-plus","content":'
    '[{"type":"text","text":"Working on it"}]}}',
]) + "\n"
DS = {"type": "qwen", "provider": "deepseek", "base_url": "https://api.deepseek.com", "key_env": "DS_TEST_KEY"}
LOCAL = {"type": "qwen", "provider": "local", "base_url": "http://localhost:11434/v1"}


def req(**kw):
    d = dict(prompt_file="/w/loopster/.state/prompt.md", model="qwen3-coder-plus", effort="", workdir="/w", out="/w/o")
    d.update(kw)
    return base.LaunchRequest(**d)


class Launch(unittest.TestCase):
    def test_plain_qwen(self):
        ln = qwen.Qwen().launch(req(env={"LOOPSTER_STEP_ID": "S1"}))
        self.assertEqual(ln.argv, ["qwen", "-o", "stream-json", "--approval-mode", "yolo", "-m", "qwen3-coder-plus",
                                   "-p", qwen.PROMPT_ARG])
        self.assertEqual((ln.env, ln.stdin, ln.cwd), ({"LOOPSTER_STEP_ID": "S1"}, "/w/loopster/.state/prompt.md", "/w"))

    def test_openai_compatible(self):
        ln = qwen.Qwen(DS).launch(req(model="deepseek-chat", wrap=["srt"], bin=["/opt/qwen"], extra_args=["--x"]))
        self.assertEqual(ln.argv, ["srt", "/opt/qwen", "-o", "stream-json", "--approval-mode", "yolo", "--auth-type",
                                   "openai", "-m", "deepseek-chat", "--x", "-p", qwen.PROMPT_ARG])
        self.assertEqual(ln.env, {"OPENAI_BASE_URL": "https://api.deepseek.com", "OPENAI_MODEL": "deepseek-chat"})
        self.assertNotIn("OPENAI_API_KEY", json.dumps(ln.to_dict()))

    def test_base_url_rules(self):
        ok = ("https://api.deepseek.com", "https://openrouter.ai/api/v1", "http://localhost:11434/v1",
              "http://127.0.0.1:1234/v1", "http://[::1]:8080/v1", "")
        for u in ok:
            self.assertEqual(qwen.check_base_url(u), u)
        bad = ("http://example.com/v1", "http://192.0.2.5:11434/v1", "ftp://localhost/v1", "https://",
               "https://user:pw@api.example.com", "https://api.deepseek.com/ v1", "api.deepseek.com",
               "http://localhost:99999/v1")
        for u in bad:
            with self.assertRaises(ValueError, msg=u):
                qwen.check_base_url(u)

    def test_section_errors(self):
        for sec in ({"base_url": "http://example.com/v1"}, {"key_env": "sk-live-1234"}, {"key_env": "lower"},
                    {"provider": "Deep Seek"}):
            with self.assertRaises(ValueError, msg=sec):
                qwen.Qwen(sec)
        with self.assertRaises(agents.AgentError):
            agents.get("bad", {"bad": {"type": "qwen", "base_url": "http://example.com"}})

    def test_placeholder(self):
        self.assertEqual(qwen.Qwen(LOCAL).placeholder_key, qwen.LOCAL_KEY)
        self.assertEqual(qwen.Qwen(DS).placeholder_key, "")
        self.assertEqual(qwen.Qwen({"base_url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"})
                         .placeholder_key, "")


class Parse(unittest.TestCase):
    def test_ok(self):
        r = qwen.Qwen().parse(QWEN_OK)
        self.assertTrue(r.structured)
        self.assertFalse(r.is_error)
        self.assertEqual((r.session_id, r.turns, r.cost_source), ("q-1", 2, "none"))
        self.assertEqual(r.tokens, {"input": 1000, "output": 300, "cache_read": 200, "cache_write": 0,
                                    "reasoning": 0, "total": 1500})
        self.assertEqual(r.per_model, {"deepseek-chat": r.tokens})
        self.assertEqual(r.text.count("STEP_DONE S001"), 1)
        info = r.info("deepseek")
        self.assertEqual((info["agent"], info["tokens_total"], info["json"]), ("deepseek", "1500", "1"))

    def test_error_and_limit(self):
        a = qwen.Qwen()
        r = a.parse_rc(QWEN_ERR, 1)
        self.assertTrue(r.structured and r.is_error)
        self.assertIn("429 Rate limit exceeded", r.text)
        hit, secs = a.limit(r.text, 1)
        self.assertTrue(hit)
        self.assertGreaterEqual(secs, 30)            # "try again in 30s" plus the shared rule's margin
        self.assertEqual(a.limit("STEP_DONE S001\n", 0), (False, None))

    def test_cut_and_plain(self):
        r = qwen.Qwen().parse(QWEN_CUT)
        self.assertTrue(r.structured and r.is_error)
        self.assertIn("Working on it", r.text)
        r = qwen.Qwen().parse("plain text\nSTEP_DONE S001\n")
        self.assertFalse(r.structured)
        self.assertIn("STEP_DONE S001", r.text)

    def test_env_fault(self):
        a = qwen.Qwen()
        self.assertEqual((a.env_fault("", 127), a.env_fault("", 42), a.env_fault("", 53), a.env_fault("", 1)),
                         ("agent", "agent", None, None))


class Registry(unittest.TestCase):
    CONF = {"deepseek": dict(DS), "localai": dict(LOCAL)}

    def test_parse_conf_and_rungs(self):
        conf = agents.parse_conf("[deepseek]\ntype = qwen\nprovider = deepseek\nbase_url = https://api.deepseek.com"
                                 "\nkey_env = DS_TEST_KEY   # the NAME\n[qwen]\ncommand = npx qwen\n")
        self.assertEqual((conf["deepseek"]["type"], conf["deepseek"]["key_env"], conf["qwen"]["type"]),
                         ("qwen", "DS_TEST_KEY", "qwen"))
        self.assertEqual(agents.parse_rung("deepseek:deepseek-chat", conf), ("deepseek", "deepseek-chat", ""))
        self.assertEqual(agents.parse_rung("qwen:qwen3-coder-plus", {}), ("qwen", "qwen3-coder-plus", ""))
        self.assertEqual(agents.parse_rung("openrouter:qwen/qwen3-coder", {"openrouter": {"type": "qwen"}}),
                         ("openrouter", "qwen/qwen3-coder", ""))
        a = agents.get("qwen", conf)
        self.assertEqual((a.name, a.default_bin), ("qwen", ("npx", "qwen")))
        self.assertEqual(agents.get("deepseek", conf).kind, "qwen")

    def test_providers(self):
        self.assertEqual(attempts.identity("deepseek:deepseek-chat", self.CONF),
                         {"agent": "deepseek", "provider": "deepseek", "model": "deepseek-chat", "effort": None})
        self.assertEqual(attempts.provider_of("localai", self.CONF), "local")
        self.assertEqual(attempts.provider_of("qwen", {}), "qwen")


class KeyCopy(unittest.TestCase):
    CONF = Registry.CONF

    def test_section_key_env(self):
        env = {"DS_TEST_KEY": SENTINEL}
        r = accounts.launch_env("deepseek", "", accounts=[], env=env, agent_conf=self.CONF)
        self.assertEqual(r, {"account": "default", "env": {}, "env_from": {"OPENAI_API_KEY": "DS_TEST_KEY"}})
        with self.assertRaisesRegex(accounts.AccountsError, "DS_TEST_KEY is not set"):
            accounts.launch_env("deepseek", "", accounts=[], env={}, agent_conf=self.CONF)
        r = accounts.launch_env("localai", "", accounts=[], env={}, agent_conf=self.CONF)
        self.assertEqual(r["env"], {"OPENAI_API_KEY": qwen.LOCAL_KEY})
        self.assertEqual(accounts.launch_env("codex", "", accounts=[], env={}, agent_conf=self.CONF)["env_from"], {})

    def test_account_key_wins(self):
        accs, errs = accounts.parse("[ds-b]\nagent = deepseek\nkey_env = DS_KEY_B\n", env={}, agent_conf=self.CONF)
        self.assertEqual(errs, [])
        r = accounts.launch_env("deepseek", "deepseek=ds-b", accounts=accs, env={"DS_KEY_B": "x"},
                                agent_conf=self.CONF)
        self.assertEqual((r["account"], r["env_from"]), ("ds-b", {"OPENAI_API_KEY": "DS_KEY_B"}))

    def test_cli_names_only(self):
        with tempfile.TemporaryDirectory() as home:
            Path(home, "agents.conf").write_text("[deepseek]\ntype = qwen\nprovider = deepseek\n"
                                                 "base_url = https://api.deepseek.com\nkey_env = DS_TEST_KEY\n")
            env = dict(os.environ, LOOPSTER_HOME=home, DS_TEST_KEY=SENTINEL)
            env.pop("LOOPSTER_ACCOUNTS", None)
            p = subprocess.run([sys.executable, "-B", str(KIT / "engine" / "accounts.py"), "launch-env", "--agent",
                                "deepseek", "--choice", ""], capture_output=True, text=True, env=env)
            self.assertEqual((p.returncode, p.stdout), (0, "account=default\nenv_from OPENAI_API_KEY DS_TEST_KEY\n"))
            self.assertNotIn(SENTINEL, p.stdout + p.stderr)


class Doctor(unittest.TestCase):
    def run_doctor(self, conf_text, environ):
        import doctor
        with tempfile.TemporaryDirectory() as home:
            Path(home, "agents.conf").write_text(conf_text)
            env = doctor.Env(os_name="linux", environ=dict(environ, LOOPSTER_HOME=home, LOOPSTER_CONFIG="/dev/null"))
            env.run = lambda argv, timeout=20, env=None: (0, json.dumps({"installed": True, "version": "0.29.6"}))
            d = doctor.Doctor(env)
            d.check_agents()
            return {r["check"]: (r["status"], r["detail"]) for r in d.results}

    def test_sections(self):
        text = ("[deepseek]\ntype = qwen\nprovider = deepseek\nbase_url = https://api.deepseek.com\n"
                "key_env = DS_TEST_KEY\n[bad]\ntype = custom\ncommand = x {prompt_file}\n")
        got = self.run_doctor(text, {"DS_TEST_KEY": SENTINEL})
        self.assertEqual(got["agent deepseek base_url"], ("ok", "https://api.deepseek.com"))
        self.assertEqual(got["agent deepseek key"], ("ok", "DS_TEST_KEY set"))
        self.assertEqual(got["agent deepseek"], ("ok", "0.29.6"))
        self.assertNotIn(SENTINEL, json.dumps(got))
        got = self.run_doctor(text, {})
        self.assertEqual(got["agent deepseek key"], ("warn", "DS_TEST_KEY not set"))
        got = self.run_doctor("[far]\ntype = qwen\nbase_url = http://example.com/v1\n", {})
        import doctor
        self.assertEqual(got["agent far base_url"][0], doctor.FAIL)


class Presets(unittest.TestCase):
    def test_example_presets(self):
        conf = agents.parse_conf((KIT / "agents.conf.example").read_text(encoding="utf-8"))
        want = {"deepseek": ("deepseek", "https://api.deepseek.com", "DEEPSEEK_API_KEY"),
                "dashscope": ("qwen", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "DASHSCOPE_API_KEY"),
                "openrouter": ("openrouter", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
                "localai": ("local", "http://localhost:11434/v1", "")}
        for name, (prov, url, key) in want.items():
            sec = conf[name]
            self.assertEqual((sec["type"], sec.get("provider"), sec.get("base_url"), sec.get("key_env", "")),
                             ("qwen", prov, url, key), name)
            a = agents.get(name, conf)
            self.assertEqual((a.kind, attempts.provider_of(name, conf)), ("qwen", prov))


@unittest.skipIf(os.name == "nt", "the fake qwen is a POSIX script; kit/win/selftest.ps1 runs the Windows one")
class FakeQwen(unittest.TestCase):
    def test_cli_launch_run_parse(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            fake = d / "qwen"
            fake.write_text("#!/bin/sh\n"
                            "[ \"$1\" = --version ] && { echo 0.29.6; exit 0; }\n"
                            "echo \"$*\" >\"$FAKE_ARGS\"\n"
                            "echo \"url=$OPENAI_BASE_URL model=$OPENAI_MODEL\" >>\"$FAKE_ARGS\"\n"
                            "grep -q PROMPT-TEXT - && cat \"$FAKE_OUT\"\n")
            fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
            (d / "agents.conf").write_text(f"[deepseek]\ntype = qwen\nprovider = deepseek\ncommand = {fake}\n"
                                           "base_url = https://api.deepseek.com\nkey_env = DS_TEST_KEY\n")
            (d / "prompt.md").write_text("PROMPT-TEXT\n")
            (d / "out.raw").write_text("")
            Path(d / "fixture").write_text(QWEN_OK)
            env = dict(os.environ, LOOPSTER_HOME=str(d), FAKE_ARGS=str(d / "args"), FAKE_OUT=str(d / "fixture"))
            p = subprocess.run([sys.executable, "-B", str(CLI), "launch", "--agent", "deepseek", "--model",
                                "deepseek-chat", "--prompt-file", str(d / "prompt.md"), "--workdir", str(d), "--json"],
                               capture_output=True, text=True, env=env)
            self.assertEqual(p.returncode, 0, p.stderr)
            ln = json.loads(p.stdout)
            with open(ln["stdin"], "rb") as fin, open(d / "out.raw", "wb") as fout:
                rc = subprocess.run(ln["argv"], stdin=fin, stdout=fout, cwd=ln["cwd"], env=dict(env, **ln["env"])).returncode
            self.assertEqual(rc, 0)
            self.assertEqual((d / "args").read_text().splitlines(),
                             [f"-o stream-json --approval-mode yolo --auth-type openai -m deepseek-chat -p {qwen.PROMPT_ARG}",
                              "url=https://api.deepseek.com model=deepseek-chat"])
            p = subprocess.run([sys.executable, "-B", str(CLI), "parse", "--agent", "deepseek", "--raw",
                                str(d / "out.raw"), "--txt", str(d / "out.txt"), "--info", str(d / "out.info"),
                                "--rc", "0"], capture_output=True, text=True, env=env)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("STEP_DONE S001", (d / "out.txt").read_text())
            info = (d / "out.info").read_text()
            self.assertIn("agent=deepseek", info)
            self.assertIn("tokens_total=1500", info)
            p = subprocess.run([sys.executable, "-B", str(CLI), "check", "--agent", "deepseek", "--json"],
                               capture_output=True, text=True, env=env)
            self.assertEqual((p.returncode, json.loads(p.stdout)["version"]), (0, "0.29.6"))


class LaunchNotes(unittest.TestCase):
    """S016b: cli.py launch carries the adapter's Launch.effort and Launch.notes (JSON), and --notes-file
    writes them for the bash runner (--nul keeps its field layout)."""
    def launch(self, d, agent, model, effort, *extra, env=None):
        (d / "prompt.md").write_text("PROMPT-TEXT\n")
        e = dict(os.environ, LOOPSTER_HOME=str(d))
        for k in ("GEMINI_CLI_SYSTEM_SETTINGS_PATH", "QWEN_CODE_SYSTEM_SETTINGS_PATH"):
            e.pop(k, None)
        e.update(env or {})
        return subprocess.run([sys.executable, "-B", str(CLI), "launch", "--agent", agent, "--model", model,
                               "--effort", effort, "--prompt-file", str(d / "prompt.md"), "--workdir", str(d),
                               "--settings-dir", str(d / "set"), *extra], capture_output=True, env=e)

    def test_json_effort_and_notes(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            p = self.launch(d, "gemini", "pro", "xhigh", "--json")
            self.assertEqual(p.returncode, 0, p.stderr)
            ln = json.loads(p.stdout)
            if any(os.path.exists(x) for x in agents.get("gemini").system_settings_paths):
                self.skipTest("this machine has a Gemini system settings file")
            self.assertEqual(ln["effort"], "high")
            self.assertEqual(ln["notes"], ["effort: gemini:pro has no xhigh; using high"])
            p = self.launch(d, "qwen", "qwen3-coder-plus", "high", "--json")
            self.assertEqual(json.loads(p.stdout)["notes"], [])

    def test_system_settings_note(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            p = self.launch(d, "qwen", "qwen3-coder-plus", "high", "--json",
                            env={"QWEN_CODE_SYSTEM_SETTINGS_PATH": str(d / "sys.json")})
            ln = json.loads(p.stdout)
            self.assertIsNone(ln["effort"])
            self.assertEqual(ln["notes"], ["effort: qwen:qwen3-coder-plus not applied (a system settings file exists)"])

    def test_nul_notes_file(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            p = self.launch(d, "gemini", "pro", "xhigh", "--nul", f"--notes-file={d / 'notes'}")
            self.assertEqual(p.returncode, 0, p.stderr)
            fields = p.stdout.split(b"\0")
            self.assertEqual(fields[-1], b"")
            self.assertIn(b"gemini", fields[3 + int(fields[2])])        # stdin, cwd, env count, env…, argv…
            if any(os.path.exists(x) for x in agents.get("gemini").system_settings_paths):
                self.skipTest("this machine has a Gemini system settings file")
            self.assertEqual((d / "notes").read_text(), "effort: gemini:pro has no xhigh; using high\n")
            p = self.launch(d, "qwen", "qwen3-coder-plus", "high", "--nul", f"--notes-file={d / 'n2'}")
            self.assertEqual((d / "n2").read_text(), "")


if __name__ == "__main__":
    unittest.main()
