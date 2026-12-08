"""Dependency graph kit/engine/deps.py (FEATURES § 14.1, S003): barriers, `par`, `after:`, diagnose steps that
inherit, old `Dependents:` lines, deferred and blocked dependencies, reduced edges, the JSON shape, the CLI, the
150-step speed budget, and that schedule.py's 4.1 ready set is unchanged for programs without dx steps."""
import json
import random
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT / "engine"))
import common  # noqa: E402
import deps  # noqa: E402
import schedule  # noqa: E402

HEAD = "<!-- program: t -->\n# Loop tasks — t\n\n## Context loading\n- none\n\n## T1 — work\n\n"


def step(sid, extra="", mark=" ", body=None, notes=()):
    tag = "{rung:opus-medium est:7m tok:2M" + (" " + extra if extra else "") + "}"
    line = f"- [{mark}] **{sid}** {tag} {body or 'Do ' + sid + '.'} Verify: `true`\n"
    return line + "".join(f"  - {n}\n" for n in notes)


def prog(*lines):
    return HEAD + "".join(lines)


class Barriers(unittest.TestCase):
    def setUp(self):
        self.g = deps.Graph(prog(step("S1"), step("S2"), step("S3", "par"), step("S4")))

    def test_kinds(self):
        self.assertEqual([self.g.kind(s) for s in ("S1", "S2", "S3", "S4")], ["barrier", "barrier", "par", "barrier"])

    def test_barrier_depends_on_every_earlier_step(self):
        self.assertEqual(self.g.depends_on("S4"), ["S1", "S2", "S3"])
        self.assertEqual(self.g.depends_on("S1"), [])

    def test_every_later_step_depends_on_a_barrier(self):
        self.assertEqual(self.g.dependents("S1"), ["S2", "S3", "S4"])
        self.assertEqual(self.g.dependents("S2"), ["S3", "S4"])

    def test_reduced_barrier_lists_previous_barrier_and_steps_after_it(self):
        self.assertEqual(self.g.deps("S4"), ["S2", "S3"])
        self.assertEqual(self.g.deps("S2"), ["S1"])
        self.assertEqual(self.g.deps("S1"), [])

    def test_serial_mark_makes_a_barrier(self):
        g = deps.Graph(prog(step("S1"), step("S2", "par"), step("S3", "par")), serial={"S2"})
        self.assertEqual(g.kind("S2"), "barrier")
        self.assertEqual(g.depends_on("S3"), ["S1", "S2"])


class ParAndAfter(unittest.TestCase):
    def setUp(self):
        self.g = deps.Graph(prog(step("S1"), step("S2", "par"), step("S3", "par"), step("S4", "after:S2"),
                                 step("S5", "after:S9,S6"), step("S6", "after:S4,S3")))

    def test_par_depends_on_nearest_barrier(self):
        self.assertEqual(self.g.depends_on("S3"), ["S1"])
        self.assertEqual(self.g.deps("S3"), ["S1"])

    def test_after_names_plus_barrier(self):
        self.assertEqual(self.g.deps("S4"), ["S1", "S2"])
        self.assertEqual(self.g.depends_on("S6"), ["S1", "S2", "S3", "S4"])

    def test_unknown_and_later_after_ids_ignored(self):
        self.assertEqual(self.g.depends_on("S5"), ["S1"])

    def test_dependents_transitive_in_file_order(self):
        self.assertEqual(self.g.dependents("S2"), ["S4", "S6"])
        self.assertEqual(self.g.dependents("S5"), [])

    def test_par_without_barrier(self):
        g = deps.Graph(prog(step("S1", "par"), step("S2", "after:S1")))
        self.assertEqual((g.depends_on("S1"), g.depends_on("S2")), ([], ["S1"]))


class DiagnoseSteps(unittest.TestCase):
    def test_dx_inherits_after_and_base_waits_for_it(self):
        g = deps.Graph(prog(step("S1"), step("S2", "par"), step("S3", "par"),
                            "- [ ] **S4dx** {rung:opus-high est:30m tok:4M} Diagnose S4. Verify: `true`\n",
                            step("S4", "after:S2"), step("S5", "after:S4"), step("S6", "after:S3")))
        self.assertEqual(g.kind("S4dx"), "after")
        self.assertEqual(g.depends_on("S4dx"), ["S1", "S2"])
        self.assertEqual(g.depends_on("S4"), ["S1", "S2", "S4dx"])
        self.assertIn("S4dx", g.depends_on("S5"))
        self.assertNotIn("S4dx", g.depends_on("S6"))
        self.assertEqual(g.dependents("S4dx"), ["S4", "S5"])

    def test_dx_of_a_barrier_is_a_barrier(self):
        g = deps.Graph(prog(step("S1"), step("S2", "par"), "- [ ] **S3dx** {rung:opus-high} Diagnose.\n", step("S3")))
        self.assertEqual(g.kind("S3dx"), "barrier")
        self.assertEqual(g.depends_on("S3dx"), ["S1", "S2"])
        self.assertEqual(g.depends_on("S3"), ["S1", "S2", "S3dx"])

    def test_dx_without_its_step_is_a_barrier(self):
        g = deps.Graph(prog(step("S1", "par"), "- [ ] **S9dx** {rung:opus-high} Diagnose.\n", step("S2", "par")))
        self.assertEqual(g.kind("S9dx"), "barrier")
        self.assertEqual(g.depends_on("S2"), ["S1", "S9dx"])

    def test_dx_with_own_tag_keeps_it(self):
        g = deps.Graph(prog(step("S1"), step("S2", "par"), "- [ ] **S3dx** {rung:opus-high par} Diagnose.\n",
                            step("S3", "after:S2")))
        self.assertEqual(g.kind("S3dx"), "par")
        self.assertEqual(g.depends_on("S3dx"), ["S1"])


class DependentsLines(unittest.TestCase):
    def test_old_dependents_line_adds_edges(self):
        g = deps.Graph(prog(step("S1"), step("S2", "par", notes=("Dependents: S4, S0, S99",)), step("S3", "par"),
                            step("S4", "par")))
        self.assertEqual(g.depends_on("S4"), ["S1", "S2"])
        self.assertEqual(g.deps("S4"), ["S1", "S2"])
        self.assertEqual(g.dependents("S2"), ["S4"])

    def test_dependents_none(self):
        g = deps.Graph(prog(step("S1", "par", notes=("Dependents: none",)), step("S2", "par")))
        self.assertEqual(g.dependents("S1"), [])


class States(unittest.TestCase):
    TEXT = prog(step("S1", mark="x"), step("S2", "par", mark="~"), step("S3", "par"), step("S4", "after:S2"),
                step("S5", "after:S3"), step("S6", "par"), step("S7", "after:S6"))

    def test_deferred_dependency_is_never_ready(self):
        g = deps.Graph(self.TEXT)
        self.assertEqual(g.ready(), ["S3", "S6"])
        self.assertEqual(g.held_by("S4"), ["S2"])

    def test_blocked_and_its_dependents_are_skipped(self):
        g = deps.Graph(self.TEXT)
        self.assertEqual(g.ready(blocked=["S3"]), ["S6"])
        self.assertEqual(g.held_by("S5", blocked=["S3"]), ["S3"])
        self.assertEqual(g.held_by("S7", blocked=["S3"]), [])

    def test_running_is_not_ready(self):
        self.assertEqual(deps.Graph(self.TEXT).ready(blocked=["S3"], running=["S6"]), [])

    def test_barriers_block_skip_ahead(self):
        g = deps.Graph(prog(step("S1", mark="x"), step("S2"), step("S3"), step("S4", "par")))
        self.assertEqual(g.ready(blocked=["S2"]), [])

    def test_json_states_and_shape(self):
        obj = deps.Graph(self.TEXT).to_json(blocked=["S3"], running=["S6"])
        self.assertEqual(obj["program"], "t")
        st = {s["id"]: s["state"] for s in obj["steps"]}
        self.assertEqual(st, {"S1": "done", "S2": "deferred", "S3": "blocked", "S4": "waiting", "S5": "waiting",
                              "S6": "running", "S7": "waiting"})
        s4 = next(s for s in obj["steps"] if s["id"] == "S4")
        self.assertEqual(set(s4), {"id", "title", "section", "line", "mark", "kind", "after", "runs_alone", "deps",
                                   "state", "held_by"})
        self.assertEqual((s4["kind"], s4["after"], s4["deps"], s4["held_by"], s4["section"], s4["mark"]),
                         ("after", ["S2"], ["S1", "S2"], ["S2"], "T1 — work", " "))
        self.assertIn(["S2", "S4"], obj["edges"])
        self.assertEqual((obj["blocked"], obj["running"]), (["S3"], ["S6"]))
        self.assertTrue(next(s for s in obj["steps"] if s["id"] == "S1")["runs_alone"])
        json.dumps(obj)

    def test_ready_state_in_json(self):
        st = {s["id"]: s["state"] for s in deps.Graph(self.TEXT).to_json()["steps"]}
        self.assertEqual((st["S3"], st["S6"], st["S7"]), ("ready", "ready", "waiting"))

    def test_title(self):
        long = "Word " * 40
        g = deps.Graph(prog("- [ ] **S1** [F§14] {rung:opus-high} Build `deps.py` now. Verify: `true`\n",
                            step("S2", body=long),
                            "- [ ] **S3** {rung:opus-high} Set up the database: `a. b` Files: app/db.py. Verify: true\n"))
        t = {s["id"]: s["title"] for s in g.to_json()["steps"]}
        # S024: the Files: / Verify: trailers are not part of the title (problems, deps tree, map, web banner)
        self.assertEqual(t["S1"], "Build `deps.py` now")
        self.assertEqual(t["S3"], "Set up the database: `a. b`")
        self.assertLessEqual(len(t["S2"]), 100)
        self.assertTrue(t["S2"].endswith("…"))


class UnknownIds(unittest.TestCase):
    def test_queries_on_unknown_ids_are_empty(self):
        g = deps.Graph(prog(step("S1"), step("S2", "par")))
        self.assertEqual((g.depends_on("S9"), g.dependents("S9"), g.deps("S9"), g.held_by("S9")), ([], [], [], []))
        self.assertIsNone(g.kind("S9"))
        self.assertEqual(g.ready(blocked=["S9"], running=["S8"]), ["S1"])

    def test_empty_text(self):
        g = deps.Graph("")
        self.assertEqual((g.ready(), g.to_json()["steps"], g.to_json()["edges"]), ([], [], []))


class Speed(unittest.TestCase):
    def test_150_steps(self):
        rnd = random.Random(7)
        lines = []
        for i in range(1, 151):
            if i % 25 == 1:
                lines.append(step(f"S{i}"))
            else:
                prev = [f"S{j}" for j in rnd.sample(range(max(1, i - 10), i), min(2, i - 1))]
                lines.append(step(f"S{i}", "after:" + ",".join(prev), mark="x" if i < 40 else " "))
        text = prog(*lines)
        t0 = time.perf_counter()
        g = deps.Graph(text)
        for i in range(1, 151):
            g.depends_on(f"S{i}")
            g.dependents(f"S{i}")
        g.ready(blocked=["S45"])
        obj = g.to_json(blocked=["S45"])
        elapsed = time.perf_counter() - t0
        self.assertEqual(len(obj["steps"]), 150)
        self.assertLess(elapsed, 0.25, f"150 steps took {elapsed:.3f}s (budget 50 ms, margin for a loaded machine)")


def ready_41(text, running=(), slots=8, serial=()):
    """schedule.ready as kit 4.1 computed it (its own dependencies()): the reference for "unchanged"."""
    steps = common.parse_tasks(text)
    serial, running = set(serial), set(running)
    dep, earlier, barrier = {}, [], None
    for s in steps:
        k = schedule.kind(s, serial)
        if k == "barrier":
            d, barrier = set(earlier), s.id
        else:
            d = {barrier} if barrier else set()
            if k == "after":
                d |= {a for a in s.tag["after"] if a in set(earlier)}
        dep[s.id] = d
        earlier.append(s.id)
    mark = {s.id: s.mark for s in steps}
    out = []
    for s in steps:
        if s.mark != " " or s.id in running or (schedule.kind(s, serial) == "barrier" and running):
            continue
        if all(mark.get(d) in ("x", "~") for d in dep[s.id]):
            out.append(s.id)
            if len(out) >= slots:
                break
    if not out and not running:
        first = common.first_open(steps)
        out = [first.id] if first else []
    return out


class ScheduleUnchanged(unittest.TestCase):
    def test_random_programs_without_dx(self):
        rnd = random.Random(41)
        for _ in range(200):
            n = rnd.randint(1, 14)
            lines = []
            for i in range(1, n + 1):
                r = rnd.random()
                extra = "" if r < 0.25 else "par" if r < 0.5 else "after:" + ",".join(
                    f"S{rnd.randint(1, n + 2)}" for _ in range(rnd.randint(1, 3)))
                lines.append(step(f"S{i}", extra, mark=rnd.choice(" " * 4 + "x~")))
            text = prog(*lines)
            ids = [f"S{i}" for i in range(1, n + 1)]
            running = rnd.sample(ids, rnd.randint(0, min(2, n)))
            serial = set(rnd.sample(ids, rnd.randint(0, 1)))
            n_slots = rnd.randint(1, 8)
            got = [s.id for s in schedule.ready(text, running=running, slots=n_slots, serial=serial)]
            self.assertEqual(got, ready_41(text, running=running, slots=n_slots, serial=serial), text)

    def test_schedule_takes_dx_edges_from_deps(self):
        text = prog(step("S1", mark="x"), step("S2", "par"), "- [ ] **S3dx** {rung:opus-high} Diagnose.\n",
                    step("S3", "after:S2"))
        self.assertIn("S3dx", schedule.dependencies(common.parse_tasks(text))["S3"])


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        (d / "loopster" / ".state" / "serial").mkdir(parents=True)
        self.tasks = d / "loopster" / "TASKS.md"
        self.tasks.write_text(prog(step("S1", mark="x"), step("S2", "par"), step("S3", "after:S2"),
                                   step("S4", "par")), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args):
        p = subprocess.run([sys.executable, "-B", str(KIT / "engine" / "deps.py"), *args],
                           capture_output=True, text=True, encoding="utf-8")
        return p.returncode, p.stdout, p.stderr

    def test_graph_json(self):
        t0 = time.perf_counter()
        rc, out, _ = self.run_cli("graph", "--tasks", str(self.tasks), "--blocked", "S2", "--json")
        self.assertLess(time.perf_counter() - t0, 3.0)
        self.assertEqual(rc, 0)
        obj = json.loads(out)
        self.assertEqual(obj["blocked"], ["S2"])
        self.assertEqual({s["id"]: s["state"] for s in obj["steps"]}["S3"], "waiting")

    def test_dependents_and_ready_text(self):
        self.assertEqual(self.run_cli("dependents", "--tasks", str(self.tasks), "--step", "S2")[1].split(), ["S3"])
        rc, out, _ = self.run_cli("ready", "--tasks", str(self.tasks), "--blocked", "S2")
        self.assertEqual((rc, out.split()), (0, ["S4"]))
        rc, out, _ = self.run_cli("ready", "--tasks", str(self.tasks), "--json")
        self.assertEqual(json.loads(out)["ready"], ["S2", "S4"])

    def test_graph_text(self):
        rc, out, _ = self.run_cli("graph", "--tasks", str(self.tasks))
        self.assertEqual(rc, 0)
        self.assertTrue(out.splitlines()[2].startswith("S3"))

    def test_usage_errors(self):
        self.assertEqual(self.run_cli("graph", "--tasks", str(self.tasks) + ".missing")[0], common.USAGE)
        self.assertEqual(self.run_cli("ready", "--tasks", str(self.tasks), "--blocked", "bad id")[0], common.USAGE)
        self.assertEqual(self.run_cli("dependents", "--tasks", str(self.tasks), "--step", "S9")[0], common.USAGE)
        self.assertEqual(self.run_cli("nosuch")[0], common.USAGE)


if __name__ == "__main__":
    unittest.main()
