"""OWNER-UX § 6i: one definition of work time (kit/engine/worktime.py), the invariant "parent = sum of its
children, to the second" over the shared fixtures (worktime_cases.json, also run by worktime.test.mjs)."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))   # kit/

from engine import worktime   # noqa: E402

with open(os.path.join(HERE, "worktime_cases.json"), encoding="utf-8") as f:
    CASES = json.load(f)["cases"]


class WorkTimeTest(unittest.TestCase):
    def test_cases(self):
        for c in CASES:
            with self.subTest(c["name"]):
                r = worktime.program(c["steps"], c["now"])
                self.assertEqual(r["steps"], c["expect"]["steps"])
                self.assertEqual(r["topics"][:len(c["expect"]["topics"])], c["expect"]["topics"])
                self.assertEqual(r["program"], c["expect"]["program"])
                self.assertEqual(worktime.wall(
                    [s for st in c["steps"] for s in st.get("spans") or []], c["now"]), c["expect"]["wall"])

    def test_invariant_parent_is_sum_of_children(self):
        from engine import nesting
        for c in CASES:
            with self.subTest(c["name"]):
                r = worktime.program(c["steps"], c["now"])
                par = nesting.parents(s["id"] for s in c["steps"])
                kids = nesting.children(par)
                for s in c["steps"]:
                    own = worktime.step_secs(s.get("secs"), s.get("run_started"), c["now"])
                    self.assertEqual(r["steps"][s["id"]], own + sum(r["steps"][k] for k in kids.get(s["id"], [])))
                self.assertEqual(r["program"], sum(r["topics"]))
                self.assertEqual(sum(r["steps"][s["id"]] for s in c["steps"] if not par[s["id"]]), r["program"])
                self.assertEqual(worktime.build([r["program"], 5]), r["program"] + 5)

    def test_step_secs(self):
        self.assertEqual(worktime.step_secs(None), 0)
        self.assertEqual(worktime.step_secs(59.5), 60)   # whole seconds per step, so sums stay exact
        self.assertEqual(worktime.step_secs(10, 100, 130), 40)
        self.assertEqual(worktime.step_secs(10, 200, 130), 10)   # a start in the future counts 0
        self.assertEqual(worktime.wall([], 10), 0)

    def test_tree_rows_carry_run_started_and_spans(self):
        import tempfile
        sys.path.insert(0, os.path.join(os.path.dirname(HERE)))
        import model
        with tempfile.TemporaryDirectory() as tmp:
            loop = os.path.join(tmp, "loopster")
            os.makedirs(os.path.join(loop, ".state"))
            with open(os.path.join(loop, "TASKS.md"), "w", encoding="utf-8") as f:
                f.write("<!-- program: demo -->\n# t\n\n## T1 — a\n\n- [x] **S001** one.\n- [ ] **S002** two.\n")
            with open(os.path.join(loop, "metrics.jsonl"), "w", encoding="utf-8") as f:
                f.write(json.dumps({"program": "demo", "step": "S001", "outcome": "done", "secs": 60,
                                    "started": 1000, "ended": 1060}) + "\n")
                f.write(json.dumps({"program": "demo", "step": "S002", "outcome": "handoff", "secs": 30,
                                    "started": 1100, "ended": 1130}) + "\n")
            with open(os.path.join(loop, ".state", "current"), "w", encoding="utf-8") as f:
                f.write("program=demo\nstep=S002\nrung=opus-high\nattempt=2\nstarted=1200\n")
            t = model.build_tree(loop, runner_active=True)
            rows = {r["id"]: r for ph in t["programs"][-1]["phases"] for r in ph["steps"]}
            self.assertIsNone(rows["S001"]["run_started"])
            self.assertEqual(rows["S001"]["spans"], [[1000, 1060]])
            self.assertEqual(rows["S002"]["run_started"], 1200)
            self.assertEqual(rows["S002"]["spans"], [[1100, 1130], [1200, None]])
            fig = t["programs"][-1]["figures"]
            self.assertEqual(fig["work_secs"], 90)   # finished totals, by the one rule
            self.assertEqual(fig["wall_secs"], 90)


if __name__ == "__main__":
    unittest.main()
