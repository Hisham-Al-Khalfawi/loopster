"""Nested steps (OWNER-UX § 6h, 4.5 S004): kit/engine/nesting.py on the shared cases of nesting_cases.json (the
node test nest.test.mjs runs kit/web/nest.js on the same file), the tree API's `parent` field and the rule's
agreement with deps.py `_dx_base`."""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT))
from engine import nesting  # noqa: E402
from engine import deps  # noqa: E402

CASES = json.loads((HERE / "nesting_cases.json").read_text(encoding="utf-8"))["cases"]


class SharedCasesTest(unittest.TestCase):
    def test_every_case(self):
        self.assertGreaterEqual(len(CASES), 12)
        for c in CASES:
            with self.subTest(case=c["name"]):
                par = nesting.parents(c["ids"])
                self.assertEqual({k: v for k, v in par.items() if v}, c["parents"])
                for sid in c["ids"]:
                    self.assertEqual(nesting.parent_of(sid, c["ids"]), c["parents"].get(sid))
                for sid, want in (c.get("paths") or {}).items():
                    self.assertEqual(nesting.path_text(sid, par), want)

    def test_owner_examples(self):
        ids = ["S013", "S013y", "S013y1", "S028", "S028a", "S028dx", "S0281", "S002a"]
        par = nesting.parents(ids)
        self.assertEqual(par["S028a"], "S028")
        self.assertEqual(par["S028dx"], "S028")
        self.assertEqual(par["S013y1"], "S013y")
        self.assertIsNone(par["S0281"])
        self.assertIsNone(par["S002a"])      # its parent is not in this program
        self.assertEqual(nesting.depth("S013y1", par), 2)
        self.assertEqual(nesting.children(par)["S028"], ["S028a", "S028dx"])

    def test_agrees_with_deps_dx_base(self):
        for c in CASES:
            par = nesting.parents(c["ids"])
            for sid in c["ids"]:
                base = deps._dx_base(sid)
                if base and base in par:   # S028dx under S028 (or under S028d when that step exists)
                    self.assertIn(par[sid], (base, base + "d"), sid)


class TreeParentFieldTest(unittest.TestCase):
    def test_step_rows_carry_parent(self):
        import tempfile
        import shutil
        sys.path.insert(0, str(KIT / "web"))
        import model
        d = Path(tempfile.mkdtemp())
        try:
            loop = d / "loopster"
            loop.mkdir()
            (loop / "TASKS.md").write_text(
                "<!-- program: nest-fixture -->\n# T\n\n## T1 — One\n\n"
                "- [x] **S001** {rung:opus-low est:5m tok:1M} a.\n"
                "- [ ] **S001a** {rung:opus-low est:5m tok:1M} b.\n"
                "- [ ] **S0011** {rung:opus-low est:5m tok:1M} c.\n\n## T2 — Two\n\n"
                "- [ ] **S001a1** {rung:opus-low est:5m tok:1M} d.\n", encoding="utf-8")
            tree = model.build_tree(str(loop), runner_active=False, now=0)
            rows = {s["id"]: s for p in tree["programs"] for ph in p["phases"] for s in ph["steps"]}
            self.assertEqual(rows["S001a"]["parent"], "S001")
            self.assertEqual(rows["S001a1"]["parent"], "S001a")
            self.assertIsNone(rows["S0011"]["parent"])
            self.assertIsNone(rows["S001"]["parent"])
            import server as web_server
            self.assertIn("parent", web_server.STEP_FIELDS)
            self.assertLess(web_server.STEP_FIELDS.index("parent"), web_server.STEP_FIELDS.index("read_secs"))
        finally:
            shutil.rmtree(d)


if __name__ == "__main__":
    unittest.main()
