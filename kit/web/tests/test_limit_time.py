"""Failed launches during a usage-limit wait are not time on the step.

S003 of loop-kit-4-1-features showed 39 min against 21 expected: 6 min of real work cut off by the weekly
limit, then 111 launches of 2-5 s each that failed at once while the runner waited (0 tokens, 344 s in all),
counted as step time. Only records with tokens are work."""
import os
import sys
import unittest

KIT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path.insert(0, KIT)
import status  # noqa: E402
import dashboard  # noqa: E402


def rec(outcome, secs, tokens, **kw):
    r = {"program": "p", "step": "S003", "rung": "opus-xhigh", "attempt": 1, "outcome": outcome, "secs": secs,
         "est_secs": 1260, "est_tokens": 6400000}
    if tokens is not None:
        r["tokens_total"] = tokens
    r.update(kw)
    return r


RECS = ([rec("limit", 377, 3165011)]                        # real work cut off by the limit: counts
        + [rec("limit", s, 0) for s in (2, 4, 5, 3)]        # failed launches during the wait: do not
        + [rec("env_fault", 6, 0), rec("limit_fable", 1, None)]
        + [rec("done", 600, 2000000)])


class WorkSecs(unittest.TestCase):
    def test_rule(self):
        self.assertEqual(status.work_secs(rec("limit", 4, 0)), 0)
        self.assertEqual(status.work_secs(rec("limit", 4, None)), 0)
        self.assertEqual(status.work_secs(rec("env_fault", 9, 0)), 0)
        self.assertEqual(status.work_secs(rec("limit", 377, 3165011)), 377)
        self.assertEqual(status.work_secs(rec("done", 600, 0)), 600)  # a real attempt counts even without tokens
        self.assertEqual(status.work_secs(rec("continue", 120, 5)), 120)

    def test_step_time_skips_failed_launches(self):
        steps = [{"id": "S003", "tag": {"rung": "opus-xhigh"}}]
        status.annotate("/nonexistent", steps, RECS, {}, "opus-medium")
        self.assertEqual(steps[0]["secs"], 977)
        self.assertEqual(steps[0]["attempts"], 1)

    def test_dashboard_uses_the_same_rule(self):
        for r in RECS:
            self.assertEqual(dashboard.work_secs(r), status.work_secs(r), r)


if __name__ == "__main__":
    unittest.main()
