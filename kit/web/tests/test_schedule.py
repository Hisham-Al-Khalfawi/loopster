"""Scheduler kit/engine/schedule.py (FEATURES § 5.1, § 5.2, S001): dependency syntax, the ready set, slots from
LOOPSTER_PARALLEL and the machine policy, and the "LOOPSTER_PARALLEL=1 = today's serial order" guarantee."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
REPO = KIT.parent
OWN_DIR = REPO / "loopster"
if not OWN_DIR.is_dir():
    OWN_DIR = REPO / "loop"  # names: old (this checkout before the 4.9 move)
sys.path.insert(0, str(KIT / "engine"))
import common  # noqa: E402
import schedule  # noqa: E402

HEAD = "<!-- program: t -->\n# Loop tasks — t\n\n## Context loading\n- none\n\n## T1 — work\n\n"


def step(sid, extra="", mark=" "):
    tag = "{rung:opus-medium est:7m tok:2M" + (" " + extra if extra else "") + "}"
    return f"- [{mark}] **{sid}** {tag} Do {sid}. Verify: `true`\n"


def prog(*lines):
    return HEAD + "".join(lines)


def ready(text, running=(), slots=8, serial=(), blocked=None):
    kw = {} if blocked is None else {"blocked": blocked}
    return [s.id for s in schedule.ready(text, running=running, slots=slots, serial=serial, **kw)]


def serial_order(text, parallel):
    """Simulate a runner that ticks every dispatched step at once: the order steps are dispatched in."""
    order = []
    while True:
        nxt = schedule.next_steps(text, parallel=parallel)
        if not nxt:
            return order
        sid = nxt[0].id
        order.append(sid)
        text = text.replace(f"- [ ] **{sid}**", f"- [x] **{sid}**", 1)


DIAMOND = prog(step("S1"), step("S2", "par"), step("S3", "par"), step("S4"))


class Syntax(unittest.TestCase):
    def test_tag_keys(self):
        t = common.parse_tag("{rung:opus-high est:14m tok:3.0M after:S005,S006}")
        self.assertEqual(t["after"], ["S005", "S006"])
        self.assertFalse(t["par"])
        self.assertTrue(common.parse_tag("{rung:opus-high par}")["par"])

    def test_kinds(self):
        steps = common.parse_tasks(prog(step("S1"), step("S2", "par"), step("S3", "after:S1"), step("S4")))
        self.assertEqual([schedule.kind(s) for s in steps], ["barrier", "par", "after", "barrier"])

    def test_no_tag_is_barrier(self):
        steps = common.parse_tasks(HEAD + "- [ ] **S1** Do it. Verify: `true`\n")
        self.assertEqual(schedule.kind(steps[0]), "barrier")

    def test_serial_marked_is_barrier(self):
        steps = common.parse_tasks(prog(step("S1"), step("S2", "par")))
        self.assertEqual(schedule.kind(steps[1], serial={"S2"}), "barrier")


class Dependencies(unittest.TestCase):
    def deps(self, text, serial=()):
        return {k: sorted(v) for k, v in schedule.dependencies(common.parse_tasks(text), serial=serial).items()}

    def test_barrier_depends_on_every_earlier_step(self):
        d = self.deps(DIAMOND)
        self.assertEqual(d["S1"], [])
        self.assertEqual(d["S4"], ["S1", "S2", "S3"])

    def test_par_depends_on_nearest_earlier_barrier(self):
        d = self.deps(DIAMOND)
        self.assertEqual(d["S2"], ["S1"])
        self.assertEqual(d["S3"], ["S1"])

    def test_par_without_earlier_barrier_has_no_dependency(self):
        d = self.deps(prog(step("S1", "par"), step("S2", "par")))
        self.assertEqual(d, {"S1": [], "S2": []})

    def test_after_names_its_dependencies(self):
        d = self.deps(prog(step("S1", "par"), step("S2", "par"), step("S3", "after:S2")))
        self.assertEqual(d["S3"], ["S2"])

    def test_after_also_waits_for_nearest_barrier(self):
        # a barrier: every later step depends on it (§ 5.2), so an after: step behind it cannot overtake it
        d = self.deps(prog(step("S1", "par"), step("S2"), step("S3", "after:S1")))
        self.assertEqual(d["S3"], ["S1", "S2"])

    def test_unknown_or_later_after_ids_are_ignored(self):
        d = self.deps(prog(step("S1", "after:S9,S2"), step("S2", "par")))
        self.assertEqual(d["S1"], [])

    def test_serial_mark_turns_a_par_step_into_a_barrier(self):
        d = self.deps(prog(step("S1", "par"), step("S2", "par"), step("S3", "par")), serial={"S2"})
        self.assertEqual(d["S2"], ["S1"])
        self.assertEqual(d["S3"], ["S2"])


class ReadySet(unittest.TestCase):
    def test_diamond(self):
        self.assertEqual(ready(DIAMOND), ["S1"])
        t = DIAMOND.replace("- [ ] **S1**", "- [x] **S1**")
        self.assertEqual(ready(t), ["S2", "S3"])
        self.assertEqual(ready(t, running=["S2"]), ["S3"])
        self.assertEqual(ready(t, running=["S2", "S3"]), [])
        t2 = t.replace("- [ ] **S2**", "- [x] **S2**")
        self.assertEqual(ready(t2, running=["S3"]), [])          # barrier S4 waits for S3
        t3 = t2.replace("- [ ] **S3**", "- [x] **S3**")
        self.assertEqual(ready(t3), ["S4"])

    def test_chain(self):
        t = prog(step("S1", "par"), step("S2", "after:S1"), step("S3", "after:S2"))
        self.assertEqual(ready(t), ["S1"])
        self.assertEqual(ready(t.replace("- [ ] **S1**", "- [x] **S1**")), ["S2"])

    def test_barriers_between_par_groups(self):
        t = prog(step("S1", "par"), step("S2", "par"), step("S3"), step("S4", "par"), step("S5", "par"))
        self.assertEqual(ready(t), ["S1", "S2"])
        done = t.replace("- [ ] **S1**", "- [x] **S1**")
        self.assertEqual(ready(done, running=["S2"]), [])
        done = done.replace("- [ ] **S2**", "- [x] **S2**")
        self.assertEqual(ready(done), ["S3"])
        self.assertEqual(ready(done, running=["S3"]), [])
        done = done.replace("- [ ] **S3**", "- [x] **S3**")
        self.assertEqual(ready(done), ["S4", "S5"])

    def test_after_lists_overtake_unrelated_steps(self):
        t = prog(step("S1", "par"), step("S2", "par"), step("S3", "after:S1"), step("S4", "after:S2"))
        t = t.replace("- [ ] **S1**", "- [x] **S1**")
        self.assertEqual(ready(t, running=["S2"]), ["S3"])

    def test_deferred_dependency_counts_as_resolved(self):
        t = prog(step("S1", "par"), step("S2", "after:S1"), step("S3"))
        t = t.replace("- [ ] **S1**", "- [~] **S1**")
        self.assertEqual(ready(t), ["S2"])
        t = t.replace("- [ ] **S2**", "- [x] **S2**")
        self.assertEqual(ready(t), ["S3"])

    def test_deferred_and_done_steps_are_never_ready(self):
        t = prog(step("S1", mark="x"), step("S2", "par", mark="~"), step("S3", "par"))
        self.assertEqual(ready(t), ["S3"])

    def test_serial_marked_step_runs_alone(self):
        t = prog(step("S1", "par"), step("S2", "par"), step("S3", "par"))
        self.assertEqual(ready(t), ["S1", "S2", "S3"])
        self.assertEqual(ready(t, serial={"S2"}), ["S1"])
        t = t.replace("- [ ] **S1**", "- [x] **S1**")
        self.assertEqual(ready(t, serial={"S2"}), ["S2"])

    def test_barrier_never_dispatches_beside_a_running_step(self):
        # S2 is running (unticked) and listed nowhere as a dependency of S1's barrier successor: still waits
        t = prog(step("S1", "par"), step("S2"))
        self.assertEqual(ready(t, running=["S1"]), [])

    def test_slots_cap_in_file_order(self):
        t = prog(*(step(f"S{i}", "par") for i in range(1, 6)))
        self.assertEqual(ready(t, slots=2), ["S1", "S2"])
        self.assertEqual(ready(t, slots=0), [])
        self.assertEqual(ready(t, running=["S1"], slots=2), ["S2", "S3"])

    def test_no_open_step(self):
        self.assertEqual(ready(prog(step("S1", mark="x"))), [])

    def test_crlf_same_result(self):
        t = prog(step("S1"), step("S2", "par"), step("S3", "par"))
        t = t.replace("- [ ] **S1**", "- [x] **S1**")
        self.assertEqual(ready(t.replace("\n", "\r\n")), ready(t))


class Slots(unittest.TestCase):
    def test_parallel_minus_running(self):
        self.assertEqual(schedule.slots(1, 0), 1)
        self.assertEqual(schedule.slots(3, 1), 2)
        self.assertEqual(schedule.slots(2, 2), 0)
        self.assertEqual(schedule.slots(2, 5), 0)

    def test_parallel_clamped_1_to_64(self):
        self.assertEqual(schedule.MAX_PARALLEL, 64)                                # CAPACITY.md § 4.1 (kit 4.13)
        self.assertEqual(schedule.slots(64, 0), 64)
        self.assertEqual(schedule.slots(99, 0), 64)
        self.assertEqual(schedule.slots(20, 3), 17)
        self.assertEqual(schedule.slots(0, 0), 1)

    def test_auto_sets_no_limit_of_its_own(self):
        self.assertEqual(schedule.slots("auto", 0, open_steps=100), 100)
        self.assertEqual(schedule.slots("auto", 4, open_steps=100), 96)            # running steps are still open
        self.assertEqual(schedule.slots("auto", 1, policy_max=3, policy_busy=1, open_steps=100), 2)
        self.assertEqual(schedule.slots("auto", 0, open_steps=0), 0)

    def test_policy_free_slots_cap(self):
        self.assertEqual(schedule.slots(4, 0, policy_max=0, policy_busy=7), 4)     # 0 = no machine limit
        self.assertEqual(schedule.slots(4, 1, policy_max=3, policy_busy=1), 2)
        self.assertEqual(schedule.slots(4, 0, policy_max=2, policy_busy=2), 0)
        self.assertEqual(schedule.slots(4, 0, policy_max=2, policy_busy=5), 0)


class SerialGuarantee(unittest.TestCase):
    """At LOOPSTER_PARALLEL=1 the order is exactly today's: the first unchecked step, `par`/`after:` ignored."""

    PROGRAMS = [
        DIAMOND,
        prog(step("S1", "par"), step("S2", "after:S1"), step("S3", "par"), step("S4")),
        prog(step("S1", mark="x"), step("S2", "par", mark="~"), step("S3", "after:S2"), step("S4", "after:S9")),
        prog(step("S3", "after:S4"), step("S4", "par"), step("S5")),      # broken after: (lint E6) still serial
    ]

    def test_first_unchecked_step(self):
        for text in self.PROGRAMS:
            want = common.first_open(common.parse_tasks(text))
            got = schedule.next_steps(text, parallel=1)
            self.assertEqual([s.id for s in got], [want.id] if want else [])

    def test_dispatch_order_is_file_order(self):
        for text in self.PROGRAMS:
            want = [s.id for s in common.parse_tasks(text) if s.mark == " "]
            self.assertEqual(serial_order(text, 1), want)

    def test_general_algorithm_agrees_at_one_slot(self):
        # with nothing running, the first open step is always ready: one slot gives the same step
        for text in self.PROGRAMS[:3]:
            want = common.first_open(common.parse_tasks(text))
            self.assertEqual(ready(text, slots=1), [want.id])

    def test_archived_programs(self):
        for f in sorted((OWN_DIR / "archive").glob("*/TASKS.md")):
            text = f.read_text(encoding="utf-8").replace("- [x]", "- [ ]")
            want = common.first_open(common.parse_tasks(text))
            got = schedule.next_steps(text, parallel=1)
            self.assertEqual([s.id for s in got], [want.id] if want else [], f)


class Fallback(unittest.TestCase):
    def test_deadlocked_plan_falls_back_to_first_open(self):
        # nothing running, open steps, empty ready set (a forward after: chain): serial fallback, never stuck
        t = prog(step("S1", "after:S2"), step("S2", "after:S1"))
        steps = common.parse_tasks(t)
        self.assertEqual([s.id for s in schedule.ready(t)], ["S1"])
        self.assertTrue(schedule.dependencies(steps)["S1"] == set())

    def test_parallel_next_steps(self):
        t = DIAMOND.replace("- [ ] **S1**", "- [x] **S1**")
        self.assertEqual([s.id for s in schedule.next_steps(t, parallel=2)], ["S2", "S3"])
        self.assertEqual([s.id for s in schedule.next_steps(t, parallel=2, running=["S2"])], ["S3"])
        self.assertEqual([s.id for s in schedule.next_steps(t, parallel=4, policy_max=2, policy_busy=1)], ["S2"])
        self.assertEqual([s.id for s in schedule.next_steps(t, parallel="auto")], ["S2", "S3"])
        self.assertEqual([s.id for s in schedule.next_steps(t, parallel="auto", policy_max=2, policy_busy=1)], ["S2"])

    def test_more_than_eight(self):
        many = prog(*[step("S%d" % n, "par") for n in range(1, 101)])
        self.assertEqual(len(schedule.next_steps(many, parallel="auto")), 100)
        self.assertEqual(len(schedule.next_steps(many, parallel=12)), 12)
        self.assertEqual(len(schedule.next_steps(many, parallel=99)), 64)
        self.assertEqual(len(schedule.ready(many)), 64)


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        (self.d / "loopster" / ".state" / "serial").mkdir(parents=True)
        self.tasks = self.d / "loopster" / "TASKS.md"
        self.tasks.write_text(prog(step("S1", mark="x"), step("S2", "par"), step("S3", "par"), step("S4", "par")),
                              encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args):
        p = subprocess.run([sys.executable, "-B", str(KIT / "engine" / "schedule.py"), *args],
                           capture_output=True, text=True, encoding="utf-8")
        return p.returncode, p.stdout, p.stderr

    def test_ready_json(self):
        rc, out, _ = self.run_cli("ready", "--tasks", str(self.tasks), "--running", "S2", "--slots", "1", "--json")
        self.assertEqual(rc, 0)
        obj = json.loads(out)
        self.assertEqual(obj["ready"], ["S3"])
        self.assertEqual(obj["slots"], 1)
        self.assertEqual(obj["steps"][0]["kind"], "par")

    def test_ready_parallel_and_policy(self):
        rc, out, _ = self.run_cli("ready", "--tasks", str(self.tasks), "--parallel", "3", "--policy-max", "2",
                                  "--policy-busy", "0", "--json")
        self.assertEqual((rc, json.loads(out)["ready"]), (0, ["S2", "S3"]))

    def test_ready_auto(self):
        for args in (["--parallel", "auto"], ["--slots", "auto"]):
            rc, out, _ = self.run_cli("ready", "--tasks", str(self.tasks), *args, "--running", "S2", "--json")
            obj = json.loads(out)
            self.assertEqual((rc, obj["ready"], obj["slots"]), (0, ["S3", "S4"], 2), args)
        rc, out, _ = self.run_cli("ready", "--tasks", str(self.tasks), "--parallel", "auto", "--policy-max", "1", "--json")
        self.assertEqual((rc, json.loads(out)["ready"]), (0, ["S2"]))
        self.assertEqual(self.run_cli("ready", "--tasks", str(self.tasks), "--parallel", "many")[0], common.USAGE)

    def test_serial_dir_default_next_to_tasks(self):
        (self.d / "loopster" / ".state" / "serial" / "S2").write_text("", encoding="utf-8")
        rc, out, _ = self.run_cli("ready", "--tasks", str(self.tasks), "--slots", "4", "--json")
        self.assertEqual(json.loads(out)["ready"], ["S2"])

    def test_text_output(self):
        rc, out, _ = self.run_cli("ready", "--tasks", str(self.tasks), "--slots", "2")
        self.assertEqual((rc, out.split()), (0, ["S2", "S3"]))

    def test_usage_errors(self):
        self.assertEqual(self.run_cli("ready", "--tasks", str(self.d / "missing.md"), "--json")[0], common.USAGE)
        self.assertEqual(self.run_cli("ready", "--tasks", str(self.tasks), "--running", "bad id", "--json")[0],
                         common.USAGE)
        self.assertEqual(self.run_cli("nosuch")[0], common.USAGE)

    def test_in_process_main(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = schedule.main(["ready", "--tasks", str(self.tasks), "--slots", "1", "--json"])
        self.assertEqual((rc, json.loads(buf.getvalue())["ready"]), (0, ["S2"]))


class BlockedReady(unittest.TestCase):
    """§ 14.5 (S009): `ready(blocked=…)` / `--blocked` leave out the blocked steps and every step that depends on
    one; the safety net never returns a blocked or held-up step."""
    TEXT = prog(step("S1", "par"), step("S2", "after:S1"), step("S3", "par"), step("S4", "after:S2"), step("S5"))

    def test_blocked_and_dependents_left_out(self):
        self.assertEqual(ready(self.TEXT), ["S1", "S3"])
        self.assertEqual(ready(self.TEXT, blocked=["S1"]), ["S3"])

    def test_without_blocked_unchanged(self):
        self.assertEqual(ready(self.TEXT, blocked=[]), ready(self.TEXT))

    def test_safety_net_skips_blocked_and_held(self):
        text = prog(step("S1", "par"), step("S2", "after:S1"), step("S3", "par", mark="x"))
        self.assertEqual(ready(text, blocked=["S1"]), [])
        self.assertEqual(ready(text), ["S1"])

    def test_unknown_blocked_id_ignored(self):
        self.assertEqual(ready(self.TEXT, blocked=["S99"]), ["S1", "S3"])

    def test_cli_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            t = Path(d) / "TASKS.md"
            t.write_text(self.TEXT, encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = schedule.main(["ready", "--tasks", str(t), "--parallel", "4", "--blocked", "S1", "--json"])
            self.assertEqual((rc, json.loads(buf.getvalue())["ready"]), (0, ["S3"]))
            self.assertEqual(json.loads(buf.getvalue())["blocked"], ["S1"])
            self.assertEqual(schedule.main(["ready", "--tasks", str(t), "--blocked", "bad id"]), common.USAGE)


if __name__ == "__main__":
    unittest.main()
