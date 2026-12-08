"""Live updates tests (S008): platform discovery (tmux, crontab, scan), the per-platform change watcher and the
SSE stream /events?p=<id> (snapshot, log, tree, heartbeat, dead clients dropped, no recompute when idle).

Runs the web server (server.py) on a free port of 127.0.0.1 against a fixture platform in a temp git repository."""
import hashlib
import http.client
import json
import os
import queue
import shutil
import socket
import subprocess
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


sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from slowmark import slow  # noqa: E402  (run.py skips it unless --all or --slow)


def make_platform(root):
    lp = os.path.join(root, "loopster")
    write(os.path.join(lp, "runner.sh"), "#!/bin/bash\n")
    write(os.path.join(lp, "archive", "20261101-1000-x-alpha", "TASKS.md"), ALPHA)
    write(os.path.join(lp, "TASKS.md"), BETA)
    write(os.path.join(lp, "metrics.jsonl"), json.dumps(rec("x-beta", "S001", "done", 120, 50, "haiku-low")) + "\n")
    write(os.path.join(lp, "PROGRESS.md"), "# Loop progress log\n\n---\n\n"
          "### S001 — DONE — 2026-11-02 10:00 UTC\n- Did: beta one.\n- Commit: this commit\n")
    write(os.path.join(lp, "queue", "20261102110000-x-gamma.md"), GAMMA)
    write(os.path.join(lp, "loopster.log"), "[2026-11-02 09:00:00 UTC] --- iteration 1 [x-beta]: step S001\n"
          "[2026-11-02 10:00:00 UTC] step done: S001 [x-beta]\n")
    git(root, "init", "-q")
    git(root, "add", "loopster")
    git(root, "commit", "-q", "-m", "chore(loopster): start program x-beta")


def listing(root):
    out = []
    for d, dirs, fs in os.walk(root):
        dirs[:] = [x for x in dirs if x != ".git"]
        out += [os.path.relpath(os.path.join(d, f), root) for f in fs]
    return sorted(out)


class SSE:
    """A minimal EventSource: a reader thread parses the stream into (event, data) items on a queue."""

    def __init__(self, port, pid):
        self.conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        self.conn.request("GET", "/events?p=" + pid, headers={"Host": "127.0.0.1:%d" % port})
        self.resp = self.conn.getresponse()
        self.items = queue.Queue()
        self.comments = 0
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        ev, data = "message", []
        try:
            while True:
                line = self.resp.fp.readline()
                if not line:
                    break
                line = line.decode().rstrip("\n")
                if not line:
                    if data:
                        self.items.put((ev, "\n".join(data)))
                    ev, data = "message", []
                elif line.startswith(":"):
                    self.comments += 1
                elif line.startswith("event: "):
                    ev = line[7:]
                elif line.startswith("data: "):
                    data.append(line[6:])
                elif line.startswith("retry: "):
                    self.items.put(("retry", line[7:]))
        except (OSError, ValueError):
            pass
        self.items.put(("closed", ""))

    def next(self, want, timeout):
        """The first item of type `want` within `timeout` s (other items are skipped), else None."""
        end = time.monotonic() + timeout
        while True:
            left = end - time.monotonic()
            if left <= 0:
                return None
            try:
                ev, data = self.items.get(timeout=left)
            except queue.Empty:
                return None
            if ev == want:
                return json.loads(data) if ev not in ("retry", "closed") else data

    def drain(self):
        out = []
        while True:
            try:
                out.append(self.items.get_nowait())
            except queue.Empty:
                return out

    def close(self):
        try:
            self.resp.fp.raw._sock.shutdown(socket.SHUT_RDWR)
        except (OSError, AttributeError):
            pass
        self.conn.close()


class LiveTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="loop-web-live-")
        cls.root = os.path.join(cls.tmp, "plat")
        make_platform(cls.root)
        cls.plan = os.path.join(cls.tmp, "plan-usage.json")  # never the machine's real file (it may change)
        cls._plan, web_server.D.PLAN_FILE = web_server.D.PLAN_FILE, cls.plan
        cls._hb, web_server.HEARTBEAT = web_server.HEARTBEAT, 0.3
        cls.before = listing(cls.root)
        cls.httpd = web_server.make_server(0, roots=[cls.root])
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.pid = web_server.platform_id(os.path.realpath(cls.root))
        cls.plat = cls.httpd.registry.get(cls.pid)

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        web_server.D.PLAN_FILE, web_server.HEARTBEAT = cls._plan, cls._hb
        shutil.rmtree(cls.tmp, ignore_errors=os.name == "nt")  # read-only git objects on Windows

    def wait_for(self, cond, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return True
            time.sleep(0.05)
        return cond()

    @slow
    def test_1_idle_no_recompute_then_touch_sends_snapshot(self):
        c = SSE(self.port, self.pid)
        try:
            self.assertEqual(c.resp.status, 200)
            self.assertTrue(c.resp.getheader("Content-Type").startswith("text/event-stream"))
            self.assertEqual(c.resp.getheader("Cache-Control"), "no-store")
            self.assertEqual(c.next("retry", 5), "3000")
            first = c.next("snapshot", 5)
            self.assertIsNotNone(first)
            self.assertEqual(first["program"], "x-beta")
            self.assertIn("tree_version", first)
            w = self.plat.watch
            n0 = w.recomputes
            time.sleep(2.5)  # unchanged files: the watcher ticks but never recomputes
            self.assertEqual(w.recomputes, n0)
            items = c.drain()
            self.assertEqual([e for e, _ in items if e != "ping"], [])
            self.assertTrue(any(e == "ping" for e, _ in items))  # heartbeats arrived (named events, S058)
            os.utime(os.path.join(self.root, "loopster", "TASKS.md"), ns=(time.time_ns(), time.time_ns() + 10 ** 9))
            t0 = time.monotonic()
            snap = c.next("snapshot", 3)
            self.assertIsNotNone(snap, "no snapshot within 3 s of a touched file")
            self.assertLess(time.monotonic() - t0, 3)
            self.assertNotEqual(snap["tree_version"], first["tree_version"])
            self.assertEqual(w.recomputes, n0 + 1)
            tree = c.next("tree", 2)
            self.assertEqual(tree, {"version": snap["tree_version"]})
            self.assertIsNotNone(snap["avg"])  # the watcher built the tree for the new version
        finally:
            c.close()

    @slow
    def test_2_log_growth_sends_typed_events(self):
        c = SSE(self.port, self.pid)
        try:
            self.assertIsNotNone(c.next("snapshot", 5))
            with open(os.path.join(self.root, "loopster", "loopster.log"), "a", encoding="utf-8") as f:
                f.write("[2026-11-02 10:05:00 UTC] --- iteration 2 [x-beta]: step S002\n"
                        "[2026-13-02 10:05:00 UTC] step done: S099 [x-beta]\n")  # impossible month: no crash
            log = c.next("log", 4)
            self.assertIsNotNone(log, "no log event")
            self.assertEqual([e["type"] for e in log["events"]], ["iteration_start"])  # bad line skipped
            with open(os.path.join(self.root, "loopster", "loopster.log"), "a", encoding="utf-8") as f:
                f.write("[2026-11-02 10:20:00 UTC] step done: S002 [x-beta]\n")
            log = c.next("log", 4)
            self.assertIsNotNone(log, "watcher died after a bad line")
            self.assertEqual([e["type"] for e in log["events"]], ["step_done"])
            self.assertEqual(log["events"][0]["step"], "S002")
            self.assertEqual(log["offset"], os.path.getsize(os.path.join(self.root, "loopster", "loopster.log")))
        finally:
            c.close()

    def test_2b_heartbeat_is_a_named_ping_event(self):
        """4.1 S058: the heartbeat reaches JavaScript (an SSE comment does not): `event: ping` with the server
        time and the watcher's last finished check, so the page can tell a frozen stream or a stuck watcher."""
        c = SSE(self.port, self.pid)
        try:
            self.assertIsNotNone(c.next("snapshot", 5))
            ping = c.next("ping", 3)
            self.assertIsNotNone(ping, "no `event: ping` within 3 s (HEARTBEAT is 0.3 s in this test)")
            self.assertAlmostEqual(ping["t"], time.time(), delta=5)
            self.assertIsInstance(ping["checked"], (int, float))
            self.assertLessEqual(ping["checked"], ping["t"] + 0.01)
            self.assertLess(ping["t"] - ping["checked"], 5)  # the watcher ticks every TICK s
            again = c.next("ping", 3)
            self.assertIsNotNone(again)
            self.assertGreaterEqual(again["t"], ping["t"])
        finally:
            c.close()

    def test_2c_pages_load_the_stale_watchdog(self):
        """4.1 S058: /stale.js is served and both pages load it before their own script and hold the banner."""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("GET", "/stale.js", headers={"Host": "127.0.0.1:%d" % self.port})
            r = conn.getresponse()
            body = r.read().decode()
            self.assertEqual(r.status, 200)
            self.assertTrue(r.getheader("Content-Type").startswith("text/javascript"))
            self.assertIn("LoopStale", body)
        finally:
            conn.close()
        web = os.path.join(HERE, "..")
        for page, script in (("index.html", "/app.js"), ("overview.html", "/hub.js")):
            with open(os.path.join(web, page), encoding="utf-8") as f:
                html = f.read()
            self.assertLess(html.index('src="/stale.js"'), html.index('src="%s"' % script), page)
            for ident in ('id="stale-banner"', 'id="stale-text"', 'id="stale-reload"', 'role="alert"'):
                self.assertIn(ident, html, page)

    def test_3_dead_client_dropped_and_watcher_stops(self):
        c = SSE(self.port, self.pid)
        self.assertIsNotNone(c.next("snapshot", 5))
        self.assertTrue(self.wait_for(lambda: len(self.plat.watch.clients) >= 1, 2))
        c.close()
        self.assertTrue(self.wait_for(lambda: not self.plat.watch.clients, 5), "dead client kept")
        self.assertTrue(self.wait_for(lambda: not self.httpd.hub.running(), 4), "watcher still polling")

    def test_4_unknown_platform_and_head(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", "/events?p=nope-000000", headers={"Host": "127.0.0.1:%d" % self.port})
        self.assertEqual(c.getresponse().status, 404)
        c.close()
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", "/events?p=" + self.pid, headers={"Host": "evil.example:%d" % self.port})
        self.assertEqual(c.getresponse().status, 403)
        c.close()

    def test_9_listing_unchanged(self):
        self.assertEqual(listing(self.root), self.before)


class DiscoveryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="loop-web-disc-")
        self.a = os.path.join(self.tmp, "scan", "alpha")
        self.b = os.path.join(self.tmp, "elsewhere", "beta")
        self.c = os.path.join(self.tmp, "elsewhere", "gamma")
        for r in (self.a, self.b, self.c):
            write(os.path.join(r, "loopster", "runner.sh"), "#!/bin/bash\n")
        self._run = web_server._run
        self._env = os.environ.get("LOOPSTER_WEB_ROOTS")

    def tearDown(self):
        web_server._run = self._run
        if self._env is None:
            os.environ.pop("LOOPSTER_WEB_ROOTS", None)
        else:
            os.environ["LOOPSTER_WEB_ROOTS"] = self._env
        shutil.rmtree(self.tmp)

    @unittest.skipIf(os.name == "nt", "tmux/crontab discovery is POSIX (Windows: Task Scheduler, kit/win/tests)")
    def test_parsers(self):
        h = hashlib.sha1(self.b.encode()).hexdigest()[:6]
        tmux = ("loop-beta-%s\t%s\nloop-web\t/tmp\nwork\t/home\nloop-x-zzzzzz\t/nope\n" % (h, self.b))
        self.assertEqual(web_server.tmux_roots(tmux), [self.b])
        tmux = ("loopster-beta-%s\t%s\nloopster-web\t/tmp\nwork\t/home\nloopster-x-zzzzzz\t/nope\n" % (h, self.b))
        self.assertEqual(web_server.tmux_roots(tmux), [self.b])   # 4.9 session names
        cron = ("@reboot /x/start.sh # loop-kit %s %s\n*/5 * * * * other\n"
                "@reboot y # loop-kit 000000 %s\n" % (h, self.b, self.c))
        self.assertEqual(web_server.cron_roots(cron), [self.b])  # wrong hash: not ours

    @unittest.skipIf(os.name == "nt", "tmux/crontab discovery is POSIX (Windows: Task Scheduler, kit/win/tests)")
    def test_discover_merges_sources(self):
        hb = hashlib.sha1(self.b.encode()).hexdigest()[:6]
        hc = hashlib.sha1(self.c.encode()).hexdigest()[:6]
        os.environ["LOOPSTER_WEB_ROOTS"] = os.path.join(self.tmp, "scan")
        fake = {"tmux": "loop-beta-%s\t%s\n" % (hb, self.b),
                "crontab": "@reboot s # loop-kit %s %s\n@reboot s # loop-kit %s %s\n" % (hb, self.b, hc, self.c)}
        web_server._run = lambda cmd: fake.get(cmd[0], "")
        found = web_server.Registry().discover()
        self.assertEqual(found, {os.path.realpath(self.a): ["scan"], os.path.realpath(self.b): ["cron", "tmux"],
                                 os.path.realpath(self.c): ["cron"]})


if __name__ == "__main__":
    unittest.main()
