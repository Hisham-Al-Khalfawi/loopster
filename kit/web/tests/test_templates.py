"""Templates library (FEATURES § 8.4, § 8.7): every template, filled with sample values, passes the plan checker
with no errors; index.json lists every file and every placeholder used; `new` fills, refuses unfilled or unknown
placeholders and writes the file; --queue hands it to new_program."""
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ENGINE = ROOT / "kit" / "engine"
TDIR = ROOT / "kit" / "templates"
sys.path.insert(0, str(ENGINE))
import templates  # noqa: E402
import plan_lint  # noqa: E402

NAMES = ["feature", "bugfix-sweep", "refactor", "migration", "docs", "test-coverage", "dependency-upgrade", "research"]


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = templates.main(list(argv))
    return rc, out.getvalue(), err.getvalue()


class IndexTests(unittest.TestCase):
    def setUp(self):
        self.idx = json.loads((TDIR / "index.json").read_text(encoding="utf-8"))["templates"]

    def test_every_named_template_and_file_listed(self):
        self.assertEqual([t["name"] for t in self.idx], NAMES)
        # adopt-*.md: the runner's own programs (FEATURES § 22.2), not offered by `loopster new`
        files = sorted(p.name for p in TDIR.glob("*.md") if not p.name.startswith("adopt-"))
        self.assertEqual(sorted(t["file"] for t in self.idx), files)

    def test_index_lists_every_placeholder_used(self):
        for t in self.idx:
            text = (TDIR / t["file"]).read_text(encoding="utf-8")
            used = templates.placeholders(text)
            self.assertEqual([p["name"] for p in t["placeholders"]], used, t["name"])
            for p in t["placeholders"]:
                self.assertTrue(p["description"], (t["name"], p["name"]))
                self.assertTrue(p.get("default") is not None or p.get("example"), (t["name"], p["name"]))
            self.assertEqual(t["steps"], len(re.findall(r"^- \[ \] \*\*S", text, re.M)), t["name"])


class TemplateContentTests(unittest.TestCase):
    def test_sample_fill_passes_plan_checker_without_errors(self):
        for n in NAMES:
            entry, text = templates.find(n)
            filled = templates.fill(text, entry, templates.samples(entry, text))
            self.assertNotIn("{{", filled, n)
            res = plan_lint.lint(filled)
            self.assertEqual(res["errors"], [], n)
            self.assertEqual(res["warnings"], [], n)

    def test_shape_tags_review_and_record(self):
        for n in NAMES:
            entry, text = templates.find(n)
            filled = templates.fill(text, entry, templates.samples(entry, text))
            self.assertIn("## Context loading", filled, n)
            steps = plan_lint.common.parse_tasks(filled)
            for s in steps:
                tag = plan_lint._parse_tag(plan_lint._tag_text(s.line))[0]
                if tag.get("gate"):          # a stage gate has no rung, no Verify: and starts no worker
                    continue
                self.assertTrue(tag["rung"] and tag["est"] and tag["tok"], (n, s.id))
                self.assertIn("Verify:", s.line, (n, s.id))
            secs = {}
            for s in steps:
                secs.setdefault(s.section, []).append(s)
            names = list(secs)
            for sec in names[:-1]:
                self.assertIn("review", secs[sec][-1].line.lower(), (n, sec))
            self.assertIn("record", steps[-1].line.lower(), n)

    def test_one_template_shows_a_stage_gate(self):
        entry, text = templates.find("migration")
        filled = templates.fill(text, entry, templates.samples(entry, text))
        gs = plan_lint.gates.parse(plan_lint.common.parse_tasks(filled))
        self.assertEqual([g["step"] for g in gs], ["S005"])
        self.assertEqual([q["affects"] for q in gs[0]["questions"]], [["S006", "S007"], ["S007"]])
        self.assertEqual(plan_lint.lint(filled + "\n")["errors"], [])

    def test_check_subcommand(self):
        rc, out, _ = run("check")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out.count(": 0 errors"), len(NAMES))


class NewTests(unittest.TestCase):
    def test_unfilled_placeholders_listed(self):
        rc, out, err = run("new", "--template", "feature")
        self.assertEqual(rc, 2)
        self.assertEqual(out, "")
        self.assertIn("GOAL", err)
        self.assertIn("TEST_CMD", err)

    def test_unknown_template_and_placeholder(self):
        self.assertEqual(run("new", "--template", "nope")[0], 2)
        rc, _, err = run("new", "--template", "feature", "--set", "GOAL=x", "--set", "TEST_CMD=t", "--set", "BOGUS=1")
        self.assertEqual(rc, 2)
        self.assertIn("BOGUS", err)
        self.assertEqual(run("new", "--set", "lower=x")[0], 2)

    def test_fill_to_stdout_and_file(self):
        rc, out, _ = run("new", "--template", "feature", "--set", "GOAL=Add CSV export.", "--set", "TEST_CMD=pytest -q")
        self.assertEqual(rc, 0)
        self.assertIn("# Loopster tasks — Add CSV export", out)
        self.assertIn("`pytest -q`", out)
        self.assertIn("docs/plan.md", out)              # default
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "steps.md"
            args = ["new", "--template", "docs", "--set", "GOAL=g", "--set", "CHECK_CMD=make check", "--out", str(f)]
            self.assertEqual(run(*args)[0], 0)
            self.assertIn("make check", f.read_text(encoding="utf-8"))
            self.assertEqual(run(*args)[0], 2)          # exists
            self.assertEqual(run(*args, "--force")[0], 0)

    def test_value_cannot_break_a_line(self):
        rc, _, err = run("new", "--template", "feature", "--set", "GOAL=a\nb", "--set", "TEST_CMD=t")
        self.assertEqual(rc, 2)
        self.assertIn("one line", err)

    def test_lint_errors_block(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "index.json").write_text(json.dumps({"templates": [
                {"name": "bad", "file": "bad.md", "placeholders": [{"name": "GOAL", "description": "g"}]}]}))
            (Path(d) / "bad.md").write_text("## Context loading\n\n## T1\n\n- [ ] **S001** {{GOAL}} no tag. Verify: `x`.\n")
            os.environ["LOOPSTER_TEMPLATES_DIR"] = d
            try:
                rc, out, err = run("new", "--template", "bad", "--set", "GOAL=g")
            finally:
                del os.environ["LOOPSTER_TEMPLATES_DIR"]
            self.assertEqual(rc, 65)
            self.assertIn("E4", err)
            self.assertEqual(out, "")

    @unittest.skipIf(os.name == "nt", "bash new_program")
    def test_queue_calls_new_program(self):
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["git", "init", "-q", d], check=True)
            loop = Path(d) / "loopster"
            loop.mkdir()
            rec = Path(d) / "argv.txt"
            (loop / "new_program.sh").write_text(
                f'#!/usr/bin/env bash\necho "$1 $3" > "{rec}"\ncp "$2" "{d}/got.md"\n')
            rc, _, _ = run("new", "--template", "research", "--set", "GOAL=Pick a job queue", "--set",
                           "QUESTION=which queue", "--queue", "--repo", d, "--no-start")
            self.assertEqual(rc, 0)
            self.assertEqual(rec.read_text().split(), ["pick-a-job-queue", "--no-start"])
            self.assertIn("which queue", (Path(d) / "got.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
