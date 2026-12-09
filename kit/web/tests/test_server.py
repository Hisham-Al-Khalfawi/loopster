"""HTTP server tests (S007): routes, method and Host guards, static whitelist, ETag 304, security headers.

Starts the web server (server.py) on a free port of 127.0.0.1 against a fixture platform (a temp git repository with a
loopster/ folder built from test_model's fixture programs)."""
import gzip
import http.client
import json
import os
import shutil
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
sys.path.insert(0, HERE)
import server as web_server  # noqa: E402
from test_model import ALPHA, BETA, GAMMA, rec, write  # noqa: E402


def git(root, *args):
    subprocess.run(["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "commit.gpgsign=false"] + list(args), check=True, capture_output=True)


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="loop-web-server-")
        root = cls.root = os.path.join(cls.tmp, "plat")
        lp = os.path.join(root, "loopster")
        write(os.path.join(lp, "runner.sh"), "#!/bin/bash\n")
        write(os.path.join(lp, "archive", "20261101-1000-x-alpha", "TASKS.md"), ALPHA)
        write(os.path.join(lp, "TASKS.md"), BETA.replace(
            "Beta one. Verify: ok.\n", "Beta one. Verify: ok.\n  - Note from S000: mind the gap.\n"))
        write(os.path.join(lp, "metrics.jsonl"), json.dumps(rec("x-beta", "S001", "done", 120, 50, "haiku-low")) + "\n")
        write(os.path.join(lp, "PROGRESS.md"), "# Loop progress log\n\n---\n\n"
              "### S001 — DONE — 2026-11-02 10:00 UTC\n- Did: beta one.\n- Commit: this commit\n")
        write(os.path.join(lp, "queue", "20261102110000-x-gamma.md"), GAMMA)
        write(os.path.join(lp, "loopster.log"), "[2026-11-02 09:00:00 UTC] --- iteration 1 [x-beta]: step S001\n"
              "[2026-11-02 10:00:00 UTC] step done: S001 [x-beta]\n")
        write(os.path.join(lp, "OWNER_QUEUE.md"), "# Owner queue\n\n- 2026-11-02 \u00b7 pick a colour\n")
        write(os.path.join(root, ".env"), "SECRET=do-not-serve\n")
        git(root, "init", "-q")
        git(root, "add", "loopster")
        git(root, "commit", "-q", "-m", "chore(loopster): start program x-beta")
        write(os.path.join(lp, "work.txt"), "x\n")
        git(root, "add", "loopster/work.txt")
        git(root, "commit", "-q", "-m", "feat: beta one [S001]")
        cls.listing = cls.files(root)
        cls.httpd = web_server.make_server(0, roots=[root])
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.pid = web_server.platform_id(os.path.realpath(root))

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=os.name == "nt")  # read-only git objects on Windows

    @staticmethod
    def files(root):
        out = []
        for d, dirs, fs in os.walk(root):
            dirs[:] = [x for x in dirs if x != ".git"]
            out += [os.path.relpath(os.path.join(d, f), root) for f in fs]
        return sorted(out)

    def req(self, method, path, host=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        h = {"Host": host or "127.0.0.1:%d" % self.port}
        h.update(headers or {})
        c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        for k, v in h.items():
            c.putheader(k, v)
        c.endheaders()
        r = c.getresponse()
        body = r.read()
        c.close()
        if r.getheader("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
        return r, body

    def get_json(self, path):
        r, body = self.req("GET", path)
        self.assertEqual(r.status, 200, body[:300])
        self.assertEqual(r.getheader("Cache-Control"), "no-store")
        return json.loads(body)

    def test_bind_is_loopback_only(self):
        self.assertEqual(self.httpd.server_address[0], "127.0.0.1")

    def test_static_routes_and_security_headers(self):
        for path, ctype in (("/", "text/html"), ("/charts.js", "text/javascript"), ("/explain.js", "text/javascript"), ("/cardlog.js", "text/javascript"), ("/filters.js", "text/javascript"), ("/nest.js", "text/javascript"), ("/worktime.js", "text/javascript"), ("/stepstate.js", "text/javascript"), ("/panel.js", "text/javascript"), ("/monitor.js", "text/javascript"), ("/app.js", "text/javascript"),
                            ("/view.js", "text/javascript"), ("/tips.js", "text/javascript"), ("/docs.js", "text/javascript"), ("/brand.js", "text/javascript"),
                            ("/brand/icon-32.png", "image/png"), ("/brand/lobster-claws.png", "image/png"),
                            ("/app.css", "text/css")):
            r, body = self.req("GET", path)
            self.assertEqual(r.status, 200, path)
            self.assertTrue(r.getheader("Content-Type").startswith(ctype), path)
            self.assertIn("default-src 'self'", r.getheader("Content-Security-Policy"))
            self.assertEqual(r.getheader("X-Content-Type-Options"), "nosniff")
            self.assertEqual(r.getheader("X-Frame-Options"), "DENY")
            self.assertIsNone(r.getheader("Access-Control-Allow-Origin"))
            self.assertTrue(body)
        r, body = self.req("HEAD", "/")
        self.assertEqual((r.status, body), (200, b""))

    def test_brand_images_served_unzipped_and_every_page_shows_the_lockup(self):
        """4.3 S004 (OWNER-UX § 6c): every brand image is a real PNG under the CSP, never gzipped (already
        compressed); each page has the three-layer lockup, the author credit, the favicon and brand.js."""
        for name in web_server.BRAND_IMAGES:
            r, body = self.req("GET", "/brand/%s.png" % name, headers={"Accept-Encoding": "gzip"})
            self.assertEqual(r.status, 200, name)
            self.assertEqual(r.getheader("Content-Type"), "image/png", name)
            self.assertIsNone(r.getheader("Content-Encoding"), name)
            self.assertTrue(body.startswith(b"\x89PNG\r\n\x1a\n"), name)
            self.assertIn("img-src 'self'", r.getheader("Content-Security-Policy"))
        self.assertEqual(self.req("GET", "/brand/nope.png")[0].status, 404)
        for path in ("/", "/overview", "/sessions"):
            html = self.req("GET", path)[1].decode()
            for frag in ('id="about-open"', 'logo-body', 'logo-claws', 'logo-claw-upper', 'logo-claw-lower', 'logo-word-o1', 'logo-word-o2', 'logo-glow', 'logo-word',
                         '<span class="sr-only">Loopster</span>', 'by Hisham Al-Khalfawi', 'id="brand-ver"',
                         'href="/brand/icon-32.png"', 'rel="apple-touch-icon"', '<script src="/brand.js" defer>'):
                self.assertIn(frag, html, path)
            self.assertNotIn("Loop " + "dashboard", html)  # split so the step grep stays empty

    def test_methods_other_than_get_head_get_405(self):
        for m in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS"):
            r, _ = self.req(m, "/api/platforms")
            self.assertEqual(r.status, 405, m)
            self.assertEqual(r.getheader("Allow"), "GET, HEAD")
        for m in ("PROPFIND", "FOO", "TRACE"):  # methods with no do_* handler too (S010)
            r, body = self.req(m, "/api/platforms")
            self.assertEqual(r.status, 405, m)
            self.assertEqual(r.getheader("Allow"), "GET, HEAD")
            self.assertEqual(r.getheader("X-Content-Type-Options"), "nosniff")

    def test_bad_host_gets_403(self):
        for host in ("evil.example:%d" % self.port, "127.0.0.1:1", "localhost", "127.0.0.1.nip.io:%d" % self.port):
            r, _ = self.req("GET", "/api/platforms", host=host)
            self.assertEqual(r.status, 403, host)
        r, _ = self.req("GET", "/api/platforms", host="localhost:%d" % self.port)
        self.assertEqual(r.status, 200)

    def test_duplicate_host_or_foreign_absolute_target_gets_403(self):  # S010
        good = "127.0.0.1:%d" % self.port
        for first, second in ((good, "evil.example:1"), ("evil.example:1", good), (good, good)):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
            c.putrequest("GET", "/api/platforms", skip_host=True, skip_accept_encoding=True)
            c.putheader("Host", first)
            c.putheader("Host", second)
            c.endheaders()
            r = c.getresponse()
            r.read()
            c.close()
            self.assertEqual(r.status, 403, (first, second))
        r, _ = self.req("GET", "http://evil.example/api/platforms")
        self.assertEqual(r.status, 403)
        r, _ = self.req("GET", "http://%s/api/platforms" % good)
        self.assertEqual(r.status, 200)

    def test_paths_outside_whitelist_get_404(self):
        for path in ("/../", "/../.env", "/%2e%2e/.env", "/.env", "/index.html", "/server.py", "//etc/passwd",
                     "/app.js/", "/api/", "/api/nope", "/events/../app.js"):
            r, body = self.req("GET", path)
            self.assertEqual(r.status, 404, path)
            self.assertNotIn(b"do-not-serve", body)

    def test_config_gives_the_display_zone(self):
        with mock.patch.dict(os.environ, {"LOOPSTER_TZ": "+05:30"}):
            cfg = self.get_json("/api/config")
        self.assertEqual(cfg["display_tz"], {"mode": "fixed", "offset_min": 330, "label": "GMT+5:30"})

    def test_config_gives_the_plan_usage(self):
        """OWNER-UX § 6c.2 A (4.4 S020): pages without a snapshot take the account-wide plan usage from /api/config."""
        rec = {"updated": 1, "five_hour": {"used_percentage": 91, "resets_at": 2}}
        with mock.patch.object(web_server.D, "read_plan_usage", return_value=rec):
            self.assertEqual(self.get_json("/api/config")["plan"], rec)
        with mock.patch.object(web_server.D, "read_plan_usage", return_value=None):
            self.assertIsNone(self.get_json("/api/config")["plan"])

    def test_config_and_snapshot_give_the_usage_view(self):
        """OWNER-UX § 1 (4.5 S001): /api/config and the snapshot carry the Usage rows built from every window."""
        rec = {"updated": 1000, "rate_limits": {"five_hour": {"used_percentage": 37, "resets_at": 9999999999},
                                                "seven_day": {"used_percentage": 22, "resets_at": 9999999999}}}
        with mock.patch.object(web_server.D, "read_plan_usage", return_value=rec):
            u = self.get_json("/api/config")["usage"]
            self.assertTrue(u["available"])
            self.assertEqual([r["key"] for r in u["rows"]], ["five_hour", "seven_day"])
            self.assertEqual(self.get_json("/api/snapshot?p=" + self.pid)["usage"]["rows"][1]["used_percentage"], 22)
        with mock.patch.object(web_server.D, "read_plan_usage", return_value=None):
            self.assertFalse(self.get_json("/api/config")["usage"]["available"])

    def test_config_says_read_only(self):
        """OWNER-UX § 6c.2 D (4.4 S022): a read-only server (no token) hides the monitoring switch."""
        self.assertIs(self.get_json("/api/config")["read_only"], True)
        with mock.patch.object(self.httpd, "auth", object()):
            self.assertIs(self.get_json("/api/config")["read_only"], False)

    def test_platforms(self):
        plats = self.get_json("/api/platforms")
        self.assertEqual(len(plats), 1)
        p = plats[0]
        self.assertEqual(p["id"], self.pid)
        self.assertEqual(p["name"], "plat")
        self.assertEqual(p["program"], "x-beta")
        self.assertEqual((p["steps_done"], p["steps_total"]), (1, 4))
        self.assertIs(p["runner_active"], False)
        self.assertEqual((p["stop_flag"], p["hold"], p["wait"]), (False, False, None))
        self.assertIs(p["stop_after"], False)

    def test_platforms_logo_facts(self):
        """OWNER-UX § 6c (4.3 S005): the logo state reads the stop flag, a live owner hold and the wait kind."""
        st = os.path.join(self.root, "loopster", ".state")
        stop, hold, wait = (os.path.join(self.root, ".git", "loop-stop"), os.path.join(st, "owner_hold"), os.path.join(st, "wait"))
        after = os.path.join(st, "owner_stop_after_program")
        try:
            write(stop, "")
            write(hold, "until=0\nreason=lunch\n")
            write(wait, "kind=usage\nuntil=0\nreason=x\nsince=1\n")
            p = self.get_json("/api/platforms")[0]
            self.assertIs(p["stop_flag"], True)
            self.assertIs(p["hold"], True)
            self.assertIsNone(p["wait"])  # the runner is not alive: a left-over wait file says nothing
            write(hold, "until=%d\n" % (time.time() - 60))
            self.assertIs(self.get_json("/api/platforms")[0]["hold"], False)  # an expired hold
            plat = self.httpd.registry.platforms[self.pid]
            self.assertEqual(plat.logo_facts(True)["wait"], {"kind": "usage"})
            # 4.4 S020 (§ 6c.2 B): a stop after program the owner asked for
            self.assertIs(self.get_json("/api/platforms")[0]["stop_after"], False)
            write(after, "")
            self.assertIs(self.get_json("/api/platforms")[0]["stop_after"], True)
        finally:
            for f in (stop, hold, wait, after):
                if os.path.exists(f):
                    os.remove(f)

    def test_platforms_stop_pending(self):
        """4.5 S009z: a pending kit upgrade (`.state/owner_upgrade` at=step|program) is a stop the runner will make."""
        up = os.path.join(self.root, "loopster", ".state", "owner_upgrade")
        try:
            self.assertIsNone(self.get_json("/api/platforms")[0]["stop_pending"])
            for at in ("step", "program"):
                write(up, "at=%s\nby=owner\nt=%d\n" % (at, time.time()))
                self.assertEqual(self.get_json("/api/platforms")[0]["stop_pending"], {"kind": "upgrade", "at": at})
            write(up, "at=sometime\n")  # the runner only acts on step or program
            self.assertIsNone(self.get_json("/api/platforms")[0]["stop_pending"])
        finally:
            if os.path.exists(up):
                os.remove(up)

    def test_snapshot(self):
        s = self.get_json("/api/snapshot?p=" + self.pid)
        self.assertEqual(s["program"], "x-beta")
        self.assertEqual((s["steps_done"], s["steps_total"]), (1, 4))
        self.assertIn("tree_version", s)
        self.assertIn("log_offset", s)
        self.assertNotIn("done_steps", s)
        self.assertNotIn("programs", s["build"])

    def test_every_collect_key_reaches_snapshot_or_tree(self):  # S013
        import status as S
        st = S.collect(os.path.join(self.root, "loopster"), runner_active=False)
        snap = self.get_json("/api/snapshot?p=" + self.pid)
        tree = self.get_json("/api/tree?p=" + self.pid)
        missing = [k for k in st if k not in snap and k not in tree["status"]]
        self.assertEqual(missing, [])

    def test_snapshot_tokens_panel(self):  # S013: kit/dashboard.py TOKENS figures
        t = self.get_json("/api/snapshot?p=" + self.pid)["tokens"]
        self.assertEqual((t["spent"], t["sessions"]), (50, 1))
        self.assertAlmostEqual(t["cost"], 1.0)
        for k in ("week_tokens", "week_cost", "week_start", "week_known", "expected_build", "expected_left",
                  "projected_left", "efficiency", "finished", "last_hour", "day_rate", "median_step", "mix", "models",
                  "live"):
            self.assertIn(k, t)

    def test_unknown_platform_404_and_bad_params_400(self):
        r, _ = self.req("GET", "/api/snapshot?p=nope-000000")
        self.assertEqual(r.status, 404)
        r, _ = self.req("GET", "/api/snapshot?p=" + self.root)
        self.assertEqual(r.status, 404)
        r, _ = self.req("GET", "/api/snapshot")
        self.assertEqual(r.status, 400)
        r, _ = self.req("GET", "/api/log?p=%s&n=abc" % self.pid)
        self.assertEqual(r.status, 400)
        r, _ = self.req("GET", "/api/step?p=%s&program=active:x-beta&step=../x" % self.pid)
        self.assertEqual(r.status, 400)
        r, _ = self.req("GET", "/api/step?p=%s&program=/etc&step=S001" % self.pid)
        self.assertEqual(r.status, 400)
        r, _ = self.req("GET", "/api/step?p=%s&program=active:x-beta&step=S099" % self.pid)
        self.assertEqual(r.status, 404)

    def test_tree_etag_304(self):
        r, body = self.req("GET", "/api/tree?p=" + self.pid, headers={"Accept-Encoding": "gzip"})
        self.assertEqual(r.status, 200)
        etag = r.getheader("ETag")
        self.assertTrue(etag and etag.startswith('"'))
        t = json.loads(body)
        self.assertEqual([p["key"] for p in t["programs"]],
                         ["a:20261101-1000-x-alpha", "active:x-beta", "q:20261102110000-x-gamma"])
        self.assertIn("step_fields", t)
        row = t["programs"][1]["phases"][0]["steps"][0]
        self.assertEqual(row[t["step_fields"].index("id")], "S001")
        self.assertIn("done_steps", t["status"])
        self.assertIn("running", t["aggregates"])
        self.assertEqual('"%s"' % t["version"], etag)
        r, body = self.req("GET", "/api/tree?p=" + self.pid, headers={"If-None-Match": etag})
        self.assertEqual((r.status, body), (304, b""))
        self.assertEqual(r.getheader("ETag"), etag)
        r, _ = self.req("GET", "/api/tree?p=" + self.pid, headers={"If-None-Match": '"other"'})
        self.assertEqual(r.status, 200)

    def test_log(self):
        d = self.get_json("/api/log?p=%s&n=5000" % self.pid)
        self.assertEqual([e["type"] for e in d["events"]], ["iteration_start", "step_done"])
        self.assertEqual(d["offset"], os.path.getsize(os.path.join(self.root, "loopster", "loopster.log")))
        d = self.get_json("/api/log?p=%s&n=1" % self.pid)
        self.assertEqual([e["type"] for e in d["events"]], ["step_done"])

    def test_log_filters(self):
        """4.4 S009 (OWNER-UX § 6j): older events for the Logs filters: since / until (epoch s) and kind (types)."""
        t9 = 1793610000  # 2026-11-02 09:00:00 UTC
        types = lambda q: [e["type"] for e in self.get_json("/api/log?p=%s%s" % (self.pid, q))["events"]]
        self.assertEqual(types("&until=%d" % (t9 + 3600)), ["iteration_start"])
        self.assertEqual(types("&since=%d" % (t9 + 1)), ["step_done"])
        self.assertEqual(types("&kind=step_done,stuck"), ["step_done"])
        self.assertEqual(types("&kind=stuck"), [])
        self.assertEqual(types("&since=%d&until=%d&kind=iteration_start" % (t9, t9 + 1)), ["iteration_start"])
        for bad in ("&since=x", "&until=1.5e", "&kind=" + "a" * 300, "&kind=Bad-Type"):
            r, _ = self.req("GET", "/api/log?p=%s%s" % (self.pid, bad))
            self.assertEqual(r.status, 400, bad)

    def test_tree_has_owner_queue_lines(self):
        d = self.get_json("/api/tree?p=%s" % self.pid)
        self.assertEqual(d["owner_queue"], ["- 2026-11-02 \u00b7 pick a colour"])

    def test_step(self):
        d = self.get_json("/api/step?p=%s&program=active:x-beta&step=S001" % self.pid)
        self.assertIn("Beta one", d["text"])
        self.assertIn("Note from S000: mind the gap.", d["text"])
        self.assertEqual([e["status"] for e in d["progress"]], ["DONE"])
        self.assertEqual([c["subject"] for c in d["commits"]], ["feat: beta one [S001]"])
        d = self.get_json("/api/step?p=%s&program=q:20261102110000-x-gamma&step=S001" % self.pid)
        self.assertIn("Gamma one", d["text"])
        self.assertEqual((d["progress"], d["commits"]), ([], []))

    def test_platform_folder_unchanged(self):
        for path in ("/api/platforms", "/api/snapshot?p=" + self.pid, "/api/tree?p=" + self.pid,
                     "/api/log?p=" + self.pid, "/api/step?p=%s&program=active:x-beta&step=S001" % self.pid):
            self.req("GET", path)
        self.assertEqual(self.files(self.root), self.listing)



class LogoHealthTest(unittest.TestCase):
    """4.11 logo body (LOGO-HEALTH.md § 2): each monitored /api/platforms row carries the health facts the logo's
    body needs, taken from the Warnings worker's stored results: `runner_stopped` (this project's P9) and
    `machine_health` {busy, disk_low} (A8, A6)."""

    def setUp(self):
        from test_monitor import make_plat
        self.tmp = tempfile.mkdtemp(prefix="loop-web-logohealth-")
        self.env = mock.patch.dict(os.environ, {"LOOPSTER_WEB_STATE": os.path.join(self.tmp, "webstate"),
                                                "LOOPSTER_HOME": os.path.join(self.tmp, "kithome")})
        self.env.start()
        self.a, self.b = make_plat(self.tmp, "alpha"), make_plat(self.tmp, "beta")
        self.reg = web_server.Registry(roots=[self.a, self.b])
        self.w = self.reg.warnings
        self.w.machine_reader = lambda paths, quick=False: {"load_per_cpu": 0.1, "mem_free_pct": 80}
        self.disk = mock.patch.object(web_server, "shutil_disk_usage",
                                      return_value=mock.Mock(free=1 << 39))
        self.disk.start()
        self.pa = web_server.platform_id(self.a)

    def tearDown(self):
        self.disk.stop()
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def rows(self):
        return {r["name"]: r for r in web_server.platform_rows(self.reg)}

    def test_healthy_machine_and_runners(self):
        for r in self.rows().values():
            self.assertIsNone(r["runner_stopped"])
            self.assertEqual(r["machine_health"], {"busy": False, "disk_low": False})

    def test_stale_marker_busy_machine_and_low_disk(self):
        write(os.path.join(self.a, "loopster", ".state", "runner-alive"),
              "pid=999999\nboot=an-older-boot\nstarted=%d\n" % (int(time.time()) - 600))
        self.w.machine_reader = lambda paths, quick=False: {"load_per_cpu": 2.5, "mem_free_pct": 50}
        self.disk.stop()
        self.disk = mock.patch.object(web_server, "shutil_disk_usage",
                                      return_value=mock.Mock(free=100 << 20))
        self.disk.start()
        rows = self.rows()
        st = rows["alpha"]["runner_stopped"]
        self.assertEqual(set(st), {"cause", "text", "since"})
        self.assertTrue(st["cause"] and st["text"])
        self.assertIsInstance(st["since"], int)
        self.assertIsNone(rows["beta"]["runner_stopped"])
        for r in rows.values():                                   # machine-wide: the same on every row
            self.assertEqual(r["machine_health"], {"busy": True, "disk_low": True})

    def test_unmonitored_row_has_neither_field(self):
        self.reg.monitor.set(self.pa, False, "test", "alpha")
        r = self.rows()["alpha"]
        self.assertEqual(r["monitored"], False)
        self.assertNotIn("runner_stopped", r)
        self.assertNotIn("machine_health", r)

    def test_before_any_pass_the_facts_are_null(self):
        self.w.background, self.w._stop = True, True              # a server whose worker has not finished yet
        for r in self.rows().values():
            self.assertIsNone(r["runner_stopped"])
            self.assertIsNone(r["machine_health"])

    def test_request_reads_only_the_stored_facts(self):
        write(os.path.join(self.a, "loopster", ".state", "runner-alive"),
              "pid=999999\nboot=an-older-boot\nstarted=%d\n" % (int(time.time()) - 600))
        self.w.refresh_all()                                      # the worker's pass
        self.w.background, self.w._stop = True, True

        def boom(*a, **k):
            raise AssertionError("read inside a request")
        self.w.machine_reader = boom
        with mock.patch.object(web_server.health, "runner_state", boom):
            rows = self.rows()
        self.assertEqual(set(rows["alpha"]["runner_stopped"]), {"cause", "text", "since"})
        self.assertEqual(rows["beta"]["machine_health"], {"busy": False, "disk_low": False})


class BindTest(unittest.TestCase):
    def test_bind_does_no_reverse_dns(self):
        # http.server's server_bind calls socket.getfqdn: a reverse DNS lookup that stalled the
        # server's start for over 30 s on macOS CI runners
        with mock.patch("socket.getfqdn", side_effect=AssertionError("getfqdn called")):
            httpd = web_server.make_server(0, roots=[])
        try:
            self.assertEqual(httpd.server_name, web_server.HOST)
            self.assertGreater(httpd.server_port, 0)
        finally:
            httpd.server_close()


class StaticCacheTest(unittest.TestCase):
    """4.11 S008b1: page files are served from memory, keyed by (mtime_ns, size), so a busy server does not open
    and read them on every request; an edited file is read again."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="loop-web-static-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = os.path.join(self.tmp, "app.css")
        with open(self.path, "wb") as f:
            f.write(b"body{}")
        p = mock.patch.object(web_server, "WEB", self.tmp)
        p.start()
        self.addCleanup(p.stop)
        web_server.STATIC_CACHE.clear()
        self.addCleanup(web_server.STATIC_CACHE.clear)

    def test_second_request_does_not_open_the_file(self):
        self.assertEqual(web_server.static_body("app.css"), b"body{}")
        with mock.patch.object(web_server, "open", create=True, side_effect=AssertionError("opened")) as o:
            self.assertEqual(web_server.static_body("app.css"), b"body{}")
        o.assert_not_called()

    def test_changed_file_is_served_new(self):
        self.assertEqual(web_server.static_body("app.css"), b"body{}")
        st = os.stat(self.path)
        with open(self.path, "wb") as f:
            f.write(b"body{color:red}")
        os.utime(self.path, ns=(st.st_atime_ns, st.st_mtime_ns + 1000))
        self.assertEqual(web_server.static_body("app.css"), b"body{color:red}")

    def test_missing_file_raises(self):
        with self.assertRaises(OSError):
            web_server.static_body("gone.js")


if __name__ == "__main__":
    unittest.main()
