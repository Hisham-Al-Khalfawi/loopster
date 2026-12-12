"""The top bar's health: figure chips and
their colours per system, the liveness chip, the 24-hour sample ring and its file, thinning, and GET /api/health
(no token, served from the health thread's last sample, ?history=1)."""
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "engine"))
sys.path.insert(0, HERE)
import health  # noqa: E402
import server as web_server  # noqa: E402
from test_monitor import make_plat  # noqa: E402

LINUX = {"system": "linux", "cpus": 8, "load_per_cpu": 0.7, "cpu_pressure": 11.2, "memory_pressure": 0.0,
         "cpu_busy": None, "mem_free_pct": 80.1,
         "disks": [{"mount": "/", "free_mb": 38317, "projects": ["a"]}, {"mount": "/data", "free_mb": 90000}]}
MACOS = {"system": "darwin", "load_per_cpu": 0.4, "cpu_pressure": None, "cpu_busy": None, "mem_free_pct": 30,
         "disks": [{"mount": "/", "free_mb": 200000}]}
WINDOWS = {"system": "windows", "load_per_cpu": None, "cpu_pressure": None, "cpu_busy": 97, "mem_free_pct": 6,
           "disks": [{"mount": "C:\\", "free_mb": 2048}]}


def by_key(figs):
    return {f["key"]: f for f in figs}


class FiguresTest(unittest.TestCase):
    def test_only_the_figures_each_system_has(self):
        self.assertEqual([f["key"] for f in health.figures(LINUX, {})], ["load", "cpu", "mem", "disk"])
        self.assertEqual([f["key"] for f in health.figures(MACOS, {})], ["load", "mem", "disk"])
        self.assertEqual([f["key"] for f in health.figures(WINDOWS, {})], ["busy", "mem", "disk"])
        self.assertEqual(health.figures(None, {}), [])
        self.assertEqual(health.figures({}, {}), [])

    def test_texts(self):
        f = by_key(health.figures(LINUX, {}))
        self.assertEqual(f["load"]["text"], "load 0.7")
        self.assertEqual(f["cpu"]["text"], "CPU 11 %")
        self.assertEqual(f["mem"]["text"], "mem 80 % free")
        self.assertEqual(f["disk"]["text"], "disk 37 GB")            # the least free disk, 38317 MB
        self.assertEqual(f["disk"]["value"], 37.4)
        self.assertEqual(by_key(health.figures(WINDOWS, {}))["busy"]["text"], "CPU 97 % busy")
        self.assertEqual(by_key(health.figures(WINDOWS, {}))["disk"]["text"], "disk 2 GB")
        self.assertEqual(f["load"]["level_text"], "warning at 1.5")
        self.assertEqual([f[k]["value_text"] for k in ("load", "cpu", "mem", "disk")], ["0.7", "11 %", "80 %", "37 GB"])
        self.assertEqual(by_key(health.figures(WINDOWS, {}))["busy"]["value_text"], "97 %")
        self.assertEqual(f["mem"]["level_text"], "warning below 10 %")

    def test_colour_edges_follow_the_policy_levels(self):
        def st(key, value, policy=None):
            src = {"load": "load_per_cpu", "cpu": "cpu_pressure", "busy": "cpu_busy", "mem": "mem_free_pct"}
            facts = {"disks": [{"free_mb": value * 1024}]} if key == "disk" else {src[key]: value}
            return by_key(health.figures(facts, policy or {}))[key]["state"]
        # load: warn at the level (1.5), red at twice it
        self.assertEqual([st("load", v) for v in (1.4, 1.5, 2.9, 3.0)], ["ok", "warn", "warn", "bad"])
        # CPU pressure: warn at 40, red at 80; processor use: warn at 90, red only at 100 (capped)
        self.assertEqual([st("cpu", v) for v in (39, 40, 79, 80)], ["ok", "warn", "warn", "bad"])
        self.assertEqual([st("busy", v) for v in (89, 90, 99, 100)], ["ok", "warn", "warn", "bad"])
        # free memory: warn below 10 %, red below 5 %; free disk: warn below 5 GB, red below 2.5 GB
        self.assertEqual([st("mem", v) for v in (10, 9.9, 5, 4.9)], ["ok", "warn", "warn", "bad"])
        self.assertEqual([st("disk", v) for v in (5, 4.9, 2.5, 2.4)], ["ok", "warn", "warn", "bad"])
        # the machine policy's own level, and an invalid one falls back to the default
        self.assertEqual(st("load", 1.0, {"warn_load_per_cpu": 0.8}), "warn")
        self.assertEqual(st("load", 1.0, {"warn_load_per_cpu": "x"}), "ok")

    def test_amber_matches_the_overloaded_warning(self):
        for facts in (LINUX, MACOS, WINDOWS, {"load_per_cpu": 1.5, "mem_free_pct": 9}):
            figs, _parts = health.exceeded(facts, {})
            warned = {"load_per_cpu": "load", "cpu_pressure": "cpu", "cpu_busy": "busy", "mem_free_pct": "mem",
                      "disks": "disk"}
            want = {warned[k] for k in figs}
            got = {f["key"] for f in health.figures(facts, {}) if f["state"] != "ok"}
            self.assertEqual(got, want, facts)


class LivenessTest(unittest.TestCase):
    def test_states(self):
        self.assertEqual(health.liveness([])["text"], "no projects")
        self.assertEqual(health.liveness([])["state"], "idle")
        self.assertEqual(health.liveness([{"state": "stopped"}]), {"state": "idle", "text": "idle", "running": 0,
                                                                   "down": 0})
        self.assertEqual(health.liveness([{"state": "running"}, {"state": "stopped"}])["text"], "1 running")
        live = health.liveness([{"state": "running"}, {"state": "stopped_unexpectedly"}])
        self.assertEqual((live["state"], live["text"], live["running"], live["down"]), ("bad", "1 stopped", 1, 1))


class RingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="loop-health-ring-")
        self.path = os.path.join(self.tmp, health.SAMPLES_FILE)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_sample_shape(self):
        rec = health.sample(LINUX, [{"state": "running"}], 1000)
        self.assertEqual(rec, {"t": 1000, "load": 0.7, "cpu": 11.2, "mem": 80.1, "disk": 37.4, "run": 1, "down": 0})
        self.assertEqual(health.sample(None, [], 5), {"t": 5, "run": 0, "down": 0})

    def test_keeps_24_hours_and_drops_older(self):
        r = health.Ring(keep=100, cap=1000)
        for t in range(0, 300, 10):
            r.add({"t": t, "load": t})
        ts = [s["t"] for s in r.items()]
        self.assertEqual(ts[0], 200)            # newer than 290 - 100
        self.assertEqual(ts[-1], 290)
        r.add({"t": 290, "load": 1})            # not newer: ignored
        r.add({"x": 1})                          # no time: ignored
        self.assertEqual(r.items()[-1]["load"], 290)

    def test_file_is_appended_loaded_and_skips_damaged_lines(self):
        r = health.Ring(self.path, keep=1000, cap=50)
        for t in range(100, 110):
            r.add({"t": t, "mem": 50})
        with open(self.path, "a", encoding="utf-8") as f:
            f.write('{"t": 200, "mem":\n')      # a partly written line
            f.write('"text"\n')
        r2 = health.Ring(self.path, keep=1000, cap=50)
        r2.load(150)
        self.assertEqual([s["t"] for s in r2.items()], list(range(100, 110)))
        r3 = health.Ring(self.path, keep=1000, cap=50)
        r3.load(1105)                            # older than keep: gone
        self.assertEqual([s["t"] for s in r3.items()], list(range(106, 110)))

    def test_file_is_rewritten_once_it_grows(self):
        r = health.Ring(self.path, keep=10 ** 6, cap=8)
        for t in range(1, 40):
            r.add({"t": t})
        with open(self.path, encoding="utf-8") as f:
            lines = f.read().splitlines()
        self.assertLessEqual(len(lines), 8 + 8 // 4 + 1)
        self.assertEqual(json.loads(lines[-1])["t"], 39)

    def test_thin_keeps_peaks_and_the_ends(self):
        samples = [{"t": t, "load": 0.5, "mem": 80, "run": 1, "down": 0} for t in range(0, 3000, 1)]
        samples[1234]["load"], samples[2000]["mem"], samples[2500]["down"] = 9.0, 3, 1
        out = health.thin(samples, 100)
        self.assertLessEqual(len(out), 100)
        self.assertEqual(out[-1]["t"], 2999)
        self.assertEqual(max(s["load"] for s in out), 9.0)
        self.assertEqual(min(s["mem"] for s in out), 3)
        self.assertEqual(max(s["down"] for s in out), 1)
        short = [{"t": 1, "load": 1}]
        self.assertEqual(health.thin(short, 100), short)


class HealthApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="loop-web-health-")
        self.envpatch = mock.patch.dict(os.environ, {
            "LOOPSTER_WEB_STATE": os.path.join(self.tmp, "webstate"),
            "LOOPSTER_PLAN_USAGE": os.path.join(self.tmp, "no-plan.json"),
            "LOOPSTER_HOME": os.path.join(self.tmp, "kithome")})
        self.envpatch.start()
        self.a = make_plat(self.tmp, "alpha")
        self.b = make_plat(self.tmp, "beta")
        self.httpd = web_server.make_server(0, roots=[self.a, self.b], read_only=True)
        self.calls = []
        self.httpd.health.reader = self.reader
        self.httpd.registry.warnings.machine_reader = self.reader
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def reader(self, paths, quick=True):
        self.calls.append(quick)
        return dict(LINUX)

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.envpatch.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def get(self, path):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        c.request("GET", path)
        r = c.getresponse()
        body = r.read()
        c.close()
        return r.status, json.loads(body or b"null")

    def test_no_sample_yet_answers_without_reading(self):
        code, d = self.get("/api/health")
        self.assertEqual(code, 200)
        self.assertEqual(d["figures"], [])
        self.assertIsNone(d["read_at"])
        self.assertEqual(self.calls, [])           # a request never reads the machine
        self.assertGreaterEqual(d["web"]["up_secs"], 0)

    def test_answer_after_a_sample(self):
        self.httpd.health.tick(now=1000)
        self.assertEqual(self.calls, [False])      # the full read (Windows CPU sample), in the thread
        code, d = self.get("/api/health")
        self.assertEqual(code, 200)
        self.assertEqual([f["key"] for f in d["figures"]], ["load", "cpu", "mem", "disk"])
        self.assertEqual(d["read_at"], 1000)
        self.assertEqual(d["worst"], "ok")
        self.assertEqual(sorted(r["name"] for r in d["runners"]), ["alpha", "beta"])
        self.assertEqual({r["state"] for r in d["runners"]}, {"stopped"})
        self.assertEqual(d["live"]["state"], "idle")
        self.assertNotIn("history", d)
        self.assertEqual(self.calls, [False])      # still one read

    def test_stopped_unexpectedly_runner_turns_the_chip_red(self):
        os.makedirs(os.path.join(self.a, "loopster", ".state"), exist_ok=True)
        with open(os.path.join(self.a, "loopster", ".state", "runner-alive"), "w", encoding="utf-8") as f:
            f.write("pid=999999\nboot=other-boot\nstarted=1\nkit=4.11.0\n")
        self.httpd.health.tick(now=1000)
        _code, d = self.get("/api/health")
        alpha = [r for r in d["runners"] if r["name"] == "alpha"][0]
        self.assertEqual(alpha["state"], "stopped_unexpectedly")
        self.assertTrue(alpha["cause_text"])
        self.assertEqual((d["live"]["state"], d["worst"]), ("bad", "bad"))

    def test_history_is_thinned(self):
        for i in range(400):
            self.httpd.health.tick(now=1000 + 30 * i)
        _code, d = self.get("/api/health?history=1")
        self.assertLessEqual(len(d["history"]), health.HISTORY_POINTS)
        self.assertEqual(d["history"][-1]["t"], 1000 + 30 * 399)
        self.assertEqual(d["keep"], 24 * 3600)

    def test_a_failing_reader_still_answers(self):
        def boom(paths, quick=True):
            raise OSError("no /proc")
        self.httpd.health.reader = boom
        self.httpd.health.tick(now=1000)
        code, d = self.get("/api/health")
        self.assertEqual(code, 200)
        self.assertEqual(d["figures"], [])
        self.assertEqual(len(d["runners"]), 2)

    def test_route_is_open_and_static_script_served(self):
        self.assertEqual(web_server.ROUTE_PERMS["GET /api/health"], "none")
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        c.request("GET", "/health.js")
        r = c.getresponse()
        body = r.read()
        c.close()
        self.assertEqual(r.status, 200)
        self.assertIn(b"LoopHealth", body)


if __name__ == "__main__":
    unittest.main()
