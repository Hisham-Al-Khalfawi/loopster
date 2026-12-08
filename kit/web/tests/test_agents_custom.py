"""Custom command adapter kit/engine/agents/custom.py (FEATURES § 6.3 "Custom", § 6.9, S010): the template split,
placeholder values that stay one argv element, the value regex, stdin, output parsing by regex or JSON path,
limit/reset rules, check() with fake binaries and the cli.py contract for a custom agent. No real agent is run."""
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
import agents  # noqa: E402
from agents import base, custom  # noqa: E402

CLI = KIT / "engine" / "agents" / "cli.py"
LOCAL = """[local]
type    = custom
command = opencode run -m ollama/{model} --file {prompt_file} --auto "Follow the Loopster worker instructions in the attached file."
stdin   = none
output  = text
tokens  = regex:(?P<total>[0-9]+) tokens
limit   = regex:(?i)rate limit|quota exceeded|\\b429\\b
reset   = regex:(?i)try again in (?P<secs>[0-9]+)s
efforts = none
cost    = local
version = opencode --version
"""


def make(sec_text, name="local"):
    return agents.get(name, agents.parse_conf(sec_text))


def req(**kw):
    kw.setdefault("prompt_file", "/tmp/p.md")
    return base.LaunchRequest(**kw)


class Template(unittest.TestCase):
    def test_registry_builds_custom(self):
        a = make(LOCAL)
        self.assertIsInstance(a, custom.Custom)
        self.assertEqual((a.name, a.kind, a.efforts, a.can_resume), ("local", "custom", (), False))

    def test_argv_split_then_substituted(self):
        a = make(LOCAL)
        l = a.launch(req(model="qwen3-coder:30b", workdir="/w", out="/o", env={"LOOPSTER_STEP_ID": "S1"}))
        self.assertEqual(l.argv, ["opencode", "run", "-m", "ollama/qwen3-coder:30b", "--file", "/tmp/p.md", "--auto",
                                  "Follow the Loopster worker instructions in the attached file."])
        self.assertEqual((l.stdin, l.cwd, l.env), (None, "/w", {"LOOPSTER_STEP_ID": "S1"}))

    def test_hostile_paths_stay_one_element(self):
        a = make("[x]\ncommand = tool --in={prompt_file} {workdir} {out_file}\n", "x")
        for v in ("/a b/p.md", "/p;rm -rf x", "/$(touch y)", "/`id`", "--evil", "{model}"):
            l = a.launch(req(prompt_file=v, workdir=v, out=v, model="m"))
            self.assertEqual(l.argv, ["tool", "--in=" + v, v, v], v)

    def test_value_regex(self):
        a = make("[x]\ncommand = tool -m {model} -e {effort}\nefforts = low high\n", "x")
        self.assertEqual(a.launch(req(model="gpt-oss:20b", effort="high")).argv,
                         ["tool", "-m", "gpt-oss:20b", "-e", "high"])
        for bad in ("a b", "x;y", "$(x)", "`x`", "a" * 101, "--x\n", "--yolo", "-x"):
            with self.assertRaises(agents.AgentError, msg=bad):
                a.launch(req(model=bad))
        with self.assertRaises(agents.AgentError):
            a.launch(req(model="m", effort="h i"))

    def test_stdin_wrap_extra_and_unknown_placeholder(self):
        a = make("[x]\ncommand = tool {nope} {{model}}\nstdin = prompt\n", "x")
        l = a.launch(req(model="m", wrap=["sandbox", "--"], extra_args=["--x"]))
        self.assertEqual(l.argv, ["sandbox", "--", "tool", "{nope}", "{m}", "--x"])
        self.assertEqual(l.stdin, "/tmp/p.md")

    def test_bad_sections(self):
        for text in ("[x]\ntype = custom\n", "[x]\ncommand = t\nstdin = file\n", "[x]\ncommand = t\noutput = xml\n",
                     "[x]\ncommand = t\ntokens = regex:(\n", "[x]\ncommand = t\ntokens = sql:x\n",
                     "[x]\ncommand = 'unclosed\n", "[x]\ncommand = t\ncost = reported\n",
                     "[x]\ncommand = t\ntokens = jsonpath:usage\n"):
            with self.assertRaises(agents.AgentError, msg=text):
                make(text, "x")


class Parse(unittest.TestCase):
    def test_text_regex_tokens(self):
        a = make(LOCAL)
        r = a.parse("working\n> 120 tokens\ndone\n> 4521 tokens\nSTEP_DONE S010\n")
        self.assertIn("STEP_DONE S010", r.text)
        self.assertTrue(r.structured)
        self.assertEqual((r.tokens["total"], r.cost_source), (4521, "local"))
        info = r.info("local")
        self.assertEqual((info["json"], info["tokens_total"], info["agent"], info["cost_source"]),
                         ("1", "4521", "local", "local"))

    def test_text_without_tokens_is_unstructured(self):
        r = make(LOCAL).parse("STEP_DONE S010\n")
        self.assertFalse(r.structured)
        self.assertEqual(r.info("local")["json"], "0")
        self.assertEqual(make("[x]\ncommand = t\n", "x").parse("hi\n").cost_source, "none")

    def test_named_groups(self):
        a = make("[x]\ncommand = t\ntokens = regex:in=(?P<input>[0-9]+) out=(?P<output>[0-9]+)\n", "x")
        r = a.parse("in=10 out=5\n")
        self.assertEqual((r.tokens["input"], r.tokens["output"], r.tokens["total"]), (10, 5, 15))

    def test_jsonl_path_last_match(self):
        a = make("[x]\ncommand = t\noutput = jsonl\ntokens = jsonpath:$.part.tokens.total\n"
                 "text = jsonpath:$.part.text\nsession = jsonpath:$.sessionID\n", "x")
        raw = "\n".join([
            json.dumps({"type": "step_start", "sessionID": "ses_1"}),
            json.dumps({"type": "text", "part": {"text": "STEP_DONE S010"}}),
            "not json",
            json.dumps({"type": "step_finish", "part": {"tokens": {"total": 50}}}),
            json.dumps({"type": "step_finish", "part": {"tokens": {"total": 70}}}),
        ]) + "\n"
        r = a.parse(raw)
        self.assertTrue(r.structured)
        self.assertEqual((r.tokens["total"], r.session_id), (70, "ses_1"))
        self.assertEqual(r.text.splitlines(), ["STEP_DONE S010", "not json"])

    def test_json_path_keys_and_index(self):
        a = make("[x]\ncommand = t\noutput = json\n"
                 "tokens = jsonpath:input=$.usage.in output=$.usage['out'] total=$.runs[-1].t\n", "x")
        r = a.parse('{"usage": {"in": 3, "out": 4}, "runs": [{"t": 1}, {"t": 9}], "result": "STEP_DONE S1"}')
        self.assertEqual((r.tokens["input"], r.tokens["output"], r.tokens["total"]), (3, 4, 9))
        self.assertIn("STEP_DONE S1", r.text)            # without `text =`, the raw output is the text
        self.assertFalse(a.parse("garbage, not json\n").structured)

    def test_parse_rc_marks_error(self):
        a = make(LOCAL)
        self.assertTrue(a.parse_rc("9 tokens\n", 1).is_error)
        self.assertFalse(a.parse_rc("9 tokens\n", 0).is_error)


class LimitAndCheck(unittest.TestCase):
    def test_limit_and_reset(self):
        a = make(LOCAL)
        self.assertEqual(a.limit("x\nError: rate limit, try again in 90s\n"), (True, 90))
        self.assertEqual(a.limit("x\nquota exceeded\n")[0], True)
        self.assertEqual(a.limit("all fine\nSTEP_DONE S1\n"), (False, None))
        self.assertEqual(a.limit("rate limit\n" + "ok\n" * 6), (False, None))   # last 5 lines only
        d = make("[x]\ncommand = t\n", "x")                                        # default rules
        self.assertTrue(d.limit("HTTP 429 Too Many Requests\n")[0])
        self.assertEqual(d.limit("usage limit: try again in 2m\n"), (True, 180))

    def test_env_fault(self):
        a = make(LOCAL)
        self.assertEqual((a.env_fault("", 127), a.env_fault("", 1)), ("agent", None))

    def test_check_with_fake_binaries(self):
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, PATH=d)
            sec = "[x]\ncommand = fakeagent run {model}\nversion = fakeagent --version\n"
            a = make(sec, "x")
            self.assertFalse(a.check(which=lambda e: None)["installed"])
            p = Path(d, "fakeagent")
            p.write_text("#!/bin/sh\necho 'fakeagent 2.4.5'\n")
            p.chmod(p.stat().st_mode | stat.S_IEXEC)
            if os.name != "nt":
                r = a.check(which=lambda e: str(p) if e == "fakeagent" else None)
                self.assertEqual((r["installed"], r["version"], r["reason"]), (True, "fakeagent 2.4.5", ""))
            calls = []

            def run(argv, **kw):
                calls.append(argv)
                return subprocess.CompletedProcess(argv, 3, "", "boom")
            r = make("[x]\ncommand = fakeagent run\nversion = fakeagent version --short\n", "x").check(
                which=lambda e: "/bin/fakeagent", run=run)
            self.assertEqual(calls, [["/bin/fakeagent", "version", "--short"]])
            self.assertIn("exited 3", r["reason"])
            del env


class Example(unittest.TestCase):
    def test_shipped_example_parses(self):
        conf = agents.parse_conf((KIT / "agents.conf.example").read_text(encoding="utf-8"))
        self.assertEqual(agents.parse_rung("local:qwen3-coder:30b", conf), ("local", "qwen3-coder:30b", ""))
        self.assertEqual(agents.parse_rung("ollama-codex:gpt-oss:20b", conf), ("ollama-codex", "gpt-oss:20b", ""))
        l = agents.get("local", conf).launch(req(model="qwen3-coder:30b"))
        self.assertEqual(l.argv[:6], ["opencode", "run", "-m", "ollama/qwen3-coder:30b", "--file", "/tmp/p.md"])
        self.assertIn("--oss", agents.get("ollama-codex", conf).launch(req(model="gpt-oss:20b")).argv)


class Cli(unittest.TestCase):
    def run_cli(self, *args, home):
        env = dict(os.environ, LOOPSTER_HOME=home)
        p = subprocess.run([sys.executable, "-B", str(CLI), *args], capture_output=True, text=True, env=env)
        return p.returncode, (json.loads(p.stdout) if p.stdout.strip().startswith("{") else p.stdout)

    def test_launch_parse_limit(self):
        with tempfile.TemporaryDirectory() as home:
            Path(home, "agents.conf").write_text(LOCAL)
            rc, j = self.run_cli("rung", "local:qwen3-coder:30b", "--json", home=home)
            self.assertEqual((rc, j["model"]), (0, "qwen3-coder:30b"))
            rc, j = self.run_cli("launch", "--agent", "local", "--model", "qwen3-coder:30b", "--prompt-file",
                                 "/p/a b.md", "--workdir", home, "--json", home=home)
            self.assertEqual(rc, 0)
            self.assertEqual(j["argv"][:6], ["opencode", "run", "-m", "ollama/qwen3-coder:30b", "--file", "/p/a b.md"])
            rc, j = self.run_cli("launch", "--agent", "local", "--model", "$(x)", "--prompt-file", "p", "--json",
                                 home=home)
            self.assertEqual(rc, 2)
            self.assertIn("model", j["reason"])
            raw, txt, info = (os.path.join(home, n) for n in ("raw", "txt", "info"))
            Path(raw).write_text("did it\n812 tokens\nSTEP_DONE S010\n")
            rc, _ = self.run_cli("parse", "--agent", "local", "--raw", raw, "--txt", txt, "--info", info, "--json",
                                 home=home)
            self.assertEqual(rc, 0)
            kv = dict(l.split("=", 1) for l in Path(info).read_text().splitlines())
            self.assertEqual((kv["tokens_total"], kv["agent"], kv["cost_source"]), ("812", "local", "local"))
            self.assertIn("STEP_DONE S010", Path(txt).read_text())
            Path(txt).write_text("HTTP 429: try again in 30s\n")
            rc, j = self.run_cli("limit", "--agent", "local", "--txt", txt, "--json", home=home)
            self.assertEqual(j, {"hit": True, "reset_secs": 30})


if __name__ == "__main__":
    unittest.main()
