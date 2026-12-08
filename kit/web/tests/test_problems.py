"""Problems model kit/engine/problems.py (FEATURES § 14.6; S014): one fixture per kind (blocked, waiting_blocked,
connection, env_fault, usage_wait, stuck, diagnosing, deferred, killed, merge_conflict, escalation), the ending
rules, order, ids, counts, reason text and masking, the owner-queue line, the log scope (active program, worker
output blocks skipped), the CLI (--json, text, exit codes 0/2/4) and the warm-call time on 150 steps."""
import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT / "engine"))
import problems as pr  # noqa: E402

PROG = "loop-kit-demo"
NOW = 1796560000
T0 = "2026-12-06 08:00:00"            # 1796544000
T0_EPOCH = 1796544000


def ts(offset=0):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(T0_EPOCH + offset))


def tasks(marks=None, extra=""):
    m = {"S001": "x", "S002": " ", "S003": " ", "S004": " ", "S005": " "}
    m.update(marks or {})
    return (f"<!-- program: {PROG} -->\n# Tasks\n\n## T1 — one\n\n"
            f"- [{m['S001']}] **S001** {{rung:sonnet-high est:5m tok:1M}} first step. Verify: true\n"
            f"- [{m['S002']}] **S002** {{rung:sonnet-high est:5m tok:1M par}} second step. Verify: true\n"
            f"- [{m['S003']}] **S003** {{rung:sonnet-high est:5m tok:1M after:S002}} third step. Verify: true\n"
            f"- [{m['S004']}] **S004** {{rung:sonnet-high est:5m tok:1M par}} fourth step. Verify: true\n"
            f"{extra}"
            f"- [{m['S005']}] **S005** {{rung:sonnet-high est:5m tok:1M after:S004}} fifth step. Verify: true\n")


class Base(unittest.TestCase):
    def setUp(self):
        self.repo = Path(tempfile.mkdtemp(prefix="problems."))
        self.addCleanup(shutil.rmtree, self.repo, True)
        self.loop = self.repo / "loopster"
        (self.loop / ".state").mkdir(parents=True)
        self.write("TASKS.md", tasks())
        self.log_lines = [f"[{ts()} UTC] active program: {PROG}"]
        self.env = {"LOOPSTER_TZ": "UTC"}

    def write(self, rel, text):
        p = self.loop / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def log(self, offset, text):
        self.log_lines.append(f"[{ts(offset)} UTC] {text}")

    def build(self, **kw):
        self.write("loopster.log", "\n".join(self.log_lines) + "\n")
        return pr.build(str(self.loop), now=NOW, env=kw.get("env", self.env))

    def kinds(self, data):
        return [p["id"] for p in data["problems"]]

    def one(self, data, pid):
        hits = [p for p in data["problems"] if p["id"] == pid]
        self.assertEqual(len(hits), 1, self.kinds(data))
        return hits[0]

    def blocked_json(self, rows, clocks=None, program=PROG):
        self.write(".state/blocked.json", json.dumps({"version": 1, "program": program, "clocks": clocks or {},
                                                      "blocked": rows, "history": {}}))


def block_row(step, **kw):
    r = {"step": step, "since": T0_EPOCH + 600, "clock_started": T0_EPOCH, "waited": 300, "kind": "probe",
         "scope": "step", "fault": "pg", "reason": "probe `pg_isready -h localhost` exited 2",
         "probe": "pg_isready -h localhost", "parked": {"ref": f"loopster/parked/{step}", "sha": "abc", "base": "def",
                                                       "files": ["kit/a.py", "kit/b.py"]},
         "last_check": 0, "next_check": T0_EPOCH + 900, "checks": 2, "check_result": "probe exited 2",
         "held_up": [], "by": "runner"}
    r.update(kw)
    return r


class EmptyAndScope(Base):
    def test_no_problems(self):
        d = self.build()
        self.assertEqual(d["problems"], [])
        self.assertEqual(d["counts"], {"red": 0, "amber": 0, "info": 0})
        self.assertEqual(d["program"], PROG)
        self.assertEqual(d["version"], 1)

    def test_no_tasks(self):
        (self.loop / "TASKS.md").unlink()
        d = self.build()
        self.assertEqual(d["problems"], [])
        self.assertIsNone(d["program"])

    def test_log_before_active_program_ignored(self):
        self.log_lines = [f"[{ts(0)} UTC] step S002 stuck (failed on the top rung opus-xhigh); nothing left to defer",
                          f"[{ts(10)} UTC] active program: {PROG}"]
        self.assertEqual(self.build()["problems"], [])

    def test_other_program_line_does_not_reset_scope(self):
        self.log(5, "step S002 stuck (failed on the top rung opus-xhigh); nothing left to defer")
        self.log(6, "active program: other-program")
        self.assertIn("stuck:S002", self.kinds(self.build()))

    def test_worker_output_skipped(self):
        self.log_lines += ["----- worker output (iteration 3, step S002, exit 0, 10s) -----",
                           f"[{ts(5)} UTC] step S002 stuck (fake inside worker output); nothing left to defer",
                           "----- end worker output -----"]
        self.assertEqual(self.build()["problems"], [])

    def test_blocked_json_of_other_program_ignored(self):
        self.blocked_json([block_row("S002")], program="other")
        self.assertEqual(self.build()["problems"], [])


class Blocked(Base):
    def test_blocked_fields(self):
        self.blocked_json([block_row("S002")])
        self.write(".state/current", "program=loop-kit-demo\nstep=S004\n")
        self.write("OWNER_QUEUE.md", f"- 2026-12-06 · S002 blocked · {PROG} S002 · owner: fix probe, then retry now"
                                     " · meanwhile: S004 runs\n")
        self.write(".state/attempts", f"{PROG} S002 1 sonnet-high 0 0 0\n")
        d = self.build()
        p = self.one(d, "blocked:S002")
        self.assertEqual((p["severity"], p["label"], p["step"], p["steps"]), ("red", "Blocked", "S002", ["S002"]))
        self.assertEqual(p["title"], "second step")
        self.assertEqual(p["since"], T0_EPOCH + 600)
        self.assertEqual(p["reason_source"], "blocked.json")
        self.assertEqual(p["now"], "runs the steps that do not depend on it (now: S004)")
        self.assertEqual(p["next_check"], T0_EPOCH + 900)
        self.assertEqual(p["held_up"], ["S003"])
        self.assertEqual(p["actions"], ["retry-now", "resolve", "defer", "note"])
        det = p["detail"]
        self.assertEqual(det["parked"], {"ref": "loopster/parked/S002", "files": ["kit/a.py", "kit/b.py"]})
        self.assertEqual(det["owner_line"], "fix probe, then retry now")
        self.assertEqual((det["checks"], det["attempts"], det["block_kind"]), (2, 1, "probe"))
        self.assertEqual(d["counts"]["red"], 1)

    def test_owner_block_and_nothing_running(self):
        self.blocked_json([block_row("S002", kind="owner", reason="owner set it aside")])
        p = self.one(self.build(), "blocked:S002")
        self.assertEqual(p["reason_source"], "owner")
        self.assertIsNone(p["next_check"])
        self.assertEqual(p["now"], "waits on it: nothing else is ready")

    def test_owner_action_block(self):
        # OWNER-UX § 6d.1 (4.7 S005): the worker said Kind: owner; the step is set aside at once with the action
        self.blocked_json([block_row("S002", kind="owner_action", reason="owner:install bubblewrap",
                                     probe="command -v bwrap", waited=0)])
        d = self.build()
        p = self.one(d, "blocked:S002")
        self.assertEqual(p["reason"], "owner:install bubblewrap")
        self.assertEqual(p["reason_source"], "owner action")
        self.assertEqual(p["detail"]["owner_action"], "install bubblewrap")
        self.assertEqual(p["next_check"], T0_EPOCH + 900)               # its probe is re-run between steps
        self.assertEqual(pr.step_labels(d)["S002"], ["blocked", "owner action", "parked"])
        self.blocked_json([block_row("S002", kind="owner_action", reason="owner:sign in", probe="", parked=None)])
        p = self.one(self.build(), "blocked:S002")
        self.assertIsNone(p["next_check"])                              # no probe: only retry now or resolve
        self.assertEqual(p["detail"]["owner_action"], "sign in")

    def test_owner_alert_fields_and_signin(self):
        # OWNER-UX § 6d.3 (4.7 S007): the red banner names the action and the command to run (no `detail` needed)
        self.blocked_json([block_row("S002", kind="owner_action", reason="owner:install bubblewrap",
                                     probe="command -v bwrap", waited=0)])
        p = self.one(self.build(), "blocked:S002")
        self.assertEqual(p["action"], "install bubblewrap")
        self.assertEqual(p["command"], "loopster controls request retry-now --step S002")
        self.assertIn("action", pr.public({"problems": [p]})[0])
        # the sign-in expires within 3 days: a red problem without a step, from the runner's daily check
        self.write(".state/signin.json", json.dumps({"checked": NOW - 3600, "status": "expiring",
                                                     "expires": NOW + 2 * 86400 + 60}))
        d = self.build()
        s = self.one(d, "signin:-")
        self.assertEqual((s["severity"], s["label"], s["step"]), ("red", "Sign-in expiring", None))
        self.assertEqual(s["command"], "claude setup-token")
        self.assertIn("expires", s["action"])
        self.assertEqual(s["actions"], [])
        self.assertIn("Sign-in expiring", pr.render(d, now=NOW))
        # renewed: gone
        self.write(".state/signin.json", json.dumps({"checked": NOW, "status": "ok", "expires": NOW + 300 * 86400}))
        self.assertNotIn("signin:-", self.kinds(self.build()))

    def test_needs_block(self):
        # OWNER-UX § 6d.2 (4.7 S006): unmet `needs:` found before any session; its probe is the needs check
        self.blocked_json([block_row("S002", kind="needs", reason="needs:bwrap: bwrap not found on PATH",
                                     probe="python3 -B loopster/engine/needs.py check --tasks loopster/TASKS.md --step S002", waited=0)])
        d = self.build()
        p = self.one(d, "blocked:S002")
        self.assertEqual(p["reason_source"], "needs")
        self.assertEqual(p["detail"]["needs"], "bwrap: bwrap not found on PATH")
        self.assertEqual(p["next_check"], T0_EPOCH + 900)
        self.assertEqual(pr.step_labels(d)["S002"], ["blocked", "needs", "parked"])

    def test_closed_step_not_blocked(self):
        self.blocked_json([block_row("S002")])
        self.write("TASKS.md", tasks({"S002": "x"}))
        self.assertEqual(self.build()["problems"], [])

    def test_waiting_blocked(self):
        self.blocked_json([block_row("S002"), block_row("S004", since=T0_EPOCH + 700)])
        self.write(".state/wait", f"kind=blocked\nuntil={T0_EPOCH + 1200}\nreason=only blocked steps left\n"
                                  f"since={T0_EPOCH + 800}\n")
        d = self.build()
        p = self.one(d, "waiting_blocked:S002")
        self.assertEqual(p["steps"], ["S002", "S004"])
        self.assertEqual(p["held_up"], ["S003", "S005"])
        self.assertEqual(p["actions"], [])
        self.assertEqual(p["now"], "waits; checks the blocked steps again at 08:20")
        self.assertEqual(p["next_check"], T0_EPOCH + 1200)
        self.assertEqual(self.kinds(d), ["blocked:S002", "blocked:S004", "waiting_blocked:S002"])


class Waits(Base):
    def test_connection_from_wait(self):
        self.write(".state/wait", f"kind=env\nuntil={T0_EPOCH + 120}\nreason=environment fault (connection: api.anthropic.com"
                                  f" unreachable)\nsince={T0_EPOCH + 60}\n")
        p = self.one(self.build(), "connection:-")
        self.assertEqual((p["step"], p["steps"], p["since"]), (None, [], T0_EPOCH + 60))
        self.assertEqual(p["now"], "waits; no step is set aside")
        self.assertEqual(p["actions"], ["retry-now"])

    def test_connection_from_log_and_back(self):
        self.log(30, "connection: down (dns: api.anthropic.com: no address); Loopster waits, no step is blocked")
        p = self.one(self.build(), "connection:-")
        self.assertEqual((p["since"], p["reason"], p["reason_source"]), (T0_EPOCH + 30, "dns: api.anthropic.com: no address", "log"))
        self.log(90, "connection: back")
        self.assertEqual(self.build()["problems"], [])

    def env_wait(self):
        self.write(".state/current", "program=loop-kit-demo\nstep=S002\n")
        self.write(".state/wait", f"kind=env\nuntil={T0_EPOCH + 240}\nreason=environment fault (probe failed)\n"
                                  f"since={T0_EPOCH + 100}\n")

    def test_env_fault_progress_reason_and_clock(self):
        self.env_wait()
        self.write("PROGRESS.md", "# log\n\n### S002 — ENV_FAULT — 2026-12-06 08:01 UTC\n- Did: tried\n"
                                  "- Error: postgres refused the connection (token sk-abcdefghijklmnop)\n"
                                  "- Probe: `pg_isready -h localhost`\n- Commit: none\n")
        self.blocked_json([], clocks={"S002": {"started": T0_EPOCH + 100, "waited": 120}})
        p = self.one(self.build(), "env_fault:S002")
        self.assertEqual(p["reason"], "postgres refused the connection (token ***)")
        self.assertEqual(p["reason_source"], "progress")
        self.assertEqual(p["detail"]["probe"], "pg_isready -h localhost")
        self.assertEqual(p["detail"]["fault_scope"], "step")
        self.assertEqual(p["detail"]["block_clock"], {"waited": 120, "limit": 300})
        set_aside = time.strftime("%H:%M", time.gmtime(NOW + 180))
        self.assertEqual(p["now"], f"waits and retries when the probe passes; sets the step aside at {set_aside}")
        self.assertEqual(p["held_up"], ["S003"])
        self.assertEqual(p["actions"], ["retry-now", "skip", "defer", "note"])
        self.assertEqual(p["next_check"], T0_EPOCH + 240)

    def test_env_fault_variants(self):
        self.env_wait()
        p = self.one(self.build(env={"LOOPSTER_BLOCK_AFTER": "0"}), "env_fault:S002")
        self.assertEqual((p["now"], p["reason"], p["reason_source"]),
                         ("waits (skip-ahead is off)", "environment fault (probe failed)", "wait"))
        self.write("PROGRESS.md", "### S002 — ENV_FAULT — x\n- Fault: network gone\n- Fault scope: machine\n")
        p = self.one(self.build(), "env_fault:S002")
        self.assertEqual(p["now"], "waits (the whole machine: fault scope machine)")
        self.write("PROGRESS.md", "### S002 — ENV_FAULT — x\n- Fault: db\n")
        self.log(150, "same fault: S002 — probe as blocked S004; Loopster waits (not the step's fault)")
        p = self.one(self.build(), "env_fault:S002")
        self.assertEqual(p["now"], "waits; the same fault already blocks S004")

    def test_env_fault_gone_while_blocked(self):
        self.env_wait()
        self.blocked_json([block_row("S002")])
        self.assertEqual(self.kinds(self.build()), ["blocked:S002"])

    def test_usage_wait(self):
        self.log(20, "account usage limit reached; waiting 60 min (until 2026-12-06 09:00 UTC), then retrying step S004 (wait 1).")
        self.write(".state/wait", f"kind=usage\nuntil={T0_EPOCH + 3600}\nreason=usage limit\nsince={T0_EPOCH + 20}\n")
        d = self.build()
        p = self.one(d, "usage_wait:S004")
        self.assertEqual((p["severity"], p["actions"], p["reason_source"]), ("amber", [], "log"))
        self.assertEqual(p["now"], "waits until 09:00, then retries S004")
        self.assertEqual(d["counts"], {"red": 0, "amber": 1, "info": 0})


class LogKinds(Base):
    def test_stuck_then_diagnosing(self):
        self.log(10, "--- iteration 4 [loop-kit-demo]: step S002 (4 unchecked) on opus-xhigh ---")
        self.log(20, "step S002 stuck (failed on the top rung opus-xhigh); nothing left to defer")
        self.write("PROGRESS.md", "### S002 — STUCK — x\n- Why: the API keeps changing\n")
        p = self.one(self.build(), "stuck:S002")
        self.assertEqual((p["reason"], p["detail"]["progress"]), ("failed on the top rung opus-xhigh", "the API keeps changing"))
        self.assertEqual(p["actions"], ["defer", "note"])
        self.assertEqual(p["held_up"], ["S003"])
        self.log(30, "step S002 stuck (failed on the top rung opus-xhigh); inserted S002dx before it")
        self.write("TASKS.md", tasks(extra="").replace("- [ ] **S002**", "- [ ] **S002dx** {rung:opus-xhigh} diagnose. Verify: true\n- [ ] **S002**"))
        d = self.build()
        self.assertEqual(self.kinds(d), ["diagnosing:S002"])
        p = d["problems"][0]
        self.assertEqual((p["since"], p["detail"]["diagnose_step"]), (T0_EPOCH + 30, "S002dx"))
        self.assertEqual(p["now"], "runs S002dx (diagnose and fix), then gives S002 one more attempt")

    def test_stuck_ends_on_next_attempt(self):
        self.log(20, "step S002 stuck (3 attempts without progress); nothing left to defer")
        self.log(30, "--- iteration 5 [loop-kit-demo]: step S002 (4 unchecked) ---")
        self.assertEqual(self.build()["problems"], [])

    def test_deferred_root_and_dependents(self):
        self.write("TASKS.md", tasks({"S002": "~", "S003": "~"})
                   .replace("second step. Verify: true\n", "second step. Verify: true\n  - Deferred 2026-12-06: stuck twice\n")
                   .replace("third step. Verify: true\n", "third step. Verify: true\n  - Deferred 2026-12-06: depends on deferred S002\n"))
        d = self.build()
        self.assertEqual(self.kinds(d), ["deferred:S002"])
        p = d["problems"][0]
        self.assertEqual((p["since"], p["reason"], p["reason_source"]), (T0_EPOCH - 8 * 3600, "stuck twice", "tasks"))
        self.assertEqual((p["held_up"], p["actions"]), (["S003"], ["undefer", "note"]))

    def test_killed_variants_and_end(self):
        self.write(".state/attempts", f"{PROG} S002 1 sonnet-high 0 0 0\n")
        self.log(10, "--- iteration 4 [loop-kit-demo]: step S002 (4 unchecked) ---")
        self.log(20, "iteration 4 hit the 60m limit (safety cap; session killed) after 3600s.")
        p = self.one(self.build(), "killed:S002")
        self.assertEqual((p["reason"], p["now"]), ("safety cap 60m reached", "retries it (attempt 2 of 3 before it is stuck)"))
        self.log(30, "--- iteration 5 [loop-kit-demo]: step S002 (4 unchecked) ---")
        self.assertIn("killed:S002", self.kinds(self.build()))          # the retry runs: still shown
        self.log(40, "iteration 5 finished in 100s.")
        self.assertEqual(self.build()["problems"], [])
        self.log(50, "owner kill (mode retry): step S004 runs again on opus (not counted).")
        self.assertEqual(self.one(self.build(), "killed:S004")["reason"], "killed by the owner (mode retry)")
        self.log(60, "resuming step S005 (interrupted at 2026-12-06 07:00 UTC)")
        self.assertEqual(self.one(self.build(), "killed:S005")["reason"], "interrupted (the runner or machine stopped)")

    def test_watchdog_parallel_worker(self):
        self.log(10, "--- iteration 4 [loop-kit-demo]: step S004 (4 unchecked) on opus-high, attempt 1 --- · worker=w2")
        self.log(20, "iteration 4: worker killed by the attempt watchdog (no output for 20 min) after 1300s. · worker=w2")
        p = self.one(self.build(), "killed:S004")
        self.assertEqual(p["reason"], "killed by the attempt watchdog (no output for 20 min)")

    def test_merge_and_unpark_conflict(self):
        self.log(10, "merge conflict: S004 — kit/a.py, kit/b.py; re-queued to run alone · worker=w1")
        self.log(11, "unpark conflict: S005 — kit/c.py; branch loopster/parked/S005 kept; starting clean")
        d = self.build()
        a, b = self.one(d, "merge_conflict:S004"), self.one(d, "merge_conflict:S005")
        self.assertEqual((a["reason"], a["now"]), ("kit/a.py, kit/b.py", "runs it again alone on the main tree"))
        self.assertEqual(b["now"], "ran it from a clean tree; its parked work is kept on loopster/parked/S005")

    def test_escalation_info_and_done_ends_all(self):
        self.log(10, "step S004 not finished on sonnet-high; next attempt escalates to opus-high.")
        d = self.build()
        p = self.one(d, "escalation:S004")
        self.assertEqual((p["severity"], p["reason"], p["now"]), ("info", "sonnet-high did not finish it", "retries it on opus-high"))
        self.assertEqual(d["counts"], {"red": 0, "amber": 0, "info": 1})
        self.log(20, "step done: S004 [loop-kit-demo] — 2/5 steps (40%), 100s; next: S005")
        self.assertEqual(self.build()["problems"], [])

    def test_ticked_step_has_no_log_problem(self):
        self.log(10, "step S004 not finished on sonnet-high; next attempt escalates to opus-high.")
        self.write("TASKS.md", tasks({"S004": "x"}))
        self.assertEqual(self.build()["problems"], [])


class OrderAndText(Base):
    def test_order_red_amber_info_then_since(self):
        self.log(10, "step S005 not finished on sonnet-high; next attempt escalates to opus-high.")
        self.log(20, "merge conflict: S004 — kit/a.py; re-queued to run alone")
        self.log(5, "step S003 stuck (failed on the top rung opus-xhigh); nothing left to defer")
        self.blocked_json([block_row("S002", since=T0_EPOCH + 30)])
        self.assertEqual(self.kinds(self.build()), ["stuck:S003", "blocked:S002", "merge_conflict:S004", "escalation:S005"])

    def test_entry_reason_order_and_cut(self):
        self.assertEqual(pr.entry_reason(["- Did: a", "- Why: b", "- Reason: c"]), "c")
        self.assertEqual(pr.entry_reason(["- Did: a"]), "a")
        self.assertEqual(pr.entry_reason(["- Commit: x"]), "")
        t = pr.one_line("word " * 60 + "end", {})
        self.assertEqual(len(t), 200)
        self.assertTrue(t.endswith("…"))

    def test_mask_env_secret(self):
        self.blocked_json([block_row("S002", reason="db password hunter2-secret refused")])
        p = self.one(self.build(env={"DB_PASSWORD": "hunter2-secret"}), "blocked:S002")
        self.assertEqual(p["reason"], "db password *** refused")

    def test_mask_without_sessions(self):
        saved = sys.modules.get("sessions")
        sys.modules["sessions"] = None                  # an installed loopster/engine has no sessions.py
        try:
            t = pr._mask("pw hunter2-secret key sk-abcdefghijk", {"DB_PASSWORD": "hunter2-secret"})
        finally:
            if saved is None:
                sys.modules.pop("sessions", None)
            else:
                sys.modules["sessions"] = saved
        self.assertEqual(t, "pw *** key ***")

    def test_mask_web_tokens_and_auth_values(self):
        # S023: loop web tokens are base64url (with - and _), so the 40-alphanumeric shape alone missed them
        admin = "Ab3-_" * 8 + "xYz"                                         # 43 chars, token_urlsafe(32)-shaped
        scoped = "lt1.t1a2b3c4d." + "Q9-z_" * 8 + "abc"
        for with_sessions in (True, False):
            saved = sys.modules.get("sessions")
            if not with_sessions:
                sys.modules["sessions"] = None
            try:
                t = pr.one_line(f"API_TOKEN={admin[:20]}9; curl -H 'Authorization: Bearer {admin}' failed; "
                                f"token {scoped}; git clone https://bob:pa55word@example.org/x.git", {})
            finally:
                if not with_sessions:
                    if saved is None:
                        sys.modules.pop("sessions", None)
                    else:
                        sys.modules["sessions"] = saved
            for secret in (admin, scoped, "pa55word", admin[:20]):
                self.assertNotIn(secret, t, (with_sessions, t))
        kept = "loopster/queue/20261206104336-loop-kit-4-3-look.md missing; test_platform_rows_carry_problem_counts"
        self.assertEqual(pr.one_line(kept, {}), kept)                     # paths, slugs and test names stay

    def test_render_text(self):
        self.blocked_json([block_row("S002")])
        out = pr.render(self.build(), "UTC", NOW)
        self.assertIn("!! Blocked · S002 — second step\n", out)
        self.assertIn("held up: S003", out)
        self.assertIn("retry-now: loopster controls request retry-now --step S002", out)
        self.assertIn("parked: loopster/parked/S002 (2 files: kit/a.py, kit/b.py)", out)
        self.assertEqual(pr.render({"problems": []}), "No problems.\n")


class Cli(Base):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = pr.main(list(argv))
        return rc, out.getvalue(), err.getvalue()

    def test_json_and_text(self):
        self.blocked_json([block_row("S002")])
        self.write("loopster.log", "\n".join(self.log_lines) + "\n")
        rc, out, _ = self.run_cli("--repo", str(self.repo), "--json")
        self.assertEqual(rc, 0)
        self.assertEqual([p["id"] for p in json.loads(out)["problems"]], ["blocked:S002"])
        rc, out, _ = self.run_cli("--loop-dir", str(self.loop))
        self.assertEqual(rc, 0)
        self.assertIn("Blocked", out)

    def test_exit_codes(self):
        self.assertEqual(self.run_cli("--repo", str(self.repo / "nope"))[0], 4)
        self.assertEqual(self.run_cli("--bogus")[0], 2)
        self.assertEqual(self.run_cli("--repo", "a", "--loop-dir", "b")[0], 2)

    def test_reads_only(self):
        self.blocked_json([block_row("S002")], program="other")
        self.write("loopster.log", "\n".join(self.log_lines) + "\n")
        before = sorted(str(p.relative_to(self.repo)) for p in self.repo.rglob("*"))
        self.run_cli("--repo", str(self.repo), "--json")
        self.assertEqual(sorted(str(p.relative_to(self.repo)) for p in self.repo.rglob("*")), before)


class Speed(Base):
    def test_warm_150_steps_under_50ms(self):
        body = "".join(f"- [{'x' if i < 60 else ' '}] **S{i:03d}** {{rung:sonnet-high est:5m tok:1M par}} step {i}. Verify: true\n"
                       for i in range(1, 151))
        self.write("TASKS.md", f"<!-- program: {PROG} -->\n# T\n\n## T1 — a\n\n{body}")
        self.blocked_json([block_row("S070")])
        for i in range(2000):
            self.log(i, f"--- iteration {i} [loop-kit-demo]: step S0{70 + i % 80:02d} (90 unchecked) ---")
        self.write("loopster.log", "\n".join(self.log_lines) + "\n")
        pr.build(str(self.loop), now=NOW, env=self.env)
        t = time.perf_counter()
        pr.build(str(self.loop), now=NOW, env=self.env)
        self.assertLess(time.perf_counter() - t, 0.05)


if __name__ == "__main__":
    unittest.main()


class Looping(Base):
    """FEATURES § 18.3 (4.7 S018): kind `looping`, live from the guard state, ended from the metrics field."""

    def guard(self, step, name="guard.json", **kw):
        st = {"v": 1, "step": step, "trigger": "repeat", "what": "pytest", "n": 4, "nudges": 1, "looping": True,
              "stop": None}
        st.update(kw)
        self.write(".state/" + name, json.dumps(st))

    def metric(self, step, attempt=1, **kw):
        r = {"program": PROG, "step": step, "attempt": attempt, "ended": T0_EPOCH + 100, "outcome": "incomplete"}
        r.update(kw)
        p = self.loop / "metrics.jsonl"
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(r) + "\n")

    def test_live_serial_stop_off_and_on(self):
        self.write(".state/current", "step=S002\n")
        self.guard("S002")
        self.log(10, "--- iteration 4 [loop-kit-demo]: step S002 (4 unchecked) ---")
        self.log(20, "loop guard: S002 looping (repeat: pytest, 4 times; 1 redirect)")
        d = self.build()
        p = self.one(d, "looping:S002")
        self.assertEqual((p["label"], p["severity"], p["actions"], p["reason_source"]),
                         ("Looping", "amber", ["note", "defer"], "guard"))
        self.assertEqual(p["reason"], "repeat: pytest, 4 times after 1 redirect")
        self.assertEqual(p["now"], "the worker goes on (LOOPSTER_GUARD_STOP is off)")
        self.assertEqual(p["since"], T0_EPOCH + 20)
        self.assertEqual(p["held_up"], [])
        self.assertEqual(pr.step_labels(d)["S002"], ["looping"])
        p = self.one(self.build(env={"LOOPSTER_TZ": "UTC", "LOOPSTER_GUARD_STOP": "on"}), "looping:S002")
        self.assertEqual(p["now"], "ends the attempt; the next attempt runs one rung stronger")

    def test_live_not_looping_or_other_step_or_stale_file(self):
        self.write(".state/current", "step=S002\n")
        self.guard("S002", looping=False)
        self.assertEqual(self.build()["problems"], [])
        self.guard("S004")                                       # a leftover state of another step
        self.assertEqual(self.build()["problems"], [])

    def test_live_parallel_worker(self):
        self.write(".state/workers/w2", "step=S004\n")
        self.guard("S004", name="guard-w2.json", trigger="flip", what="kit/a.py", n=3, nudges=0)
        p = self.one(self.build(), "looping:S004")
        self.assertEqual(p["reason"], "flip: kit/a.py, 3 times after 0 redirects")

    def test_ended_from_metrics_until_a_later_attempt_ends(self):
        self.write(".state/attempts", f"{PROG} S002 1 sonnet-high 0 0 0\n")
        self.log(10, "--- iteration 4 [loop-kit-demo]: step S002 (4 unchecked) ---")
        self.log(20, "loop guard: S002 looping (errors: 6 failed calls in a row, 6 times; 1 redirect)")
        self.log(30, "iteration 4 finished in 100s.")
        self.metric("S002", guard_nudges=1, guard_trigger="errors", guard_looping=1)
        p = self.one(self.build(), "looping:S002")
        self.assertEqual((p["reason_source"], p["since"]), ("metrics", T0_EPOCH + 20))
        self.assertEqual(p["reason"], "errors: 6 failed calls in a row, 6 times after 1 redirect")
        self.assertEqual(p["now"], "retries it (attempt 2 of 3) and tells the worker it looped")
        self.log(40, "--- iteration 5 [loop-kit-demo]: step S002 (4 unchecked) ---")
        self.assertIn("looping:S002", self.kinds(self.build()))       # the retry runs: still shown
        self.log(50, "iteration 5 finished in 100s.")
        self.metric("S002", attempt=2)
        self.assertEqual(self.build()["problems"], [])

    def test_ended_without_log_line_and_done_step(self):
        self.metric("S004", guard_nudges=0, guard_trigger="repeat", guard_looping=1, guard_stop="ended")
        p = self.one(self.build(), "looping:S004")
        self.assertEqual((p["reason"], p["since"]), ("repeat after 0 redirects", T0_EPOCH + 100))
        self.metric("S001", guard_trigger="repeat", guard_looping=1)     # S001 is ticked
        self.assertEqual(self.kinds(self.build()), ["looping:S004"])
        self.metric("S004", attempt=2, guard_trigger="repeat", guard_nudges=1)    # fired, not looping
        self.assertEqual(self.build()["problems"], [])

    def test_ending_line_keeps_the_looping_since(self):
        self.write(".state/current", "step=S002\n")
        self.guard("S002", stop="ended")
        self.log(10, "--- iteration 4 [loop-kit-demo]: step S002 (4 unchecked) ---")
        self.log(20, "loop guard: S002 looping (repeat: pytest, 4 times; 1 redirect)")
        self.log(30, "loop guard: S002 ending the attempt (repeat)")
        p = self.one(self.build(), "looping:S002")
        self.assertEqual((p["since"], p["now"]), (T0_EPOCH + 20, "ends the attempt; the next attempt runs one rung stronger"))
