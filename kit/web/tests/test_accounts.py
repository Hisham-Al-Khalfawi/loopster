"""Accounts (FEATURES § 12.1) and plan usage per account (§ 12.4): accounts.conf parsing and validation,
env_for / label_for, the file-mode refusal, the `accounts` CLI with a fake `claude`, and the four status-line
cases."""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "engine"))
sys.path.insert(0, str(KIT))
import accounts  # noqa: E402

FAKE_CLAUDE = """#!/usr/bin/env python3
import json, os, sys
cfg = os.environ.get("CLAUDE_CONFIG_DIR", "")
if sys.argv[1:] == ["--version"]:
    print("2.1.337 (Claude Code)")
elif sys.argv[1:] == ["agents", "--json"]:
    if cfg.endswith("broken"):
        sys.stderr.write("boom\\n"); sys.exit(3)
    print(json.dumps([{"cwd": "/x", "kind": "interactive", "startedAt": 1}]))
else:
    sys.exit(9)
"""


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="acc-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / "home"
        self.kit = self.home / ".claude" / "loop-kit"
        self.kit.mkdir(parents=True)
        for d in ("work", "play", "broken"):
            (self.home / (".claude-" + d)).mkdir()
        self.conf = self.kit / "accounts.conf"
        self.env = {"HOME": str(self.home), "PATH": os.environ.get("PATH", ""), "LOOPSTER_HOME": str(self.kit),
                    "LOOPSTER_CONFIG": str(self.tmp / "none.env"), "LOOPSTER_TZ": "+03:00"}

    def write(self, text, mode=0o600):
        self.conf.write_text(text)
        os.chmod(self.conf, mode)

    def read(self):
        return accounts.read(self.conf, env=self.env)


class ParseTest(Base):
    def test_good_file(self):
        self.write("[default]\nconfig_dir = ~/.claude\n\n[work]\nconfig_dir = ~/.claude-work  # mine\n"
                   "note = Team plan\n")
        r = self.read()
        self.assertEqual(r["errors"], [])
        self.assertEqual([a["label"] for a in r["accounts"]], ["default", "work"])
        self.assertTrue(r["accounts"][0]["default"])
        self.assertFalse(r["accounts"][1]["default"])
        self.assertEqual(r["accounts"][1]["config_dir"], str(self.home / ".claude-work"))
        self.assertEqual(r["accounts"][1]["note"], "Team plan")

    def test_bad_entries_skipped_with_line_numbers(self):
        self.write("[default]\nconfig_dir = ~/.claude\n"
                   "[Bad]\nconfig_dir = ~/.claude-work\n"          # 3: label
                   "[rel]\nconfig_dir = relative/dir\n"            # 6: not absolute
                   "[dots]\nconfig_dir = ~/../x\n"                 # 8: ..
                   "[quote]\nconfig_dir = ~/.claude-\"work\n"      # 10: forbidden character
                   "[nodir]\nconfig_dir = ~/.claude-none\n"        # 12: missing
                   "[keyx]\nconfig_dir = ~/.claude-play\ncolour = red\n"   # 15: unknown key
                   "[work]\nconfig_dir = ~/.claude-work\n"
                   "[same]\nconfig_dir = ~/.claude-work/\n"        # 19: same directory as work
                   "[longnote]\nconfig_dir = ~/.claude-play\nnote = " + "x" * 81 + "\n"   # 22
                   "[work]\nconfig_dir = ~/.claude-play\n")        # 23: twice
        r = self.read()
        self.assertEqual([a["label"] for a in r["accounts"]], ["default", "work"])
        lines = sorted(int(e.split("line ")[1].split(":")[0]) for e in r["errors"])
        self.assertEqual(lines, [3, 6, 8, 10, 12, 15, 19, 22, 23])

    def test_at_most_ten_besides_default(self):
        text = "".join("[a%d]\nconfig_dir = %s\n" % (i, self.home / ("d%d" % i)) for i in range(11))
        for i in range(11):
            (self.home / ("d%d" % i)).mkdir()
        self.write(text)
        r = self.read()
        self.assertEqual(len(r["accounts"]), 11)          # default + 10
        self.assertEqual(len(r["errors"]), 1)
        self.assertIn("at most 10", r["errors"][0])

    def test_no_file_gives_the_current_default(self):
        r = accounts.read(self.tmp / "missing.conf", env=self.env)
        self.assertFalse(r["exists"])
        self.assertEqual(r["accounts"], [{"label": "default", "agent": "claude", "provider": "claude",
                                          "config_dir": str(self.home / ".claude"), "key_env": "",
                                          "note": "", "default": True}])
        env = dict(self.env, CLAUDE_CONFIG_DIR=str(self.home / ".claude-work"))
        r = accounts.read(self.tmp / "missing.conf", env=env)
        self.assertEqual(r["accounts"][0]["config_dir"], str(self.home / ".claude-work"))

    @unittest.skipIf(os.name == "nt", "POSIX modes")
    def test_group_writable_file_refused(self):
        self.write("[work]\nconfig_dir = ~/.claude-work\n", mode=0o620)
        with self.assertRaises(accounts.AccountsError) as c:
            self.read()
        self.assertIn("chmod 600", str(c.exception))

    def test_windows_acl_check(self):
        def run(out):
            return lambda *a, **k: subprocess.CompletedProcess(a, 0, out, "")
        os.environ.setdefault("USERNAME", "")
        user = "ME"
        ok = "C:\\k\\accounts.conf PC\\ME:(R,W)\n                    NT AUTHORITY\\SYSTEM:(F)\n\nSuccessfully processed 1 files"
        bad = ok.replace("NT AUTHORITY\\SYSTEM:(F)", "BUILTIN\\Users:(M)")
        self.assertTrue(accounts.acl_ok("C:\\k\\accounts.conf", user=user, run=run(ok)))
        self.assertFalse(accounts.acl_ok("C:\\k\\accounts.conf", user=user, run=run(bad)))

    def test_env_for_and_label_for(self):
        self.write("[default]\nconfig_dir = ~/.claude\n[work]\nconfig_dir = ~/.claude-work\n")
        accs = self.read()["accounts"]
        e = accounts.env_for("work", accs, env=self.env)
        self.assertEqual(e["CLAUDE_CONFIG_DIR"], str(self.home / ".claude-work"))
        self.assertEqual(accounts.env_for("default", accs, env=self.env), self.env)
        with self.assertRaises(accounts.AccountsError):
            accounts.env_for("nobody", accs, env=self.env)
        self.assertEqual(accounts.label_for(None, accs), "default")
        self.assertEqual(accounts.label_for("", accs), "default")
        self.assertEqual(accounts.label_for(str(self.home / ".claude"), accs), "default")
        self.assertEqual(accounts.label_for(str(self.home / ".claude-work") + "/", accs), "work")
        self.assertIsNone(accounts.label_for(str(self.home / ".claude-play"), accs))


class CliTest(Base):
    def cli(self, *args, env=None):
        return subprocess.run([sys.executable, "-B", str(KIT / "engine" / "accounts.py")] + list(args),
                              capture_output=True, text=True, env=env or self.env, stdin=subprocess.DEVNULL)

    def test_help(self):
        r = self.cli("--help")
        self.assertEqual(r.returncode, 0)
        for word in ("list", "add", "remove", "test"):
            self.assertIn(word, r.stdout)

    def test_add_list_remove(self):
        r = self.cli("add", "work", "~/.claude-work", "--note", "Team plan")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("statusline.py", r.stdout)          # prints the statusLine entry to add
        self.assertIn("settings.json", r.stdout)
        text = self.conf.read_text()
        self.assertTrue(text.index("[default]") < text.index("[work]"))
        self.assertIn("config_dir = ~/.claude\n", text)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.conf.stat().st_mode), 0o600)
        self.assertNotEqual(self.cli("add", "work", "~/.claude-play").returncode, 0)        # label taken
        self.assertNotEqual(self.cli("add", "play", "~/.claude-work").returncode, 0)        # same directory
        self.assertNotEqual(self.cli("add", "Bad", "~/.claude-play").returncode, 0)
        self.assertNotEqual(self.cli("add", "play", "~/.claude-none").returncode, 0)
        self.assertEqual(self.cli("add", "play", str(self.home / ".claude-play")).returncode, 0)
        usage = self.kit / "plan-usage"
        usage.mkdir()
        (usage / "work.json").write_text(json.dumps({"five_hour": {"used_percentage": 40,
                                                                   "resets_at": int(time.time()) + 3600},
                                                     "updated": int(time.time()), "account": "work"}))
        r = self.cli("list", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual([a["label"] for a in data["accounts"]], ["default", "work", "play"])
        work = data["accounts"][1]
        self.assertEqual(work["config_dir"], "~/.claude-work")
        self.assertEqual(work["plan_usage"]["five_hour"]["used_percentage"], 40)
        self.assertIsNone(data["accounts"][2]["plan_usage"])
        r = self.cli("list")
        self.assertIn("work", r.stdout)
        self.assertIn("40%", r.stdout)
        self.assertIn("not available", r.stdout)
        self.assertNotEqual(self.cli("remove", "default").returncode, 0)
        r = self.cli("remove", "work")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("[work]", self.conf.read_text())
        self.assertIn("[play]", self.conf.read_text())
        self.assertFalse((usage / "work.json").exists())
        self.assertTrue((self.home / ".claude-work").is_dir())     # never touches the directory
        self.assertNotEqual(self.cli("remove", "work").returncode, 0)

    def test_test_with_fake_claude(self):
        fake = self.tmp / "bin" / "claude"
        fake.parent.mkdir()
        fake.write_text(FAKE_CLAUDE)
        fake.chmod(0o755)
        env = dict(self.env, PATH=str(fake.parent) + os.pathsep + self.env["PATH"])
        self.assertEqual(self.cli("add", "work", "~/.claude-work", env=env).returncode, 0)
        self.assertEqual(self.cli("add", "broken", "~/.claude-broken", env=env).returncode, 0)
        (self.home / ".claude-work" / "settings.json").write_text(json.dumps(
            {"statusLine": {"type": "command", "command": "python3 ~/.claude/loop-kit/statusline.py"}}))
        r = self.cli("test", "work", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("2.1.337", r.stdout)
        self.assertIn("1 session", r.stdout)
        self.assertIn("status line: yes", r.stdout)
        self.assertIn("hooks: no", r.stdout)
        r = self.cli("test", env=env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("exit 3: boom", r.stdout)
        self.assertNotEqual(self.cli("test", "nobody", env=env).returncode, 0)


class StatuslineTest(Base):
    DATA = {"rate_limits": {"five_hour": {"used_percentage": 12, "resets_at": 2000000000},
                            "seven_day": {"used_percentage": 30, "resets_at": 2000000000}},
            "model": {"display_name": "M"}}

    def run_sl(self, config_dir=None):
        env = dict(self.env, LOOPSTER_PLAN_USAGE=str(self.tmp / "pu" / "plan-usage.json"))
        if config_dir is not None:
            env["CLAUDE_CONFIG_DIR"] = config_dir
        r = subprocess.run([sys.executable, "-B", str(KIT / "statusline.py")], input=json.dumps(self.DATA),
                           capture_output=True, text=True, env=env)
        self.assertTrue(r.stdout.startswith("M · 5h 12%"), r.stdout + r.stderr)
        legacy = self.tmp / "pu" / "plan-usage.json"
        per = self.kit / "plan-usage"
        return legacy, per

    def files(self, per):
        return sorted(p.name for p in per.glob("*.json")) if per.is_dir() else []

    def test_no_accounts_conf_is_40_behaviour(self):
        legacy, per = self.run_sl(str(self.home / ".claude-work"))
        self.assertEqual(json.loads(legacy.read_text())["five_hour"]["used_percentage"], 12)
        self.assertEqual(self.files(per), [])

    def test_default_account_writes_both(self):
        self.write("[default]\nconfig_dir = ~/.claude\n[work]\nconfig_dir = ~/.claude-work\n")
        legacy, per = self.run_sl()
        self.assertTrue(legacy.is_file())
        self.assertEqual(self.files(per), ["default.json"])
        rec = json.loads((per / "default.json").read_text())
        self.assertEqual(rec["account"], "default")
        self.assertEqual(rec["seven_day"]["used_percentage"], 30)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(per.stat().st_mode), 0o700)

    def test_listed_account_writes_only_its_file(self):
        self.write("[default]\nconfig_dir = ~/.claude\n[work]\nconfig_dir = ~/.claude-work\n")
        legacy, per = self.run_sl(str(self.home / ".claude-work"))
        self.assertFalse(legacy.exists())
        self.assertEqual(self.files(per), ["work.json"])
        self.assertEqual(json.loads((per / "work.json").read_text())["account"], "work")

    def test_unlisted_directory_writes_nothing(self):
        self.write("[default]\nconfig_dir = ~/.claude\n[work]\nconfig_dir = ~/.claude-work\n")
        legacy, per = self.run_sl(str(self.home / ".claude-play"))
        self.assertFalse(legacy.exists())
        self.assertEqual(self.files(per), [])


SENTINEL = "sk-SENTINEL-4f1d9e-never-printed"


class AgentAccountsTest(Base):
    """FEATURES § 20.3: accounts of every agent — `agent =`, `key_env =` (a NAME), launch_env, the grouped list."""

    def setUp(self):
        super().setUp()
        (self.kit / "agents.conf").write_text("[deepseek]\ntype = custom\ncommand = ds {prompt_file}\n")
        (self.home / ".codex-team").mkdir()
        (self.home / ".gem-b").mkdir()
        old = os.environ.get("LOOPSTER_HOME")
        os.environ["LOOPSTER_HOME"] = str(self.kit)      # agents.conf is read through the agents registry
        self.addCleanup(lambda: os.environ.__setitem__("LOOPSTER_HOME", old) if old is not None
                        else os.environ.pop("LOOPSTER_HOME", None))
        self.write("[default]\nconfig_dir = ~/.claude\n[work]\nconfig_dir = ~/.claude-work\n"
                   "[codex-team]\nagent = codex\nconfig_dir = ~/.codex-team\n"
                   "[gem-key]\nagent = gemini\nkey_env = GEMINI_KEY_B\nnote = second key\n")

    def test_agent_and_key_env_parse(self):
        r = self.read()
        self.assertEqual(r["errors"], [])
        by = {a["label"]: a for a in r["accounts"]}
        self.assertEqual(by["work"]["agent"], "claude")
        self.assertEqual(by["codex-team"]["provider"], "openai")
        self.assertEqual(by["gem-key"]["provider"], "google")
        self.assertIsNone(by["gem-key"]["config_dir"])
        self.assertEqual(by["gem-key"]["key_env"], "GEMINI_KEY_B")

    def test_bad_agent_entries_refused(self):
        self.write("[default]\nconfig_dir = ~/.claude\n"
                   "[a1]\nagent = nosuch\nkey_env = X_KEY\n"          # 3: unknown agent
                   "[a2]\nagent = gemini\nkey_env = lower_case\n"     # 6: not a NAME
                   "[a3]\nagent = codex\n"                             # 8: neither dir nor key
                   "[a4]\nagent = deepseek\nconfig_dir = ~/.gem-b\n"  # 10: custom: no folder variable
                   "[a5]\nagent = deepseek\nkey_env = DS_KEY\n")      # 12: custom: no key variable
        r = self.read()
        self.assertEqual([a["label"] for a in r["accounts"]], ["default"])
        text = "\n".join(r["errors"])
        for want in ("line 4: agent 'nosuch'", "line 8: key_env must be a variable NAME", "line 9: an account of codex",
                     "line 13: agent deepseek has no folder variable", "line 16: agent deepseek takes no API key"):
            self.assertIn(want, text)

    def test_launch_env_default_is_todays_environment(self):
        for agent in ("claude", "codex", "gemini"):
            self.assertEqual(accounts.launch_env(agent, "", env=self.env),
                             {"account": "default", "env": {}, "env_from": {}})
        self.assertEqual(accounts.launch_env("codex", "claude=work", env=self.env)["account"], "default")

    def test_launch_env_folder_and_key_names_only(self):
        accs = self.read()["accounts"]
        r = accounts.launch_env("claude", "claude=work codex=codex-team", accs, env=self.env)
        self.assertEqual(r, {"account": "work", "env": {"CLAUDE_CONFIG_DIR": str(self.home / ".claude-work")},
                             "env_from": {}})
        r = accounts.launch_env("codex", "claude=work codex=codex-team", accs, env=self.env)
        self.assertEqual(r["env"], {"CODEX_HOME": str(self.home / ".codex-team")})
        env = dict(self.env, GEMINI_KEY_B=SENTINEL)
        r = accounts.launch_env("gemini", "gemini=gem-key", accs, env=env)
        self.assertEqual(r, {"account": "gem-key", "env": {}, "env_from": {"GEMINI_API_KEY": "GEMINI_KEY_B"}})
        self.assertNotIn(SENTINEL, json.dumps(r))

    def test_launch_env_fails_closed(self):
        accs = self.read()["accounts"]
        with self.assertRaisesRegex(accounts.AccountsError, "account gone not in accounts.conf"):
            accounts.launch_env("claude", "claude=gone", accs, env=self.env)
        with self.assertRaisesRegex(accounts.AccountsError, "belongs to agent codex"):
            accounts.launch_env("claude", "claude=codex-team", accs, env=self.env)
        with self.assertRaisesRegex(accounts.AccountsError, "GEMINI_KEY_B is not set"):
            accounts.launch_env("gemini", "gemini=gem-key", accs, env=self.env)
        with self.assertRaises(accounts.AccountsError):
            accounts.parse_choice("claude=work claude=play")
        accounts.check_choice("claude=work codex=codex-team", accs)
        with self.assertRaisesRegex(accounts.AccountsError, "belongs to agent claude"):
            accounts.check_choice("codex=work", accs)

    def test_sessions_stay_claude_only(self):
        accs = self.read()["accounts"]
        self.assertEqual([a["label"] for a in accounts.claude_accounts(accs)], ["default", "work"])
        self.assertEqual(accounts.label_for(str(self.home / ".codex-team"), accs), None)

    def cli(self, *args, env=None):
        e = dict(env or self.env)
        return subprocess.run([sys.executable, "-B", str(KIT / "engine" / "accounts.py")] + list(args),
                              capture_output=True, text=True, env=e, stdin=subprocess.DEVNULL)

    def test_list_groups_by_provider_and_never_prints_a_key(self):
        env = dict(self.env, GEMINI_KEY_B=SENTINEL)
        r = self.cli("list", env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout
        self.assertNotIn(SENTINEL, out + r.stderr)
        self.assertLess(out.index("Anthropic"), out.index("OpenAI"))
        self.assertLess(out.index("OpenAI"), out.index("Google"))
        self.assertIn("gem-key  [gemini]  key in $GEMINI_KEY_B", out)
        self.assertIn("plan usage: n/a", out)
        self.assertIn("set up", out)
        j = json.loads(self.cli("list", "--json", env=env).stdout)
        gk = [a for a in j["accounts"] if a["label"] == "gem-key"][0]
        self.assertEqual((gk["provider"], gk["agent"], gk["key_env"], gk["plan_usage"], gk["set_up"]),
                         ("google", "gemini", "GEMINI_KEY_B", None, True))

    def test_launch_env_cli(self):
        env = dict(self.env, GEMINI_KEY_B=SENTINEL)
        r = self.cli("launch-env", "--agent", "gemini", "--choice", "gemini=gem-key", env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), ["account=gem-key", "env_from GEMINI_API_KEY GEMINI_KEY_B"])
        r = self.cli("launch-env", "--agent", "claude", "--choice", "claude=gone", env=env)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.strip(), "error=account gone not in accounts.conf")

    def test_add_with_agent_and_key_env(self):
        r = self.cli("add", "ds2", "--agent", "gemini", "--key-env", "GEMINI_KEY_C", "--note", "third")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("[ds2]\nagent = gemini\nkey_env = GEMINI_KEY_C\nnote = third\n", self.conf.read_text())
        r = self.cli("add", "ds3", "--agent", "gemini", "--key-env", "sk-live-1234")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("variable NAME", r.stderr)
        r = self.cli("add", "ds4", "--agent", "gemini")
        self.assertNotEqual(r.returncode, 0)


class LoopAccountsSettingTest(Base):
    """FEATURES § 20.3: LOOPSTER_ACCOUNTS in the controls catalogue; `set` refuses unknown labels and other agents'."""

    def test_syntax_and_existence(self):
        import controls
        self.assertEqual(controls.validate_value("LOOPSTER_ACCOUNTS", ""), "")
        self.assertEqual(controls.validate_value("LOOPSTER_ACCOUNTS", " claude=work  codex=team "), "claude=work codex=team")
        for bad in ("work", "claude=Work", "claude=a claude=b", "Claude=work"):
            with self.assertRaises(controls.ControlError):
                controls.validate_value("LOOPSTER_ACCOUNTS", bad)
        (self.home / ".codex-team").mkdir()
        self.write("[work]\nconfig_dir = %s\n[codex-team]\nagent = codex\nconfig_dir = %s\n"
                   % (self.home / ".claude-work", self.home / ".codex-team"))
        old = os.environ.get("LOOPSTER_HOME")
        os.environ["LOOPSTER_HOME"] = str(self.kit)
        self.addCleanup(lambda: os.environ.__setitem__("LOOPSTER_HOME", old) if old is not None
                        else os.environ.pop("LOOPSTER_HOME", None))
        controls._check_accounts_exist("claude=work codex=codex-team")
        with self.assertRaisesRegex(controls.ControlError, "no account 'gone'"):
            controls._check_accounts_exist("claude=gone")
        with self.assertRaisesRegex(controls.ControlError, "belongs to agent codex"):
            controls._check_accounts_exist("claude=codex-team")
        self.assertEqual(controls.CATALOGUE["LOOPSTER_ACCOUNTS"]["default"], "")


if __name__ == "__main__":
    unittest.main()
