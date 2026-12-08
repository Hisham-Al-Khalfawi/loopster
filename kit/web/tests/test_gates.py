"""Stage gates engine kit/engine/gates.py (OWNER-UX § 6, 4.7 S001): gate steps and their questions, header
overrides, the state file under loopster/.state/gates/, reaching a gate with each strategy (wait, wait-then-default,
continue), answers (number, option text, free text, pending before the gate opens, amend), defaults at timeout,
applying answers as notes under the affected steps, the PROGRESS entry, owner-queue lines, the steps `continue`
holds back, the dependency graph (`deps.py` kind gate, `ready --held`, `schedule.py --held`) and the CLI."""
import io
import json
import os
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT / "engine"))
import common  # noqa: E402
import deps  # noqa: E402
import gates  # noqa: E402
import schedule  # noqa: E402

PROG = "demo-gates"
NOW = 1796553666


def program(header="Questions: gates", gate_mark=" "):
    return f"""<!-- program: {PROG} -->
# Demo program
{header}

## T1 — Setup

- [x] **S010** {{rung:opus-medium est:5m tok:1M}} Set up. Verify: `true`

## T2 — Storage

- [{gate_mark}] **S020** {{gate}} Stage gate for T2 — Storage.
  - Q1: Which database? | options: SQLite (recommended) / PostgreSQL / Keep files | affects: S021, S022
  - Q2: Keep the old export format? | options: Yes (recommended) / No | affects: S024
- [ ] **S021** {{rung:opus-medium est:5m tok:1M after:S010}} Store. Verify: `true`
  - Note from S010: an earlier note.
- [ ] **S022** {{rung:opus-medium est:5m tok:1M after:S021}} Migrate. Verify: `true`
- [ ] **S023** {{rung:opus-medium est:5m tok:1M after:S010}} Independent work. Verify: `true`
- [ ] **S024** {{rung:opus-medium est:5m tok:1M after:S010}} Export. Verify: `true`
- [ ] **S030** {{rung:opus-medium est:5m tok:1M}} Record the program. Verify: `true`
"""


class Fixture(unittest.TestCase):
    """A loop directory with TASKS.md, PROGRESS.md and an owner queue."""

    header = "Questions: gates"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.loop = Path(self.tmp.name) / "loopster"
        self.loop.mkdir()
        self.tasks = self.loop / "TASKS.md"
        self.tasks.write_text(program(self.header), encoding="utf-8")
        (self.loop / "PROGRESS.md").write_text("# Loop progress log\n\n---\n", encoding="utf-8")
        self.state = self.loop / ".state"
        self.queue = self.loop / "OWNER_QUEUE.md"

    def tearDown(self):
        self.tmp.cleanup()

    def text(self):
        return self.tasks.read_text(encoding="utf-8")

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = gates.main([str(a) for a in argv])
        return code, out.getvalue(), err.getvalue()

    def reach(self, strategy, timeout=43200, now=NOW):
        return gates.reach(self.text(), "S020", strategy, timeout, str(self.state), now=now, queue=str(self.queue))


class Parse(unittest.TestCase):
    def test_gate_and_questions(self):
        gs = gates.parse(program())
        self.assertEqual([g["step"] for g in gs], ["S020"])
        g = gs[0]
        self.assertEqual(g["section"], "T2 — Storage")
        self.assertEqual(g["errors"], [])
        q1, q2 = g["questions"]
        self.assertEqual(q1, {"id": "Q1", "text": "Which database?", "options": ["SQLite", "PostgreSQL", "Keep files"],
                              "recommended": 0, "affects": ["S021", "S022"]})
        self.assertEqual(q2["options"], ["Yes", "No"])
        self.assertEqual(q2["affects"], ["S024"])

    def test_tag_word_gate(self):
        self.assertTrue(common.parse_tag("{gate}")["gate"])
        self.assertNotIn("gate", common.parse_tag("{rung:opus-high est:5m tok:1M}"))
        self.assertTrue(gates.is_gate(common.parse_tasks(program())[1]))
        self.assertFalse(gates.is_gate(common.parse_tasks(program())[2]))

    def test_errors(self):
        bad = program().replace("SQLite (recommended) / PostgreSQL", "SQLite / PostgreSQL")
        self.assertIn("not exactly one recommended option", " ".join(m for _, m in gates.parse(bad)[0]["errors"]))
        one = program().replace("options: Yes (recommended) / No", "options: Yes (recommended)")
        self.assertIn("2–6 options", " ".join(m for _, m in gates.parse(one)[0]["errors"]))
        dup = program().replace("  - Q2:", "  - Q1:")
        self.assertIn("duplicate", " ".join(m for _, m in gates.parse(dup)[0]["errors"]))
        broken = program().replace("  - Q2: Keep the old export format? | options:", "  - Q2: Keep it? options:")
        self.assertIn("does not parse", " ".join(m for _, m in gates.parse(broken)[0]["errors"]))
        none = re.sub(r"  - Q[12]:.*\n", "", program())
        self.assertIn("no question", " ".join(m for _, m in gates.parse(none)[0]["errors"]))

    def test_header_overrides(self):
        h = gates.header(program("Questions: gates\nGate strategy: continue\nGate timeout: 6h"))
        self.assertEqual(h, {"questions": "gates", "strategy": "continue", "timeout": 6 * 3600})
        self.assertEqual(gates.header(program("")), {"questions": None, "strategy": None, "timeout": None})
        # a line below the first `## ` is step text, not the header
        late = program("") + "\nGate strategy: wait\n"
        self.assertIsNone(gates.header(late)["strategy"])
        # header wins over the settings the runner passes
        self.assertEqual(gates.effective(program("Gate strategy: wait"), "continue", 60), ("wait", 60))
        self.assertEqual(gates.effective(program(""), "continue", 60), ("continue", 60))
        self.assertEqual(gates.effective(program(""), "", 0), ("wait-then-default", 43200))

    def test_duration(self):
        self.assertEqual(gates.duration("12h"), 43200)
        self.assertEqual(gates.duration("1d"), 86400)
        self.assertEqual(gates.duration("3600"), 3600)         # a bare number is seconds, as controls.py
        for v in ("30s", "59", "31d", "x", ""):
            with self.assertRaises(ValueError):
                gates.duration(v)
        self.assertEqual(gates.fmt_duration(43200), "12h")
        self.assertEqual(gates.fmt_duration(5400), "1h30m")


class Graph(unittest.TestCase):
    def test_deps_kind_and_edges(self):
        g = deps.Graph(program())
        self.assertEqual(g.kind("S020"), "gate")
        self.assertEqual(g.deps("S020"), ["S010"])
        self.assertIn("S020", g.depends_on("S021"))
        self.assertIn("S020", g.depends_on("S022"))
        self.assertIn("S020", g.depends_on("S024"))
        self.assertNotIn("S020", g.depends_on("S023"))
        self.assertIn("S020", g.depends_on("S030"))        # a later barrier waits for the gate too
        self.assertFalse(g.runs_alone("S020"))

    def test_ready_with_and_without_held(self):
        g = deps.Graph(program())
        self.assertEqual(g.ready(), ["S020", "S023"])
        self.assertEqual(g.ready(held=["S020"]), ["S023"])
        self.assertEqual(gates.held_steps(program(), ["S020"]), ["S021", "S022", "S024", "S030"])

    def test_deps_cli_held(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "TASKS.md"
            p.write_text(program(), encoding="utf-8")
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(deps.main(["ready", "--tasks", str(p), "--held", "S020", "--json"]), 0)
            self.assertEqual(json.loads(out.getvalue())["ready"], ["S023"])

    def test_schedule_held(self):
        steps = common.parse_tasks(program())
        self.assertEqual(schedule.kind(steps[1]), "gate")
        self.assertEqual([s.id for s in schedule.ready(steps, slots=4)], ["S020", "S023"])
        self.assertEqual([s.id for s in schedule.ready(steps, slots=4, held=["S020"])], ["S023"])
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "TASKS.md"
            p.write_text(program(), encoding="utf-8")
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(schedule.main(["ready", "--tasks", str(p), "--parallel", "3", "--held", "S020",
                                                "--json"]), 0)
            self.assertEqual(json.loads(out.getvalue())["ready"], ["S023"])


class WaitThenDefault(Fixture):
    def test_reach_opens_with_default_at(self):
        how, st = self.reach("wait-then-default")
        self.assertEqual(how, "open")
        self.assertEqual(st["status"], "open")
        self.assertEqual(st["default_at"], NOW + 43200)
        self.assertEqual(st["strategy"], "wait-then-default")
        self.assertEqual(st["program"], PROG)
        saved = json.loads((self.state / "gates" / "S020.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["questions"][0]["recommended"], 0)
        q = self.queue.read_text(encoding="utf-8")
        self.assertIn("stage gate S020 (T2 — Storage): 2 questions · demo-gates S020", q)
        self.assertIn("Loopster waits; recommended answers at", q)
        self.assertEqual(self.reach("wait-then-default")[0], "already")
        self.assertEqual(q.count("stage gate S020"), self.queue.read_text(encoding="utf-8").count("stage gate S020"))

    def test_due_and_default_apply(self):
        self.reach("wait-then-default", timeout=3600)
        self.assertEqual(gates.due(self.text(), str(self.state), now=NOW + 3599), [])
        self.assertEqual(gates.due(self.text(), str(self.state), now=NOW + 3600), ["S020"])
        paths = gates.apply(str(self.tasks), "S020", str(self.state), default=True, now=NOW + 3600,
                            queue=str(self.queue))
        self.assertIn(str(self.tasks), paths)
        t = self.text()
        self.assertIn("- [x] **S020** {gate}", t)
        self.assertIn("  - Note from S010: an earlier note.\n"
                      "  - Note from owner (gate S020, default taken after 1h): Which database? = SQLite\n"
                      "- [ ] **S022**", t)
        self.assertIn("- [ ] **S022** {rung:opus-medium est:5m tok:1M after:S021} Migrate. Verify: `true`\n"
                      "  - Note from owner (gate S020, default taken after 1h): Which database? = SQLite\n", t)
        self.assertIn("  - Note from owner (gate S020, default taken after 1h): Keep the old export format? = Yes\n", t)
        prog = (self.loop / "PROGRESS.md").read_text(encoding="utf-8")
        self.assertRegex(prog, r"### S020 — DONE — \d{4}-\d\d-\d\d \d\d:\d\d UTC\n"
                               r"- Did: stage gate default taken after 1h \(no answer\): Q1 Which database\? = SQLite; "
                               r"Q2 Keep the old export format\? = Yes\n"
                               r"- Verified: notes written under S021, S022, S024\n- Commit: runner\n- Handoff: none\n")
        q = self.queue.read_text(encoding="utf-8")
        self.assertIn("Which database? = SQLite (default after 1h) · demo-gates S020 · owner: confirm, or change it "
                      "with `loopster gate answer S020 --amend Q1=…` before S021 starts · meanwhile: built with the "
                      "recommended answer", q)
        st = gates.load(str(self.state), "S020", PROG)[0]
        self.assertEqual((st["status"], st["closed_how"], st["applied"]), ("defaulted", "default", True))
        self.assertEqual(st["answers"]["Q1"]["source"], "default")
        # applied once: a second apply refuses, notes are not doubled
        with self.assertRaises(gates.GateError):
            gates.apply(str(self.tasks), "S020", str(self.state), default=True, now=NOW + 3700)
        self.assertEqual(self.text().count("gate S020, default taken"), 3)

    def test_metrics_record(self):
        self.reach("wait-then-default", timeout=3600)
        m = self.loop / "metrics.jsonl"
        paths = gates.apply(str(self.tasks), "S020", str(self.state), default=True, now=NOW + 3600, metrics=str(m))
        self.assertNotIn(str(m), paths)                   # local file: never committed
        rec = json.loads(m.read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual({k: rec[k] for k in ("kind", "program", "step", "opened", "closed", "how", "waited")},
                         {"kind": "gate", "program": PROG, "step": "S020", "opened": NOW, "closed": NOW + 3600,
                          "how": "default", "waited": 3600})


class Wait(Fixture):
    def test_wait_never_defaults(self):
        how, st = self.reach("wait")
        self.assertEqual((how, st["default_at"]), ("open", None))
        self.assertIn("Loopster waits for your answers", self.queue.read_text(encoding="utf-8"))
        self.assertEqual(gates.due(self.text(), str(self.state), now=NOW + 400 * 86400), [])
        self.assertEqual(gates.held(self.text(), str(self.state)), [])     # wait holds the runner, not steps

    def test_answers_then_apply(self):
        self.reach("wait")
        gates.answer(str(self.state), "S020", {"Q1": "2"}, by="web:phone", source="web", now=NOW + 10)
        self.assertEqual(gates.answered(self.text(), str(self.state)), [])          # Q2 still open
        gates.answer(str(self.state), "S020", {"Q2": "no"}, by="cli", source="cli", now=NOW + 20)
        self.assertEqual(gates.answered(self.text(), str(self.state)), ["S020"])
        st = gates.load(str(self.state), "S020", PROG)[0]
        self.assertEqual(st["answers"]["Q1"]["value"], "PostgreSQL")
        self.assertEqual(st["answers"]["Q2"]["value"], "No")                         # option text, any case
        self.assertEqual(st["status"], "answered")
        gates.apply(str(self.tasks), "S020", str(self.state), now=NOW + 30, queue=str(self.queue))
        t = self.text()
        self.assertIn("  - Note from owner (gate S020): Which database? = PostgreSQL\n", t)
        self.assertIn("  - Note from owner (gate S020): Keep the old export format? = No\n", t)
        self.assertNotIn("default taken", self.queue.read_text(encoding="utf-8"))
        self.assertIn("- Did: stage gate answered by web and cli (2 questions): Q1 Which database? = PostgreSQL; "
                      "Q2 Keep the old export format? = No", (self.loop / "PROGRESS.md").read_text(encoding="utf-8"))
        self.assertEqual(gates.answered(self.text(), str(self.state)), [])

    def test_other_and_bad_answers(self):
        self.reach("wait")
        gates.answer(str(self.state), "S020", {"Q1": "DuckDB, in one file"}, other=["Q1"], now=NOW + 1)
        st = gates.load(str(self.state), "S020", PROG)[0]
        self.assertEqual((st["answers"]["Q1"]["value"], st["answers"]["Q1"]["other"]), ("DuckDB, in one file", True))
        for pairs, other in (({"Q1": "7"}, ()), ({"Q1": "MySQL"}, ()), ({"Q9": "1"}, ()), ({"Q1": "x" * 301}, ["Q1"]),
                             ({"Q1": "two\nlines"}, ["Q1"])):
            with self.assertRaises(gates.GateError):
                gates.answer(str(self.state), "S020", pairs, other=other, now=NOW + 2)

    def test_pending_answers_close_at_reach(self):
        gates.answer(str(self.state), "S020", {"Q1": "1", "Q2": "1"}, tasks=self.text(), now=NOW - 50)
        self.assertEqual(gates.load(str(self.state), "S020", PROG)[0]["status"], "pending")
        how, st = self.reach("wait")
        self.assertEqual((how, st["status"]), ("answered", "answered"))
        self.assertFalse(self.queue.exists())                 # nothing to ask: no owner-queue line

    def test_partial_pending_opens(self):
        gates.answer(str(self.state), "S020", {"Q1": "1"}, tasks=self.text(), now=NOW - 50)
        how, st = self.reach("wait")
        self.assertEqual((how, st["status"]), ("open", "open"))
        self.assertEqual(list(st["answers"]), ["Q1"])

    def test_amend(self):
        self.reach("wait")
        gates.answer(str(self.state), "S020", {"Q1": "1", "Q2": "1"}, now=NOW + 1)
        with self.assertRaises(gates.GateError):   # only after the answers are applied
            gates.answer(str(self.state), "S020", {"Q1": "2"}, amend=True, tasks=self.text(), now=NOW + 2)
        gates.apply(str(self.tasks), "S020", str(self.state), now=NOW + 3)
        gates.answer(str(self.state), "S020", {"Q1": "2"}, amend=True, tasks=self.text(), now=NOW + 4)
        self.assertEqual(gates.answered(self.text(), str(self.state)), ["S020"])
        gates.apply(str(self.tasks), "S020", str(self.state), now=NOW + 5)
        t = self.text()
        self.assertIn("  - Note from owner (gate S020, amended): Which database? = PostgreSQL "
                      "(replaces the earlier answer SQLite)\n", t)
        self.assertEqual(t.count("amended"), 2)                           # under S021 and S022
        self.assertEqual((self.loop / "PROGRESS.md").read_text(encoding="utf-8").count("### S020"), 1)
        # an affected step that started (or is done) refuses the amendment
        self.tasks.write_text(t.replace("- [ ] **S021**", "- [x] **S021**"), encoding="utf-8")
        with self.assertRaises(gates.GateError):
            gates.answer(str(self.state), "S020", {"Q1": "3"}, amend=True, tasks=self.text(), now=NOW + 6)
        with self.assertRaises(gates.GateError):
            gates.answer(str(self.state), "S020", {"Q2": "2"}, amend=True, tasks=self.text(), running=["S024"],
                         now=NOW + 6)


class Continue(Fixture):
    header = "Questions: gates\nGate strategy: continue"

    def test_held_and_idle(self):
        how, st = self.reach("wait-then-default")      # the header wins: continue
        self.assertEqual((how, st["strategy"], st["default_at"]), ("open", "continue", None))
        self.assertIn("steps that do not need the answers run; held: S021, S022, S024, S030",
                      self.queue.read_text(encoding="utf-8"))
        self.assertEqual(gates.held(self.text(), str(self.state)), ["S020"])
        g = deps.Graph(self.text())
        self.assertEqual(g.ready(held=gates.held(self.text(), str(self.state))), ["S023"])
        self.assertEqual(gates.due(self.text(), str(self.state), now=NOW + 400 * 86400), [])
        # nothing else to run: the gate turns into wait-then-default from now
        self.assertEqual(gates.idle(self.text(), str(self.state), now=NOW + 100), [("S020", NOW + 100 + 43200)])
        self.assertEqual(gates.idle(self.text(), str(self.state), now=NOW + 200), [])     # default_at is kept
        self.assertEqual(gates.due(self.text(), str(self.state), now=NOW + 100 + 43200), ["S020"])
        gates.apply(str(self.tasks), "S020", str(self.state), default=True, now=NOW + 100 + 43200)
        self.assertEqual(gates.held(self.text(), str(self.state)), [])
        self.assertEqual(deps.Graph(self.text()).ready(), ["S021", "S023", "S024"])

    def test_answered_but_not_applied_still_holds(self):
        self.reach("continue")
        gates.answer(str(self.state), "S020", {"Q1": "1", "Q2": "2"}, now=NOW + 5)
        self.assertEqual(gates.held(self.text(), str(self.state)), ["S020"])


class StateFile(Fixture):
    def test_other_program_moved_aside(self):
        self.reach("wait")
        p = self.state / "gates" / "S020.json"
        data = json.loads(p.read_text(encoding="utf-8"))
        data["program"] = "another"
        p.write_text(json.dumps(data), encoding="utf-8")
        how, st = self.reach("wait", now=NOW + 9)
        self.assertEqual((how, st["opened"]), ("open", NOW + 9))
        self.assertTrue(any(n.startswith("S020.json.bad-") for n in os.listdir(self.state / "gates")))

    def test_broken_file_moved_aside(self):
        (self.state / "gates").mkdir(parents=True)
        (self.state / "gates" / "S020.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(self.reach("wait")[0], "open")
        self.assertTrue(any(".bad-" in n for n in os.listdir(self.state / "gates")))

    def test_reach_refuses_a_step_that_is_no_gate(self):
        with self.assertRaises(gates.GateError):
            gates.reach(self.text(), "S021", "wait", 60, str(self.state), now=NOW)


class Cli(Fixture):
    def test_round_trip(self):
        base = ["--tasks", self.tasks, "--state-dir", self.state]
        code, out, _ = self.cli("parse", *base, "--json")
        self.assertEqual((code, json.loads(out)["gates"][0]["step"]), (0, "S020"))
        code, out, _ = self.cli("reach", *base, "--step", "S020", "--strategy", "wait-then-default", "--timeout",
                                "3600", "--queue", self.queue, "--now", NOW)
        self.assertEqual((code, out.strip()), (0, f"open S020 2 {NOW + 3600}"))
        self.assertEqual(self.cli("reach", *base, "--step", "S020", "--strategy", "wait", "--timeout", "60",
                                  "--now", NOW)[1].strip(), "already")
        self.assertEqual(self.cli("due", *base, "--now", NOW + 3600)[1].strip(), "S020")
        code, out, _ = self.cli("answer", *base, "--step", "S020", "Q1=1", "Q2=Other text", "--other", "Q2",
                                "--by", "cli", "--source", "cli", "--now", NOW + 5)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.cli("answered", *base)[1].strip(), "S020")
        code, out, _ = self.cli("apply", *base, "--step", "S020", "--queue", self.queue, "--now", NOW + 6)
        self.assertEqual(code, 0)
        self.assertIn(str(self.tasks), out.split("\n"))
        self.assertIn("Keep the old export format? = Other text", self.text())
        code, out, _ = self.cli("show", *base, "S020")
        self.assertEqual(code, 0)
        self.assertIn("answered", out)
        code, out, _ = self.cli("list", *base, "--json")
        self.assertEqual(json.loads(out)["gates"][0]["status"], "answered")

    def test_usage_errors(self):
        base = ["--tasks", self.tasks, "--state-dir", self.state]
        self.assertEqual(self.cli("reach", *base, "--step", "S020", "--strategy", "sometimes", "--timeout", "60")[0], 2)
        self.assertEqual(self.cli("reach", *base, "--step", "S021", "--strategy", "wait", "--timeout", "60")[0], 2)
        self.assertEqual(self.cli("answer", *base, "--step", "S020", "Q1")[0], 2)
        self.assertEqual(self.cli("nonsense")[0], 2)

    def test_held_cli(self):
        base = ["--tasks", self.tasks, "--state-dir", self.state]
        self.cli("reach", *base, "--step", "S020", "--strategy", "continue", "--timeout", "60", "--now", NOW)
        self.assertEqual(self.cli("held", *base)[1].strip(), "S020")
        self.assertEqual(self.cli("held", *base, "--steps")[1].strip(), "S021,S022,S024,S030")
        self.assertEqual(self.cli("idle", *base, "--now", NOW + 1)[1].strip(), f"S020 {NOW + 61}")



class RunnerCheck(Fixture):
    """gates.check: the runners' check point (OWNER-UX § 6.4, 4.7 S002)."""

    def check(self, strategy="wait-then-default", mode="serial", now=NOW, **kw):
        return gates.check(str(self.tasks), str(self.state), strategy, 43200, mode=mode, now=now,
                           queue=str(self.queue), **kw)

    def test_no_gate_program_is_empty(self):
        self.tasks.write_text(program().replace("{gate}", "{rung:opus-medium est:5m tok:1M}"), encoding="utf-8")
        self.assertEqual(self.check(), [])
        self.assertFalse((self.state / "gates").exists())

    def test_wait_then_default_opens_waits_and_defaults(self):
        acts = self.check()
        self.assertEqual(acts[0], ("open", "S020", "2", str(NOW + 43200), "wait-then-default", "S021,S022,S024"))
        self.assertEqual(acts[1], ("wait", "S020", str(NOW + 43200)))
        self.assertEqual(self.check(now=NOW + 60), [("wait", "S020", str(NOW + 43200))])     # opened once
        self.assertEqual(self.check(now=NOW + 43200),
                         [("apply", "S020", "default", "Q1=SQLite; Q2=Yes", "12h")])
        gates.apply(str(self.tasks), "S020", str(self.state), default=True, now=NOW + 43200)
        self.assertEqual(self.check(now=NOW + 43201), [])

    def test_wait_answered_applies(self):
        self.check("wait")
        self.assertEqual(self.check("wait", now=NOW + 10)[-1], ("wait", "S020", "0"))
        gates.answer(str(self.state), "S020", {"Q1": "2", "Q2": "1"}, source="web", now=NOW + 20)
        self.assertEqual(self.check("wait", now=NOW + 30),
                         [("apply", "S020", "answered", "Q1=PostgreSQL; Q2=Yes", "web")])

    def test_not_reached_before_it_is_next(self):
        self.tasks.write_text(program().replace("- [x] **S010**", "- [ ] **S010**"), encoding="utf-8")
        self.assertEqual(self.check(), [])
        self.assertFalse((self.state / "gates").exists())

    def test_continue_holds_then_idles(self):
        acts = self.check("continue")
        self.assertEqual(acts[0][:5], ("open", "S020", "2", "0", "continue"))
        self.assertEqual(acts[1], ("held", "S020", "S021,S022,S024,S030", "S023"))
        self.assertEqual(len(acts), 2)
        # S023 done: nothing else can run -> the default clock starts, the runner waits
        self.tasks.write_text(self.text().replace("- [ ] **S023**", "- [x] **S023**"), encoding="utf-8")
        acts = self.check("continue", now=NOW + 100)
        self.assertEqual(acts, [("held", "S020", "S021,S022,S024,S030", ""), ("idle", "S020", str(NOW + 100 + 43200)),
                                ("wait", "S020", str(NOW + 100 + 43200))])
        # a worker still runs (parallel): no idle
        self.tasks.write_text(self.text().replace("- [x] **S023**", "- [ ] **S023**"), encoding="utf-8")
        self.assertEqual(self.check("continue", mode="parallel", running=["S023"], now=NOW + 200),
                         [("held", "S020", "S021,S022,S024,S030", "")])

    def test_parallel_reaches_ready_gates(self):
        self.tasks.write_text(program().replace("- [x] **S010**", "- [ ] **S010**")
                              .replace("{gate}", "{gate}", 1), encoding="utf-8")
        self.assertEqual(self.check(mode="parallel"), [])      # S020 depends on the barrier S010
        self.tasks.write_text(self.text().replace("- [ ] **S010**", "- [x] **S010**"), encoding="utf-8")
        self.assertEqual(self.check(mode="parallel")[0][:2], ("open", "S020"))

    def test_pending_answers_apply_without_opening(self):
        gates.answer(str(self.state), "S020", {"Q1": "1", "Q2": "1"}, source="chat", now=NOW - 5, tasks=self.text())
        self.assertEqual(self.check(), [("apply", "S020", "answered", "Q1=SQLite; Q2=Yes", "chat")])
        self.assertFalse(self.queue.exists())

    def test_cli(self):
        code, out, _ = self.cli("check", "--tasks", self.tasks, "--strategy", "wait", "--timeout", "1h",
                                "--queue", self.queue, "--now", NOW)
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), ["open\tS020\t2\t0\twait\tS021,S022,S024", "wait\tS020\t0"])
        self.assertEqual(self.cli("check", "--tasks", self.tasks, "--strategy", "nope")[0], 2)
        self.assertEqual(self.cli("check", "--tasks", self.tasks, "--blocked", "x y")[0], 2)

class Catalogue(unittest.TestCase):
    def test_settings(self):
        sys.path.insert(0, str(KIT))
        import controls as C
        q, s, t = (C.CATALOGUE[k] for k in ("LOOPSTER_QUESTIONS", "LOOPSTER_GATE_STRATEGY", "LOOPSTER_GATE_TIMEOUT"))
        self.assertEqual((q["type"], q["default"], tuple(q["choices"])), ("enum", "upfront", ("upfront", "gates")))
        self.assertEqual((s["default"], tuple(s["choices"])),
                         ("wait-then-default", ("wait-then-default", "wait", "continue")))
        self.assertEqual((t["type"], t["default"], t["lo"], t["hi"]), ("duration", "12h", 60, 30 * 86400))
        for k in ("LOOPSTER_QUESTIONS", "LOOPSTER_GATE_STRATEGY", "LOOPSTER_GATE_TIMEOUT"):
            self.assertEqual(C.CATALOGUE[k]["since"], "4.7")
            self.assertTrue(C.CATALOGUE[k]["help"]["what"])


if __name__ == "__main__":
    unittest.main()
