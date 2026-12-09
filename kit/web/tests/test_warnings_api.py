"""Warnings on the server (OWNER-UX § 6k.2; 4.5 S009k): GET /api/warnings for every project, the account and
the machine, `p` narrowing, one P2 row and nothing read for an unmonitored project, the read rules, warnings
summaries in /api/snapshot and /api/platforms, and POST /api/owner-queue/seen (permission queue.seen, mark in
the web state directory, nothing written into any loop)."""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "engine"))
sys.path.insert(0, HERE)
import server as web_server  # noqa: E402
import permissions  # noqa: E402
import tokens  # noqa: E402
from test_model import write  # noqa: E402
from test_monitor import Reads, git, make_plat  # noqa: E402

TOKEN = "t0ken-for-warnings-tests-" + "w" * 20
TODAY = time.strftime("%Y-%m-%d", time.gmtime())


def quiet_machine(paths, quick=False):
    """A machine that is not busy (4.11 S015): the tests never depend on this computer's real load."""
    return {"load_per_cpu": 0.1, "mem_free_pct": 80}


class WarningsApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="loop-web-warnings-")
        cls.state = os.path.join(cls.tmp, "webstate")
        cls.envpatch = mock.patch.dict(os.environ, {"LOOPSTER_WEB_STATE": cls.state, "LOOPSTER_PLAN_USAGE": os.path.join(
            cls.tmp, "no-plan.json"), "LOOPSTER_HOME": os.path.join(cls.tmp, "kithome")})
        cls.envpatch.start()
        # the plan-usage path is read once at import: point it away from this machine's real record (A2 below)
        cls.planpatch = mock.patch.object(web_server.D, "PLAN_FILE", os.path.join(cls.tmp, "no-plan.json"))
        cls.planpatch.start()
        cls.a = make_plat(cls.tmp, "alpha")
        cls.b = make_plat(cls.tmp, "beta")
        # alpha: an owner-queue line from today, committed (R3), and the stop flag (P1: its steps are pending)
        write(os.path.join(cls.a, "loopster", "OWNER_QUEUE.md"),
              "# Owner queue\n\n- %s · key · x-beta S002 · owner: provide the key · meanwhile: stub\n" % TODAY)
        git(cls.a, "add", "loopster/OWNER_QUEUE.md")
        git(cls.a, "commit", "-q", "-m", "queue")
        cls.tokens_path = os.path.join(cls.tmp, "tokens.json")
        cls.store = tokens.Store(cls.tokens_path)
        cls.httpd = web_server.make_server(0, roots=[cls.a, cls.b], token=TOKEN, tokens_path=cls.tokens_path)
        cls.httpd.registry.warnings.machine_reader = quiet_machine   # this machine's real load gives no A8 here
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.pa, cls.pb = web_server.platform_id(cls.a), web_server.platform_id(cls.b)

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.planpatch.stop()
        cls.envpatch.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def tearDown(self):
        for pid in (self.pa, self.pb):
            if not self.httpd.registry.is_monitored(pid):
                self.req("POST", "/api/monitor", {"p": pid, "on": True})
        self.httpd.registry.warnings._proj.clear()
        p = os.path.join(self.state, "owner-queue-seen.json")
        if os.path.exists(p):
            os.unlink(p)

    def req(self, method, path, body=None, token=TOKEN):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        data = json.dumps(body).encode() if body is not None else None
        h = {"Host": "127.0.0.1:%d" % self.port}
        if token:
            h["X-Loop-Token"] = token
        if method == "POST":
            h.update({"Origin": "http://127.0.0.1:%d" % self.port, "Content-Type": "application/json",
                      "Content-Length": str(len(data))})
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        try:
            return r.status, json.loads(raw) if raw else None
        except ValueError:
            return r.status, raw

    def warnings(self, query="", token=TOKEN):
        """The finished list: the server's worker computes warnings in the background (4.11 S006)."""
        deadline = time.monotonic() + 30
        while True:
            st, d = self.req("GET", "/api/warnings" + query, token=token)
            self.assertEqual(st, 200, d)
            if not d.get("loading") or time.monotonic() > deadline:
                return d
            time.sleep(0.02)

    def test_usage_level_is_one_machine_value(self):
        """4.5 S009t: /api/config carries the policy's warn_usage_pct (default 90); POST /api/policy sets it
        (validated 50-99) and the A1 row follows it at once."""
        plan = os.path.join(self.tmp, "plan80.json")
        with open(plan, "w") as f:
            json.dump({"updated": int(time.time()), "five_hour": {"used_percentage": 80,
                                                                  "resets_at": int(time.time()) + 3600}}, f)
        with mock.patch.object(web_server.D, "PLAN_FILE", plan):
            try:
                st, cfg = self.req("GET", "/api/config")
                self.assertEqual((st, cfg["warn_usage_pct"]), (200, 90))
                self.assertNotIn("A1:-:five_hour", [w["id"] for w in self.warnings()["warnings"]])
                st, d = self.req("POST", "/api/policy", {"set": {"warn_usage_pct": 120}})
                self.assertEqual(st, 400, d)
                st, d = self.req("POST", "/api/policy", {"set": {"warn_usage_pct": 75}})
                self.assertEqual((st, d["policy"]["warn_usage_pct"]), (200, 75), d)
                self.assertEqual(self.req("GET", "/api/config")[1]["warn_usage_pct"], 75)
                a1 = [w for w in self.warnings()["warnings"] if w["id"] == "A1:-:five_hour"]
                self.assertEqual(len(a1), 1)
                self.assertEqual(a1[0]["figures"]["limit"], 75)
                st, d = self.req("POST", "/api/policy", {"set": {"warn_usage_pct": None}})
                self.assertEqual(st, 200, d)
                self.assertEqual(self.req("GET", "/api/config")[1]["warn_usage_pct"], 90)
            finally:
                self.req("POST", "/api/policy", {"set": {"warn_usage_pct": None}})

    def test_shape_and_kinds(self):
        d = self.warnings()
        self.assertEqual(d["version"], 1)
        self.assertEqual(set(d), {"version", "generated", "counts", "sig", "loading", "warnings"})
        self.assertIs(d["loading"], False)
        ids = [w["id"] for w in d["warnings"]]
        self.assertIn("R3:alpha:-", ids)
        self.assertNotIn("R3:beta:-", ids)
        self.assertIn("A2:-:-", ids)                                 # no plan-usage record
        self.assertEqual(d["counts"]["warn"] + d["counts"]["info"], len(ids))
        for w in d["warnings"]:
            self.assertIsNotNone(w["since"], w["id"])               # first seen when the facts have none

    def test_order_warn_first_selected_first(self):
        d = self.warnings("?p=" + self.pb)
        sev = [w["severity"] for w in d["warnings"]]
        self.assertEqual(sev, sorted(sev, key=lambda s: s != "warn"))
        names = {(w.get("project") or {}).get("name") for w in d["warnings"]}
        self.assertNotIn("alpha", names)                             # p narrows: beta plus account kinds
        d = self.warnings()
        warn = [w for w in d["warnings"] if w["severity"] == "warn"]
        self.assertEqual(warn[0]["id"], "R3:alpha:-")

    def test_unmonitored_only_p2_and_nothing_read(self):
        self.assertEqual(self.req("POST", "/api/monitor", {"p": self.pb, "on": False})[0], 200)
        self.warnings()
        self.assertTrue(self.httpd.registry.warnings.idle())  # no worker pass that began before the switch
        with Reads(self.b) as r:
            d = self.warnings("?p=" + self.pb)
            all_ = self.warnings()
            self.req("GET", "/api/platforms")
            self.req("GET", "/api/snapshot?p=" + self.pa)
        self.assertEqual([w["kind"] for w in d["warnings"]], ["P2"])
        self.assertEqual([w["id"] for w in all_["warnings"] if (w.get("project") or {}).get("id") == self.pb],
                         ["P2:beta:-"])
        self.assertEqual(r.seen, [])
        self.assertEqual(self.req("GET", "/api/warnings?p=nosuch-abcdef")[0], 404)

    def test_snapshot_and_platforms_summary(self):
        sig = self.warnings("", token=None)["sig"]                   # the worker has finished
        st, snap = self.req("GET", "/api/snapshot?p=" + self.pa)
        self.assertEqual(st, 200)
        self.assertEqual(set(snap["warnings"]), {"warn", "info", "sig"})
        self.assertEqual(snap["warnings"]["sig"], sig)
        st, rows = self.req("GET", "/api/platforms")
        row = {r["id"]: r for r in rows}
        self.assertGreaterEqual(row[self.pa]["warnings"]["warn"], 1)             # its R3
        self.assertEqual(row[self.pb]["warnings"]["warn"], 0)

    def test_read_rules(self):
        class P:
            def __init__(self, admin, perms=()):
                self.admin, self.perms = admin, perms

            def holds(self, perm):
                return self.admin or perm in self.perms
        rows = [{"kind": k, "id": k} for k in ("A1", "A3", "A4", "A5", "P1")]
        self.assertEqual([r["kind"] for r in web_server.visible(rows, None)], ["A1", "P1"])
        self.assertEqual([r["kind"] for r in web_server.visible(rows, P(False, ("sessions.view", "hub.view")))],
                         ["A1", "A3", "A4", "P1"])
        self.assertEqual(len(web_server.visible(rows, P(True))), 5)

    def test_owner_queue_seen(self):
        self.assertEqual(web_server.ROUTE_PERMS["POST /api/owner-queue/seen"], "queue.seen")
        p = permissions.by_id()["queue.seen"]
        self.assertEqual((p["group"], p["scope"]), ("Views", "platform"))
        self.assertIn("queue.seen", permissions.preset("operator"))
        self.assertNotIn("queue.seen", permissions.preset("viewer"))
        body = {"p": self.pa}
        self.assertEqual(self.req("POST", "/api/owner-queue/seen", body, token=None)[0], 401)
        _, viewer = self.store.create("viewer", list(permissions.preset("viewer")))
        self.assertEqual(self.req("POST", "/api/owner-queue/seen", body, token=viewer)[0], 403)
        self.assertEqual(self.req("POST", "/api/owner-queue/seen", {"p": "nosuch-abcdef"})[0], 404)
        self.req("POST", "/api/monitor", {"p": self.pb, "on": False})
        self.assertEqual(self.req("POST", "/api/owner-queue/seen", {"p": self.pb})[0], 409)
        before = subprocess.run(["git", "-C", self.a, "status", "--porcelain"], capture_output=True, text=True).stdout
        _, op = self.store.create("op", list(permissions.preset("operator")))
        st, d = self.req("POST", "/api/owner-queue/seen", body, token=op)
        self.assertEqual(st, 200, d)
        self.assertEqual(d["seen"]["lines"], 1)
        path = os.path.join(self.state, "owner-queue-seen.json")
        with open(path, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["seen"][self.pa]["lines"], 1)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertNotIn("R3:alpha:-", [w["id"] for w in self.warnings()["warnings"]])
        after = subprocess.run(["git", "-C", self.a, "status", "--porcelain"], capture_output=True, text=True).stdout
        self.assertEqual(before, after)                              # nothing written into the loop

    def test_read_only_server_refuses_seen(self):
        httpd = web_server.make_server(0, roots=[self.a], read_only=True)
        port = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            old, self.port = self.port, port
            self.assertIn(self.req("POST", "/api/owner-queue/seen", {"p": self.pa})[0], (403, 405))  # refused
            self.assertEqual(self.req("GET", "/api/warnings", token=None)[0], 200)
        finally:
            self.port = old
            httpd.shutdown()
            httpd.server_close()


class WarningsWorker(unittest.TestCase):
    """4.11 S006: the server computes warnings (and their `git status` / `knowledge stale` commands) in one
    background worker; a page request gets the last finished result at once, or a quick answer marked loading."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="loop-web-warnworker-")
        self.envpatch = mock.patch.dict(os.environ, {
            "LOOPSTER_WEB_STATE": os.path.join(self.tmp, "webstate"),
            "LOOPSTER_PLAN_USAGE": os.path.join(self.tmp, "no-plan.json"),
            "LOOPSTER_HOME": os.path.join(self.tmp, "kithome")})
        self.envpatch.start()
        self.a = make_plat(self.tmp, "alpha")
        self.pid = web_server.platform_id(self.a)
        self.httpd = web_server.make_server(0, roots=[self.a], read_only=True)
        self.httpd.registry.warnings.machine_reader = quiet_machine
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.envpatch.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def get(self, path):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        t0 = time.monotonic()
        c.request("GET", path, headers={"Host": "127.0.0.1:%d" % self.port})
        r = c.getresponse()
        raw = r.read()
        took = time.monotonic() - t0
        c.close()
        self.assertEqual(r.status, 200, raw[:200])
        return took, json.loads(raw)

    def settled(self):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            d = self.get("/api/warnings")[1]
            if not d.get("loading"):
                return d
            time.sleep(0.05)
        self.fail("warnings still loading after 30 s")

    def test_requests_never_wait_for_slow_warning_work(self):
        w = self.httpd.registry.warnings
        self.get("/api/snapshot?p=" + self.pid)          # the snapshot itself is cached (S004): only warnings are cold
        before = self.settled()
        w._proj.clear()
        w._slow.clear()
        release, threads = threading.Event(), []

        def slow(_self, plat):
            threads.append(threading.current_thread().name)
            release.wait(10)
            return []

        try:
            with mock.patch.object(web_server.Warnings, "_git_dirty", slow):
                for path in ("/api/warnings", "/api/platforms", "/api/snapshot?p=" + self.pid,
                             "/api/warnings?p=" + self.pid):
                    took, d = self.get(path)
                    self.assertLess(took, 0.2, path)
                    if path.startswith("/api/warnings"):
                        self.assertIs(d["loading"], True, path)       # no finished result yet: marked loading
                    elif path == "/api/platforms":
                        self.assertIs(d[0]["warnings"].get("loading"), True)
                    else:
                        self.assertIs(d["warnings"].get("loading"), True)
                release.set()
                after = self.settled()
                self.assertEqual([r["id"] for r in after["warnings"]], [r["id"] for r in before["warnings"]])
                # a finished result exists: a request while the worker recomputes gets it at once, not loading
                release.clear()
                key, _t, recs = w._proj[self.pid]
                w._proj[self.pid] = (key, 0, recs)            # past WARN_TTL: the worker computes again
                w._slow.clear()
                took, d = self.get("/api/warnings")
                self.assertLess(took, 0.2)
                self.assertIs(d["loading"], False)
                self.assertEqual(d["sig"], after["sig"])
        finally:
            release.set()
        self.assertTrue(threads)
        self.assertEqual(set(threads), {"loopster-warnings"})  # the command ran in the worker, never a request

    def test_health_kinds_and_machine_line(self):
        """4.11 S015 (HEALTH.md § 3): P9 from a left runner marker, A8 from the machine figures the worker read,
        A9 from the web dashboard's last stop; the Overview's Machine line carries only the cached figures."""
        w = self.httpd.registry.warnings
        os.makedirs(os.path.join(self.a, "loopster", ".state"), exist_ok=True)
        write(os.path.join(self.a, "loopster", ".state", "runner-alive"),
              "pid=999999\nboot=an-older-boot\nstarted=%d\n" % (int(time.time()) - 600))
        os.makedirs(os.environ["LOOPSTER_WEB_STATE"], exist_ok=True)
        now = int(time.time())
        write(os.path.join(os.environ["LOOPSTER_WEB_STATE"], "loopster-web.last-stop"),
              json.dumps({"last_seen": now - 900, "cause": "gone", "started_again": now - 600}) + "\n")
        reads = []

        def busy(paths, quick=False):
            reads.append(threading.current_thread().name)
            return {"load_per_cpu": 2.5, "mem_free_pct": 50, "disks": [{"mount": "/x", "free_mb": 80000}]}

        w.machine_reader = busy
        w._machine, w._acct = (None, None), (0, None, None)
        w._proj.clear()
        rows = {r["kind"]: r for r in self.settled()["warnings"]}
        self.assertIn("load 2.5 per processor", rows["A8"]["reason"])
        self.assertIn("Nobody asked it to stop", rows["P9"]["reason"])
        self.assertIn("it was killed or crashed", rows["A9"]["reason"])
        self.assertEqual(set(reads), {"loopster-warnings"})     # read in the worker, never in a request
        m = self.get("/api/overview")[1]["servers"][0]["machine"]
        self.assertEqual(m["load_per_cpu"], 2.5)
        self.assertEqual(m["disk_free_mb"], 80000)
        self.assertNotIn("cpu_pressure", m)                      # only what this system has

    def test_requests_answer_when_the_health_reader_raises(self):
        w = self.httpd.registry.warnings

        def broken(paths, quick=False):
            raise RuntimeError("no figures")

        w.machine_reader = broken
        w._machine, w._acct = (None, None), (0, None, None)
        d = self.settled()
        self.assertNotIn("A8", [r["kind"] for r in d["warnings"]])
        took, snap = self.get("/api/snapshot?p=" + self.pid)
        self.assertIn("warnings", snap)
        self.assertIsNone(self.get("/api/overview")[1]["servers"][0]["machine"])

    def test_passes_are_spaced_and_kicks_fold(self):
        """4.11 S008a: after a pass the worker rests WARN_MIN_GAP; every kick during the rest folds into one pass."""
        w = web_server.Warnings(None)
        calls = []
        w.refresh_all = lambda now=None: calls.append(time.monotonic())
        try:
            t0 = time.monotonic()
            for _ in range(50):                       # 50 kicks in about half a second
                w._kick()
                time.sleep(0.01)
            # every kick fell inside the first rest (a margin for a busy machine, where the loop runs long)
            self.assertLess(time.monotonic() - t0, web_server.WARN_MIN_GAP - 0.2)
            self.assertTrue(w.idle(10))               # idle() waits for the folded pass too
            self.assertLessEqual(len(calls), 2)
            self.assertEqual(w.passes, len(calls))
            if len(calls) == 2:
                self.assertGreaterEqual(calls[1] - calls[0], web_server.WARN_MIN_GAP - 0.05)
            time.sleep(web_server.WARN_MIN_GAP)       # past the gap: a kick gives a new pass at once
            n, t1 = len(calls), time.monotonic()
            w._kick()
            self.assertTrue(w.idle(10))
            self.assertEqual(len(calls), n + 1)
            self.assertLess(calls[-1] - t1, 0.5)
        finally:
            w.close()


if __name__ == "__main__":
    unittest.main()
