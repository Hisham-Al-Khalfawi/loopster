"""Tests level of a step kit/engine/testlevel.py (OWNER-UX § 6n, 4.7 S008): the `{tests:…}` tag, review and
release detection, the resolver (tag > LOOPSTER_TESTS_AT_REVIEW for review/release steps > LOOPSTER_TESTS), the prompt
line, the CLI, the catalogue keys, the plan checker and the status table's "tests reduced" row."""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(KIT / "engine"))
import common  # noqa: E402
import controls  # noqa: E402
import plan_lint  # noqa: E402
import status  # noqa: E402
import testlevel  # noqa: E402

TASKS = """<!-- program: demo -->
# Loop tasks — demo

## T1 — Build

- [ ] **S001** {rung:opus-medium est:10m tok:2M} Build the thing. Verify: `true`
- [ ] **S001a** {rung:opus-medium est:10m tok:2M} Fix what S001 left. Verify: `true`
- [ ] **S002** {rung:opus-medium est:10m tok:2M tests:off} Rename a label. Verify: `true`
- [ ] **S003** {rung:opus-xhigh est:20m tok:6M} 💥 T1 review (first step S001): read the diff. May insert follow-up steps. Verify: `true`
- [ ] **S004** {rung:opus-high est:20m tok:6M tests:fast} T1 review: read it again. Verify: `true`
- [ ] **S005** {rung:opus-medium est:10m tok:2M} Write the reviewer guide. Verify: `true`

## T9 — Release notes, release and install 1.0

- [ ] **S006** {rung:opus-medium est:10m tok:2M} Bump VERSION and add the CHANGELOG entry. Verify: `true`

## Notes without a topic id

- [x] **S007** {rung:opus-medium est:10m tok:2M} Tidy up. Verify: `true`
"""


def steps():
    return {s.id: s for s in common.parse_tasks(TASKS)}


class Tag(unittest.TestCase):
    def test_parse_tag_reads_tests(self):
        self.assertEqual(common.parse_tag("{rung:opus-high tests:fast}")["tests"], "fast")
        self.assertNotIn("tests", common.parse_tag("{rung:opus-high}"))

    def test_kind(self):
        s = steps()
        self.assertIsNone(testlevel.kind(s["S001"]))
        self.assertEqual(testlevel.kind(s["S003"]), "review")
        self.assertEqual(testlevel.kind(s["S004"]), "review")
        self.assertIsNone(testlevel.kind(s["S005"]))       # "reviewer" later in the text is no review step
        self.assertEqual(testlevel.kind(s["S006"]), "release")


class Resolve(unittest.TestCase):
    def test_defaults(self):
        s = steps()
        self.assertEqual(testlevel.resolve(s["S001"]), ("smart", "LOOPSTER_TESTS"))
        self.assertEqual(testlevel.resolve(s["S003"]), ("full", "LOOPSTER_TESTS_AT_REVIEW"))
        self.assertEqual(testlevel.resolve(s["S006"]), ("full", "LOOPSTER_TESTS_AT_REVIEW"))

    def test_setting_and_review(self):
        s = steps()
        self.assertEqual(testlevel.resolve(s["S001"], "off", "full"), ("off", "LOOPSTER_TESTS"))
        self.assertEqual(testlevel.resolve(s["S003"], "off", "full"), ("full", "LOOPSTER_TESTS_AT_REVIEW"))
        self.assertEqual(testlevel.resolve(s["S003"], "off", "off"), ("off", "LOOPSTER_TESTS_AT_REVIEW"))
        self.assertEqual(testlevel.resolve(s["S001"], "fast", "off"), ("fast", "LOOPSTER_TESTS"))

    def test_tag_wins(self):
        s = steps()
        self.assertEqual(testlevel.resolve(s["S002"], "full", "full"), ("off", "tag"))
        self.assertEqual(testlevel.resolve(s["S004"], "full", "full"), ("fast", "tag"))

    def test_bad_values_fall_back(self):
        s = steps()
        self.assertEqual(testlevel.resolve(s["S001"], "bogus", "nope"), ("smart", "LOOPSTER_TESTS"))
        self.assertEqual(testlevel.resolve(s["S003"], "bogus", "nope"), ("full", "LOOPSTER_TESTS_AT_REVIEW"))
        bad = common.parse_tasks("- [ ] **S001** {rung:opus-high tests:most} Do. Verify: `true`\n")[0]
        self.assertEqual(testlevel.resolve(bad, "fast"), ("fast", "LOOPSTER_TESTS"))

    def test_prompt_line(self):
        self.assertEqual(testlevel.prompt_line("smart", "LOOPSTER_TESTS"),
                         'Tests for this step: smart (set by LOOPSTER_TESTS). loopster/PROMPT.md § "Tests level" says '
                         'what each level runs.')
        self.assertTrue(testlevel.reduced("fast") and testlevel.reduced("off"))
        self.assertFalse(testlevel.reduced("smart") or testlevel.reduced("full"))


class Cli(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.f = os.path.join(self.d, "TASKS.md")
        Path(self.f).write_text(TASKS, encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def run_cli(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = testlevel.main(list(args))
        return rc, buf.getvalue()

    def test_level(self):
        self.assertEqual(self.run_cli("level", "--tasks", self.f, "--step", "S001", "--setting", "fast"),
                         (0, "fast LOOPSTER_TESTS\n"))
        self.assertEqual(self.run_cli("level", "--tasks", self.f, "--step", "S003", "--setting", "fast"),
                         (0, "full LOOPSTER_TESTS_AT_REVIEW\n"))
        rc, out = self.run_cli("level", "--tasks", self.f, "--step", "S002", "--json")
        self.assertEqual((rc, json.loads(out)), (0, {"step": "S002", "level": "off", "from": "tag", "kind": None}))

    def test_unknown_step_uses_the_setting(self):
        self.assertEqual(self.run_cli("level", "--tasks", self.f, "--step", "S999", "--setting", "off"),
                         (0, "off LOOPSTER_TESTS\n"))

    def test_prompt(self):
        rc, out = self.run_cli("prompt", "--tasks", self.f, "--step", "S002")
        self.assertEqual(rc, 0)
        self.assertEqual(out, testlevel.prompt_line("off", "tag") + "\n")


class Overrides(unittest.TestCase):
    """S008a (OWNER-UX § 6n.1): override (step > topic > program) > tag > LOOPSTER_TESTS_AT_REVIEW > LOOPSTER_TESTS."""

    def r(self, sid, ov, setting="smart", at_review="full"):
        return testlevel.resolve(steps()[sid], setting, at_review, overrides=ov, program="demo")

    def test_changed_is_a_level(self):
        self.assertIn("changed", testlevel.LEVELS)
        self.assertFalse(testlevel.reduced("changed"))
        self.assertEqual(testlevel.resolve(steps()["S001"], "changed"), ("changed", "LOOPSTER_TESTS"))

    def test_every_source(self):
        self.assertEqual(self.r("S001", {"S001": "off"}), ("off", "override:S001"))
        self.assertEqual(self.r("S001", {"T1": "fast"}), ("fast", "override:T1"))
        self.assertEqual(self.r("S001", {"demo": "changed"}), ("changed", "override:demo"))
        self.assertEqual(self.r("S001", {}), ("smart", "LOOPSTER_TESTS"))
        self.assertEqual(self.r("S001", None), ("smart", "LOOPSTER_TESTS"))

    def test_step_beats_topic_beats_program(self):
        ov = {"S001": "off", "T1": "fast", "demo": "full"}
        self.assertEqual(self.r("S001", ov), ("off", "override:S001"))
        self.assertEqual(self.r("S005", ov), ("fast", "override:T1"))
        self.assertEqual(self.r("S006", ov), ("full", "override:demo"))

    def test_override_beats_tag_and_review(self):
        self.assertEqual(self.r("S002", {"S002": "full"}), ("full", "override:S002"))      # tagged off
        self.assertEqual(self.r("S004", {"T1": "changed"}), ("changed", "override:T1"))    # tagged fast, review
        self.assertEqual(self.r("S003", {"demo": "off"}), ("off", "override:demo"))        # review step
        self.assertEqual(self.r("S006", {"T1": "off"}), ("full", "LOOPSTER_TESTS_AT_REVIEW"))  # other topic

    def test_nested_step_ids(self):
        # an override names one step exactly: S001's does not reach the inserted S001a, which follows its topic
        self.assertEqual(self.r("S001a", {"S001": "off"}), ("smart", "LOOPSTER_TESTS"))
        self.assertEqual(self.r("S001a", {"S001": "off", "T1": "fast"}), ("fast", "override:T1"))
        self.assertEqual(self.r("S001a", {"S001a": "full"}), ("full", "override:S001a"))

    def test_section_without_topic_id(self):
        self.assertEqual(testlevel.topic_of(steps()["S007"]), "")
        self.assertEqual(testlevel.topic_of(steps()["S006"]), "T9")
        self.assertEqual(self.r("S007", {"T1": "off", "demo": "fast"}), ("fast", "override:demo"))

    def test_bad_override_value_ignored(self):
        self.assertEqual(self.r("S002", {"S002": "most", "T1": "full"}), ("full", "override:T1"))
        self.assertEqual(self.r("S002", {"S002": "most"}), ("off", "tag"))
        self.assertEqual(self.r("S002", {"S002": 3}), ("off", "tag"))

    def test_other_program_never_matches(self):
        self.assertEqual(testlevel.resolve(steps()["S001"], overrides={"demo": "off"}, program="other"),
                         ("smart", "LOOPSTER_TESTS"))

    def test_load_overrides(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        self.assertEqual(testlevel.load_overrides(d, "demo"), {})
        os.makedirs(os.path.join(d, ".state"))
        p = os.path.join(d, ".state", "controls.json")
        Path(p).write_text(json.dumps({"version": 1, "values": {}, "overrides": {"demo": {"S001": "opus-high"}},
                                       "tests_overrides": {"demo": {"S001": "full"}, "x": {"S1": "off"}}}),
                           encoding="utf-8")
        self.assertEqual(testlevel.load_overrides(d, "demo"), {"S001": "full"})
        self.assertEqual(testlevel.load_overrides(d, "nope"), {})
        Path(p).write_text("{broken", encoding="utf-8")
        self.assertEqual(testlevel.load_overrides(d, "demo"), {})


class OverrideCli(unittest.TestCase):
    """`controls.py override set|list|clear --tests` round trip, and testlevel.py reading what it wrote."""

    def setUp(self):
        self.loop = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.loop, True)
        (self.loop / ".state").mkdir()
        (self.loop / "TASKS.md").write_text(TASKS, encoding="utf-8")

    def ctl(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = controls.main(["--loop-dir", str(self.loop)] + list(args))
        return rc, buf.getvalue()

    def level(self, sid):
        buf = io.StringIO()
        with redirect_stdout(buf):
            testlevel.main(["level", "--tasks", str(self.loop / "TASKS.md"), "--step", sid, "--setting", "smart"])
        return buf.getvalue().strip()

    def test_round_trip(self):
        self.assertEqual(self.ctl("override", "set", "--program", "demo", "--target", "S001", "--tests",
                                  "changed")[0], 0)
        self.assertEqual(self.ctl("override", "set", "--program", "demo", "--target", "T1", "--tests", "fast")[0], 0)
        self.assertEqual(self.ctl("override", "set", "--program", "demo", "--target", "demo", "--tests", "full")[0], 0)
        self.assertEqual(self.ctl("override", "set", "--program", "demo", "--target", "S001", "--rung",
                                  "opus-high")[0], 0)
        ov, err = controls.read_overlay(self.loop)
        self.assertIsNone(err)
        self.assertEqual(ov["tests_overrides"], {"demo": {"S001": "changed", "T1": "fast", "demo": "full"}})
        self.assertEqual(ov["overrides"], {"demo": {"S001": "opus-high"}})
        self.assertEqual(self.level("S001"), "changed override:S001")
        self.assertEqual(self.level("S005"), "fast override:T1")
        self.assertEqual(self.level("S006"), "full override:demo")
        rc, out = self.ctl("override", "list")
        self.assertEqual(rc, 0)
        self.assertIn("demo S001 rung=opus-high tests=changed", out)
        self.assertIn("demo T1 tests=fast", out)
        rc, out = self.ctl("override", "list", "--json")
        self.assertEqual(json.loads(out), {"rung": {"demo": {"S001": "opus-high"}},
                                           "tests": {"demo": {"S001": "changed", "T1": "fast", "demo": "full"}}})
        # clear --tests leaves the rung; clear without a kind removes both
        self.assertEqual(self.ctl("override", "clear", "--program", "demo", "--target", "S001", "--tests")[0], 0)
        ov, _ = controls.read_overlay(self.loop)
        self.assertEqual(ov["overrides"], {"demo": {"S001": "opus-high"}})
        self.assertNotIn("S001", ov["tests_overrides"]["demo"])
        self.assertEqual(self.level("S001"), "fast override:T1")
        self.assertEqual(self.ctl("override", "clear", "--program", "demo", "--target", "T1")[0], 0)
        self.assertEqual(self.ctl("override", "clear", "--all", "--tests")[0], 0)
        ov, _ = controls.read_overlay(self.loop)
        self.assertEqual((ov["overrides"], ov["tests_overrides"]), ({"demo": {"S001": "opus-high"}}, {}))
        self.assertEqual(self.level("S001"), "smart LOOPSTER_TESTS")

    def test_refusals(self):
        def refused(*a):
            with self.assertRaises(controls.ControlError):
                controls.override_set(self.loop, *a[:2], **a[2])
        refused("demo", "S001", {"tests": "most"})                  # unknown level
        refused("demo", "S007", {"tests": "full"})                  # done step
        refused("other", "S001", {"tests": "full"})                 # not the active program
        refused("demo", "demo", {"rung": "opus-high"})              # a program target takes --tests only
        refused("demo", "S001", {})                                 # nothing to set
        rc, _ = self.ctl("override", "set", "--program", "demo", "--target", "S001")
        self.assertNotEqual(rc, 0)
        with self.assertRaises(controls.ControlError):
            controls.override_clear(self.loop, "demo", "S001", kind="tests")
        self.assertEqual(controls.read_overlay(self.loop)[0]["tests_overrides"], {})

    def test_reset_keeps_tests_overrides(self):
        controls.override_set(self.loop, "demo", "S001", tests="off")
        controls.set_value(self.loop, "PAUSE_SECONDS", "5")
        controls.reset(self.loop)
        self.assertEqual(controls.read_overlay(self.loop)[0]["tests_overrides"], {"demo": {"S001": "off"}})


class Catalogue(unittest.TestCase):
    def test_keys(self):
        for key, dflt in (("LOOPSTER_TESTS", "smart"), ("LOOPSTER_TESTS_AT_REVIEW", "full")):
            k = controls.CATALOGUE[key]
            self.assertEqual((k["group"], k["type"], k["default"]), ("Worker", "enum", dflt))
            self.assertEqual(tuple(k["choices"]), testlevel.LEVELS)
            self.assertTrue(k["help"]["what"] and k["help"]["effect"])


class PlanChecker(unittest.TestCase):
    def lint(self, line):
        return plan_lint.lint("## T1 — x\n\n" + line + "\n")

    def test_tests_tag(self):
        ok = self.lint("- [ ] **S001** {rung:opus-high est:10m tok:2M tests:fast} Do it. Verify: `true`")
        self.assertEqual(ok["errors"], [])
        bad = self.lint("- [ ] **S001** {rung:opus-high est:10m tok:2M tests:most} Do it. Verify: `true`")
        self.assertEqual([(e["id"], e["step"]) for e in bad["errors"]], [("E7", "S001")])
        self.assertIn("tests:most", bad["errors"][0]["msg"])


class StatusRow(unittest.TestCase):
    def test_reduced_row(self):
        self.assertEqual(status.tests_reduced({"LOOPSTER_TESTS": "fast"}),
                         "tests reduced: fast (LOOPSTER_TESTS; review and release steps: full)")
        self.assertEqual(status.tests_reduced({"LOOPSTER_TESTS": "smart", "LOOPSTER_TESTS_AT_REVIEW": "off"}),
                         "tests reduced: off at review and release steps (LOOPSTER_TESTS_AT_REVIEW)")
        self.assertIsNone(status.tests_reduced({}))
        self.assertIsNone(status.tests_reduced({"LOOPSTER_TESTS": "full"}))


if __name__ == "__main__":
    unittest.main()
