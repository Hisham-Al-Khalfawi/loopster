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

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_controls_api as base  # noqa: E402
from test_model import write  # noqa: E402

web_server = base.web_server
KIT = str(base.KIT)
sys.path.insert(0, os.path.join(KIT, "engine"))
import hub  # noqa: E402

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
        for v in ("chat", "policy", "token-rotate", "scheduler-start", "accounts", "cloud", "rm", ""):
            self.assertIsNone(hub.verb_level(v), v)
        self.assertTrue(hub.verb_allowed("pause", "actions"))
        self.assertFalse(hub.verb_allowed("append-step", "actions"))
        self.assertFalse(hub.verb_allowed("pause", "off"))
        self.assertTrue(hub.verb_allowed("append-step", "full"))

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
        self.assertEqual(argv[argv.index("-i") + 1], os.path.expanduser("~/.ssh/ctl"))  # never the dump key
        self.assertNotIn(os.path.expanduser("~/.ssh/dumpkey"), argv)
        argv = hub.action_argv(dict(h, control_identity=None, os="windows"), ssh=["ssh"])
        self.assertEqual(argv[-1], hub.WINDOWS_CTL_CMD)
        self.assertEqual(argv[argv.index("-i") + 1], os.path.expanduser(hub.CTL_KEY_PATH))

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

    def remote(self, req, raw=None, cmd=None):
        """Run `--remote-action` as the forced command would: (exit code, answer object)."""
        if raw is None:
            r = {"remote_action": 1, "rid": "0123456789abcdef", "platform": self.pid_new, "args": {},
                 "actor": "hub:hubbox:abc123"}
            r.update(req)
            raw = json.dumps(r).encode()
        env = dict(os.environ, SSH_CONNECTION="192.0.2.7 50000 192.0.2.8 22")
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
        for req in ({"verb": "rm-rf"}, {"verb": "chat"}, {"verb": "scheduler-start"}, {"verb": "policy"},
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
        cls.policies = {n: os.path.join(cls.d, n + ".policy.json") for n in ("hfull", "hact", "hoff", "hold")}
        for n, cap in (("hfull", "full"), ("hact", "actions"), ("hoff", "full"), ("hold", None)):
            if cap:
                write(cls.policies[n], json.dumps({"version": 1, "remote_control": cap}))
        write(cls.conf, json.dumps({n: {"policy": cls.policies[n], "root": str(cls.new), "pid": cls.pid_new,
                                        "cap": {"hfull": "full", "hact": "actions", "hoff": "full"}.get(n)}
                                    for n in cls.policies}))
        os.environ.update(FAKE_SSH_LOG=cls.log, FAKE_SSH_CONF=cls.conf, FAKE_LOOP_WEB=LOOPSTER_WEB)
        hosts = os.path.join(cls.d, "hosts.conf")
        write(hosts, "[hfull]\nssh = hfull\ncontrol = full\n[hact]\nssh = hact\ncontrol = full\n"
                     "[hoff]\nssh = hoff\n[hold]\nssh = hold\ncontrol = full\n")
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
            self.assertIn(os.path.expanduser(hub.CTL_KEY_PATH), argv)
        log = self.hub_log()
        self.assertEqual([(x["host"], x["verb"]) for x in log[-5:]],
                         [("hact", "pause"), ("hact", "release"), ("hfull", "append-step"), ("hfull", "control"),
                          ("hfull", "control")])
        self.assertTrue(all(x["actor"].startswith("hub:") and x["actor"].endswith(":admin") for x in log[-5:]))
        self.assertNotIn("secret reason", json.dumps(log))
        self.assertNotIn("hub two", json.dumps(log))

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
