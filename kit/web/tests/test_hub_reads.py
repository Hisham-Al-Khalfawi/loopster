"""Remote reads on the machine (HUB-REMOTE.md § 2.1, § 6.4): the summary says what the machine can answer
(`remote_api`, `forced`, `live_view` per row), the strict scope parser, the level answer below `view`, the
`remote-reads.log` rate, and the dump writes nothing in the project."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(KIT, "engine"))
sys.path.insert(0, HERE)
import hub  # noqa: E402
import server as web_server  # noqa: E402
from test_model import BETA, rec, write  # noqa: E402


def git(root, *args):
    subprocess.run(["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "commit.gpgsign=false"] + list(args), check=True, capture_output=True)


SSH_ENV = {"SSH_CONNECTION": "192.0.2.7 50000 192.0.2.1 22"}


class ReadsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="loop-hub-reads-")
        root = cls.root = os.path.realpath(os.path.join(cls.tmp, "plat"))
        lp = os.path.join(root, "loopster")
        write(os.path.join(lp, "runner.sh"), "#!/bin/bash\n")
        write(os.path.join(lp, "TASKS.md"), BETA)
        write(os.path.join(lp, "models.conf"), "LOOPSTER_LIVE_VIEW=on\n")
        write(os.path.join(lp, "metrics.jsonl"), json.dumps(rec("x-beta", "S001", "done", 120, 50, "haiku-low")) + "\n")
        write(os.path.join(lp, "loopster.log"), "[2026-11-02 09:00:00 UTC] step done: S001 [x-beta]\n")
        git(root, "init", "-q")
        git(root, "add", "loopster")
        git(root, "commit", "-q", "-m", "chore(loopster): start program x-beta")
        cls.pid = web_server.platform_id(root)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="loop-hub-reads-state-")
        self.addCleanup(shutil.rmtree, self.state, True)
        p = mock.patch.dict(os.environ, {"LOOPSTER_WEB_STATE": self.state})
        p.start()
        self.addCleanup(p.stop)
        self.cap = "off"
        c = mock.patch.object(web_server, "remote_cap", lambda: self.cap)
        c.start()
        self.addCleanup(c.stop)

    def run_dump(self, args=(), env=None):
        out = io.StringIO()
        code = web_server.dump(list(args), [self.root], out=out, env=dict(env or {}), stdin=io.BytesIO(b""))
        return code, json.loads(out.getvalue().splitlines()[0])  # a follow stream: its first frame

    def forced(self, scope):
        return dict(SSH_ENV, SSH_ORIGINAL_COMMAND=hub.POSIX_CMD + (" " + scope if scope else ""))

    def reads_log(self):
        try:
            with open(os.path.join(self.state, "remote-reads.log"), encoding="utf-8") as f:
                return [json.loads(x) for x in f]
        except OSError:
            return []

    def tree_state(self):
        out = {}
        for d, _dirs, fs in os.walk(self.root):
            for f in fs:
                p = os.path.join(d, f)
                out[os.path.relpath(p, self.root)] = os.stat(p).st_mtime_ns
        return out

    # -- the summary says what the machine can answer
    def test_summary_keys(self):
        code, obj = self.run_dump(env=self.forced("summary"))
        self.assertEqual(code, 0)
        self.assertEqual(obj["remote_api"], 2)
        self.assertIs(obj["forced"], True)
        row = [r for r in obj["platforms"] if r["id"] == self.pid][0]
        self.assertIs(row["live_view"], True)
        # no forced command (the key logs in without its limits): forced false
        _code, obj = self.run_dump(["summary"], env=SSH_ENV)
        self.assertIs(obj["forced"], False)
        # the hub keeps the new keys, and drops wrong shapes
        kept = hub.check_dump(obj)
        self.assertEqual((kept["remote_api"], kept["forced"]), (2, False))
        self.assertEqual(kept["os"], "windows" if os.name == "nt" else "posix")  # the machine's system (chat rule)
        self.assertIs([r for r in kept["platforms"] if r["id"] == self.pid][0]["live_view"], True)
        bad = dict(obj, remote_api="9; id", forced="yes", os="beos; id",
                   platforms=[dict(obj["platforms"][0], live_view="on")])
        kept = hub.check_dump(bad)
        self.assertNotIn("remote_api", kept)
        self.assertNotIn("forced", kept)
        self.assertNotIn("os", kept)
        self.assertNotIn("live_view", kept["platforms"][0])
        # an older machine: absent stays absent
        old = {k: v for k, v in obj.items() if k not in ("remote_api", "forced")}
        self.assertNotIn("remote_api", hub.check_dump(old))

    def test_live_view_off(self):
        with mock.patch.object(web_server.Platform, "live_view", lambda self: False):
            _code, obj = self.run_dump()
        self.assertIs([r for r in obj["platforms"] if r["id"] == self.pid][0]["live_view"], False)

    # -- the strict scope parser
    def test_scope_parser(self):
        S = web_server.dump_scope
        f = lambda c: {"SSH_ORIGINAL_COMMAND": hub.POSIX_CMD + c}  # noqa: E731
        self.assertEqual(S([], {}), ("summary", None))
        self.assertEqual(S([], f(" summary")), ("summary", None))
        self.assertEqual(S([], f("")), ("summary", None))
        self.assertEqual(S([], f(" platform a-1")), ("platform", "a-1"))
        self.assertEqual(S([], {"SSH_ORIGINAL_COMMAND": hub.WINDOWS_CMD + " platform a-1"}), ("platform", "a-1"))
        self.assertEqual(S([], f(" get /api/live p=a-1 n=20")), ("get", ["/api/live", "p=a-1", "n=20"]))
        self.assertEqual(S(["get", "/api/sessions", "all=1"], {}), ("get", ["/api/sessions", "all=1"]))
        self.assertEqual(S([], f(" sessions all")), ("sessions", ["all"]))
        self.assertEqual(S([], f(" follow a-1 x-beta/S001")), ("follow", ["a-1", "x-beta/S001"]))
        for junk in (" platform x; id", " platform $(id)", " platform x y", " tree x", " get", " get live",
                     " get /api/live p=a b=`id`", " get /api/live q=a=b", " sessions some", " follow",
                     " follow a-1 ../x", " get /api/" + "x" * 300, " summary\nid", " get /api/live p=é"):
            self.assertEqual(S([], f(junk))[0], "bad", repr(junk))
        self.assertEqual(S(["platform", "a b"], {})[0], "bad")
        # a command without --dump (a stray login) gets the summary, as before
        self.assertEqual(S([], {"SSH_ORIGINAL_COMMAND": "bash -i"}), ("summary", None))

    def test_bad_scope_answer(self):
        self.cap = "full"
        code, obj = self.run_dump(env=self.forced("get /api/live p=a;id"))
        self.assertEqual(code, 2)
        self.assertEqual(obj["error"], "scope")
        self.assertNotIn("platforms", obj)
        self.assertEqual(obj["remote_api"], 2)
        self.assertEqual(self.reads_log(), [])

    # -- the level answer below view
    def test_level_answer(self):
        for kind in ("get /api/live p=a-1", "sessions", "follow a-1"):
            for cap in ("off",):
                self.cap = cap
                code, obj = self.run_dump(env=self.forced(kind))
                self.assertEqual(code, 2, kind)
                self.assertEqual((obj["error"], obj["needs"]), ("level", "view"), kind)
                self.assertNotIn("platforms", obj)
        self.assertEqual(self.reads_log(), [])
        # summary and platform need no level
        self.assertEqual(self.run_dump(env=self.forced("summary"))[0], 0)
        self.assertEqual(self.run_dump(env=self.forced("platform " + self.pid))[0], 0)
        # at view and above the level answer is gone
        for cap in ("view", "actions", "full"):
            self.cap = cap
            _code, obj = self.run_dump(env=self.forced("sessions"))
            self.assertNotEqual(obj.get("error"), "level", cap)

    # -- remote-reads.log and its rate
    def test_reads_log_rate(self):
        self.cap = "view"
        t = [1_800_000_000]
        with mock.patch.object(web_server.time, "time", lambda: t[0]):
            self.run_dump(env=self.forced("follow " + self.pid))
            self.run_dump(env=self.forced("follow " + self.pid))       # same kind, same client: no line
            self.run_dump(env=self.forced("sessions"))                 # another kind: a line
            other = dict(self.forced("sessions"), SSH_CONNECTION="198.51.100.4 1 2 3")
            self.run_dump(env=other)                                    # another client: a line
            t[0] += 599
            self.run_dump(env=self.forced("follow " + self.pid))       # still inside 10 minutes
            t[0] += 2
            self.run_dump(env=self.forced("follow " + self.pid))       # 10 minutes later: a line
            self.run_dump(env=self.forced("summary"))                  # the summary is not a view read
        log = self.reads_log()
        self.assertEqual([(r["kind"], r["client"]) for r in log],
                         [("follow", "192.0.2.7"), ("sessions", "192.0.2.7"), ("sessions", "198.51.100.4"),
                          ("follow", "192.0.2.7")])
        self.assertEqual(log[0]["platform"], self.pid)
        self.assertIsNone(log[1]["platform"])
        for r in log:
            self.assertEqual(set(r), {"t", "client", "kind", "platform"})
        with open(os.path.join(self.state, "remote-reads.log"), encoding="utf-8") as f:
            self.assertNotIn("x-beta/", f.read())  # never the query text
        if os.name != "nt":
            self.assertEqual(os.stat(os.path.join(self.state, "remote-reads.log")).st_mode & 0o777, 0o600)

    # -- one read route (HUB-REMOTE.md § 2.1, § 2.2)
    def get(self, scope, cap="view"):
        self.cap = cap
        return self.run_dump(env=self.forced("get " + scope))

    def test_read_table(self):
        T = hub.REMOTE_READS
        for route, (level, perm, cap, cache) in T.items():
            self.assertIn(route, web_server.ROUTES, route)
            self.assertIn(level, hub.LEVELS, route)
            self.assertTrue(perm is None or isinstance(perm, str), route)
            self.assertTrue(0 < cap <= 1024 * 1024, route)
            self.assertTrue(cache > 0, route)
        for never in ("/api/tokens", "/api/token/me", "/api/permissions", "/api/config", "/api/channel/poll",
                      "/events", "/api/hub/hosts", "/api/hub/platform"):
            self.assertNotIn(never, T)
        self.assertEqual(T["/api/live"][1], "view.live")
        self.assertEqual(T["/api/chat"][1:3], ("chat.view", 512 * 1024))
        self.assertEqual(T["/api/sessions/events"][1:3], ("sessions.view", 256 * 1024))

    def test_get_level_gate(self):
        code, obj = self.get("/api/step-reports p=" + self.pid, cap="off")
        self.assertEqual((code, obj["error"], obj["needs"]), (2, "level", "view"))
        self.assertNotIn("answer", obj)
        for cap in ("view", "actions", "full"):
            code, obj = self.get("/api/step-reports p=" + self.pid, cap=cap)
            self.assertEqual((code, obj["status"]), (0, 200), cap)
            self.assertEqual((obj["scope"], obj["route"], obj["remote_api"]), ("get", "/api/step-reports", 2))
            self.assertIn("reports", obj["answer"])
            self.assertNotIn("platforms", obj)  # a get is not the summary
        self.assertEqual([(r["kind"], r["platform"]) for r in self.reads_log()], [("get", self.pid)])

    def test_get_unknown_route(self):
        for route in ("/api/tokens", "/api/config", "/api/token/me", "/api/nothing", "/api/hub/hosts"):
            code, obj = self.get(route + " p=" + self.pid, cap="full")
            self.assertEqual((code, obj["error"]), (2, "route"), route)
            self.assertNotIn("answer", obj)
        self.assertEqual(self.reads_log(), [])

    def test_get_answer_cap(self):
        with mock.patch.dict(hub.REMOTE_READS, {"/api/step-reports": ("view", None, 10, 10)}):
            code, obj = self.get("/api/step-reports p=" + self.pid)
        self.assertEqual((code, obj["error"], obj["cap"]), (2, "cap", 10))
        self.assertNotIn("answer", obj)

    def test_get_route_errors(self):
        code, obj = self.get("/api/step-report p=" + self.pid)  # program and step missing: the route's own 400
        self.assertEqual((code, obj["status"]), (2, 400))
        self.assertIn("error", obj["answer"])
        code, obj = self.get("/api/controls p=nope-123")
        self.assertEqual((code, obj["status"]), (2, 404))
        code, obj = self.get("/api/controls p=%s p=x" % self.pid)  # a repeated key: the route's 400, no crash
        self.assertEqual((code, obj["status"]), (2, 400))

    def test_get_live_gate(self):
        code, obj = self.get("/api/live-follow p=" + self.pid)
        self.assertEqual((code, obj["status"]), (0, 200))
        with mock.patch.object(web_server.Platform, "live_view", lambda self: False):
            for route in ("/api/live-follow", "/api/live", "/api/live-history"):
                code, obj = self.get(route + " p=%s program=x-beta step=S001" % self.pid)
                self.assertEqual((code, obj["status"]), (2, 404), route)
                self.assertIn("LOOPSTER_LIVE_VIEW", obj["answer"]["error"])

    # -- the platform bundle's extras at view (HUB-REMOTE § 2.1)
    def test_platform_extras(self):
        extras = ("controls", "schedule", "problems", "gates", "step_reports", "policy")
        code, obj = self.run_dump(["platform", self.pid], env=self.forced("platform " + self.pid))
        self.assertEqual(code, 0)
        for k in ("snapshot", "tree", "log"):
            self.assertIn(k, obj)
        for k in extras:
            self.assertNotIn(k, obj, k)  # below view: today's bundle only, and not logged
        self.assertEqual(self.reads_log(), [])
        for cap in ("view", "actions", "full"):
            self.cap = cap
            code, obj = self.run_dump(["platform", self.pid], env=self.forced("platform " + self.pid))
            self.assertEqual(code, 0, cap)
            for k in extras:
                self.assertIsInstance(obj.get(k), dict, (cap, k))
            self.assertIn("reports", obj["step_reports"])
        self.assertEqual([(r["kind"], r["platform"]) for r in self.reads_log()], [("platform", self.pid)])
        # the hub keeps the extras only in a platform dump and only as objects
        kept = hub.check_dump(obj, "platform")
        for k in extras:
            self.assertIsInstance(kept[k], dict, k)
        kept = hub.check_dump(dict(obj, controls="x", gates=[1]), "platform")
        self.assertNotIn("controls", kept)
        self.assertNotIn("gates", kept)
        summary = {k: v for k, v in obj.items() if k not in ("snapshot", "tree", "log")}
        kept = hub.check_dump(summary)
        for k in extras:
            self.assertNotIn(k, kept, k)
        # an extra the machine cannot answer (or too large) is left out, the bundle still answers
        with mock.patch.dict(hub.REMOTE_READS, {"/api/policy": ("view", None, 10, 15)}):
            code, obj = self.run_dump(["platform", self.pid])
        self.assertEqual(code, 0)
        self.assertNotIn("policy", obj)
        self.assertIn("controls", obj)

    def test_get_nothing_written(self):
        before = self.tree_state()
        for route in hub.REMOTE_READS:
            self.get("%s p=%s program=x-beta step=S001" % (route, self.pid))
        self.assertEqual(self.tree_state(), before)


    # -- nothing written in the project
    def test_nothing_written(self):
        before = self.tree_state()
        for cap in ("off", "view"):
            self.cap = cap
            for scope in ("summary", "platform " + self.pid, "sessions", "get /api/live p=" + self.pid, "bad;"):
                self.run_dump(env=self.forced(scope))
        self.assertEqual(self.tree_state(), before)


# -- the hub serves a remote project's reads (HUB-REMOTE § 2.2, § 2.4)
FAKE_SSH = r"""
import json, os, sys, time
cmd = sys.argv[-1]
with open(os.environ["HUB_GET_LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps(cmd) + "\n")
with open(os.environ["HUB_GET_CONF"], encoding="utf-8") as f:
    conf = json.load(f)
words = cmd.split("--dump", 1)[1].split()
kind = words[0]
ans = conf.get(kind)
if kind == "get" and ans is None:
    ans = {"dump": 1, "remote_api": 2, "scope": "get", "route": words[1], "status": 200,
           "answer": {"route": words[1], "args": words[2:]}}
time.sleep(conf.get("sleep_" + kind, 0))
sys.stdout.write(json.dumps(ans))
sys.exit(conf.get("code_" + kind, 0))
"""
PID = "plat-1a2b3c"


def summary(**kw):
    d = {"dump": 1, "kit_version": "4.12.0", "host_label": "h1", "generated": 1, "tz": "UTC",
         "platforms": [{"id": PID, "name": "plat"}], "remote_control": "view", "remote_api": 2, "forced": True}
    d.update(kw)
    return {k: v for k, v in d.items() if v is not None}


class HubGetTest(unittest.TestCase):
    """GET /api/hub/get on a hub with a stand-in ssh that counts its calls, and scoped tokens."""

    def setUp(self):
        import http.client  # noqa: F401
        import tokens
        import threading
        self.d = tempfile.mkdtemp(prefix="loop-hub-get-")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.log, self.conf = os.path.join(self.d, "calls.log"), os.path.join(self.d, "conf.json")
        script = os.path.join(self.d, "fake_ssh.py")
        write(script, FAKE_SSH)
        self.configure()
        p = mock.patch.dict(os.environ, {"HUB_GET_LOG": self.log, "HUB_GET_CONF": self.conf,
                                         "LOOPSTER_WEB_STATE": os.path.join(self.d, "state"),
                                         "LOOPSTER_HOME": os.path.join(self.d, "home")})
        p.start()
        self.addCleanup(p.stop)
        hosts = os.path.join(self.d, "hosts.conf")
        write(hosts, "[h1]\nssh = h1\ncontrol = view\n[h2]\nssh = h2\ncontrol = off\n")
        if os.name != "nt":
            os.chmod(hosts, 0o600)
        self.admin = "t0ken-for-hub-get-tests-" + "g" * 20
        tpath = os.path.join(self.d, "tokens.json")
        self.store = tokens.Store(tpath)
        self.httpd = web_server.make_server(0, roots=[], token=self.admin, hosts=hosts,
                                            ssh=[sys.executable, "-B", script], tokens_path=tpath)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def configure(self, **conf):
        conf.setdefault("summary", summary())
        write(self.conf, json.dumps(conf))

    def token(self, *perms):
        return self.store.create("t%d" % len(perms) + "x".join(p.replace(".", "") for p in perms)[:20],
                                 list(perms))[1]

    def calls(self, kind=None):
        try:
            with open(self.log, encoding="utf-8") as f:
                cmds = [json.loads(x) for x in f]
        except OSError:
            return []
        return [c for c in cmds if kind is None or c.split("--dump", 1)[1].split()[0] == kind]

    def get(self, h, path, token=True):
        import http.client
        from urllib.parse import quote
        port = self.httpd.server_address[1]
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
        head = {"Host": "127.0.0.1:%d" % port}
        if token:
            head["X-Loop-Token"] = self.admin if token is True else token
        url = path if h is None else "/api/hub/get?h=%s&path=%s" % (h, quote(path, safe=""))
        c.request("GET", url, headers=head)
        r = c.getresponse()
        raw = r.read()
        c.close()
        return r.status, json.loads(raw) if raw else None

    def test_answer_cached_per_key(self):
        st, body = self.get("h1", "/api/step?p=%s&id=S001" % PID)
        self.assertEqual((st, body), (200, {"route": "/api/step", "args": ["p=" + PID, "id=S001"]}))
        self.assertEqual(len(self.calls("get")), 1)
        self.assertTrue(self.calls("get")[0].endswith("--dump get /api/step p=%s id=S001" % PID))
        self.assertEqual(self.get("h1", "/api/step?p=%s&id=S001" % PID)[0], 200)
        self.assertEqual(len(self.calls("get")), 1, "a second read within the cache time uses no ssh")
        self.assertEqual(self.get("h1", "/api/step?p=%s&id=S002" % PID)[0], 200)
        self.assertEqual(len(self.calls("get")), 2, "another key reads again")

    def test_same_key_at_once_is_one_read(self):
        import threading
        self.configure(sleep_get=0.6)
        out = []
        ts = [threading.Thread(target=lambda: out.append(self.get("h1", "/api/timeline?p=" + PID)[0]))
              for _ in range(3)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(out, [200, 200, 200])
        self.assertEqual(len(self.calls("get")), 1)

    def test_older_machine(self):
        self.configure(summary=summary(remote_api=None, forced=None))
        st, body = self.get("h1", "/api/step?p=%s&id=S001" % PID)
        self.assertEqual((st, body["needs"]), (409, "4.12"))
        self.assertIn("Needs Loopster 4.12 on h1", body["error"])
        self.assertEqual(self.calls("get"), [])

    def test_key_without_its_limit_gives_only_the_summary(self):
        self.configure(summary=summary(forced=False))
        st, body = self.get("h1", "/api/step?p=%s&id=S001" % PID)
        self.assertEqual((st, body["needs"]), (409, "forced"))
        st, _ = self.get(None, "/api/hub/platform?h=h1&p=" + PID)
        self.assertEqual(st, 409)
        self.assertEqual(self.calls("get") + self.calls("platform"), [])

    def test_levels(self):
        self.configure(summary=summary(remote_control="off"))
        st, body = self.get("h1", "/api/step?p=%s&id=S001" % PID)
        self.assertEqual((st, body["needs"]), (409, "view"))
        self.assertIn("loopster policy set remote_control view", body["error"])
        self.configure()
        st, body = self.get("h2", "/api/step?p=%s&id=S001" % PID)  # the hub's own level for h2 is off
        self.assertEqual((st, body["needs"]), (409, "hub-view"))
        self.assertEqual(self.calls("get"), [])

    def test_machine_refusals_in_plain_words(self):
        self.configure(get={"dump": 1, "remote_api": 2, "error": "level", "needs": "view"}, code_get=2)
        st, body = self.get("h1", "/api/step?p=%s&id=S001" % PID)
        self.assertEqual((st, body["needs"]), (409, "view"))
        self.configure(get={"dump": 1, "remote_api": 2, "error": "cap", "route": "/api/diff", "cap": 1}, code_get=2)
        st, body = self.get("h1", "/api/diff?p=%s&id=S001" % PID)
        self.assertEqual(st, 502)
        self.assertIn("too large", body["error"])
        self.configure(get={"dump": 1, "remote_api": 2, "scope": "get", "route": "/api/step", "status": 404,
                            "answer": {"error": "unknown step"}}, code_get=2)
        st, body = self.get("h1", "/api/step?p=%s&id=S009" % PID)
        self.assertEqual((st, body), (404, {"error": "unknown step"}))
        self.configure(get={"dump": 1, "remote_api": 2, "scope": "get", "route": "/api/other", "status": 200,
                            "answer": {}})
        self.assertEqual(self.get("h1", "/api/step?p=%s&id=S010" % PID)[0], 502)

    def test_routes_outside_the_table(self):
        for path in ("/api/tokens", "/api/config", "/api/step/../tokens", "/api/step?p=a%20b"):
            self.assertEqual(self.get("h1", path)[0], 400, path)
        self.assertEqual(self.get("nope", "/api/step?p=x")[0], 404)
        self.assertEqual(self.get("local", "/api/step?p=x")[0], 400)
        self.assertEqual(self.calls("get"), [])

    def test_permissions_on_every_request_cache_hits_too(self):
        self.assertEqual(self.get("h1", "/api/live?p=" + PID)[0], 200)  # the admin fills the cache
        self.assertEqual(self.get("h1", "/api/step?p=%s&id=S001" % PID)[0], 200)
        n = len(self.calls("get"))
        only_hub = self.token("hub.view")
        st, body = self.get("h1", "/api/live?p=" + PID, token=only_hub)
        self.assertEqual((st, body["permission"]), (403, "view.live"))
        self.assertEqual(self.get("h1", "/api/step?p=%s&id=S001" % PID, token=only_hub)[0], 200)
        live_only = self.token("view.live")
        st, body = self.get("h1", "/api/live?p=" + PID, token=live_only)
        self.assertEqual((st, body["permission"]), (403, "hub.view"))
        self.assertIn(self.get("h1", "/api/step?p=%s&id=S001" % PID, token=False)[0], (401, 403))
        self.assertEqual(self.get("h1", "/api/live?p=" + PID, token=self.token("hub.view", "view.live"))[0], 200)
        self.assertEqual(len(self.calls("get")), n, "cache hits and refusals use no ssh")

    def test_bundle_answers_and_extras_need_hub_view(self):
        plat = {"dump": 1, "kit_version": "4.12.0", "platforms": [{"id": PID}], "snapshot": {}, "tree": {},
                "log": {}, "controls": {"keys": ["A"]}, "policy": {"x": 1}}
        self.configure(platform=plat)
        st, body = self.get(None, "/api/hub/platform?h=h1&p=" + PID, token=False)
        self.assertEqual(st, 200)
        self.assertNotIn("controls", body)
        viewer = self.token("hub.view")
        st, body = self.get(None, "/api/hub/platform?h=h1&p=" + PID, token=viewer)
        self.assertEqual((body["controls"], body["policy"]), ({"keys": ["A"]}, {"x": 1}))
        # this hub shows only the summary of h2 (control = off): no extras, whatever the token holds (§ 3.1)
        st, body = self.get(None, "/api/hub/platform?h=h2&p=" + PID, token=viewer)
        self.assertEqual(st, 200)
        self.assertNotIn("controls", body)
        self.assertNotIn("controls", self.get(None, "/api/hub/platform?h=h2&p=" + PID)[1])
        st, body = self.get("h1", "/api/controls?p=" + PID)
        self.assertEqual((st, body), (200, {"keys": ["A"]}))
        self.assertEqual(self.calls("get"), [], "answered from the bundle")
        self.assertEqual(self.get("h1", "/api/schedule?p=" + PID)[0], 200)  # not in this bundle: read
        self.assertEqual(len(self.calls("get")), 1)


    def test_chat_needs_chat_view_and_a_token(self):
        st, body = self.get("h1", "/api/chat?p=" + PID, token=self.token("hub.view"))
        self.assertEqual((st, body["permission"]), (403, "chat.view"))
        st, body = self.get("h1", "/api/chat?p=" + PID, token=self.token("chat.view"))
        self.assertEqual((st, body["permission"]), (403, "hub.view"))
        self.assertIn(self.get("h1", "/api/chat?p=" + PID, token=False)[0], (401, 403))
        self.assertEqual(self.calls("get"), [], "refusals use no ssh")
        st, body = self.get("h1", "/api/chat?p=" + PID, token=self.token("hub.view", "chat.view"))
        self.assertEqual((st, body), (200, {"route": "/api/chat", "args": ["p=" + PID]}))
        self.assertTrue(self.calls("get")[0].endswith("--dump get /api/chat p=" + PID))

    def test_chat_cache_dropped_after_a_send(self):
        self.assertEqual(self.get("h1", "/api/chat?p=" + PID)[0], 200)
        self.assertEqual(self.get("h1", "/api/chat?p=" + PID)[0], 200)
        self.assertEqual(len(self.calls("get")), 1, "cached 10 s")
        self.assertEqual(self.get("h1", "/api/step?p=%s&id=S001" % PID)[0], 200)
        poller = self.httpd.hub_poller
        poller.after_action("h1", "other-9z", "chat-send")
        poller.after_action("h1", PID, "pause")
        self.assertEqual(self.get("h1", "/api/chat?p=" + PID)[0], 200)
        self.assertEqual(len(self.calls("get")), 2, "another project's send or another verb keeps the cache")
        poller.after_action("h1", PID, "chat-send")
        self.assertEqual(self.get("h1", "/api/chat?p=" + PID)[0], 200)
        self.assertEqual(len(self.calls("get")), 3, "a send to this project reads the log again")
        self.assertEqual(self.get("h1", "/api/step?p=%s&id=S001" % PID)[0], 200)
        self.assertEqual(len(self.calls("get")), 3, "other reads keep their cache")

    def test_chat_send_through_the_hub_drops_the_cache(self):
        self.assertEqual(self.get("h1", "/api/chat?p=" + PID)[0], 200)
        poller = self.httpd.hub_poller
        seen = []
        real = poller.after_action
        with mock.patch.object(poller, "after_action", side_effect=lambda *a: (seen.append(a), real(*a))), \
                mock.patch.object(poller, "level", return_value="actions"), \
                mock.patch.object(hub, "run_action", return_value=(200, {"ok": True, "result": {}})):
            self.assertEqual(self.post_action({"h": "h1", "p": PID, "verb": "pause", "args": {}}), 200)
        self.assertEqual(seen, [("h1", PID, "pause")], "every action sent through the hub tells the cache")

    def post_action(self, body):
        import http.client
        port = self.httpd.server_address[1]
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
        c.request("POST", "/api/hub/action", body=json.dumps(body),
                  headers={"Host": "127.0.0.1:%d" % port, "X-Loop-Token": self.admin,
                           "Content-Type": "application/json", "Origin": "http://127.0.0.1:%d" % port})
        r = c.getresponse()
        r.read()
        c.close()
        return r.status


class ReadCacheTest(unittest.TestCase):
    def test_oldest_first_and_per_machine(self):
        c = hub.ReadCache(limit=100)
        c.put("h1", "a", 0, 200, "x" * 40)
        c.put("h1", "b", 0, 200, "y" * 40)
        c.put("h2", "a", 0, 200, "z" * 40)
        self.assertIsNotNone(c.get("h1", "a", 10, 5))
        c.put("h1", "c", 0, 200, "w" * 40)  # h1 over 100 bytes: its oldest goes
        self.assertIsNone(c.get("h1", "a", 10, 5))
        self.assertIsNotNone(c.get("h1", "b", 10, 5))
        self.assertIsNotNone(c.get("h2", "a", 10, 5), "another machine keeps its own room")
        self.assertIsNone(c.get("h1", "b", 10, 11), "past its cache time")
        c.put("h1", "big", 0, 200, "v" * 200)
        self.assertIsNone(c.get("h1", "big", 10, 1), "an answer over the limit is not kept")
        self.assertEqual(hub.READ_CACHE_MAX, 16 * 1024 * 1024)

    def test_drop_one_key_or_the_machine(self):
        c = hub.ReadCache()
        for k in ("a", "b"):
            c.put("h1", k, 0, 200, "x" * 10)
        c.put("h2", "a", 0, 200, "x" * 10)
        c.drop("h1", "a")
        self.assertIsNone(c.get("h1", "a", 10, 1))
        self.assertIsNotNone(c.get("h1", "b", 10, 1))
        self.assertEqual(c.sizes["h1"], len(json.dumps("x" * 10)))
        c.drop("h1", "nope")
        c.drop("h3", "a")
        c.drop("h1")
        self.assertIsNone(c.get("h1", "b", 10, 1))
        self.assertIsNotNone(c.get("h2", "a", 10, 1))


if __name__ == "__main__":
    unittest.main()


import test_sessions_web  # noqa: E402  (its Base: a stand-in `claude agents` and a temporary accounts.conf)


class SessionsDumpTest(test_sessions_web.Base):
    """`--dump sessions [all]` (HUB-REMOTE § 2.1): accounts, sessions and cloud as the local routes answer them,
    without pid, root or config_dir, at most SESSIONS_DUMP_MAX bytes, refused below `view`."""

    def setUp(self):
        super().setUp()
        self.write_conf()
        self.cap = "view"
        c = mock.patch.object(web_server, "remote_cap", lambda: self.cap)
        c.start()
        self.addCleanup(c.stop)

    def run_dump(self, scope):
        out = io.StringIO()
        env = dict(SSH_ENV, SSH_ORIGINAL_COMMAND=hub.POSIX_CMD + " " + scope)
        code = web_server.dump([], [self.root], out=out, env=env, stdin=io.BytesIO(b""))
        return code, json.loads(out.getvalue()), out.getvalue()

    def test_below_view_refused(self):
        self.cap = "off"
        code, obj, _raw = self.run_dump("sessions")
        self.assertEqual((code, obj["error"], obj["needs"]), (2, "level", "view"))
        self.assertEqual(self.calls(), [], "no claude child below view")

    def test_answer_without_pid_root_config_dir(self):
        code, obj, raw = self.run_dump("sessions")
        self.assertEqual(code, 0)
        self.assertEqual((obj["scope"], obj["all"], obj["remote_api"]), ("sessions", False, 2))
        self.assertEqual([a["label"] for a in obj["accounts"]["accounts"]], ["default", "work", "broken"])
        work = obj["accounts"]["accounts"][1]
        self.assertEqual((work["note"], work["hooks"]), ("Team plan", "off"))
        self.assertEqual(work["plan_usage"]["five_hour"]["used_percentage"], 42)
        groups = {g["label"]: g for g in obj["sessions"]["accounts"]}
        self.assertTrue(groups["broken"]["error"])
        row = groups["default"]["sessions"][0]
        self.assertEqual((row["name"], row["platform"]), ("fix tests", web_server.platform_id(self.root)))
        self.assertIn("sessions", obj["cloud"])
        for k in ('"pid"', '"root"', '"config_dir"', "4242"):
            self.assertNotIn(k, raw)
        self.assertTrue(all("--all" not in c for c in self.calls()))
        # the hub keeps the three answers through its checks, and drops what it does not know
        bad = json.loads(raw)
        bad["sessions"]["accounts"][0]["sessions"][0]["pid"] = 1
        bad["accounts"]["accounts"][0]["config_dir"] = "/home/x/.claude"
        bad["cloud"]["root"] = "/x"
        kept = hub.check_sessions_dump(bad)
        self.assertEqual(set(kept), {"accounts", "sessions", "cloud"})
        self.assertNotIn("pid", kept["sessions"]["accounts"][0]["sessions"][0])
        self.assertNotIn("config_dir", kept["accounts"]["accounts"][0])
        self.assertNotIn("root", kept["cloud"])
        self.assertEqual(kept["accounts"]["accounts"][1]["hooks"], "off")
        with self.assertRaises(ValueError):
            hub.check_sessions_dump({"dump": 1, "scope": "get"})

    def test_all(self):
        code, obj, _raw = self.run_dump("sessions all")
        self.assertEqual((code, obj["all"]), (0, True))
        self.assertTrue(any("--all" in c for c in self.calls()))

    def test_cap(self):
        with mock.patch.object(web_server, "SESSIONS_DUMP_MAX", 2000):
            code, obj, raw = self.run_dump("sessions")
        self.assertLessEqual(len(raw.encode()), 2000 + 1)
        if code == 0:
            self.assertTrue(any(g.get("truncated") for g in obj["sessions"]["accounts"]))
        else:
            self.assertEqual((code, obj["error"]), (2, "cap"))
        with mock.patch.object(web_server, "SESSIONS_DUMP_MAX", 50):
            code, obj, _raw = self.run_dump("sessions")
        self.assertEqual((code, obj["error"]), (2, "cap"))


def sessions_answer(**kw):
    d = {"dump": 1, "remote_api": 2, "scope": "sessions", "all": False,
         "accounts": {"accounts": [{"label": "default", "note": "", "default": True, "plan_usage": None,
                                    "hooks": "web", "config_dir": "~/.claude"}], "errors": [], "configured": True},
         "sessions": {"accounts": [{"label": "default", "error": None, "age": 3, "sessions": [
             {"id": "bg_1", "name": "fix", "kind": "background", "pid": 99, "root": "/r"}]}], "errors": []},
         "cloud": {"sessions": [], "error": None, "statement": "s", "status_text": {}, "projects": []}}
    d.update(kw)
    return d


class HubSessionsTest(unittest.TestCase):
    """/api/accounts, /api/sessions[?all=1] and /api/cloud of a machine through /api/hub/get: one `sessions` read,
    cached 30 s, sessions.view and hub.view for that machine (HubGetTest's hub, not its tests)."""
    configure, token, calls, get = HubGetTest.configure, HubGetTest.token, HubGetTest.calls, HubGetTest.get

    def setUp(self):
        HubGetTest.setUp(self)
        self.configure(sessions=sessions_answer())

    def test_three_routes_one_read(self):
        st, body = self.get("h1", "/api/accounts")
        self.assertEqual(st, 200)
        self.assertEqual(body["accounts"][0]["hooks"], "web")
        self.assertNotIn("config_dir", body["accounts"][0])
        st, body = self.get("h1", "/api/sessions")
        self.assertEqual(st, 200)
        self.assertEqual(body["accounts"][0]["sessions"][0]["name"], "fix")
        self.assertNotIn("pid", body["accounts"][0]["sessions"][0])
        self.assertEqual(self.get("h1", "/api/cloud")[0], 200)
        self.assertEqual(len(self.calls("sessions")), 1, "one read answers all three for 30 s")
        self.assertTrue(self.calls("sessions")[0].endswith("--dump sessions"))
        self.assertEqual(self.get("h1", "/api/sessions?all=1")[0], 200)
        self.assertEqual(len(self.calls("sessions")), 2)
        self.assertTrue(self.calls("sessions")[1].endswith("--dump sessions all"))
        st, body = self.get("h1", "/api/sessions?account=default")
        self.assertEqual((st, len(body["accounts"])), (200, 1))
        self.assertEqual(self.get("h1", "/api/sessions?account=nobody")[0], 404)
        self.assertEqual(self.get("h1", "/api/sessions?x=1")[0], 400)

    def test_permissions(self):
        st, body = self.get("h1", "/api/accounts", token=self.token("hub.view"))
        self.assertEqual((st, body["permission"]), (403, "sessions.view"))
        st, body = self.get("h1", "/api/sessions", token=self.token("sessions.view"))
        self.assertEqual((st, body["permission"]), (403, "hub.view"))
        self.assertEqual(self.get("h1", "/api/cloud", token=self.token("hub.view", "sessions.view"))[0], 200)
        self.assertEqual(self.get("h2", "/api/accounts")[0], 409, "the hub's own level is off for h2")

    def test_refusal_and_cap(self):
        self.configure(sessions={"dump": 1, "remote_api": 2, "error": "level", "needs": "view"}, code_sessions=2)
        self.assertEqual(self.get("h1", "/api/accounts")[0], 409)
        big = sessions_answer()
        big["cloud"]["statement"] = "x" * (hub.SESSIONS_READ_MAX + 10)
        self.configure(sessions=big)
        self.assertEqual(self.get("h1", "/api/accounts")[0], 502)


NO_SSH = r"""
import os, sys
with open(os.environ["HUB_MARKS_LOG"], "a", encoding="utf-8") as f:
    f.write(" ".join(sys.argv[1:]) + "\n")
sys.exit(97)
"""


class HubMarksTest(unittest.TestCase):
    """HUB-REMOTE § 3.2, last row: a remote project's monitoring switch and owner-queue "seen" mark stay in the
    hub's own state, per <machine>/<project>; nothing goes to the machine."""

    def setUp(self):
        import threading
        import tokens
        self.d = tempfile.mkdtemp(prefix="loop-hub-marks-")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.log = os.path.join(self.d, "ssh.log")
        script = os.path.join(self.d, "no_ssh.py")
        write(script, NO_SSH)
        self.state = os.path.join(self.d, "state")
        p = mock.patch.dict(os.environ, {"HUB_MARKS_LOG": self.log, "LOOPSTER_WEB_STATE": self.state,
                                         "LOOPSTER_HOME": os.path.join(self.d, "home")})
        p.start()
        self.addCleanup(p.stop)
        hosts = os.path.join(self.d, "hosts.conf")
        write(hosts, "[h1]\nssh = h1\ncontrol = view\n[h2]\nssh = h2\ncontrol = off\n")
        if os.name != "nt":
            os.chmod(hosts, 0o600)
        self.admin = "t0ken-for-hub-marks-tests-" + "m" * 20
        tpath = os.path.join(self.d, "tokens.json")
        self.store = tokens.Store(tpath)
        self.httpd = web_server.make_server(0, roots=[], token=self.admin, hosts=hosts,
                                            ssh=[sys.executable, "-B", script], tokens_path=tpath)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def req(self, method, path, body=None, token=None):
        import http.client
        port = self.httpd.server_address[1]
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
        head = {"Host": "127.0.0.1:%d" % port, "X-Loop-Token": token or self.admin}
        if body is not None:
            head.update({"Content-Type": "application/json", "Origin": "http://127.0.0.1:%d" % port})
        c.request(method, path, body=None if body is None else json.dumps(body), headers=head)
        r = c.getresponse()
        raw = r.read()
        c.close()
        return r.status, json.loads(raw) if raw else None

    def marks_calls(self):
        try:
            with open(self.log, encoding="utf-8") as f:
                return [x for x in f if "monitor" in x or "seen" in x or "owner" in x]
        except OSError:
            return []

    def test_both_marks_kept_on_the_hub(self):
        with mock.patch.object(hub, "run_action", side_effect=AssertionError("nothing goes to the machine")):
            st, d = self.req("POST", "/api/monitor", {"h": "h1", "p": PID, "on": False})
            self.assertEqual(st, 200, d)
            self.assertEqual((d["h"], d["p"], d["monitored"]), ("h1", PID, False))
            st, d = self.req("POST", "/api/owner-queue/seen", {"h": "h1", "p": PID})
            self.assertEqual(st, 200, d)
            self.assertEqual((d["h"], d["p"]), ("h1", PID))
            self.assertIsInstance(d["seen"]["t"], int)
        with open(os.path.join(self.state, "hub-marks.json"), encoding="utf-8") as f:
            saved = json.load(f)
        self.assertIn("h1/" + PID, saved["monitor_off"])
        self.assertIn("h1/" + PID, saved["seen"])
        # this machine's own lists are untouched
        self.assertFalse(os.path.exists(os.path.join(self.state, "monitor.json")))
        self.assertFalse(os.path.exists(os.path.join(self.state, "owner-queue-seen.json")))
        # the hub's machine list says so for that machine's project
        marks = self.httpd.hub_marks.view("h1")
        self.assertEqual(marks[PID]["monitored"], False)
        self.assertIn("seen", marks[PID])
        self.assertEqual(self.httpd.hub_marks.view("h2"), {})
        st, d = self.req("POST", "/api/monitor", {"h": "h1", "p": PID, "on": True})
        self.assertEqual(st, 200, d)
        self.assertNotIn("monitored", self.httpd.hub_marks.view("h1").get(PID, {}))
        self.assertEqual(self.marks_calls(), [])

    def test_bad_machine_or_project_refused(self):
        for path, extra in (("/api/monitor", {"on": False}), ("/api/owner-queue/seen", {})):
            st, _ = self.req("POST", path, dict(extra, h="nope", p=PID))
            self.assertEqual(st, 404, path)
            for bad in ("../x", "", "A B", 5):
                st, _ = self.req("POST", path, dict(extra, h="h1", p=bad))
                self.assertEqual(st, 400, (path, bad))
            st, _ = self.req("POST", path, dict(extra, h=7, p=PID))
            self.assertEqual(st, 400, path)
        # "local" is this machine: its own route, its own 404 for an unknown project
        st, d = self.req("POST", "/api/monitor", {"h": "local", "p": PID, "on": False})
        self.assertEqual((st, d["error"]), (404, "unknown platform"))
        self.assertFalse(os.path.exists(os.path.join(self.state, "hub-marks.json")))
        self.assertEqual(self.marks_calls(), [])

    def test_scoped_token_needs_the_machine(self):
        only_h2 = self.store.create("monh2", ["view.monitor", "queue.seen", "hub.view"], hosts=["h2"])[1]
        st, _ = self.req("POST", "/api/monitor", {"h": "h1", "p": PID, "on": False}, token=only_h2)
        self.assertEqual(st, 403)
        no_hub = self.store.create("monx", ["view.monitor"])[1]
        st, _ = self.req("POST", "/api/monitor", {"h": "h1", "p": PID, "on": False}, token=no_hub)
        self.assertEqual(st, 403)
