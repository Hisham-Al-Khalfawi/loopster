"""Program briefs kit/engine/brief.py (FEATURES § 15.1, § 15.3, § 15.4; S029): normalising and fingerprints, the
four parts, parsing, the coverage check, the user CLAUDE.md read only inside its loop-kit block, copied skill text,
secret-looking values, skeleton → fill → check, the stale report and its limits, snapshots, topic, stamp, the CLI."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT / "engine"))
import brief  # noqa: E402

RULES = """# Loop worker rules — demo

Every worker session reads this file.

## General

- Work on the branch that is checked out. Never push to any remote.
- Stage explicit paths only. Never use git add with a dot.
  A continuation line of the same item.

## Project specifics

- Stack: bash and Python 3 standard library only.
- Release: bump `VERSION` and add a `CHANGELOG.md` entry for each release.
"""

PROMPT = "You are ONE worker session.\n"

STEPS = """<!-- program: demo-prog -->
# Loop tasks — demo

Program: a demo program.
Spec / plan: `docs/SPEC.md` § 2.

Owner decisions: keep it small.

## Context loading

- `cat loopster/RULES.md`.

## T1 — First topic

Context: the first topic.

- [ ] **S001** {rung:opus-medium est:7m tok:2M} Build a thing. Files: `kit/a.py`, `kit/new_file.py`. Verify: `true`
- [ ] **S002** {rung:opus-medium est:7m tok:2M after:S001} Test it. Files: `kit/a.py`. Verify: `true`

## Wrap up

- [ ] **S003** {rung:opus-medium est:7m tok:2M} Review the program. Verify: `true`
"""

REPO_CLAUDE = "# Repo notes\n\n- Use the kit source, never the installed copy.\n"

USER_CLAUDE = """# Owner standing instructions

- PRIVATE owner line that must never be read by any brief.

<!-- loop-kit:begin -->
## Loop

- Workers follow loopster/PROMPT.md and never ask questions.
<!-- loop-kit:end -->

- Another PRIVATE line outside the block, never read.
"""

SKILL = """# Skill demo

## Procedure

1. Read the whole request carefully before anything else, then list what it needs from the code.
2. Write the steps file in the scratchpad and check each step is about fifteen minutes long.
3. Hand off with new_program.sh and never start the work yourself in the chat session.
"""


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.repo = root / "repo"
        self.user = root / "home" / ".claude"
        (self.repo / "loopster").mkdir(parents=True)
        (self.repo / "docs").mkdir()
        (self.repo / "kit").mkdir()
        (self.repo / "skills" / "demo").mkdir(parents=True)
        self.user.mkdir(parents=True)
        self.w("loopster/RULES.md", RULES)
        self.w("loopster/PROMPT.md", PROMPT)
        self.w("loopster/TASKS.md", STEPS)
        self.w("CLAUDE.md", REPO_CLAUDE)
        self.w("docs/SPEC.md", "# Spec\n\n## 2. Things\n\nThe thing does X.\n")
        self.w("kit/a.py", "def a():\n    pass\n")
        self.w("skills/demo/SKILL.md", SKILL)
        (self.user / "CLAUDE.md").write_text(USER_CLAUDE, encoding="utf-8")
        self.steps = root / "steps.md"
        self.steps.write_text(STEPS, encoding="utf-8")
        self.ctx = brief.Ctx(self.repo, self.user)

    def w(self, rel, text):
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def skeleton(self):
        return brief.skeleton(self.ctx, STEPS)

    def filled(self):
        """The skeleton with every TODO filled: rules copied or listed not applicable, file maps described."""
        text = self.skeleton()
        out = []
        for line in text.split("\n"):
            if line.startswith("- `") and line.endswith(": TODO"):
                line = line[: -len("TODO")] + "not needed by this demo program"
            elif "— TODO" in line:
                line = line.replace("— TODO", "— `a`: what the topic does there")
            out.append(line)
        return "\n".join(out)

    def save(self, text, name="brief.md"):
        p = Path(self.tmp.name) / name
        p.write_text(text, encoding="utf-8")
        return p


class Normalising(unittest.TestCase):
    def test_crlf_bom_trailing_spaces_give_one_fingerprint(self):
        a = brief.fingerprint("line one\nline two\n")
        self.assertEqual(a, brief.fingerprint("﻿line one  \r\nline two\t\r\n\r\n\n"))
        self.assertEqual(a, brief.fingerprint(b"line one\rline two"))
        self.assertNotEqual(a, brief.fingerprint("line one\nline  two\n"))
        self.assertRegex(a, r"^[0-9a-f]{64}\Z")

    def test_invalid_utf8_is_replaced(self):
        self.assertEqual(brief.normalise(b"a\xffb"), "a�b")


class Parts(unittest.TestCase):
    DOC = ("# Title\n\nintro\n\n## A\n\na text\n\n### A.1\n\nsub\n\n```\n## not a heading\n```\n\n"
           "## B\n\nb text\n<!-- x:begin -->\ninside\n<!-- x:end -->\n")

    def test_whole(self):
        self.assertEqual(brief.part_text(self.DOC, "whole"), brief.normalise(self.DOC))

    def test_section_runs_to_next_heading_of_same_level_and_skips_fences(self):
        sec = brief.part_text(self.DOC, 'section "## A"')
        self.assertTrue(sec.startswith("## A\n"))
        self.assertIn("### A.1", sec)
        self.assertIn("## not a heading", sec)
        self.assertNotIn("## B", sec)
        self.assertEqual(brief.part_text(self.DOC, 'section "### A.1"').split("\n")[-1], "```")
        self.assertIsNone(brief.part_text(self.DOC, 'section "## C"'))

    def test_block_leaves_markers_out(self):
        self.assertEqual(brief.part_text(self.DOC, "block x"), "inside")
        self.assertIsNone(brief.part_text(self.DOC, "block y"))

    def test_header_drops_program_and_brief_lines(self):
        h = brief.part_text(STEPS, "header")
        self.assertNotIn("<!-- program:", h)
        self.assertIn("## Context loading", h)
        self.assertNotIn("## T1", h)
        with_brief = STEPS.replace("Spec / plan:", "Brief: `loopster/briefs/demo-prog.md` (compiled view)\nSpec / plan:")
        with_brief = with_brief.replace("demo-prog -->", "other-slug -->")
        self.assertEqual(brief.fingerprint(brief.part_text(with_brief, "header")), brief.fingerprint(h))

    def test_header_drops_queued_by_line(self):
        # new_program stamps `Queued-by:` on line 2 after the brief was built from the steps file (FEATURES § 20.4):
        # the installed header must keep the brief's fingerprint, else every brief program is stale from S001.
        h = brief.part_text(STEPS, "header")
        first, rest = STEPS.split("\n", 1)
        installed = first + "\nQueued-by: someone\n" + rest
        self.assertEqual(brief.fingerprint(brief.part_text(installed, "header")), brief.fingerprint(h))
        self.assertNotIn("Queued-by:", brief.part_text(installed, "header"))

    def test_bad_part_is_an_error(self):
        with self.assertRaises(ValueError):
            brief.part_text(self.DOC, "lines 1-3")


class RuleItems(unittest.TestCase):
    def test_items_and_headings(self):
        items = brief.rule_items(RULES)
        self.assertEqual([i.heading for i in items], ["Loop worker rules — demo", "General", "General",
                                                       "Project specifics", "Project specifics"])
        self.assertEqual(items[2].text, "Stage explicit paths only. Never use git add with a dot. "
                                        "A continuation line of the same item.")
        self.assertEqual(items[0].text, "Every worker session reads this file.")

    def test_block_markers_are_not_items(self):
        block = brief.part_text(USER_CLAUDE, "block loop-kit")
        self.assertEqual([i.text for i in brief.rule_items(block)],
                         ["Workers follow loopster/PROMPT.md and never ask questions."])


class SkeletonAndCheck(Fixture):
    def test_skeleton_shape(self):
        text = self.skeleton()
        b = brief.parse(text)
        self.assertEqual(b.slug, "demo-prog")
        keys = [s.key for s in b.sources]
        self.assertEqual(keys[:5], ["rules", "tasks-header", "claude-repo", "claude-user", "prompt"])
        self.assertIn("spec-spec", keys)
        self.assertEqual([t.id for t in b.topics], ["T1", "X2"])
        self.assertIn("- `kit/a.py` — TODO", text)
        self.assertIn("- `kit/new_file.py` (new) — TODO", text)
        self.assertIn("`claude-user` · `~/.claude/CLAUDE.md` · block loop-kit · sha256:", text)
        self.assertNotIn(str(self.user), text)
        self.assertNotIn("PRIVATE", text)
        for sub in ("Owner decisions", "Rules", "Commands", "Safety and privacy"):
            self.assertIn(f"### {sub}\n", text)
        res = brief.check(self.ctx, text, steps_text=STEPS)
        self.assertTrue(any("TODO" in e for e in res.errors), res.errors)

    def test_filled_skeleton_passes(self):
        res = brief.check(self.ctx, self.filled(), steps_text=STEPS)
        self.assertEqual(res.errors, [])

    def test_missing_rule_item_names_it(self):
        text = self.filled().replace('- `rules` § "General" "Stage explicit paths only. Never', "- dropped")
        res = brief.check(self.ctx, text, steps_text=STEPS)
        self.assertIn('not covered: rules § "General" "Stage explicit paths only. Never"', res.errors)

    def test_copied_item_covers_it_and_whole_section_line_covers_its_items(self):
        lines = [ln for ln in self.filled().split("\n") if not ln.startswith('- `rules` § "General"')]
        text = "\n".join(lines)
        text = text.replace("### Rules\n", "### Rules\n\n- Work on the branch that is checked out.\n  Never push to any"
                                           " remote. (rules § General)\n")
        res = brief.check(self.ctx, text, steps_text=STEPS)
        self.assertEqual(res.errors, ['not covered: rules § "General" "Stage explicit paths only. Never"'])
        text = text.replace("## Not applicable\n", '## Not applicable\n\n- `rules` § "General": the whole section is'
                                                   " covered elsewhere\n")
        self.assertEqual(brief.check(self.ctx, text, steps_text=STEPS).errors, [])

    def test_ambiguous_or_unknown_quote_fails(self):
        text = self.filled() + '- `rules` § "Project specifics" "Stack: bash": too short to say which item\n'
        text += '- `rules` § "General" "Nothing like this exists here": not a real item at all\n'
        errs = brief.check(self.ctx, text, steps_text=STEPS).errors
        self.assertTrue(any("at least 5 words" in e for e in errs), errs)
        self.assertTrue(any("matches no item" in e for e in errs), errs)
        dup = RULES + "\n## Again\n\n- Same words in a row here.\n- Same words in a row there.\n"
        self.w("loopster/RULES.md", dup)
        ctx = brief.Ctx(self.repo, self.user)
        text = brief.skeleton(ctx, STEPS).replace(": TODO", ": not needed by the demo")
        text = text.replace("— TODO", "— x")
        text += '- `rules` § "Again" "Same words in a row": an ambiguous quote here\n'
        errs = brief.check(ctx, text, steps_text=STEPS).errors
        self.assertTrue(any("matches 2 items" in e for e in errs), errs)

    def test_user_claude_outside_block_never_read(self):
        self.assertEqual(brief.read_part(self.ctx, "~/.claude/CLAUDE.md", "block loop-kit"),
                         "## Loop\n\n- Workers follow loopster/PROMPT.md and never ask questions.")
        with self.assertRaises(ValueError):
            brief.read_part(self.ctx, "~/.claude/CLAUDE.md", "whole")
        for alias in ("~/.claude/./CLAUDE.md", "~/.claude//CLAUDE.md", "~/.claude/claude.md"):   # S039
            with self.assertRaises(ValueError, msg=alias):
                brief.read_part(self.ctx, alias, "whole")
        # changing a line outside the block never makes the brief stale
        text = self.filled()
        (self.user / "CLAUDE.md").write_text(USER_CLAUDE.replace("Another PRIVATE", "Changed PRIVATE"), encoding="utf-8")
        self.assertEqual(brief.stale(self.ctx, brief.parse(text))["state"], "fresh")

    def test_required_sources_and_missing_paths(self):
        text = self.filled()
        no_rules = "\n".join(ln for ln in text.split("\n") if not ln.startswith("- `rules` · "))
        errs = brief.check(self.ctx, no_rules, steps_text=STEPS).errors
        self.assertIn("required source missing: rules", errs)
        (self.repo / "docs" / "SPEC.md").unlink()
        errs = brief.check(self.ctx, text, steps_text=STEPS).errors
        self.assertTrue(any("docs/SPEC.md" in e and "does not exist" in e for e in errs), errs)

    def test_stale_fingerprint_is_an_error(self):
        text = self.filled()
        self.w("loopster/RULES.md", RULES + "\n- Stack note: one more rule item that is new here.\n")
        errs = brief.check(brief.Ctx(self.repo, self.user), text, steps_text=STEPS).errors
        self.assertIn("stale: rules; reconcile the brief, then run brief stamp", errs)

    def test_topic_without_section_and_fixed_sections(self):
        text = self.filled()
        cut = text.index("## Topic X2")
        errs = brief.check(self.ctx, text[:cut] + text[text.index("## Not applicable"):], steps_text=STEPS).errors
        self.assertIn("topic X2 (Wrap up) has no section", errs)
        errs = brief.check(self.ctx, text.replace("## Shared\n", "## Shard\n"), steps_text=STEPS).errors
        self.assertIn("section missing: ## Shared", errs)
        errs = brief.check(self.ctx, text.replace(brief.MARKER, "<!-- nope -->"), steps_text=STEPS).errors
        self.assertTrue(any("marker" in e for e in errs), errs)

    def test_skill_pointer_needs_source_and_skill_text_copy_fails(self):
        text = self.filled().replace("### Skills\n", "### Skills\n\n- `demo` § \"Procedure\": when planning\n", 1)
        errs = brief.check(self.ctx, text, steps_text=STEPS).errors
        self.assertIn("skill pointer without its source: skill-demo", errs)
        src = ("- `skill-demo` · `skills/demo/SKILL.md` · section \"## Procedure\" · sha256:"
               + brief.fingerprint(brief.part_text(SKILL, 'section "## Procedure"')) + "\n")
        text = text.replace("- `prompt` ·", src + "- `prompt` ·")
        self.assertEqual(brief.check(self.ctx, text, steps_text=STEPS).errors, [])
        copied = text.replace("### Pitfalls\n", "### Pitfalls\n\n" + "\n".join(SKILL.split("\n")[4:7]) + "\n", 1)
        errs = brief.check(self.ctx, copied, steps_text=STEPS).errors
        self.assertTrue(any("skill text copied" in e and "skill-demo" in e for e in errs), errs)

    def test_secret_values_fail_and_are_not_printed(self):
        fake = "sk-" + "abcdefghij0123456789XYZ"
        for bad in (f"use {fake} here", "password = Hunter2Hunter2Hunter2x", "token: abcd1234" + "efgh5678ijkl",
                    "-----BEGIN RSA PRIVATE KEY-----", "https://bob:pa55word@example.com/x",
                    "ghp_" + "a1" * 18):
            errs = brief.check(self.ctx, self.filled().replace("### Commands\n", f"### Commands\n\n{bad}\n"),
                               steps_text=STEPS).errors
            self.assertTrue(any("secret-looking value" in e for e in errs), (bad, errs))
            self.assertFalse(any(fake in e or "Hunter2" in e or "pa55word" in e for e in errs), errs)
        for fine in ("token: `LOOPSTER_WEB_TOKEN_FILE_PATH`", "key: LOOPSTER_WORKER_LEAN_SETTING", "the token is read at run time"):
            self.assertEqual(brief.secret_findings(fine), [], fine)

    def test_warnings(self):
        text = self.filled().replace("- `kit/a.py` — `a`", "- `kit/gone.py` — `a`", 1)
        text = text.replace("### Pitfalls\n", "### Pitfalls\n\n" + ("word " * 3000) + "\n", 1)
        res = brief.check(self.ctx, text, steps_text=STEPS)
        self.assertEqual(res.errors, [])
        self.assertTrue(any("kit/gone.py" in w for w in res.warnings), res.warnings)
        self.assertTrue(any("tokens" in w and "T1" in w for w in res.warnings), res.warnings)


class Stale(Fixture):
    def setUp(self):
        super().setUp()
        self.text = self.filled()
        self.b = brief.parse(self.text)
        brief.write_snapshots(self.ctx, self.b)

    def test_fresh(self):
        r = brief.stale(self.ctx, self.b)
        self.assertEqual(r["state"], "fresh")
        self.assertEqual(r["stale"], [])

    def test_changed_with_snapshot_shows_lines(self):
        self.w("loopster/RULES.md", RULES.replace("- Stack: bash", "- Stack: zsh"))
        r = brief.stale(self.ctx, self.b, step="S002")
        self.assertEqual(r["state"], "stale")
        self.assertEqual(r["topic"], "T1")
        self.assertEqual(r["stale"], [{"key": "rules", "path": "loopster/RULES.md", "part": "whole", "change": "changed",
                                       "old": "snapshot", "lines": 2}])
        rep = r["report"]
        self.assertTrue(rep.startswith("Brief stale: 1 of 6 sources changed since the brief was built ("), rep)
        self.assertIn("- rules (loopster/RULES.md, whole): changed\n", rep)
        self.assertIn("  + - Stack: zsh and Python 3 standard library only.\n", rep)
        self.assertIn("  - - Stack: bash and Python 3 standard library only.\n", rep)
        self.assertTrue(rep.endswith("The changed lines above win over the brief.\n"))

    def test_no_snapshot_missing_source_and_prompt(self):
        import shutil
        shutil.rmtree(self.repo / "loopster" / ".state" / "brief-snap")
        self.w("loopster/RULES.md", RULES + "\n- New rule.\n")
        self.w("loopster/PROMPT.md", PROMPT + "More.\n")
        (self.repo / "docs" / "SPEC.md").unlink()
        rep = brief.stale(self.ctx, self.b)["report"]
        self.assertIn("- rules (loopster/RULES.md, whole): changed; old text not available: read this part\n", rep)
        self.assertIn("- prompt (loopster/PROMPT.md, whole): changed; it is your prompt already, nothing to read\n", rep)
        self.assertIn("- spec-spec (docs/SPEC.md, whole): missing on this machine; the brief's copy stands\n", rep)
        self.assertIn("3 of 6 sources changed", rep)

    def test_limits(self):
        self.w("loopster/RULES.md", RULES + "".join(f"- extra rule line number {i}\n" for i in range(150)))
        self.w("CLAUDE.md", REPO_CLAUDE + "".join(f"- repo line {i}\n" for i in range(70)))
        (self.user / "CLAUDE.md").write_text(USER_CLAUDE.replace("<!-- loop-kit:end -->", "".join(
            f"- user line {i}\n" for i in range(70)) + "<!-- loop-kit:end -->"), encoding="utf-8")
        self.w("docs/SPEC.md", self.repo.joinpath("docs/SPEC.md").read_text() + "".join(f"spec {i}\n" for i in range(70)))
        rep = brief.stale(self.ctx, self.b)["report"]
        self.assertIn("  … 90 more changed lines: read loopster/RULES.md, whole\n", rep)
        self.assertIn("  … 10 more changed lines: read CLAUDE.md, whole\n", rep)
        self.assertIn("  … 50 more changed lines: read docs/SPEC.md, whole\n", rep)
        changed = [ln for ln in rep.split("\n") if ln.startswith("  + ") or ln.startswith("  - ")]
        self.assertEqual(len(changed), 200)

    def test_cli_write_and_exit_codes(self):
        p = self.save(self.text)
        out = self.repo / "loopster" / ".state" / "brief-stale"
        args = ["stale", "--repo", str(self.repo), "--brief", str(p), "--step", "S001", "--write", str(out), "--json"]
        rc, so = run_main(args, self.user)
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(so)["state"], "fresh")
        self.assertFalse(out.exists())
        self.w("loopster/RULES.md", RULES + "\n- New.\n")
        rc, so = run_main(args, self.user)
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(so)["topic"], "T1")
        self.assertIn("rules (loopster/RULES.md, whole): changed", out.read_text(encoding="utf-8"))
        rc, _ = run_main(["stale", "--repo", str(self.repo), "--brief", str(p) + ".none", "--json"], self.user)
        self.assertEqual(rc, 3)

    def test_brief_line_default(self):
        (self.repo / "loopster" / "briefs").mkdir()
        (self.repo / "loopster" / "briefs" / "demo-prog.md").write_text(self.text, encoding="utf-8")
        tasks = STEPS.replace("Spec / plan:", "Brief: `loopster/briefs/demo-prog.md` (compiled view)\nSpec / plan:")
        self.w("loopster/TASKS.md", tasks)
        rc, so = run_main(["stale", "--repo", str(self.repo), "--json"], self.user)
        self.assertEqual((rc, json.loads(so)["state"]), (0, "fresh"))


class TopicAndStamp(Fixture):
    def test_topic_text(self):
        text = self.filled().replace("### Commands\n", "### Commands\n\n- run `true`\n")
        b = brief.parse(text)
        out = brief.topic_text(self.ctx, b, "S002")
        self.assertIn("## Shared", out)
        self.assertIn("- run `true`", out)
        self.assertIn("## Topic T1 — First topic", out)
        self.assertNotIn("## Topic X2", out)
        self.assertNotIn("## Not applicable", out)
        self.assertNotIn("Brief stale", out)
        state = self.repo / "loopster" / ".state"
        state.mkdir(parents=True, exist_ok=True)
        (state / "brief-stale").write_text("Brief stale: 1 of 6 sources changed.\n", encoding="utf-8")
        self.assertTrue(brief.topic_text(self.ctx, b, "S002").rstrip().endswith("Brief stale: 1 of 6 sources changed."))

    def test_missing_topic_line(self):
        text = self.filled()
        text = text[:text.index("## Topic X2")] + text[text.index("## Not applicable"):]
        out = brief.topic_text(self.ctx, brief.parse(text), "S003")
        self.assertIn("No topic section for X2: do the Context loading reads of loopster/TASKS.md.", out)

    def test_stamp_refreshes_and_refuses_on_errors(self):
        p = self.save(self.filled())
        self.w("loopster/RULES.md", RULES.replace("## General\n", "## General\n\n\n"))   # changes no rule item
        self.assertIn("stale: rules; reconcile the brief, then run brief stamp", brief.check(self.ctx, p.read_text()).errors)
        rc, _ = run_main(["stamp", str(p), "--repo", str(self.repo)], self.user)
        self.assertEqual(rc, 0)
        self.assertEqual(brief.check(self.ctx, p.read_text()).errors, [])
        snap = self.repo / "loopster" / ".state" / "brief-snap" / "demo-prog" / "rules.txt"
        self.assertIn("## General\n\n\n", snap.read_text(encoding="utf-8"))
        p.write_text(p.read_text().replace("## Shared\n", "## Shard\n"), encoding="utf-8")
        before = p.read_text()
        rc, _ = run_main(["stamp", str(p), "--repo", str(self.repo)], self.user)
        self.assertEqual(rc, 3)
        self.assertEqual(p.read_text(), before)


class Cli(Fixture):
    def test_skeleton_check_topic_round_trip(self):
        out = Path(self.tmp.name) / "sk.md"
        rc, _ = run_main(["skeleton", str(self.steps), "--out", str(out), "--repo", str(self.repo)], self.user)
        self.assertEqual(rc, 0)
        rc, so = run_main(["check", str(out), "--steps", str(self.steps), "--repo", str(self.repo), "--json"], self.user)
        self.assertEqual(rc, 1)
        self.assertFalse(json.loads(so)["ok"])
        p = self.save(self.filled())
        rc, so = run_main(["check", str(p), "--steps", str(self.steps), "--repo", str(self.repo)], self.user)
        self.assertEqual(rc, 0, so)
        rc, so = run_main(["topic", "S001", "--brief", str(p), "--repo", str(self.repo)], self.user)
        self.assertEqual(rc, 0)
        self.assertIn("## Topic T1", so)
        rc, _ = run_main(["frob"], self.user)
        self.assertEqual(rc, 2)

    def test_queued_brief_checks_against_its_queued_program(self):
        # S039: a brief in loopster/queue/briefs/<slug>.md is checked, stamped and stale-checked against the queued
        # program file of that slug (loopster/queue/*.md) when --steps is not given, not against the active TASKS.
        queued = STEPS.replace("demo-prog", "next-prog")
        self.w("loopster/queue/20260101000000-next-prog.md", queued)
        self.w("loopster/TASKS.md", STEPS.replace("Program: ", "Program: (another program) ", 1))
        text = brief.skeleton(self.ctx, queued)
        filled = "\n".join(ln[: -len("TODO")] + "not needed by this demo program"
                           if ln.startswith("- `") and ln.endswith(": TODO")
                           else ln.replace("— TODO", "— `a`: what the topic does there") for ln in text.split("\n"))
        p = self.w("loopster/queue/briefs/next-prog.md", filled)
        rc, so = run_main(["check", str(p), "--repo", str(self.repo)], self.user)
        self.assertEqual(rc, 0, so)
        rc, so = run_main(["stale", "--brief", str(p), "--repo", str(self.repo)], self.user)
        self.assertEqual((rc, so.strip()), (0, "brief: fresh"))
        self.w("loopster/queue/20260101000000-next-prog.md", queued.replace("Program: ", "Program: changed ", 1))
        rc, so = run_main(["check", str(p), "--repo", str(self.repo)], self.user)
        self.assertEqual(rc, 1)
        self.assertIn("stale: tasks-header", so)
        rc, so = run_main(["stamp", str(p), "--repo", str(self.repo)], self.user)
        self.assertEqual(rc, 0, so)
        rc, so = run_main(["check", str(p), "--repo", str(self.repo)], self.user)
        self.assertEqual(rc, 0, so)

    def test_script_runs_and_loop_kit_forwards(self):
        p = self.save(self.filled())
        env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.user))
        r = subprocess.run([sys.executable, "-B", str(KIT / "engine" / "brief.py"), "check", str(p), "--repo",
                            str(self.repo)], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        # loop-kit brief: no loopster/engine/brief.py in this repository, so the kit's runs; relative paths from cwd
        lk = [sys.executable, "-B", str(KIT / "engine" / "cli.py"), "--kit", str(KIT), "brief"]
        r = subprocess.run(lk + ["check", p.name, "--repo", str(self.repo)], capture_output=True, text=True,
                           env=env, cwd=str(p.parent))
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertIn("brief.md: ok (0 errors", r.stdout)
        r = subprocess.run(lk + ["topic", "S001", "--brief", str(p), "--repo", str(self.repo)], capture_output=True,
                           text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("## Topic T1 — First topic", r.stdout)
        r = subprocess.run(lk + ["--repo", str(self.repo)], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 2)


def run_main(argv, user):
    buf = io.StringIO()
    old = os.environ.get("CLAUDE_CONFIG_DIR")
    os.environ["CLAUDE_CONFIG_DIR"] = str(user)
    try:
        with redirect_stdout(buf):
            rc = brief.main(argv)
    finally:
        if old is None:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
        else:
            os.environ["CLAUDE_CONFIG_DIR"] = old
    return rc, buf.getvalue()


if __name__ == "__main__":
    unittest.main()
