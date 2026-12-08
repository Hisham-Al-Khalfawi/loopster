"""Aggregates tests (S005, PLAN § 9): averages of the running program and of the build, chart series.
Every expected number below is computed by hand from the fixture."""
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
- [x] **S002** {rung:opus-high est:5m tok:2M} Alpha two. Verify: ok.
""")

OLD = tasks("z-old", """## T1 — Old

- [x] **S001** {rung:haiku-low est:1m tok:100k} Old one. Verify: ok.
""")

BETA = tasks("x-beta", """## T1 — Build

- [x] **S001** {rung:haiku-low est:4m tok:500k} Beta one. Verify: ok.
- [x] **S002** {rung:opus-medium est:12m tok:2M} Beta two. Verify: ok.
- [x] **S003** {rung:sonnet-medium est:10m tok:1M} Beta three, no metrics. Verify: ok.

## T2 — Review

- [x] **S004** {rung:opus-high est:14m tok:2M} Beta four. Verify: ok.
- [ ] **S005** {rung:opus-high est:14m tok:2M} Beta five. Verify: ok.
""")

GAMMA = tasks("x-gamma", """## T1 — Later

- [ ] **S001** {rung:sonnet-high est:8m tok:1M} Gamma one. Verify: ok.
""")

NOW = 4000


def r(program, step, outcome, secs, tokens, rung, started, attempt=1):
    return rec(program, step, outcome, secs, tokens, rung, started=started, attempt=attempt)


class AggregatesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="loop-web-agg-")
        lp = self.loop = os.path.join(self.tmp, "loopster")
        a = os.path.join(lp, "archive", "20261101-1000-x-alpha")
        write(os.path.join(a, "TASKS.md"), ALPHA)
        write(os.path.join(a, "metrics.jsonl"), "\n".join(json.dumps(x) for x in [
            r("x-alpha", "S001", "no_progress", 300, 100, "sonnet-medium", 100),
            r("x-alpha", "S001", "done", 400, 200, "sonnet-high", 500, 2),
            r("x-alpha", "S002", "done", 250, 300, "opus-high", 1000),
        ]) + "\n")
        o = os.path.join(lp, "archive", "20261001-1000-z-old")
        write(os.path.join(o, "TASKS.md"), OLD)
        write(os.path.join(o, "metrics.jsonl"), json.dumps(r("z-old", "S001", "done", 10, 5, "haiku-low", 50)) + "\n")
        write(os.path.join(lp, "TASKS.md"), BETA)
        write(os.path.join(lp, "metrics.jsonl"), "\n".join(json.dumps(x) for x in [
            r("x-beta", "S001", "done", 120, 50, "haiku-low", 2000),
            r("x-beta", "S002", "no_progress", 300, 70, "opus-medium", 2200),
            r("x-beta", "S002", "done", 500, 80, "opus-high", 2600, 2),
            r("x-beta", "S004", "done", 400, 90, "opus-high", 3200),
        ]) + "\n")
        write(os.path.join(lp, "queue", "20261102110000-x-gamma.md"), GAMMA)
        self.tree = model.build_tree(self.loop, runner_active=False, now=NOW)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def agg(self, **kw):
        return model.aggregates(self.tree, self.loop, now=NOW, **kw)

    def test_running_program_overall(self):
        run = self.agg()["running"]
        self.assertEqual(run["program"], "active:x-beta")
        o = run["overall"]
        # tracked done steps: S001 120/240, S002 800/720, S004 400/840; S003 has no metrics
        self.assertEqual((o["n"], o["untracked"]), (3, 1))
        self.assertEqual((o["mean_secs"], o["median_secs"]), (440, 400))
        self.assertEqual((o["mean_est_secs"], o["median_est_secs"]), (600, 720))
        self.assertEqual((o["actual_secs"], o["expected_secs"]), (1320, 1800))
        self.assertAlmostEqual(o["ratio"], 1800 / 1320)

    def test_running_program_per_phase_and_rung(self):
        run = self.agg()["running"]
        ph = run["per_phase"]
        self.assertEqual([(p["key"], p["name"]) for p in ph], [("active:x-beta#0", "T1 — Build"),
                                                             ("active:x-beta#1", "T2 — Review")])
        self.assertEqual((ph[0]["n"], ph[0]["untracked"], ph[0]["mean_secs"], ph[0]["median_secs"]), (2, 1, 460, 460))
        self.assertEqual((ph[0]["mean_est_secs"], ph[0]["median_est_secs"]), (480, 480))
        self.assertAlmostEqual(ph[0]["ratio"], 960 / 920)
        self.assertEqual((ph[1]["n"], ph[1]["mean_secs"], ph[1]["mean_est_secs"]), (1, 400, 840))
        self.assertAlmostEqual(ph[1]["ratio"], 2.1)
        rg = {x["rung"]: x for x in run["per_rung"]}
        self.assertEqual(sorted(rg), ["haiku-low", "opus-high"])  # S002 finished on opus-high
        self.assertEqual((rg["haiku-low"]["n"], rg["haiku-low"]["mean_secs"]), (1, 120))
        self.assertEqual((rg["opus-high"]["n"], rg["opus-high"]["mean_secs"], rg["opus-high"]["median_secs"]),
                         (2, 600, 600))
        self.assertEqual(rg["opus-high"]["mean_est_secs"], 780)
        self.assertAlmostEqual(rg["opus-high"]["ratio"], 1560 / 1200)

    def test_running_program_falls_back_to_last_archive(self):
        os.remove(os.path.join(self.loop, "TASKS.md"))
        tree = model.build_tree(self.loop, runner_active=False, now=NOW)
        run = model.aggregates(tree, self.loop, now=NOW)["running"]
        self.assertEqual(run["program"], "a:20261101-1000-x-alpha")
        self.assertEqual((run["overall"]["n"], run["overall"]["mean_secs"]), (2, 475))

    def test_build_averages(self):
        b = self.agg()["build"]
        self.assertEqual(b["programs"], ["a:20261101-1000-x-alpha", "active:x-beta"])  # z-old: other prefix
        o = b["overall"]
        # actual [700, 250, 120, 800, 400], expected [600, 300, 240, 720, 840]
        self.assertEqual((o["n"], o["untracked"], o["mean_secs"], o["median_secs"]), (5, 1, 454, 400))
        self.assertEqual((o["mean_est_secs"], o["median_est_secs"]), (540, 600))
        self.assertAlmostEqual(o["ratio"], 2700 / 2270)
        self.assertEqual([p["key"] for p in b["per_phase"]],
                         ["a:20261101-1000-x-alpha#0", "active:x-beta#0", "active:x-beta#1"])
        rg = {x["rung"]: x["n"] for x in b["per_rung"]}
        self.assertEqual(rg, {"haiku-low": 1, "opus-high": 3, "sonnet-high": 1})

    def test_series_steps_done_and_projection(self):
        s = self.agg(projected_finish=9000)["series"]
        self.assertEqual(s["steps_done"], [[900, 1], [1250, 2], [2120, 3], [3100, 4], [3600, 5]])
        # 6 done in the build (S003 has no end time), 2 left (beta S005, gamma S001)
        self.assertEqual(s["projection"], [[NOW, 6], [9000, 8]])
        # without status.py's figure: expected left 840 + 480 s at build pace 2700/2270 -> 1110 s
        self.assertEqual(self.agg()["series"]["projection"], [[NOW, 6], [NOW + 1110, 8]])

    def test_series_tokens_per_hour(self):
        tph = self.agg()["series"]["tokens_per_hour"]
        self.assertEqual(len(tph), 48)
        self.assertEqual(tph[-1], [3600, 90])
        self.assertEqual(tph[-2], [0, 805])  # every record of the platform, z-old included
        self.assertEqual(tph[0][0], 3600 - 47 * 3600)

    def test_series_pace_mix_and_phase_bars(self):
        s = self.agg()["series"]
        pace = {p["key"]: p["pace"] for p in s["pace_per_program"]}
        self.assertEqual(sorted(pace), ["a:20261101-1000-x-alpha", "active:x-beta"])
        self.assertAlmostEqual(pace["a:20261101-1000-x-alpha"], 900 / 950)
        self.assertAlmostEqual(pace["active:x-beta"], 1800 / 1320)
        mix = {m["rung"]: (m["steps"], m["tokens"]) for m in s["model_mix"]}
        self.assertEqual(mix, {"haiku-low": (1, 50), "opus-high": (3, 540), "sonnet-high": (1, 300)})
        self.assertEqual([(p["name"], p["expected_secs"], p["actual_secs"]) for p in s["phase_expected_actual"]],
                         [("T1 — Build", 960, 920), ("T2 — Review", 840, 400)])

    def test_no_files_written(self):
        before = sorted(os.path.join(d, f) for d, _, fs in os.walk(self.tmp) for f in fs)
        self.agg()
        after = sorted(os.path.join(d, f) for d, _, fs in os.walk(self.tmp) for f in fs)
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
