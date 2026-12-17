"""kit/engine/capacity.py: how many more steps and heavy jobs fit on this computer (CAPACITY.md §§ 1-3)."""
import contextlib
import io
import json
import math
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(KIT, "engine"))
import capacity  # noqa: E402
import health  # noqa: E402

CAPACITY = os.path.join(KIT, "engine", "capacity.py")

NOW = 1_800_000_000


def figs(cpus, load1, total, free, **more):
    return dict({"cpus": cpus, "load1": load1, "mem_total_mb": total, "mem_free_mb": free}, **more)


FIGS = {
    "small": figs(4, 0.8, 8192, 5000),
    "medium": figs(8, 1.6, 15474, 9200),
    "large": figs(32, 3.0, 131072, 110000),
    "three": figs(8, 1.0, 15474, 4700),
    "full": figs(8, 1.0, 15474, 3300),
    "busy": figs(8, 12.6, 15474, 9200),
    "pressed": figs(8, 1.6, 15474, 9200, cpu_pressure=65),
    "thrash": figs(8, 1.6, 15474, 9200, memory_pressure=25),
    "failure": figs(8, 2.0, 15474, 9000),
    "blind": {},
}


def job(kind="worker", age=10, **kw):
    need = {"worker": 500}.get(kind, 3072)
    return dict({"kind": kind, "state": "running", "need_mb": need, "used_mb": 200, "started": NOW - age,
                 "since": NOW - age, "platform": "shop"}, **kw)


def waiting(kind="shared", secs=10, wait_for="room", **kw):
    return job(kind, state="waiting", since=NOW - secs, started=None, used_mb=None, wait_for=wait_for, **kw)


def ask(f, jobs=(), kind="worker", policy=None, **kw):
    a = dict({"kind": kind, "platform": "shop", "first": False, "running": 0, "limit": None, "policy_max": 0,
              "since": NOW}, **kw)
    return capacity.decide(FIGS[f] if isinstance(f, str) else f, list(jobs), a, policy, NOW)


class Machines(unittest.TestCase):
    def check(self, d, more, reason, floor=False):
        self.assertEqual((d["more"], d["reason"], d["floor"], d["start"]), (more, reason, floor, more > 0 or floor))

    def test_workers(self):
        for name, more, reason in (("small", 6, "memory"), ("medium", 12, "memory"), ("large", 148, "cpu"),
                                   ("three", 3, "memory"), ("full", 0, "memory"), ("busy", 0, "cpu"),
                                   ("pressed", 0, "cpu"), ("thrash", 0, "memory_pressure"),
                                   ("blind", 0, "unreadable")):
            with self.subTest(name):
                self.check(ask(name), more, reason)
                self.check(ask(name, first=True), more, reason, floor=more == 0)

    def test_heavy_jobs(self):
        for name, more, reason in (("small", 1, "memory"), ("medium", 1, "memory"), ("large", 33, "memory"),
                                   ("busy", 0, "cpu"), ("blind", 0, "unreadable")):
            for kind in ("shared", "solo"):
                with self.subTest(name, kind=kind):
                    self.check(ask(name, kind=kind), more, reason, floor=more == 0)

    def test_the_figures_of_the_answer(self):
        d = ask("medium")
        self.assertEqual((d["keep_mb"], d["room_mb"], d["to_come_mb"], d["load"], d["load_full"], d["readable"]),
                         (3094, 6106, 0, 1.6, 10.0, True))
        self.assertEqual((d["checks"]["memory"], d["checks"]["cpu"]), (12, 34))

    def test_after_ten_seconds(self):
        d = ask(figs(4, 1.0, 8192, 3800), [job()] * 6, running=6)
        self.assertEqual((d["room_mb"], d["more"], d["reason"]), (362, 0, "memory"))
        self.assertTrue(ask(figs(4, 1.0, 8192, 3800), [job()] * 6, "shared")["floor"])
        f = figs(8, 2.0, 15474, 8000)
        self.assertEqual((ask(f, [job()] * 6)["room_mb"], ask(f, [job()] * 6)["more"]), (3106, 6))
        self.assertEqual(ask(f, [job()] * 6, "shared")["more"], 1)
        d = ask(figs(32, 6.0, 131072, 105200), [job()] * 12 + [job("shared", used_mb=300)] * 8, "shared")
        self.assertEqual((d["room_mb"], d["more"], d["reason"]), (71232, 23, "memory"))

    def test_the_failure_of_2026_12_16(self):
        copies = []
        for free, room, starts in ((9000, 5906, True), (8700, 2656, False), (8400, -594, False), (8100, -3844, False)):
            d = ask(figs(8, 2.0, 15474, free), copies, "shared", need_mb=3250)
            self.assertEqual((d["room_mb"], d["start"]), (room, starts))
            copies.append(job("shared", need_mb=3250, used_mb=300))
        grown = [job("shared", need_mb=3250, used_mb=3250)]
        self.assertFalse(ask(figs(8, 2.0, 15474, 5750), grown, "shared", need_mb=3250)["start"])
        self.assertTrue(ask("failure", [], "shared", need_mb=3250)["start"])
        self.assertEqual(ask(figs(8, 2.0, 15474, 13000), [], "shared", need_mb=3250)["more"], 3)

    def test_full_swap_changes_nothing(self):
        f = dict(FIGS["medium"], swap_total_mb=4095, swap_free_mb=20)
        self.assertEqual(ask(f), ask("medium"))


class Memory(unittest.TestCase):
    def test_kept_free(self):
        for total, keep in ((2048, 1024), (5120, 1024), (8192, 1638), (40960, 8192), (131072, 8192)):
            self.assertEqual(capacity.keep_free(total, None), keep)

    def test_kept_free_from_the_policy(self):
        self.assertEqual(capacity.keep_free(15474, {"keep_free_memory_gb": 2.5}), 2560)
        self.assertEqual(capacity.keep_free(10000, {"keep_free_memory_gb": 512}), 8000)      # at most 80 %
        for bad in (0, 513, "4", True, None):
            self.assertEqual(capacity.keep_free(15474, {"keep_free_memory_gb": bad}), 3094)

    def test_still_to_come(self):
        self.assertEqual(capacity.to_come(job(used_mb=200), NOW), 300)
        self.assertEqual(capacity.to_come(job(used_mb=900), NOW), 0)
        for age, left in ((0, 500), (60, 250), (120, 0), (900, 0), (-30, 500)):
            self.assertEqual(capacity.to_come(job(age=age, used_mb=None), NOW), left)

    def test_waiting_jobs_take_no_memory(self):
        self.assertEqual(ask("medium", [waiting("solo", wait_for="solo")])["to_come_mb"], 0)


class Processors(unittest.TestCase):
    def test_a_job_that_just_started_is_not_in_the_load_yet(self):
        d = ask("large", [job("shared", age=0)] * 4)
        self.assertEqual(d["load"], 7.0)
        self.assertAlmostEqual(ask("large", [job("shared", age=60)])["load"], 3 + math.exp(-1), places=2)

    def test_level_from_the_policy(self):
        self.assertEqual(ask("busy", policy={"start_max_load_per_cpu": 2})["load_full"], 16.0)
        self.assertEqual(ask("busy", policy={"start_max_load_per_cpu": 99})["load_full"], 10.0)

    def test_windows_figures(self):
        f = {"cpus": 8, "cpu_busy": 50, "mem_total_mb": 131072, "mem_free_mb": 110000}
        d = ask(f, [job(age=14), job(age=16)])
        self.assertEqual((d["load"], d["load_full"], d["checks"]["cpu"]), (4.25, 7.2, 12))
        self.assertEqual(ask(dict(f, cpu_busy=95))["reason"], "cpu")

    def test_no_load_figure_counts_the_running_jobs_only(self):
        f = {"cpus": 2, "mem_total_mb": 131072, "mem_free_mb": 110000}
        d = ask(f, [job("shared", age=900)] * 2)
        self.assertEqual((d["load"], d["load_full"], d["more"]), (2.0, 2.5, 2))

    def test_unknown_processors_count_as_one(self):
        self.assertEqual(ask({"load1": 0.0, "mem_total_mb": 131072, "mem_free_mb": 110000})["more"], 5)

    def test_macos_warning_level(self):
        self.assertEqual(ask(dict(FIGS["medium"], memory_pressure=0))["more"], 12)
        self.assertEqual(ask(dict(FIGS["medium"], memory_pressure=50))["reason"], "memory_pressure")


class OtherChecks(unittest.TestCase):
    def test_setting_and_policy(self):
        d = ask("medium", [job()] * 2, running=2, limit=3)
        self.assertEqual((d["more"], d["reason"]), (1, "setting"))
        d = ask("medium", [job(), job(platform="other")], running=1, limit=3, policy_max=3)
        self.assertEqual((d["more"], d["reason"]), (1, "policy"))
        self.assertNotIn("setting", ask("medium")["checks"])
        self.assertNotIn("policy", ask("medium", kind="shared", policy_max=1, limit=1)["checks"])

    def test_first_worker_not_against_the_policy(self):
        d = ask("blind", [job(platform="other")], first=True, policy_max=1)
        self.assertEqual((d["start"], d["reason"]), (False, "policy"))

    def test_a_runner_without_a_worker_gets_the_next_policy_place(self):
        jobs = [job(), waiting("worker", wait_for="policy", platform="other")]
        self.assertEqual(ask("medium", jobs, running=1, policy_max=3)["reason"], "policy")
        self.assertTrue(ask("medium", jobs, first=True, platform="third", policy_max=3)["start"])
        self.assertTrue(ask("medium", jobs, running=1)["start"])

    def test_disk(self):
        kw = {"disk_free_mb": 2500, "min_free_mb": 1000, "tree_mb": 700}
        d = ask("medium", **kw)
        self.assertEqual((d["more"], d["reason"]), (2, "disk"))
        d = ask("medium", first=True, **dict(kw, disk_free_mb=900))
        self.assertEqual((d["more"], d["reason"], d["start"]), (0, "disk", False))
        self.assertNotIn("disk", ask("medium", disk_free_mb=10)["checks"])           # no new worktree
        self.assertNotIn("disk", ask("medium", tree_mb=700, min_free_mb=1000)["checks"])   # unreadable
        f = dict(FIGS["medium"], disk_free_mb=1700)
        self.assertEqual(ask(f, tree_mb=700, min_free_mb=1000)["more"], 1)           # from the figures

    def test_waiting_heavy_job_stops_further_workers(self):
        for kind in ("shared", "solo"):
            d = ask("large", [job(), waiting(kind, platform="other")], running=1)
            self.assertEqual((d["start"], d["reason"]), (False, "heavy_waiting"))
        self.assertTrue(ask("large", [waiting()], first=True)["floor"])
        self.assertEqual(ask("large", [job(), waiting("solo", wait_for="solo")], running=1)["reason"], "cpu")

    def test_order_of_heavy_jobs(self):
        self.assertTrue(ask("large", [waiting(secs=299)], "shared", need_mb=300)["start"])
        d = ask("large", [waiting(secs=300)], "shared", need_mb=300)
        self.assertEqual((d["start"], d["floor"], d["reason"]), (False, False, "earlier"))
        self.assertTrue(ask("large", [waiting(secs=400)], "shared", since=NOW - 500)["start"])    # the older one itself
        self.assertTrue(ask("large", [waiting("solo", secs=400, wait_for="solo")], "shared")["start"])

    def test_one_heavy_job_always_runs(self):
        self.assertTrue(ask("full", [job()], "shared")["floor"])
        self.assertFalse(ask("full", [job("solo", platform="other")], "shared")["start"])
        self.assertFalse(ask("blind", [job("shared")], "shared")["start"])

    def test_equal_numbers_first_reason_wins(self):
        f = dict(FIGS["busy"], mem_free_mb=3300, memory_pressure=25)
        jobs = [job(), waiting()]
        kw = {"running": 1, "limit": 1, "policy_max": 1, "tree_mb": 100, "disk_free_mb": 0, "min_free_mb": 0}
        seen = []
        seen.append(ask(f, jobs, **kw)["reason"])
        kw["policy_max"] = 0
        seen.append(ask(f, jobs, **kw)["reason"])
        kw["limit"] = None
        seen.append(ask(f, jobs, **kw)["reason"])
        seen.append(ask(f, [job()], **kw)["reason"])
        f["memory_pressure"] = 0
        seen.append(ask(f, [job()], **kw)["reason"])
        f["mem_free_mb"] = 9200
        seen.append(ask(f, [job()], **kw)["reason"])
        f["load1"] = 1.0
        seen.append(ask(f, [job()], **kw)["reason"])
        self.assertEqual(seen, ["policy", "setting", "heavy_waiting", "memory_pressure", "memory", "cpu", "disk"])

    def test_every_reason_has_words(self):
        self.assertEqual(capacity.reason_text("memory"), "memory allows no more")
        self.assertEqual(capacity.reason_text("unreadable"),
                         "this computer's figures cannot be read, so one at a time")
        for r in capacity.ORDER + ("solo",):
            self.assertTrue(capacity.reason_text(r))
        self.assertEqual(capacity.reason_text(""), "")


def reader(files):
    def read(path):
        if path not in files:
            raise FileNotFoundError(path)
        return files[path]
    return read


PROC = {
    "/proc/loadavg": "0.80 1.80 2.10 2/1234 56789\n",
    "/proc/meminfo": "MemTotal: 16777216 kB\nMemFree: 1000 kB\nMemAvailable: 8388608 kB\nSwapFree: 0 kB\n",
    "/proc/pressure/cpu": "some avg10=12.50 avg60=52.25 avg300=8.00 total=1\n",
    "/proc/pressure/memory": "some avg10=1.50 avg60=2.25 avg300=8.00 total=1\nfull avg10=9 avg60=9 avg300=9 total=1\n",
    "/proc/self/cgroup": "0::/a/b\n",
}


class Figures(unittest.TestCase):
    def test_linux(self):
        f = capacity.linux_figures(reader(PROC), cpus=8)
        self.assertEqual(f, {"cpus": 8, "load1": 0.8, "cpu_busy": None, "cpu_pressure": 12.5, "mem_total_mb": 16384,
                             "mem_free_mb": 8192, "memory_pressure": 1.5, "disk_free_mb": None})

    def test_linux_group_limits_tightest_counts(self):
        mb = 1024 * 1024
        files = dict(PROC, **{
            "/sys/fs/cgroup/a/b/cpu.max": "max 100000\n",
            "/sys/fs/cgroup/a/cpu.max": "250000 100000\n",
            "/sys/fs/cgroup/a/b/memory.max": "max\n",
            "/sys/fs/cgroup/a/memory.max": "%d\n" % (4096 * mb),
            "/sys/fs/cgroup/a/memory.current": "%d\n" % (3000 * mb),
            "/sys/fs/cgroup/a/memory.stat": "anon 5\ninactive_file %d\n" % (1000 * mb)})
        f = capacity.linux_figures(reader(files), cpus=8)
        self.assertEqual((f["cpus"], f["mem_total_mb"], f["mem_free_mb"]), (3, 4096, 2096))

    def test_linux_nothing_readable(self):
        self.assertEqual(set(capacity.linux_figures(reader({}), cpus=None).values()), {None})

    def test_macos(self):
        def run(argv):
            if argv[0] == "vm_stat":
                return "(page size of 16384 bytes)\nPages free: 64000.\nPages inactive: 64000.\n"
            return "2\n" if "kern.memorystatus_vm_pressure_level" in argv else "17179869184\n16384\n"
        f = capacity.macos_figures(run, loadavg=lambda: (1.25, 2.0, 3.0), cpus=10)
        self.assertEqual((f["cpus"], f["load1"], f["mem_total_mb"], f["mem_free_mb"], f["memory_pressure"]),
                         (10, 1.25, 16384, 2000, 50))

    def test_windows(self):
        f = capacity.windows_figures(memory=lambda: (16384, 9000, 4000), busy=lambda: 33.0, cpus=8)
        self.assertEqual((f["mem_total_mb"], f["mem_free_mb"], f["cpu_busy"], f["load1"]), (16384, 4000, 33.0, None))

    def test_pressure_window(self):
        self.assertEqual(health.parse_pressure(PROC["/proc/pressure/cpu"]), 52.25)
        self.assertEqual(health.parse_pressure(PROC["/proc/pressure/cpu"], "avg10"), 12.5)

    def test_this_machine(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("LOOPSTER_CAPACITY_FIGURES", None)
            f = capacity.figures(os.path.join(HERE, "not", "there", "yet"))
        self.assertEqual(tuple(f), capacity.FIGURE_KEYS)
        self.assertGreater(f["cpus"], 0)
        self.assertGreater(f["disk_free_mb"], 0)

    def test_override(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "figures.json")
            with mock.patch.dict(os.environ, {"LOOPSTER_CAPACITY_FIGURES": path}):
                self.assertEqual(set(capacity.figures().values()), {None})           # no file
                for text, free in ((json.dumps(FIGS["medium"]), 9200), (json.dumps(FIGS["full"]), 3300),
                                   ("{cut", None), ("[1]", None), ('{"mem_free_mb": "x"}', None)):
                    with open(path, "w", encoding="utf-8") as fh:
                        fh.write(text)
                    f = capacity.figures()
                    self.assertEqual((tuple(f), f["mem_free_mb"]), (capacity.FIGURE_KEYS, free))


class Procs(capacity.Processes):
    """Made-up processes: pid -> (parent, start time, MB)."""

    def __init__(self, rows):
        super().__init__({p: r[:2] for p, r in rows.items()}, lambda p: rows[p][2])


class Home(unittest.TestCase):
    """A temporary kit home and project; nothing touches the real register."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="lk-cap-")
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.root = os.path.join(self.tmp, "shop")
        os.makedirs(os.path.join(self.root, "loopster", ".state"))
        os.makedirs(os.path.join(self.root, ".git"))
        self.figs = os.path.join(self.tmp, "figures.json")
        env = mock.patch.dict(os.environ, {"LOOPSTER_HOME": os.path.join(self.tmp, "home"),
                                           "LOOPSTER_CAPACITY_FIGURES": self.figs, "LOOPSTER_BOOT_ID": "boot-1"})
        env.start()
        self.addCleanup(env.stop)
        for key in ("LOOPSTER_CAPACITY_DIR", "LOOPSTER_HEAVY_JOB", "LOOPSTER_POLICY", "LOOPSTER_CONFIG"):
            os.environ.pop(key, None)
        self.use("medium")
        self.jobs_dir = os.path.join(self.tmp, "home", "capacity", "jobs")

    def use(self, f):
        with open(self.figs, "w", encoding="utf-8") as fh:
            json.dump(FIGS[f] if isinstance(f, str) else f, fh)

    def reg(self, rows=None, now=NOW, **kw):
        return capacity.Register(self.root, Procs(rows or {1: (0, "1", 1), 10: (1, "5", 20)}), now, **kw)

    def files(self):
        return sorted(os.listdir(self.jobs_dir)) if os.path.isdir(self.jobs_dir) else []

    def add(self, reg, kind="worker", pid=11, **kw):
        j = reg.new(kind, self.root, 10, state="running", started=reg.now())
        j.update({"pid": pid, "pstart": reg.procs.start(pid)}, **kw)
        reg.write(j)
        return j

    def run_py(self, *args, **kw):
        return subprocess.run([sys.executable, "-B", CAPACITY, *map(str, args)], capture_output=True, text=True,
                              timeout=60, cwd=self.root, **kw)


class RegisterFiles(Home):
    def test_take_registers_and_done_removes(self):
        reg = self.reg()
        a = capacity.take(self.root, "S001", 10, reg=reg)
        self.assertEqual((a["more"], a["total"], a["floor"], a["reason"]), (11, 12, False, "memory"))
        self.assertEqual(self.files(), [a["id"]])
        j = reg.read(a["id"])
        self.assertEqual((j["state"], j["step"], j["pid"], j["pstart"], j["need_mb"], j["platform"]),
                         ("running", "S001", 10, "5", 500, capacity.platform_id(self.root)))
        capacity.done(a["id"], 0, reg=reg)
        capacity.done(a["id"], 0, reg=reg)
        self.assertEqual(self.files(), [])

    @unittest.skipIf(os.name == "nt", "POSIX file modes")
    def test_the_folder_is_private(self):
        capacity.take(self.root, "S001", 10, reg=self.reg())
        self.assertEqual(os.stat(os.path.dirname(self.jobs_dir)).st_mode & 0o777, 0o700)

    def test_two_starters_never_count_the_same_memory(self):
        self.use(figs(8, 1.0, 15474, 4000))                           # room 906: one worker
        rows = {1: (0, "1", 1), 10: (1, "5", 20), 20: (1, "6", 20)}
        a = capacity.take(self.root, "S001", 10, running=1, reg=self.reg(rows))
        b = capacity.take(self.root, "S002", 20, running=1, reg=self.reg(rows))
        self.assertEqual((bool(a["id"]), b["id"], b["reason"], b["total"]), (True, "", "memory", 1))
        self.assertEqual(self.files(), [a["id"]])

    def test_free_memory_is_read_again_after_the_jobs_were_measured(self):
        """While one asker waits for the lock a running job can grow: the old free memory with the job's new size would
        count that growth as free."""
        rows = {1: (0, "1", 1), 10: (1, "5", 20), 11: (10, "7", 3000)}
        reg = self.reg(rows)
        self.add(reg, "shared", need_mb=3072)
        before = figs(8, 1.0, 15474, 6700)                            # read when the job had only just started
        self.use(figs(8, 1.0, 15474, 3700))                           # now: it holds 3000 MB
        a = capacity.take(self.root, "S001", 10, running=1, reg=reg, figs=before)
        self.assertEqual((a["id"] != "", a["more"]), (True, 0))       # room 534: one worker, not seven

    def test_two_processes_at_the_same_moment(self):
        self.use(figs(8, 1.0, 15474, 4000))
        ps = [subprocess.Popen([sys.executable, "-B", CAPACITY, "take", "--repo", self.root, "--step", "S00%d" % n,
                                "--pid", str(os.getpid()), "--limit", "auto", "--running", "1"],
                               stdout=subprocess.PIPE, text=True) for n in range(4)]
        outs = [p.communicate(timeout=60)[0] for p in ps]
        self.assertEqual(sorted(p.returncode for p in ps), [0, 1, 1, 1], outs)
        self.assertEqual(len(self.files()), 1)

    def test_dead_process_and_reused_number(self):
        reg = self.reg({10: (1, "5", 20), 11: (10, "7", 40)})
        self.add(reg, pid=11)
        self.add(reg, pid=12, pstart="8")
        self.add(reg, pid=11, pstart="6")                            # the number runs again, as another process
        self.assertEqual(len(self.files()), 3)
        self.assertEqual([j["pstart"] for j in reg.jobs()], ["7"])
        self.assertEqual(len(self.files()), 1)

    def test_another_boot(self):
        reg = self.reg({11: (1, "7", 40)})
        self.add(reg, boot="boot-0")
        self.assertEqual((reg.jobs(), self.files()), ([], []))

    def test_waiting_job_that_stopped_asking(self):
        for age, live in ((59, 1), (61, 0)):
            reg = self.reg({11: (1, "7", 40)})
            self.add(reg, "shared", state="waiting", wait_for="room", beat=NOW - age)
            self.assertEqual(len(reg.jobs()), live)
            for name in self.files():
                os.unlink(os.path.join(self.jobs_dir, name))

    def test_job_of_another_namespace_counts_two_hours(self):
        for age, live in ((7100, 1), (7300, 0)):
            reg = self.reg()
            self.add(reg, pid=99, ns="pid:[1]", started=NOW - age)
            reg.ns = "pid:[2]"
            self.assertEqual(len(reg.jobs()), live)
            for name in self.files():
                os.unlink(os.path.join(self.jobs_dir, name))

    def test_broken_files_count_as_nothing(self):
        reg = self.reg({11: (1, "7", 40)})
        j = self.add(reg)
        with open(os.path.join(self.jobs_dir, j["id"]), encoding="utf-8") as f:
            text = f.read()
        half = os.path.join(self.jobs_dir, "worker-11-1")
        for broken in (text[:len(text) // 2], "", "\0\0\n", text.replace("pid=11", "pid=x"),
                       text.replace("kind=worker", "kind=what"), text):            # the last: another job's id
            with open(half, "w", encoding="utf-8") as f:
                f.write(broken)
            self.assertEqual([x["id"] for x in reg.jobs()], [j["id"]])
            self.assertTrue(os.path.exists(half))
        os.utime(half, (time.time() - 700,) * 2)
        reg.jobs()
        self.assertEqual(self.files(), [j["id"]])

    def test_file_of_a_newer_kit_counts_and_is_not_rewritten(self):
        reg = self.reg({11: (1, "7", 40)})
        path = os.path.join(self.jobs_dir, "worker-11-1")
        text = "v=2\nid=worker-11-1\nkind=worker\nstate=running\npid=11\npstart=7\nneed_mb=900\nnew=thing\n"
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        self.assertEqual([x["need_mb"] for x in reg.jobs()], [900])
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), text)

    def test_unknown_fields_are_kept(self):
        reg = self.reg({11: (1, "7", 40)})
        j = self.add(reg, later="x y")
        reg.jobs()
        self.assertEqual((reg.read(j["id"])["later"], reg.read(j["id"])["used_mb"]), ("x y", 40))

    def test_lock_that_does_not_come_free(self):
        reg = self.reg()
        with capacity.os_compat.lock(os.path.join(reg.home, "lock")), mock.patch.object(reg, "lock", lambda: lock(reg, 0)):
            a = capacity.take(self.root, "S001", 10, reg=reg)
            self.assertEqual((bool(a["id"]), a["reason"], a["total"]), (True, "unreadable", 1))
            self.assertEqual(capacity.take(self.root, "S002", 10, running=1, reg=reg)["id"], "")

    def test_bind_to_the_jobs_own_process(self):
        reg = self.reg({10: (1, "5", 4000), 11: (10, "7", 90)})
        a = capacity.take(self.root, "S001", 10, reg=reg)
        self.assertIsNone(reg.jobs()[0]["used_mb"])                  # the runner's own memory is not the step's
        capacity.bind(a["id"], 11, reg=reg)
        self.assertEqual([(j["pid"], j["pstart"], j["used_mb"]) for j in reg.jobs()], [(11, "7", 90)])
        capacity.bind("worker-1-1", 11, reg=reg)                     # not registered: fine
        capacity.bind(a["id"], 77, reg=reg)                          # has ended already
        self.assertEqual(reg.jobs(), [])

    def test_the_projects_own_folder_in_a_sandbox(self):
        with open(os.path.join(self.tmp, "home"), "w", encoding="utf-8"):
            pass                                                     # the kit home cannot hold a folder
        a = capacity.take(self.root, "S001", 10, reg=self.reg())
        own = os.path.join(self.root, "loopster", ".state", "capacity", "jobs")
        self.assertEqual(os.listdir(own), [a["id"]])
        os.unlink(os.path.join(self.tmp, "home"))
        reg = self.reg()                                             # outside the sandbox: both folders count
        self.assertEqual([j["id"] for j in reg.jobs()], [a["id"]])
        capacity.done(a["id"], 0, reg=reg)
        self.assertEqual(os.listdir(own), [])


def lock(reg, wait):
    return capacity.Register.lock(reg, wait)


class Asking(Home):
    def test_limit_policy_and_always(self):
        reg = self.reg()
        self.assertEqual(capacity.take(self.root, "S001", 10, limit=2, running=1, reg=reg)["total"], 2)
        a = capacity.take(self.root, "S002", 10, limit=2, running=2, reg=reg)
        self.assertEqual((a["id"], a["reason"], a["text"]), ("", "setting", "your setting allows no more"))
        self.assertTrue(capacity.take(self.root, "S002", 10, limit=2, running=2, always=True, reg=reg)["id"])

    def test_first_worker_waits_for_the_policy(self):
        rows = {10: (1, "5", 20), 11: (10, "7", 40), 20: (1, "6", 20)}
        reg = self.reg(rows)
        other = self.add(reg)
        for now in (NOW, NOW + 50, NOW + 100):                       # one entry, kept alive by asking
            a = capacity.take(self.root, "S001", 20, policy_max=1, reg=self.reg(rows, now))
            self.assertEqual((a["id"], a["reason"]), ("", "policy"))
        wait = [j for j in self.reg(rows, NOW + 100).jobs() if j["state"] == "waiting"]
        self.assertEqual([(j["wait_for"], j["since"], j["beat"]) for j in wait], [("policy", NOW, NOW + 100)])
        capacity.done(other["id"], 0, reg=reg)
        a = capacity.take(self.root, "S001", 20, policy_max=1, reg=self.reg(rows, NOW + 110))
        self.assertEqual((a["id"], self.files()), (wait[0]["id"], [wait[0]["id"]]))

    def test_the_machine_policy_levels_count(self):
        os.makedirs(os.path.join(self.tmp, "home"))
        with open(os.path.join(self.tmp, "home", "policy.json"), "w", encoding="utf-8") as f:
            json.dump({"keep_free_memory_gb": 8}, f)
        self.assertEqual(capacity.take(self.root, "S001", 10, reg=self.reg())["total"], 2)       # (9200 - 8192) / 500

    def test_disk(self):
        self.use(dict(FIGS["medium"], disk_free_mb=2500))
        with mock.patch.object(capacity, "tree_mb", return_value=700):
            a = capacity.take(self.root, "S001", 10, disk=True, min_free_mb=1000, reg=self.reg())
            self.assertEqual((a["total"], a["reason"]), (2, "disk"))
            a = capacity.take(self.root, "S001", 10, disk=True, min_free_mb=2400, reg=self.reg())
            self.assertEqual((a["id"], a["reason"]), ("", "disk"))

    def test_a_heavy_job_waits_and_holds_back_new_steps(self):
        rows = {1: (0, "1", 1), 10: (1, "5", 20), 20: (1, "6", 20), 30: (1, "9", 20)}
        reg = self.reg(rows)
        one = reg.new("shared", self.root, 10, name="npm-test")
        two = reg.new("shared", self.root, 20, name="npm-test")
        room = lambda reason: "room"  # noqa: E731
        figures = FIGS["medium"]
        self.assertTrue(capacity.ask_room(reg, one, {}, figures, wait_for=room)["started"])
        self.assertFalse(capacity.ask_room(reg, two, {}, figures, wait_for=room)["started"])
        self.assertEqual([(j["state"], j["wait_for"]) for j in reg.jobs()], [("running", ""), ("waiting", "room")])
        a = capacity.take(self.root, "S001", 30, running=1, reg=reg)
        self.assertEqual((a["id"], a["reason"]), ("", "heavy_waiting"))
        capacity.done(one["id"], 0, reg=reg)
        self.assertTrue(capacity.ask_room(reg, two, {}, figures, wait_for=room)["started"])

    def test_tree_size_is_kept_for_an_hour(self):
        root = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(root, "loopster", ".state"))
        git = ["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run(["git", "init", "-q", root], check=True)
        with open(os.path.join(root, "big file"), "wb") as f:
            f.write(b"x" * (1024 * 1024 + 5))
        subprocess.run(git + ["add", "big file"], check=True)
        subprocess.run(git + ["commit", "-q", "-m", "x"], check=True)
        self.assertEqual(capacity.tree_mb(root), 2)
        kept = os.path.join(root, "loopster", ".state", "tree-size")
        with open(kept, "w", encoding="utf-8") as f:
            f.write("77\n")
        self.assertEqual(capacity.tree_mb(root), 77)
        os.utime(kept, (time.time() - 3700,) * 2)
        self.assertEqual(capacity.tree_mb(root), 2)
        self.assertIsNone(capacity.tree_mb(self.tmp))
        work = os.path.join(self.tmp, "work")
        subprocess.run(git + ["worktree", "add", "-q", work], check=True)
        self.assertEqual(capacity.main_checkout(work), root)
        self.assertEqual(capacity.main_checkout(os.path.join(work, ".")), capacity.main_checkout(root))
        self.assertEqual(capacity.main_checkout(self.tmp), self.tmp)             # no repository

    def test_platform_id_is_the_one_of_controls(self):
        sys.path.insert(0, KIT)
        import controls
        self.assertEqual(capacity.platform_id(self.root), controls.platform_id(self.root))


class MemoryOfAJob(Home):
    def test_whole_tree_and_a_heavy_job_once(self):
        reg = self.reg({10: (1, "5", 999), 11: (10, "6", 200), 12: (11, "7", 30), 13: (12, "8", 20),
                        14: (13, "9", 2000), 15: (14, "9", 500)})
        self.add(reg, pid=11)
        self.add(reg, "shared", pid=14, holder=13, name="npm-test")
        self.assertEqual({j["kind"]: j["used_mb"] for j in reg.jobs()}, {"worker": 250, "shared": 2500})

    def test_own_control_group(self):
        stat = "anon %d\nfile 99999999\nshmem %d\nfile_mapped 5\n" % (300 * 1024 * 1024, 20 * 1024 * 1024)
        read = reader({"/sys/fs/cgroup/user/loopster-heavy-1.scope/memory.stat": stat})
        self.assertEqual(capacity._cgroup_used("/user/loopster-heavy-1.scope", read), 320)
        self.assertIsNone(capacity._cgroup_used("/gone.scope", read))
        self.assertIsNone(capacity._cgroup_used("/../../etc", read))

    def test_ps_text(self):
        table, memory = capacity.parse_ps(
            "    1     0   2048 Thu Dec 17 01:02:03 2026\n  300     1 102400 Thu Dec  7 11:02:03 2026    \nbad\n")
        self.assertEqual(table, {1: (0, "Thu Dec 17 01:02:03 2026"), 300: (1, "Thu Dec 7 11:02:03 2026")})
        self.assertEqual(memory, {1: 2, 300: 100})

    def test_windows_tree_skips_a_reused_parent_number(self):
        created = {10: 500, 11: 600, 12: 400}
        p = capacity.Processes({10: (1, None), 11: (10, None), 12: (10, None)}, lambda pid: 100, created.get)
        self.assertEqual((p.used(10), p.start(10), p.alive(10, "500"), p.alive(10, "499")), (200, "500", True, False))

    def test_windows_ancestors_stop_at_a_reused_parent_number(self):
        created = {10: 500, 11: 600, 12: 400}                        # 12 is older than 10: its real parent has ended
        p = capacity.Processes({10: (1, None), 11: (10, None), 12: (10, None)}, lambda pid: 100, created.get)
        self.assertEqual((p.ancestors(11), p.ancestors(12)), ([11, 10], [12]))

    def test_no_process_list(self):
        p = capacity.Processes({}, lambda pid: 1)
        self.assertTrue(p.alive(os.getpid(), "anything"))
        self.assertIsNone(p.used(os.getpid()))

    def test_this_machine(self):
        p = capacity.Processes()
        self.assertTrue(p.alive(os.getpid(), p.start(os.getpid())))
        self.assertFalse(p.alive(os.getpid(), "not it"))
        self.assertIn(os.getppid(), p.ancestors(os.getpid()))
        self.assertGreater(p.used(os.getpid()), 1)


class Peaks(Home):
    def ended(self, peak, exit_code=0, samples=3, now=NOW, kind="shared", need=3072, oom=False, **kw):
        reg = self.reg(now=now)
        j = self.add(reg, kind, pid=10, name="npm-test", peak_mb=peak, samples=samples, need_mb=need, **kw)
        capacity.done(j["id"], exit_code, oom, reg=reg)

    def need(self, kind="shared", mem=None, now=NOW, f="large"):
        reg = self.reg(now=now)
        return reg.expected(reg.new(kind, self.root, 10, name="npm-test"), FIGS[f], None, mem)

    def test_learned_from_runs_that_ended_well(self):
        self.assertEqual(self.need(), 3072)
        self.ended(1000)
        self.assertEqual((self.need(), self.need(mem=900), self.need(mem=2000)), (1100, 1100, 2000))
        self.ended(1500, samples=2)                                  # measured too seldom
        self.ended(1200, exit_code=1)                                # stopped early: says nothing
        self.assertEqual(self.need(), 1100)
        self.ended(4000, exit_code=1)                                # but it did need more than expected
        self.assertEqual(self.need(), 4400)

    def test_lowest_values(self):
        self.ended(20)
        self.ended(300, kind="worker", need=500)
        self.assertEqual((self.need(), self.need("worker")), (256, 500))
        self.ended(900, kind="worker", need=500)
        self.assertEqual(self.need("worker"), 990)

    def test_never_more_than_the_computer_can_give(self):
        self.assertEqual(self.need(mem=99999, f="medium"), 15474 - 3094)

    def test_ten_runs_and_thirty_days(self):
        self.ended(9000)
        for n in range(9):
            self.ended(1000 + n)
        self.assertEqual(self.need(), 9900)
        self.ended(1000)
        self.assertEqual(self.need(), 1109)
        later = NOW + 31 * 86400
        self.assertEqual(self.need(now=later), 3072)
        self.ended(500, now=later)
        with open(os.path.join(self.tmp, "home", "capacity", "peaks.json"), encoding="utf-8") as f:
            d = json.load(f)
        self.assertEqual(d, {"v": 1, "peaks": {
            capacity.platform_id(self.root) + "/shared/npm-test": [[later, 500]]}})

    def test_out_of_memory_asks_for_more(self):
        self.ended(2000, exit_code=137, samples=1, oom=True)
        self.assertEqual(self.need(), math.ceil(1.1 * 1.5 * 3072))

    def test_dead_job_keeps_a_higher_peak(self):
        reg = self.reg()
        for peak, pid in ((4000, 70), (100, 71)):
            self.add(reg, "shared", pid=pid, pstart="1", name="npm-test", peak_mb=peak, samples=5)
        self.assertEqual(reg.jobs(), [])
        self.assertEqual(self.need(), 4400)

    def test_unreadable_peaks_are_replaced(self):
        self.ended(1000)
        path = os.path.join(self.tmp, "home", "capacity", "peaks.json")
        for text in ("{cut", "[]", '{"peaks": 5}', '{"peaks": {"a/b/c": [["x", 1], 3], "d": 7}}'):
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            self.assertEqual(self.need(), 3072)
        self.ended(1000)
        self.assertEqual(self.need(), 1100)


class Names(unittest.TestCase):
    def test_names(self):
        for command, name in (
                ("npm test", "npm-test"), ("npm run build", "npm-build"), ("go test ./...", "go-test"),
                ("python3 -B kit/web/tests/run.py --changed", "run.py"), ("env A=b nice -n 10 bash kit/selftest.sh", "selftest.sh"),
                ("/usr/bin/python3.12 -m pytest -x", "pytest"), ("docker build -t x .", "docker-build"),
                ("npm --token=abc test", "npm"), ("make PASSWORD=abc", "make"), ("C:\\x\\Node.exe Build_All.js", "build_all.js"),
                ("", "job"), ("env", "job")):
            with self.subTest(command):
                self.assertEqual(capacity.job_name(command.split()), name)
        self.assertEqual(len(capacity.job_name(["x" * 90])), 40)

    def test_inline_text_is_only_a_fingerprint(self):
        for argv in (["sh", "-c", "secret=1; run"], ["bash", "-lc", "secret=1; run"], ["python3", "-c", "secret=1"],
                     ["node", "--eval", "secret=1"]):
            self.assertRegex(capacity.job_name(argv), r"^cmd-[0-9a-f]{6}$")
        self.assertNotEqual(capacity.job_name(["sh", "-c", "a"]), capacity.job_name(["sh", "-c", "b"]))

    def test_sizes(self):
        for text, mb in (("3250M", 3250), ("3G", 3072), ("1.5G", 1536), ("700", 700), ("2g", 2048)):
            self.assertEqual(capacity.parse_size(text), mb)
        for text in ("", "0", "1.5M", "-3", "3T", "G", "3 G", "1e9", None):
            with self.assertRaises(ValueError):
                capacity.parse_size(text)


class Fit(Home):
    ROWS = {1: (0, "1", 1), 10: (1, "5", 20), 11: (10, "6", 200), 12: (11, "7", 50), 20: (1, "8", 100)}

    def fit(self, reg, pid, f="failure", most=4):
        self.use(f)
        return capacity.fit(3250, most, reg=reg, policy={}, pid=pid)

    def test_nothing_registered(self):
        reg = self.reg(self.ROWS)
        self.assertEqual((self.fit(reg, 12), self.fit(reg, 12, "full"), self.fit(reg, 12, "blind")), (1, 1, 1))
        self.assertEqual((self.fit(reg, 12, "large"), self.fit(reg, 12, "large", 99)), (4, 31))

    def test_other_jobs_run(self):
        reg = self.reg(self.ROWS)
        self.add(reg, "shared", pid=20)
        self.assertEqual((self.fit(reg, 12), self.fit(reg, 12, "blind")), (0, 0))

    def test_inside_its_own_worker_it_never_waits_for_itself(self):
        reg = self.reg(self.ROWS)
        self.add(reg, pid=11)
        self.assertEqual(self.fit(reg, 12, "full"), 1)
        self.assertEqual(self.fit(reg, 20, "full"), 0)

    def test_inside_a_heavy_job_its_expected_memory_is_raised(self):
        reg = self.reg(self.ROWS)
        j = self.add(reg, "solo", pid=11)
        free = figs(8, 2.0, 15474, 13000)
        self.assertEqual(self.fit(reg, 12, free), 3)
        self.assertEqual(reg.read(j["id"])["need_mb"], 250 + 3 * 3250)
        self.add(reg, "shared", pid=20)
        self.assertEqual(self.fit(reg, 12, "full"), 1)
        self.assertEqual(reg.read(j["id"])["need_mb"], 250 + 3 * 3250)           # never lowered
        with mock.patch.dict(os.environ, {"LOOPSTER_HEAVY_JOB": j["id"]}):
            self.assertEqual(self.fit(reg, 999, "full"), 1)                      # known by its variable


class Show(Home):
    def test_words(self):
        reg = self.reg({1: (0, "1", 1), 10: (1, "5", 20), 11: (10, "6", 205), 12: (1, "7", 3000), 13: (1, "8", 1)})
        self.add(reg, step="S004", started=NOW - 12 * 60)
        self.add(reg, "shared", pid=12, name="npm-test", started=NOW - 30)
        self.add(reg, "solo", pid=13, state="waiting", wait_for="room", name="docker-build")
        with mock.patch.dict(os.environ, {"LOOPSTER_PARALLEL": "8"}):
            d = capacity.show(self.root, self.reg({10: (1, "5", 20), 11: (10, "6", 205), 12: (1, "7", 3000), 13: (1, "8", 1)},
                                                  write=False), dict(FIGS["medium"], cpu_pressure=12.4))
        self.assertEqual(capacity.show_text(d).splitlines(), [
            "Steps: no more fit now: heavy jobs are waiting for room.",
            "Heavy jobs: 1 more fits now, then memory allows no more.",
            "Memory: 9.0 GB free of 15.1 GB. 3.0 GB stay free, 0.4 GB are set aside for running jobs.",
            "Processors: 8, load 1.6 (no new start from 10), CPU pressure 12 % (no new start from 60 %).",
            "Running: 1 step, 1 heavy job. Waiting: 0 steps, 1 heavy job.",
            "  step S004   shop   0.2 GB now, up to 0.5 GB   12 min",
            "  shared npm-test   shop   2.9 GB now, up to 3.0 GB   0 min",
            "  solo docker-build   shop   waiting, up to 3.0 GB   0 min"])

    def test_nothing_to_read(self):
        d = capacity.show(None, self.reg(write=False), FIGS["blind"])
        self.assertEqual(capacity.show_text(d).splitlines(), [
            "Steps: one at a time: this computer's figures cannot be read.",
            "Heavy jobs: one at a time: this computer's figures cannot be read.", "Running: none. Waiting: none."])

    def test_show_changes_nothing(self):
        r = self.run_py("show", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "home")))
        reg = self.reg()
        self.add(reg, pid=4_000_000, pstart="1")                     # dead, but only looking
        before = self.files()
        self.assertEqual(json.loads(self.run_py("--json").stdout)["jobs"], [])
        self.assertEqual(self.files(), before)


class Gate(Home):
    """`capacity.py run`, the working part of loopster/heavy.sh (§ 5)."""

    def setUp(self):
        super().setUp()
        self.loop = os.path.join(self.root, "loopster")
        self.left = []
        self.addCleanup(self.stop_all)

    def stop_all(self):
        self.go()
        for p in self.left:
            if p.poll() is None:
                p.kill()
            p.communicate()

    def gate(self, *args, **kw):
        return self.run_py("run", "--loop-dir", self.loop, *args, **kw)

    def start(self, *args):
        p = subprocess.Popen([sys.executable, "-B", CAPACITY, "run", "--loop-dir", self.loop, *map(str, args)],
                             cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.left.append(p)
        return p

    def path(self, name):
        return os.path.join(self.tmp, name)

    def until(self, what, secs=20):
        end = time.time() + secs
        while time.time() < end:
            got = what()
            if got:
                return got
            time.sleep(0.05)
        self.fail("nothing came in %d s" % secs)

    def states(self):
        out = []
        for name in self.files():
            j = capacity.parse_job(health._try(health._read, os.path.join(self.jobs_dir, name)) or "")
            if j:
                out.append((j["kind"], j["state"], j["wait_for"], j["name"]))
        return sorted(out)

    def holding(self, kind, *opts):
        """A job that runs until the file `go` exists."""
        p = self.start(*opts, kind, "sh", "-c", "touch '%s'; while [ -e '%s' ] && [ ! -e '%s' ]; do sleep 0.05; done" % (
            self.path("up"), self.path("up"), self.path("go")))
        self.until(lambda: os.path.exists(self.path("up")))
        return p

    def go(self):
        open(self.path("go"), "w").close()

    def test_output_input_and_exit_code_pass_through(self):
        r = self.gate("shared", "sh", "-c", "cat; echo err >&2; exit 3", input="in\n")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (3, "in\n", "err\n"))
        self.assertEqual(self.gate("solo", "true").returncode, 0)
        self.assertEqual(self.gate("shared", "printf", "%s|", "$$", "$HOME", "${HOME}", "a  b", "").stdout,
                         "$$|$HOME|${HOME}|a  b||")
        self.assertEqual(self.gate("shared", "sh", "-c", "kill -9 $$").returncode, 137)
        self.assertEqual(self.files(), [])

    def test_a_command_that_cannot_run(self):
        self.assertEqual(self.gate("shared", "no-such-command-here").returncode, 127)
        self.assertEqual(self.gate("shared", self.figs).returncode, 126)
        self.assertEqual(self.files(), [])

    def test_wrong_usage_is_exit_64(self):
        for args in ((), ("shared",), ("both", "true"), ("-w", "x", "shared", "true"), ("--mem", "3T", "solo", "true"),
                     ("--what", "shared", "true"), ("--name",), ("-w", "5")):
            r = self.gate(*args)
            self.assertEqual((r.returncode, "usage: loopster/heavy.sh" in r.stderr), (64, True), args)

    def test_a_job_waits_for_room_and_then_starts(self):
        first = self.holding("shared", "--name", "Big Test")
        self.assertEqual(self.states(), [("shared", "running", "", "big-test")])
        r = self.gate("-w", 1, "shared", "touch", self.path("no"))
        self.assertEqual((r.returncode, os.path.exists(self.path("no"))), (75, False))
        self.assertEqual(r.stderr.splitlines(), [
            "heavy: waiting for room: memory allows no more (1 heavy job running)",
            "heavy: no room after 1 s: memory allows no more. Nothing was started."])
        second = self.start("shared", "touch", self.path("yes"))
        self.until(lambda: ("shared", "waiting", "room", "touch") in self.states())
        self.go()
        self.assertEqual((first.wait(20), second.wait(20), os.path.exists(self.path("yes"))), (0, 0, True))
        self.assertEqual(self.files(), [])

    def test_several_shared_jobs_run_together_when_they_fit(self):
        self.use("large")
        self.holding("shared")
        self.assertEqual(self.gate("-w", 0, "shared", "echo", "x").stdout, "x\n")

    def test_the_size_counts(self):
        self.use("large")
        self.holding("shared", "--mem", "90G")
        self.assertEqual(self.gate("-w", 0, "--mem", "20G", "shared", "true").returncode, 75)
        self.assertEqual(self.gate("-w", 0, "--mem", "1G", "shared", "true").returncode, 0)

    def test_one_solo_at_a_time_in_a_project(self):
        self.use("large")
        first = self.holding("solo")
        r = self.gate("-w", 1, "solo", "true")
        self.assertEqual((r.returncode, r.stderr.splitlines()), (75, [
            "heavy: waiting for its turn: another solo job of this project is running",
            "heavy: no room after 1 s: another solo job of this project is running. Nothing was started."]))
        self.assertEqual(self.gate("-w", 0, "shared", "true").returncode, 0)
        other = os.path.join(self.tmp, "other")
        os.makedirs(os.path.join(other, ".git"))
        self.assertEqual(self.run_py("run", "--loop-dir", os.path.join(other, "loopster"), "-w", 0, "solo",
                                     "true").returncode, 0)
        second = self.start("solo", "true")
        self.until(lambda: ("solo", "waiting", "solo", "true") in self.states())
        self.go()
        self.assertEqual((first.wait(20), second.wait(20), self.files()), (0, 0, []))

    def test_nested_calls_never_wait_for_themselves(self):
        inner = [sys.executable, "-B", CAPACITY, "run", "--loop-dir", self.loop, "-w", "0"]
        for outer in ("shared", "solo"):
            for kind in ("shared", "solo"):
                for clean in ([], ["env", "-i", "PATH=" + os.environ["PATH"], *(
                        "%s=%s" % (k, os.environ[k]) for k in ("LOOPSTER_HOME", "LOOPSTER_CAPACITY_FIGURES",
                                                               "LOOPSTER_BOOT_ID"))]):
                    r = self.gate(outer, *clean, *inner, kind, "echo", "in")
                    self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "in\n", ""), (outer, kind, clean))
        # solo inside shared holds the turn: one more solo inside it runs at once too
        r = self.gate("shared", *inner, "solo", *inner, "solo", "echo", "deep")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "deep\n", ""))

    def test_the_variable_of_a_job_that_has_ended_is_ignored(self):
        self.holding("shared")
        env = dict(os.environ, LOOPSTER_HEAVY_JOB="shared-1-1")
        self.assertEqual(self.gate("-w", 0, "shared", "true", env=env).returncode, 75)

    @unittest.skipIf(os.name == "nt", "signals")
    def test_a_signal_reaches_the_job(self):
        p = self.start("shared", "sh", "-c", "trap 'echo bye; exit 7' TERM; touch '%s'; while :; do sleep 0.05; done"
                       % self.path("up"))
        self.until(lambda: os.path.exists(self.path("up")))
        p.terminate()
        out, _ = p.communicate(timeout=20)
        self.assertEqual((p.returncode, out, self.files()), (7, "bye\n", []))

    @unittest.skipIf(os.name == "nt", "signals")
    def test_a_signal_ends_the_wait(self):
        self.holding("shared")
        p = self.start("shared", "true")
        self.until(lambda: any(s[1] == "waiting" for s in self.states()))
        p.terminate()
        _, err = p.communicate(timeout=20)
        self.assertEqual((p.returncode, "Traceback" in err, [s[1] for s in self.states()]), (143, False, ["running"]))

    @unittest.skipIf(os.name == "nt", "signals")
    def test_a_signal_is_not_lost_while_a_figure_is_read(self):
        """health._try turns every failed reading into None; a signal that comes just then must still end the wait."""
        def read():
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(0.2)
        with capacity.Signals(), self.assertRaises(capacity.Stopped):
            health._try(read)

    @unittest.skipIf(os.name == "nt", "a process the job leaves behind")
    def test_a_process_left_behind_does_not_hold_the_place(self):
        r = self.gate("solo", "sh", "-c", "sleep 30 >/dev/null 2>&1 & echo $!")
        try:
            self.assertEqual(self.gate("-w", 0, "solo", "true").returncode, 0)
        finally:
            with contextlib.suppress(OSError):
                os.kill(int(r.stdout), 9)

    def test_out_of_memory_is_said_and_learned(self):
        ticks = iter((4, 5))
        err = io.StringIO()
        with mock.patch.object(capacity, "_oom_kills", lambda: next(ticks)), contextlib.redirect_stderr(err):
            rc = capacity.gate(["--loop-dir", self.loop, "--name", "npm-test", "shared", "sh", "-c", "kill -9 $$"])
        self.assertEqual((rc, err.getvalue()), (137, "heavy: the computer ran out of memory and ended this job "
                                                     "(npm-test). More memory is set aside for it next time.\n"))
        self.assertEqual([r[0][1] for r in self.reg().peaks().values()], [4608])

    def test_its_own_scope_is_used_only_where_it_works(self):
        seen = []

        def run(*answers):
            seen.clear()
            left = list(answers)

            def one(argv, **kw):
                seen.append(argv)
                return subprocess.CompletedProcess(argv, *left.pop(0))
            return mock.patch.object(capacity.subprocess, "run", one)
        yes, no, changed = (0, b"$$"), (1, b""), (0, b"$")
        with mock.patch.object(health, "system_name", lambda: "linux"), \
                mock.patch.object(capacity.shutil, "which", lambda w: "/bin/" + w):
            with run(yes):
                self.assertEqual(capacity.own_scope("shared-1-2"), [
                    "systemd-run", "--user", "--scope", "--quiet", "--collect", "--unit=loopster-heavy-shared-1-2",
                    "--expand-environment=no", "-p", "OOMPolicy=kill", "--"])
            self.assertEqual((seen[0][5], seen[0][-1]), ("--unit=loopster-try-shared-1-2", "$$"))
            with run(no, yes):
                self.assertNotIn("--expand-environment=no", capacity.own_scope("shared-1-2"))
            with run(no, no, yes):
                self.assertNotIn("OOMPolicy=kill", capacity.own_scope("shared-1-2"))
            with run(no, changed, no):
                self.assertEqual(capacity.own_scope("shared-1-2"), [])
        with mock.patch.object(health, "system_name", lambda: "macos"):
            self.assertEqual(capacity.own_scope("shared-1-2"), [])


class Commands(Home):
    def test_take_bind_done(self):
        sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        try:
            r = self.run_py("take", "--repo", self.root, "--step", "S001", "--pid", os.getpid(), "--limit", "auto",
                            "--running", 0, "--policy-max", 0)
            got = dict(ln.split("=", 1) for ln in r.stdout.splitlines())
            self.assertEqual((r.returncode, list(got)), (0, ["id", "more", "total", "floor", "reason", "text"]), r.stderr)
            self.assertEqual((got["total"], got["floor"], got["text"]), ("12", "0", "memory allows no more"))
            r = self.run_py("bind", "--job", got["id"], "--pid", sleeper.pid)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
            d = json.loads(self.run_py("show", "--repo", self.root, "--json").stdout)
            self.assertEqual([(j["step"], j["pid"], j["state"]) for j in d["jobs"]], [("S001", sleeper.pid, "running")])
            self.assertGreater(d["jobs"][0]["used_mb"], 0)
            for _ in range(2):
                r = self.run_py("done", "--job", got["id"], "--exit", 0)
                self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
            self.assertEqual(self.files(), [])
        finally:
            sleeper.kill()
            sleeper.wait()

    def test_no_room_is_exit_1(self):
        self.use("full")
        r = self.run_py("take", "--repo", self.root, "--step", "S001", "--pid", os.getpid(), "--running", 1)
        self.assertEqual((r.returncode, r.stdout.splitlines()[0], self.files()), (1, "id=", []))

    def test_fit_prints_one_number(self):
        r = self.run_py("fit", "--mem", "3250M", "--max", 4)
        self.assertEqual((r.returncode, r.stdout), (0, "1\n"), r.stderr)

    def test_wrong_usage_is_exit_2(self):
        for args in (("fit", "--mem", "3T", "--max", 4), ("fit", "--mem", "3G", "--max", 0), ("what",),
                     ("done", "--job", "../../x"), ("bind", "--job", "worker-1-1", "--pid", "x"),
                     ("take", "--repo", self.root, "--step", "S001", "--pid", 5, "--limit", "0")):
            self.assertEqual(self.run_py(*args).returncode, 2, args)

    def test_an_unexpected_error_is_exit_4(self):
        os.unlink(self.figs)
        with open(os.path.join(self.tmp, "home"), "w", encoding="utf-8"):
            pass
        with open(os.path.join(self.root, "loopster", ".state", "capacity"), "w", encoding="utf-8"):
            pass                                                     # no folder can be written
        r = self.run_py("take", "--repo", self.root, "--step", "S001", "--pid", os.getpid())
        self.assertEqual((r.returncode, r.stdout), (4, ""))
        self.assertTrue(r.stderr.startswith("capacity: "))


if __name__ == "__main__":
    unittest.main()
