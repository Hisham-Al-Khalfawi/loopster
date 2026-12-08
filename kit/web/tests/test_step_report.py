"""Step report "How it went" (OWNER-UX § 6f.1, 4.5 S009a): kit/engine/step_report.py builds one deterministic report
per step from the metrics records, the runner log, the kept activity streams (S008) and the PROGRESS entries.

The fixtures copy real cases of this repository's loop: 4.1 S003 (cut by the weekly limit after 6 min, then about a
hundred failed launches while the runner waited, then long self-test runs with reruns after failures), an
opus-xhigh handoff escalated to Fable, 4.5 S008 (a turn-budget `continue`, then a second session), 4.5 S007 (on
time) and a late step from before kit 4.5 (no stream kept). Secrets are assembled at run time."""
import datetime
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT))
from engine import activity, step_report  # noqa: E402

PROG = "loop-kit-4-1-features"
T0 = 1796209275  # 2026-12-02 11:01:15 UTC, the real start of 4.1 S003


def iso(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def logline(t, msg):
    return "[%s] %s" % (datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                        msg)


class Stream:
    """Builds a stream-json worker stream: tool calls with their results after DUR seconds."""

    def __init__(self, t, model="claude-opus-5-5"):
        self.t, self.n, self.lines = t, 0, []
        self.lines.append(json.dumps({"type": "system", "subtype": "init", "model": model, "session_id": "s",
                                      "written_at": iso(t)}))

    def think(self, secs):
        self.t += secs
        self.lines.append(json.dumps({"type": "assistant", "timestamp": iso(self.t), "message": {
            "id": "m%d" % len(self.lines), "content": [{"type": "text", "text": "Next I check the code."}]}}))
        return self

    def call(self, name, inp, dur, out="ok", error=False):
        self.n += 1
        tid = "toolu_%d" % self.n
        self.t += 2
        self.lines.append(json.dumps({"type": "assistant", "timestamp": iso(self.t), "message": {
            "id": "m%d" % len(self.lines), "content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}]}}))
        self.t += dur
        self.lines.append(json.dumps({"type": "user", "timestamp": iso(self.t), "message": {"content": [
            {"type": "tool_result", "tool_use_id": tid, "content": out, "is_error": error}]}}))
        return self

    def bash(self, cmd, dur, out="ok", rc=0):
        return self.call("Bash", {"command": cmd, "description": "run"}, dur,
                         ("Exit code %d\n" % rc if rc else "") + out, error=bool(rc))

    def end(self, ok=True, text="STEP_DONE"):
        self.t += 1
        self.lines.append(json.dumps({"type": "result", "subtype": "success" if ok else "error_during_execution",
                                      "is_error": not ok, "result": text, "timestamp": iso(self.t)}))
        return self

    def segment(self, t):
        self.t = t
        self.lines.append(json.dumps({"type": "loop_segment", "written_at": iso(t)}))
        self.lines.append(json.dumps({"type": "system", "subtype": "init", "model": "claude-opus-5-5",
                                      "session_id": "s2", "written_at": iso(t)}))
        return self


def rec(step, attempt, rung, outcome, started, secs, tokens, est=1260, **kw):
    r = {"program": PROG, "step": step, "attempt": attempt, "rung": rung, "model": rung.split("-")[0],
         "effort": rung.split("-")[1], "outcome": outcome, "rc": 0 if outcome == "done" else 1, "started": started,
         "ended": started + secs, "secs": secs, "est_secs": est, "est_tokens": 6400000, "tokens_total": tokens,
         "base_rung": rung, "tag_rung": rung, "continues": 0}
    r.update(kw)
    return r


RULES = """# rules
- Tests (short name `selftest`): `bash kit/selftest.sh`, passes when it prints `selftest: ALL PASS`.
- The Python unit tests: `python3 -B kit/web/tests/run.py --changed --jobs auto`.
"""


def case_limit_then_tests():
    """4.1 S003: 377 s of work cut by the weekly limit, 111 failed launches during the wait, then the resumed
    session runs the full self-test three times (7 failures, then 2, then all pass)."""
    recs = [rec("S003", 1, "opus-xhigh", "limit", T0, 377, 3165011)]
    t = T0 + 377
    for i in range(111):
        t += 1800
        recs.append(rec("S003", 1, "opus-xhigh", "limit", t, 2, 0, num_turns=1))
    resume = t + 1802
    recs.append(rec("S003", 1, "opus-xhigh", "done", resume, 2700, 6100000))
    log = [logline(T0, "--- iteration 14 [%s]: step S003 (26 unchecked) on opus-xhigh, attempt 1 ---" % PROG),
           logline(T0 + 377, "iteration 14: claude exited with status 1 after 377s."),
           logline(T0 + 377, "account usage limit reached; waiting 30 min (until 11:37 UTC), then retrying step "
                             "S003 (wait 1).")]
    for i in range(111):
        log.append(logline(T0 + 377 + 1800 * (i + 1), "--- iteration 14 [%s]: step S003 (26 unchecked) on "
                                                       "opus-xhigh, attempt 1 ---" % PROG))
        log.append(logline(T0 + 379 + 1800 * (i + 1), "account usage limit reached; waiting 30 min (until 12:07 UTC),"
                                                       " then retrying step S003 (wait %d)." % (i + 2)))
    log += [logline(resume, "--- iteration 14 [%s]: step S003 (26 unchecked) on opus-xhigh, attempt 1 ---" % PROG),
            logline(resume + 900, "step S003 still running after 15m; letting it finish (safety cap 60m)"),
            logline(resume + 2700, "iteration 14 finished in 2700s."),
            logline(resume + 2702, "step done: S003 [%s] — 3/28 steps (10%%), 3077s; next: S004" % PROG)]
    s = Stream(T0)
    s.call("Read", {"file_path": "/repo/kit/runner.sh"}, 20).think(60).bash("grep -n gate kit/lib.sh", 3)
    s.think(250)
    s.lines.append(json.dumps({"type": "result", "subtype": "success", "is_error": True, "timestamp": iso(T0 + 377),
                               "result": "You've hit your weekly limit · resets Dec 5, 6pm (UTC)"}))
    s.segment(resume)
    s.call("Read", {"file_path": "/repo/kit/runner.sh"}, 30).think(120)
    s.call("Edit", {"file_path": "/repo/kit/runner.sh", "old_string": "a", "new_string": "b"}, 5).think(60)
    s.bash("bash kit/selftest.sh 2>&1 | tail -n 30", 900, "FAIL  gate one\nselftest: 7 FAILED", rc=1).think(60)
    s.call("Edit", {"file_path": "/repo/kit/lib.sh", "old_string": "a", "new_string": "b"}, 5).think(30)
    s.bash("bash kit/selftest.sh 2>&1 | tail -n 30", 700, "FAIL  gate two\nselftest: 2 FAILED", rc=1).think(60)
    s.call("Edit", {"file_path": "/repo/kit/lib.sh", "old_string": "c", "new_string": "d"}, 5).think(30)
    s.bash("bash kit/selftest.sh 2>&1 | tail -n 30", 380, "selftest: ALL PASS").think(40)
    s.bash("git add kit/runner.sh kit/lib.sh loopster/TASKS.md loopster/PROGRESS.md && git commit -q -m x", 3).end()
    progress = ("### S003 — DONE — 2026-12-05 19:10 UTC\n- Did: gates in both runners.\n- Verified: selftest ALL PASS\n"
                "- Commit: abc1234\n- Handoff: none\n")
    return dict(step="S003", program=PROG, records=recs, log_lines=log, streams={1: s.lines},
                progress_text=progress, rules_text=RULES)


def case_handoff_escalation():
    """An opus-xhigh attempt hands off after 25 min; the runner escalates to fable-high, which finishes."""
    t = T0
    recs = [rec("S005", 1, "opus-xhigh", "handoff", t, 1500, 5000000, est=780),
            rec("S005", 2, "fable-high", "done", t + 1505, 600, 2000000, est=780, model="fable", effort="high")]
    log = [logline(t, "--- iteration 20 [%s]: step S005 (20 unchecked) on opus-xhigh, attempt 1 ---" % PROG),
           logline(t + 1500, "iteration 20 finished in 1500s."),
           logline(t + 1501, "step S005 not finished on opus-xhigh; next attempt escalates to fable-high."),
           logline(t + 1505, "--- iteration 21 [%s]: step S005 (20 unchecked) on fable-high, attempt 2 ---" % PROG),
           logline(t + 2105, "iteration 21 finished in 600s."),
           logline(t + 2106, "step done: S005 [%s] — 5/28 steps (17%%), 2100s; next: S006" % PROG)]
    progress = ("### S004 — DONE — 2026-12-02 10:00 UTC\n- Did: other step\n\n"
                "### S005 — INCOMPLETE — 2026-12-02 11:26 UTC\n- Did: parser half rewritten (kit/engine/plan_lint.py)\n"
                "- Why: the parser rewrite broke 40 fixtures and needs a different approach\n"
                "- Handoff: next: python3 -B kit/web/tests/run.py --changed\n\n"
                "### S005 — DONE — 2026-12-02 11:36 UTC\n- Did: parser done.\n"
                "- Decision (Claude-chosen): keep the old syntax as an alias — no owner answer, reversible\n"
                "- Skipped: PowerShell self-test (no .ps1 change)\n- Verified: run.py → 92 OK (1 skipped)\n"
                "- Commit: def5678\n- Handoff: none\n")
    queue = ("# Owner queue\n- 2026-12-02 · old plan syntax kept as alias · %s S005 · owner: confirm or change · "
             "meanwhile: both syntaxes work\n- 2026-12-02 · other · %s S004 · owner: x · meanwhile: y\n") % (PROG, PROG)
    s = Stream(t + 1505, model="claude-fable-5-2")
    s.call("Read", {"file_path": "/repo/kit/engine/plan_lint.py"}, 10).think(200)
    s.call("Edit", {"file_path": "/repo/kit/engine/plan_lint.py", "old_string": "a", "new_string": "b"}, 5)
    s.think(100).bash("python3 -B kit/web/tests/run.py --changed --jobs auto", 120, "Ran 40 tests in 3.1s\n\nOK")
    s.think(150).end()
    return dict(step="S005", program=PROG, records=recs, log_lines=log, streams={2: s.lines},
                progress_text=progress, owner_queue_text=queue, rules_text=RULES)


def case_continue():
    """4.5 S008: the first session stops at the turn budget after 832 s; a fresh session finishes in 545 s."""
    p = "loop-kit-4-5-live-screen"
    t = 1796613338
    recs = [rec("S008", 1, "opus-xhigh", "continue", t, 832, 6000000, est=1200, program=p, num_turns=61),
            rec("S008", 1, "opus-xhigh", "done", t + 835, 545, 5732923, est=1200, program=p, continues=1,
                orient_secs=130)]
    log = [logline(t, "--- iteration 9 [%s]: step S008 (8 unchecked) on opus-xhigh, attempt 1 ---" % p),
           logline(t + 832, "continue: S008 after 61 turns — fresh session on opus-xhigh"),
           logline(t + 835, "--- iteration 9 [%s]: step S008 (8 unchecked) on opus-xhigh, attempt 1 ---" % p),
           logline(t + 1380, "step done: S008 [%s] — 8/18 steps (44%%), 1377s; next: S009" % p)]
    progress = ("### S008 — CONTINUE — 2026-12-07 03:50 UTC\n- Did: activity.py written\n- Handoff: runners next\n\n"
                "### S008 — DONE — 2026-12-07 04:00 UTC\n- Did: runners keep streams\n- Commit: abcdef1\n")
    return dict(step="S008", program=p, records=recs, log_lines=log, streams={}, progress_text=progress,
                rules_text=RULES)


def case_on_time():
    """4.5 S007: one attempt, 591 s against 780 s expected, the tests pass at the first run."""
    p = "loop-kit-4-5-live-screen"
    t = 1796612743
    recs = [rec("S007", 1, "opus-high", "done", t, 591, 4000000, est=780, program=p)]
    log = [logline(t, "--- iteration 8 [%s]: step S007 (9 unchecked) on opus-high, attempt 1 ---" % p),
           logline(t + 593, "step done: S007 [%s] — 7/18 steps (38%%), 591s; next: S008" % p)]
    s = Stream(t)
    s.call("Read", {"file_path": "/repo/kit/web/app.js"}, 5).think(120)
    s.call("Edit", {"file_path": "/repo/kit/web/app.js", "old_string": "a", "new_string": "b"}, 4).think(200)
    s.bash("node --test kit/web/tests/*.test.mjs", 40, "# tests 330\n# pass 330\n# fail 0").think(150)
    s.bash("git commit -q -m x", 2).end()
    return dict(step="S007", program=p, records=recs, log_lines=log, streams={1: s.lines},
                progress_text="### S007 — DONE — 2026-12-07 03:05 UTC\n- Did: dots\n- Commit: 1234567\n",
                rules_text=RULES)


def case_no_stream():
    """A late 4.0 step from before kit 4.5: no stream kept; the worker's Delays line explains the time."""
    p = "loop-kit-4-public"
    t = 1796100000
    recs = [rec("S008", 1, "opus-medium", "done", t, 1500, 3000000, est=420, program=p)]
    log = [logline(t, "--- iteration 40 [%s]: step S008 (80 unchecked) on opus-medium, attempt 1 ---" % p),
           logline(t + 900, "step S008 still running after 15m; letting it finish (safety cap 60m)"),
           logline(t + 1502, "step done: S008 [%s] — 8/87 steps (9%%), 1500s; next: S009" % p)]
    progress = ("### S008 — DONE — 2026-12-01 13:11 UTC\n- Did: install paths\n"
                "- Delays: 18 min — the full self-test ran twice (a flaky section)\n"
                "- Issues: the PowerShell installer copies stale files when run twice\n- Commit: 7654321\n")
    return dict(step="S008", program=p, records=recs, log_lines=log, streams={}, progress_text=progress,
                rules_text=RULES)


class FixtureCases(unittest.TestCase):
    def test_limit_then_long_tests(self):
        r = step_report.build(**case_limit_then_tests())
        self.assertEqual(r["verdict"]["kind"], "late")
        self.assertEqual(r["verdict"]["text"], "late ×2.4")
        self.assertEqual(r["verdict"]["actual_secs"], 3077)
        top = r["reasons"][0]
        self.assertEqual(top["cause"], "tests")
        self.assertEqual(top["text"], "33 min running the full self-test: 3 runs, 7 failures on the first")
        lim = next(x for x in r["reasons"] if x["cause"] == "limit")
        self.assertEqual(lim["text"], "6 min cut short by the usage limit; 111 failed launches during the wait, "
                                      "not counted as work")
        self.assertEqual(r["top"], top["text"])
        wait = next(w for w in r["waits"] if w["kind"] == "limit")
        self.assertEqual(wait["launches"], 111)
        self.assertGreater(wait["secs"], 111 * 1800)
        self.assertEqual(r["not_counted_secs"], sum(w["secs"] for w in r["waits"]))
        self.assertEqual(len(r["attempts"]), 1)
        self.assertEqual([s["outcome"] for s in r["attempts"][0]["sessions"]], ["limit", "done"])
        rep = r["repeats"][0]
        self.assertEqual((rep["runs"], rep["failed_runs"], rep["first_failures"]), (3, 2, 7))
        self.assertEqual(rep["label"], "the full self-test")
        self.assertIn("selftest.sh", rep["command"])
        self.assertGreater(r["time"]["tools"]["tests"], r["time"]["tools"]["edits"])
        self.assertGreater(r["time"]["thinking"], 0)
        self.assertEqual(r["longest"][0]["secs"], 900)

    def test_handoff_then_escalation_to_another_model(self):
        r = step_report.build(**case_handoff_escalation())
        self.assertEqual(r["verdict"]["text"], "late ×2.7")
        self.assertNotIn("92 OK", json.dumps(r["good_to_know"]))  # "(1 skipped)" is a test count, not a skipped suite
        top = r["reasons"][0]
        self.assertEqual(top["cause"], "handoff")
        self.assertEqual(top["text"], "25 min on attempt 1 (opus-xhigh), which handed off: the parser rewrite broke "
                                      "40 fixtures and needs a different approach")
        self.assertEqual(len(r["attempts"]), 2)
        a2 = r["attempts"][1]
        self.assertEqual(a2["rung"], "fable-high")
        self.assertIn("handed off", a2["why"])
        self.assertIn("opus-xhigh → fable-high", a2["changed"])
        self.assertIn("another model", a2["changed"])
        kinds = [g["kind"] for g in r["good_to_know"]]
        self.assertIn("decision", kinds)
        self.assertIn("owner_queue", kinds)
        self.assertIn("skipped", kinds)
        oq = [g["text"] for g in r["good_to_know"] if g["kind"] == "owner_queue"]
        self.assertEqual(len(oq), 1)
        self.assertIn("alias", oq[0])
        self.assertTrue(any("attempt 1" in n for n in r["notes"]))  # attempt 1 has no stream

    def test_end_field_preferred_over_outcome(self):
        """4.5 S009b: the runners record `end` (why the attempt ended) and `escalate_to`; the report prefers `end`."""
        kw = case_handoff_escalation()
        kw["records"][0].update(end="failed", escalate_to="fable-high")
        kw["progress_text"] = kw["progress_text"].replace("### S005 — INCOMPLETE —", "### S005 — FAILED —")
        r = step_report.build(**kw)
        a1, a2 = r["attempts"]
        self.assertEqual(a1["outcome"], "failed")
        self.assertEqual(a1["escalate_to"], "fable-high")
        self.assertEqual(a2["escalate_to"], "")
        self.assertEqual(r["reasons"][0]["text"], "25 min on attempt 1 (opus-xhigh), which failed: the parser rewrite "
                                                  "broke 40 fixtures and needs a different approach")
        self.assertIn("attempt 1 failed", a2["why"])
        # an `end` alone (no outcome) is enough, in the runner's dashed vocabulary
        recs = [rec("S010", 1, "opus-high", None, T0, 3600, 9000000, est=900, end="safety-cap"),
                rec("S010", 2, "opus-xhigh", None, T0 + 3700, 500, 2000000, est=900, end="ticked")]
        r = step_report.build("S010", PROG, recs)
        self.assertEqual(r["reasons"][0]["cause"], "safety_cap")
        self.assertEqual([a["outcome"] for a in r["attempts"]], ["killed", "done"])

    def test_continue_then_second_session(self):
        r = step_report.build(**case_continue())
        self.assertEqual(r["verdict"]["kind"], "on_time")
        self.assertEqual(r["verdict"]["text"], "on time")
        self.assertEqual(r["verdict"]["actual_secs"], 1377)
        top = r["reasons"][0]
        self.assertEqual(top["cause"], "continue")
        self.assertEqual(top["text"], "2 min re-reading in 1 fresh session after the turn budget (61 turns)")
        self.assertEqual(len(r["attempts"]), 1)
        self.assertEqual([s["outcome"] for s in r["attempts"][0]["sessions"]], ["continue", "done"])

    def test_on_time_step(self):
        r = step_report.build(**case_on_time())
        self.assertEqual(r["verdict"]["kind"], "on_time")
        self.assertEqual(r["reasons"], [])
        self.assertEqual(r["top"], "")
        self.assertEqual(r["waits"], [])
        self.assertEqual(r["time"]["tools"]["tests"], 40)
        self.assertEqual(r["sources"]["streams"], 1)

    def test_no_stream(self):
        r = step_report.build(**case_no_stream())
        self.assertEqual(r["verdict"]["text"], "late ×3.6")
        top = r["reasons"][0]
        self.assertEqual(top["cause"], "reported")
        self.assertEqual(top["secs"], 18 * 60)
        self.assertIn("the full self-test ran twice", top["text"])
        self.assertTrue(any("No activity stream" in n for n in r["notes"]))
        self.assertIsNone(r["time"])
        self.assertEqual(r["worker"]["issues"], ["the PowerShell installer copies stale files when run twice"])
        self.assertEqual(r["worker"]["delays"], ["18 min — the full self-test ran twice (a flaky section)"])


class Pieces(unittest.TestCase):
    def test_verdict(self):
        v = step_report.verdict
        self.assertEqual(v(300, 600)["kind"], "early")
        self.assertEqual(v(450, 600)["kind"], "on_time")
        self.assertEqual(v(750, 600)["kind"], "on_time")
        self.assertEqual(v(751, 600)["text"], "late ×1.3")
        self.assertEqual(v(600, None)["kind"], "unknown")

    def test_kinds(self):
        tests = step_report.test_prefixes(RULES)
        k = lambda c: step_report.command_kind(c, tests)  # noqa: E731
        self.assertEqual(k("cd kit && python3 -m pytest -q | tail -n 5"), "tests")
        self.assertEqual(k("bash kit/selftest.sh --changed --jobs auto"), "tests")
        self.assertEqual(k("FOO=1 timeout 60 node --test x.mjs"), "tests")
        self.assertEqual(k("npm ci"), "builds")
        self.assertEqual(k("./setup.sh --no-test"), "builds")
        self.assertEqual(k("loopster/waitpid.sh selftest 600"), "waits")
        self.assertEqual(k("sleep 30"), "waits")
        self.assertEqual(k("sed -n 1,20p a.py; grep -n x b.py"), "reads")
        self.assertEqual(k("git log --oneline -5"), "reads")
        self.assertEqual(k("curl -s https://example.org"), "network")
        self.assertEqual(k("sed -i s/a/b/ f"), "edits")
        self.assertEqual(k("git commit -m x"), "other")

    def test_detached_job_wait_counts_as_its_kind(self):
        s = Stream(T0)
        s.bash("loopster/detach.sh selftest bash kit/selftest.sh", 1).bash("loopster/waitpid.sh selftest 600", 600,
                                                                         "selftest: ALL PASS").end()
        evs = activity.normalise(s.lines)
        prof = step_report.profile([evs], step_report.test_prefixes(RULES))
        self.assertEqual(prof["tools"]["tests"], 601)
        self.assertEqual(prof["tools"]["waits"], 0)

    def test_summary_lines(self):
        p = step_report.parse_counts
        self.assertEqual(p("Ran 12 tests in 1s\n\nFAILED (failures=2, errors=1)"), (9, 3))
        self.assertEqual(p("Ran 12 tests in 1s\n\nOK"), (12, 0))
        self.assertEqual(p("# pass 330\n# fail 2"), (330, 2))
        self.assertEqual(p("==== 3 failed, 10 passed in 2s ===="), (10, 3))
        self.assertEqual(p("selftest: 7 FAILED"), (None, 7))
        self.assertEqual(p("selftest: ALL PASS"), (None, 0))
        self.assertEqual(p("nothing here"), (None, None))

    def test_command_labels_masked(self):
        secret = "gh" + "p_" + "PLANTEDzyxwvutsrqponmlkjihg"
        s = Stream(T0)
        s.bash("GITHUB_TOKEN=%s gh api user" % secret, 200).end()
        recs = [rec("S001", 1, "opus-high", "done", T0, 210, 100, est=60)]
        self.assertEqual(step_report._launches(1), "1 failed launch")
        r = step_report.build("S001", PROG, recs, streams={1: s.lines})
        self.assertNotIn(secret, json.dumps(r))
        self.assertIn("***", r["longest"][0]["command"])
        self.assertNotIn("gh api", " ".join(x["text"] for x in r["reasons"]))  # reason texts carry no command

    def test_safety_cap_and_verify_and_deferral(self):
        recs = [rec("S010", 1, "opus-high", "killed", T0, 3600, 9000000, est=900),
                rec("S010", 2, "opus-xhigh", "verify_failed", T0 + 3700, 600, 2000000, est=900),
                rec("S010", 3, "opus-xhigh", "done", T0 + 4400, 500, 2000000, est=900)]
        log = [logline(T0, "--- iteration 3 [%s]: step S010 (5 unchecked) on opus-high, attempt 1 ---" % PROG),
               logline(T0 + 3600, "iteration 3 hit the 60m limit (safety cap; session killed) after 3600s."),
               logline(T0 + 3601, "step S010 not finished on opus-high; next attempt escalates to opus-xhigh."),
               logline(T0 + 3700, "--- iteration 4 [%s]: step S010 (5 unchecked) on opus-xhigh, attempt 2 ---" % PROG),
               logline(T0 + 4300, "verify failed: S010 — check 2 exited 1 (node --test); reopened"),
               logline(T0 + 4400, "--- iteration 5 [%s]: step S010 (5 unchecked) on opus-xhigh, attempt 3 ---" % PROG),
               logline(T0 + 4900, "step done: S010 [%s] — 10/28 steps, 4700s; next: S011" % PROG),
               logline(T0 + 4950, "--- iteration 6 [%s]: step S011 (4 unchecked) on opus-high, attempt 1 ---" % PROG),
               logline(T0 + 4990, "iteration 6 hit the 60m limit (safety cap; session killed) after 3600s.")]
        r = step_report.build("S010", PROG, recs, log_lines=log)
        causes = [x["cause"] for x in r["reasons"]]
        self.assertEqual(causes[:2], ["safety_cap", "verify"])
        self.assertIn("60 min", r["reasons"][0]["text"])
        self.assertIn("check 2 exited 1", r["reasons"][1]["text"])
        self.assertEqual(len([e for e in r["events"] if e["kind"] == "safety_cap"]), 1)  # S011's kill is not S010's

    def test_minutes_and_hours(self):
        f = step_report.fmt_min
        self.assertEqual((f(20), f(130), f(3600), f(7200), f(288720)), ("under 1 min", "2 min", "60 min", "2 h",
                                                                        "80 h 12 min"))

    def test_call_spans(self):
        s = Stream(T0)
        s.bash("make", 30).call("Read", {"file_path": "/repo/a.py"}, 4)
        s.lines.append(json.dumps({"type": "assistant", "timestamp": iso(s.t + 2), "message": {"id": "late", "content": [
            {"type": "tool_use", "id": "toolu_open", "name": "Bash", "input": {"command": "sleep 99"}}]}}))
        spans = activity.call_spans(activity.normalise(s.lines))
        self.assertEqual([(x["tool"], x["secs"]) for x in spans], [("Bash", 30), ("Read", 4), ("Bash", None)])
        self.assertEqual(spans[0]["status"], "ok")

    def test_report_from_loop_dir(self):
        c = case_on_time()
        with tempfile.TemporaryDirectory() as d:
            loop = Path(d) / "loopster"
            loop.mkdir()
            (loop / "TASKS.md").write_text("<!-- program: %s -->\n# x\n" % c["program"])
            (loop / "metrics.jsonl").write_text("".join(json.dumps(x) + "\n" for x in c["records"]))
            (loop / "loopster.log").write_text("\n".join(c["log_lines"]) + "\n")
            (loop / "PROGRESS.md").write_text(c["progress_text"])
            (loop / "RULES.md").write_text(RULES)
            raw = Path(d) / "raw.jsonl"
            raw.write_text("\n".join(c["streams"][1]) + "\n")
            activity.keep(loop, raw, c["program"], "S007", 1, rung="opus-high")
            r = step_report.report(loop, c["program"], "S007")
            self.assertEqual(r["verdict"]["kind"], "on_time")
            self.assertEqual(r["sources"]["streams"], 1)
            self.assertEqual(r["time"]["tools"]["tests"], 40)
            text = step_report.render_text(r)
            self.assertIn("on time", text)
            self.assertIn("S007", text)


class WebViews(unittest.TestCase):
    """4.5 S009c: the batch reader the web server uses, the Finished-table summary and the locked view."""

    def loop_with(self, d, cases):
        loop = Path(d) / "loopster"
        loop.mkdir()
        prog = cases[0]["program"]
        (loop / "TASKS.md").write_text("<!-- program: %s -->\n# x\n" % prog)
        (loop / "metrics.jsonl").write_text("".join(json.dumps(x) + "\n" for c in cases for x in c["records"]))
        (loop / "loopster.log").write_text("\n".join(ln for c in cases for ln in c["log_lines"]) + "\nnoise line\n")
        (loop / "PROGRESS.md").write_text("".join(c["progress_text"] for c in cases))
        (loop / "RULES.md").write_text(RULES)
        return loop

    def test_batch_equals_single_reports(self):
        cases = [case_handoff_escalation(), case_limit_then_tests(), case_no_stream()]
        cases = [c for c in cases if c["program"] == PROG]
        with tempfile.TemporaryDirectory() as d:
            loop = self.loop_with(d, cases)
            steps = [c["step"] for c in cases]
            many = step_report.reports(loop, PROG, steps + ["S999"])
            for s in steps:
                self.assertEqual(many[s], step_report.report(loop, PROG, s))
            self.assertEqual(many["S999"]["verdict"]["kind"], "unknown")

    def test_summary_marks(self):
        c = case_handoff_escalation()
        r = step_report.build(c["step"], c["program"], c["records"], log_lines=c["log_lines"], streams=c["streams"],
                              progress_text=c["progress_text"], owner_queue_text=c["owner_queue_text"],
                              rules_text=c["rules_text"])
        s = step_report.summary(r)
        self.assertEqual(s["verdict"], "late")
        self.assertEqual(s["text"], r["verdict"]["text"])
        self.assertTrue(s["retried"])
        self.assertTrue(s["upgraded"])
        self.assertFalse(s["waited"])
        self.assertFalse(s["fault"])
        self.assertEqual(s["top"], r["top"])
        self.assertEqual(s["reasons"][0], r["top"])
        c = case_limit_then_tests()
        r = step_report.build(c["step"], c["program"], c["records"], log_lines=c["log_lines"], streams=c["streams"],
                              progress_text=c["progress_text"], rules_text=c["rules_text"])
        s = step_report.summary(r)
        self.assertTrue(s["waited"])
        self.assertFalse(s["upgraded"])
        r["reasons"].append({"cause": "env_fault", "secs": 60, "text": "1 min environment fault"})
        self.assertTrue(step_report.summary(r)["fault"])
        self.assertNotIn("kit/web", json.dumps(step_report.summary(r)))   # no command labels in the summary

    def test_locked_view_drops_commands(self):
        c = case_limit_then_tests()
        r = step_report.build(c["step"], c["program"], c["records"], log_lines=c["log_lines"], streams=c["streams"],
                              progress_text=c["progress_text"], rules_text=c["rules_text"])
        self.assertTrue(r["longest"] and r["repeats"])
        lk = step_report.locked(r)
        self.assertEqual(lk["longest"], [])
        self.assertEqual(lk["repeats"], [])
        self.assertTrue(lk["locked"])
        self.assertEqual(lk["reasons"], r["reasons"])
        self.assertEqual(lk["time"]["tools"], r["time"]["tools"])
        self.assertTrue(r["longest"])                                     # the original is untouched
        self.assertNotIn("selftest.sh", json.dumps(lk))


if __name__ == "__main__":
    unittest.main()
