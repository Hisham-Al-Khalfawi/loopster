"""Step state dots and parent triangles (OWNER-UX § 6l, 4.5 S007): kit/engine/stepstate.py on the shared cases of
stepstate_cases.json (the node test stepstate.test.mjs runs kit/web/stepstate.js on the same file)."""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT))
from engine import stepstate  # noqa: E402

CASES = json.loads((HERE / "stepstate_cases.json").read_text(encoding="utf-8"))


class StepStateTest(unittest.TestCase):
    def test_every_state(self):
        keys = set()
        for c in CASES["states"]:
            with self.subTest(case=c["name"]):
                got = stepstate.step_state(c["in"])
                self.assertEqual(got["key"], c["key"])
                self.assertEqual(got["text"], c["text"])
                keys.add(got["key"])
        self.assertEqual(keys, set(stepstate.KEYS))

    def test_every_precedence_pair(self):
        for c in CASES["rollups"]:
            with self.subTest(case=c["name"]):
                self.assertEqual(stepstate.rollup(c["in"]), c["key"])
        order = ["halt", "retry", "run"]
        for i, hi in enumerate(order):
            for lo in order[i + 1:] + ["done", "todo"]:
                self.assertEqual(stepstate.rollup([lo, hi]), hi, (hi, lo))
                self.assertEqual(stepstate.rollup([hi, lo]), hi, (hi, lo))

    def test_three_levels(self):
        for c in CASES["trees"]:
            with self.subTest(case=c["name"]):
                got = stepstate.tree_rollup(c["steps"], c["parents"])
                self.assertEqual(got, c["want"])

    def test_bad_input_is_not_started(self):
        self.assertEqual(stepstate.step_state(None)["key"], "todo")
        self.assertEqual(stepstate.step_state({"state": "pending", "attempts": "x"})["key"], "todo")
        self.assertEqual(stepstate.rollup(["odd"]), "todo")


if __name__ == "__main__":
    unittest.main()
