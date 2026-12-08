"""GET /api/deps scopes (FEATURES § 14.9a E; S023): project, phase, topic and step; the 4.3 answer without
`scope`; edges over the shown set (A → B → C with B outside the topic draws A → C); `outside_deps` and
`outside_dependents`; archived, active, queued and held programs; `limit` and the truncated message; 400 and 404
cases; a title holding markup comes back as plain data; speed. Fixture platforms in a temp dir (test_controls_api)."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "engine"))
sys.path.insert(0, str(HERE))

import server as web_server  # noqa: E402
import test_controls_api as base  # noqa: E402

ACTIVE = """<!-- program: demo -->
# Loop tasks — demo

## Context loading

- `cat loopster/RULES.md`.

## T1 — first

- [x] **S001** {rung:sonnet-high est:5m tok:1M} first step <img src=x onerror=alert(1)>. Verify: true
- [ ] **S002** {rung:sonnet-high est:5m tok:1M par} second step. Verify: true

## T2 — second

- [ ] **S003** {rung:sonnet-high est:5m tok:1M after:S002} third step. Verify: true

## T1b — first again

- [ ] **S004** {rung:sonnet-high est:5m tok:1M after:S003} fourth step. Verify: true
"""

TWO = """<!-- program: %s -->
# Loop tasks — %s

## T1 — one

- [%s] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: true
- [%s] **S002** {rung:sonnet-high est:5m tok:1M} two. Verify: true
"""


def two(slug, mark=" "):
    return TWO % (slug, slug, mark, mark)


class DepsScopeTest(base.ControlsApiBase):
    @classmethod
    def setUpClass(cls):
        cls.kithome = Path(tempfile.mkdtemp(prefix="loopkithome."))
        cls.khpatch = mock.patch.dict(os.environ, {"LOOPSTER_HOME": str(cls.kithome)})
        cls.khpatch.start()
        super().setUpClass()
        loop = cls.new / "loopster"
        (loop / "TASKS.md").write_text(ACTIVE, encoding="utf-8")
        (loop / "queue" / "held").mkdir(parents=True, exist_ok=True)
        (loop / "queue" / "010-other.md").write_text(two("other"), encoding="utf-8")
        (loop / "queue" / "held" / "020-later.md").write_text(two("later"), encoding="utf-8")
        for name, slug in (("2026-11-01-old", "old"), ("2026-12-01-older", "older")):
            arch = loop / "archive" / name
            arch.mkdir(parents=True)
            (arch / "TASKS.md").write_text(two(slug, "x"), encoding="utf-8")
        base.git(cls.new, "add", "-f", "loopster/TASKS.md")
        base.git(cls.new, "commit", "-qm", "fixture steps")

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.khpatch.stop()
        shutil.rmtree(cls.kithome, True)

    def deps(self, query=""):
        return self.request("GET", "/api/deps?p=%s%s" % (self.pid_new, query))

    def test_no_scope_is_the_43_answer(self):
        st, d = self.deps()
        self.assertEqual(st, 200, d)
        self.assertNotIn("scope", d)
        self.assertTrue(all("topic" not in s and "outside_deps" not in s for s in d["steps"]))
        plat = web_server.Platform(str(self.new), [])
        self.assertEqual(json.loads(json.dumps(plat.deps(None))), d)

    def test_phase_scope(self):
        _, plain = self.deps()
        st, d = self.deps("&scope=phase")
        self.assertEqual(st, 200, d)
        self.assertEqual(d["scope"], "phase")
        self.assertEqual([s["topic"] for s in d["steps"]], ["T1", "T1", "T2", "T1b"])
        for s in d["steps"]:
            del s["topic"]
        del d["scope"]
        self.assertEqual(d, plain)
        self.assertIn("<img src=x onerror=alert(1)>", d["steps"][0]["title"])

    def test_topic_scope_edges_over_the_shown_set(self):
        st, d = self.deps("&scope=topic&topic=T1")
        self.assertEqual(st, 200, d)
        self.assertEqual((d["scope"], d["topic"]), ("topic", "T1"))
        self.assertEqual([s["id"] for s in d["steps"]], ["S001", "S002"])
        self.assertEqual(d["edges"], [["S001", "S002"]])
        st, d = self.deps("&scope=topic&topic=T1b")
        self.assertEqual([s["id"] for s in d["steps"]], ["S004"])
        s4 = d["steps"][0]
        self.assertEqual((s4["outside_deps"], s4["outside_dependents"]), (2, 0))   # S001 and S003 not drawn
        self.assertEqual(s4["deps"], [])

    def test_topic_scope_skips_a_hidden_middle_step(self):
        """A → B → C with B outside the drawn set draws A → C, and never the implied A → C past a drawn B."""
        plat = web_server.Platform(str(self.new), [])
        g = plat.deps_model(plat.program(None))[0]
        self.assertEqual(web_server.shown_edges(g, ["S002", "S004"]), [["S002", "S004"]])
        self.assertEqual(web_server.shown_edges(g, ["S001", "S002", "S003", "S004"]),
                         [["S001", "S002"], ["S002", "S003"], ["S003", "S004"]])

    def test_step_scope(self):
        st, d = self.deps("&scope=step&step=S003")
        self.assertEqual(st, 200, d)
        self.assertEqual((d["scope"], d["focus"]), ("step", "S003"))
        self.assertEqual([s["id"] for s in d["steps"]], ["S001", "S002", "S003", "S004"])
        self.assertEqual(d["edges"], [["S001", "S002"], ["S002", "S003"], ["S003", "S004"]])
        self.assertTrue(all(s["outside_deps"] == 0 and s["outside_dependents"] == 0 for s in d["steps"]))
        st, d = self.deps("&scope=step&step=S001&program=q:010-other")
        self.assertEqual([s["id"] for s in d["steps"]], ["S001", "S002"])

    def test_project_scope(self):
        st, d = self.deps("&scope=project")
        self.assertEqual(st, 200, d)
        self.assertEqual(d["scope"], "project")
        rows = [(p["key"], p["slug"], p["kind"], p["held"], p["total"], p["done"]) for p in d["programs"]]
        self.assertEqual(rows, [
            ("a:2026-11-01-old", "old", "archived", False, 2, 2),
            ("a:2026-12-01-older", "older", "archived", False, 2, 2),
            ("active:demo", "demo", "active", False, 4, 1),
            ("q:010-other", "other", "queued", False, 2, 0),
            ("q:020-later", "later", "queued", True, 2, 0)])
        self.assertEqual((d["total"], d["limit"], d["truncated"], d["message"]), (12, 2000, False, None))
        act = d["programs"][2]
        self.assertEqual([s["program"] for s in act["steps"]], ["active:demo"] * 4)
        self.assertEqual([s["topic"] for s in act["steps"]], ["T1", "T1", "T2", "T1b"])
        self.assertTrue(all("problem" in s and "display_state" in s for s in act["steps"]))
        self.assertEqual(d["programs"][0]["steps"][0]["display_state"], "done")
        self.assertEqual(d["programs"][0]["edges"], [["S001", "S002"]])

    def test_project_limit_summarises_the_oldest_archived(self):
        st, d = self.deps("&scope=project&limit=9")
        self.assertEqual(st, 200, d)
        self.assertEqual((d["limit"], d["truncated"]), (9, True))
        self.assertEqual([p["steps"] is None for p in d["programs"]], [True, True, False, False, False])
        self.assertEqual([p["edges"] is None for p in d["programs"]], [True, True, False, False, False])
        self.assertEqual(d["programs"][0]["total"], 2)
        self.assertEqual(d["message"], "Showing the newest 3 programs in full and 2 older ones as summaries.")
        st, d = self.deps("&scope=project&limit=11")
        self.assertEqual([p["steps"] is None for p in d["programs"]], [True, False, False, False, False])
        self.assertEqual(d["message"], "Showing the newest 4 programs in full and 1 older one as summaries.")

    def test_bad_and_unknown(self):
        for q in ("&scope=bogus", "&scope=topic", "&scope=topic&topic=", "&scope=topic&topic=" + "x" * 121,
                  "&scope=topic&topic=a%0Ab", "&scope=step", "&scope=step&step=../x", "&scope=project&limit=0",
                  "&scope=project&limit=5001", "&scope=project&limit=abc", "&scope=step&step=S1&step=S2"):
            self.assertEqual(self.deps(q)[0], 400, q)
        for q in ("&scope=topic&topic=T9", "&scope=step&step=S999", "&scope=phase&program=q:nosuch",
                  "&scope=topic&topic=T1&program=a:nosuch"):
            self.assertEqual(self.deps(q)[0], 404, q)
        self.assertEqual(self.deps("&scope=topic&topic=T1&program=a:2026-12-01-older")[0], 200)


class DepsScopeSpeedTest(unittest.TestCase):
    def test_project_of_20_programs_and_a_150_step_topic(self):
        tmp = Path(tempfile.mkdtemp(prefix="depspeed."))
        try:
            root = base.make_platform(tmp, "big", "3.7")
            loop = root / "loopster"
            steps = "\n".join("- [x] **S%03d** {rung:sonnet-high est:5m tok:1M%s} step %d. Verify: true"
                              % (i, " par" if i % 3 else "", i) for i in range(1, 61))
            for k in range(19):
                arch = loop / "archive" / ("2026-11-%02d-p%d" % (k + 1, k))
                arch.mkdir(parents=True)
                (arch / "TASKS.md").write_text("<!-- program: p%d -->\n# t\n\n## T1 — a\n\n%s\n" % (k, steps), encoding="utf-8")
            big = "\n".join("- [ ] **S%03d** {rung:sonnet-high est:5m tok:1M%s} step %d. Verify: true"
                            % (i, " after:S%03d" % (i - 1) if i > 1 else "", i) for i in range(1, 151))
            (loop / "TASKS.md").write_text("<!-- program: big -->\n# t\n\n## T1 — a\n\n%s\n" % big, encoding="utf-8")
            plat = web_server.Platform(str(root), [])
            plat.deps(None, scope="project")
            # CPU time of this process, not wall time: a loaded machine (parallel test runs) cannot fail it (4.4 S014)
            t0 = time.process_time()
            d = plat.deps(None, scope="project")
            self.assertLess(time.process_time() - t0, 1.0)
            self.assertEqual(len(d["programs"]), 20)
            t0 = time.process_time()
            d = plat.deps(None, scope="topic", topic="T1")
            self.assertLess(time.process_time() - t0, 0.1)
            self.assertEqual(len(d["steps"]), 150)
        finally:
            shutil.rmtree(tmp, True)


if __name__ == "__main__":
    unittest.main()
