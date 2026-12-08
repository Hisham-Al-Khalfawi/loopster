"""Worker prompts keep every marker a program reads, and ask for plain reports (4.10 plain-language rule).

The runner, `engine/worktrees.py`, `engine/verify.py` and `status.py` read these markers, statuses and PROGRESS
field names; the plain-language rule changes only how the free text after them is written."""
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "engine"))
import worktrees  # noqa: E402

PROMPT = (KIT / "PROMPT.md").read_text(encoding="utf-8")
VERIFY = (KIT / "VERIFY_PROMPT.md").read_text(encoding="utf-8")
TEMPLATE = (KIT / "PROGRESS.template.md").read_text(encoding="utf-8")

FIELDS = ("- Did:", "- Verified:", "- Commit:", "- Handoff:", "- Why:", "- Delays:", "- Issues:", "- Defect:")
PROMPT_ONLY = ("- Decision (Claude-chosen):", "- Probe:", "- Fault scope:", "- Kind:", "Note from", "owner:",
               "meanwhile:", "status:", "marker:", "--- progress", "--- notes", "--- owner-queue", "--- probe",
               "LOOPSTER_OWNER_QUEUE", "LOOPSTER_BLOCKED")


class Markers(unittest.TestCase):
    def test_prompt_carries_every_marker(self):
        for m in worktrees.MARKERS:
            if m.startswith("LOOP_"):
                continue  # names: old aliases, read but no longer written
            self.assertIn(m, PROMPT, m)

    def test_prompt_carries_every_status(self):
        for s in worktrees.STATUSES:
            self.assertIn(f"`{s}`", PROMPT, s)

    def test_prompt_carries_fields_and_lines(self):
        for f in ("- Why:", "- Delays:", "- Issues:", "- Defect:", "- Did:", "- Handoff:") + PROMPT_ONLY:
            self.assertIn(f, PROMPT, f)

    def test_template_carries_fields_and_statuses(self):
        for f in FIELDS:
            self.assertIn(f, TEMPLATE, f)
        for s in worktrees.STATUSES + ("BLOCKED", "UNBLOCKED"):
            self.assertIn(s, TEMPLATE, s)

    def test_verify_prompt_answer_lines(self):
        self.assertIn("VERIFY: PASS", VERIFY)
        self.assertIn("VERIFY: FAIL", VERIFY)


class PlainReports(unittest.TestCase):
    def test_prompt_has_plain_reports_rule(self):
        self.assertIn("## Plain reports", PROMPT)
        sect = PROMPT.split("## Plain reports", 1)[1].split("\n## ", 1)[0]
        for part in ("`Did:`", "handoff", "decision", "owner-queue line", "never seen the code"):
            self.assertIn(part, sect, part)

    def test_template_example_starts_plain(self):
        self.assertIn("plain sentence", TEMPLATE)
        self.assertIn("- Did: Visitors now", TEMPLATE)

    def test_verify_findings_plain(self):
        self.assertIn("plain sentence", VERIFY)


if __name__ == "__main__":
    unittest.main()
