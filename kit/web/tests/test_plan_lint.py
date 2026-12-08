"""Plan checker kit/engine/plan_lint.py (FEATURES § 3, S031): one fixture per rule, text and JSON forms, exit codes,
calibration, the callers (new_program.sh, controls.py append-step) and this repository's archived programs."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
REPO = KIT.parent
OWN_DIR = REPO / "loopster"
if not OWN_DIR.is_dir():
    OWN_DIR = REPO / "loop"  # names: old (this checkout before the 4.9 move)
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(KIT / "engine"))
import plan_lint  # noqa: E402

HEAD = "# Loop tasks — t\n\n## Context loading\n- none\n\n## T1 — work\n\n"
TAG = "{rung:opus-medium est:7m tok:2M}"


def prog(*steps, last="- [ ] **S099** {rung:sonnet-medium est:5m tok:1M} Write the record. Verify: `true`\n"):
    return HEAD + "".join(s if s.endswith("\n") else s + "\n" for s in steps) + (last or "")


def step(sid, text="Do it.", tag=TAG, verify="Verify: `true`", mark=" "):
    return f"- [{mark}] **{sid}** {tag} {text} {verify}".replace("  ", " ")


def ids(found, kind):
    return sorted((x["id"], x["step"]) for x in found[kind])


class Rules(unittest.TestCase):
    def lint(self, text, **kw):
        return plan_lint.lint(text, **kw)

    def test_clean_program(self):
        r = self.lint(prog(step("S001"), step("S002", tag="{rung:opus-medium est:7m tok:2M after:S001}")))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["warnings"], [])

    def test_e1_unparsable(self):
        r = self.lint(prog("- [ ] **X1** {rung:opus-medium} x. Verify: `true`", step("S002", tag="{rung:opus-medium est:7m tok:2M")))
        self.assertEqual([e["id"] for e in r["errors"]].count("E1"), 2)

    def test_e2_duplicate(self):
        r = self.lint(prog(step("S001"), step("S001", mark="x")))
        self.assertIn(("E2", "S001"), ids(r, "errors"))

    def test_e3_no_verify_keeps_3x_words(self):
        r = self.lint(prog(step("S001", verify="")))
        e = [x for x in r["errors"] if x["id"] == "E3"]
        self.assertEqual(e[0]["step"], "S001")
        self.assertIn("no 'Verify:' clause", e[0]["msg"])

    def test_e4_untagged_and_allow(self):
        text = prog(step("S001", tag=""))
        self.assertIn(("E4", "S001"), ids(self.lint(text), "errors"))
        r = self.lint(text, allow_untagged=True)
        self.assertEqual(r["errors"], [])
        self.assertIn(("W8", "S001"), ids(r, "warnings"))

    def test_e5_unknown_rung_and_max(self):
        r = self.lint(prog(step("S001", tag="{rung:opus-max est:7m tok:2M}"), step("S002", tag="{rung:gpt-high est:7m tok:2M}")))
        self.assertEqual(ids(r, "errors"), [("E5", "S001"), ("E5", "S002")])
        self.assertIn("max", r["errors"][0]["msg"])
        r = self.lint(prog(step("S001", tag="{rung:gpt-high est:7m tok:2M}")), ladder=["gpt-high", "sonnet-medium"])
        self.assertEqual(r["errors"], [])

    def test_e6_after_forward_or_missing(self):
        r = self.lint(prog(step("S001", tag="{rung:opus-medium est:7m tok:2M after:S002}"), step("S002"),
                           step("S003", tag="{rung:opus-medium est:7m tok:2M after:S001,S777}")))
        self.assertEqual(ids(r, "errors"), [("E6", "S001"), ("E6", "S003")])
        r = self.lint(prog(step("S001"), step("S002", tag="{rung:opus-medium est:7m tok:2M after:S001}")))
        self.assertEqual(r["errors"], [])

    def test_e7_malformed_values(self):
        r = self.lint(prog(step("S001", tag="{rung:opus-medium est:7 tok:2M}"), step("S002", tag="{rung:opus-medium est:7m tok:lots}"),
                           step("S003", tag="{rung:opus-medium est:7m tok:2M colour:red}"),
                           step("S004", tag="{rung:opus-medium est:7m tok:2.6M par}"),
                           step("S005", tag="{rung:opus-medium est:90s tok:1k pin}"), step("S006", tag="{rung:opus-medium est:1h30m tok:2M}")))
        self.assertEqual(ids(r, "errors"), [("E7", "S001"), ("E7", "S002"), ("E7", "S003")])

    def test_done_steps_are_history(self):
        r = self.lint(prog(step("S001", tag="", verify="", mark="x"), step("S002", tag="{rung:opus-max}", mark="~")))
        self.assertEqual(r["errors"], [])

    def test_w2_oversized(self):
        r = self.lint(prog(step("S001", tag="{rung:opus-medium est:45m tok:2M}"), step("S002", text="x" * 1600)))
        self.assertEqual([w for w in ids(r, "warnings") if w[0] == "W2"], [("W2", "S001"), ("W2", "S002")])

    def test_w3_section_without_review(self):
        body = [step("S00%d" % i) for i in range(1, 5)]
        self.assertIn(("W3", None), ids(self.lint(prog(*body)), "warnings"))
        body[3] = step("S004", text="Review the section.")
        self.assertNotIn("W3", [w["id"] for w in self.lint(prog(*body))["warnings"]])

    def test_w4_no_record_step(self):
        r = self.lint(prog(step("S001"), last=None))
        self.assertIn(("W4", "S001"), ids(r, "warnings"))

    def test_w5_parallel_shared_files(self):
        t = "{rung:opus-medium est:7m tok:2M par}"
        r = self.lint(prog(step("S001", tag=t, text="A. Files: `kit/a.py`, `kit/b.py`."),
                           step("S002", tag=t, text="B. Files: `kit/b.py`.")))
        self.assertIn(("W5", "S002"), ids(r, "warnings"))
        r = self.lint(prog(step("S001", tag=t, text="A. Files: `kit/a.py`."),
                           step("S002", tag="{rung:opus-medium est:7m tok:2M par after:S001}", text="B. Files: `kit/a.py`.")))
        self.assertNotIn("W5", [w["id"] for w in r["warnings"]])

    def test_w5_after_steps_of_a_diamond(self):
        # `after:` implies `par` (FEATURES 5.1): the two middle steps of a diamond may run at once
        mid = "{rung:opus-medium est:7m tok:2M after:S001}"
        r = self.lint(prog(step("S001", text="Base. Files: `kit/base.py`."),
                           step("S002", tag=mid, text="L. Files: `kit/x.py`."),
                           step("S003", tag=mid, text="R. Files: `kit/x.py`."),
                           step("S004", tag="{rung:opus-medium est:7m tok:2M after:S002,S003}", text="Join. Files: `kit/x.py`.")))
        self.assertIn(("W5", "S003"), ids(r, "warnings"))
        self.assertNotIn(("W5", "S004"), ids(r, "warnings"))
        self.assertNotIn(("W5", "S002"), ids(r, "warnings"))

    def test_w6_par_on_inserting_step(self):
        r = self.lint(prog(step("S001"), step("S002", tag="{rung:opus-medium est:7m tok:2M after:S001}", text="Review; may insert follow-up steps.")))
        self.assertIn(("W6", "S002"), ids(r, "warnings"))

    def test_w7_prose_verify(self):
        r = self.lint(prog(step("S001", verify="Verify: the page looks right.")))
        self.assertIn(("W7", "S001"), ids(r, "warnings"))

    def test_w8_missing_estimates(self):
        r = self.lint(prog(step("S001", tag="{rung:opus-medium}")))
        self.assertIn(("W8", "S001"), ids(r, "warnings"))

    def test_w9_barrier_without_after(self):
        # FEATURES 14.1: an ordinary step without after:/par depends on every earlier step; skip-ahead cannot pass it
        r = self.lint(prog(step("S001"), step("S002"), step("S003", tag="{rung:opus-medium est:7m tok:2M after:S001}"),
                           step("S004", tag="{rung:opus-medium est:7m tok:2M par}"), step("S005", tag="")))
        w9 = [w for w in r["warnings"] if w["id"] == "W9"]
        self.assertEqual([w["step"] for w in w9], ["S002", "S005"])
        self.assertEqual(w9[0]["msg"], "no `after:`/`par`: depends on every earlier step, skip-ahead cannot pass it")

    def test_w9_barrier_steps_are_exempt(self):
        # the first step, review, release, install, record, plan and step-inserting steps stay barriers;
        # diagnose steps inherit their step's dependencies; done and deferred steps are history
        body = [step("S000r", text="Plan review: read every step."), step("S001", text="Build the base."),
                step("S002", text="💥 T1 review (first step S001): read the diff."),
                step("S003", text="Release 4.2.0: VERSION and CHANGELOG."),
                step("S004", text="Install machine-wide: run `./setup.sh --no-test`."),
                step("S005", text="Plan, part 2: write the spec."),
                step("S006", text="Learn the build commands; may insert steps."),
                step("S007dx", text="Diagnose S007 and fix it."),
                step("S007", text="Done work.", mark="x"), step("S008", text="Deferred work.", mark="~")]
        r = self.lint(prog(*body))
        self.assertEqual([w for w in ids(r, "warnings") if w[0] == "W9"], [])
        r = self.lint(prog(*body, "\n## T2 — more\n\n" + step("S009", text="Build the page; a later review and release ship it.")))
        self.assertEqual([w for w in ids(r, "warnings") if w[0] == "W9"], [("W9", "S009")])

    def test_w9_spares_wrap_up_after_expansion(self):
        # steps after a step-inserting step of the same section wait for the inserted steps (ids unknown when planned)
        r = self.lint(HEAD + step("S001", text="Recon.") + "\n"
                      + step("S002", text="Expand the plan's tasks into atomic steps inserted after this one.") + "\n"
                      + step("S003", text="Run the whole suite after the built steps.") + "\n"
                      + step("S004", text="Insert one fix step per failing test.") + "\n"
                      + step("S005", text="Run the suite again.") + "\n"
                      + "\n## T2 — next\n\n" + step("S006", text="Build the next part.") + "\n"
                      + step("S007", text="Write the record.") + "\n")
        self.assertEqual([w for w in ids(r, "warnings") if w[0] == "W9"], [("W9", "S006")])

    def test_w1_calibration(self):
        recs = [{"outcome": "done", "rung": "opus-medium", "secs": s * 60, "tokens_total": t}
                for s, t in [(5, 1_000_000), (6, 1_200_000), (7, 1_500_000), (8, 1_800_000), (9, 2_000_000)]]
        text = prog(step("S001", tag="{rung:opus-medium est:20m tok:9M}"), step("S002", tag="{rung:opus-medium est:7m tok:1.5M}"))
        r = self.lint(text, records=recs)
        self.assertEqual([w for w in ids(r, "warnings") if w[0] == "W1"], [("W1", "S001"), ("W1", "S001")])
        self.assertNotIn("W1", [w["id"] for w in self.lint(text, records=recs[:4])["warnings"]])
        kinded = [dict(r, kind="verify") for r in recs]
        self.assertNotIn("W1", [w["id"] for w in self.lint(text, records=kinded)["warnings"]])


class PlainTitles(unittest.TestCase):
    """W14 (4.10): an open step's first sentence is its title on the dashboard; keep it plain."""

    def w14(self, *steps):
        return [x for x in plan_lint.lint(prog(*steps))["warnings"] if x["id"] == "W14"]

    def test_plain_title_passes(self):
        self.assertEqual(self.w14(step("S001", text="Show the shop's opening hours on the home page. Files: `web/home.js`.")), [])

    def test_technical_titles_warn(self):
        for text in ("Add `LOOPSTER_LIVE` to the catalogue. Details.",
                     "Follow § 3.1 of the spec. Details.",
                     "Finish what S004 started. Details.",
                     "Edit kit/engine/plan_lint.py for the new rule. Details.",
                     "Update status.py output. Details.",
                     "Show " + "a very long and winding title " * 3 + "on the page. Details."):
            with self.subTest(text=text):
                w = self.w14(step("S001", text=text))
                self.assertEqual([(x["id"], x["step"]) for x in w], [("W14", "S001")])

    def test_only_first_sentence_counts(self):
        self.assertEqual(self.w14(step("S001", text="Show opening hours. Then edit `web/home.js` after S004 (§ 2).")), [])

    def test_and_or_is_not_a_path(self):
        self.assertEqual(self.w14(step("S001", text="Let users add and/or remove items. Details.")), [])

    def test_done_and_gate_steps_not_checked(self):
        self.assertEqual(self.w14(step("S001", text="Fix `x` from S000. Details.", mark="x")), [])
        gate = "- [ ] **S002** {gate} Stage gate for T3 — `Storage` S001.\n  - Q1: Which? | options: A (recommended) / B | affects: S003\n"
        self.assertEqual(self.w14(step("S001"), gate, step("S003", tag="{rung:opus-medium est:7m tok:2M after:S001}")), [])

    def test_templates_have_plain_titles(self):
        for f in sorted((KIT / "templates").glob("*.md")):
            with self.subTest(template=f.name):
                w = [x for x in plan_lint.lint(f.read_text(encoding="utf-8"), allow_untagged=True)["warnings"] if x["id"] == "W14"]
                self.assertEqual(w, [])


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def write(self, text):
        p = os.path.join(self.tmp, "p.md")
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def run_cli(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = plan_lint.main(list(args))
        return rc, out.getvalue()

    def test_text_output_and_exit(self):
        p = self.write(prog(step("S001", verify=""), step("S002", tag="{rung:opus-medium est:45m tok:2M after:S001}")))
        rc, out = self.run_cli("check", p)
        self.assertEqual(rc, 65)
        self.assertIn("plan_lint: error E3 S001: no 'Verify:' clause", out)
        self.assertIn("plan_lint: warning W2 S002: est 45m above 30m", out)
        self.assertTrue(out.rstrip().endswith("plan_lint: 1 errors, 1 warnings"), out)

    def test_json_output(self):
        p = self.write(prog(step("S001")))
        rc, out = self.run_cli("check", p, "--json")
        self.assertEqual(rc, 0)
        d = json.loads(out)
        self.assertEqual(d["errors"], [])
        self.assertEqual(set(d), {"errors", "warnings"})

    def test_usage_and_missing_file(self):
        self.assertEqual(self.run_cli()[0], 2)
        self.assertEqual(self.run_cli("check", os.path.join(self.tmp, "nope.md"))[0], 2)

    def test_ladder_and_metrics_flags(self):
        p = self.write(prog(step("S001", tag="{rung:gpt-high est:7m tok:2M}")))
        self.assertEqual(self.run_cli("check", p, "--ladder", "gpt-high sonnet-medium")[0], 0)
        m = os.path.join(self.tmp, "metrics.jsonl")
        with open(m, "w", encoding="utf-8") as f:
            for s in (5, 6, 7, 8, 9):
                f.write(json.dumps({"outcome": "done", "rung": "opus-medium", "secs": s * 60, "tokens_total": 2_000_000}) + "\n")
        p = self.write(prog(step("S001", tag="{rung:opus-medium est:30m tok:2M}")))
        rc, out = self.run_cli("check", p, "--metrics", m)
        self.assertIn("warning W1 S001", out)


GATE = ("- [ ] **S010** {gate} Stage gate for T1 — Storage.\n"
        "  - Q1: Which database? | options: SQLite (recommended) / PostgreSQL | affects: S011, S012\n"
        "  - Q2: Keep the old format? | options: Yes (recommended) / No / Ask later | affects: S012\n")


class StageGates(unittest.TestCase):
    """OWNER-UX § 6.2 (4.7 S001): E8 gate syntax, E9 `affects:`, W10 a gate that affects nothing, W11 a gate under
    `Questions: upfront`; a gate needs no Verify: and no rung (E3/E4) and is not a W9 barrier."""

    def gated(self, gate=GATE, head=HEAD):
        return head + step("S005", tag="{rung:opus-medium est:7m tok:2M}") + "\n" + gate + \
            step("S011", tag="{rung:opus-medium est:7m tok:2M after:S005}") + "\n" + \
            step("S012", tag="{rung:opus-medium est:7m tok:2M after:S011}") + "\n" + \
            "- [ ] **S099** {rung:sonnet-medium est:5m tok:1M} Write the record. Verify: `true`\n"

    def test_valid_gate(self):
        r = plan_lint.lint(self.gated())
        self.assertEqual(r["errors"], [])
        self.assertNotIn("S010", [w["step"] for w in r["warnings"]])

    def test_no_recommended_option_is_e8(self):
        r = plan_lint.lint(self.gated(GATE.replace("SQLite (recommended)", "SQLite")))
        self.assertIn(("E8", "S010"), ids(r, "errors"))
        self.assertIn("recommended", " ".join(e["msg"] for e in r["errors"]))

    def test_other_e8_cases(self):
        for g in (GATE.replace(" / No / Ask later", ""),                        # one option
                  GATE.replace("  - Q2:", "  - Q1:"),                           # duplicate id
                  GATE.replace("| options: Yes", "options: Yes"),               # does not parse
                  "- [ ] **S010** {gate} Stage gate without questions.\n"):
            self.assertIn(("E8", "S010"), ids(plan_lint.lint(self.gated(g)), "errors"), g)

    def test_affects_e9(self):
        for bad in ("S404", "S005", "S010", "S099x"):
            g = GATE.replace("affects: S012\n", f"affects: S012, {bad}\n")
            self.assertIn(("E9", "S010"), ids(plan_lint.lint(self.gated(g)), "errors"), bad)
        done = self.gated().replace("- [ ] **S012**", "- [x] **S012**")
        self.assertIn(("E9", "S010"), ids(plan_lint.lint(done), "errors"))

    def test_w10_affects_nothing_open(self):
        g = GATE.replace("affects: S011, S012", "affects:").replace("affects: S012", "affects:")
        r = plan_lint.lint(self.gated(g))
        self.assertIn(("W10", "S010"), ids(r, "warnings"))

    def test_w11_upfront_header(self):
        head = HEAD.replace("# Loop tasks — t\n", "# Loop tasks — t\nQuestions: upfront\n")
        self.assertIn(("W11", "S010"), ids(plan_lint.lint(self.gated(head=head)), "warnings"))
        head = HEAD.replace("# Loop tasks — t\n", "# Loop tasks — t\nQuestions: gates\n")
        self.assertNotIn(("W11", "S010"), ids(plan_lint.lint(self.gated(head=head)), "warnings"))

    def test_done_gate_is_history(self):
        r = plan_lint.lint(self.gated(GATE.replace("- [ ] **S010**", "- [x] **S010**").replace("SQLite (recommended)",
                                                                                            "SQLite")))
        self.assertEqual(r["errors"], [])

    def test_cli_accepts_and_rejects(self):
        with tempfile.TemporaryDirectory() as d:
            ok, bad = Path(d) / "ok.md", Path(d) / "bad.md"
            ok.write_text(self.gated(), encoding="utf-8")
            bad.write_text(self.gated(GATE.replace("SQLite (recommended)", "SQLite")), encoding="utf-8")
            with redirect_stdout(io.StringIO()):
                self.assertEqual(plan_lint.main(["check", str(ok)]), 0)
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(plan_lint.main(["check", str(bad)]), 65)
            self.assertIn("plan_lint: error E8 S010", out.getvalue())


class ArchivedPrograms(unittest.TestCase):
    def test_archives_have_no_errors(self):
        files = sorted((OWN_DIR / "archive").glob("*/TASKS.md"))
        if not files:
            self.skipTest("no archived programs")
        for f in files:
            r = plan_lint.lint(f.read_text(encoding="utf-8"))
            self.assertEqual(r["errors"], [], f"{f}: {r['errors'][:3]}")


@unittest.skipIf(os.name == "nt", "runs new_program.sh with a POSIX bash (bash on Windows runners may be WSL's)")
class Callers(unittest.TestCase):
    """new_program.sh --check runs the checker; 3.x messages for a missing Verify: and a bad rung stay."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.loop = os.path.join(self.tmp, "loopster")
        os.makedirs(os.path.join(self.loop, "engine"))
        for f in ("new_program.sh", "lib.sh"):
            shutil.copy(KIT / f, self.loop)
        for f in ("common.py", "plan_lint.py", "gates.py", "needs.py", "__init__.py"):
            shutil.copy(KIT / "engine" / f, os.path.join(self.loop, "engine"))

    def check(self, text):
        p = os.path.join(self.tmp, "s.md")
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        r = subprocess.run(["bash", os.path.join(self.loop, "new_program.sh"), "--check", p], capture_output=True, text=True,
                           cwd=self.tmp, timeout=60)
        return r.returncode, r.stdout + r.stderr, p

    def test_ok_and_warnings(self):
        rc, out, p = self.check(prog(step("S001", tag="{rung:opus-medium est:45m tok:2M}")))
        self.assertEqual(rc, 0, out)
        self.assertIn("plan_lint: warning W2 S001", out)
        self.assertIn(f"ok: {p}", out)

    def test_3x_messages(self):
        rc, out, p = self.check(prog(step("S001", verify="")))
        self.assertEqual(rc, 65)
        self.assertIn(f"{p}: steps without a 'Verify:' clause: S001 ", out)
        rc, out, p = self.check(prog(step("S001", tag="{rung:opus-max est:7m tok:2M}")))
        self.assertEqual(rc, 65)
        self.assertIn("rung(s) not on the ladder", out)

    def test_lint_errors_block(self):
        rc, out, _ = self.check(prog(step("S001", tag="{rung:opus-medium est:7m tok:2M after:S009}")))
        self.assertEqual(rc, 65)
        self.assertIn("plan_lint: error E6 S001", out)

    def test_untagged_still_runs_with_note(self):
        rc, out, _ = self.check(prog(step("S001", tag="")))
        self.assertEqual(rc, 0, out)
        self.assertIn("note: steps without a {rung:", out)



class Needs(unittest.TestCase):
    """OWNER-UX § 6d.2 (4.7 S006): `needs:` is listed per open step; an unknown kind is W12, never an error."""

    def test_lists_needs_and_reports_cli_line(self):
        text = prog(step("S001", tag="{rung:opus-medium est:7m tok:2M needs:bwrap}"),
                    step("S002", tag="{rung:opus-medium est:7m tok:2M after:S001 needs:gh:repo,host:example.org}"),
                    step("S003", tag="{rung:opus-medium est:7m tok:2M needs:bwrap}", mark="x"))
        r = plan_lint.lint(text)
        self.assertEqual(r["errors"], [])
        self.assertEqual([(x["step"], x["needs"]) for x in r["needs"]],
                         [("S001", ["bwrap"]), ("S002", ["gh:repo", "host:example.org"])])
        self.assertIn("plan_lint: note S001: needs: bwrap", plan_lint.render(r))
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        p = os.path.join(tmp, "p.md")
        Path(p).write_text(text, encoding="utf-8")
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(plan_lint.main(["check", p]), 0)
        self.assertIn("plan_lint: note S001: needs: bwrap", out.getvalue())

    def test_unknown_kind_is_a_warning(self):
        r = plan_lint.lint(prog(step("S001", tag="{rung:opus-medium est:7m tok:2M needs:bwrap,foo:bar}")))
        self.assertEqual(r["errors"], [])
        self.assertIn(("W12", "S001"), ids(r, "warnings"))
        self.assertIn("foo:bar", [x for x in r["warnings"] if x["id"] == "W12"][0]["msg"])

    def test_no_needs_key_without_needs(self):
        self.assertNotIn("needs", plan_lint.lint(prog(step("S001"))))


class Tiers(unittest.TestCase):
    """FEATURES § 21.6 (S023): E10 tier tags, E11 vendors:, E12 local-only, E13 caps:, W13 unknown cap word, E5 max."""
    CONF = {"cx": {"type": "codex"}, "localai": {"type": "codex", "oss": "ollama"}}

    def setUp(self):
        sys.path.insert(0, str(KIT / "engine"))
        import tiers
        self.tiers = tiers
        self.m = tiers.load(None, agent_conf={}, ladder=plan_lint.LADDER)
        mixed, _ = tiers.parse("t2 = claude:sonnet-medium localai:qwen3-coder\n"
                               "t4 = claude:opus-medium cx:gpt-6.2-sol-medium\n", self.CONF, plan_lint.LADDER)
        self.mixed = tiers.TierMap(mixed, [], plan_lint.LADDER, self.CONF)

    def lint(self, tag, tmap=None, installed=None):
        return plan_lint.lint(prog(step("S001", tag=tag)), tmap=tmap or self.m, installed=installed)

    def codes(self, r, kind="errors"):
        return [(x["id"], x["step"]) for x in r[kind]]

    def test_tier_tags_are_clean(self):
        for t in ("t1", "t2", "t3", "t4", "t5", "t6", "t5-xhigh", "t3-xhigh", "t4-high"):
            r = self.lint("{tier:%s est:7m tok:2M}" % t)
            self.assertEqual((r["errors"], r["warnings"]), ([], []), t)

    def test_tier_counts_as_tag_no_e4(self):
        r = self.lint("{tier:t4 est:7m tok:2M}")
        self.assertNotIn("E4", [x["id"] for x in r["errors"]])

    def test_e10_unknown_tier(self):
        for t in ("t7", "t0", "x4", "t4-huge"):
            r = self.lint("{tier:%s est:7m tok:2M}" % t)
            self.assertIn(("E10", "S001"), self.codes(r), t)
        self.assertIn("unknown tier", self.lint("{tier:t7 est:7m tok:2M}")["errors"][0]["msg"])

    def test_e10_tier_and_rung(self):
        r = self.lint("{tier:t4 rung:opus-medium est:7m tok:2M}")
        self.assertIn(("E10", "S001"), self.codes(r))
        self.assertIn("both", [x for x in r["errors"] if x["id"] == "E10"][0]["msg"])

    def test_e10_effort_off_ladder(self):
        r = self.lint("{tier:t1-high est:7m tok:2M}")
        e = [x for x in r["errors"] if x["id"] == "E10"]
        self.assertTrue(e)
        self.assertIn("haiku-high", e[0]["msg"])
        self.assertIn("LOOPSTER_LADDER", e[0]["msg"])

    def test_e5_max_in_tier(self):
        for t in ("t5-max", "t4-ultra"):
            r = self.lint("{tier:%s est:7m tok:2M}" % t)
            self.assertIn(("E5", "S001"), self.codes(r), t)
            self.assertNotIn(("E10", "S001"), self.codes(r), t)

    def test_e11_vendor_undefined(self):
        r = self.lint("{tier:t4 vendors:nosuch est:7m tok:2M}")
        e = [x for x in r["errors"] if x["id"] == "E11"]
        self.assertTrue(e)
        self.assertIn("nosuch", e[0]["msg"])
        self.assertIn("not defined", e[0]["msg"])

    def test_e11_vendor_not_installed(self):
        r = self.lint("{tier:t4 vendors:claude,cx est:7m tok:2M}", tmap=self.mixed, installed=lambda a: a == "claude")
        e = [x for x in r["errors"] if x["id"] == "E11"]
        self.assertEqual(len(e), 1)
        self.assertIn("cx", e[0]["msg"])
        self.assertIn("not installed", e[0]["msg"])
        # no installed check (installed=None) -> only the definition counts
        self.assertEqual(self.lint("{tier:t4 vendors:claude,cx est:7m tok:2M}", tmap=self.mixed)["errors"], [])

    def test_e11_vendors_without_candidate(self):
        r = self.lint("{tier:t4 vendors:gemini est:7m tok:2M}", tmap=self.mixed)
        e = [x for x in r["errors"] if x["id"] == "E11"]
        self.assertTrue(e)
        self.assertIn("no candidate", e[0]["msg"])

    def test_e12_local_only(self):
        r = self.lint("{tier:t4 local-only est:7m tok:2M}", tmap=self.mixed)
        e = [x for x in r["errors"] if x["id"] == "E12"]
        self.assertEqual(len(e), 1)
        self.assertIn("local-only but no local candidate at t4 or above", e[0]["msg"])
        self.assertIn("loopster tiers set t4", e[0]["msg"])
        self.assertEqual(self.lint("{tier:t2 local-only est:7m tok:2M}", tmap=self.mixed)["errors"], [])
        self.assertIn(("E12", "S001"), self.codes(self.lint("{rung:opus-medium local-only est:7m tok:2M}")))

    def test_e13_caps(self):
        self.assertEqual(self.lint("{tier:t4 caps:browser est:7m tok:2M}")["errors"], [])
        r = self.lint("{tier:t2 local-only caps:subagents est:7m tok:2M}", tmap=self.mixed)
        e = [x for x in r["errors"] if x["id"] == "E13"]
        self.assertEqual(len(e), 1)
        self.assertIn("subagents", e[0]["msg"])
        r = self.lint("{tier:t4 vendors:cx caps:subagents est:7m tok:2M}", tmap=self.mixed)
        self.assertIn(("E13", "S001"), self.codes(r))

    def test_w13_unknown_cap(self):
        r = self.lint("{tier:t4 caps:telepathy est:7m tok:2M}")
        self.assertIn(("W13", "S001"), self.codes(r, "warnings"))
        self.assertNotIn(("E13", "S001"), self.codes(r))

    def test_done_steps_not_checked(self):
        r = plan_lint.lint(prog(step("S001", tag="{tier:t9 vendors:nosuch est:7m tok:2M}", mark="x")), tmap=self.m)
        self.assertEqual(r["errors"], [])

    def test_rung_of_other_agent_in_map_is_valid(self):
        r = self.lint("{rung:cx:gpt-6.2-sol-medium est:7m tok:2M}", tmap=self.mixed)
        self.assertEqual(r["errors"], [])

    def test_cli_loop_dir_tiers_conf(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d)
        (d / "tiers.conf").write_text("t4 = claude:opus-medium\n")
        f = d / "TASKS.md"
        f.write_text(prog(step("S001", tag="{tier:t4 local-only est:7m tok:2M}")))
        out = io.StringIO()
        with redirect_stdout(out):
            rc = plan_lint.main(["check", str(f), "--loop-dir", str(d)])
        self.assertEqual(rc, plan_lint.ERRORS_EXIT)
        self.assertIn("plan_lint: error E12 S001: local-only but no local candidate at t4 or above", out.getvalue())


if __name__ == "__main__":
    unittest.main()
