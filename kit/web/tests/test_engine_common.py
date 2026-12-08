"""engine/common.py (FEATURES § 0.1, § 0.6): the one TASKS.md parser of the 4.0 engine modules.

Fixtures are inline; the archived programs of this repository (read only) are parsed and compared with
controls.py STEP_LINE_RE / _block_end, so the engine and the 3.x controls agree on step ids and blocks."""
import io
import json
import sys
import unittest
from unittest import mock
from pathlib import Path

sys.dont_write_bytecode = True
KIT = Path(__file__).resolve().parents[2]
OWN_DIR = KIT.parent / "loopster"
if not OWN_DIR.is_dir():
    OWN_DIR = KIT.parent / "loop"  # names: old (this checkout before the 4.9 move)
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(KIT / "engine"))
import controls  # noqa: E402
import common  # noqa: E402

FIXTURE = """<!-- program: demo -->
# Loop tasks — demo

## Context loading

- Note from S001: applies to every step.

## T1 — First

Context: things.

- [x] **S001** {rung:opus-high est:14m tok:3.0M} Do one. Files: a.py. Verify: `python3 -m unittest`.
  - Note from S000: a note. Verify: not this one.
- [ ] **S002** {rung:sonnet-medium est:7m tok:1.5M par} Do two. Verify: `true`; prose check.
- [~] **S003** {rung:opus-medium after:S001,S002 est:5m} Deferred.
\t- Note from S002: tab-indented note.

## T2 — Second

- [ ] **S003a** Untagged step without a verify clause.
"""


class ParseTests(unittest.TestCase):
    def setUp(self):
        self.steps = common.parse_tasks(FIXTURE)

    def test_ids_marks_sections(self):
        self.assertEqual([s.id for s in self.steps], ["S001", "S002", "S003", "S003a"])
        self.assertEqual([s.mark for s in self.steps], ["x", " ", "~", " "])
        self.assertEqual([s.state for s in self.steps], ["done", "open", "deferred", "open"])
        self.assertEqual([s.section for s in self.steps], ["T1 — First"] * 3 + ["T2 — Second"])

    def test_tags(self):
        a, b, c, d = self.steps
        self.assertEqual(a.tag, {"rung": "opus-high", "est": "14m", "tok": "3.0M", "par": False, "after": []})
        self.assertTrue(b.tag["par"])
        self.assertEqual(c.tag["after"], ["S001", "S002"])
        self.assertIsNone(d.tag)
        self.assertEqual(common.parse_tag("{rung:haiku-low}")["rung"], "haiku-low")
        self.assertEqual(common.parse_tag("{after:S1 S2 par}")["after"], ["S1", "S2"])

    def test_verify_clause_from_step_line_only(self):
        a, b, c, d = self.steps
        self.assertEqual(a.verify, "`python3 -m unittest`.")
        self.assertEqual(b.verify, "`true`; prose check.")
        self.assertIsNone(c.verify)
        self.assertIsNone(d.verify)

    def test_notes_and_block(self):
        a, b, c, d = self.steps
        self.assertEqual(a.notes, ["Note from S000: a note. Verify: not this one."])
        self.assertEqual(c.notes, ["Note from S002: tab-indented note."])
        self.assertEqual(len(a.block), 2)
        self.assertEqual(b.notes, [])
        self.assertEqual(a.line_no, 12)

    def test_crlf_same_result(self):
        crlf = common.parse_tasks(FIXTURE.replace("\n", "\r\n"))
        self.assertEqual([s.as_dict() for s in crlf], [s.as_dict() for s in self.steps])

    def test_program_and_find(self):
        self.assertEqual(common.program_slug(FIXTURE), "demo")
        self.assertEqual(common.program_slug("# no marker\n"), "program")
        self.assertEqual(common.find_step(self.steps, "S002").id, "S002")
        self.assertIsNone(common.find_step(self.steps, "S999"))
        self.assertEqual(common.first_open(self.steps).id, "S002")

    def test_same_as_controls_on_archived_programs(self):
        files = sorted((OWN_DIR / "archive").glob("*/TASKS.md"))
        files.append(OWN_DIR / "TASKS.md")
        files = [f for f in files if f.is_file()]
        if not files:
            self.skipTest("no archived programs in this checkout")
        for f in files:
            text = f.read_text(encoding="utf-8")
            lines = text.splitlines(keepends=True)
            want = [(sid, mark, "".join(lines[i:controls._block_end(lines, i)]).replace("\r\n", "\n").splitlines())
                    for i, sid, mark in controls._steps(lines)]
            got = [(s.id, s.mark, s.block) for s in common.parse_tasks(text)]
            self.assertEqual(got, want, f.name)


class OutputTests(unittest.TestCase):
    def test_exit_codes(self):
        self.assertEqual((common.OK, common.FAILED, common.USAGE, common.REFUSED, common.INTERNAL), (0, 1, 2, 3, 4))

    def test_emit_json_and_text(self):
        out = io.StringIO()
        common.emit({"ok": True, "reason": ""}, True, out=out)
        self.assertEqual(json.loads(out.getvalue()), {"ok": True, "reason": ""})
        out = io.StringIO()
        common.emit({"ok": False, "reason": "x"}, False, text="unavailable: x", out=out)
        self.assertEqual(out.getvalue(), "unavailable: x\n")

    def test_emit_survives_a_cp1252_pipe_on_windows(self):
        # S041b: on Windows a pipe defaults to cp1252, which cannot encode `→`; the JSON was lost (exit 4)
        pipe = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        pipe.isatty = lambda: False
        with mock.patch.object(common.os, "name", "nt"), mock.patch.object(common.sys, "stdout", pipe):
            common.emit({"reason": "`false` → exit 1"}, True)
        pipe.flush()
        self.assertEqual(json.loads(pipe.buffer.getvalue().decode("utf-8"))["reason"], "`false` → exit 1")

    def test_platform_flag(self):
        self.assertIn(common.platform(), ("linux", "darwin", "windows", "other"))
        old = common.PLATFORM
        try:
            common.PLATFORM = "windows"
            self.assertEqual(common.platform(), "windows")
            self.assertTrue(common.is_windows())
        finally:
            common.PLATFORM = old



class LogSuffixTest(unittest.TestCase):
    """FEATURES § 11.2 rule 2: ` · worker=w<n>` / ` · agent=<name>` come off before a 3.x pattern runs (S003)."""

    def test_no_suffix_is_unchanged(self):
        line = "step done: S001 [p] — 1/3 steps (33%), 12s; next: S002"
        self.assertEqual(common.split_log_suffixes(line), (line, {}))

    def test_worker_and_agent_are_split_off(self):
        self.assertEqual(common.split_log_suffixes("step done: S001 [p] — 1/3 steps (33%), 12s; next: S002 · worker=w2"),
                         ("step done: S001 [p] — 1/3 steps (33%), 12s; next: S002", {"worker": "w2"}))
        self.assertEqual(common.split_log_suffixes("iteration 4 finished in 9s. · worker=w1 · agent=codex"),
                         ("iteration 4 finished in 9s.", {"worker": "w1", "agent": "codex"}))

    def test_only_a_trailing_suffix_counts(self):
        line = "note: worker=w1 · in the middle of a line"
        self.assertEqual(common.split_log_suffixes(line), (line, {}))


if __name__ == "__main__":
    unittest.main()
