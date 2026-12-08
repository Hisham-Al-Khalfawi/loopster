"""Series API tests (S006, CHARTS § 5): GET /api/series, /api/series/projects and /api/timeline on two fixture
platforms. Strict argument validation (400), unknown keys (404), ETag (304), gzip over 8 KB and the per-version
cache."""
import gzip
import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
import server as web_server  # noqa: E402
from test_model import ALPHA, BETA, GAMMA, rec, write  # noqa: E402
from test_server import git  # noqa: E402


def make_platform(root, n_done):
    lp = os.path.join(root, "loopster")
    write(os.path.join(lp, "runner.sh"), "#!/bin/bash\n")
    write(os.path.join(lp, "archive", "20261101-1000-x-alpha", "TASKS.md"), ALPHA)
    write(os.path.join(lp, "TASKS.md"), BETA)
    rows = [rec("x-beta", "S00%d" % (i + 1), "done", 120, 50, "haiku-low", started=1000 + 500 * i) for i in range(n_done)]
    write(os.path.join(lp, "metrics.jsonl"), "".join(json.dumps(r) + "\n" for r in rows))
    write(os.path.join(lp, "PROGRESS.md"), "# Loop progress log\n\n---\n")
    write(os.path.join(lp, "queue", "20261102110000-x-gamma.md"), GAMMA)
    write(os.path.join(lp, "loopster.log"), "[2026-11-02 09:00:00 UTC] --- iteration 1 [x-beta]: step S001\n"
          "[2026-11-02 10:00:00 UTC] step done: S001 [x-beta]\n")
    git(root, "init", "-q")
    git(root, "add", "loopster")
    git(root, "commit", "-q", "-m", "chore(loopster): start program x-beta")


class SeriesApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="loop-web-series-api-")
        cls.roots = [os.path.join(cls.tmp, "one"), os.path.join(cls.tmp, "two")]
        make_platform(cls.roots[0], 1)
        make_platform(cls.roots[1], 2)
        cls.httpd = web_server.make_server(0, roots=cls.roots)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.pid = web_server.platform_id(os.path.realpath(cls.roots[0]))

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=os.name == "nt")  # read-only git objects on Windows

    def req(self, path, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        c.putrequest("GET", path, skip_host=True, skip_accept_encoding=True)
        c.putheader("Host", "127.0.0.1:%d" % self.port)
        for k, v in (headers or {}).items():
            c.putheader(k, v)
        c.endheaders()
        r = c.getresponse()
        body = r.read()
        c.close()
        if r.getheader("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
        return r, body

    def ok(self, path, headers=None):
        r, body = self.req(path, headers)
        self.assertEqual(r.status, 200, body[:300])
        self.assertEqual(r.getheader("Cache-Control"), "no-store")
        return r, json.loads(body)

    def test_phase_series_shape(self):
        r, d = self.ok("/api/series?p=%s&level=phase" % self.pid)
        self.assertEqual((d["level"], d["key"], d["unit"], d["points"]), ("phase", "all", "steps", 1000))
        self.assertTrue(d["version"])
        self.assertEqual(d["platform"], os.path.basename(self.roots[0]))
        self.assertIn("waits", d)
        self.assertTrue(r.getheader("ETag").startswith('"%s-' % d["version"]))
        keys = [s["key"] for s in d["series"]]
        self.assertIn("active:x-beta", keys)

    def test_topic_and_step_levels(self):
        _, d = self.ok("/api/series?p=%s&level=topic&key=active:x-beta&unit=time" % self.pid)
        self.assertEqual([s["kind"] for s in d["series"]], ["topic", "topic"])
        _, d = self.ok("/api/series?p=%s&level=step&key=build&unit=count&points=10&from=0&to=%d"
                       % (self.pid, int(time.time())))
        self.assertEqual((d["points"], d["from"]), (50, 0))  # clamped up to 50
        self.assertEqual(len(d["steps"]), 1)
        _, d = self.ok("/api/series?p=%s&level=step&key=build&points=99999" % self.pid)
        self.assertEqual(d["points"], 4000)

    def test_bad_args_400(self):
        p = self.pid
        bad = ["level=project", "level=nope", "", "level=phase&unit=pct", "level=phase&points=abc",
               "level=phase&points=-5", "level=phase&from=abc", "level=phase&from=10&to=5",
               "level=phase&to=%d" % (int(time.time()) + 401 * 86400), "level=phase&from=-1",
               "level=phase&bogus=1", "level=phase&level=topic", "level=topic", "level=step",
               "level=topic&key=../../etc", "level=phase&key=" + "x" * 300]
        for qs in bad:
            r, body = self.req("/api/series?p=%s&%s" % (p, qs))
            self.assertEqual(r.status, 400, qs + " " + body.decode()[:200])
        for path in ("/api/series?level=phase", "/api/series/projects?unit=nope", "/api/series/projects?p=x",
                     "/api/timeline?p=%s&points=10" % p, "/api/timeline?p=%s&from=9&to=3" % p):
            self.assertEqual(self.req(path)[0].status, 400, path)

    def test_unknown_key_404(self):
        for path in ("/api/series?p=%s&level=topic&key=active:nope" % self.pid,
                     "/api/series?p=%s&level=step&key=a:nope" % self.pid,
                     "/api/series?p=%s&level=phase&key=active:x-beta" % self.pid,
                     "/api/series?p=unknownplatform&level=phase",
                     "/api/timeline?p=%s&key=q:nope" % self.pid):
            self.assertEqual(self.req(path)[0].status, 404, path)

    def test_etag_304_and_cache(self):
        path = "/api/series?p=%s&level=phase&unit=count" % self.pid
        r, _ = self.ok(path)
        etag = r.getheader("ETag")
        r2, body = self.req(path, {"If-None-Match": etag})
        self.assertEqual((r2.status, body), (304, b""))
        self.assertEqual(r2.getheader("ETag"), etag)
        other = self.ok("/api/series?p=%s&level=phase&unit=time" % self.pid)[0].getheader("ETag")
        self.assertNotEqual(other, etag)
        plat = self.httpd.registry.get(self.pid)
        self.assertTrue(plat._series)  # cached per (version, args)

    def test_gzip_over_8k(self):
        r, body = self.req("/api/series?p=%s&level=phase" % self.pid, {"Accept-Encoding": "gzip"})
        self.assertEqual(r.status, 200)
        if len(body) > web_server.GZIP_MIN:
            self.assertEqual(r.getheader("Content-Encoding"), "gzip")
        else:
            self.assertIsNone(r.getheader("Content-Encoding"))

    def test_projects_route(self):
        r, d = self.ok("/api/series/projects?unit=steps")
        self.assertEqual(d["level"], "project")
        self.assertEqual(len(d["series"]), 2)
        self.assertEqual(d["errors"], [])
        etag = r.getheader("ETag")
        self.assertEqual(self.req("/api/series/projects?unit=steps", {"If-None-Match": etag})[0].status, 304)
        self.assertNotEqual(self.ok("/api/series/projects?unit=count")[0].getheader("ETag"), etag)

    def test_timeline_route(self):
        r, d = self.ok("/api/timeline?p=%s&key=build" % self.pid)
        self.assertIn("lanes", d)
        self.assertIn("attempts", d)
        self.assertIn("waits", d)
        self.assertEqual(self.req("/api/timeline?p=%s&key=build" % self.pid,
                                  {"If-None-Match": r.getheader("ETag")})[0].status, 304)
        self.ok("/api/timeline?p=%s" % self.pid)  # key defaults to build

    def test_new_wait_changes_etag(self):
        # loopster.log is not in the tree version: a wait band that starts while the tree stays the same must
        # still reach the page (S007: no 304 and no cached body without it)
        pid = web_server.platform_id(os.path.realpath(self.roots[1]))
        for path in ("/api/series?p=%s&level=phase" % pid, "/api/timeline?p=%s" % pid):
            self.ok(path)  # warm the cache
        r1, d1 = self.ok("/api/series?p=%s&level=phase" % pid)
        t1, e1 = self.ok("/api/timeline?p=%s" % pid)
        self.assertEqual([w for w in d1["waits"] if w["kind"] == "usage_wait"], [])
        with open(os.path.join(self.roots[1], "loopster", "loopster.log"), "a", encoding="utf-8") as f:
            f.write("[2026-11-02 10:01:00 UTC] account usage limit reached; waiting 5 min (until 10:06 UTC), "
                    "then retrying step S002 (wait 1).\n")
        r2, d2 = self.req("/api/series?p=%s&level=phase" % pid, {"If-None-Match": r1.getheader("ETag")})
        self.assertEqual(r2.status, 200)
        self.assertEqual([w["kind"] for w in json.loads(d2)["waits"] if w["kind"] == "usage_wait"], ["usage_wait"])
        t2, e2 = self.req("/api/timeline?p=%s" % pid, {"If-None-Match": t1.getheader("ETag")})
        self.assertEqual(t2.status, 200)
        self.assertIn("usage_wait", [w["kind"] for w in json.loads(e2)["waits"]])


if __name__ == "__main__":
    unittest.main()
