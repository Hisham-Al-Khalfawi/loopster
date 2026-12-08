"""Decimation and time line tests (S004, CHARTS § 4.8, § 5.3, § 5.5): LTTB that only selects raw points and
keeps first, last, min and max; the exact window; step-attempt intervals for the Gantt; wait intervals from
the typed loopster.log events (3.6 and the 3.7 gate lines)."""
import json
import math
import os
import random
import shutil
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import model  # noqa: E402
from test_model import rec, write  # noqa: E402
from test_series import ALPHA, BETA  # noqa: E402

T0 = 1798761600  # 2027-01-01 00:00:00 UTC


def line(t, text):
    import time
    return "[%s UTC] %s" % (time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(t)), text)


class LttbTest(unittest.TestCase):
    def test_10000_to_500_keeps_first_last_min_max(self):
        rnd = random.Random(7)
        pts = [[i * 10, math.sin(i / 300.0) * 50 + rnd.uniform(-5, 5), i] for i in range(10000)]
        pts[4321][1] = 500.0   # a spike: the max
        pts[777][1] = -400.0   # a dip: the min
        out = model.lttb(pts, 500)
        self.assertEqual(len(out), 500)
        self.assertIs(out[0], pts[0])
        self.assertIs(out[-1], pts[-1])
        vals = [p[1] for p in out]
        self.assertIn(500.0, vals)
        self.assertIn(-400.0, vals)
        # only raw points, in order, no averaging
        idx = [p[2] for p in out]
        self.assertEqual(idx, sorted(set(idx)))
        for p in out:
            self.assertIs(p, pts[p[2]])

    def test_small_input_unchanged(self):
        pts = [[i, i, i] for i in range(5)]
        self.assertEqual(model.lttb(pts, 10), pts)
        self.assertEqual(model.lttb(pts, 5), pts)
        self.assertEqual(model.lttb(pts, 2), [pts[0], pts[-1]])

    def test_decimate_exact_window(self):
        pts = [[i * 10, float(i), i] for i in range(1000)]
        # window 2000..2500 holds 51 raw points: all kept, plus one just outside each edge
        out, exact, n = model.decimate(pts, 100, 2000, 2500)
        self.assertTrue(exact)
        self.assertEqual(n, 51)
        self.assertEqual([p[0] for p in out], [1990] + list(range(2000, 2501, 10)) + [2510])
        # window with more raw points than asked: LTTB inside, edges and outside neighbours kept
        out, exact, n = model.decimate(pts, 50, 1000, 8000)
        self.assertFalse(exact)
        self.assertEqual(n, 701)
        self.assertEqual(len(out), 52)
        self.assertEqual((out[0][0], out[1][0], out[-2][0], out[-1][0]), (990, 1000, 8000, 8010))
        # no window: the whole series
        out, exact, n = model.decimate(pts, 2000)
        self.assertTrue(exact)
        self.assertEqual(out, pts)

    def test_decimate_payload(self):
        pay = {"series": [{"points": [[i, float(i), i] for i in range(300)], "n_raw": 300, "exact": True,
                           "expected": [[i, float(i)] for i in range(300)]}]}
        model.decimate_payload(pay, 60)
        s = pay["series"][0]
        self.assertEqual(len(s["points"]), 60)
        self.assertEqual(len(s["expected"]), 60)
        self.assertEqual(s["n_raw"], 300)
        self.assertFalse(s["exact"])
        self.assertEqual((pay["points"], pay["from"], pay["to"]), (60, None, None))


class WaitsTest(unittest.TestCase):
    def evs(self, lines):
        return model.LogTail(None)._events(lines)

    def test_typed_waits(self):
        L = [
            line(T0, "=== loop start (pid 1)"),
            line(T0 + 10, "--- iteration 1 [x-beta]: step S001 on opus-high"),
            line(T0 + 100, "account usage limit reached; waiting 5 min (until 00:06 UTC), then retrying step S001 (wait 1)."),
            line(T0 + 400, "--- iteration 2 [x-beta]: step S001 on opus-high"),
            line(T0 + 500, "environment fault (api: API Error (500)); waiting 1 min (until 00:09 UTC), then retrying step S001 on opus-high (wait 1)."),
            line(T0 + 560, "environment fault (api: API Error (500)); waiting 2 min (until 00:11 UTC), then retrying step S001 on opus-high (wait 2)."),
            line(T0 + 700, "environment probe passed (S001); retrying"),
            line(T0 + 710, "--- iteration 3 [x-beta]: step S001 on opus-high"),
            line(T0 + 800, "step done: S001 [x-beta]"),
            line(T0 + 900, "owner hold (dentist) until 2027-01-01 00:20 UTC"),
            line(T0 + 1200, "owner hold expired (2027-01-01 00:20 UTC); removed"),
            line(T0 + 1210, "outside run window, next start 2027-01-01 01:00 UTC (windows 01:00-05:00)"),
            line(T0 + 3600, "--- iteration 4 [x-beta]: step S002 on opus-high"),
            line(T0 + 3700, "waiting for a machine slot (2 of 2 busy); rank 3 in the machine policy"),
            line(T0 + 3720, "machine slot 1 of 2 taken after waiting 20s"),
            line(T0 + 3730, "--- iteration 5 [x-beta]: step S002 on opus-high"),
            line(T0 + 3800, "guard: weekly plan usage 91% ≥ 90% (LOOPSTER_GUARD_WEEKLY); waiting until 2027-01-02 00:00 UTC"),
            line(T0 + 4000, "guard: LOOPSTER_GUARD_WEEKLY cleared; resuming"),
            line(T0 + 4100, "stop requested by stop flag"),
            line(T0 + 4101, "=== loop end"),
            line(T0 + 5000, "=== loop start (pid 2)"),
            line(T0 + 5100, "owner hold until released"),
        ]
        w = model.waits(self.evs(L), now=T0 + 6000)
        got = [(x["kind"], x["from"] - T0, x["to"] - T0) for x in w]
        self.assertEqual(got, [
            ("usage_wait", 100, 360),  # ends at its until: the retry follows
            ("env_fault", 500, 660),  # two lines merge; the last until
            ("hold", 900, 1200),
            ("window", 1210, 3600),
            ("slot", 3700, 3720),
            ("guard", 3800, 4000),
            ("stopped", 4100, 5000),
            ("hold", 5100, 6000),
        ])
        self.assertEqual(w[0]["until"], T0 + 360)
        self.assertEqual(w[2]["until"], T0 + 1200)
        self.assertEqual(w[3]["until"], T0 + 3600)
        self.assertIsNone(w[-1]["until"])
        self.assertTrue(w[-1]["open"])
        self.assertIn("usage limit", w[0]["text"])
        # range filter: only the waits overlapping [from, to]
        w2 = model.waits(self.evs(L), now=T0 + 6000, lo=T0 + 1000, hi=T0 + 3650)
        self.assertEqual([x["kind"] for x in w2], ["hold", "window"])

    def test_usage_until_past_midnight(self):
        L = [line(T0 - 120, "account usage limit reached; waiting 5 min (until 00:03 UTC), then retrying step S001 (wait 1).")]
        w = model.waits(self.evs(L), now=T0 + 600)
        self.assertEqual(w[0]["until"], T0 + 180)
        self.assertEqual(w[0]["to"], T0 + 180)  # nothing after it: ends at its until, not at now


class TimelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="loop-web-timeline-")
        lp = self.loop = os.path.join(self.tmp, "loopster")
        a = os.path.join(lp, "archive", "20261101-1000-x-alpha")
        write(os.path.join(a, "TASKS.md"), ALPHA)
        write(os.path.join(a, "metrics.jsonl"), "\n".join(json.dumps(x) for x in [
            rec("x-alpha", "S001", "done", 300, 100, "sonnet-medium", started=1000),
            rec("x-alpha", "S002", "done", 600, 100, "opus-high", started=1400),
        ]) + "\n")
        write(os.path.join(lp, "TASKS.md"), BETA)
        write(os.path.join(lp, "metrics.jsonl"), "\n".join(json.dumps(x) for x in [
            rec("x-beta", "S002", "no_progress", 200, 100, "opus-medium", started=2700),
            rec("x-beta", "S002", "done", 400, 100, "opus-high", started=3000, attempt=2),
            rec("x-beta", "S004", "done", 600, 100, "opus-high", started=3500),
        ]) + "\n")
        write(os.path.join(lp, ".state", "current"),
              "program=x-beta\nstep=S005\nrung=opus-high\nattempt=1\nstarted=4200\n")
        write(os.path.join(lp, "loopster.log"), "\n".join([
            line(2600, "=== loop start (pid 1)"),
            line(3300, "account usage limit reached; waiting 2 min (until 00:57 UTC), then retrying step S004 (wait 1)."),
            line(3450, "--- iteration 3 [x-beta]: step S004 on opus-high"),
        ]) + "\n")
        self.tree = model.build_tree(self.loop, runner_active=True)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_program_lanes_are_topics(self):
        t = model.timeline_payload(self.loop, self.tree, "active:x-beta", now=4400)
        self.assertEqual([l["name"] for l in t["lanes"]], ["T1 — Build", "T2 — Review"])
        self.assertEqual(t["attempts"], [
            [0, 2700, 2900, "opus-medium", "no_progress", 1, "S002"],
            [0, 3000, 3400, "opus-high", "done", 2, "S002"],
            [1, 3500, 4100, "opus-high", "done", 1, "S004"],
            [1, 4200, None, "opus-high", "running", 1, "S005"],
        ])
        self.assertFalse(t["capped"])
        self.assertEqual([(w["kind"], w["from"], w["to"]) for w in t["waits"]], [("usage_wait", 3300, 3420)])

    def test_build_lanes_are_programs_and_range_and_cap(self):
        t = model.timeline_payload(self.loop, self.tree, "build", now=4400)
        self.assertEqual([l["key"] for l in t["lanes"]], ["a:20261101-1000-x-alpha", "active:x-beta"])
        self.assertEqual([(a[0], a[6]) for a in t["attempts"]],
                         [(0, "S001"), (0, "S002"), (1, "S002"), (1, "S002"), (1, "S004"), (1, "S005")])
        t = model.timeline_payload(self.loop, self.tree, "build", now=4400, lo=2950, hi=3600)
        self.assertEqual([(a[1], a[6]) for a in t["attempts"]], [(3000, "S002"), (3500, "S004")])
        t = model.timeline_payload(self.loop, self.tree, "build", now=4400, cap=2)
        self.assertTrue(t["capped"])
        self.assertEqual([a[6] for a in t["attempts"]], ["S004", "S005"])  # newest kept

    def test_unknown_key(self):
        with self.assertRaises(KeyError):
            model.timeline_payload(self.loop, self.tree, "active:nope", now=4400)


if __name__ == "__main__":
    unittest.main()
