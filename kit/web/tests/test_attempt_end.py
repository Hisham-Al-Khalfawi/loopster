"""Why an attempt ended (OWNER-UX § 6f.1, 4.5 S009b): `loop_metrics.py record` writes `end` into every attempt record
(ticked, handoff, incomplete, failed, no-progress, limit, fable-limit, env-fault, safety-cap, owner-kill,
merge-conflict, …) and keeps the runner's escalation target `escalate_to`; both runners pass the PROGRESS entry's
status and the target; the worker contract asks for `Why:`, `Delays:` and `Issues:` lines."""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT))
import loop_metrics  # noqa: E402


def record(loop_dir, *pairs):
    subprocess.run([sys.executable, "-B", str(KIT / "loop_metrics.py"), "record", str(loop_dir), "-"] + list(pairs),
                   check=True, capture_output=True)
    lines = (Path(loop_dir) / "metrics.jsonl").read_text(encoding="utf-8").splitlines()
    return json.loads(lines[-1])


class EndOf(unittest.TestCase):
    def test_vocabulary(self):
        e = loop_metrics.end_of
        self.assertEqual(e("done"), "ticked")
        self.assertEqual(e("done_orphan"), "ticked")
        self.assertEqual(e("handoff"), "handoff")
        self.assertEqual(e("handoff", "INCOMPLETE"), "incomplete")
        self.assertEqual(e("handoff", "FAILED"), "failed")
        self.assertEqual(e("handoff", "STUCK"), "stuck")
        self.assertEqual(e("handoff", "DONE"), "handoff")   # an entry that does not explain the handoff
        self.assertEqual(e("no_progress", "FAILED"), "no-progress")   # the status refines only a handoff
        self.assertEqual(e("limit"), "limit")
        self.assertEqual(e("limit_fable"), "fable-limit")
        self.assertEqual(e("env_fault"), "env-fault")
        self.assertEqual(e("killed"), "safety-cap")
        self.assertEqual(e("owner_kill"), "owner-kill")
        self.assertEqual(e("merge_conflict"), "merge-conflict")
        self.assertEqual(e("verify_failed"), "verify-failed")
        self.assertEqual(e("something_new"), "something-new")


class Record(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_handoff_with_failed_entry_and_escalation(self):
        r = record(self.d, "program=p", "step=S001", "outcome=handoff", "entry_status=FAILED",
                   "escalate_to=opus-xhigh", "rung=opus-high")
        self.assertEqual(r["end"], "failed")
        self.assertEqual(r["escalate_to"], "opus-xhigh")
        self.assertNotIn("entry_status", r)   # a hint for `end`, not a field of the record

    def test_no_escalation_leaves_no_field(self):
        r = record(self.d, "program=p", "step=S001", "outcome=killed", "escalate_to=", "entry_status=")
        self.assertEqual(r["end"], "safety-cap")
        self.assertNotIn("escalate_to", r)
        self.assertNotIn("entry_status", r)

    def test_given_end_wins_and_verify_records_have_none(self):
        self.assertEqual(record(self.d, "outcome=limit", "end=custom")["end"], "custom")
        self.assertNotIn("end", record(self.d, "kind=verify", "step=S001", "result=pass"))


class RunnerContract(unittest.TestCase):
    """Both runners pass the PROGRESS status and the escalation target to the counted-attempt records."""

    def test_bash_runner(self):
        t = (KIT / "run_loop.sh").read_text(encoding="utf-8")
        self.assertIn('record_attempt "handoff" "entry_status=$ent_st" "escalate_to=$esc_to"', t)
        self.assertIn('"entry_status=$status" "escalate_to=$esc_to"', t)   # parallel workers
        self.assertEqual(t.count('esc_to="$(policy_up "$RUNG")"'), 2)
        # the record is written after the stuck check, so a stuck step never claims an escalation
        i = t.index('why="$(stuck_reason counted "$next_step" "$PLANNED_RUNG" "$cnt" "$noprog" "$waits" "$stuck_mark")"')
        self.assertLess(i, t.index('record_attempt "handoff" "entry_status=$ent_st"'))

    def test_powershell_runner(self):
        t = (KIT / "win" / "run_loop.ps1").read_text(encoding="utf-8")
        self.assertIn('''record_attempt 'handoff' (@("entry_status=$entSt") + $ex)''', t)
        self.assertIn('@("entry_status=$status", "escalate_to=$escTo")', t)
        self.assertEqual(len(re.findall(r"if \(\$up -ne \$script:RUNG\) \{ \$escTo = \$up \}", t)), 2)


class WorkerContract(unittest.TestCase):
    def test_prompt_and_progress_template(self):
        p = (KIT / "PROMPT.md").read_text(encoding="utf-8")
        self.assertIn("- Delays: <what took the time, in minutes>", p)
        self.assertIn("- Why: <why this attempt ends without finishing>", p)
        self.assertIn("- Issues:", p)
        t = (KIT / "PROGRESS.template.md").read_text(encoding="utf-8")
        for k in ("- Why:", "- Delays:", "- Issues:"):
            self.assertIn(k, t)


if __name__ == "__main__":
    unittest.main()
