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


class WarningsApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="loop-web-warnings-")
        cls.state = os.path.join(cls.tmp, "webstate")
        cls.envpatch = mock.patch.dict(os.environ, {"LOOPSTER_WEB_STATE": cls.state, "LOOPSTER_PLAN_USAGE": os.path.join(
            cls.tmp, "no-plan.json"), "LOOPSTER_HOME": os.path.join(cls.tmp, "kithome")})
        cls.envpatch.start()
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
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.pa, cls.pb = web_server.platform_id(cls.a), web_server.platform_id(cls.b)

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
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
        st, d = self.req("GET", "/api/warnings" + query, token=token)
        self.assertEqual(st, 200, d)
        return d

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
        self.assertEqual(set(d), {"version", "generated", "counts", "sig", "warnings"})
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
        st, snap = self.req("GET", "/api/snapshot?p=" + self.pa)
        self.assertEqual(st, 200)
        self.assertEqual(set(snap["warnings"]), {"warn", "info", "sig"})
        self.assertEqual(snap["warnings"]["sig"], self.warnings("", token=None)["sig"])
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


if __name__ == "__main__":
    unittest.main()
