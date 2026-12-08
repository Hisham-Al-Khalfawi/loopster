"""Answering stage gates through kit/controls.py (OWNER-UX § 6.7, 4.7 S003): the `gate-answer` request action,
`controls.py gate list|show|answer`, the permission `request.gate-answer`, `defer` of a gate refused, `undo-step`
of a gate, and the problems kind `gate`. Fixture platforms in temporary directories (test_requests.py's
installed platform with a gate program written over its steps file); no real platform is touched."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

if os.name == "nt":  # kit/install.sh fixtures: POSIX only
    raise unittest.SkipTest("POSIX only")

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(KIT / "engine"))
import controls  # noqa: E402
import gates  # noqa: E402
import permissions  # noqa: E402
import problems  # noqa: E402
from test_requests import installed_platform, git  # noqa: E402

GATE_STEPS = """<!-- program: demo -->
# Loop tasks — demo

## Context loading

- `cat loopster/RULES.md`.

## T1 — Setup

- [x] **S001** {rung:opus-medium est:5m tok:1M} Set up. Verify: true

## T2 — Storage

- [ ] **S020** {gate} Stage gate for T2 — Storage.
  - Q1: Which database? | options: SQLite (recommended) / PostgreSQL / Keep files | affects: S021, S022
  - Q2: Keep the old export format? | options: Yes (recommended) / No | affects: S024
- [ ] **S021** {rung:opus-medium est:5m tok:1M after:S001} Store. Verify: true
  - Note from S001: an earlier note.
- [ ] **S022** {rung:opus-medium est:5m tok:1M after:S021} Migrate. Verify: true
- [ ] **S023** {rung:opus-medium est:5m tok:1M after:S001} Independent work. Verify: true
- [ ] **S024** {rung:opus-medium est:5m tok:1M after:S001} Export. Verify: true
"""


class GateFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="loopgate."))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "plat"
        shutil.copytree(installed_platform(), self.repo, symlinks=True)
        self.loop = self.repo / "loopster"
        self.tasks = self.loop / "TASKS.md"
        self.tasks.write_text(GATE_STEPS, encoding="utf-8")
        git(self.repo, "add", "loopster/TASKS.md")
        git(self.repo, "commit", "-qm", "gate program")
        self.state = self.loop / ".state"

    def open_gate(self, strategy="wait-then-default"):
        how, st = gates.reach(self.tasks.read_text(encoding="utf-8"), "S020", strategy, 43200, str(self.state))
        self.assertEqual(how, "open")
        return st

    def ctl(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = controls.main(["--loop-dir", str(self.loop), *argv])
        return code, out.getvalue(), err.getvalue()

    def text(self):
        return self.tasks.read_text(encoding="utf-8")


class GateAnswerRequestTests(GateFixture):
    def test_answer_open_gate_applies_notes_and_commits(self):
        self.open_gate()
        controls.make_request(self.loop, "gate-answer", {"step": "S020", "answers": {"Q1": "2", "Q2": "yes"}})
        res = controls.apply_requests(self.loop)
        self.assertEqual(res["applied"], 1, res)
        t = self.text()
        self.assertIn("- [x] **S020**", t)
        self.assertIn("  - Note from owner (gate S020): Which database? = PostgreSQL", t)
        self.assertIn("  - Note from owner (gate S020): Keep the old export format? = Yes", t)
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s"), "chore(loopster): gate S020 answered")
        self.assertEqual(git(self.repo, "status", "--short"), "")
        self.assertIn("gate answered: S020", (self.loop / "loopster.log").read_text(encoding="utf-8"))

    def test_partial_answer_records_only(self):
        self.open_gate()
        controls.make_request(self.loop, "gate-answer", {"step": "S020", "answers": {"Q1": "SQLite"}})
        res = controls.apply_requests(self.loop)
        self.assertEqual(res["applied"], 1)
        self.assertIn("- [ ] **S020**", self.text())
        st = json.loads((self.state / "gates" / "S020.json").read_text(encoding="utf-8"))
        self.assertEqual(st["answers"]["Q1"]["value"], "SQLite")
        self.assertEqual(st["status"], "open")

    def test_pending_before_the_gate_opens(self):
        controls.make_request(self.loop, "gate-answer", {"step": "S020", "answers": {"Q1": "1", "Q2": "2"}})
        controls.apply_requests(self.loop)
        st = json.loads((self.state / "gates" / "S020.json").read_text(encoding="utf-8"))
        self.assertEqual(st["status"], "pending")
        self.assertIn("- [ ] **S020**", self.text())

    def test_other_free_text(self):
        self.open_gate()
        controls.make_request(self.loop, "gate-answer", {"step": "S020", "answers": {"Q1": "DuckDB, local",
                                                                                     "Q2": "1"}, "other": ["Q1"]})
        controls.apply_requests(self.loop)
        self.assertIn("Which database? = DuckDB, local", self.text())

    def test_refusals(self):
        for args in ({"step": "S021", "answers": {"Q1": "1"}}, {"step": "S020", "answers": {}},
                     {"step": "S020", "answers": {"Q9": "1"}}, {"step": "S020", "answers": {"Q1": "7"}},
                     {"step": "S020", "answers": {"Q1": "Oracle"}},
                     {"step": "S020", "answers": {"Q1": "1"}, "other": ["Q2"]}):
            with self.assertRaises(controls.ControlError, msg=str(args)):
                controls.make_request(self.loop, "gate-answer", args)

    def test_runner_applier_only_records(self):
        self.open_gate()
        controls.make_request(self.loop, "gate-answer", {"step": "S020", "answers": {"Q1": "1", "Q2": "1"}})
        res = controls.apply_requests(self.loop, as_runner=True)
        self.assertEqual(res["applied"], 1)
        self.assertIn("handed to the runner", res["results"][0]["info"])
        self.assertIn("- [ ] **S020**", self.text())
        self.assertEqual(gates.answered(self.text(), str(self.state)), ["S020"])

    def test_amend_after_applied(self):
        self.open_gate()
        controls.make_request(self.loop, "gate-answer", {"step": "S020", "answers": {"Q1": "1", "Q2": "1"}})
        controls.apply_requests(self.loop)
        with self.assertRaises(controls.ControlError):
            controls.make_request(self.loop, "gate-answer", {"step": "S020", "answers": {"Q1": "2"}})
        controls.make_request(self.loop, "gate-answer", {"step": "S020", "answers": {"Q1": "2"}, "amend": True})
        res = controls.apply_requests(self.loop)
        self.assertEqual(res["applied"], 1, res)
        self.assertIn("(gate S020, amended): Which database? = PostgreSQL (replaces the earlier answer SQLite)",
                      self.text())


class GateCliTests(GateFixture):
    def test_list_show_answer(self):
        self.open_gate()
        code, out, _ = self.ctl("gate", "list")
        self.assertEqual(code, 0)
        self.assertIn("S020  open  2 questions  default in", out)
        # OWNER-UX § 6l Terminal (S006): the line keeps its state mark; colour only with --color always
        line = next(ln for ln in out.splitlines() if ln.startswith("S020"))
        self.assertTrue(line.endswith(" [halt]"), line)
        self.assertNotIn("\x1b[", out)
        code, out, _ = self.ctl("gate", "list", "--color", "always")
        self.assertRegex(out, r"\x1b\[[0-9;]+mS020  open .* \[halt\]\x1b\[0m")
        code, out, _ = self.ctl("gate", "show", "S020")
        self.assertIn("1. SQLite (recommended)", out)
        code, out, _ = self.ctl("gate", "list", "--json")
        self.assertEqual(json.loads(out)["gates"][0]["step"], "S020")
        code, out, err = self.ctl("gate", "answer", "S020", "Q1=1", "Q2=No", "--source", "chat")
        self.assertEqual(code, 0, out + err)
        self.assertIn("Keep the old export format? = No", self.text())
        st = json.loads((self.state / "gates" / "S020.json").read_text(encoding="utf-8"))
        self.assertEqual(st["answers"]["Q2"]["source"], "chat")

    def test_show_unknown_and_bad_pair(self):
        code, _, err = self.ctl("gate", "show", "S021")
        self.assertNotEqual(code, 0)
        self.assertIn("not a stage gate", err)
        code, _, err = self.ctl("gate", "answer", "S020", "database=1")
        self.assertNotEqual(code, 0)

    def test_request_cli_form(self):
        self.open_gate()
        code, out, err = self.ctl("request", "gate-answer", "--step", "S020", "--answer", "Q1=3", "--answer",
                                  "Q2=1")
        self.assertEqual(code, 0, out + err)
        self.assertIn("Which database? = Keep files", self.text())


class GateDeferUndoTests(GateFixture):
    def test_defer_of_a_gate_refused(self):
        with self.assertRaises(controls.ControlError) as cm:
            controls.make_request(self.loop, "defer", {"step": "S020"})
        self.assertIn("answer it, or remove it with the program editor", str(cm.exception))

    def test_undo_of_a_gate(self):
        self.open_gate()
        controls.make_request(self.loop, "gate-answer", {"step": "S020", "answers": {"Q1": "1", "Q2": "1"}})
        controls.apply_requests(self.loop)
        self.assertIn("- [x] **S020**", self.text())
        plan = controls.undo_plan(self.loop, "S020")
        self.assertTrue(plan["gate"])
        self.assertEqual(plan["refusals"], [])
        self.assertEqual(sorted(plan["notes_removed"]), ["S021", "S022", "S024"])
        controls.make_request(self.loop, "undo-step", {"step": "S020", "reason": "rethink"})
        res = controls.apply_requests(self.loop)
        self.assertEqual(res["applied"], 1, res)
        t = self.text()
        self.assertIn("- [ ] **S020**", t)
        self.assertNotIn("Note from owner (gate S020)", t)
        self.assertIn("  - Note from S001: an earlier note.", t)
        self.assertFalse((self.state / "gates" / "S020.json").exists())
        self.assertIn("S020 — UNDONE", (self.loop / "PROGRESS.md").read_text(encoding="utf-8"))
        self.assertEqual(git(self.repo, "status", "--short"), "")


class GatePermissionAndProblemTests(GateFixture):
    def test_permission(self):
        self.assertEqual(permissions.REQUEST_PERM["gate-answer"], "request.gate-answer")
        self.assertIn("gate-answer", controls.TASK_ACTIONS)

    def test_problem_kind_gate(self):
        self.open_gate()
        data = problems.build(str(self.loop))
        ps = [p for p in data["problems"] if p["kind"] == "gate"]
        self.assertEqual(len(ps), 1)
        p = ps[0]
        self.assertEqual(p["step"], "S020")
        self.assertEqual(p["actions"], ["answer"])
        self.assertEqual(p["detail"]["questions"], 2)
        self.assertIn("S021", p["held_up"])
        self.assertIsNotNone(p["next_check"])


    def test_status_line_and_labels(self):
        self.open_gate("continue")
        data = problems.build(str(self.loop))
        line = problems.gates_line(data)
        self.assertTrue(line.startswith("Open gates: S020 (2 questions, other steps run; holds S021"), line)
        labels = problems.step_labels(data)
        self.assertEqual(labels["S020"], ["gate"])
        self.assertIn("held", labels["S021"])
        self.assertEqual(problems.gates_line({"problems": []}), "")

    def test_dashboard_wait_text(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("dashboard_t", str(KIT / "dashboard.py"))
        dash = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(dash)
        st = {"wait": "waiting for answers to stage gate S020", "waiting_until": 0,
              "controls": {"wait": {"kind": "gate", "reason": "waiting for answers to stage gate S020"}}}
        self.assertEqual(dash.wait_text(st), "Waiting for your answers (stage gate S020)")


if __name__ == "__main__":
    unittest.main()
