"""Sessions engine (FEATURES § 12.2): one `claude agents --json [--all]` child per account with that account's
CLAUDE_CONFIG_DIR, per-account errors and cache, normalised fields, `cwd` -> platform, loop workers, actions and
the `sessions` CLI. A fake `claude` on PATH prints the documented § 12.0 field set."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "engine"))
sys.path.insert(0, str(KIT))
import sessions  # noqa: E402

UUID = "0f8fad5b-d9cb-469f-a165-70867728950e"
UUID2 = "7c9e6679-7425-40de-944b-e07fc1f90ae7"

# Documented sample (§ 12.0): interactive (pid, status, sessionId, name, no id/state), a waiting one, a
# background session whose process exited, a finished one (only with --all) and one with unknown values.
SAMPLE = [
    {"cwd": "@ROOT@/sub", "kind": "interactive", "startedAt": 1796500000000, "pid": 4242, "status": "busy",
     "sessionId": UUID, "name": "fix tests", "extra": "dropped"},
    {"cwd": "@ROOT@/loopster/.worktrees/w2", "kind": "interactive", "startedAt": 1796500001000, "pid": 4343,
     "status": "waiting", "waitingFor": "permission prompt"},
    {"cwd": "/elsewhere", "kind": "background", "startedAt": 1796500002000, "id": "bg_1", "state": "blocked",
     "sessionId": UUID2},
    {"cwd": "/elsewhere", "kind": "robot", "startedAt": "soon", "id": "bad id!", "state": "dreaming",
     "status": "sleepy", "pid": -3, "sessionId": "not-a-uuid", "name": "x" * 200},
]
DONE = {"cwd": "/elsewhere", "kind": "background", "startedAt": 1796400000000, "id": "bg_0", "state": "done"}

FAKE_CLAUDE = r"""#!/usr/bin/env python3
import json, os, sys, time
cfg = os.path.basename(os.environ.get("CLAUDE_CONFIG_DIR", "") or "default")
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps({"cfg": cfg, "argv": sys.argv[1:], "cwd": os.getcwd()}) + "\n")
if sys.argv[1:3] != ["agents", "--json"]:
    sys.exit(9)
if cfg.endswith("broken"):
    sys.stderr.write("auth failed for key sk-SECRETVALUE123\nmore\n"); sys.exit(3)
if cfg.endswith("slow"):
    time.sleep(5)
if cfg.endswith("garbage"):
    print("<html>"); sys.exit(0)
if cfg.endswith("noview"):
    sys.stderr.write("something went wrong\n"); sys.exit(1)
if cfg.endswith("many"):
    print(json.dumps([{"cwd": "/m", "kind": "interactive", "startedAt": 1} for _ in range(600)])); sys.exit(0)
data = json.loads(os.environ["FAKE_SAMPLE"])
if "--all" in sys.argv:
    data.append(json.loads(os.environ["FAKE_DONE"]))
if cfg.endswith("work"):
    data = data[:1]
print(json.dumps(data))
"""


class Base(unittest.TestCase):
    def setUp(self):
        sessions.clear_cache()
        self.tmp = Path(tempfile.mkdtemp(prefix="sess-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / "home"
        self.kit = self.home / ".claude" / "loop-kit"
        self.kit.mkdir(parents=True)
        for d in ("work", "broken", "slow", "garbage", "noview", "many"):
            (self.home / (".claude-" + d)).mkdir()
        self.root = os.path.realpath(str(self.tmp / "proj"))
        os.makedirs(os.path.join(self.root, "loopster", ".worktrees", "w2"))
        os.makedirs(os.path.join(self.root, "sub"))
        Path(self.root, "loopster", "runner.sh").write_text("#!/bin/sh\n")
        bindir = self.tmp / "bin"
        bindir.mkdir()
        fake = bindir / "claude"
        fake.write_text(FAKE_CLAUDE)
        fake.chmod(0o755)
        self.log = self.tmp / "fake.log"
        sample = json.loads(json.dumps(SAMPLE).replace("@ROOT@", self.root))
        self.conf = self.kit / "accounts.conf"
        self.env = {"HOME": str(self.home), "PATH": str(bindir) + os.pathsep + os.environ.get("PATH", ""),
                    "LOOPSTER_HOME": str(self.kit), "LOOPSTER_CONFIG": str(self.tmp / "none.env"), "LOOPSTER_TZ": "+03:00",
                    "FAKE_LOG": str(self.log), "FAKE_SAMPLE": json.dumps(sample), "FAKE_DONE": json.dumps(DONE),
                    "LOOPSTER_WEB_ROOTS": str(self.tmp / "noroots")}

    def write_conf(self, *labels):
        text = "[default]\nconfig_dir = ~/.claude\n"
        for lb in labels:
            text += "[%s]\nconfig_dir = ~/.claude-%s\n" % (lb, lb)
        self.conf.write_text(text)
        os.chmod(self.conf, 0o600)

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(x) for x in self.log.read_text().splitlines()]

    def collect(self, **kw):
        kw.setdefault("roots", [self.root])
        kw.setdefault("ppid_of", lambda pid: None)
        return sessions.collect(env=self.env, accounts_path=self.conf, **kw)

    def acc(self, data, label):
        return next(a for a in data["accounts"] if a["label"] == label)


class NormaliseTest(unittest.TestCase):
    def test_documented_fields(self):
        s = sessions.normalise(SAMPLE[0], "default")
        self.assertEqual(s, {"session_id": UUID, "name": "fix tests", "kind": "interactive", "status": "busy",
                             "pid": 4242, "alive": True, "started": 1796500000, "cwd": "@ROOT@/sub",
                             "account": "default"})
        s = sessions.normalise(SAMPLE[1], "work")
        self.assertEqual(s["waiting_for"], "permission prompt")
        s = sessions.normalise(SAMPLE[2], "default")
        self.assertEqual((s["id"], s["state"], s["alive"]), ("bg_1", "blocked", False))
        self.assertNotIn("pid", s)
        self.assertNotIn("status", s)

    def test_unknown_values_and_bad_fields(self):
        s = sessions.normalise(SAMPLE[3], "default")
        self.assertEqual((s["kind"], s["state"]), ("unknown", "unknown"))
        for k in ("id", "status", "pid", "session_id", "started"):
            self.assertNotIn(k, s)
        self.assertEqual(len(s["name"]), 120)
        self.assertFalse(s["alive"])
        self.assertIsNone(sessions.normalise("not a dict", "default"))
        self.assertNotIn("cwd", sessions.normalise({"cwd": "/" + "a" * 5000, "kind": "interactive"}, "d"))


class CollectTest(Base):
    def test_one_child_per_account_with_its_config_dir(self):
        self.write_conf("work", "broken")
        data = self.collect()
        self.assertEqual([a["label"] for a in data["accounts"]], ["default", "work", "broken"])
        calls = self.calls()
        self.assertEqual(sorted(c["cfg"] for c in calls), [".claude-broken", ".claude-work", "default"])
        self.assertTrue(all(c["argv"] == ["agents", "--json"] for c in calls))
        self.assertEqual(os.path.realpath(calls[0]["cwd"]), os.path.realpath(str(self.kit)))
        d, w, b = data["accounts"]
        self.assertEqual(len(d["sessions"]), 4)
        self.assertIsNone(d["error"])
        self.assertEqual(len(w["sessions"]), 1)
        self.assertEqual(w["sessions"][0]["account"], "work")
        self.assertEqual(b["sessions"], [])
        self.assertTrue(b["error"].startswith("exit 3: auth failed"), b["error"])
        self.assertNotIn("SECRETVALUE", b["error"])          # secret-looking value masked
        self.assertNotIn("more", b["error"])                 # first stderr line only

    def test_all_flag_and_account_filter(self):
        self.write_conf("work")
        data = self.collect(account="default", all_=True)
        self.assertEqual([a["label"] for a in data["accounts"]], ["default"])
        self.assertEqual(self.calls()[0]["argv"], ["agents", "--json", "--all"])
        self.assertEqual(len(data["accounts"][0]["sessions"]), 5)
        with self.assertRaises(sessions.accounts.AccountsError):
            self.collect(account="nobody")

    def test_cache_per_account_and_flag(self):
        self.write_conf("work")
        self.collect(now=1000.0)
        self.collect(now=1005.0)
        self.assertEqual(len(self.calls()), 2)                # cached for 10 s
        self.collect(now=1005.0, all_=True)
        self.assertEqual(len(self.calls()), 4)                # --all is cached apart
        self.collect(now=1011.0)
        self.assertEqual(len(self.calls()), 6)

    def test_error_keeps_last_good_list_with_age(self):
        self.write_conf("work")
        self.collect(now=1000.0)
        self.env["FAKE_SAMPLE"] = "not json"   # the fake now crashes: exit 1
        data = self.collect(now=1030.0)
        d = self.acc(data, "default")
        self.assertTrue(d["error"].startswith("exit 1"), d["error"])
        self.assertEqual(len(d["sessions"]), 4)
        self.assertEqual(d["age"], 30)

    def test_errors(self):
        self.write_conf("slow", "garbage", "noview")
        noview = self.home / ".claude-noview" / "settings.json"
        noview.write_text(json.dumps({"disableAgentView": True}))
        data = self.collect(timeout=1)
        self.assertEqual(self.acc(data, "slow")["error"], "timed out")
        self.assertEqual(self.acc(data, "garbage")["error"], "not JSON")
        self.assertEqual(self.acc(data, "noview")["error"], "agent view is off for this account")
        self.assertEqual(len(self.acc(data, "default")["sessions"]), 4)   # one failing account hides nothing
        sessions.clear_cache()
        self.env["PATH"] = str(self.tmp / "nobin")
        data = self.collect(account="default")
        self.assertEqual(data["accounts"][0]["error"], "claude not found")

    def test_truncated(self):
        self.write_conf("many")
        a = self.acc(self.collect(account="many"), "many")
        self.assertEqual(len(a["sessions"]), 500)
        self.assertTrue(a["truncated"])

    def test_refused_conf_still_lists_default(self):
        self.write_conf("work")
        os.chmod(self.conf, 0o666)
        data = self.collect()
        self.assertEqual([a["label"] for a in data["accounts"]], ["default"])
        self.assertTrue(data["errors"] and "writable" in data["errors"][0])


class PlatformTest(Base):
    def test_cwd_to_platform_and_worker(self):
        inner = os.path.join(self.root, "sub")
        Path(inner, "loopster").mkdir()
        s = self.acc(self.collect(), "default")["sessions"]
        pid = sessions.platform_id(self.root)
        self.assertEqual((s[0]["platform"], s[0]["root"]), (pid, self.root))
        self.assertNotIn("worker", s[0])
        self.assertEqual((s[1]["platform"], s[1]["worker"]), (pid, "w2"))
        self.assertIsNone(s[2]["platform"])
        # longest root wins
        r = sessions.map_platform(os.path.join(inner, "x"), [self.root, inner])
        self.assertEqual(r["root"], inner)
        self.assertEqual(sessions.map_platform(self.root + "-other", [self.root])["platform"], None)

    def test_discovery_scans_web_roots(self):
        self.env["LOOPSTER_WEB_ROOTS"] = str(self.tmp)
        self.assertIn(self.root, sessions.platform_roots(self.env))


class WorkerAndActionsTest(Base):
    def current(self, text, rel="loopster/.state/current"):
        p = Path(self.root, rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def test_loop_worker_by_parent_pid(self):
        self.current("program=p\nstep=S009\nstarted=1796500000\nworker_pid=4200\n")
        s = self.acc(self.collect(ppid_of={4242: 4200}.get), "default")["sessions"]
        self.assertEqual((s[0]["role"], s[0]["step"], s[0]["actions"]), ("loop-worker", "S009", []))

    def test_loop_worker_by_own_pid_and_by_start_time(self):
        self.current("step=S009\nstarted=1796500000\nworker_pid=4242\n")
        s = self.acc(self.collect(), "default")["sessions"]
        self.assertEqual(s[0]["role"], "loop-worker")
        sessions.clear_cache()
        self.current("step=S010\nstarted=1796500005\nworker_pid=1\n")   # parent pid unreadable: start time
        s = self.acc(self.collect(), "default")["sessions"]
        self.assertEqual((s[0]["role"], s[0]["step"]), ("loop-worker", "S010"))
        sessions.clear_cache()
        self.current("step=S011\nstarted=1796500005\nworker_pid=1\n")
        s = self.acc(self.collect(ppid_of=lambda p: 77), "default")["sessions"]   # parent known, not the worker
        self.assertNotIn("role", s[0])

    def test_parallel_worker_file(self):
        self.current("step=S020\nstarted=1796500001\nworker_pid=4343\n", "loopster/.state/workers/w2")
        s = self.acc(self.collect(), "default")["sessions"]
        self.assertEqual((s[1]["role"], s[1]["step"]), ("loop-worker", "S020"))

    def test_actions(self):
        s = self.acc(self.collect(), "default")["sessions"]
        self.assertEqual(s[0]["actions"], [])            # interactive: view-only
        self.assertEqual(s[2]["actions"], ["message"])   # background, process exited, has a session id
        self.assertEqual(s[3]["actions"], [])            # unknown kind
        bg_alive = sessions.decorate(dict(sessions.normalise(dict(SAMPLE[2], pid=9), "d")), [], None)
        self.assertEqual(bg_alive["actions"], [])


class CliTest(Base):
    def cli(self, *args):
        return subprocess.run([sys.executable, "-B", str(KIT / "engine" / "sessions.py")] + list(args),
                              capture_output=True, text=True, env=self.env, stdin=subprocess.DEVNULL)

    def test_help(self):
        r = self.cli("--help")
        self.assertEqual(r.returncode, 0)
        for word in ("--account", "--all", "--json"):
            self.assertIn(word, r.stdout)

    def test_json_and_table(self):
        self.write_conf("work", "broken")
        r = self.cli("--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual([a["label"] for a in data["accounts"]], ["default", "work", "broken"])
        self.assertEqual(set(data["accounts"][0]), {"label", "error", "age", "sessions"})
        r = self.cli()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("view-only", r.stdout)
        self.assertIn("message", r.stdout)
        self.assertIn("fix tests", r.stdout)
        self.assertIn("broken: error: exit 3", r.stdout)
        self.assertIn("/elsewhere", r.stdout)
        r = self.cli("--account", "work", "--all")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("/elsewhere", r.stdout)
        r = self.cli("--account", "nobody")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no account", r.stderr)


if __name__ == "__main__":
    unittest.main()
