"""Nested steps and live counters in the terminal (OWNER-UX §§ 6h, 6i; 4.9 S003): `status.py --steps` and
`dashboard.py` indent sub-steps under their parents, and a parent's work time is the sum of its own attempts and
its sub-steps', running attempts included, the invariant checked over the 4.4 fixtures (worktime_cases.json)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(KIT / "engine"))
import nesting  # noqa: E402
import worktime  # noqa: E402
import status as S  # noqa: E402
import dashboard as D  # noqa: E402

CASES = json.loads((HERE / "worktime_cases.json").read_text(encoding="utf-8"))["cases"]


def tree_of(case):
    return {"ids": [s["id"] for s in case["steps"]],
            "secs": {s["id"]: s["secs"] for s in case["steps"] if s.get("secs")},
            "running": {s["id"]: s["run_started"] for s in case["steps"] if s.get("run_started")}}


class InvariantTests(unittest.TestCase):
    def test_live_totals_match_the_fixtures(self):
        for c in CASES:
            with self.subTest(c["name"]):
                self.assertEqual(worktime.live_totals(tree_of(c), c["now"]), c["expect"]["steps"])

    def test_parent_is_own_plus_children_at_every_second(self):
        for c in CASES:
            t = tree_of(c)
            par = nesting.parents(t["ids"])
            kids = nesting.children(par)
            for now in (c["now"], c["now"] + 1, c["now"] + 61):
                with self.subTest(c["name"], now=now):
                    tot = worktime.live_totals(t, now)
                    for sid in t["ids"]:
                        own = worktime.step_secs(t["secs"].get(sid), t["running"].get(sid), now)
                        self.assertEqual(tot[sid], own + sum(tot[k] for k in kids.get(sid, [])))


class TreeOrderTests(unittest.TestCase):
    def test_children_follow_their_parents(self):
        ids = ["S013", "S013y", "S013y1", "S014", "S028", "S028a", "S028dx", "S0281"]
        par = nesting.parents(ids)
        # a finish-order subset: children done before the parent still sit under it
        self.assertEqual(nesting.tree_order(["S013y1", "S014", "S013y", "S013", "S0281"], par),
                         [("S014", 0), ("S013", 0), ("S013y", 1), ("S013y1", 2), ("S0281", 0)])
        # a missing middle level: the grandchild sits one level under the nearest shown ancestor
        self.assertEqual(nesting.tree_order(["S013", "S013y1", "S028dx", "S028a"], par),
                         [("S013", 0), ("S013y1", 1), ("S028dx", 0), ("S028a", 0)])
        self.assertEqual(nesting.tree_order([], par), [])


NOW = 100000


def nested_data():
    return {"program": "p", "generated": NOW, "runner_active": True, "archived": False, "wait": None,
            "steps_done": 2, "steps_total": 6, "progress_steps": 0.33, "build": {},
            "done_steps": [{"id": "S028a", "name": "Child A", "outcome": "done"},
                           {"id": "S027", "name": "Before", "outcome": "done"}],
            "current": {"id": "S028b", "name": "Child B", "rung": "opus-high", "attempt": 1,
                        "elapsed": 120, "est_secs": 600, "started": NOW - 120},
            "running": [], "remaining_list": [
                {"id": "S028", "name": "Parent", "rung": "opus-high", "est_secs": 600},
                {"id": "S028c", "name": "Child C", "rung": "opus-high", "est_secs": 600},
                {"id": "S029", "name": "After", "rung": "opus-high", "est_secs": 600}],
            "tree": {"ids": ["S027", "S028", "S028a", "S028b", "S028c", "S029"],
                     "secs": {"S027": 300, "S028": 60, "S028a": 600, "S028b": 180},
                     "running": {"S028b": NOW - 120}}}


class StatusStepsTreeTests(unittest.TestCase):
    def test_indented_tree_with_live_parent_total(self):
        text = S.render_steps(nested_data())
        lines = text.splitlines()
        rem = lines[lines.index(next(ln for ln in lines if ln.startswith("- **Remaining:**"))) + 1:]
        # S028 = 60 own + 600 (S028a) + 180 + 120 running (S028b) + 0 (S028c) = 960 s = 16m
        self.assertEqual(rem[0], "  - S028 — Parent (opus · high, ~10m) · work 16m with 3 sub-steps, live [run]")
        self.assertEqual(rem[1], "    - S028c — Child C (opus · high, ~10m) [todo]")
        self.assertEqual(rem[2], "  - S029 — After (opus · high, ~10m) [todo]")
        self.assertIn("- **Running:** S028 › S028b — Child B", text)
        self.assertIn("  - S028a — Child A [done]", text)   # its parent is not in the Done list: top level
        self.assertRegex(text, r"- \*\*Work time:\*\* .*live at \d\d:\d\d")
        # a minute later every ancestor of the running step has moved by the same minute
        ti = S.tree_info(nested_data(), NOW + 60)
        self.assertEqual(ti["totals"]["S028"], 1020)

    def test_flat_without_sub_steps(self):
        d = nested_data()
        d["tree"]["ids"] = ["S027", "S029"]
        self.assertIsNone(S.tree_info(d))
        self.assertNotIn("Work time", S.render_steps(d))


class DashboardTreeTests(unittest.TestCase):
    def setUp(self):
        self.saved = (D.USE_COLOR, D.STEP_PAINT)
        D.USE_COLOR, D.STEP_PAINT = False, None

    def tearDown(self):
        D.USE_COLOR, D.STEP_PAINT = self.saved

    def test_pending_rows_nest_and_parent_ticks(self):
        st = nested_data()
        items = [dict(x) for x in st["remaining_list"]]
        rows = [ln for ln in D.pending_lines(items, 140, None, lambda s: s, tree=st["tree"], now=NOW,
                                             current=st["current"]) if "S02" in ln]
        self.assertTrue(rows[0].startswith("  S028 ") and rows[0].endswith("· work 00:16:00 (3 sub-steps, live) [run]"), rows)
        self.assertTrue(rows[1].startswith("    S028c "), rows)
        later = [ln for ln in D.pending_lines(items, 140, None, lambda s: s, tree=st["tree"], now=NOW + 60) if "S028 " in ln]
        self.assertIn("work 00:17:00", later[0])

    def test_finished_rows_nest(self):
        st = nested_data()
        st["done_steps"] = [{"id": "S028a", "name": "Child A"}, {"id": "S028", "name": "Parent"}]
        rows = D.finished_lines(st, NOW, lambda s: "", room=120)
        self.assertTrue(rows[0].startswith("S028 · Parent") and rows[0].endswith("work 00:16:00 (3 sub-steps, live) [run]"), rows)
        self.assertEqual(rows[1], "  S028a · Child A [done]")


def fixture(root):
    loop = root / "loopster"
    loop.mkdir()
    for f in ("status.py", "metrics.py", "os_compat.py", "config.py"):
        (loop / f).write_bytes((KIT / f).read_bytes())
    (loop / "engine").symlink_to(KIT / "engine")
    (loop / "TASKS.md").write_text(
        "<!-- program: demo -->\n# Loopster tasks — demo\n\n## T1 — One\n\n"
        "- [x] **S001** {rung:opus-medium est:5m} First. Verify: true.\n"
        "- [ ] **S002** {rung:opus-medium est:5m} Second. Verify: true.\n"
        "- [ ] **S002a** {rung:opus-medium est:5m} Second, part a. Verify: true.\n"
        "- [ ] **S002a1** {rung:opus-medium est:5m} Second, part a1. Verify: true.\n"
        "- [ ] **S003** {rung:opus-medium est:5m} Third. Verify: true.\n", encoding="utf-8")
    (loop / "PROGRESS.md").write_text("# progress\n", encoding="utf-8")
    return loop


class StatusCliTreeTests(unittest.TestCase):
    def test_steps_prints_the_indented_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            loop = fixture(Path(tmp))
            e = {k: v for k, v in os.environ.items() if k not in ("NO_COLOR", "FORCE_COLOR")}
            p = subprocess.run([sys.executable, "-B", str(loop / "status.py"), "--steps"],
                               capture_output=True, text=True, env=e, cwd=tmp, timeout=60)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertRegex(p.stdout, r"\n  - S002 — Second \(.*\) · work 0s with 1 sub-step \[todo\]\n"
                                       r"    - S002a — .* · work 0s with 1 sub-step \[todo\]\n"
                                       r"      - S002a1 — .*\[todo\]\n  - S003 — ")


if __name__ == "__main__":
    unittest.main()
