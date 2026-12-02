"""Chart series tests (S005, CHARTS § 3 and § 3.1): the new `aggregates.series` keys next to the five 3.6 keys.
Fixture = test_aggregates' (build x-alpha archived, x-beta active, x-gamma queued; z-old outside the build).
Every expected number below is computed by hand from it.

Done steps with metrics in `ended` order (est secs, actual secs = Σ rows, tokens = Σ rows, est tokens, final rung):
alpha S001 600/700 @900, 300 tok, 1M, sonnet-high; alpha S002 300/250 @1250, 300 tok, 2M, opus-high;
beta S001 240/120 @2120, 50 tok, 500k, haiku-low; beta S002 720/800 @3100, 150 tok, 2M, opus-high;
beta S004 840/400 @3600, 90 tok, 2M, opus-high. beta S003 is done without metrics."""
import os
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import model  # noqa: E402
import test_aggregates as TA  # noqa: E402  (module import: its TestCase is not collected twice)

DAY = 86400


class ChartSeriesTest(unittest.TestCase):
    setUp = TA.AggregatesTest.setUp
    tearDown = TA.AggregatesTest.tearDown
    agg = TA.AggregatesTest.agg

    def series(self, **kw):
        return self.agg(**kw)["series"]

    def test_five_36_keys_kept(self):
        s = self.series()
        for k in ("steps_done", "projection", "tokens_per_hour", "pace_per_program", "model_mix", "phase_expected_actual"):
            self.assertIn(k, s)
        self.assertEqual(sorted(s["model_mix"][0]), ["rung", "steps", "tokens"])

    def test_phase_completion_active_first(self):
        rows = self.series()["phase_completion"]
        self.assertEqual([(r["key"], r["state"], r["done"], r["left"], r["deferred"]) for r in rows], [
            ("active:x-beta", "active", 4, 1, 0),
            ("a:20261101-1000-x-alpha", "done", 2, 0, 0),
            ("q:20261102110000-x-gamma", "queued", 0, 1, 0)])
        self.assertEqual(rows[0]["slug"], "x-beta")

    def test_pace_rolling(self):
        s = self.series()["pace_rolling"]
        self.assertEqual([p[0] for p in s], [2120, 3100, 3600])  # first point after 3 timed steps
        for (_, got), want in zip(s, [1140 / 1070, 1860 / 1870, 2700 / 2270]):
            self.assertAlmostEqual(got, want)
        steps = [x for p in model.build_programs(self.tree) for x in model._steps_of(p)]
        w3 = model.pace_rolling(steps, window=3)
        self.assertAlmostEqual(w3[-1][1], 1800 / 1320)  # window drops the two alpha steps

    def test_mix_hourly_sums_to_tokens_per_hour(self):
        s = self.series()
        m = s["mix_hourly"]
        self.assertEqual(m["hours"], [h for h, _ in s["tokens_per_hour"]])
        self.assertEqual(sorted(m["rungs"]), ["haiku-low", "opus-high", "opus-medium", "sonnet-high", "sonnet-medium"])
        last2 = {k: v[-2:] for k, v in m["rungs"].items()}
        self.assertEqual(last2, {"haiku-low": [55, 0], "opus-high": [380, 90], "opus-medium": [70, 0],
                                 "sonnet-high": [200, 0], "sonnet-medium": [100, 0]})
        for i, (_, tok) in enumerate(s["tokens_per_hour"]):
            self.assertEqual(sum(v[i] for v in m["rungs"].values()), tok)

    def test_cost_by_rung_per_attempt(self):
        rows = self.series()["cost_by_rung"]
        self.assertEqual([(r["rung"], r["cost"], r["steps"]) for r in rows], [
            ("haiku-low", 1.0, 1), ("opus-high", 3.0, 3), ("opus-medium", 1.0, 0),
            ("sonnet-high", 1.0, 1), ("sonnet-medium", 1.0, 0)])  # z-old (outside the build) excluded

    def test_step_scatter(self):
        rows = self.series()["step_scatter"]
        self.assertEqual([(r["id"], r["rung"], r["est_secs"], r["secs"], r["tokens"]) for r in rows], [
            ("S001", "sonnet-high", 600, 700, 300), ("S002", "opus-high", 300, 250, 300),
            ("S001", "haiku-low", 240, 120, 50), ("S002", "opus-high", 720, 800, 150),
            ("S004", "opus-high", 840, 400, 90)])
        self.assertEqual(rows[0]["key"], "a:20261101-1000-x-alpha/S001")

    def test_duration_hist_fixed_edges(self):
        h = self.series()["duration_hist"]
        self.assertEqual(h["edges"], [0, 2, 4, 6, 8, 10, 12, 15, 20, 25, 30, 40, 50, 60, None])

        def bins(*idx):
            c = [0] * 14
            for i in idx:
                c[i] += 1
            return c
        # 700 s -> [10,12); 250 -> [4,6); 120 -> [2,4) (left edge inclusive); 800 -> [12,15); 400 -> [6,8)
        self.assertEqual(h["rungs"], {"sonnet-high": bins(5), "opus-high": bins(2, 6, 3), "haiku-low": bins(1)})
        self.assertEqual(model.duration_hist([{"state": "done", "tracked": True, "secs": 7200, "final_rung": "x",
                                               "rung": "x"}])["rungs"]["x"], bins(13))  # 120 min -> [60, ∞)

    def test_tokens_cumulative(self):
        self.assertEqual(self.series()["tokens_cumulative"], [
            [900, 300, 1000000], [1250, 600, 3000000], [2120, 650, 3500000],
            [3100, 800, 5500000], [3600, 890, 7500000]])

    def test_activity_utc_buckets(self):
        self.assertEqual(self.series()["activity"], [[0, 0, 4], [0, 1, 1]])
        now = 40 * DAY + 5
        steps = [{"state": "done", "ended": e} for e in
                 (12 * DAY + 3600 * 23, 13 * DAY, 13 * DAY + 59, 13 * DAY + 7300, 39 * DAY + 10)]
        # 28 days back from now's day (day 40): days 13..40; day 12 is dropped
        self.assertEqual(model.activity(steps, now), [[13 * DAY, 0, 2], [13 * DAY, 2, 1], [39 * DAY, 0, 1]])

    def test_quality_and_trial_bars(self):
        self.assertIsNone(self.series()["quality_bars"])
        self.assertIsNone(self.series()["trial_bars"])
        st = {"quality": {"rows": [
            {"rung": "opus-high", "done": 4, "retry_rate": 25.0, "critical_per_10": 2.5, "important_per_10": 0.0},
            {"rung": "sonnet-medium", "done": 2, "retry_rate": 0.0, "critical_per_10": 0.0, "important_per_10": 5.0}]},
              "trial": {"rows": [
            {"arm": "shifted", "done": 3, "retry_rate": 33.3, "defects_per_10": 3.3, "median_tokens": 900, "median_cost": 1.5},
            {"arm": "control", "done": 2, "retry_rate": 0.0, "defects_per_10": 0.0, "median_tokens": 700, "median_cost": 1.0}]}}
        s = self.series(status=st)
        self.assertEqual(s["quality_bars"], {"rungs": ["opus-high", "sonnet-medium"], "done": [4, 2],
                                             "retry_rate": [25.0, 0.0], "critical_per_10": [2.5, 0.0],
                                             "important_per_10": [0.0, 5.0]})
        self.assertEqual(s["trial_bars"], {"arms": ["shifted", "control"], "done": [3, 2], "retry_rate": [33.3, 0.0],
                                           "defects_per_10": [3.3, 0.0], "median_tokens": [900, 700],
                                           "median_cost": [1.5, 1.0]})
        self.assertIsNone(self.series(status={"trial": {"rows": []}})["trial_bars"])


if __name__ == "__main__":
    unittest.main()
