"""`loop-kit doctor` (kit/engine/doctor.py, FEATURES § 8.2) against a faked machine: tools, versions,
Claude Code sign-in without a model call, port, config, secrets files, platforms, autostart, exit code."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "engine"))
import doctor  # noqa: E402

VERSIONS = {"bash": "GNU bash, version 5.2.1", "git": "git version 2.43.0", "node": "v20.1.0",
            "claude": "2.1.400 (Claude Code)", "pwsh": "7.4.1"}


class FakeMachine:
    """which/run fakes: TOOLS present on PATH; RUN records every argv."""

    def __init__(self, tools=("bash", "git", "node", "tmux", "flock", "timeout", "claude"), auth=True,
                 auth_cmd=True, versions=None, auth_text=None):
        self.tools = set(tools)
        self.auth_text = auth_text
        self.auth, self.auth_cmd = auth, auth_cmd
        self.versions = dict(VERSIONS, **(versions or {}))
        self.calls = []

    def which(self, name):
        return f"/usr/bin/{name}" if name in self.tools else None

    def run(self, argv, timeout=20, env=None):
        self.calls.append(list(argv))
        exe = os.path.basename(argv[0])
        if exe == "claude" and argv[1:] == ["--help"]:
            return 0, "Usage: claude [options]\nCommands:\n  auth  manage sign-in\n" if self.auth_cmd else "Usage"
        if exe == "claude" and argv[1:] == ["auth", "status"]:
            if self.auth_text:
                return 0, self.auth_text
            return (0, "Logged in as demo@example.com") if self.auth else (1, "Not logged in")
        if exe in self.versions:
            return 0, self.versions[exe]
        if exe == "git" and "rev-parse" in argv:
            return 1, "not a git repository"
        return 1, ""


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.kit_home = self.home / "kit"
        self.kit_home.mkdir()
        self.capacity = {"worker": {"more": 6, "floor": False, "reason": "memory", "readable": True, "keep_mb": 3095},
                         "figures": {"mem_free_mb": 7990}, "jobs": []}

    def doctor(self, machine=None, os_name="linux", environ=None, py=(3, 12, 1), port_free=True, kit_server=False,
               platforms=(), free_mb=50000, crontab="", tweak=None):
        m = machine or FakeMachine()
        env = doctor.Env(os_name=os_name, environ=dict({"LOOPSTER_HOME": str(self.kit_home),
                                                        "CLAUDE_CONFIG_DIR": str(self.home / "claude")},
                                                       **(environ or {})))
        env.which, env.run = m.which, m.run
        env.bind = lambda port: port_free
        env.kit_server = lambda port: kit_server
        env.disk_free_mb = lambda path: free_mb
        env.py_version = py
        env.platforms = list(platforms)
        env.crontab = crontab
        env.now = getattr(m, "now", env.now)
        env.capacity = lambda: self.capacity
        self.machine = m
        if tweak:
            tweak(env)
        self.results = doctor.Doctor(env).run_all()
        return {r["check"]: r for r in self.results}

    def status(self, by, check):
        return by[check]["status"]


class ToolChecks(Base):
    def test_healthy_linux_machine_exits_0(self):
        by = self.doctor()
        self.assertEqual(doctor.exit_code(self.results), 0, doctor.render(self.results))
        for c in ("shell", "git", "python", "node", "tmux", "flock", "timeout", "claude code", "claude sign-in",
                  "web port"):
            self.assertEqual(self.status(by, c), "ok", c)
            self.assertIsNone(by[c]["fix"])

    def test_missing_runner_tool_fails_with_os_fix(self):
        by = self.doctor(FakeMachine(tools=("bash", "git", "node", "flock", "timeout", "claude")))
        self.assertEqual(self.status(by, "tmux"), "FAIL")
        self.assertIn("apt install", by["tmux"]["fix"])
        self.assertEqual(doctor.exit_code(self.results), 1)
        by = self.doctor(FakeMachine(tools=("bash", "git", "node", "flock", "claude")), os_name="macos")
        self.assertIn("brew install", by["tmux"]["fix"])

    def test_macos_accepts_gtimeout(self):
        by = self.doctor(FakeMachine(tools=("bash", "git", "node", "tmux", "flock", "gtimeout", "claude")),
                         os_name="macos")
        self.assertEqual(self.status(by, "timeout"), "ok")

    def test_old_git_and_python_fail(self):
        by = self.doctor(FakeMachine(versions={"git": "git version 2.20.1"}), py=(3, 8, 10))
        self.assertEqual(self.status(by, "git"), "FAIL")
        self.assertEqual(self.status(by, "python"), "FAIL")
        self.assertIn("python3", by["python"]["fix"])

    def test_node_missing_is_only_a_warning(self):
        by = self.doctor(FakeMachine(tools=("bash", "git", "tmux", "flock", "timeout", "claude")))
        self.assertEqual(self.status(by, "node"), "warn")
        self.assertTrue(by["node"]["fix"])
        self.assertEqual(doctor.exit_code(self.results), 0)

    def test_windows_needs_pwsh_and_git_bash_and_skips_runner_tools(self):
        by = self.doctor(FakeMachine(tools=("git", "node", "claude")), os_name="windows")
        self.assertEqual(self.status(by, "shell"), "FAIL")
        self.assertEqual(by["shell"]["fix"], "winget install Microsoft.PowerShell")
        self.assertEqual(self.status(by, "git bash"), "FAIL")
        self.assertNotIn("tmux", by)
        by = self.doctor(FakeMachine(tools=("pwsh", "bash", "git", "node", "claude")), os_name="windows")
        self.assertEqual(self.status(by, "shell"), "ok")

    def test_windows_store_python_stub_fails(self):
        m = FakeMachine(tools=("pwsh", "bash", "git", "node", "claude"))
        env = doctor.Env(os_name="windows", environ={"LOOPSTER_HOME": str(self.kit_home)})
        env.which, env.run = m.which, m.run
        env.py_exe = r"C:\Users\demo\AppData\Local\Microsoft\WindowsApps\python.exe"
        d = doctor.Doctor(env)
        d.check_python()
        self.assertEqual(d.results[0]["status"], "FAIL")
        self.assertIn("Store", d.results[0]["detail"])


class ClaudeChecks(Base):
    def test_not_installed(self):
        by = self.doctor(FakeMachine(tools=("bash", "git", "node", "tmux", "flock", "timeout")))
        self.assertEqual(self.status(by, "claude code"), "FAIL")
        self.assertIn("npm install -g @anthropic-ai/claude-code", by["claude code"]["fix"])

    def test_too_old(self):
        by = self.doctor(FakeMachine(versions={"claude": "2.0.5 (Claude Code)"}))
        self.assertEqual(self.status(by, "claude code"), "FAIL")

    def test_signed_out_by_auth_status(self):
        by = self.doctor(FakeMachine(auth=False))
        self.assertEqual(self.status(by, "claude sign-in"), "FAIL")
        self.assertIn("/login", by["claude sign-in"]["fix"])

    def test_signin_expiry_warns_3_days_ahead(self):
        # OWNER-UX § 6d.3 (4.7 S007): a fake clock and a fake `claude auth status` that prints an expiry warning
        m = FakeMachine(auth_text="Logged in.\nWarning: your sign-in expires in 2 days")
        m.now = lambda: 1796600000
        by = self.doctor(m)
        self.assertEqual(self.status(by, "claude sign-in"), "warn")
        self.assertIn("expires", by["claude sign-in"]["detail"])
        self.assertIn("claude setup-token", by["claude sign-in"]["fix"])
        m = FakeMachine(auth_text="Logged in. Sign-in expires on 2027-06-01")
        m.now = lambda: 1796600000
        by = self.doctor(m)
        self.assertEqual(self.status(by, "claude sign-in"), "ok")
        self.assertIn("valid until 2027-06-01", by["claude sign-in"]["detail"])

    def test_no_auth_command_falls_back_to_files_and_never_runs_a_prompt(self):
        m = FakeMachine(auth_cmd=False)
        by = self.doctor(m)
        self.assertEqual(self.status(by, "claude sign-in"), "FAIL")
        # only --version and --help were run on claude: nothing that could start a session
        claude_calls = [c[1:] for c in m.calls if os.path.basename(c[0]) == "claude"]
        self.assertEqual(sorted(map(tuple, claude_calls)), [("--help",), ("--version",)])
        creds = self.home / "claude" / ".credentials.json"
        creds.parent.mkdir()
        creds.write_text("{}")
        by = self.doctor(FakeMachine(auth_cmd=False))
        self.assertEqual(self.status(by, "claude sign-in"), "ok")
        by = self.doctor(FakeMachine(auth_cmd=False), environ={"ANTHROPIC_API_KEY": "demo-key"})
        self.assertEqual(self.status(by, "claude sign-in"), "ok")
        self.assertNotIn("demo-key", json.dumps(self.results))


class MachineFiles(Base):
    def test_port_from_config_env_busy_by_other_program_warns(self):
        (self.kit_home / "config.env").write_text("LOOPSTER_WEB_PORT=8799\n")
        seen = []
        m = FakeMachine()
        env = doctor.Env(os_name="linux", environ={"LOOPSTER_HOME": str(self.kit_home)})
        env.which, env.run, env.crontab = m.which, m.run, ""
        env.bind = lambda port: seen.append(port) or False
        env.kit_server = lambda port: False
        d = doctor.Doctor(env)
        d.check_port()
        self.assertEqual(seen, [8799])
        self.assertEqual(d.results[0]["status"], "warn")
        self.assertIn("LOOPSTER_WEB_PORT", d.results[0]["fix"])

    def test_port_held_by_kit_server_is_ok(self):
        by = self.doctor(port_free=False, kit_server=True)
        self.assertEqual(self.status(by, "web port"), "ok")

    def test_bad_config_line_fails(self):
        (self.kit_home / "config.env").write_text("LOOPSTER_WEB_PORT=8765\nthis is not a setting\n")
        by = self.doctor()
        self.assertEqual(self.status(by, "config.env"), "FAIL")
        self.assertIn("line 2", by["config.env"]["detail"])

    @unittest.skipIf(os.name == "nt", "POSIX modes")
    def test_secret_file_mode(self):
        p = self.kit_home / "notify.env"
        p.write_text("NOTIFY_NTFY_TOPIC=demo\n")
        p.chmod(0o644)
        by = self.doctor()
        self.assertEqual(self.status(by, "secret notify.env"), "FAIL")
        self.assertIn("chmod 600", by["secret notify.env"]["fix"])
        self.assertNotIn("NOTIFY_NTFY_TOPIC=demo", json.dumps(self.results))
        p.chmod(0o600)
        by = self.doctor()
        self.assertEqual(self.status(by, "secret notify.env"), "ok")

    def test_web_token_checked_where_the_server_keeps_it(self):
        # S024: server.py keeps its token in <kit home>/web/state/token (state_dir() default)
        p = self.kit_home / "web" / "state" / "token"
        p.parent.mkdir(parents=True)
        p.write_text("x" * 40)
        p.chmod(0o644)
        by = self.doctor()
        self.assertEqual(self.status(by, "secret token"), "FAIL")

    def test_desktop_channel_without_session_bus_warns(self):
        by = self.doctor(environ={"LOOPSTER_NOTIFY": "on", "LOOPSTER_NOTIFY_CHANNELS": "desktop ntfy"})
        self.assertEqual(self.status(by, "desktop notifications"), "warn")
        by = self.doctor()
        self.assertNotIn("desktop notifications", by)

    def test_autostart_to_missing_folder_warns(self):
        by = self.doctor(crontab="@reboot x # loop-kit abcdef /no/such/folder\n")
        self.assertEqual(self.status(by, "autostart"), "warn")
        by = self.doctor(crontab="@reboot x # loopster abcdef /no/such/folder\n")
        self.assertEqual(self.status(by, "autostart"), "warn")


class Platforms(Base):
    def make_platform(self, version):
        root = self.home / "proj"
        (root / "loopster").mkdir(parents=True)
        (root / "loopster" / "KIT_VERSION").write_text(version + "\n")
        return root

    def test_older_loop_warns_and_low_disk_fails(self):
        root = self.make_platform("0.1.0")
        by = self.doctor(platforms=[str(root)], free_mb=10)
        self.assertEqual(self.status(by, "platform proj"), "warn")
        self.assertIn("loopster update", by["platform proj"]["fix"])
        self.assertEqual(self.status(by, "disk proj"), "FAIL")
        self.assertIn("config proj", by)
        self.assertEqual(doctor.exit_code(self.results), 1)

    def test_tier_map_agents_get_rows(self):
        """S023 (FEATURES § 21.6): each agent a platform's tiers.conf names gets an `agent <name>` row (the planner
        reads the installed agents from `loop-kit doctor --json`); claude keeps its own checks."""
        root = self.make_platform("4.8.0")
        (root / "loopster" / "tiers.conf").write_text("t4 = claude:opus-medium codex:gpt-6.2-sol-medium\n")
        by = self.doctor(platforms=[str(root)])
        self.assertEqual(self.status(by, "agent codex"), "warn")
        self.assertNotIn("agent claude", by)
        self.assertTrue(any("cli.py" in " ".join(c) and "codex" in c for c in self.machine.calls))

    def test_no_platform_is_ok(self):
        by = self.doctor()
        self.assertEqual(self.status(by, "platforms"), "ok")


class AdoptRow(Base):
    """S007 (FEATURES § 22.7): one `adopt <name>` row per platform, after its `config <name>` row."""

    def platform(self, adopt_py=True, conf=""):
        root = self.home / "proj"
        (root / "loopster" / "engine").mkdir(parents=True, exist_ok=True)
        (root / "loopster" / "KIT_VERSION").write_text("4.10.0\n")
        (root / "loopster" / "models.conf").write_text(conf)
        ap = root / "loopster" / "engine" / "adopt.py"
        if adopt_py:
            ap.write_text("# stand-in\n")
        elif ap.exists():
            ap.unlink()
        return root

    def with_plan(self, plan, rc=0):
        m = FakeMachine()
        base = m.run

        def run(argv, timeout=20, env=None):
            if any(str(a).endswith("adopt.py") for a in argv):
                m.calls.append(list(argv))
                return rc, plan if isinstance(plan, str) else json.dumps(plan)
            return base(argv, timeout, env)
        m.run = run
        return m

    @staticmethod
    def plan(kneed=False, kreason="present", missing=(), bneed=False, breason="no-program", program=None, n=None):
        return {"version": 1, "adopt": "on", "program": program,
                "knowledge": {"needed": kneed, "reason": kreason, "missing": list(missing)},
                "brief": {"needed": bneed, "reason": breason, "open_steps": n}}

    def row(self, machine, root):
        by = self.doctor(machine=machine, platforms=[str(root)])
        checks = [r["check"] for r in self.results]
        self.assertEqual(checks.index("adopt proj"), checks.index("config proj") + 1)
        return by["adopt proj"]

    def test_older_kit_and_off(self):
        r = self.row(self.with_plan(self.plan()), self.platform(adopt_py=False))
        self.assertEqual((r["status"], r["detail"]), ("ok", "kit older than 4.10 (no adoption)"))
        m = self.with_plan(self.plan())
        r = self.row(m, self.platform(conf="LOOPSTER_ADOPT=off\n"))
        self.assertEqual((r["status"], r["detail"]), ("ok", "off (LOOPSTER_ADOPT=off)"))
        self.assertFalse(any("adopt.py" in " ".join(c) for c in m.calls))

    def test_nothing_and_next_start(self):
        r = self.row(self.with_plan(self.plan()), self.platform())
        self.assertEqual((r["status"], r["detail"]), ("ok", "nothing to adopt"))
        p = self.plan(kneed=True, kreason="missing", missing=["map.md", "facts.md"], bneed=True,
                      breason="open-steps", program="big", n=12)
        r = self.row(self.with_plan(p), self.platform())
        self.assertEqual(r["detail"], "next program start: knowledge-files first (missing: map.md, facts.md); "
                                      "S000b for big (12 open steps)")

    def test_ran_before_and_failure_warn(self):
        p = self.plan(kreason="ran-before", missing=["contracts.md"])
        r = self.row(self.with_plan(p), self.platform())
        self.assertEqual(r["status"], "warn")
        self.assertIn("still missing after knowledge-files ran (missing: contracts.md)", r["detail"])
        self.assertIn("adopt.py knowledge-program --out", r["fix"])
        r = self.row(self.with_plan("adopt.py: internal error: boom", rc=4), self.platform())
        self.assertEqual((r["status"], r["detail"]), ("warn", "adopt.py failed (adopt.py: internal error: boom)"))
        self.assertIn("loopster update", r["fix"])


class T3Files(Base):
    """S043a: the T3 machine files (FEATURES § 12.11), read only."""

    def t3(self, by):
        return {k: v for k, v in by.items() if k.startswith("t3")}

    def platform(self, rules):
        root = self.home / "proj"
        (root / "loopster" / ".state").mkdir(parents=True)
        (root / "loopster" / "runner.sh").write_text("#!/bin/bash\n")
        (root / "loopster" / ".state" / "schedule.json").write_text(json.dumps({"version": 1, "rules": rules}))
        return root

    def test_missing_files_are_ok(self):
        by = self.t3(self.doctor())
        self.assertTrue(by)
        self.assertTrue(all(r["status"] == "ok" for r in by.values()), by)

    @unittest.skipIf(os.name == "nt", "POSIX modes")
    def test_open_mode_warns_with_chmod(self):
        acc = self.kit_home / "accounts.conf"
        acc.write_text("")
        acc.chmod(0o644)
        sec = self.kit_home / "web" / "state" / "hooks" / "work.secret"
        sec.parent.mkdir(parents=True)
        sec.write_text("ab" * 32)
        sec.chmod(0o644)
        ch = self.kit_home / "web" / "state" / "channels"
        ch.mkdir(mode=0o755)
        ch.chmod(0o755)
        by = self.t3(self.doctor())
        bad = {k: v for k, v in by.items() if v["status"] == "warn"}
        self.assertEqual(len(bad), 3, by)
        fixes = " ".join(v["fix"] for v in bad.values())
        self.assertIn("chmod 600 " + str(acc), fixes)
        self.assertIn("chmod 700 " + str(ch), fixes)
        self.assertNotIn("ab" * 32, json.dumps(self.results))
        acc.chmod(0o600)
        sec.chmod(0o600)
        ch.chmod(0o700)
        by = self.t3(self.doctor())
        self.assertTrue(all(r["status"] == "ok" for r in by.values()), by)

    def test_tokens_json_checked(self):
        """S049: tokens.json (FEATURES § 13.2): parse, owner-only mode; never a hash in the output."""
        sys.path.insert(0, str(KIT / "engine"))
        import tokens
        tok = self.kit_home / "tokens.json"
        entry, secret = tokens.Store(tok).create("ops", ["runner.pause"], created_by="cli:test")
        by = self.t3(self.doctor())
        self.assertEqual(by["t3 tokens.json"]["status"], "ok", by)
        self.assertIn("1 active", by["t3 tokens.json"]["detail"])
        digest = json.loads(tok.read_text())["items"][0]["hash"]
        tok.write_text("not json")
        by = self.t3(self.doctor())
        self.assertEqual(by["t3 tokens.json"]["status"], "warn", by)
        self.assertIn("token revoke-all", by["t3 tokens.json"]["fix"])
        out = json.dumps(self.results)
        self.assertNotIn(secret, out)
        self.assertNotIn(digest[7:], out)
        if os.name != "nt":
            tok.chmod(0o644)
            by = self.t3(self.doctor())
            self.assertEqual(by["t3 mode tokens.json"]["status"], "warn", by)

    def test_windows_skips_the_mode_test_and_says_so(self):
        acc = self.kit_home / "accounts.conf"
        acc.write_text("")
        if os.name != "nt":
            acc.chmod(0o644)
        by = self.t3(self.doctor(os_name="windows"))
        self.assertEqual(by["t3 modes"]["status"], "ok")
        self.assertIn("Windows", by["t3 modes"]["detail"])

    def test_bad_accounts_conf_warns(self):
        acc = self.kit_home / "accounts.conf"
        acc.write_text("[work]\nconfig_dir = %s\n" % (self.home / "no-such-dir"))
        if os.name != "nt":
            acc.chmod(0o600)
        by = self.t3(self.doctor())
        self.assertEqual(by["t3 accounts.conf"]["status"], "warn")
        self.assertIn("no-such-dir", by["t3 accounts.conf"]["detail"])
        self.assertTrue(by["t3 accounts.conf"]["fix"])
        (self.home / "no-such-dir").mkdir()
        by = self.t3(self.doctor())
        self.assertEqual(by["t3 accounts.conf"]["status"], "ok")

    def test_each_account_checked_names_only(self):
        # FEATURES § 20.3 Views: doctor checks each account (folder, variable set) and prints names only
        acc = self.kit_home / "accounts.conf"
        acc.write_text("[ds2]\nagent = codex\nkey_env = DS_KEY_TWO\n")
        if os.name != "nt":
            acc.chmod(0o600)
        by = self.t3(self.doctor())
        row = by["t3 account ds2"]
        self.assertEqual(row["status"], "warn")
        self.assertIn("DS_KEY_TWO", row["detail"])
        sentinel = "sk-SENTINEL-doctor-0123456789"
        by = self.t3(self.doctor(environ={"DS_KEY_TWO": sentinel}))
        self.assertEqual(by["t3 account ds2"]["status"], "ok")
        self.assertNotIn(sentinel, json.dumps(by))

    def test_stale_scheduler_pid_warns(self):
        d = self.kit_home / "scheduler"
        d.mkdir(mode=0o700)
        (d / "pid").write_text("999999999\n")
        by = self.t3(self.doctor())
        self.assertEqual(by["t3 scheduler"]["status"], "warn")
        self.assertIn("loopster scheduler stop", by["t3 scheduler"]["fix"])
        (d / "pid").write_text("%d\n" % os.getpid())
        by = self.t3(self.doctor())
        self.assertEqual(by["t3 scheduler"]["status"], "ok")

    def test_pending_start_rule_of_stopped_platform_without_scheduler_warns(self):
        root = self.platform([{"id": "r0123abcd", "kind": "start-at", "at": 4102444800, "state": "pending"}])
        by = self.t3(self.doctor(platforms=[str(root)]))
        self.assertEqual(by["t3 schedule proj"]["status"], "warn")
        self.assertIn("loopster scheduler start", by["t3 schedule proj"]["fix"])
        d = self.kit_home / "scheduler"
        d.mkdir(mode=0o700)
        (d / "pid").write_text("%d\n" % os.getpid())
        by = self.t3(self.doctor(platforms=[str(root)]))
        self.assertEqual(by["t3 schedule proj"]["status"], "ok")

    def test_secret_and_chat_text_never_in_json_output(self):
        sec = self.kit_home / "web" / "state" / "hooks" / "work.secret"
        sec.parent.mkdir(parents=True)
        sec.write_text("feedface" * 8)
        root = self.platform([])
        (root / "loopster" / ".state" / "chat.jsonl").write_text(json.dumps({"text": "private-chat-words"}) + "\n")
        cloud = self.kit_home / "cloud-sessions.json"
        cloud.write_text(json.dumps({"sessions": [{"url": "https://claude.ai/code/secret-session-id"}]}))
        for p in (sec, root / "loopster" / ".state" / "chat.jsonl", cloud):
            if os.name != "nt":
                p.chmod(0o644)
        self.doctor(platforms=[str(root)])
        out = json.dumps(self.results)
        for word in ("feedface", "private-chat-words", "secret-session-id"):
            self.assertNotIn(word, out)
        self.assertIn("chat.jsonl", out)


class Cli(Base):
    def test_json_output_and_exit_code(self):
        env = dict(os.environ, LOOPSTER_HOME=str(self.kit_home), LOOPSTER_CONFIG="",
                   CLAUDE_CONFIG_DIR=str(self.home / "claude"), PATH=str(self.home / "empty"))
        (self.home / "empty").mkdir()
        r = subprocess.run([sys.executable, "-B", str(KIT / "engine" / "doctor.py"), "--json"], cwd=self.tmp.name,
                           env=env, capture_output=True, text=True, timeout=60)
        data = json.loads(r.stdout)
        self.assertTrue(all({"check", "status", "detail", "fix"} <= set(x) for x in data))
        by = {x["check"]: x for x in data}
        self.assertEqual(by["git"]["status"], "FAIL")     # empty PATH: no git
        self.assertEqual(r.returncode, 1)
        r = subprocess.run([sys.executable, "-B", str(KIT / "engine" / "doctor.py")], cwd=self.tmp.name, env=env,
                           capture_output=True, text=True, timeout=60)
        self.assertIn("FAIL  git: git not found", r.stdout)
        self.assertIn("fix: ", r.stdout)
        self.assertRegex(r.stdout, r"doctor: \d+ FAIL, \d+ warn, \d+ checks")



class HealthRows(Base):
    """HEALTH.md § 3, § 6: runner / web dashboard rows for unexpected stops, the machine row, the event once."""

    def make_platform(self, name="proj"):
        root = self.home / name
        (root / "loopster" / ".state").mkdir(parents=True)
        return root

    def marker(self, loop_dir):
        p = Path(loop_dir) / ".state" / "runner-alive"
        p.write_text("pid=999999\nboot=old-boot\nstarted=1700000000\nkit=4.11.0\n", encoding="utf-8")
        return p

    def tweak(self, facts=None, policy=None, web_dir=None):
        import health
        self.sent = []

        def t(env):
            env.runner_state = lambda d: health.runner_state(str(d), active=False, boot="this-boot")
            env.web_state = lambda d: health.web_state(str(d), is_server=lambda pid, created=None: False,
                                                       boot="this-boot")
            env.machine_facts = lambda paths, kit_home: dict(facts or {"load_per_cpu": 0.6, "mem_free_pct": 42.0})
            env.policy = lambda: dict(policy or {})
            env.notify = lambda d, detail: self.sent.append((str(d), detail)) or True
            if web_dir:
                env.environ["LOOPSTER_WEB_STATE"] = str(web_dir)
        return t

    def test_machine_row_ok_with_known_figures(self):
        by = self.doctor(tweak=self.tweak())
        self.assertEqual(by["machine"]["status"], "ok")
        self.assertEqual(by["machine"]["detail"], "load 0.6 per processor, 42 % of memory free")
        self.assertFalse([c for c in by if c.startswith("runner ")])
        self.assertNotIn("web dashboard", by)

    def test_machine_row_warns_when_overloaded(self):
        by = self.doctor(tweak=self.tweak(facts={"load_per_cpu": 1.8, "mem_free_pct": 6.0}))
        r = by["machine"]
        self.assertEqual(r["status"], "warn")
        self.assertEqual(r["detail"], "very busy: load 1.8 per processor (warning at 1.5), "
                                      "6 % of memory free (warning below 10 %)")
        self.assertIn("most steps at once", r["fix"])
        self.assertEqual(doctor.exit_code(self.results), 0)

    def test_parallel_steps_row(self):
        r = self.doctor(tweak=self.tweak())["parallel steps"]
        self.assertEqual((r["status"], r["detail"]),
                         ("ok", "6 steps fit now, then memory allows no more (7.8 GB free, 3.0 GB stay free)"))
        self.capacity["jobs"] = [{"kind": "worker", "state": "running"}]
        self.capacity["worker"].update(more=1)
        self.assertEqual(self.doctor(tweak=self.tweak())["parallel steps"]["detail"],
                         "1 more step fits now, then memory allows no more (7.8 GB free, 3.0 GB stay free)")
        self.capacity["worker"].update(more=0, reason="cpu", floor=True)
        r = self.doctor(tweak=self.tweak())["parallel steps"]
        self.assertEqual((r["status"], r["detail"]),
                         ("ok", "one step at a time for now: the processors are busy (7.8 GB free, 3.0 GB stay free)"))
        self.capacity["worker"].update(floor=False, reason="policy")
        self.assertEqual(self.doctor(tweak=self.tweak())["parallel steps"]["detail"],
                         "no more steps fit now: the machine policy allows no more (7.8 GB free, 3.0 GB stay free)")

    def test_parallel_steps_row_without_figures(self):
        self.capacity = {"worker": {"more": 0, "floor": True, "reason": "unreadable", "readable": False,
                                    "keep_mb": None}, "figures": {}, "jobs": []}
        r = self.doctor(tweak=self.tweak())["parallel steps"]
        self.assertEqual((r["status"], r["detail"], r["fix"]),
                         ("warn", "this computer's figures cannot be read, so steps run one at a time",
                          "report this as a kit bug"))

    def test_no_parallel_steps_row_when_every_project_runs_one_at_a_time(self):
        one, auto = self.make_platform("one"), self.make_platform("auto")
        (one / "loopster" / "models.conf").write_text("LOOPSTER_PARALLEL=1\n", encoding="utf-8")
        with mock.patch.dict(os.environ):
            os.environ.pop("LOOPSTER_PARALLEL", None)
            self.assertNotIn("parallel steps", self.doctor(platforms=[str(one)], tweak=self.tweak()))
            self.assertIn("parallel steps", self.doctor(platforms=[str(one), str(auto)], tweak=self.tweak()))

    def test_stale_runner_row_and_event_sent_once(self):
        root = self.make_platform()
        m = self.marker(root / "loopster")
        by = self.doctor(platforms=[str(root)], tweak=self.tweak())
        r = by["runner proj"]
        self.assertEqual(r["status"], "warn")
        self.assertIn("stopped unexpectedly at", r["detail"])
        self.assertIn("the computer restarted", r["detail"])
        self.assertEqual(r["fix"], "start it again: %s" % (root.resolve() / "loopster" / "start.sh"))
        self.assertEqual(len(self.sent), 1)
        self.assertIn("runner stopped at", self.sent[0][1])
        self.assertTrue(self.sent[0][1].endswith("; start it with loopster/start.sh"))
        self.assertIn("notified=", m.read_text(encoding="utf-8"))
        by = self.doctor(platforms=[str(root)], tweak=self.tweak())
        self.assertEqual(by["runner proj"]["status"], "warn")   # the row stays until the next start
        self.assertEqual(self.sent, [])                          # no repeat

    def test_runner_with_no_marker_has_no_row(self):
        root = self.make_platform()
        by = self.doctor(platforms=[str(root)], tweak=self.tweak())
        self.assertNotIn("runner proj", by)

    def test_stale_web_marker_row_and_event_once(self):
        root = self.make_platform()
        web = self.home / "web-state"
        web.mkdir()
        m = web / "loopster-web.alive"
        m.write_text("pid=999999\nboot=this-boot\nstarted=1700000000\nkit=4.11.0\nport=8799\n", encoding="utf-8")
        by = self.doctor(platforms=[str(root)], tweak=self.tweak(web_dir=web))
        r = by["web dashboard"]
        self.assertEqual(r["status"], "warn")
        self.assertIn("it was killed or crashed", r["detail"])
        self.assertEqual(r["fix"], "start it again: loopster web")
        self.assertEqual(len(self.sent), 1)
        self.assertTrue(self.sent[0][1].startswith("web dashboard stopped at"))
        self.assertTrue(self.sent[0][1].endswith("; start it with loopster web"))
        self.doctor(platforms=[str(root)], tweak=self.tweak(web_dir=web))
        self.assertEqual(self.sent, [])
        self.assertIn("notified=", m.read_text(encoding="utf-8"))

if __name__ == "__main__":
    unittest.main()
