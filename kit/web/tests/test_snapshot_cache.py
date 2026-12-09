"""One shared snapshot per project state (4.11 S004).

Platform.snapshot() keeps its last result keyed by the project's state (tree version, runner state, log, metrics,
plan-usage and wait files) and hands it out again while nothing changed; two requests at once compute it once.
A hit is a fresh copy with the current `generated` time (the page takes its clock skew from it)."""
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import server as web_server  # noqa: E402

TASKS = """<!-- program: demo -->
# Tasks

## T1 — First

- [x] **S001** {rung:opus-medium est:5m tok:1M} Do the first thing. Verify: true
- [ ] **S002** {rung:opus-high est:7m tok:2M after:S001} Do the second thing. Verify: true
"""


def _w(path, text, mode="w"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode, encoding="utf-8") as f:
        f.write(text)


class SnapshotCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="loopster-snapcache-")
        self.root = os.path.join(self.tmp, "proj")
        self.loop = os.path.join(self.root, "loopster")
        _w(os.path.join(self.loop, "runner.sh"), "#!/bin/bash\n")
        _w(os.path.join(self.loop, "TASKS.md"), TASKS)
        _w(os.path.join(self.loop, "PROGRESS.md"), "# Progress\n")
        _w(os.path.join(self.loop, "loopster.log"), "2026-12-08 10:00:00 runner started\n")
        _w(os.path.join(self.loop, "metrics.jsonl"), "")
        env = mock.patch.dict(os.environ, {"LOOPSTER_WEB_STATE": os.path.join(self.tmp, "state")})
        env.start()
        self.addCleanup(env.stop)
        self.plat = web_server.Platform(self.root, ["arg"])
        self.plat.facts = lambda active: {}  # no lib.sh child in these tests
        self.active = False
        self.plat.runner_active = lambda locks=None: self.active
        self.calls = 0
        real = self.plat.status

        def counting(*a, **kw):
            self.calls += 1
            return real(*a, **kw)
        self.plat.status = counting

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def bump(self, name, line):
        path = os.path.join(self.loop, name)
        _w(path, line, "a")
        st = os.stat(path)  # a new size is enough; also move mtime for file systems with coarse clocks
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))

    def test_two_calls_without_change_compute_once(self):
        a = self.plat.snapshot()
        b = self.plat.snapshot()
        self.assertEqual(self.calls, 1)
        self.assertEqual({k: v for k, v in a.items() if k != "generated"},
                         {k: v for k, v in b.items() if k != "generated"})

    def test_hit_is_a_copy_with_a_fresh_generated(self):
        a = self.plat.snapshot()
        a["program"] = "changed by a caller"
        with mock.patch.object(web_server.time, "time", return_value=time.time() + 5):
            b = self.plat.snapshot()
        self.assertNotEqual(b["program"], "changed by a caller")
        self.assertGreaterEqual(b["generated"], int(time.time()) + 4)
        self.assertEqual(self.calls, 1)

    def test_log_line_gives_a_new_snapshot(self):
        a = self.plat.snapshot()
        self.bump("loopster.log", "2026-12-08 10:01:00 step start: S002\n")
        b = self.plat.snapshot()
        self.assertEqual(self.calls, 2)
        self.assertGreater(b["log_offset"], a["log_offset"])

    def test_metrics_line_gives_a_new_snapshot(self):
        self.plat.snapshot()
        self.bump("metrics.jsonl", '{"step": "S001", "program": "demo", "status": "done"}\n')
        self.plat.snapshot()
        self.assertEqual(self.calls, 2)

    def test_runner_state_change_gives_a_new_snapshot(self):
        a = self.plat.snapshot()
        self.active = True
        b = self.plat.snapshot()
        self.assertEqual(self.calls, 2)
        self.assertFalse(a["runner_active"])
        self.assertTrue(b["runner_active"])

    def test_wait_and_plan_usage_files_are_part_of_the_state(self):
        self.plat.snapshot()
        _w(os.path.join(self.loop, ".state", "wait"), "kind: usage\n")
        self.plat.snapshot()
        self.assertEqual(self.calls, 2)

    def test_old_snapshot_is_recomputed(self):
        self.plat.snapshot()
        later = time.time() + web_server.SNAPSHOT_TTL + 1
        with mock.patch.object(web_server.time, "time", return_value=later):
            self.plat.snapshot()
        self.assertEqual(self.calls, 2)

    def test_warnings_are_read_on_every_call(self):
        sigs = iter(["a", "b"])
        self.plat.warn_source = lambda: {"warn": 0, "info": 0, "sig": next(sigs)}
        self.assertEqual(self.plat.snapshot()["warnings"]["sig"], "a")
        self.assertEqual(self.plat.snapshot()["warnings"]["sig"], "b")
        self.assertEqual(self.calls, 1)

    def test_concurrent_calls_compute_once(self):
        real = self.plat.status
        gate = threading.Event()

        def slow(*a, **kw):
            gate.wait(2)
            return real(*a, **kw)
        self.plat.status = slow
        out = []
        threads = [threading.Thread(target=lambda: out.append(self.plat.snapshot())) for _ in range(4)]
        for t in threads:
            t.start()
        time.sleep(0.2)
        gate.set()
        for t in threads:
            t.join(10)
        self.assertEqual(len(out), 4)
        self.assertEqual(self.calls, 1)

    def test_platforms_do_not_share_one_lock(self):
        self.assertIsNot(self.plat._snap_lock, web_server.Platform(self.root, ["arg"])._snap_lock)


class _Client:
    def __init__(self):
        self.alive, self.events = True, []

    def put(self, event, data):
        self.events.append(event)


class WatchTickTest(SnapshotCacheTest):
    """4.11 S007: one Watch per platform serves every client; an idle tick only stats files."""

    def watch(self, n):
        w = self.plat.watch
        w.clients = {_Client() for _ in range(n)}
        w.start(self.plat.snapshot())
        self.calls = 0
        return w

    def test_idle_ticks_recompute_nothing_and_open_no_file(self):
        w = self.watch(8)
        w.tick(set())  # warm any one-time lookups (git dir, imports)
        real_open = open
        opened = []

        def spy(path, *a, **kw):
            opened.append(str(path))
            return real_open(path, *a, **kw)
        with mock.patch("builtins.open", spy), mock.patch("io.open", spy):
            for _ in range(5):
                w.tick(set())
        self.assertEqual(opened, [])
        self.assertEqual(w.recomputes, 0)
        self.assertEqual(self.calls, 0)
        self.assertTrue(all(c.events == [] for c in w.clients))

    def test_one_change_is_one_recompute_for_every_client(self):
        w = self.watch(8)
        self.bump("PROGRESS.md", "### S001 — DONE\n")
        w.tick(set())
        w.tick(set())
        self.assertEqual(w.recomputes, 1)
        self.assertEqual(self.calls, 1)
        for c in w.clients:
            self.assertEqual(c.events.count("snapshot"), 1)

    def test_change_during_tree_compute_is_not_served_as_new(self):
        """4.11 S008: a file that changes while tree() computes its status must not file that (older) status
        under the newer state: the next snapshot computes again."""
        counting = self.plat.status

        def racing(*a, **kw):
            out = counting(*a, **kw)
            if self.calls == 1:
                self.bump("PROGRESS.md", "### S001 — DONE\n")  # the runner writes while the tree is computed
            return out
        self.plat.status = racing
        self.plat.tree()
        self.plat.snapshot()
        self.assertEqual(self.calls, 2)

    def test_head_change_is_still_seen(self):
        g = self.plat.git_dir()
        _w(os.path.join(g, "HEAD"), "ref: refs/heads/main\n")
        first = self.plat.watched_files()
        _w(os.path.join(g, "HEAD"), "ref: refs/heads/other-branch\n")
        st = os.stat(os.path.join(g, "HEAD"))
        os.utime(os.path.join(g, "HEAD"), ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
        files = self.plat.watched_files()
        self.assertIn(os.path.join(g, "refs", "heads", "other-branch"), files)
        self.assertNotIn(os.path.join(g, "refs", "heads", "other-branch"), first)


if __name__ == "__main__":
    unittest.main()
