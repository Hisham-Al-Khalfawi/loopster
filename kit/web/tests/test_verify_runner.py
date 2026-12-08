"""Runner verification as the readers see it (S030, FEATURES § 2.5, § 11.2 rule 1): `kind` records are not
attempts; verify_failed is a retry; the verify result per attempt shows in status.py, the terminal dashboard and
the web tree; the LOOPSTER_VERIFY* keys are in the controls catalogue."""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, KIT)
import controls  # noqa: E402
import dashboard  # noqa: E402
import metrics as lm  # noqa: E402
import model  # noqa: E402
import status  # noqa: E402

TASKS = """<!-- program: vfy -->
# Loop tasks — vfy

## Context loading

- none

## T1 — Work

- [x] **S001** {rung:sonnet-medium est:5m tok:1M} One. Verify: `true`
- [x] **S002** {rung:sonnet-medium est:5m tok:1M} Two. Verify: the docs say so
- [x] **S003** {rung:sonnet-medium est:5m tok:1M} Three. Verify: `true`
- [x] **S004** {rung:sonnet-medium est:5m tok:1M} Four. Verify: `true`
- [ ] **S005** {rung:sonnet-medium est:5m tok:1M} Five. Verify: `true`
"""


def rec(step, outcome, started, verify=None, **kw):
    r = {"program": "vfy", "step": step, "outcome": outcome, "secs": 60, "tokens_total": 1000,
         "rung": "sonnet-medium", "base_rung": "sonnet-medium", "cost_usd": 0.5, "started": started,
         "ended": started + 60, "attempt": 1, "session_id": "s%d" % started}
    if verify:
        r.update(verify=verify, verify_secs=2, verify_checks=1)
    r.update(kw)
    return r


RECS = [
    rec("S001", "verify_failed", 100, "fail"),
    rec("S001", "done", 200, "pass", attempt=2),
    {"kind": "verify", "program": "vfy", "step": "S002", "rung": "sonnet-medium", "tokens_total": 9000,
     "cost_usd": 0.1, "secs": 20, "result": "error", "ended": 400},
    rec("S002", "done", 300, "error"),
    rec("S003", "done", 500, "unchecked"),
    rec("S004", "done", 600),  # LOOPSTER_VERIFY off / skipped: no mark
]


class VerifyReadersTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="loop-verify-readers-")
        self.loop = os.path.join(self.tmp, "loopster")
        os.makedirs(os.path.join(self.loop, ".state"))
        with open(os.path.join(self.loop, "TASKS.md"), "w", encoding="utf-8") as f:
            f.write(TASKS)
        self.metrics = os.path.join(self.loop, "metrics.jsonl")
        with open(self.metrics, "w", encoding="utf-8") as f:
            f.write("\n".join(json.dumps(r) for r in RECS) + "\n")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_load_records_skips_kind_records_unless_asked(self):
        self.assertEqual(len(lm.load_records([self.metrics])), 5)
        allr = lm.load_records([self.metrics], kinds=True)
        self.assertEqual(len(allr), 6)
        self.assertEqual([r.get("kind") for r in allr if r.get("kind")], ["verify"])

    def test_verify_marks_and_retry_outcome(self):
        self.assertIn("verify_failed", lm.RETRY_OUTCOMES)
        self.assertEqual(lm.verify_marks(RECS[:2]), "✗✓")
        self.assertEqual(lm.verify_marks([RECS[3], RECS[4], RECS[5]]), "!?")
        self.assertEqual(dashboard.verify_marks(RECS), lm.verify_marks(RECS))

    def test_cmd_record_writes_a_kind_record_as_given(self):
        os.remove(self.metrics)
        rc = lm.cmd_record(self.loop, "-", ["kind=verify", "program=vfy", "step=S009", "rung=sonnet-medium",
                                            "tokens_total=1234", "cost_usd=0.02", "secs=7", "result=pass"])
        self.assertEqual(rc, 0)
        with open(self.metrics, encoding="utf-8") as f:
            r = json.loads(f.read().strip())
        self.assertEqual((r["kind"], r["step"], r["tokens_total"], r["cost_usd"], r["secs"], r["result"]),
                         ("verify", "S009", 1234, 0.02, 7.0, "pass"))
        self.assertNotIn("outcome", r)
        self.assertEqual(lm.load_records([self.metrics]), [])

    def test_status_done_steps_show_marks_and_count_the_reopen_as_a_retry(self):
        d = status.collect(self.loop, runner_active=False, now=1000)
        marks = {x["id"]: x["verify"] for x in d["done_steps"]}
        self.assertEqual(marks, {"S001": "✗✓", "S002": "!", "S003": "?", "S004": ""})
        out = []
        status.render_done_steps(out, d, True)
        text = "\n".join(out)
        self.assertRegex(text, r"\| *S001 .*\| done ✗✓ *\|")
        self.assertRegex(text, r"\| *S004 .*\| done *\|")

    def test_web_tree_step_rows_carry_the_marks(self):
        t = model.build_tree(self.loop, runner_active=False, now=1000)
        steps = {s["id"]: s for ph in t["programs"][0]["phases"] for s in ph["steps"]}
        self.assertEqual([steps[i]["verify"] for i in ("S001", "S002", "S003", "S004", "S005")],
                         ["✗✓", "!", "?", "", ""])
        self.assertEqual(steps["S001"]["attempts"], 2)

    def test_catalogue_has_the_verify_keys_with_off_default(self):
        c = controls.CATALOGUE
        for k in ("LOOPSTER_VERIFY", "LOOPSTER_VERIFY_RUNG", "LOOPSTER_VERIFY_TIMEOUT", "LOOPSTER_VERIFY_SKIP_RE"):
            self.assertIn(k, c)
        self.assertEqual(c["LOOPSTER_VERIFY"]["default"], "off")
        self.assertEqual(tuple(c["LOOPSTER_VERIFY"]["choices"]), ("off", "commands", "full"))


if __name__ == "__main__":
    unittest.main()
