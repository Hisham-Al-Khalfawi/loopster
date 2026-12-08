"""Progress series tests (S003, CHARTS § 4): cumulative series per level, expected-pace line, projection and
the p25-p75 band. Fixture: two programs (x-alpha archived, x-beta active), three topics. Every expected number
below is computed by hand from the fixture.

Timed done steps (est secs, actual secs, ended):  alpha S001 600/300 @1300, alpha S002 300/600 @2000,
beta S002 600/400 @3400, beta S004 600/600 @4100. beta S001 is done without metrics (baseline), beta S003 is
deferred, beta S005 runs (started 4200, now 4400), beta S006 is pending.
Build pace = (600+300+600+600) / (300+600+400+600) = 2100/1900. Per-step paces 2.0, 0.5, 1.5, 1.0:
p25 = 0.875, p75 = 1.625 (quantiles n=4, inclusive)."""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import model  # noqa: E402
from test_model import rec, tasks, write  # noqa: E402

ALPHA = tasks("x-alpha", """## T1 — First

- [x] **S001** {rung:sonnet-medium est:10m tok:1M} Alpha one. Verify: ok.
- [x] **S002** {rung:opus-high est:5m tok:1M} Alpha two. Verify: ok.
""")

BETA = tasks("x-beta", """## T1 — Build

- [x] **S001** {rung:haiku-low est:4m tok:500k} Beta one, no metrics. Verify: ok.
- [x] **S002** {rung:opus-medium est:10m tok:1M} Beta two. Verify: ok.
- [~] **S003** {rung:opus-medium est:2m tok:1M} Beta three, deferred. Verify: ok.

## T2 — Review

- [x] **S004** {rung:opus-high est:10m tok:1M} Beta four. Verify: ok.
- [ ] **S005** {rung:opus-high est:10m tok:1M} Beta five, running. Verify: ok.
- [ ] **S006** {rung:sonnet-medium est:5m tok:1M} Beta six. Verify: ok.
""")

GAMMA = tasks("x-gamma", """## T1 — Later

- [ ] **S001** {rung:sonnet-high est:8m tok:1M} Gamma one. Verify: ok.
""")

NOW = 4400
P = 2100 / 1900


def pct(n, d):
    return 100.0 * n / d


class SeriesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="loop-web-series-")
        lp = self.loop = os.path.join(self.tmp, "loopster")
        a = os.path.join(lp, "archive", "20261101-1000-x-alpha")
        write(os.path.join(a, "TASKS.md"), ALPHA)
        write(os.path.join(a, "metrics.jsonl"), "\n".join(json.dumps(x) for x in [
            rec("x-alpha", "S001", "done", 300, 100, "sonnet-medium", started=1000),
            rec("x-alpha", "S002", "done", 600, 100, "opus-high", started=1400),
        ]) + "\n")
        write(os.path.join(lp, "TASKS.md"), BETA)
        write(os.path.join(lp, "metrics.jsonl"), "\n".join(json.dumps(x) for x in [
            rec("x-beta", "S002", "done", 400, 100, "opus-medium", started=3000),
            rec("x-beta", "S004", "done", 600, 100, "opus-high", started=3500),
        ]) + "\n")
        write(os.path.join(lp, ".state", "current"),
              "program=x-beta\nstep=S005\nrung=opus-high\nattempt=1\nstarted=4200\n")
        self.tree = model.build_tree(self.loop, runner_active=True, now=NOW)
        self.cur = model.current_attempt(self.loop, self.tree)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def pay(self, level, key=None, unit="steps"):
        return model.series_payload(self.tree, level, key=key, unit=unit, now=NOW, current=self.cur)

    def by_key(self, payload):
        return {s["key"]: s for s in payload["series"]}

    def assertPoints(self, got, want):
        self.assertEqual(len(got), len(want), got)
        for g, w in zip(got, want):
            self.assertEqual(g[0], w[0])
            self.assertAlmostEqual(g[1], w[1], places=6)
            if len(w) > 2:
                self.assertEqual(g[2], w[2])

    def test_current_attempt(self):
        self.assertEqual(self.cur, {"key": "active:x-beta/S005", "started": 4200})

    def test_phase_level_steps(self):
        p = self.pay("phase")
        self.assertEqual(p["level"], "phase")
        self.assertEqual(p["totals_as_of"], NOW)
        self.assertIn("written so far", p["note"])
        s = self.by_key(p)
        al, be = s["a:20261101-1000-x-alpha"], s["active:x-beta"]
        self.assertEqual((al["total"], al["done"], al["deferred"], al["untimed_done"], al["baseline"]), (2, 2, 0, 0, 0))
        self.assertPoints(al["points"], [[1300, 50.0, 0], [2000, 100.0, 1]])
        self.assertIsNone(al["projection"])
        self.assertEqual((be["total"], be["done"], be["deferred"], be["untimed_done"], be["baseline"]), (6, 3, 1, 1, pct(1, 6)))
        self.assertPoints(be["points"], [[3400, pct(2, 6), 0], [4100, pct(3, 6), 1]])
        # the active program's last point = status.py steps_done / steps_total
        f = self.tree["programs"][1]["figures"]
        self.assertAlmostEqual(be["points"][-1][1], 100.0 * f["steps_done"] / f["steps_total"])

    def test_phase_level_projection_and_band(self):
        be = self.by_key(self.pay("phase"))["active:x-beta"]
        pr = be["projection"]
        # beta has 2 timed steps (< 3): the build's pace. Left: S006 300 s, plus the running S005 (est 600,
        # started 4200) as status.py remaining: max(4200 + 600/P, now) - now.
        rest = 300 / P + (4200 + 600 / P - NOW)
        self.assertAlmostEqual(pr["pace"], P)
        self.assertEqual(pr["from"][0], NOW)
        self.assertAlmostEqual(pr["from"][1], pct(3, 6))
        self.assertEqual(pr["to"][0], NOW + int(round(rest)))
        self.assertEqual(pr["to"][0], 5014)
        self.assertAlmostEqual(pr["to"][1], pct(5, 6))  # deferred S003 never runs
        b = pr["band"]
        self.assertAlmostEqual(b["p25"], 0.875)
        self.assertAlmostEqual(b["p75"], 1.625)
        early = 300 / 1.625 + (4200 + 600 / 1.625 - NOW)
        late = 300 / 0.875 + (4200 + 600 / 0.875 - NOW)
        self.assertEqual(b["early"], NOW + int(round(early)))
        self.assertEqual(b["late"], NOW + int(round(late)))
        self.assertEqual((b["early"], b["late"]), (4754, 5229))

    def test_phase_level_time_and_count(self):
        be = self.by_key(self.pay("phase", unit="time"))["active:x-beta"]
        tot = 240 + 600 + 120 + 600 + 600 + 300
        self.assertPoints(be["points"], [[3400, pct(240 + 600, tot), 0], [4100, pct(240 + 1200, tot), 1]])
        self.assertAlmostEqual(be["projection"]["to"][1], pct(240 + 1200 + 900, tot))
        be = self.by_key(self.pay("phase", unit="count"))["active:x-beta"]
        self.assertPoints(be["points"], [[3400, 2, 0], [4100, 3, 1]])
        self.assertEqual(be["projection"]["to"][1], 5)

    def test_expected_pace_line(self):
        be = self.by_key(self.pay("phase"))["active:x-beta"]
        # from S002's start (3000; S001 before it has no start: baseline 1), each step its est end to end,
        # the deferred S003 left out
        self.assertPoints(be["expected"], [[3000, pct(1, 6)], [3600, pct(2, 6)], [4200, pct(3, 6)],
                                           [4800, pct(4, 6)], [5100, pct(5, 6)]])
        al = self.by_key(self.pay("phase", unit="count"))["a:20261101-1000-x-alpha"]
        self.assertPoints(al["expected"], [[1000, 0], [1600, 1], [1900, 2]])

    def test_topic_level(self):
        p = self.pay("topic", key="active:x-beta")
        t1, t2 = p["series"]
        self.assertEqual((t1["key"], t1["name"], t1["kind"]), ("active:x-beta#0", "T1 — Build", "topic"))
        self.assertEqual((t1["total"], t1["done"], t1["deferred"], t1["baseline"]), (3, 2, 1, pct(1, 3)))
        self.assertPoints(t1["points"], [[3400, pct(2, 3), 0]])
        self.assertIsNone(t1["projection"])
        self.assertPoints(t2["points"], [[4100, pct(1, 3), 0]])
        pr = t2["projection"]
        self.assertEqual(pr["from"][0], NOW)
        self.assertEqual(pr["to"][0], 5014)
        self.assertAlmostEqual(pr["to"][1], 100.0)
        with self.assertRaises(KeyError):
            self.pay("topic", key="active:nope")

    def test_step_level(self):
        p = self.pay("step", key="active:x-beta")
        (s,) = p["series"]
        self.assertEqual([x[0] for x in p["steps"]], ["S002", "S004"])
        self.assertEqual(p["steps"][0][3:], [400, 600, 1])
        self.assertEqual(p["steps"][1][2], "opus-high")
        self.assertPoints(s["points"], [[3400, pct(2, 6), 0], [4100, pct(3, 6), 1]])
        p = self.pay("step", key="build", unit="count")
        (s,) = p["series"]
        self.assertEqual((s["total"], s["baseline"]), (8, 1))  # count unit: baseline = 1 step
        self.assertPoints(s["points"], [[1300, 2, 0], [2000, 3, 1], [3400, 4, 2], [4100, 5, 3]])
        self.assertEqual([x[0] for x in p["steps"]], ["S001", "S002", "S002", "S004"])

    def test_project_level(self):
        s = model.project_series(self.tree, "acme-shop", "Acme Shop", unit="steps", now=NOW, current=self.cur)
        self.assertEqual((s["key"], s["name"], s["kind"], s["total"], s["done"], s["baseline"]),
                         ("acme-shop", "Acme Shop", "project", 8, 5, 12.5))
        self.assertPoints(s["points"], [[1300, 25.0, 0], [2000, 37.5, 1], [3400, 50.0, 2], [4100, 62.5, 3]])
        pr = s["projection"]
        # status.py build: (Σ est left - the running step's elapsed 200 s, floor 0 per step) / build pace (S007)
        self.assertEqual(pr["to"][0], NOW + int(round(700 / P)))
        self.assertAlmostEqual(pr["to"][1], 87.5)
        self.assertEqual((pr["band"]["early"], pr["band"]["late"]),
                         (NOW + int(round(700 / 1.625)), NOW + int(round(700 / 0.875))))
        # the step level of the build projects the same way, and both equal status.py build.projected_finish
        b = self.pay("step", key="build")["series"][0]["projection"]
        self.assertEqual(b["to"][0], pr["to"][0])
        st = model.S.collect(self.loop, now=NOW, runner_active=True)
        self.assertEqual(pr["to"][0], st["build"]["projected_finish"])

    def test_queued_next_starts_at_active_finish(self):
        write(os.path.join(self.loop, "queue", "20261102110000-x-gamma.md"), GAMMA)
        write(os.path.join(self.loop, "queue", "20261102120000-x-delta.md"), GAMMA.replace("x-gamma", "x-delta"))
        tree = model.build_tree(self.loop, runner_active=True, now=NOW)
        p = model.series_payload(tree, "phase", now=NOW, current=self.cur)
        s = self.by_key(p)
        ga = s["q:20261102110000-x-gamma"]["projection"]
        self.assertEqual(ga["from"], [5014, 0.0])
        self.assertEqual(ga["to"][0], 5014 + int(round(480 / P)))
        self.assertNotIn("q:20261102120000-x-delta", s)  # not next: no projection, no points -> flat
        self.assertIn("q:20261102120000-x-delta", [f["key"] for f in p["flat"]])

    def test_bad_args(self):
        with self.assertRaises(ValueError):
            self.pay("phase", unit="weeks")
        with self.assertRaises(ValueError):
            self.pay("project")
        with self.assertRaises(KeyError):
            self.pay("step", key="q:none")


if __name__ == "__main__":
    unittest.main()
