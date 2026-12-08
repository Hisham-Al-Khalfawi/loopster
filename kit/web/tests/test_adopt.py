"""Adoption of older projects, kit/engine/adopt.py (FEATURES § 22.2, 22.3, 22.5, 22.8, 22.9; S002): every rule and
reason, the open-steps count, the Knowledge files topic pattern, the settings layers, the S000b tag (tier, tier with
effort, rung) and its calibration, the insertion place (plain, after S000r, idempotent, CRLF kept), and the `plan`
JSON and exit codes for each § 22.9 fixture; S003: the bootstrap template `kit/templates/adopt-knowledge.md` and
`knowledge-program` (renders, passes plan_lint with 0 errors, a tier tag and `Verify:` on every step, no project name,
found where setup installs the templates)."""
import os
import re
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT / "engine"))
import adopt  # noqa: E402


def program(slug, n_open, topic="T1 — Work", header_extra="", done=0):
    lines = [f"<!-- program: {slug} -->", f"# Loop tasks — {slug}", "", "Spec / plan: docs/x.md"]
    if header_extra:
        lines.append(header_extra)
    lines += ["", "## Context loading", "", "- read RULES", "", f"## {topic}", ""]
    for i in range(done):
        lines.append(f"- [x] **S9{i:02d}** {{tier:t3 est:5m tok:1M}} done step. Verify: true")
    for i in range(n_open):
        lines.append(f"- [ ] **S{i + 1:03d}** {{tier:t3 est:5m tok:1M}} step {i + 1}. Verify: true")
    return "\n".join(lines) + "\n"


class Repo:
    """A fixture project: <tmp>/loopster with optional knowledge, queue, briefs, archive; code under src/."""

    def __init__(self, code=True, knowledge=False):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.ld = self.root / "loopster"
        (self.ld / "queue").mkdir(parents=True)
        (self.ld / "TASKS.md").write_text(program("active", 3), encoding="utf-8")
        if code:
            (self.root / "src").mkdir()
            (self.root / "src" / "app.py").write_text("def main():\n    return 1\n", encoding="utf-8")
        if knowledge:
            self.knowledge()

    def knowledge(self, names=adopt.KNOWLEDGE_FILES):
        (self.ld / "knowledge").mkdir(exist_ok=True)
        for n in names:
            (self.ld / "knowledge" / n).write_text("x\n", encoding="utf-8")

    def queue(self, name, text):
        p = self.ld / "queue" / name
        p.write_text(text, encoding="utf-8")
        return p

    def conf(self, **kv):
        (self.ld / "models.conf").write_text("".join(f"{k}={v}\n" for k, v in kv.items()), encoding="utf-8")

    def close(self):
        self._tmp.cleanup()


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = adopt.main(argv)
    return rc, out.getvalue(), err.getvalue()


class Base(unittest.TestCase):
    def repo(self, **kw):
        r = Repo(**kw)
        self.addCleanup(r.close)
        return r

    def plan(self, r, pf=None, environ=None):
        return adopt.plan(r.root, pf, environ=environ if environ is not None else {})


class PureFunctions(unittest.TestCase):
    def test_open_steps(self):
        self.assertEqual(adopt.open_steps(program("a", 12, done=3)), 12)
        self.assertEqual(adopt.open_steps(program("a", 0, done=2)), 0)
        text = program("a", 2) + "- [ ] **S000r** {tier:t4} review\n- [~] **S050** deferred\n  - [ ] not a step line\n"
        self.assertEqual(adopt.open_steps(text), 3)
        self.assertEqual(adopt.open_steps(program("a", 4).replace("\n", "\r\n")), 4)

    def test_knowledge_topic_pattern(self):
        for h in ("## T1 — Knowledge files", "## T0 - knowledge files (kit 4.2)", "## Knowledge files",
                  "## T2: Knowledge Files", "## T3b — Knowledge files  "):
            self.assertTrue(adopt.has_knowledge_topic("x\n" + h + "\n"), h)
        for h in ("## T3 — Knowledge files viewer", "### T1 — Knowledge files", "## T1 — The knowledge files",
                  "Knowledge files"):
            self.assertFalse(adopt.has_knowledge_topic("x\n" + h + "\n"), h)

    def test_knowledge_decision_order(self):
        d = adopt.knowledge_decision
        ok = dict(adopt="on", knowledge="1", missing=["map.md"], own_topic=False, slug="big", ran_before=False,
                  mappable=True)
        self.assertEqual(d(**ok), (True, "missing"))
        for change, reason in ((dict(adopt="off"), "adopt-off"), (dict(knowledge="0"), "knowledge-off"),
                               (dict(missing=[]), "present"), (dict(own_topic=True), "own-topic"),
                               (dict(slug="knowledge-files"), "bootstrap"), (dict(ran_before=True), "ran-before"),
                               (dict(mappable=False), "nothing-to-map")):
            self.assertEqual(d(**{**ok, **change}), (False, reason), change)
        self.assertEqual(d(**{**ok, "adopt": "off", "missing": []}), (False, "adopt-off"))

    def test_brief_decision_order(self):
        d = adopt.brief_decision
        ok = dict(adopt="on", brief="1", has_program=True, knowledge_first=False, brief_line=False, brief_file=False,
                  queued_brief=False, own_topic=False, has_s000b=False, n_open=10, minimum=10)
        self.assertEqual(d(**ok), (True, "open-steps"))
        for change, reason in ((dict(adopt="off"), "adopt-off"), (dict(brief="0"), "brief-off"),
                               (dict(has_program=False), "no-program"), (dict(knowledge_first=True), "knowledge-first"),
                               (dict(brief_line=True), "brief-line"), (dict(brief_file=True), "brief-file"),
                               (dict(queued_brief=True), "queued-brief"), (dict(own_topic=True), "own-topic"),
                               (dict(has_s000b=True), "has-s000b"), (dict(n_open=9), "below-min")):
            self.assertEqual(d(**{**ok, **change}), (False, reason), change)
        self.assertEqual(d(**{**ok, "n_open": 0, "minimum": 0}), (True, "open-steps"))

    def test_tag_from_tier_and_rung(self):
        self.assertTrue(adopt.brief_step_line("big", "t5").startswith("- [ ] **S000b** {tier:t5 est:15m tok:5M} Brief"))
        self.assertIn("{tier:t5-xhigh est:15m tok:5M}", adopt.brief_step_line("big", "t5-xhigh"))
        self.assertIn("{rung:opus-high est:9m tok:2.5M}", adopt.brief_step_line("big", "opus-high", "9m", "2.5M"))
        self.assertIn("{rung:codex:gpt-6.2-sol-medium ", adopt.brief_step_line("big", "codex:gpt-6.2-sol-medium"))

    def test_step_line_text(self):
        line = adopt.brief_step_line("big", "t5")
        self.assertNotIn("\n", line)
        self.assertIn("--out loopster/briefs/big.md", line)
        self.assertIn("`` Brief: `loopster/briefs/big.md` (compiled view; loopster/RULES.md, CLAUDE.md and the spec "
                      "stay the source of truth) ``", line)
        self.assertIn("(`grep -n '{#k-' loopster/knowledge/*.md`)", line)
        self.assertTrue(line.endswith("`grep -n '^Brief: ' loopster/TASKS.md` prints one line."))
        self.assertNotIn("{slug}", line)

    def _rows(self, n, extra=()):
        rows = []
        for i in range(n):
            rows.append({"program": f"p{i}", "step": "S000b", "attempt": 1, "secs": 600 + 60 * i,
                         "tokens_total": 4_000_000 + 100_000 * i, "outcome": "failed"})
            rows.append({"program": f"p{i}", "step": "S000b", "attempt": 2, "secs": 61,
                         "tokens_total": 1_000_000, "outcome": "done"})
        return rows + list(extra)

    def test_calibrate_needs_five(self):
        self.assertEqual(adopt.calibrate(self._rows(4)), ("15m", "5M", False, 4))
        self.assertEqual(adopt.calibrate([]), ("15m", "5M", False, 0))

    def test_calibrate_five(self):
        noise = [{"program": "q", "step": "S000b", "attempt": 1, "secs": 9999, "tokens_total": 1, "outcome": "failed"},
                 {"program": "r", "step": "S001", "attempt": 1, "secs": 9999, "tokens_total": 1, "outcome": "done"}]
        est, tok, cal, n = adopt.calibrate(self._rows(5, noise))
        # totals per step: secs 661, 721, 781, 841, 901 → median 781 s → 14 min; tokens 5.0M … 5.4M → median 5.2M
        self.assertEqual((est, tok, cal, n), ("14m", "5.2M", True, 5))

    def test_insert_plain(self):
        text = program("big", 3)
        line = adopt.brief_step_line("big", "t5")
        new = adopt.insert_brief_step(text, line)
        lines = new.split("\n")
        i = lines.index(line)
        self.assertTrue(lines[i + 1].startswith("- [ ] **S001**"))
        self.assertEqual(new.replace(line + "\n", ""), text)

    def test_insert_after_review_and_done(self):
        text = program("big", 3, done=2).replace("## T1 — Work",
                                                 "## T0 — Plan review\n\n- [ ] **S000r** {tier:t4} review\n\n## T1 — Work")
        new = adopt.insert_brief_step(text, "LINE")
        lines = new.split("\n")
        self.assertLess(lines.index("- [ ] **S000r** {tier:t4} review"), lines.index("LINE"))
        self.assertTrue(lines[lines.index("LINE") + 1].startswith("- [ ] **S001**"))

    def test_insert_idempotent_any_state(self):
        for mark in (" ", "x", "~"):
            text = program("big", 3) + f"- [{mark}] **S000b** brief\n"
            self.assertEqual(adopt.insert_brief_step(text, "LINE"), text)

    def test_insert_keeps_crlf(self):
        text = program("big", 2).replace("\n", "\r\n")
        new = adopt.insert_brief_step(text, "LINE")
        self.assertIn("\r\nLINE\r\n- [ ] **S001**", new)
        self.assertNotIn("\n", new.replace("\r\n", ""))

    def test_insert_needs_open_step(self):
        with self.assertRaises(ValueError):
            adopt.insert_brief_step(program("big", 0, done=2), "LINE")


class PlanFixtures(Base):
    """The § 22.9 fixtures (Python layer)."""

    def test_older_project_with_queued_programs(self):
        r = self.repo()
        big = r.queue("20260101000000-big.md", program("big", 12))
        r.queue("20260102000000-small.md", program("small", 4))
        active = (r.ld / "TASKS.md").read_bytes()
        p = self.plan(r)
        self.assertEqual(p["program"], "big")
        self.assertEqual(p["file"], "loopster/queue/20260101000000-big.md")
        self.assertEqual(p["open_steps"], 12)
        self.assertEqual(p["knowledge"], {"needed": True, "reason": "missing",
                                          "missing": ["map.md", "facts.md", "contracts.md"]})
        self.assertEqual(p["brief"]["reason"], "knowledge-first")
        self.assertFalse(p["brief"]["needed"])
        self.assertEqual((r.ld / "TASKS.md").read_bytes(), active)
        self.assertFalse((r.ld / "knowledge").exists())
        # the bootstrap ran: files exist, archived; big gets S000b, small does not
        r.knowledge()
        (r.ld / "archive" / "20260103-0101-knowledge-files").mkdir(parents=True)
        p = self.plan(r)
        self.assertEqual(p["knowledge"]["reason"], "present")
        self.assertEqual(p["brief"], {"needed": True, "reason": "open-steps", "open_steps": 12, "min": 10})
        big.unlink()
        p = self.plan(r)
        self.assertEqual((p["program"], p["brief"]["reason"], p["brief"]["needed"]), ("small", "below-min", False))

    def test_with_knowledge(self):
        r = self.repo(knowledge=True)
        r.queue("20260101000000-big.md", program("big", 12))
        p = self.plan(r)
        self.assertEqual((p["knowledge"]["needed"], p["knowledge"]["reason"]), (False, "present"))
        self.assertEqual((p["brief"]["needed"], p["brief"]["reason"]), (True, "open-steps"))

    def test_with_knowledge_topic(self):
        r = self.repo()
        r.queue("20260101000000-kn.md", program("kn", 15, topic="T1 — Knowledge files"))
        p = self.plan(r)
        self.assertEqual(p["knowledge"]["reason"], "own-topic")
        self.assertEqual(p["brief"]["reason"], "own-topic")
        self.assertFalse(p["knowledge"]["needed"] or p["brief"]["needed"])

    def test_with_queue_brief(self):
        r = self.repo(knowledge=True)
        r.queue("20260101000000-big.md", program("big", 12))
        (r.ld / "queue" / "briefs").mkdir()
        (r.ld / "queue" / "briefs" / "big.md").write_text("brief\n", encoding="utf-8")
        self.assertEqual(self.plan(r)["brief"]["reason"], "queued-brief")

    def test_small_program_and_min_zero(self):
        r = self.repo(knowledge=True)
        r.queue("20260101000000-small.md", program("small", 4))
        self.assertEqual(self.plan(r)["brief"], {"needed": False, "reason": "below-min", "open_steps": 4, "min": 10})
        r.conf(LOOPSTER_ADOPT_BRIEF_MIN=0)
        self.assertEqual(self.plan(r)["brief"], {"needed": True, "reason": "open-steps", "open_steps": 4, "min": 0})

    def test_adopt_off(self):
        r = self.repo()
        r.queue("20260101000000-big.md", program("big", 12))
        r.conf(LOOPSTER_ADOPT="off")
        p = self.plan(r)
        self.assertEqual(p["adopt"], "off")
        self.assertEqual((p["knowledge"]["reason"], p["brief"]["reason"]), ("adopt-off", "adopt-off"))

    def test_other_reasons(self):
        r = self.repo()
        r.queue("20260101000000-big.md", program("big", 12))
        r.conf(LOOPSTER_KNOWLEDGE=0, LOOPSTER_BRIEF=0)
        p = self.plan(r)
        self.assertEqual((p["knowledge"]["reason"], p["brief"]["reason"]), ("knowledge-off", "brief-off"))
        r.conf()
        (r.ld / "archive" / "20260103-0101-knowledge-files").mkdir(parents=True)
        p = self.plan(r)
        self.assertEqual((p["knowledge"]["reason"], p["brief"]["reason"]), ("ran-before", "open-steps"))

    def test_brief_line_file_s000b_and_bootstrap(self):
        r = self.repo(knowledge=True)
        f = r.queue("20260101000000-big.md", program("big", 12, header_extra="Brief: `loopster/briefs/big.md`"))
        self.assertEqual(self.plan(r)["brief"]["reason"], "brief-line")
        f.write_text(program("big", 12), encoding="utf-8")
        (r.ld / "briefs").mkdir()
        (r.ld / "briefs" / "big.md").write_text("b\n", encoding="utf-8")
        self.assertEqual(self.plan(r)["brief"]["reason"], "brief-file")
        (r.ld / "briefs" / "big.md").unlink()
        f.write_text(program("big", 12) + "- [x] **S000b** done\n", encoding="utf-8")
        self.assertEqual(self.plan(r)["brief"]["reason"], "has-s000b")
        r2 = self.repo(knowledge=False)
        f2 = r2.queue("20260101000000-knowledge-files.md", program("knowledge-files", 6))
        self.assertEqual(self.plan(r2, f2)["knowledge"]["reason"], "bootstrap")

    def test_empty_project_nothing_to_map(self):
        r = self.repo(code=False)
        (r.root / ".hidden").mkdir()
        (r.root / ".hidden" / "x.py").write_text("x = 1\n", encoding="utf-8")
        r.queue("20260101000000-big.md", program("big", 12))
        p = self.plan(r)
        self.assertEqual(p["knowledge"]["reason"], "nothing-to-map")
        self.assertEqual(p["brief"]["reason"], "open-steps")
        self.assertFalse((r.ld / "knowledge").exists())

    def test_partial_knowledge_lists_missing_in_order(self):
        r = self.repo()
        r.knowledge(("facts.md",))
        r.queue("20260101000000-big.md", program("big", 12))
        self.assertEqual(self.plan(r)["knowledge"]["missing"], ["map.md", "contracts.md"])

    def test_no_program(self):
        r = self.repo(knowledge=True)
        p = self.plan(r)
        self.assertEqual((p["program"], p["file"], p["open_steps"]), (None, None, None))
        self.assertEqual(p["brief"], {"needed": False, "reason": "no-program"})

    def test_settings_layers(self):
        r = self.repo(knowledge=True)
        s = self.plan(r)["settings"]
        self.assertEqual(s, {"LOOPSTER_ADOPT": "on", "LOOPSTER_ADOPT_BRIEF_MIN": "10", "LOOPSTER_ADOPT_TIER": "t5",
                             "LOOPSTER_KNOWLEDGE": "1", "LOOPSTER_BRIEF": "1"})
        s = self.plan(r, environ={"LOOPSTER_ADOPT_TIER": "t5-xhigh", "LOOPSTER_ADOPT_BRIEF_MIN": "3"})["settings"]
        self.assertEqual((s["LOOPSTER_ADOPT_TIER"], s["LOOPSTER_ADOPT_BRIEF_MIN"]), ("t5-xhigh", "3"))
        r.conf(LOOPSTER_ADOPT_TIER="opus-high")   # models.conf wins over the environment
        s = self.plan(r, environ={"LOOPSTER_ADOPT_TIER": "t5-xhigh"})["settings"]
        self.assertEqual(s["LOOPSTER_ADOPT_TIER"], "opus-high")


class Cli(Base):
    def test_plan_json_and_text(self):
        r = self.repo(knowledge=True)
        r.queue("20260101000000-big.md", program("big", 12))
        rc, out, _ = run(["plan", "--repo", str(r.root), "--json"])
        self.assertEqual(rc, 0)
        d = json.loads(out)
        self.assertEqual(list(d), ["version", "adopt", "program", "file", "open_steps", "knowledge", "brief",
                                   "settings"])
        self.assertEqual(d["version"], 1)
        rc, out, _ = run(["plan", "--repo", str(r.root)])
        self.assertEqual((rc, out), (0, "knowledge: not needed (present)\nbrief: needed (open-steps)\n"))

    def test_plan_program_file(self):
        r = self.repo(knowledge=True)
        f = r.root / "prepared.md"
        f.write_text(program("prep", 2), encoding="utf-8")
        rc, out, _ = run(["plan", "--repo", str(r.root), "--program-file", str(f), "--json"])
        self.assertEqual((rc, json.loads(out)["file"], json.loads(out)["brief"]["reason"]),
                         (0, "prepared.md", "below-min"))

    def test_exit_codes(self):
        r = self.repo(knowledge=True)
        self.assertEqual(run([])[0], 2)
        self.assertEqual(run(["plan", "--bogus"])[0], 2)
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(run(["plan", "--repo", tmp])[0], 3)
        self.assertEqual(run(["plan", "--repo", str(r.root), "--program-file", str(r.root / "nope.md")])[0], 3)
        bad = r.root / "bad.md"
        bad.write_text("# no program line\n- [ ] **S001** x\n", encoding="utf-8")
        self.assertEqual(run(["plan", "--repo", str(r.root), "--program-file", str(bad)])[0], 3)
        self.assertEqual(run(["brief-step", "Bad_Slug", "--repo", str(r.root)])[0], 3)
        self.assertEqual(run(["brief-step", "big", "--repo", str(r.root), "--insert", str(r.ld / "TASKS.md")])[0], 3)
        empty = r.queue("20260101000000-done.md", program("done", 0, done=2))
        self.assertEqual(run(["brief-step", "done", "--repo", str(r.root), "--insert", str(empty)])[0], 3)

    def test_brief_step_print_and_insert(self):
        r = self.repo(knowledge=True)
        rc, out, _ = run(["brief-step", "big", "--repo", str(r.root)])
        self.assertEqual((rc, out), (0, adopt.brief_step_line("big", "t5") + "\n"))
        f = r.queue("20260101000000-big.md", program("big", 12).replace("\n", "\r\n"))
        rc, out, _ = run(["brief-step", "big", "--repo", str(r.root), "--insert", str(f), "--json"])
        d = json.loads(out)
        self.assertEqual((rc, d["inserted"], d["tag"], d["est"], d["tok"], d["calibrated"], d["samples"]),
                         (0, True, "tier:t5", "15m", "5M", False, 0))
        once = f.read_bytes()
        self.assertEqual(once.count(b"**S000b**"), 1)
        self.assertIn(b"\r\n" + d["line"].encode() + b"\r\n- [ ] **S001**", once)
        rc, out, _ = run(["brief-step", "big", "--repo", str(r.root), "--insert", str(f), "--json"])
        self.assertEqual((rc, json.loads(out)["inserted"], f.read_bytes()), (0, False, once))
        self.assertEqual(self.plan(r)["brief"]["reason"], "has-s000b")

    def test_brief_step_calibrated_from_metrics(self):
        r = self.repo(knowledge=True)
        r.conf(LOOPSTER_ADOPT_TIER="t5-xhigh")
        rows = [{"program": f"p{i}", "step": "S000b", "attempt": 1, "secs": 300, "tokens_total": 2_000_000,
                 "outcome": "done"} for i in range(3)]
        (r.ld / "metrics.jsonl").write_text("".join(json.dumps(x) + "\n" for x in rows), encoding="utf-8")
        arch = r.ld / "archive" / "20260101-0000-p9"
        arch.mkdir(parents=True)
        more = [{"program": "p9", "step": "S000b", "attempt": 1, "secs": 300, "tokens_total": 2_000_000,
                 "outcome": "done"}, {"program": "p8", "step": "S000b", "attempt": 1, "secs": 300,
                                      "tokens_total": 2_000_000, "outcome": "done"}]
        (arch / "metrics.jsonl").write_text("".join(json.dumps(x) + "\n" for x in more) + "not json\n",
                                            encoding="utf-8")
        d = adopt.brief_step(r.root, "big", environ={})
        self.assertEqual((d["tag"], d["est"], d["tok"], d["calibrated"], d["samples"]),
                         ("tier:t5-xhigh", "5m", "2M", True, 5))
        self.assertIn("{tier:t5-xhigh est:5m tok:2M}", d["line"])


class Notice(Base):
    """S007 (§ 22.7): the install and upgrade notice from `plan --notice`; only the lines that apply."""

    def notice(self, r, environ=None):
        return adopt.notice_lines(self.plan(r, environ=environ))

    def test_knowledge_and_brief_lines(self):
        r = self.repo()
        r.queue("20261201000000-big.md", program("big", 12))
        lines = self.notice(r)
        self.assertEqual(lines[0], "Adoption (Loopster 4.10, LOOPSTER_ADOPT=on): at the next program start")
        self.assertEqual(lines[1], "- knowledge files: missing map.md, facts.md, contracts.md; "
                                   'a generated program "knowledge-files" runs first')
        self.assertEqual(len(lines), 3)  # big's brief is decided at its own start (knowledge-first)
        self.assertTrue(lines[-1].startswith("The active program is not changed. Details: loopster adopt plan."))

    def test_brief_line_with_knowledge_present(self):
        r = self.repo(knowledge=True)
        r.queue("20261201000000-big.md", program("big", 12))
        self.assertEqual(self.notice(r)[1:-1],
                         ["- brief: big (12 open steps) gets a first step S000b that writes its brief"])

    def test_nothing_queued_brief_line_reads_the_minimum(self):
        r = self.repo()
        r.conf(LOOPSTER_ADOPT_BRIEF_MIN=7)
        self.assertEqual(self.notice(r)[2],
                         "- brief: a program of 7 or more open steps without a brief gets a first step S000b")

    def test_no_notice_when_off_or_nothing_to_adopt(self):
        r = self.repo(knowledge=True)
        self.assertEqual(self.notice(r), [])
        r.queue("20261201000000-small.md", program("small", 4))
        self.assertEqual(self.notice(r), [])
        r2 = self.repo()
        r2.conf(LOOPSTER_ADOPT="off")
        self.assertEqual(self.notice(r2), [])

    def test_cli_notice_prints_nothing_or_the_lines(self):
        r = self.repo(knowledge=True)
        self.assertEqual(run(["plan", "--notice", "--repo", str(r.root)]), (0, "", ""))
        r.queue("20261201000000-big.md", program("big", 12))
        rc, out, _ = run(["plan", "--notice", "--repo", str(r.root)])
        self.assertEqual(rc, 0)
        self.assertIn("- brief: big (12 open steps)", out)


ROOT = KIT.parent
TEMPLATE = KIT / "templates" / "adopt-knowledge.md"


class KnowledgeProgram(Base):
    def render(self, r, *extra):
        out = r.ld / ".state" / "adopt-knowledge.md"
        rc, o, e = run(["knowledge-program", "--repo", str(r.root), "--out", str(out), *extra])
        self.assertEqual(rc, 0, e)
        return out, o

    def test_renders_with_placeholders_filled(self):
        r = self.repo()
        r.knowledge(("facts.md",))
        out, o = self.render(r, "--json")
        d = json.loads(o)
        self.assertEqual(d, {"slug": "knowledge-files", "file": "loopster/.state/adopt-knowledge.md", "steps": 6,
                             "missing": ["map.md", "contracts.md"]})
        text = out.read_text(encoding="utf-8")
        self.assertNotIn("{{", text)
        self.assertTrue(text.startswith("<!-- program: knowledge-files -->\nQueued-by: loopster-adopt\n"))
        self.assertIn("(missing: map.md, contracts.md)", text)
        self.assertIn(f"Generated by Loopster {adopt.kit_version()} on ", text)
        self.assertNotIn("\r", text)
        self.assertEqual(adopt.common.program_slug(text), "knowledge-files")
        rc, o, _ = run(["knowledge-program", "--repo", str(r.root), "--out", str(out)])
        self.assertEqual((rc, o.strip()), (0, "loopster/.state/adopt-knowledge.md: knowledge-files, 6 steps "
                                                "(missing: map.md, contracts.md)"))

    def test_render_pure(self):
        t = "a {{MISSING}} b {{KIT_VERSION}} c {{DATE}}"
        self.assertEqual(adopt.render_knowledge_program(t, ["map.md", "facts.md"], "4.10.0", "2026-12-08"),
                         "a map.md, facts.md b 4.10.0 c 2026-12-08")

    def test_passes_plan_lint_tiers_and_verify(self):
        import plan_lint
        text = adopt.render_knowledge_program(TEMPLATE.read_text(encoding="utf-8"),
                                              list(adopt.KNOWLEDGE_FILES), "4.10.0", "2026-12-08")
        res = plan_lint.lint(text)
        self.assertEqual(res["errors"], [])
        steps = adopt.common.parse_tasks(text)
        self.assertEqual([s.id for s in steps], ["S001", "S002", "S003", "S004", "S005", "S006"])
        tags = {"S001": "tier:t3 est:12m tok:3M", "S002": "tier:t4 est:10m tok:3M", "S003": "tier:t3 est:12m tok:3M",
                "S004": "tier:t4 est:15m tok:4M", "S005": "tier:t2 est:8m tok:2M", "S006": "tier:t5 est:15m tok:5M"}
        for s in steps:
            self.assertIn("{" + tags[s.id] + "}", s.line, s.id)
            self.assertIn("Verify:", s.line, s.id)
            self.assertNotIn("after:", s.line, s.id)
        self.assertTrue(adopt.has_knowledge_topic(text))
        self.assertIn("may insert", steps[1].line.lower())
        self.assertIn("review", steps[-1].line.lower())

    def test_generic_no_project_names(self):
        text = TEMPLATE.read_text(encoding="utf-8")
        self.assertEqual(sorted(set(re.findall(r"{{([A-Z_]+)}}", text))), ["DATE", "KIT_VERSION", "MISSING"])
        low = text.lower()
        words = ["/home/", "@", "~/"]
        pat = ROOT / "tools" / "privacy_patterns.txt"   # internal, never exported: the owner's project words
        if pat.is_file():
            words += [w.strip().lower() for w in pat.read_text(encoding="utf-8").splitlines()
                      if w.strip() and not w.lstrip().startswith("#")]
        for word in words:
            self.assertNotIn(word, low, word)

    def test_not_offered_by_loopster_new(self):
        idx = json.loads((KIT / "templates" / "index.json").read_text(encoding="utf-8"))["templates"]
        self.assertNotIn("adopt-knowledge.md", [t["file"] for t in idx])

    def test_installed_where_setup_puts_templates(self):
        # setup.sh / setup.ps1 copy every file of kit/templates/ into <kit home>/templates/ (the repository's
        # loopster/ gets no templates folder): the installed engine finds the template there.
        self.assertRegex((ROOT / "setup.sh").read_text(encoding="utf-8"), r"for d in [^;]*\btemplates\b")
        self.assertRegex((ROOT / "setup.ps1").read_text(encoding="utf-8"), r"foreach \(\$sub in [^)]*'templates'")
        r = self.repo()
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as eng:
            (Path(home) / "templates").mkdir()
            (Path(home) / "templates" / "adopt-knowledge.md").write_bytes(TEMPLATE.read_bytes())
            old_here, old_env = adopt.HERE, dict(os.environ)
            try:
                adopt.HERE = str(Path(eng) / "engine")      # an installed engine: no templates/ beside it
                os.environ.pop("LOOPSTER_TEMPLATES_DIR", None)
                os.environ["LOOPSTER_HOME"] = home
                self.assertEqual(adopt.template_paths()[-1], Path(home) / "templates" / "adopt-knowledge.md")
                out, _ = self.render(r)
                self.assertIn("<!-- program: knowledge-files -->", out.read_text(encoding="utf-8"))
                os.environ["LOOPSTER_HOME"] = str(Path(eng) / "nohome")
                rc, _, e = run(["knowledge-program", "--repo", str(r.root), "--out", str(r.root / "x.md")])
                self.assertEqual(rc, 3)
                self.assertIn("adopt-knowledge.md is missing", e)
            finally:
                adopt.HERE = old_here
                os.environ.clear()
                os.environ.update(old_env)

    def test_usage_and_refused(self):
        self.assertEqual(run(["knowledge-program", "--repo", "."])[0], 2)
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(run(["knowledge-program", "--repo", tmp, "--out", str(Path(tmp) / "o.md")])[0], 3)


if __name__ == "__main__":
    unittest.main()


class Settings(unittest.TestCase):
    """S004: the three § 22.4 keys in the controls catalogue (Worker, 4.10, next program), their help records,
    the validation (LOOPSTER_ADOPT_TIER refuses max and ultra), and both runners' RUNNER_KEYS."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(KIT))
        import controls
        cls.c = controls

    def test_catalogue(self):
        cat = self.c.CATALOGUE
        for key, typ, default in (("LOOPSTER_ADOPT", "enum", "on"), ("LOOPSTER_ADOPT_BRIEF_MIN", "int", "10"),
                                  ("LOOPSTER_ADOPT_TIER", "rung", "t5")):
            spec = cat[key]
            self.assertEqual((spec["group"], spec["type"], spec["default"], spec["since"], spec["applies"]),
                             ("Worker", typ, default, "4.10", "next program"), key)
            rec = self.c.help_record(key)[2]
            for field in ("what", "when", "effect", "default", "range", "example", "caution"):
                self.assertTrue(rec.get(field), f"{key}: help field {field} empty")

    def test_validation(self):
        v = self.c.validate_value
        lad = ["sonnet-medium", "opus-high", "opus-max"]
        self.assertEqual(v("LOOPSTER_ADOPT", "off", lad), "off")
        for bad in ("maybe",):
            with self.assertRaises(self.c.ControlError):
                v("LOOPSTER_ADOPT", bad, lad)
        self.assertEqual(str(v("LOOPSTER_ADOPT_BRIEF_MIN", "0", lad)), "0")
        with self.assertRaises(self.c.ControlError):
            v("LOOPSTER_ADOPT_BRIEF_MIN", "1001", lad)
        for ok in ("t5", "t5-xhigh", "opus-high"):
            self.assertEqual(v("LOOPSTER_ADOPT_TIER", ok, lad), ok)
        for bad in ("max", "ultra", "opus-max", "t7"):
            with self.assertRaises(self.c.ControlError, msg=bad):
                v("LOOPSTER_ADOPT_TIER", bad, lad)

    def test_runner_keys(self):
        sh = (KIT / "runner.sh").read_text(encoding="utf-8")
        m = re.search(r'^RUNNER_KEYS="([^"]*)"', sh, re.M)
        self.assertIn("LOOPSTER_ADOPT", m.group(1).split())
        self.assertIn('LOOPSTER_ADOPT="${LOOPSTER_ADOPT:-on}"', sh)
        ps = (KIT / "win" / "runner.ps1").read_text(encoding="utf-8")
        self.assertRegex(ps, r"\n\s*LOOPSTER_ADOPT = 'on'\n")
