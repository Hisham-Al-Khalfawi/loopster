"""Project monitoring on the server (4.4 S021, OWNER-UX § 6c.2 D): the off-list in the web state directory,
POST /api/monitor, the bare /api/platforms row, 409 "monitoring off" on every route that names the project, and
not one file of an unmonitored loop opened by a route, the hub dump or the event-stream watcher."""
import builtins
import http.client
import io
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
from test_model import BETA, rec, write  # noqa: E402

TOKEN = "t0ken-for-monitor-tests-" + "m" * 20


def git(root, *args):
    subprocess.run(["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "commit.gpgsign=false"] + list(args), check=True, capture_output=True)


def make_plat(base, name):
    root = os.path.join(base, name)
    lp = os.path.join(root, "loopster")
    write(os.path.join(lp, "runner.sh"), "#!/bin/bash\n")
    write(os.path.join(lp, "TASKS.md"), BETA)
    write(os.path.join(lp, "metrics.jsonl"), json.dumps(rec("x-beta", "S001", "done", 120, 50, "haiku-low")) + "\n")
    write(os.path.join(lp, "PROGRESS.md"), "# Loop progress log\n\n---\n\n### S001 — DONE — 2026-11-02 10:00 UTC\n")
    write(os.path.join(lp, "loopster.log"), "[2026-11-02 09:00:00 UTC] --- iteration 1 [x-beta]: step S001\n"
          "[2026-11-02 10:00:00 UTC] step done: S001 [x-beta]\n")
    git(root, "init", "-q")
    git(root, "add", "loopster")
    git(root, "commit", "-q", "-m", "chore(loopster): start program x-beta")
    return os.path.realpath(root)


class Reads:
    """Every open, stat or directory listing of a path under ROOT while active (any thread)."""

    def __init__(self, root):
        self.root = os.path.realpath(root) + os.sep
        self.seen = []
        self._patches = []

    def _hit(self, path):
        if isinstance(path, os.PathLike):
            path = os.fspath(path)
        if isinstance(path, bytes):
            path = path.decode("utf-8", "replace")
        if isinstance(path, str) and (os.path.abspath(path) + os.sep).startswith(self.root):
            self.seen.append(path)

    def _wrap(self, target, attr):
        real = getattr(target, attr)

        def spy(path=None, *a, **k):
            self._hit(path)
            return real(path, *a, **k) if path is not None else real(*a, **k)
        self._patches.append(mock.patch.object(target, attr, spy))

    def __enter__(self):
        for target, attr in ((builtins, "open"), (io, "open"), (os, "open"), (os, "stat"), (os, "lstat"),
                             (os, "scandir"), (os, "listdir")):
            self._wrap(target, attr)
        for p in self._patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in reversed(self._patches):
            p.stop()


class MonitorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="loop-web-monitor-")
        cls.state = os.path.join(cls.tmp, "webstate")
        cls.envpatch = mock.patch.dict(os.environ, {"LOOPSTER_WEB_STATE": cls.state,
                                                    "LOOPSTER_HOME": os.path.join(cls.tmp, "kithome")})
        cls.envpatch.start()
        cls.a = make_plat(cls.tmp, "alpha")
        cls.b = make_plat(cls.tmp, "beta")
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
        for pid in (self.pa, self.pb):  # every test starts with both projects monitored
            if not self.httpd.registry.is_monitored(pid):
                self.monitor(pid, True)

    def req(self, method, path, body=None, token=TOKEN):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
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

    def monitor(self, pid, on, token=TOKEN):
        return self.req("POST", "/api/monitor", {"p": pid, "on": on}, token=token)

    def rows(self):
        st, d = self.req("GET", "/api/platforms")
        self.assertEqual(st, 200)
        return {r["id"]: r for r in d}

    def test_permission_in_catalogue_and_operator_preset(self):
        p = permissions.by_id()["view.monitor"]
        self.assertEqual((p["group"], p["scope"]), ("Views", "platform"))
        self.assertIn("view.monitor", permissions.preset("operator"))
        self.assertNotIn("view.monitor", permissions.preset("viewer"))
        self.assertEqual(web_server.ROUTE_PERMS["POST /api/monitor"], "view.monitor")

    def test_default_every_project_monitored(self):
        rows = self.rows()
        self.assertTrue(rows[self.pa]["monitored"])
        self.assertTrue(rows[self.pb]["monitored"])
        self.assertIn("steps_total", rows[self.pb])

    def test_change_needs_the_permission_and_a_known_project(self):
        st, d = self.monitor(self.pb, False, token=None)
        self.assertEqual(st, 401)
        _, viewer = self.store.create("viewer", list(permissions.preset("viewer")))
        st, d = self.monitor(self.pb, False, token=viewer)
        self.assertEqual(st, 403)
        self.assertEqual(d.get("permission"), "view.monitor")
        _, scoped = self.store.create("scoped", ["view.monitor"], platforms=[self.pa])
        self.assertEqual(self.monitor(self.pb, False, token=scoped)[0], 403)
        st, d = self.monitor(self.pa, False, token=scoped)
        self.assertEqual((st, d), (200, {"ok": True, "p": self.pa, "monitored": False}))
        self.assertEqual(self.monitor("nosuch-abcdef", False)[0], 404)
        self.assertEqual(self.monitor(self.pa, "yes")[0], 400)
        self.assertTrue(self.rows()[self.pb]["monitored"])

    def test_off_list_file_and_audit_line(self):
        st, d = self.monitor(self.pb, False)
        self.assertEqual((st, d), (200, {"ok": True, "p": self.pb, "monitored": False}))
        path = os.path.join(self.state, "monitor.json")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["version"], 1)
        self.assertEqual(list(data["off"]), [self.pb])
        self.assertTrue(data["off"][self.pb]["by"].startswith("web:admin:"))
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        with open(os.path.join(self.state, "monitor.log"), encoding="utf-8") as f:
            last = f.read().splitlines()[-1]
        self.assertIn(self.pb, last)
        self.assertIn("beta", last)
        self.assertTrue(last.endswith(" off"), last)
        self.assertEqual(self.monitor(self.pb, True)[0], 200)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["off"], {})

    def test_damaged_file_means_every_project_monitored(self):
        os.makedirs(self.state, exist_ok=True)
        path = os.path.join(self.state, "monitor.json")
        with open(path, "w", encoding="utf-8") as f:
            f.write("{not json")
        try:
            with mock.patch("sys.stderr", new_callable=io.StringIO):
                rows = self.rows()
            self.assertTrue(rows[self.pb]["monitored"])
            self.assertTrue(self.httpd.registry.is_monitored(self.pb))
        finally:
            os.unlink(path)

    def test_off_reads_nothing_of_its_loop(self):
        self.assertEqual(self.monitor(self.pb, False)[0], 200)
        self.assertTrue(self.httpd.registry.warnings.idle())  # a warnings pass begun before the switch (4.11 S006)
        p = self.pb
        gets = ["/api/snapshot?p=%s" % p, "/api/tree?p=%s" % p, "/api/log?p=%s" % p, "/api/deps?p=%s" % p,
                "/api/problems?p=%s" % p, "/api/brief?p=%s" % p, "/api/step?p=%s&program=x-beta&id=S001" % p,
                "/api/series?p=%s&level=project&key=all&unit=tokens" % p, "/api/timeline?p=%s" % p,
                "/api/controls?p=%s" % p, "/api/schedule?p=%s" % p, "/api/notify?p=%s" % p,
                "/api/undo-plan?p=%s" % p, "/api/drafts?p=%s" % p, "/api/chat?p=%s" % p, "/events?p=%s" % p]
        posts = [("/api/action", {"p": p, "action": "pause", "args": {"hours": "1"}}),
                 ("/api/control", {"p": p, "op": "reset", "key": "LOOPSTER_TIMEOUT"})]
        with Reads(self.b) as reads:
            rows = self.rows()
            self.assertEqual(rows[p], {"id": p, "name": "beta", "monitored": False})
            self.assertTrue(rows[self.pa]["monitored"])
            for path in gets:
                st, d = self.req("GET", path)
                self.assertEqual((st, d), (409, {"error": "monitoring off", "monitored": False}), path)
            for path, body in posts:
                st, d = self.req("POST", path, body)
                self.assertEqual(st, 409, path)
                self.assertEqual(d["error"], "monitoring off", path)
            st, d = self.req("GET", "/api/series/projects?unit=steps")
            self.assertEqual(st, 200)
            dump = web_server.dump_summary(self.httpd.registry)
            self.assertEqual([r for r in dump["platforms"] if r["id"] == p],
                             [{"id": p, "name": "beta", "monitored": False}])
            self.httpd.registry.refresh(force=True)
        self.assertEqual(reads.seen, [], "files of an unmonitored loop were read")

    def test_watched_project_turned_off_drops_its_stream(self):
        reg, hub = self.httpd.registry, self.httpd.hub
        plat = reg.get(self.pb)
        client = web_server.Client()
        hub.add(plat, client, plat.snapshot())
        self.assertEqual(self.monitor(self.pb, False)[0], 200)
        end = time.time() + 5
        while client.alive and time.time() < end:
            time.sleep(0.05)
        self.assertFalse(client.alive)
        while self.pb in hub.watched and time.time() < end + 5:  # a tick already under way may still finish
            time.sleep(0.05)
        self.assertNotIn(self.pb, hub.watched)
        with Reads(self.b) as reads:
            time.sleep(1.5)  # a few watcher ticks
        self.assertEqual(reads.seen, [])

    def test_on_again_reads_fresh(self):
        old = self.httpd.registry.get(self.pb)
        old.snapshot()
        self.assertEqual(self.monitor(self.pb, False)[0], 200)
        self.assertEqual(self.monitor(self.pb, True)[0], 200)
        self.assertEqual(self.req("GET", "/api/snapshot?p=%s" % self.pb)[0], 200)
        self.assertIsNot(self.httpd.registry.get(self.pb), old)  # caches dropped
        row = self.rows()[self.pb]
        self.assertTrue(row["monitored"])
        self.assertEqual(row["steps_total"], old.summary()["steps_total"])


if __name__ == "__main__":
    unittest.main()
