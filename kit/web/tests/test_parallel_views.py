"""S006: several running steps (parallel mode, FEATURES §§ 5.6–5.7) in status.py, dashboard.py, the web model
and `controls.py kill --step`. The runner writes one `loopster/.state/workers/w<n>` per running step (the
`.state/current` lines plus `worker=`, `worktree=`) and keeps `.state/current` on the oldest one."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, KIT)
import model  # noqa: E402
import status as S  # noqa: E402
import controls  # noqa: E402

TASKS = """<!-- program: p-prog -->
# Loop tasks — p-prog

## Context loading

- read things

## T1 — Work

- [x] **S001** {rung:sonnet-medium est:10m tok:1M} One. Verify: ok.
- [ ] **S002** {rung:opus-high est:10m tok:1M par} Two. Verify: ok.
- [ ] **S003** {rung:sonnet-high est:20m tok:1M par} Three. Verify: ok.
- [ ] **S004** {rung:opus-high est:10m tok:1M} Four. Verify: ok.
"""


def kv_text(step, rung, started, worker=None):
    lines = ["program=p-prog", "step=" + step, "rung=" + rung, "base_rung=" + rung, "attempt=1", "resumed=0",
             "started=%d" % started, "est_secs=600"]
    if worker:
        lines += ["worker=" + worker, "worktree=/tmp/wt-" + step, "parallel=2"]
    return "\n".join(lines) + "\n"


class ParallelViewsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="loop-par-views-")
        self.loop = os.path.join(self.tmp, "loopster")
        os.makedirs(os.path.join(self.loop, ".state", "workers"))
        with open(os.path.join(self.loop, "TASKS.md"), "w", encoding="utf-8") as f:
            f.write(TASKS)
        open(os.path.join(self.loop, "metrics.jsonl"), "w").close()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write(self, rel, text):
        with open(os.path.join(self.loop, rel), "w", encoding="utf-8") as f:
            f.write(text)

    def parallel(self):
        self.write(".state/current", kv_text("S002", "opus-high", 1000))
        self.write(".state/workers/w2", kv_text("S003", "sonnet-high", 1100, "w2"))
        self.write(".state/workers/w1", kv_text("S002", "opus-high", 1000, "w1"))
        for side in ("w1.rc", "w1.kill", "w2.turn", "w2.ctl"):  # the runner's other per-worker files
            self.write(".state/workers/" + side, "0\n")

    # ---- the shared reader
    def test_running_kvs_parallel_oldest_first(self):
        self.parallel()
        rk = S.running_kvs(self.loop)
        self.assertEqual([(k["step"], k["worker"]) for k in rk], [("S002", "w1"), ("S003", "w2")])

    def test_running_kvs_serial_is_current(self):
        self.write(".state/current", kv_text("S002", "opus-high", 1000))
        os.rmdir(os.path.join(self.loop, ".state", "workers"))
        self.assertEqual([k["step"] for k in S.running_kvs(self.loop)], ["S002"])
        self.assertIsNone(S.running_kvs(self.loop)[0].get("worker"))

    # ---- status.py
    def test_status_collect_and_render_two_running(self):
        self.parallel()
        d = S.collect(self.loop, now=1300, runner_active=True, facts={})
        self.assertEqual(d["current"]["id"], "S002")
        self.assertEqual([(c["id"], c["worker"], c["elapsed"]) for c in d["running"]],
                         [("S002", "w1", 300), ("S003", "w2", 200)])
        self.assertEqual([s["id"] for s in d["remaining_list"]], ["S004"])
        self.assertEqual([s["id"] for s in d["next_steps"]], ["S004"])
        # remaining time: S004 in full + both running steps' rest (600-300, 1200-200)
        self.assertEqual(d["remaining_expected_secs"], 600 + 300 + 1000)
        text = S.render(d)
        self.assertIn("**Running steps**", text)
        self.assertNotIn("**Current step**", text)
        row2 = next(l for l in text.splitlines() if l.startswith("| w2 "))
        self.assertIn("S003", row2)
        short = S.render_steps(d)
        self.assertEqual(len([l for l in short.splitlines() if l.startswith("- **Running:**")]), 1)
        self.assertIn("S002", short)
        self.assertIn("w2: S003", short)

    def test_status_serial_unchanged(self):
        self.write(".state/current", kv_text("S002", "opus-high", 1000))
        d = S.collect(self.loop, now=1300, runner_active=True, facts={})
        self.assertEqual([c["id"] for c in d["running"]], ["S002"])
        self.assertNotIn("worker", d["current"])
        text = S.render(d)
        self.assertIn("**Current step**", text)
        self.assertNotIn("Running steps", text)
        self.assertEqual([s["id"] for s in d["remaining_list"]], ["S003", "S004"])

    # ---- web model
    def test_tree_marks_both_running_and_lists_them(self):
        self.parallel()
        tree = model.build_tree(self.loop, runner_active=True, now=1300)
        steps = {s["id"]: s for p in tree["programs"] for ph in p["phases"] for s in ph["steps"]}
        self.assertEqual(steps["S002"]["state"], "running")
        self.assertEqual(steps["S003"]["state"], "running")
        self.assertEqual(steps["S004"]["state"], "pending")
        run = model.running_attempts(self.loop, "p-prog")
        self.assertEqual([(r["step"], r["worker"], r["rung"], r["started"]) for r in run],
                         [("S002", "w1", "opus-high", 1000), ("S003", "w2", "sonnet-high", 1100)])

    def test_timeline_has_a_running_bar_per_worker(self):
        self.parallel()
        tree = model.build_tree(self.loop, runner_active=True, now=1300)
        key = tree["programs"][-1]["key"]
        tl = model.timeline_payload(self.loop, tree, key, events=[], now=1300)
        run = [a for a in tl["attempts"] if a[4] == "running"]
        self.assertEqual([(a[6], a[7]) for a in run], [("S002", "w1"), ("S003", "w2")])
        self.assertTrue(tl["workers"])

    def test_timeline_serial_has_no_worker(self):
        self.write(".state/current", kv_text("S002", "opus-high", 1000))
        tree = model.build_tree(self.loop, runner_active=True, now=1300)
        tl = model.timeline_payload(self.loop, tree, tree["programs"][-1]["key"], events=[], now=1300)
        self.assertEqual([len(a) for a in tl["attempts"]], [7])
        self.assertFalse(tl["workers"])

    # ---- controls.py kill --step
    def _lock(self):
        os.makedirs(os.path.join(self.loop, ".lock.d"))
        self.write(".lock.d/pid", "%d\n" % os.getpid())

    def test_kill_targets_any_running_step(self):
        self.parallel()
        self._lock()
        got = controls.action_kill(self.loop, "retry", "S003")
        self.assertEqual((got["step"], got["started"]), ("S003", "1100"))
        with self.assertRaises(controls.ConflictError):
            controls.action_kill(self.loop, "retry", "S004")  # not running: refused
        with self.assertRaises(controls.ConflictError):  # S003's kill not yet seen by its watchdog: no overwrite
            controls.action_kill(self.loop, "retry", "S002")

    def test_full_view_lists_running(self):
        self.parallel()
        self._lock()
        st = controls.full_view(self.loop)["state"]
        self.assertEqual(st["current"]["step"], "S002")
        self.assertEqual([(r["step"], r["worker"]) for r in st["running"]], [("S002", "w1"), ("S003", "w2")])

    # ---- dashboard.py
    def test_dashboard_lists_every_running_step(self):
        self.parallel()
        for name in ("status.py", "metrics.py", "os_compat.py"):
            shutil.copy(os.path.join(KIT, name), os.path.join(self.loop, name))
        d = S.collect(self.loop, now=1300, runner_active=True, facts={})
        sys.path.insert(0, KIT)
        import dashboard
        lines = dashboard.running_lines(d, 1300, lambda s: s)
        text = re.sub(r"\x1b\[[0-9;]*m", "", "\n".join(lines))
        self.assertIn("S003", text)
        self.assertIn("w2", text)
        self.assertIn("00:03:20", text)  # S003's own clock: 200 s


if __name__ == "__main__":
    unittest.main()
