"""Step report in the terminal (OWNER-UX § 6f.1 CLI; 4.5 S009d): `status.py` Done steps table has a "How it went"
column (verdict and the top reason, cut to fit), `status.py --json` carries each finished step's report, and
`status.py --report <id>` prints the whole report as plain text. The fixture reuses test_step_report's cases (a late
step cut by the usage limit with long self-test runs, a handoff escalated to Fable)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(HERE))
from test_step_report import PROG, RULES, case_handoff_escalation, case_limit_then_tests  # noqa: E402

STATUS = str(KIT / "status.py")
SKILL = KIT.parent / "skills" / "status" / "SKILL.md"


def make_loop(d):
    cases = [case_limit_then_tests(), case_handoff_escalation()]
    loop = Path(d) / "loopster"
    loop.mkdir()
    (loop / "TASKS.md").write_text(
        "<!-- program: %s -->\n# Loop tasks\n\n## T1 — Gates\n\n"
        "- [x] **S003** {rung:opus-xhigh est:21m tok:6.4M} Gates in both runners: x.\n"
        "- [x] **S005** {rung:opus-xhigh est:13m tok:6.4M} Plan parser: y.\n"
        "- [ ] **S006** {rung:opus-medium est:10m tok:2M} Next one: z.\n" % PROG, encoding="utf-8")
    (loop / "metrics.jsonl").write_text("".join(json.dumps(x) + "\n" for c in cases for x in c["records"]))
    (loop / "loopster.log").write_text("\n".join(ln for c in cases for ln in c["log_lines"]) + "\n")
    (loop / "PROGRESS.md").write_text("".join(c["progress_text"] for c in cases), encoding="utf-8")
    (loop / "RULES.md").write_text(RULES, encoding="utf-8")
    return loop


def run(loop, *args):
    env = dict(os.environ, NO_COLOR="1", PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, "-B", STATUS, "--loop", str(loop)] + list(args), capture_output=True,
                          text=True, env=env, timeout=60)


class StatusReport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.loop = make_loop(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_report_prints_verdict_and_reasons(self):
        p = run(self.loop, "--report", "S003")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("S003 · %s — how it went: late ×" % PROG, p.stdout)
        self.assertIn("Why:", p.stdout)
        self.assertIn("cut short by the usage limit", p.stdout)
        self.assertIn("Not counted as work:", p.stdout)
        p = run(self.loop, "--report", "S005")
        self.assertIn("Attempts:", p.stdout)
        self.assertIn("fable-high", p.stdout)

    def test_report_json(self):
        p = run(self.loop, "--report", "S005", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        r = json.loads(p.stdout)
        self.assertEqual(r["step"], "S005")
        self.assertEqual(len(r["attempts"]), 2)

    def test_report_unknown_step(self):
        p = run(self.loop, "--report", "S999")
        self.assertEqual(p.returncode, 1)
        self.assertIn("S999", p.stdout + p.stderr)

    def test_table_column(self):
        p = run(self.loop)
        self.assertEqual(p.returncode, 0, p.stderr)
        head = next(ln for ln in p.stdout.splitlines() if ln.startswith("| Step | Topic"))
        self.assertIn("| How it went |", head)
        row = next(ln for ln in p.stdout.splitlines() if ln.startswith("| S003 |"))
        cell = row.rstrip(" |").split(" | ")[-1]
        self.assertTrue(cell.startswith("late ×"), cell)
        self.assertLessEqual(len(cell), 80)
        self.assertIn("status.py --report <id>", p.stdout)

    def test_json_carries_reports(self):
        p = run(self.loop, "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        d = json.loads(p.stdout)
        rows = {x["id"]: x for x in d["done_steps"]}
        self.assertEqual(rows["S003"]["report"]["verdict"]["kind"], "late")
        self.assertEqual(rows["S003"]["how"]["verdict"], "late")
        self.assertTrue(rows["S005"]["how"]["upgraded"])
        self.assertNotIn("report", rows.get("S006", {}))

    def test_nothing_written(self):
        before = sorted(p.name for p in self.loop.iterdir())
        run(self.loop, "--report", "S003")
        run(self.loop)
        self.assertEqual(sorted(p.name for p in self.loop.iterdir()), before)

    def test_skill_answers_from_the_report(self):
        text = SKILL.read_text(encoding="utf-8")
        for want in ("status.py\" --report", "why was S003 late", "why did S005 retry", "how did S011 go",
                     "How it went"):
            self.assertTrue(want in text, want)


class GuardMarks(unittest.TestCase):
    """FEATURES § 18.3 (4.7 S018): a `guard <trigger>` mark on a Done steps row whose attempts fired, and the
    `looping` problem in the Problems section and the step labels of `--steps`."""

    def test_done_row_mark_and_looping_label(self):
        with tempfile.TemporaryDirectory() as d:
            loop = Path(d) / "loopster"
            loop.mkdir()
            (loop / "TASKS.md").write_text(
                "<!-- program: %s -->\n# Loop tasks\n\n## T1 — Guard\n\n"
                "- [x] **S001** {rung:opus-high est:10m tok:2M} First: x.\n"
                "- [ ] **S002** {rung:opus-high est:10m tok:2M} Second: y.\n" % PROG, encoding="utf-8")
            base = {"program": PROG, "rung": "opus-high", "started": 1796544000, "ended": 1796544600, "secs": 600}
            recs = [dict(base, step="S001", attempt=1, outcome="incomplete", guard_nudges=1, guard_trigger="flip",
                         guard_looping=1),
                    dict(base, step="S001", attempt=2, outcome="done"),
                    dict(base, step="S002", attempt=1, outcome="incomplete", guard_nudges=1, guard_trigger="repeat",
                         guard_looping=1)]
            (loop / "metrics.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs))
            (loop / "loopster.log").write_text("[2026-12-06 08:00:00 UTC] active program: %s\n" % PROG)
            (loop / "PROGRESS.md").write_text("# Loop progress log\n", encoding="utf-8")
            p = run(loop, "--json")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual([x.get("guard") for x in json.loads(p.stdout)["done_steps"]], ["flip"])
            p = run(loop)
            row = next(ln for ln in p.stdout.splitlines() if ln.startswith("| S001 |"))
            self.assertIn("done guard flip", row)
            self.assertIn("S002 looping", p.stdout)
            p = run(loop, "--steps")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("looping", next(ln for ln in p.stdout.splitlines() if "S002" in ln))


if __name__ == "__main__":
    unittest.main()
