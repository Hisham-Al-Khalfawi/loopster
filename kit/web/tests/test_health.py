"""kit/engine/health.py: the machine's load, memory, disk and CPU pressure, and the overloaded warning (4.11),
and the runner marker left by an unexpected stop (4.11)."""
import json
import tempfile
import os
import subprocess
import sys
import unittest
import io
import time
from contextlib import redirect_stdout, redirect_stderr
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(KIT, "engine"))
sys.path.insert(0, KIT)
import health  # noqa: E402
import controls as C  # noqa: E402
import permissions  # noqa: E402

LOADAVG = "0.52 1.80 2.10 2/1234 56789\n"
MEMINFO = ("MemTotal:       16000000 kB\nMemFree:         1000000 kB\nMemAvailable:    4000000 kB\n"
           "Buffers:          200000 kB\nCached:          1800000 kB\n")
MEMINFO_OLD = "MemTotal:       16000000 kB\nMemFree:         1000000 kB\nBuffers:          200000 kB\nCached:          1800000 kB\n"
PRESSURE = ("some avg10=12.50 avg60=52.25 avg300=8.00 total=123456\n"
            "full avg10=0.00 avg60=1.00 avg300=0.00 total=1\n")
SYSCTL = "17179869184\n16384\n"
VM_STAT = ("Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free:                               10000.\n"
           "Pages active:                            300000.\nPages inactive:                           50000.\n"
           "Pages speculative:                         5000.\nPages wired down:                         90000.\n")


def fake_read(files):
    def read(path):
        if path in files:
            return files[path]
        raise FileNotFoundError(path)
    return read


class Parse(unittest.TestCase):
    def test_loadavg(self):
        self.assertEqual(health.parse_loadavg(LOADAVG), (0.52, 1.8, 2.1))
        self.assertIsNone(health.parse_loadavg("garbage"))

    def test_meminfo_with_and_without_available(self):
        self.assertEqual(health.parse_meminfo(MEMINFO), (15625, 3906))
        self.assertEqual(health.parse_meminfo(MEMINFO_OLD), (15625, 2929))
        self.assertIsNone(health.parse_meminfo("nothing here"))

    def test_pressure(self):
        self.assertEqual(health.parse_pressure(PRESSURE), 52.25)
        self.assertIsNone(health.parse_pressure(""))

    def test_macos_memory(self):
        total, free = health.parse_macos_memory(SYSCTL, VM_STAT)
        self.assertEqual(total, 16384)
        self.assertEqual(free, (10000 + 50000 + 5000) * 16384 // (1024 * 1024))
        self.assertEqual(health.parse_macos_memory("x", VM_STAT), (None, None))


class Readers(unittest.TestCase):
    def test_linux(self):
        files = {"/proc/loadavg": LOADAVG, "/proc/meminfo": MEMINFO, "/proc/pressure/cpu": PRESSURE}
        f = health.linux_facts(read=fake_read(files), cpus=2)
        self.assertEqual(f["load"], [0.52, 1.8, 2.1])
        self.assertEqual(f["load_per_cpu"], 0.9)
        self.assertEqual(f["cpu_pressure"], 52.25)
        self.assertIsNone(f["memory_pressure"])          # missing file -> None
        self.assertIsNone(f["io_pressure"])
        self.assertIsNone(f["cpu_busy"])
        self.assertEqual(f["mem_total_mb"], 15625)
        self.assertEqual(f["mem_free_pct"], 25.0)

    def test_linux_nothing_readable(self):
        f = health.linux_facts(read=fake_read({}), cpus=None)
        for k in ("load", "load_per_cpu", "cpu_pressure", "mem_total_mb", "mem_free_mb", "mem_free_pct"):
            self.assertIsNone(f[k], k)

    def test_macos(self):
        def run(argv):
            return SYSCTL if argv[0] == "sysctl" else VM_STAT
        f = health.macos_facts(run=run, loadavg=lambda: (1.0, 4.0, 3.0), cpus=4)
        self.assertEqual(f["load_per_cpu"], 1.0)
        self.assertIsNone(f["cpu_pressure"])
        self.assertEqual(f["mem_total_mb"], 16384)
        self.assertIsNotNone(f["mem_free_pct"])

    def test_macos_command_fails(self):
        def run(argv):
            raise OSError("no such command")
        f = health.macos_facts(run=run, loadavg=lambda: (1.0, 4.0, 3.0), cpus=4)
        self.assertIsNone(f["mem_total_mb"])
        self.assertEqual(f["load_per_cpu"], 1.0)

    def test_windows_stand_in(self):
        f = health.windows_facts(memory=lambda: (8192, 1024), busy=lambda: 97.0, cpus=8)
        self.assertIsNone(f["load"])
        self.assertIsNone(f["load_per_cpu"])
        self.assertEqual(f["mem_free_pct"], 12.5)
        self.assertEqual(f["cpu_busy"], 97.0)
        q = health.windows_facts(memory=lambda: (8192, 1024), busy=lambda: 97.0, cpus=8, quick=True)
        self.assertIsNone(q["cpu_busy"])                 # quick skips the two samples

    def test_disks_one_entry_per_mount(self):
        def usage(p):
            return (100 * 1024 ** 3, 0, 3 * 1024 ** 3)
        d = health.disk_facts(["/r/a", "/r/b"], "/k", usage=usage, mount=lambda p: "/")
        self.assertEqual(len(d), 1)
        self.assertEqual(d[0]["mount"], "/")
        self.assertEqual(d[0]["free_mb"], 3072)
        self.assertEqual(d[0]["projects"], ["a", "b"])

    def test_machine_facts_here(self):
        f = health.machine_facts([KIT], quick=True)
        for k in health.FACT_KEYS:
            self.assertIn(k, f)
        self.assertIn(f["system"], ("linux", "macos", "windows", "other"))


class Overloaded(unittest.TestCase):
    BASE = {"load_per_cpu": None, "cpu_pressure": None, "cpu_busy": None, "mem_free_pct": None, "disks": None}

    def facts(self, **kw):
        f = dict(self.BASE)
        f.update(kw)
        return f

    def test_each_key_below_at_above(self):
        cases = [("load_per_cpu", "warn_load_per_cpu", 1.5, 1.4, 1.5, 1.6, True),
                 ("cpu_pressure", "warn_cpu_pressure_pct", 40, 39, 40, 41, True),
                 ("cpu_busy", "warn_cpu_busy_pct", 90, 89, 90, 91, True),
                 ("mem_free_pct", "warn_free_memory_pct", 10, 9, 10, 11, False)]
        for fact, key, level, below, at, above, high_is_bad in cases:
            got = [bool(health.overloaded(self.facts(**{fact: v}), {})) for v in (below, at, above)]
            self.assertEqual(got, [False, True, True] if high_is_bad else [True, False, False], key)

    def test_disk(self):
        gb = 1024
        disk = {"mount": "/", "free_mb": 4 * gb, "total_mb": 100 * gb, "projects": ["a"]}
        recs = health.overloaded(self.facts(disks=[disk]), {})
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["kind"], "A8")
        self.assertIn("4.0 GB free on the disk of a (warning below 5 GB)", recs[0]["reason"])
        self.assertEqual(health.overloaded(self.facts(disks=[dict(disk, free_mb=5 * gb)]), {}), [])
        self.assertEqual(health.overloaded(self.facts(disks=[disk]), {}, a6_mounts=("/",)), [])

    def test_missing_facts_give_nothing(self):
        self.assertEqual(health.overloaded(self.facts(), {}), [])
        self.assertEqual(health.overloaded({}, {}), [])

    def test_invalid_policy_uses_defaults(self):
        f = self.facts(load_per_cpu=1.6)
        for bad in ({"warn_load_per_cpu": "x"}, {"warn_load_per_cpu": 99}, {"warn_load_per_cpu": True}, None):
            self.assertTrue(health.overloaded(f, bad), bad)
        self.assertEqual(health.overloaded(f, {"warn_load_per_cpu": 2}), [])

    def test_record_lists_every_figure(self):
        recs = health.overloaded(self.facts(load_per_cpu=1.8, cpu_pressure=52, mem_free_pct=6), {})
        self.assertEqual(len(recs), 1)
        r = recs[0]
        self.assertEqual(r["severity"], "warn")
        self.assertIsNone(r["project"])
        for part in ("load 1.8 per processor (warning at 1.5)", "CPU pressure 52 % (warning at 40 %)",
                     "6 % of memory free (warning below 10 %)"):
            self.assertIn(part, r["reason"])
        self.assertTrue(r["reason"].startswith("This computer is very busy: "))
        self.assertIn("Close programs you do not need", r["todo"])


class PolicyKeys(unittest.TestCase):
    def test_keys_known_and_permissioned(self):
        for k in health.LEVELS:
            self.assertIn(k, C.POLICY_KEYS)
            self.assertIn(k, permissions.POLICY_PERM)
            self.assertEqual(permissions.POLICY_PERM[k], "policy.warn-health")
            self.assertEqual(C.HEALTH_LEVELS[k][1:4], health.LEVELS[k])
            self.assertTrue(C.HEALTH_LEVELS[k][0])            # a plain label

    def test_range_checked(self):
        self.assertEqual(C.policy_cli_changes("warn_load_per_cpu", ["2.5"]), {"warn_load_per_cpu": 2.5})
        self.assertEqual(C.validate_policy({"warn_free_disk_gb": 20}), {"warn_free_disk_gb": 20})
        for k, v in (("warn_load_per_cpu", "0.4"), ("warn_load_per_cpu", "1.25"), ("warn_cpu_pressure_pct", "96"),
                     ("warn_cpu_busy_pct", "49"), ("warn_free_memory_pct", "0"), ("warn_free_disk_gb", "1001"),
                     ("warn_free_disk_gb", "x")):
            with self.assertRaises(C.ControlError, msg=(k, v)):
                C.policy_cli_changes(k, [v])
            with self.assertRaises(C.ControlError, msg=(k, v)):
                C.validate_policy({k: v})


class Cli(unittest.TestCase):
    def test_machine_json(self):
        p = subprocess.run([sys.executable, "-B", os.path.join(KIT, "engine", "health.py"), "machine", "--json"],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        data = json.loads(p.stdout)
        for k in health.FACT_KEYS + ("overloaded",):
            self.assertIn(k, data)


class RunnerState(unittest.TestCase):
    """HEALTH.md § 1: loopster/.state/runner-alive left while no runner holds the lock."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.loop = self.tmp.name
        os.makedirs(os.path.join(self.loop, ".state"))
        self.path = os.path.join(self.loop, ".state", "runner-alive")

    def tearDown(self):
        self.tmp.cleanup()

    def marker(self, *extra, boot="b1"):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("pid=4242\nboot=%s\nstarted=1000\nkit=4.11.0\n" % boot + "".join(x + "\n" for x in extra))

    def test_no_marker_is_fine(self):
        self.assertIsNone(health.runner_state(self.loop, active=False, boot="b1"))

    def test_marker_with_runner_active_is_fine(self):
        self.marker()
        self.assertIsNone(health.runner_state(self.loop, active=True, boot="b1"))

    def test_killed_runner_is_gone(self):
        self.marker()
        st = health.runner_state(self.loop, active=False, boot="b1")
        self.assertEqual(st["state"], "stopped_unexpectedly")
        self.assertEqual(st["cause"], "gone")
        self.assertEqual(st["cause_text"], "it was killed or crashed")
        self.assertIsNone(st["exit"])
        self.assertFalse(st["notified"])
        self.assertGreater(st["last_seen"], 0)

    def test_other_boot_is_reboot_first(self):
        self.marker("ended=2000", "exit=1", "why=error", boot="old")
        st = health.runner_state(self.loop, active=False, boot="b1")
        self.assertEqual(st["cause"], "reboot")
        self.assertEqual(st["cause_text"], "the computer restarted")

    def test_exit_lines_give_why(self):
        self.marker("ended=2000", "exit=143", "why=signal")
        self.assertEqual(health.runner_state(self.loop, active=False, boot="b1")["cause"], "signal")
        self.marker("ended=2000", "exit=1", "why=error")
        st = health.runner_state(self.loop, active=False, boot="b1")
        self.assertEqual((st["cause"], st["exit"]), ("error", 1))
        self.assertEqual(st["cause_text"], "it stopped with an error (exit code 1)")
        self.marker("ended=2000", "exit=6", "why=limit")
        self.assertIn("usage limit", health.runner_state(self.loop, active=False, boot="b1")["cause_text"])

    def test_unknown_boot_does_not_claim_reboot(self):
        self.marker()
        self.assertEqual(health.runner_state(self.loop, active=False, boot="")["cause"], "gone")

    def test_mark_notified_once(self):
        self.marker()
        health.mark_notified(self.path, now=3000)
        self.assertTrue(health.runner_state(self.loop, active=False, boot="b1")["notified"])

    def test_cli_json_and_text(self):
        r = subprocess.run([sys.executable, "-B", os.path.join(KIT, "engine", "health.py"), "runner", "--loop",
                            self.loop, "--json"], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "null"))
        self.marker()
        r = subprocess.run([sys.executable, "-B", os.path.join(KIT, "engine", "health.py"), "runner", "--loop",
                            self.loop], capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, LOOPSTER_BOOT_ID="b1"))
        self.assertEqual(r.returncode, 0)
        self.assertIn("Runner: stopped unexpectedly at", r.stdout)
        self.assertIn("killed or crashed", r.stdout)


if __name__ == "__main__":
    unittest.main()


def _free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


class WebState(unittest.TestCase):
    """HEALTH.md § 2: <web state>/loopster-web.alive left while its server is gone (4.11 S013)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = self.tmp.name
        self.path = os.path.join(self.state, "loopster-web.alive")

    def tearDown(self):
        self.tmp.cleanup()

    def marker(self, pid=4242, boot="b1"):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("pid=%d\nboot=%s\nstarted=1000\nkit=4.11.0\nport=8799\n" % (pid, boot))

    def test_no_marker_is_fine(self):
        self.assertIsNone(health.web_state(self.state, is_server=lambda p, c=None: False, boot="b1"))

    def test_live_server_is_fine(self):
        self.marker()
        self.assertIsNone(health.web_state(self.state, is_server=lambda p, c=None: p == 4242, boot="b1"))

    def test_gone_server_is_stale(self):
        self.marker()
        st = health.web_state(self.state, is_server=lambda p, c=None: False, boot="b1")
        self.assertEqual((st["state"], st["cause"]), ("stopped_unexpectedly", "gone"))
        self.assertFalse(st["notified"])
        self.assertGreater(st["last_seen"], 0)
        self.marker(boot="old")
        self.assertEqual(health.web_state(self.state, is_server=lambda p, c=None: False, boot="b1")["cause"],
                         "reboot")

    def test_default_check_sees_a_dead_pid(self):
        self.marker(pid=_dead_pid())
        self.assertEqual(health.web_state(self.state, boot="b1")["cause"], "gone")

    def test_cli(self):
        env = dict(os.environ, LOOPSTER_WEB_STATE=self.state)
        cmd = [sys.executable, "-B", os.path.join(KIT, "engine", "health.py"), "web", "--json"]
        self.assertEqual(subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=60).stdout.strip(),
                         "null")
        self.marker(pid=_dead_pid())
        r = subprocess.run(cmd[:-1], capture_output=True, text=True, env=env, timeout=60)
        self.assertIn("loopster web: stopped unexpectedly (last seen", r.stdout)


class WebMarker(unittest.TestCase):
    """server.py writes the web marker, --stop clears it, --status and --start report a stale one (S013)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "state")
        os.makedirs(self.state)
        self.path = os.path.join(self.state, "loopster-web.alive")
        self.env = mock.patch.dict(os.environ, {"LOOPSTER_WEB_STATE": self.state})
        self.env.start()
        sys.path.insert(0, os.path.join(KIT, "web"))
        import server
        self.server = server
        self.no_tmux = mock.patch.object(server, "_live_sessions", return_value=[])
        self.no_tmux.start()

    def tearDown(self):
        self.no_tmux.stop()
        self.env.stop()
        self.tmp.cleanup()

    def stale(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("pid=%d\nboot=%s\nstarted=1000\nkit=4.11.0\nport=8799\n" % (_dead_pid(), health.this_boot()))

    def test_detached_server_writes_marker_and_stop_clears_it(self):
        port, root = _free_port(), os.path.join(self.tmp.name, "noroot")
        os.makedirs(root)
        pid_file = os.path.join(self.state, "loopster-web.pid")
        proc = subprocess.Popen([sys.executable, "-B", os.path.join(KIT, "web", "server.py"), "--port", str(port),
                                 "--read-only", "--root", root, "--pid-file", pid_file,
                                 "--log", os.path.join(self.state, "loopster-web.log")],
                                env=dict(os.environ), stdin=subprocess.DEVNULL)
        try:
            until = time.time() + 20
            while not os.path.exists(pid_file) and time.time() < until and proc.poll() is None:
                time.sleep(0.05)
            m = health.read_marker(self.path)
            self.assertIsNotNone(m)
            self.assertEqual((m["pid"], m["port"]), (str(proc.pid), str(port)))
            self.assertIsNone(health.web_state(self.state))
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(self.server.stop(), 0)
            proc.wait(timeout=10)
            self.assertFalse(os.path.exists(self.path))
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()

    def test_status_reports_a_stale_marker(self):
        self.stale()
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(self.server.status(), 3)
        self.assertIn("loopster web: stopped unexpectedly (last seen", out.getvalue())
        self.assertIn("it was killed or crashed); start it with: loopster web", out.getvalue())

    def test_start_records_last_stop_and_notifies_once(self):
        self.stale()
        sent = []
        failed = subprocess.CompletedProcess([], 1, "", "no tmux here")
        with mock.patch.object(self.server, "notify_web_stop", lambda detail, roots: sent.append(detail)), \
                mock.patch.object(self.server, "_tmux", return_value=failed):
            outs = []
            for _ in range(2):  # the second start finds no marker: no line, no event
                out = io.StringIO()
                with redirect_stdout(out), redirect_stderr(io.StringIO()):
                    self.server.start(_free_port(), [self.tmp.name], read_only=True)
                outs.append(out.getvalue())
        self.assertIn("loopster web: the dashboard had stopped unexpectedly (last seen", outs[0])
        self.assertNotIn("had stopped", outs[1])
        self.assertEqual(len(sent), 1)
        self.assertRegex(sent[0], r"^web dashboard stopped at .+: it was killed or crashed; started again$")
        with open(os.path.join(self.state, "loopster-web.last-stop"), encoding="utf-8") as f:
            last = json.load(f)
        self.assertEqual(last["cause"], "gone")
        self.assertGreater(last["started_again"], 0)
        self.assertFalse(os.path.exists(self.path))


class StatusLines(unittest.TestCase):
    """HEALTH.md § 3, § 6 (S014): start.sh --status / status.py --steps lines; nothing when all is well."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.loop = os.path.join(tmp.name, "loopster")
        os.makedirs(os.path.join(self.loop, ".state"))

    def test_nothing_when_all_is_well(self):
        self.assertEqual(health.status_lines(self.loop, runner=False, facts={"load_per_cpu": 0.4}, policy={}), [])

    def test_runner_and_machine_lines(self):
        with open(os.path.join(self.loop, ".state", "runner-alive"), "w", encoding="utf-8") as f:
            f.write("pid=999999\nboot=old\nstarted=1700000000\nkit=4.11.0\n")
        st = health.runner_state(self.loop, active=False, boot="now")
        lines = health.status_lines(self.loop, runner=st, facts={"load_per_cpu": 2.0, "cpu_pressure": 52.0},
                                    policy={})
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("Runner: stopped unexpectedly at "))
        self.assertTrue(lines[0].endswith("(the computer restarted). Start it again: loopster/start.sh"))
        self.assertEqual(lines[1], "Machine: very busy (load 2 per processor (warning at 1.5), "
                                   "CPU pressure 52 % (warning at 40 %)). Steps may run slowly.")

    def test_doctor_event_detail(self):
        st = {"last_seen": 1700000000, "cause_text": "it was killed or crashed"}
        self.assertTrue(health.doctor_event_detail(st).endswith(": it was killed or crashed; start it with "
                                                                  "loopster/start.sh"))
        self.assertTrue(health.doctor_event_detail(st, "web").startswith("web dashboard stopped at "))

    def test_cli_status_prints_nothing_without_a_marker(self):
        r = subprocess.run([sys.executable, "-B", os.path.join(KIT, "engine", "health.py"), "status", "--loop",
                            self.loop], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse([l for l in r.stdout.splitlines() if l.startswith("Runner:")])
