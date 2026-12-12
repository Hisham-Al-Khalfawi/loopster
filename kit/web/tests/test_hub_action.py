"""Hub remote control transport (FEATURES § 12.7, S036): levels and verbs, the control key, `server.py
--remote-action` (one JSON request on stdin, its own cap, the same checks and code as the local POST routes,
audit) and `POST /api/hub/action` (token, Origin, effective level, one action at a time per host, audit), driven
through a fake `ssh` that runs the real `--remote-action` on a fixture platform. Injection attempts included."""
import hashlib
import http.client
import json
import os
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_controls_api as base  # noqa: E402
from test_model import write  # noqa: E402

web_server = base.web_server
KIT = str(base.KIT)
sys.path.insert(0, os.path.join(KIT, "engine"))
import hub  # noqa: E402
import chat  # noqa: E402
import cloud  # noqa: E402

LOOPSTER_WEB = os.path.join(KIT, "web", "server.py")
INJECT = ["1; id", "$(id)", "x\nid", "-oProxyCommand=id", "`id`", "S001;id", "-o"]

# a fake ssh: the dump answers with the cap from its config; the control command runs the REAL
# `server.py --remote-action` on the fixture root with the request on stdin (argv logged, stdin never in it)
FAKE_SSH = r'''
import json, os, subprocess, sys
argv = sys.argv[1:]
with open(os.environ["FAKE_SSH_LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps(argv) + "\n")
dest, cmd = argv[-2], argv[-1]
conf = json.load(open(os.environ["FAKE_SSH_CONF"], encoding="utf-8")).get(dest, {})
if cmd.endswith("--remote-action"):
    env = dict(os.environ, LOOPSTER_POLICY=conf["policy"], SSH_ORIGINAL_COMMAND=cmd,
               SSH_CONNECTION="192.0.2.7 50000 192.0.2.8 22")
    done = subprocess.run([sys.executable, "-B", os.environ["FAKE_LOOP_WEB"], "--remote-action", "--root",
                           conf["root"]], stdin=sys.stdin, env=env)
    sys.exit(done.returncode)
dump = {"dump": 1, "kit_version": "4.1.0", "host_label": dest, "generated": 1, "tz": None,
        "platforms": [{"id": conf.get("pid", "x-000000"), "name": "plat"}]}
if conf.get("cap") is not None:
    dump["remote_control"] = conf["cap"]
if conf.get("api") is not None:
    dump["remote_api"] = conf["api"]
sys.stdout.write(json.dumps(dump))
'''


class LevelsTest(unittest.TestCase):
    def test_levels_and_verbs(self):
        E = hub.effective_level
        self.assertEqual(E("full", "full"), "full")
        self.assertEqual(E("full", "actions"), "actions")
        self.assertEqual(E("actions", "full"), "actions")
        self.assertEqual(E("full", None), "off")  # a 4.0 remote reports nothing: off
        self.assertEqual(E("full", "bogus"), "off")
        self.assertEqual(E("off", "full"), "off")
        for v in ("pause", "release", "resume", "stop", "stop-after-program", "kill", "schedule-add",
                  "schedule-cancel", "controls-show", "schedule-show"):
            self.assertEqual(hub.verb_level(v), "actions", v)
        for v in ("control", "append-step", "note", "queue-program", "draft-submit", "whatif", "save-defaults"):
            self.assertEqual(hub.verb_level(v), "full", v)
        for v in ("chat", "policy", "token-rotate", "accounts", "rm", "policy-set ", ""):
            self.assertIsNone(hub.verb_level(v), v)
        self.assertTrue(hub.verb_allowed("pause", "actions"))
        self.assertFalse(hub.verb_allowed("append-step", "actions"))
        self.assertFalse(hub.verb_allowed("pause", "off"))
        self.assertTrue(hub.verb_allowed("append-step", "full"))

    def test_new_verbs_by_level(self):
        # HUB-REMOTE § 3.2: retry-now at `actions`, the rest at `full`; each new in 4.12 (remote_api 2)
        want = {"retry-now": "actions", "resolve": "full", "skip": "full", "gate-answer": "full",
                "scheduler-start": "full", "chat-send": "full", "cloud": "full", "policy-set": "full"}
        self.assertEqual(set(hub.NEW_VERBS), set(want))
        for verb, need in want.items():
            self.assertEqual(hub.verb_level(verb), need, verb)
            self.assertEqual(hub.verb_api(verb), 2, verb)
            for level in ("off", "view", "actions", "full", None, "bogus"):
                ok = level == "full" or (level == "actions" and need == "actions")
                self.assertEqual(hub.verb_allowed(verb, level), ok, (verb, level))
        self.assertEqual(hub.CHAT_SEND_VERB, "chat-send")
        self.assertEqual(hub.verb_api("pause"), 1)
        self.assertEqual(hub.verb_api("append-step"), 1)

    def test_hosts_control_identity_and_argv(self):
        h = hub.parse_hosts("[b]\nssh = b\ncontrol = full\ncontrol_identity = ~/.ssh/ctl\n")[0]
        self.assertEqual((h["control"], h["control_identity"]), ("full", "~/.ssh/ctl"))
        self.assertEqual(hub.parse_hosts("[b]\nssh = b\n")[0]["control_identity"], None)
        with self.assertRaises(hub.HostsError):
            hub.parse_hosts("[b]\nssh = b\ncontrol = on\n")
        with self.assertRaises(hub.HostsError):
            hub.parse_hosts("[b]\nssh = b\ncontrol_identity = -oProxyCommand=x\n")
        argv = hub.action_argv(dict(h, identity="~/.ssh/dumpkey"), ssh=["ssh"])
        self.assertEqual(argv[-1], hub.POSIX_CTL_CMD)
        self.assertIn('IdentityFile="%s"' % os.path.expanduser("~/.ssh/ctl"), argv)  # never the dump key
        self.assertNotIn('IdentityFile="%s"' % os.path.expanduser("~/.ssh/dumpkey"), argv)
        argv = hub.action_argv(dict(h, control_identity=None, os="windows"), ssh=["ssh"])
        self.assertEqual(argv[-1], hub.WINDOWS_CTL_CMD)
        self.assertIn('IdentityFile="%s"' % os.path.expanduser(hub.CTL_KEY_PATH), argv)

    def test_dump_cap_sanitised(self):
        d = {"dump": 1, "platforms": []}
        self.assertNotIn("remote_control", hub.check_dump(d))
        self.assertEqual(hub.check_dump(dict(d, remote_control="full"))["remote_control"], "full")
        self.assertEqual(hub.check_dump(dict(d, remote_control="root; id"))["remote_control"], "off")

    def test_gate_one_at_a_time_and_rate(self):
        clock = [1000.0]
        g = hub.ActionGate(clock=lambda: clock[0])
        g.acquire("h")
        with self.assertRaises(hub.GateBusy):
            g.acquire("h")
        g.acquire("other")
        g.release("h")
        g.release("other")
        for _ in range(hub.ACTIONS_PER_MINUTE - 1):
            g.acquire("h")
            g.release("h")
        with self.assertRaises(hub.GateRate):
            g.acquire("h")
        clock[0] += 61
        g.acquire("h")
        g.release("h")


# a stand-in `claude` for chat-send (HUB-REMOTE § 3.2): `agents --json` lists one exited background session of
# the fixture project; `--resume` and `-p --cloud` log argv and stdin (the cloud message must come on stdin)
FAKE_CLAUDE = r'''
import json, os, sys
argv = sys.argv[1:]
stdin = sys.stdin.read() if "--cloud" in argv else ""
with open(os.environ["FAKE_CLAUDE_LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps({"argv": argv, "stdin": stdin, "exe": os.path.basename(sys.argv[0])}) + "\n")
if argv[:1] == ["agents"]:
    print(json.dumps([{"sessionId": os.environ["FAKE_BG"], "kind": "background",
                       "cwd": os.environ["FAKE_ROOT"]}]))
elif "--resume" in argv:
    print("Resumed in the background.")
elif "--cloud" in argv:
    print(json.dumps({"ok": True}))
'''
BG = "0f0e0d0c-0b0a-4908-8706-050403020100"
CSID = "session_01HubChatTest1"


def fake_claude(cls):
    """A kit home of its own, the stand-in claude (also as claude.cmd) and one cloud session of the fixture
    project; os.environ is the class's patched copy, so the fake ssh's --remote-action sees the same."""
    d = os.path.join(str(cls.tmp), "claude")
    os.makedirs(os.path.join(d, "bin"))
    os.makedirs(os.path.join(d, "kit"))
    for name in ("claude", "claude.cmd"):
        exe = os.path.join(d, "bin", name)
        write(exe, "#!%s\n%s" % (sys.executable, FAKE_CLAUDE))
        os.chmod(exe, 0o755)
    cls.claude_log = os.path.join(d, "claude.log")
    os.environ.update(LOOPSTER_HOME=os.path.join(d, "kit"), LOOPSTER_CLAUDE_BIN=os.path.join(d, "bin", "claude"),
                      FAKE_CLAUDE_LOG=cls.claude_log, FAKE_BG=BG, FAKE_ROOT=os.path.realpath(str(cls.new)))
    cls.claude_cmd = os.path.join(d, "bin", "claude.cmd")
    cloud.add(CSID, title="hub chat", platform=cls.pid_new)


def claude_calls(cls):
    try:
        with open(cls.claude_log, encoding="utf-8") as f:
            return [json.loads(x) for x in f]
    except OSError:
        return []


class MachineOsTest(unittest.TestCase):
    """HUB-REMOTE § 3.2 (S009): the hub's claude.cmd pre-check follows the machine's system: what the poller
    detected, else the host entry's `os`, else the `os` the machine's dump reports; never the hub's own."""

    def kind(self, detected=None, host_os=None, dump_os=None):
        data = {"os": dump_os} if dump_os else {}
        poller = mock.Mock(detected={"m": detected} if detected else {}, hosts={"m": {"os": host_os} if host_os else {}})
        poller.entry.return_value = {"data": data}
        return web_server.Handler.hub_machine_os(poller, "m")

    def test_order(self):
        self.assertEqual(self.kind(dump_os="windows"), "windows")                   # only the dump knows it
        self.assertEqual(self.kind(host_os="auto", dump_os="windows"), "windows")
        self.assertEqual(self.kind(host_os="posix", dump_os="windows"), "posix")    # the host entry wins
        self.assertEqual(self.kind(detected="windows", host_os="posix"), "windows")  # what the poller saw wins
        self.assertEqual(self.kind(), "auto")                                       # unknown: no claude.cmd rule


class RemoteBase(base.ControlsApiBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.policy = os.environ["LOOPSTER_POLICY"]

    def set_cap(self, cap):
        if cap is None:
            if os.path.exists(self.policy):
                os.remove(self.policy)
        else:
            write(self.policy, json.dumps({"version": 1, "remote_control": cap}))

    def remote(self, req, raw=None, cmd=None, env=None):
        """Run `--remote-action` as the forced command would: (exit code, answer object)."""
        if raw is None:
            r = {"remote_action": 1, "rid": "0123456789abcdef", "platform": self.pid_new, "args": {},
                 "actor": "hub:hubbox:abc123"}
            r.update(req)
            raw = json.dumps(r).encode()
        env = dict(os.environ, SSH_CONNECTION="192.0.2.7 50000 192.0.2.8 22", **(env or {}))
        if cmd is not None:
            env["SSH_ORIGINAL_COMMAND"] = cmd
        done = subprocess.run([sys.executable, "-B", LOOPSTER_WEB, "--remote-action", "--root", str(self.new)],
                              input=raw, env=env, capture_output=True, timeout=120)
        self.assertLessEqual(len(done.stdout), 400 * 1024)
        return done.returncode, json.loads(done.stdout.decode())

    def remote_log(self):
        p = os.path.join(os.environ["LOOPSTER_WEB_STATE"], "remote-actions.log")
        with open(p, encoding="utf-8") as f:
            return [json.loads(x) for x in f]


class RemoteActionTest(RemoteBase):
    def tearDown(self):
        self.set_cap(None)

    def test_cap_off_by_default_refuses(self):
        self.set_cap(None)
        code, a = self.remote({"verb": "pause", "args": {"hours": "1"}})
        self.assertEqual((a["ok"], a["status"]), (False, 403), a)
        self.assertEqual(code, 0)
        self.set_cap("off")
        self.assertEqual(self.remote({"verb": "controls-show"})[1]["status"], 403)

    def test_actions_cap_refuses_full_verbs(self):
        self.set_cap("actions")
        for verb, args in (("append-step", {"text": "{rung:sonnet-high est:5m tok:1M} x. Verify: true"}),
                           ("control", {"op": "set", "key": "PAUSE_SECONDS", "value": "45"}),
                           ("queue-program", {})):
            a = self.remote({"verb": verb, "args": args})[1]
            self.assertEqual((a["ok"], a["status"]), (False, 403), (verb, a))
        a = self.remote({"verb": "controls-show"})[1]
        self.assertTrue(a["ok"], a)
        self.assertEqual(a["result"]["platform"], self.pid_new)

    def test_schedule_show_read_verb(self):
        """S037: the hub page's Schedule list reads the remote's own GET /api/schedule view."""
        self.set_cap("actions")
        a = self.remote({"verb": "schedule-show"})[1]
        self.assertTrue(a["ok"], a)
        self.assertEqual(a["result"]["platform"], self.pid_new)
        self.assertIsInstance(a["result"]["rules"], list)
        self.assertIn("running", a["result"]["scheduler"])
        self.set_cap("off")
        self.assertEqual(self.remote({"verb": "schedule-show"})[1]["status"], 403)

    def test_pause_and_release_through_controls_with_hub_audit(self):
        self.set_cap("actions")
        a = self.remote({"verb": "pause", "args": {"hours": "2", "reason": "from hub"}})[1]
        self.assertTrue(a["ok"], a)
        last = self.audit()[-1]
        self.assertEqual((last["src"], last["actor"]), ("hub", "hub:hubbox:abc123"), last)
        self.assertTrue(self.remote({"verb": "release"})[1]["ok"])
        row = self.remote_log()[-1]
        self.assertEqual((row["verb"], row["platform"], row["client"], row["actor"], row["status"]),
                         ("release", self.pid_new, "192.0.2.7", "hub:hubbox:abc123", 200))
        self.assertNotIn("from hub", json.dumps(self.remote_log()))  # no argument text in the remote log

    def test_full_cap_settings_change_and_append_step(self):
        self.set_cap("full")
        a = self.remote({"verb": "control", "args": {"op": "set", "key": "PAUSE_SECONDS", "value": "45"}})[1]
        self.assertTrue(a["ok"], a)
        last = self.audit()[-1]
        self.assertIn("PAUSE_SECONDS", json.dumps(last))
        self.assertEqual(last["src"], "hub")
        a = self.remote({"verb": "append-step",
                         "args": {"text": "{rung:sonnet-high est:5m tok:1M} from the hub. Verify: true"}})[1]
        self.assertTrue(a["ok"], a)
        self.assertIn("from the hub", (self.new / "loopster" / "TASKS.md").read_text(encoding="utf-8"))
        self.assertEqual(self.audit()[-1]["src"], "hub")
        a = self.remote({"verb": "control", "args": {"op": "set", "key": "NOT_A_KEY", "value": "1"}})[1]
        self.assertEqual(a["status"], 400, a)

    def test_malformed_oversized_unknown(self):
        self.set_cap("full")
        self.assertEqual(self.remote({}, raw=b"{not json")[1]["status"], 400)
        self.assertEqual(self.remote({}, raw=b"[1, 2]")[1]["status"], 400)
        self.assertEqual(self.remote({}, raw=b"\xff\xfe")[1]["status"], 400)
        big = json.dumps({"remote_action": 1, "pad": "x" * (hub.REQUEST_MAX + 10)}).encode()
        self.assertEqual(self.remote({}, raw=big)[1]["status"], 413)
        for req in ({"verb": "rm-rf"}, {"verb": "chat"}, {"verb": "token-rotate"}, {"verb": "policy"},
                    {"verb": "pause", "extra": 1}, {"verb": "pause", "remote_action": 2},
                    {"verb": "pause", "rid": "x; id"}, {"verb": "pause", "actor": "web:abc"},
                    {"verb": "pause", "args": ["hours", "1"]}):
            a = self.remote(req)[1]
            self.assertEqual((a["ok"], a["status"]), (False, 400), (req, a))
        a = self.remote({"verb": "release", "platform": "nope-000000"})[1]
        self.assertEqual(a["status"], 404, a)
        a = self.remote({"verb": "release"}, cmd="python3 -B x/server.py --dump")[1]
        self.assertEqual(a["status"], 400, a)  # a forced command other than --remote-action

    def test_injection_attempts_refused_before_any_child(self):
        self.set_cap("full")
        before = len(self.audit())
        for bad in INJECT:
            for verb, args, confirm in (("pause", {"hours": bad}, None), ("pause", {"until": bad}, None),
                                        ("kill", {"step": bad, "mode": "retry"}, bad),
                                        ("schedule-add", {"kind": "pause-at", "args": [bad]}, None),
                                        ("schedule-cancel", {"id": bad}, None),
                                        ("control", {"op": "set", "key": bad, "value": "1"}, None),
                                        ("defer", {"step": bad}, bad)):
                req = {"verb": verb, "args": args}
                if confirm is not None:
                    req["confirm"] = confirm
                a = self.remote(req)[1]
                self.assertEqual((a["ok"], a["status"]), (False, 400), (verb, bad, a))
        self.assertEqual(len(self.audit()), before)


class ChatSendRemoteTest(RemoteBase):
    """The machine side of `chat-send` (HUB-REMOTE § 3.2): its own cap, the chat rules of its local route, the
    hub's actor in its chat log, audit lines with the target kind and length only."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        fake_claude(cls)

    def setUp(self):
        self.set_cap("full")

    def tearDown(self):
        self.set_cap(None)

    def chat(self, target, text, **kw):
        return self.remote({"verb": "chat-send", "args": {"target": target, "text": text}}, **kw)[1]

    def test_each_target_and_the_audit(self):
        a = self.chat("note:S002", "hub note one")
        self.assertTrue(a["ok"], a)
        self.assertEqual(a["result"]["target"], "note:S002")
        a = self.chat("bg:" + BG, "hello from the hub")
        self.assertTrue(a["ok"], a)
        self.assertEqual(a["result"]["result"], "sent")
        a = self.chat("cloud:" + CSID, "cloud words from the hub")
        self.assertTrue(a["ok"], a)
        self.assertEqual(a["result"]["result"], "sent")
        calls = claude_calls(self)
        bg = [c for c in calls if "--resume" in c["argv"]]
        self.assertEqual(bg[-1]["argv"], ["--resume", BG, "--bg", "hello from the hub"])
        cl = [c for c in calls if "--cloud" in c["argv"]]
        self.assertEqual(cl[-1]["stdin"], "cloud words from the hub")      # the cloud message only on stdin
        self.assertNotIn("cloud words", json.dumps(cl[-1]["argv"]))
        log = chat.read_log(str(self.new), n=3)
        self.assertEqual([e["actor"] for e in log], ["hub:hubbox:abc123"] * 3)
        chats = [x for x in self.audit() if x.get("kind") == "chat"]
        self.assertTrue(chats and all(x.get("src") == "hub" for x in chats[-3:]), chats)
        rows = self.remote_log()[-3:]
        self.assertEqual([r["chat"] for r in rows], [{"kind": "note", "n": 12}, {"kind": "bg", "n": 18},
                                                     {"kind": "cloud", "n": 24}])
        for words in ("hub note one", "hello from the hub", "cloud words"):
            self.assertNotIn(words, json.dumps(rows))
            self.assertNotIn(words, json.dumps(chats))

    def test_refusals_on_the_machine(self):
        n = len(claude_calls(self))
        for args, status, field in (({"target": "shell:ls", "text": "x"}, 400, "target"),
                                    ({"target": "note:S0;id", "text": "x"}, 400, "target"),
                                    ({"target": "bg:" + BG, "text": "--model x"}, 400, "text"),
                                    ({"target": "bg:" + BG, "text": ""}, 400, "text"),
                                    ({"target": "bg:" + BG, "text": "x", "extra": 1}, 400, "args"),
                                    ({"target": "bg:" + BG, "text": 5}, 400, "text"),
                                    ({"target": "channel:0123456789abcdef", "text": "x"}, 403, None)):
            a = self.remote({"verb": "chat-send", "args": args})[1]
            self.assertEqual((a["ok"], a["status"]), (False, status), (args, a))
            if field:
                self.assertEqual(a.get("field"), field, (args, a))
        self.set_cap("actions")
        self.assertEqual(self.chat("bg:" + BG, "x")["status"], 403)
        self.assertEqual(len(claude_calls(self)), n)

    def test_windows_claude_cmd_refusal_on_the_machine(self):
        # the machine's own claude is a .cmd file: a bg message with a cmd.exe character never reaches it
        n = len([c for c in claude_calls(self) if "--resume" in c["argv"]])
        a = self.chat("bg:" + BG, 'a & b', env={"LOOPSTER_CLAUDE_BIN": self.claude_cmd})
        self.assertEqual((a["ok"], a["status"], a.get("field")), (False, 400, None), a)
        self.assertIn("cmd.exe", a["error"])
        self.assertEqual(len([c for c in claude_calls(self) if "--resume" in c["argv"]]), n)


class CloudPolicyRemoteTest(RemoteBase):
    """The machine side of `cloud` and `policy-set` (HUB-REMOTE § 3.2): the local routes' code and checks, the
    hub as the audit source, `remote_control` and `channel` never changed from a hub."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        fake_claude(cls)

    def setUp(self):
        self.set_cap("full")

    def tearDown(self):
        self.set_cap(None)

    def cloud(self, args, **kw):
        return self.remote({"verb": "cloud", "args": args}, **kw)[1]

    def test_each_cloud_action(self):
        a = self.cloud({"action": "add", "ref": "session_01HubCloudAdd1", "title": "from the hub"})
        self.assertTrue(a["ok"], a)
        self.assertEqual(a["result"]["id"], "session_01HubCloudAdd1")
        e = [x for x in cloud.list_sessions() if x["id"] == "session_01HubCloudAdd1"][0]
        self.assertEqual(e["platform"], self.pid_new)                  # registered to the request's project
        a = self.cloud({"action": "send", "id": "session_01HubCloudAdd1", "message": "cloud msg from hub"})
        self.assertTrue(a["ok"], a)
        self.assertEqual([c["stdin"] for c in claude_calls(self) if "--cloud" in c["argv"]][-1],
                         "cloud msg from hub")
        a = self.cloud({"action": "new", "task": "build the hub thing", "confirm": True})
        self.assertTrue(a["ok"], a)                                     # the stand-in prints no link
        self.assertEqual([c["argv"] for c in claude_calls(self)][-1], ["--cloud", "build the hub thing"])
        a = self.cloud({"action": "remove", "id": "session_01HubCloudAdd1"})
        self.assertTrue(a["ok"], a)
        self.assertFalse([x for x in cloud.list_sessions() if x["id"] == "session_01HubCloudAdd1"])
        rows = self.remote_log()[-4:]
        self.assertEqual([r.get("cloud") for r in rows], ["add", "send", "new", "remove"])
        for words in ("cloud msg from hub", "build the hub thing", "from the hub"):
            self.assertNotIn(words, json.dumps(rows))
        clouds = [x for x in self.audit() if x.get("kind") == "cloud"]
        self.assertTrue(clouds and all(x.get("src") == "hub" for x in clouds[-4:]), clouds)
        self.assertNotIn("build the hub thing", json.dumps(clouds))

    def test_cloud_refusals(self):
        n = len(claude_calls(self))
        for args, field in (({"action": "new", "task": "x"}, "confirm"),
                            ({"action": "new", "task": "-x", "confirm": True}, "task"),
                            ({"action": "send", "id": CSID, "message": "/help"}, "message"),
                            ({"action": "rm-rf"}, "action"), ({"action": "add", "ref": 5}, "ref"),
                            ({"action": "add", "ref": "session_01x", "cmd": "id"}, "args")):
            a = self.cloud(args)
            self.assertEqual((a["ok"], a["status"], a.get("field")), (False, 400, field), (args, a))
        # the machine's own claude is a .cmd file: a task with a cmd.exe character never reaches it
        a = self.cloud({"action": "new", "task": "a & b", "confirm": True},
                       env={"LOOPSTER_CLAUDE_BIN": self.claude_cmd})
        self.assertEqual((a["ok"], a["status"]), (False, 400), a)
        self.assertIn("cmd.exe", a["error"])
        self.set_cap("actions")
        self.assertEqual(self.cloud({"action": "add", "ref": "session_01HubCloudAdd2"})["status"], 403)
        self.assertEqual(len(claude_calls(self)), n)

    def test_policy_set_and_the_machine_only_keys(self):
        a = self.remote({"verb": "policy-set", "args": {"set": {"max_active_workers": 2}}})[1]
        self.assertTrue(a["ok"], a)
        with open(self.policy, encoding="utf-8") as f:
            pol = json.load(f)
        self.assertEqual((pol.get("max_active_workers"), pol.get("remote_control")), (2, "full"))
        self.assertEqual(self.remote_log()[-1].get("keys"), ["max_active_workers"])
        for key, value in (("remote_control", "off"), ("channel", "on")):
            a = self.remote({"verb": "policy-set", "args": {"set": {key: value}}})[1]
            self.assertEqual((a["ok"], a["status"], a.get("field")), (False, 403, "set"), a)
            self.assertIn("only on the machine itself", a["error"])
            self.assertIn(key, a["error"])
        a = self.remote({"verb": "policy-set", "args": {"set": {"max_active_workers": 3, "channel": "on"}}})[1]
        self.assertEqual(a["status"], 403, a)                           # one machine-only key refuses all
        with open(self.policy, encoding="utf-8") as f:
            pol = json.load(f)
        self.assertEqual((pol.get("max_active_workers"), pol.get("remote_control")), (2, "full"))
        self.assertNotIn("channel", pol)
        for args in ({"set": {}}, {"set": {"nope": 1}}, {"set": {"priority": 1}, "x": 1}):
            a = self.remote({"verb": "policy-set", "args": args})[1]
            self.assertEqual(a["status"], 400, (args, a))


class ProblemRemoteTest(RemoteBase):
    """The machine side of `retry-now`, `resolve`, `skip`, `gate-answer` and `scheduler-start` (HUB-REMOTE
    § 3.2): its own cap (retry-now at `actions`, the rest at `full`), the local route's own checks, plain
    answers; the audit line names the step, never a reason or an answer."""

    def tearDown(self):
        self.set_cap(None)

    def run_in(self, verb, args=None, confirm=None):
        req = {"remote_action": 1, "rid": "0123456789abcdef", "verb": verb, "platform": self.pid_new,
               "args": args or {}, "actor": "hub:hubbox:abc123"}
        if confirm is not None:
            req["confirm"] = confirm
        row = {}
        code, ans = web_server._remote_run(json.dumps(req).encode(), {}, [str(self.new)], row)
        return code, ans, row

    def test_levels(self):
        self.set_cap("actions")
        code, a, _ = self.run_in("retry-now", {"step": "S001"})
        self.assertEqual(code, 400, a)                       # sent on to the machine's own check
        self.assertIn("not blocked", a["error"])
        for verb, args, confirm in (("resolve", {"step": "S001"}, None), ("skip", {"step": "S001", "reason": "x"}, "S001"),
                                    ("gate-answer", {"step": "S001", "answers": {"Q1": 1}}, None),
                                    ("scheduler-start", {}, None)):
            code, a, _ = self.run_in(verb, args, confirm)
            self.assertEqual(code, 403, (verb, a))
            self.assertIn("only runner actions", a["error"])

    def test_the_machines_own_checks(self):
        self.set_cap("full")
        for verb, args, confirm, text in (
                ("resolve", {"step": "S001"}, None, "not blocked"),
                ("skip", {"step": "S001"}, "S001", "needs --reason"),
                ("retry-now", {"step": "S001"}, None, "not blocked"),
                ("gate-answer", {"step": "S001", "answers": {"Q1": 1}}, None, "not a stage gate")):
            code, a, row = self.run_in(verb, args, confirm)
            self.assertEqual(code, 400, (verb, a))
            self.assertIn(text, a["error"])
            self.assertEqual(row.get("step"), "S001", row)
        code, a, row = self.run_in("resolve", {"step": "S001", "reason": "secret why"})
        self.assertEqual(code, 400, a)
        self.assertNotIn("secret why", json.dumps(row))       # the step id only, never a reason
        for verb, args, confirm, field in (
                ("skip", {"step": "S001", "reason": "x"}, None, "confirm"),
                ("skip", {"step": "S001", "reason": "x"}, "S002", "confirm"),
                ("resolve", {"step": "S001"}, "S001", "confirm"),
                ("resolve", {}, None, "step"),
                ("retry-now", {"step": "S001", "reason": "x"}, None, "args"),
                ("resolve", {"step": "S001", "cmd": "id"}, None, "args"),
                ("gate-answer", {"step": "S001", "answers": {"Q1; id": 1}}, None, "answers"),
                ("gate-answer", {"step": "S001", "answers": {"Q1": True}}, None, "answers"),
                ("gate-answer", {"step": "S001", "answers": {"Q1": 1}, "other": "Q2"}, None, "other"),
                ("gate-answer", {"step": "S001", "answers": {"Q1": 1}, "amend": "yes"}, None, "amend"),
                ("scheduler-start", {"now": True}, None, "args")):
            code, a, _ = self.run_in(verb, args, confirm)
            self.assertEqual((code, a.get("field")), (400, field), (verb, args, a))

    def test_scheduler_start_answers_plainly(self):
        self.set_cap("full")
        fake = self.tmp / "fake_scheduler_remote.py"
        fake.write_text("import sys\nprint('started ' + ' '.join(sys.argv[1:]))\n", encoding="utf-8")
        with mock.patch.object(web_server, "SCHEDULER_PY", str(fake)):
            code, a, row = self.run_in("scheduler-start")
        self.assertEqual(code, 200, a)
        self.assertIn("started start", a["result"]["output"])
        self.assertEqual(row["verb"], "scheduler-start")
        with mock.patch.object(web_server, "SCHEDULER_PY", str(self.tmp / "no_such_scheduler.py")):
            code, a, _ = self.run_in("scheduler-start")
        self.assertEqual(code, 409, a)                       # a plain answer, never "internal error"
        self.assertIn("scheduler", a["error"])

    def test_the_kit_points_at_its_own_scheduler(self):
        self.assertEqual(web_server.SCHEDULER_PY, os.path.join(KIT, "engine", "scheduler.py"))


class HubActionTest(RemoteBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.d = str(cls.tmp / "hub")
        os.makedirs(cls.d)
        cls.script = os.path.join(cls.d, "fake_ssh.py")
        write(cls.script, FAKE_SSH)
        cls.log = os.path.join(cls.d, "argv.log")
        cls.conf = os.path.join(cls.d, "conf.json")
        fake_claude(cls)
        cls.policies = {n: os.path.join(cls.d, n + ".policy.json") for n in ("hfull", "hact", "hoff", "hold")}
        for n, cap in (("hfull", "full"), ("hact", "actions"), ("hoff", "full"), ("hold", None)):
            if cap:
                write(cls.policies[n], json.dumps({"version": 1, "remote_control": cap}))
        write(cls.conf, json.dumps({n: {"policy": cls.policies[n], "root": str(cls.new), "pid": cls.pid_new,
                                        "cap": {"hfull": "full", "hact": "actions", "hoff": "full"}.get(n),
                                        "api": 2 if n == "hfull" else None}
                                    for n in cls.policies}))
        os.environ.update(FAKE_SSH_LOG=cls.log, FAKE_SSH_CONF=cls.conf, FAKE_LOOP_WEB=LOOPSTER_WEB)
        hosts = os.path.join(cls.d, "hosts.conf")
        write(hosts, "[hfull]\nssh = hfull\ncontrol = full\n[hact]\nssh = hact\ncontrol = full\n"
                     "[hoff]\nssh = hoff\n[hold]\nssh = hold\ncontrol = full\n"
                     "[hwin]\nssh = hwin\ncontrol = full\nos = windows\n")
        os.chmod(hosts, 0o600)
        cls.hubd = web_server.make_server(0, roots=[str(cls.new)], token=base.TOKEN, hosts=hosts,
                                        ssh=[sys.executable, "-B", cls.script])
        threading.Thread(target=cls.hubd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.hubd.shutdown()
        cls.hubd.server_close()
        super().tearDownClass()

    def hub_post(self, body, token=base.TOKEN, origin=None):
        port = self.hubd.server_address[1]
        data = json.dumps(body).encode()
        h = {"Host": "127.0.0.1:%d" % port, "Origin": origin or "http://127.0.0.1:%d" % port,
             "Content-Type": "application/json", "Content-Length": str(len(data))}
        if token:
            h["X-Loop-Token"] = token
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
        c.request("POST", "/api/hub/action", body=data, headers=h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        return r.status, json.loads(raw) if raw else None

    def act(self, host, verb, args=None, **kw):
        body = {"h": host, "p": self.pid_new, "verb": verb, "args": args or {}}
        body.update(kw)
        return self.hub_post(body)

    def ctl_calls(self):
        try:
            with open(self.log, encoding="utf-8") as f:
                return [json.loads(x) for x in f if "--remote-action" in x]
        except OSError:
            return []

    def hub_log(self):
        with open(os.path.join(os.environ["LOOPSTER_WEB_STATE"], "hub-actions.log"), encoding="utf-8") as f:
            return [json.loads(x) for x in f]

    def test_token_and_origin(self):
        n = len(self.ctl_calls())
        self.assertEqual(self.hub_post({"h": "hfull", "p": self.pid_new, "verb": "release"}, token=None)[0], 401)
        self.assertEqual(self.hub_post({"h": "hfull", "p": self.pid_new, "verb": "release"},
                                       origin="http://evil.example")[0], 403)
        self.assertEqual(len(self.ctl_calls()), n)

    def test_levels_on_the_hub(self):
        n = len(self.ctl_calls())
        self.assertEqual(self.act("hoff", "release")[0], 403)          # hub control off
        self.assertEqual(self.act("hold", "release")[0], 403)          # remote reports no cap (4.0 kit)
        code, r = self.act("hact", "append-step", {"text": "{rung:sonnet-high est:5m tok:1M} x. Verify: true"})
        self.assertEqual(code, 403, r)                                  # full verb, remote cap actions
        self.assertEqual(self.act("hfull", "chat")[0], 400)
        self.assertEqual(self.act("nope", "release")[0], 404)
        self.assertEqual(self.act("local", "release")[0], 400)
        self.assertEqual(len(self.ctl_calls()), n)                      # nothing was sent

    def test_actions_and_full_through_fake_ssh(self):
        code, r = self.act("hact", "pause", {"hours": "1", "reason": "secret reason"})
        self.assertEqual(code, 200, r)
        self.assertTrue(r["ok"])
        self.assertEqual(self.audit()[-1]["src"], "hub")
        self.assertEqual(self.act("hact", "release")[0], 200)
        code, r = self.act("hfull", "append-step", {"text": "{rung:sonnet-high est:5m tok:1M} hub two. Verify: true"})
        self.assertEqual(code, 200, r)
        self.assertIn("hub two", (self.new / "loopster" / "TASKS.md").read_text(encoding="utf-8"))
        code, r = self.act("hfull", "control", {"op": "set", "key": "PAUSE_SECONDS", "value": "50"})
        self.assertEqual(code, 200, r)
        code, r = self.act("hfull", "control", {"op": "set", "key": "NOT_A_KEY", "value": "1"})
        self.assertEqual(code, 400, r)                                  # the remote's own check answered
        calls = self.ctl_calls()
        for argv in calls:
            self.assertEqual(argv[-1], hub.POSIX_CTL_CMD)
            self.assertNotIn("secret reason", json.dumps(argv))
            self.assertIn('IdentityFile="%s"' % os.path.expanduser(hub.CTL_KEY_PATH), argv)
        log = self.hub_log()
        self.assertEqual([(x["host"], x["verb"]) for x in log[-5:]],
                         [("hact", "pause"), ("hact", "release"), ("hfull", "append-step"), ("hfull", "control"),
                          ("hfull", "control")])
        self.assertTrue(all(x["actor"].startswith("hub:") and x["actor"].endswith(":admin") for x in log[-5:]))
        self.assertNotIn("secret reason", json.dumps(log))
        self.assertNotIn("hub two", json.dumps(log))

    def test_new_verbs_need_a_4_12_machine(self):
        # an older machine (no remote_api in its dump) is never sent a 4.12 verb: the hub answers plainly
        n = len(self.ctl_calls())
        code, r = self.act("hact", "retry-now", {"step": "S001"})
        self.assertEqual(code, 409, r)
        self.assertIn("Needs Loopster 4.12 on hact", r["error"])
        self.assertEqual(self.act("hact", "pause", {"hours": "1"})[0], 200)  # today's verbs still go
        self.assertEqual(len(self.ctl_calls()), n + 1)
        self.act("hact", "release")

    def test_new_verbs_by_level_on_the_hub(self):
        n = len(self.ctl_calls())
        for verb in ("resolve", "skip", "gate-answer", "scheduler-start", "chat-send", "cloud", "policy-set"):
            args = {"chat-send": {"target": "note", "text": "x"}, "cloud": {"action": "add", "ref": "x"},
                    "policy-set": {"set": {"priority": 1}}, "resolve": {"step": "S001"},
                    "skip": {"step": "S001", "reason": "x"},
                    "gate-answer": {"step": "S001", "answers": {"Q1": 1}}}.get(verb, {})  # args are checked first
            kw = {"confirm": "S001"} if verb == "skip" else {}
            self.assertEqual(self.act("hoff", verb, args, **kw)[0], 403, verb)    # hub control off
        self.assertEqual(len(self.ctl_calls()), n)
        code, r = self.act("hfull", "retry-now", {"step": "S001"})   # a 4.12 machine at full: sent
        self.assertNotEqual(code, 409, r)
        self.assertEqual(len(self.ctl_calls()), n + 1)

    def test_problem_verbs_checked_on_the_hub(self):
        n = len(self.ctl_calls())
        for verb, args, confirm, field in (
                ("skip", {"step": "S001", "reason": "x"}, None, "confirm"),
                ("resolve", {"step": "S001; id"}, None, "step"),
                ("retry-now", {"step": "S001", "kind": "pause-at"}, None, "args"),
                ("gate-answer", {"step": "S001", "answers": "Q1=1"}, None, "answers"),
                ("gate-answer", {"step": "S001", "target": "S002", "answers": {"Q1": 1}}, None, "args"),
                ("scheduler-start", {"kind": "pause-at"}, None, "args")):
            kw = {"confirm": confirm} if confirm is not None else {}
            code, r = self.act("hfull", verb, args, **kw)
            self.assertEqual((code, r.get("field")), (400, field), (verb, args, r))
        self.assertEqual(len(self.ctl_calls()), n)                       # nothing was sent
        code, r = self.act("hfull", "resolve", {"step": "S001", "reason": "secret why"})
        self.assertEqual(code, 400, r)                                   # the machine's own answer
        self.assertIn("not blocked", r["error"])
        self.assertEqual(len(self.ctl_calls()), n + 1)
        row = self.hub_log()[-1]
        self.assertEqual((row["verb"], row.get("step")), ("resolve", "S001"), row)
        self.assertNotIn("secret why", json.dumps(self.hub_log()))

    def test_chat_send_through_fake_ssh(self):
        n = len(self.ctl_calls())
        code, r = self.act("hfull", "chat-send", {"target": "cloud:" + CSID, "text": "hub secret words"})
        self.assertEqual(code, 200, r)
        self.assertEqual(r["result"]["result"], "sent")
        code, r = self.act("hfull", "chat-send", {"target": "note:S001", "text": "a note from the hub"})
        self.assertEqual(code, 200, r)                                   # a chat target is not a step id
        self.assertEqual(r["result"]["target"], "note:S001")
        calls = self.ctl_calls()[n:]
        self.assertEqual(len(calls), 2)
        self.assertNotIn("hub secret words", json.dumps(calls))         # the text only on stdin
        self.assertNotIn("a note from the hub", json.dumps(calls))
        self.assertEqual([c["stdin"] for c in claude_calls(self) if "--cloud" in c["argv"]][-1], "hub secret words")
        log = self.hub_log()[-2:]
        self.assertEqual([(x["verb"], x["chat"]) for x in log],
                         [("chat-send", {"kind": "cloud", "n": 16}), ("chat-send", {"kind": "note", "n": 19})])
        self.assertNotIn("hub secret words", json.dumps(log))
        self.assertNotIn("a note from the hub", json.dumps(log))

    def test_chat_send_checked_on_the_hub(self):
        n = len(self.ctl_calls())
        for args, field in (({"target": "shell:ls", "text": "x"}, "target"), ({"target": "bg:nope", "text": "x"}, "target"),
                            ({"target": "bg:" + BG, "text": "/help"}, "text"), ({"target": "note", "text": ""}, "text"),
                            ({"target": "note", "text": "x" * 1001}, "text"),
                            ({"target": "note", "text": "x", "cmd": "id"}, "args")):
            code, r = self.act("hfull", "chat-send", args)
            self.assertEqual((code, r.get("field")), (400, field), (args, r))
        # the Windows claude.cmd rule follows the machine's system, never the hub's
        code, r = self.act("hwin", "chat-send", {"target": "bg:" + BG, "text": "a & b"})
        self.assertEqual((code, r.get("field")), (400, "text"), r)
        self.assertIn("cmd.exe", r["error"])
        self.assertEqual(len(self.ctl_calls()), n)                       # nothing was sent
        code, r = self.act("hfull", "chat-send", {"target": "bg:" + BG, "text": "a & b"})
        self.assertEqual(code, 200, r)                                   # a posix machine takes it
        self.assertEqual(len(self.ctl_calls()), n + 1)

    def test_cloud_and_policy_through_fake_ssh(self):
        n = len(self.ctl_calls())
        code, r = self.act("hfull", "cloud", {"action": "add", "ref": "session_01HubCloudVia1", "title": "hub t"})
        self.assertEqual(code, 200, r)
        code, r = self.act("hfull", "cloud", {"action": "new", "task": "hub task words", "confirm": True})
        self.assertEqual(code, 200, r)
        code, r = self.act("hfull", "cloud", {"action": "remove", "id": "session_01HubCloudVia1"})
        self.assertEqual(code, 200, r)
        code, r = self.act("hfull", "policy-set", {"set": {"warn_usage_pct": 70}})
        self.assertEqual(code, 200, r)
        self.assertEqual(len(self.ctl_calls()), n + 4)
        self.assertNotIn("hub task words", json.dumps(self.ctl_calls()[n:]))   # the task only on stdin
        log = self.hub_log()[-4:]
        self.assertEqual([(x["verb"], x.get("cloud"), x.get("keys")) for x in log],
                         [("cloud", "add", None), ("cloud", "new", None), ("cloud", "remove", None),
                          ("policy-set", None, ["warn_usage_pct"])])
        self.assertNotIn("hub task words", json.dumps(log))

    def test_cloud_and_policy_checked_on_the_hub(self):
        n = len(self.ctl_calls())
        for verb, args, field in (("cloud", {"action": "new", "task": "x"}, "confirm"),
                                  ("cloud", {"action": "new", "task": "/x", "confirm": True}, "task"),
                                  ("cloud", {"action": "nope"}, "action"),
                                  ("cloud", {"action": "send", "id": CSID, "message": "!x"}, "message"),
                                  ("cloud", {"action": "add", "ref": "x", "shell": "id"}, "args"),
                                  ("policy-set", {"set": {"nope": 1}}, "set"),
                                  ("policy-set", {"set": "x"}, "set")):
            code, r = self.act("hfull", verb, args)
            self.assertEqual((code, r.get("field")), (400, field), (verb, args, r))
        # `cloud new` puts the task on claude's command line: the claude.cmd rule follows the machine's system
        code, r = self.act("hwin", "cloud", {"action": "new", "task": "a & b", "confirm": True})
        self.assertEqual((code, r.get("field")), (400, "task"), r)
        self.assertIn("cmd.exe", r["error"])
        for key, value in (("remote_control", "full"), ("channel", "on")):
            code, r = self.act("hfull", "policy-set", {"set": {key: value}})
            self.assertEqual((code, r.get("field")), (403, "set"), r)
            self.assertIn("only on the machine itself", r["error"])
        self.assertEqual(len(self.ctl_calls()), n)                       # nothing was sent

    def test_hub_precheck_injection(self):
        n = len(self.ctl_calls())
        for bad in INJECT:
            self.assertEqual(self.act("hfull", "kill", {"step": bad, "mode": "retry"}, confirm=bad)[0], 400, bad)
            self.assertEqual(self.act("hfull", "pause", {"hours": bad})[0], 400, bad)
            self.assertIn(self.act("hfull", "release", p=bad)[0], (400, 404), bad)  # not one of its platforms
        self.assertEqual(len(self.ctl_calls()), n)

    def test_draft_submit_target_reaches_remote(self):
        # the editor's targets (queue, running, queued:<file>) are not step or phase ids (S037c)
        n = len(self.ctl_calls())
        st, ans = self.act("hfull", "draft-submit", {"d": "0123456789abcdef", "rev": 1, "target": "queue"})
        self.assertNotEqual(ans.get("field"), "target", ans)
        self.assertEqual(len(self.ctl_calls()), n + 1)
        for bad in ("queue;id", "queued:../x", "S001"):
            st, ans = self.act("hfull", "draft-submit", {"d": "0123456789abcdef", "rev": 1, "target": bad})
            self.assertEqual((st, ans.get("field")), (400, "target"), bad)
        self.assertEqual(len(self.ctl_calls()), n + 1)
        self.assertEqual(self.act("hfull", "control", {"op": "x", "target": "queue"})[0], 400)  # elsewhere still a step or phase

    def test_busy_host_409(self):
        gate = self.hubd.hub_actions
        gate.acquire("hfull")
        try:
            self.assertEqual(self.act("hfull", "release")[0], 409)
        finally:
            gate.release("hfull")

    def test_card_shows_levels(self):
        port = self.hubd.server_address[1]
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
        c.request("GET", "/api/hub/hosts", headers={"Host": "127.0.0.1:%d" % port})
        cards = {h["name"]: h for h in json.loads(c.getresponse().read())["hosts"]}
        c.close()
        self.assertEqual({n: cards[n]["level"] for n in ("hfull", "hact", "hoff", "hold")},
                         {"hfull": "full", "hact": "actions", "hoff": "off", "hold": "off"})
        self.assertEqual(cards["hold"]["remote_control"], None)


class ControlKeyTest(unittest.TestCase):
    def test_key_control_prints_forced_lines_and_warning(self):
        if os.name == "nt":
            self.skipTest("POSIX shell stand-in for ssh-keygen")
        import tempfile
        d = tempfile.mkdtemp(prefix="loop-hub-key-")
        self.addCleanup(__import__("shutil").rmtree, d, True)
        keygen = os.path.join(d, "ssh-keygen")
        write(keygen, "#!/bin/sh\nf=\"\"; c=\"\"; while [ $# -gt 0 ]; do [ \"$1\" = -f ] && f=$2; "
                      "[ \"$1\" = -C ] && c=$2; shift; done\n"
                      "echo PRIVATE > \"$f\"; echo \"ssh-ed25519 AAAAC3Nza1 $c\" > \"$f.pub\"\n")
        os.chmod(keygen, 0o755)
        key = os.path.join(d, "keys", "ctl")
        done = subprocess.run([sys.executable, "-B", os.path.join(KIT, "engine", "hub.py"), "key", "--control",
                               "--key", key], env=dict(os.environ, LOOPSTER_HUB_SSH_KEYGEN=keygen),
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('command="python3 -B ~/.claude/loop-kit/web/loop_web.py --remote-action",restrict '
                      'ssh-ed25519 AAAAC3Nza1 loop-hub-ctl', done.stdout)
        self.assertIn('--remote-action",restrict', done.stdout.split("Windows remote")[1])
        self.assertIn("control_identity = %s" % key, done.stdout)
        self.assertIn("can run code", done.stdout)
        self.assertIn("remote_control", done.stdout)
        self.assertNotIn("PRIVATE", done.stdout)
        self.assertTrue(time.time())


if __name__ == "__main__":
    unittest.main()
