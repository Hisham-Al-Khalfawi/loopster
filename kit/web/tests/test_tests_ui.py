"""OWNER-UX § 6n.1 item 6 (4.7 S008c): choosing and seeing a step's tests level — status.annotate_tests (the tree,
Step details and status.py lists), the status.py texts, POST /api/control's override arguments, the program
editor's {tests:…} tag (engine/common.py draft parsing)."""
import json
import os
import shutil
import sys
import tempfile
import unittest

KIT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, KIT)
sys.path.insert(0, os.path.join(KIT, "engine"))
sys.path.insert(0, os.path.join(KIT, "web"))
import common  # noqa: E402
import status  # noqa: E402
import server as web_server  # noqa: E402

TASKS = """<!-- program: demo -->
# Loop tasks — demo

## Context loading

- none

## T1 — Work

- [x] **S001** {rung:sonnet-medium est:5m tok:1M tests:fast} One. Verify: `true`
- [ ] **S002** {rung:sonnet-medium est:5m tok:1M} Two. Verify: `true`
- [ ] **S003** {rung:sonnet-medium est:5m tok:1M tests:full} Three. Verify: `true`

## T2 — More

- [ ] **S004** {rung:sonnet-medium est:5m tok:1M} Four. Verify: `true`
- [ ] **S005** {rung:sonnet-medium est:5m tok:1M} Review the program; may insert follow-up steps. Verify: `true`
"""

REC = {"program": "demo", "step": "S001", "outcome": "done", "secs": 60, "tokens_total": 1000, "rung": "sonnet-medium",
       "base_rung": "sonnet-medium", "cost_usd": 0.5, "started": 100, "ended": 160, "attempt": 1, "session_id": "s1",
       "tests": "changed", "tests_from": "override:S001"}


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="loop-tests-ui-")
        self.loop = os.path.join(self.tmp, "loopster")
        os.makedirs(os.path.join(self.loop, ".state"))
        with open(os.path.join(self.loop, "TASKS.md"), "w", encoding="utf-8") as f:
            f.write(TASKS)
        with open(os.path.join(self.loop, "metrics.jsonl"), "w", encoding="utf-8") as f:
            f.write(json.dumps(REC) + "\n")
        self.env = {k: os.environ.pop(k) for k in ("LOOPSTER_TESTS", "LOOPSTER_TESTS_AT_REVIEW") if k in os.environ}

    def tearDown(self):
        os.environ.update(self.env)
        shutil.rmtree(self.tmp)

    def overlay(self, values=None, tests=None):
        with open(os.path.join(self.loop, ".state", "controls.json"), "w", encoding="utf-8") as f:
            json.dump({"version": 1, "updated": 0, "values": values or {}, "overrides": {},
                       "tests_overrides": tests or {}}, f)

    def levels(self):
        d = status.collect(self.loop, runner_active=False, now=1000, facts={})
        rows = {x["id"]: (x["tests"], x["tests_from"]) for x in d["remaining_list"]}
        rows.update({x["id"]: (x["tests"], x["tests_from"]) for x in d["done_steps"]})
        return d, rows


class AnnotateTests(Fixture):
    def test_defaults_tags_review_and_the_recorded_level_of_a_done_step(self):
        d, rows = self.levels()
        self.assertEqual(rows["S001"], ("changed", "override:S001"), "a done step keeps the level it ran with")
        self.assertEqual(rows["S002"], ("smart", "LOOPSTER_TESTS"))
        self.assertEqual(rows["S003"], ("full", "tag"))
        self.assertEqual(rows["S005"], ("full", "LOOPSTER_TESTS_AT_REVIEW"))

    def test_overrides_and_overlay_values_by_the_one_resolver(self):
        self.overlay({"LOOPSTER_TESTS": "changed"}, {"demo": {"S003": "off", "T2": "fast"}, "other": {"S002": "full"}})
        _, rows = self.levels()
        self.assertEqual(rows["S002"], ("changed", "LOOPSTER_TESTS"))
        self.assertEqual(rows["S003"], ("off", "override:S003"))
        self.assertEqual(rows["S004"], ("fast", "override:T2"))
        self.assertEqual(rows["S005"], ("fast", "override:T2"))

    def test_default_is_what_the_settings_alone_give(self):
        self.overlay({"LOOPSTER_TESTS_AT_REVIEW": "smart"}, {"demo": {"demo": "full"}})
        _, steps = status.parse_tasks(os.path.join(self.loop, "TASKS.md"))
        status.annotate_tests(self.loop, "demo", steps)
        by = {s["id"]: s for s in steps}
        self.assertEqual((by["S002"]["tests"], by["S002"]["tests_from"], by["S002"]["tests_default"]),
                         ("full", "override:demo", "smart"))
        self.assertEqual(by["S005"]["tests_default"], "smart")
        self.assertEqual(by["S003"]["tests_default"], "smart", "the tag is not the default")

    def test_status_texts_show_the_level(self):
        self.overlay(tests={"demo": {"S002": "changed"}})
        d, _ = self.levels()
        steps = status.render_steps(d, all_steps=True)
        self.assertIn("S002", steps)
        self.assertRegex(steps, r"S002 — .*tests changed\)")
        self.assertRegex(steps, r"S003 — .*tests full\)")
        out = []
        status.render_done_steps(out, d, True)
        text = "\n".join(out)
        self.assertIn("| Tests |", text)
        self.assertRegex(text, r"\| changed \| [^|]* \| done")

    def test_web_tree_rows_carry_the_level(self):
        import model
        tree = model.build_tree(self.loop, runner_active=False, now=1000)
        rows = {s["id"]: s for p in tree["programs"] for ph in p["phases"] for s in ph["steps"]}
        self.assertEqual((rows["S003"]["tests"], rows["S003"]["tests_from"], rows["S003"]["tests_default"]),
                         ("full", "tag", "smart"))
        for f in ("tests", "tests_from", "tests_default"):
            self.assertIn(f, web_server.STEP_FIELDS)


class OverrideArgs(unittest.TestCase):
    def args(self, data, ok=True):
        return web_server.override_args(data, ok)

    def test_set_tests_rung_or_both(self):
        self.assertEqual(self.args({"verb": "set", "program": "demo", "target": "S002", "tests": "changed"}),
                         ["override", "set", "--program=demo", "--target=S002", "--tests=changed"])
        self.assertEqual(self.args({"verb": "set", "program": "demo", "target": "T2", "rung": "opus-high",
                                    "tests": "full"}),
                         ["override", "set", "--program=demo", "--target=T2", "--rung=opus-high", "--tests=full"])
        self.assertEqual(self.args({"verb": "set", "program": "demo", "target": "demo", "tests": "off"})[-1],
                         "--tests=off")

    def test_clear_one_kind(self):
        base = ["override", "clear", "--program=demo", "--target=S002"]
        self.assertEqual(self.args({"verb": "clear", "program": "demo", "target": "S002", "kind": "tests"}),
                         base + ["--tests"])
        self.assertEqual(self.args({"verb": "clear", "program": "demo", "target": "S002"}), base + ["--rung"],
                         "the rung panel's clear keeps the tests override")
        self.assertEqual(self.args({"verb": "clear", "program": "demo", "target": "S002"}, ok=False), base,
                         "an older controls.py takes no bare --rung")
        self.assertEqual(self.args({"verb": "clear", "all": True, "kind": "tests"}),
                         ["override", "clear", "--all", "--tests"])

    def test_refusals(self):
        bad = [{"verb": "set", "program": "demo", "target": "S002", "tests": "most"},
               {"verb": "set", "program": "demo", "target": "S002"},
               {"verb": "set", "program": "demo", "target": "demo", "rung": "opus-high"},
               {"verb": "set", "program": "demo", "target": "other", "tests": "full"},
               {"verb": "set", "program": "demo", "target": "S002;x", "tests": "full"},
               {"verb": "clear", "program": "demo", "target": "S002", "kind": "both"},
               {"verb": "drop", "program": "demo", "target": "S002"}]
        for data in bad:
            with self.assertRaises(web_server.BadRequest, msg=data):
                self.args(data)
        with self.assertRaises(web_server.Conflict):
            self.args({"verb": "set", "program": "demo", "target": "S002", "tests": "full"}, ok=False)
        with self.assertRaises(web_server.Conflict):
            self.args({"verb": "clear", "program": "demo", "target": "S002", "kind": "tests"}, ok=False)

    def test_tests_capable_reads_the_platform_engine(self):
        tmp = tempfile.mkdtemp(prefix="loop-tests-cap-")
        self.addCleanup(shutil.rmtree, tmp)
        self.assertFalse(web_server.tests_capable(tmp))
        os.makedirs(os.path.join(tmp, "engine"))
        shutil.copy(os.path.join(KIT, "engine", "testlevel.py"), os.path.join(tmp, "engine"))
        self.assertTrue(web_server.tests_capable(tmp))


class EditorTag(unittest.TestCase):
    def test_draft_round_trip_keeps_the_tests_word(self):
        line = "- [ ] **S001** {rung:opus-high est:12m tok:3M tests:changed after:S000} Do it. Verify: `true`"
        st = common.draft_parse_step(line)
        self.assertEqual((st["tests"], st["tag_raw"]), ("changed", ""))
        self.assertEqual(common.draft_step_line(st), line)
        st["tests"] = "full"
        self.assertIn("tests:full after:S000}", common.draft_step_line(st))
        st["tests"] = ""
        self.assertIn("{rung:opus-high est:12m tok:3M after:S000}", common.draft_step_line(st))

    def test_draft_check_cleans_the_field(self):
        d = common.draft_parse("<!-- program: demo -->\n# T\n\n## T1 — A\n\n"
                               "- [ ] **S001** {rung:opus-high tests:fast} Do it.\n")
        self.assertEqual(d["sections"][-1]["steps"][0]["tests"], "fast")
        self.assertIn("tests", common.DRAFT_STEP_KEYS)
        self.assertEqual(common.draft_check(d)["sections"][-1]["steps"][0]["tests"], "fast")
        d["sections"][-1]["steps"][0]["tests"] = "fast} rm"
        with self.assertRaises(ValueError):
            common.draft_check(d)


if __name__ == "__main__":
    unittest.main()
