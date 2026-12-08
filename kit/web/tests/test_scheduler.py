"""Machine scheduler (FEATURES § 12.6): kit/engine/scheduler.py, `loop-kit scheduler start|stop|status|boot`.

Fixture platforms and the kit home live in temporary folders; the clock is fake. No test reads or writes a real
platform, the real crontab or the owner's tmux server (the tmux test uses its own server through TMUX_TMPDIR).
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

WEB = Path(__file__).resolve().parent.parent
KIT = WEB.parent
sys.path.insert(0, str(KIT / "engine"))
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import os_compat  # noqa: E402
import scheduled  # noqa: E402
import scheduler  # noqa: E402
from slowmark import slow  # noqa: E402  (run.py skips it unless --all or --slow)

TASKS = """<!-- program: {slug} -->
# Tasks

## T1 — Things

- [x] **S001** {{rung:sonnet-medium}} first. Verify: true
- [ ] **S002** {{rung:sonnet-medium}} second. Verify: true
- [ ] **S003** {{rung:sonnet-medium}} third. Verify: true
"""

NOW = int(datetime(2026, 12, 6, 10, 0, tzinfo=timezone.utc).timestamp())

START_SH = """#!/bin/sh
echo "start $(pwd)" >> "{log}"
echo "loop started"
"""

CRONTAB = """#!/bin/sh
f="{tab}"
if [ "$1" = "-l" ]; then
  [ -f "$f" ] || {{ echo "no crontab for tester" >&2; exit 1; }}
  cat "$f"; exit 0
fi
cp "$1" "$f"
"""


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sched-machine-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / "kit-home"
        self.home.mkdir()
        env = mock.patch.dict(os.environ, {"LOOPSTER_HOME": str(self.home), "LOOPSTER_TZ": "+3",
                                           "LOOPSTER_WEB_ROOTS": str(self.tmp / "projects"),
                                           "LOOPSTER_CONTROLS_ACTOR": "tester"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("LOOPSTER_CONTROLS_SRC", None)
        live = mock.patch.object(scheduled, "_live_roots", lambda: [])   # no tmux / crontab of this machine
        live.start()
        self.addCleanup(live.stop)
        self.starts = self.tmp / "starts.log"

    def platform(self, name, slug="prog-a", real=False):
        """A fixture platform; real=True copies the kit's Python files in so its own controls.py runs."""
        loop = self.tmp / "projects" / name / "loopster"
        (loop / ".state").mkdir(parents=True)
        (loop / "runner.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        (loop / "TASKS.md").write_text(TASKS.format(slug=slug), encoding="utf-8")
        st = loop / "start.sh"
        st.write_text(START_SH.format(log=self.starts), encoding="utf-8")
        st.chmod(0o755)
        if real:
            for f in KIT.glob("*.py"):
                shutil.copy(f, loop / f.name)
            (loop / "engine").mkdir()
            for f in (KIT / "engine").glob("*.py"):
                shutil.copy(f, loop / "engine" / f.name)
        return loop

    def root(self, loop):
        return os.path.realpath(str(loop.parent))

    def add(self, loop, kind, *args, now=NOW):
        return scheduled.add(loop, kind, list(args), now=now)

    def started(self):
        try:
            return self.starts.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []

    def listed(self):
        try:
            return (self.home / "scheduler" / "platforms").read_text(encoding="utf-8").split()
        except OSError:
            return []


class Tick(Base):
    """One pass with a fake clock, a fake fire and a fake runner check."""

    def setUp(self):
        super().setUp()
        self.fired = []
        self.active = set()

    def tick(self, now):
        return scheduler.tick(now, fire=lambda root, t: self.fired.append((root, t)) or [f"fired {root}"],
                              active=lambda root: root in self.active)

    def test_starts_a_stopped_platform_once_due(self):
        a = self.platform("alpha")
        self.add(a, "start-at", "+1h")
        self.assertEqual(self.tick(NOW + 1800), [])
        self.assertEqual(self.fired, [])
        lines = self.tick(NOW + 3600)
        self.assertEqual(self.fired, [(self.root(a), NOW + 3600)])
        self.assertTrue(any(self.root(a) in ln for ln in lines))

    def test_never_a_running_one(self):
        a = self.platform("alpha")
        self.add(a, "resume-at", "+1h")
        self.active.add(self.root(a))
        self.tick(NOW + 3700)
        self.assertEqual(self.fired, [])
        self.assertIn(self.root(a), self.listed())     # kept: its rule is still pending

    def test_pause_and_stop_rules_are_left_to_the_runner(self):
        a = self.platform("alpha")
        self.add(a, "pause-at", "+1h")
        self.add(a, "stop-after-step", "S002")
        self.tick(NOW + 7200)
        self.assertEqual(self.fired, [])
        self.assertIn(self.root(a), self.listed())

    def test_resume_after_other_platform(self):
        a, b = self.platform("alpha"), self.platform("beta", "prog-b")
        self.add(b, "resume-after", scheduled.platform_id(self.root(a)), "S002")
        self.tick(NOW + 60)
        self.assertEqual(self.fired, [])
        p = a / "TASKS.md"
        p.write_text(p.read_text(encoding="utf-8").replace("- [ ] **S002**", "- [x] **S002**"), encoding="utf-8")
        self.tick(NOW + 90)
        self.assertEqual(self.fired, [(self.root(b), NOW + 90)])

    def test_drops_roots_without_pending_rules_or_loop(self):
        a, b = self.platform("alpha"), self.platform("beta", "prog-b")
        r = self.add(a, "start-at", "+1h")
        self.add(b, "start-at", "+2h")
        scheduled.cancel(a, r["id"])
        shutil.rmtree(b)
        self.tick(NOW + 60)
        self.assertEqual(self.listed(), [])
        log = (self.home / "scheduler" / "scheduler.log").read_text(encoding="utf-8")
        self.assertIn("no pending rule", log)
        self.assertIn("no loopster/", log)

    def test_next_wait_wakes_at_the_rule_time(self):
        a = self.platform("alpha")
        self.add(a, "start-at", "+1h")
        self.assertEqual(scheduler.next_wait(NOW), scheduler.TICK)
        self.assertEqual(scheduler.next_wait(NOW + 3600 - 7), 7)
        self.assertEqual(scheduler.next_wait(NOW + 3600 + 5), scheduler.TICK)   # overdue: the tick just handled it

    def test_broken_schedule_file_is_logged_not_fatal(self):
        a, b = self.platform("alpha"), self.platform("beta", "prog-b")
        self.add(a, "start-at", "+1h")
        self.add(b, "start-at", "+1h")
        (a / ".state" / "schedule.json").write_text("{not json", encoding="utf-8")
        self.tick(NOW + 3600)
        self.assertEqual(self.fired, [(self.root(b), NOW + 3600)])
        self.assertIn(self.root(a), self.listed())


class RealFire(Base):
    """The scheduler runs the platform's own controls.py, which calls its loopster/start.sh."""

    @unittest.skipIf(os_compat.IS_WINDOWS, "start.sh fixture")
    def test_starts_once_and_records_the_rule(self):
        a = self.platform("alpha", real=True)
        r = self.add(a, "start-at", "+1h")
        lines = scheduler.tick(NOW + 3605)
        self.assertEqual(len(self.started()), 1, lines)
        self.assertTrue(any(f"schedule fired: start-at" in ln and r["id"] in ln for ln in lines), lines)
        rule = scheduled.read(a)["rules"][0]
        self.assertEqual(rule["state"], "fired")
        scheduler.tick(NOW + 3640)
        self.assertEqual(len(self.started()), 1)
        self.assertNotIn(self.root(a), self.listed())     # nothing pending any more

    @unittest.skipIf(os_compat.IS_WINDOWS, "flock fixture")
    def test_runner_lock_held_means_no_start(self):
        a = self.platform("alpha", real=True)
        self.add(a, "start-at", "+1h")
        with os_compat.lock(a / ".lock") as lk:
            self.assertTrue(lk.ok)
            with mock.patch.dict(os.environ, {"LOOPSTER_NO_FLOCK": ""}):
                if not shutil.which("flock"):
                    self.skipTest("no flock(1)")
                scheduler.tick(NOW + 3605)
        self.assertEqual(self.started(), [])
        self.assertEqual(scheduled.read(a)["rules"][0]["state"], "pending")


class Instance(Base):
    def test_one_instance_only(self):
        d = self.home / "scheduler"
        with os_compat.lock(d / "lock", wait=0) as lk:
            self.assertTrue(lk.ok)
            out = io.StringIO()
            with redirect_stdout(out):
                rc = scheduler.run(clock=lambda: NOW, sleep=lambda s: None, max_ticks=1)
            self.assertEqual(rc, 1)
            self.assertIn("already running", out.getvalue())

    def test_run_writes_pid_sleeps_and_cleans_up(self):
        a = self.platform("alpha")
        self.add(a, "start-at", "+1h")
        clock = [NOW + 3600 - 45]
        slept, pids = [], []

        def sleep(s):
            slept.append(s)
            pids.append((self.home / "scheduler" / "pid").read_text(encoding="utf-8").split()[0])
            clock[0] += s

        with mock.patch.object(scheduler, "fire_platform", lambda root, t: [f"fired at {t}"]) as _:
            rc = scheduler.run(clock=lambda: clock[0], sleep=sleep, max_ticks=3)
        self.assertEqual(rc, 0)
        self.assertEqual(slept, [30, 15])
        self.assertEqual(set(pids), {str(os.getpid())})
        self.assertFalse((self.home / "scheduler" / "pid").exists())
        log = (self.home / "scheduler" / "scheduler.log").read_text(encoding="utf-8")
        self.assertIn("scheduler started", log)
        self.assertIn(f"fired at {NOW + 3600}", log)
        self.assertIn("scheduler stopped", log)

    def test_stale_pid_file_is_not_running(self):
        d = self.home / "scheduler"
        d.mkdir()
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()
        (d / "pid").write_text(f"{p.pid}\n", encoding="utf-8")
        self.assertFalse(scheduled.scheduler_running())
        self.assertIsNone(scheduler.running_pid())

    def test_log_rotates_at_one_megabyte(self):
        d = self.home / "scheduler"
        d.mkdir()
        (d / "scheduler.log").write_text("x" * (scheduler.LOG_MAX + 10), encoding="utf-8")
        scheduler.log("hello", now=NOW)
        self.assertTrue((d / "scheduler.log.1").is_file())
        self.assertIn("hello", (d / "scheduler.log").read_text(encoding="utf-8"))
        self.assertLess((d / "scheduler.log").stat().st_size, 200)

    @unittest.skipIf(os_compat.IS_WINDOWS, "tmux")
    def test_start_refuses_without_tmux(self):
        empty = self.tmp / "empty-bin"
        empty.mkdir()
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"PATH": str(empty)}), redirect_stdout(out):
            rc = scheduler.cmd_start()
        self.assertEqual(rc, 1)
        self.assertIn("tmux", out.getvalue())


class Status(Base):
    def test_status_json(self):
        a = self.platform("alpha")
        self.add(a, "start-at", "+1h")
        self.add(a, "pause-at", "+2h")
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"LOOPSTER_CRONTAB_BIN": str(self.tmp / "no-crontab")}), redirect_stdout(out):
            rc = scheduler.main(["status", "--json"])
        self.assertEqual(rc, 0)
        st = json.loads(out.getvalue())
        self.assertFalse(st["running"])
        self.assertIsNone(st["pid"])
        self.assertFalse(st["boot"])
        [p] = st["platforms"]
        self.assertEqual(p["root"], self.root(a))
        self.assertEqual(p["pending"], 2)
        self.assertEqual(p["next"]["kind"], "start-at")
        self.assertEqual(p["next"]["at"], NOW + 3600)
        self.assertIn("14:00", p["next"]["text"])                  # 11:00 UTC shown at LOOPSTER_TZ +3

    def test_status_text(self):
        a = self.platform("alpha")
        self.add(a, "start-at", "+1h")
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"LOOPSTER_CRONTAB_BIN": str(self.tmp / "no-crontab")}), redirect_stdout(out):
            scheduler.main(["status"])
        text = out.getvalue()
        self.assertIn("not running", text)
        self.assertIn("boot: off", text)
        self.assertIn(self.root(a), text)
        self.assertIn("start-at", text)


@unittest.skipIf(os_compat.IS_WINDOWS, "crontab")
class Boot(Base):
    def setUp(self):
        super().setUp()
        self.tab = self.tmp / "crontab.txt"
        fake = self.tmp / "crontab"
        fake.write_text(CRONTAB.format(tab=self.tab), encoding="utf-8")
        fake.chmod(0o755)
        p = mock.patch.dict(os.environ, {"LOOPSTER_CRONTAB_BIN": str(fake)})
        p.start()
        self.addCleanup(p.stop)

    def run_main(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = scheduler.main(list(argv))
        return rc, out.getvalue()

    def test_boot_on_and_off(self):
        self.tab.write_text("0 * * * * echo keep # mine\n", encoding="utf-8")
        rc, _ = self.run_main("boot", "on")
        self.assertEqual(rc, 0)
        rc, _ = self.run_main("boot", "on")        # twice: still one line
        lines = self.tab.read_text(encoding="utf-8").splitlines()
        ours = [ln for ln in lines if scheduler.CRON_TAG in ln]
        self.assertEqual(len(ours), 1)
        self.assertTrue(ours[0].startswith("@reboot "))
        self.assertIn("scheduler.py", ours[0])
        self.assertIn(" start", ours[0])
        self.assertIn(f"LOOPSTER_HOME='{self.home}'", ours[0])
        self.assertIn("0 * * * * echo keep # mine", lines)
        self.assertTrue(scheduler.boot_enabled())
        rc, _ = self.run_main("boot", "off")
        self.assertEqual(rc, 0)
        self.assertEqual(self.tab.read_text(encoding="utf-8").splitlines(), ["0 * * * * echo keep # mine"])
        self.assertFalse(scheduler.boot_enabled())

    def test_boot_on_from_no_crontab(self):
        rc, _ = self.run_main("boot", "on")
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.tab.read_text(encoding="utf-8").splitlines()), 1)

    def test_boot_refuses_a_path_cron_cannot_hold(self):
        with mock.patch.dict(os.environ, {"LOOPSTER_HOME": str(self.tmp / "50%home")}):
            rc, _ = self.run_main("boot", "on")
        self.assertEqual(rc, 2)
        self.assertFalse(self.tab.exists())


class WindowsTask(Base):
    def test_logon_task_script(self):
        s = scheduler.task_script(True, python="C:\\Py'thon\\python.exe", script="C:\\kit\\engine\\scheduler.py")
        self.assertIn("Register-ScheduledTask", s)
        self.assertIn("-TaskPath '\\loopster\\'", s)
        self.assertIn("-TaskName 'scheduler'", s)
        self.assertIn("-TaskPath '\\loop-kit\\' -TaskName 'loop-sched'", s)  # the 4.x task is removed  names: old
        self.assertIn("-AtLogOn", s)
        self.assertIn("C:\\Py''thon\\python.exe", s)
        off = scheduler.task_script(False)
        self.assertIn("Unregister-ScheduledTask", off)
        self.assertIn("-TaskName 'loop-sched'", off)  # names: old

    def test_fake_task_folder(self):
        fake = self.tmp / "tasks"
        fake.mkdir()
        with mock.patch.dict(os.environ, {"LOOPSTER_SCHTASKS_FAKE": str(fake)}), \
                mock.patch.object(scheduler, "WINDOWS", True), redirect_stdout(io.StringIO()):
            self.assertFalse(scheduler.boot_enabled())
            self.assertEqual(scheduler.boot(True), 0)
            self.assertTrue(scheduler.boot_enabled())
            self.assertEqual(scheduler.boot(False), 0)
            self.assertFalse(scheduler.boot_enabled())


@slow
@unittest.skipIf(os_compat.IS_WINDOWS or not shutil.which("tmux"), "needs tmux")
class RealTmux(Base):
    """start, status and stop with a real tmux on a private server (TMUX_TMPDIR), never the owner's."""

    def test_start_status_stop(self):
        sock = Path(tempfile.mkdtemp(prefix="tmx-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, sock, True)
        env = mock.patch.dict(os.environ, {"TMUX_TMPDIR": str(sock)})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("TMUX", None)
        self.addCleanup(subprocess.run, ["tmux", "kill-server"], capture_output=True)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(scheduler.cmd_start(), 0, out.getvalue())
        pid = scheduler.running_pid()
        self.assertIsNotNone(pid, out.getvalue())
        self.assertTrue(scheduled.scheduler_running())
        with redirect_stdout(io.StringIO()) as again:
            self.assertEqual(scheduler.cmd_start(), 0)
        self.assertIn("already running", again.getvalue())
        self.assertEqual(scheduler.running_pid(), pid)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(scheduler.cmd_stop(), 0)
        deadline = time.time() + 5
        while os_compat.pid_alive(pid) and time.time() < deadline:
            time.sleep(0.1)
        self.assertFalse(os_compat.pid_alive(pid))
        self.assertIsNone(scheduler.running_pid())
        r = subprocess.run(["tmux", "has-session", "-t", scheduler.SESSION], capture_output=True)
        self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
