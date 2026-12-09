"""Warnings, account / machine and project kinds (OWNER-UX § 6k.2 A1–A7, P1–P8; 4.5 S009j).

kit/engine/warns.py (not `warnings.py`: that name would shadow the standard library's `warnings` for every script
run from kit/engine) is pure: facts in, warning records out. Each kind is checked at, below and above its
threshold; P1 for every user stop kind and never for an error stop; P2 from the monitoring list alone (no file
opened); a missing fact gives no warning; `sig` stays the same while only the figures move."""
import builtins
import os
import sys
import unittest
from unittest import mock

KIT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(KIT, "engine"))
import warns as W  # noqa: E402

NOW = 1796616000
PROJ = {"id": "p1", "name": "demo"}


def acct(**facts):
    return W.account_kinds(facts, now=NOW)


def proj(**facts):
    base = {"project": PROJ, "monitored": True}
    base.update(facts)
    return W.project_kinds(base, now=NOW)


def kinds(rows):
    return [r["kind"] for r in rows]


def plan(five=None, week=None, updated=NOW - 60, resets=NOW + 3600):
    rec = {"updated": updated}
    if five is not None:
        rec["five_hour"] = {"used_percentage": five, "resets_at": resets}
    if week is not None:
        rec["seven_day"] = {"used_percentage": week, "resets_at": resets + 86400}
    return rec


class Module(unittest.TestCase):
    def test_no_stdlib_shadow(self):
        self.assertFalse(os.path.exists(os.path.join(KIT, "engine", "warnings.py")))

    def test_record_shape(self):
        r = acct(plan=plan(five=95))[0]
        for k in ("id", "kind", "label", "severity", "project", "step", "since", "reason", "todo", "links",
                  "figures", "sig"):
            self.assertIn(k, r)
        self.assertEqual(r["id"], "A1:-:five_hour")
        self.assertIsNone(r["project"])
        self.assertEqual(r["links"][0]["kind"], "usage")

    def test_no_facts_no_warnings(self):
        self.assertEqual(W.account_kinds({}, now=NOW), [])
        self.assertEqual(W.project_kinds({"project": PROJ, "monitored": True}, now=NOW), [])


class Settings(unittest.TestCase):
    def test_defaults_and_range(self):
        self.assertEqual(W.settings({}), {"LOOPSTER_WARN_TIME_PCT": 150, "LOOPSTER_WARN_TOKENS_PCT": 150})
        s = W.settings({"LOOPSTER_WARN_USAGE_PCT": "70", "LOOPSTER_WARN_TIME_PCT": "x", "LOOPSTER_WARN_TOKENS_PCT": "5000"})
        self.assertNotIn("LOOPSTER_WARN_USAGE_PCT", s)          # 4.5 S009t: one machine value, policy warn_usage_pct
        self.assertEqual(s["LOOPSTER_WARN_TIME_PCT"], 150)       # not a number: the default
        self.assertEqual(s["LOOPSTER_WARN_TOKENS_PCT"], 150)     # out of range: the default

    def test_catalogue(self):
        sys.path.insert(0, KIT)
        import controls as C
        self.assertNotIn("LOOPSTER_WARN_USAGE_PCT", C.CATALOGUE)
        for key, lo, hi in (("LOOPSTER_WARN_TIME_PCT", 100, 1000), ("LOOPSTER_WARN_TOKENS_PCT", 100, 1000)):
            spec = C.CATALOGUE[key]
            self.assertEqual((spec["group"], spec["type"], spec["lo"], spec["hi"]), ("Warnings", "int", lo, hi))
            self.assertEqual(int(spec["default"]), W.DEFAULTS[key])
            self.assertTrue(spec["help"]["what"])


class A1Usage(unittest.TestCase):
    def test_threshold(self):
        self.assertEqual(W.USAGE_PCT_DEFAULT, 90)
        self.assertEqual(acct(plan=plan(five=89.9)), [])
        self.assertEqual(kinds(acct(plan=plan(five=90))), ["A1"])
        r = acct(plan=plan(week=94))[0]
        self.assertEqual((r["severity"], r["id"], r["since"]), ("warn", "A1:-:seven_day", NOW - 60))
        self.assertIn("94 %", r["reason"])
        self.assertEqual(r["figures"]["limit"], 90)
        self.assertIn("Weekly", r["reason"])

    def test_setting(self):
        # 4.5 S009t: the machine policy's warn_usage_pct (facts["warn_usage_pct"]); a project setting is ignored
        self.assertEqual(kinds(W.account_kinds({"plan": plan(five=75), "warn_usage_pct": 75}, now=NOW)), ["A1"])
        self.assertEqual(W.account_kinds({"plan": plan(five=74), "warn_usage_pct": 75}, now=NOW), [])
        self.assertEqual(W.account_kinds({"plan": plan(five=95), "warn_usage_pct": 97}, now=NOW), [])
        self.assertEqual(W.account_kinds({"plan": plan(five=85), "settings": {"LOOPSTER_WARN_USAGE_PCT": "80"}},
                                         now=NOW), [])
        for bad in (None, "x", 49, 100, True, 12.5):
            self.assertEqual(W.usage_pct(bad), 90, bad)
            self.assertEqual(W.account_kinds({"plan": plan(five=89), "warn_usage_pct": bad}, now=NOW), [], bad)
        self.assertEqual((W.usage_pct("70"), W.usage_pct(50), W.usage_pct(99)), (70, 50, 99))
        r = W.account_kinds({"plan": plan(five=100), "warn_usage_pct": 60}, now=NOW)[0]
        self.assertIn("at its limit", r["reason"])

    def test_at_limit(self):
        r = acct(plan=plan(five=100))[0]
        self.assertIn("at its limit", r["reason"])

    def test_reset_passed(self):
        self.assertEqual(acct(plan=plan(five=95, resets=NOW - 1)), [])

    def test_sig_bands(self):
        a, b, c = (acct(plan=plan(five=p))[0]["sig"] for p in (91, 94, 96))
        self.assertEqual(a, b)
        self.assertNotEqual(b, c)


class A2Unknown(unittest.TestCase):
    def test_missing_stale_fresh(self):
        r = acct(plan=None)
        self.assertEqual((kinds(r), r[0]["severity"], r[0]["sig"], r[0]["since"]), (["A2"], "info", "missing", None))
        self.assertEqual(acct(plan=plan(updated=NOW - 15 * 60)), [])
        r = acct(plan=plan(updated=NOW - 42 * 60))
        self.assertEqual((kinds(r), r[0]["sig"]), (["A2"], "stale"))
        self.assertIn("42 min", r[0]["reason"])
        self.assertEqual(acct(plan=plan(five=10, updated=NOW - 15 * 60 - 1))[0]["kind"], "A2")

    def test_fact_not_read(self):
        self.assertEqual(acct(), [])                # no "plan" key at all: nothing known, nothing said


class A3Accounts(unittest.TestCase):
    def test_threshold_and_errors(self):
        usage = {"five_hour": {"used_percentage": 91, "resets_at": NOW + 600}, "updated": NOW - 30}
        low = {"five_hour": {"used_percentage": 79, "resets_at": NOW + 600}, "updated": NOW - 30}
        rows = acct(accounts=[{"label": "work", "usage": usage}, {"label": "home", "usage": low},
                              {"label": "spare", "usage": None}])
        self.assertEqual([r["id"] for r in rows], ["A3:-:work"])
        self.assertEqual(rows[0]["since"], NOW - 30)
        self.assertIn("91 %", rows[0]["reason"])
        rows = acct(account_errors=["line 7: bad label"])
        self.assertEqual(kinds(rows), ["A3"])
        self.assertIn("accounts.conf", rows[0]["reason"])

    def test_set_level(self):
        usage = {"five_hour": {"used_percentage": 72, "resets_at": NOW + 600}, "updated": NOW - 30}
        self.assertEqual(acct(accounts=[{"label": "work", "usage": usage}]), [])
        rows = W.account_kinds({"accounts": [{"label": "work", "usage": usage}], "warn_usage_pct": 70}, now=NOW)
        self.assertEqual([r["id"] for r in rows], ["A3:-:work"])
        rows = W.account_kinds({"accounts": [{"label": "work", "usage": usage}], "warn_usage_pct": 73}, now=NOW)
        self.assertEqual(rows, [])

    def test_default_account_skipped(self):
        usage = {"seven_day": {"used_percentage": 99, "resets_at": NOW + 600}, "updated": NOW}
        self.assertEqual(acct(accounts=[{"label": "default", "usage": usage}]), [])


class A4Hosts(unittest.TestCase):
    def test_fails(self):
        h = {"name": "lab2", "error": "ssh exit 255: Permission denied (publickey)", "error_at": NOW - 100}
        self.assertEqual(acct(hosts=[dict(h, fails=1)]), [])
        self.assertEqual(acct(hosts=[dict(h, fails=2, error=None)]), [])
        r = acct(hosts=[dict(h, fails=3, since=NOW - 900)])[0]
        self.assertEqual((r["id"], r["since"], r["sig"]), ("A4:-:lab2", NOW - 900, "lab2:permission"))
        self.assertIn("3 failed polls", r["reason"])
        r2 = acct(hosts=[dict(h, fails=4, since=NOW - 900)])[0]
        self.assertEqual(r["sig"], r2["sig"])


class A5Tokens(unittest.TestCase):
    def test_window(self):
        t = {"id": "t1", "label": "phone", "revoked": None}
        self.assertEqual(acct(tokens=[dict(t, expires=NOW + 86400 + 1)]), [])
        r = acct(tokens=[dict(t, expires=NOW + 86400)])[0]
        self.assertEqual((r["id"], r["since"]), ("A5:-:t1", NOW))
        self.assertIn("'phone'", r["reason"])
        self.assertEqual(acct(tokens=[dict(t, expires=NOW - 1)]), [])            # expired: no longer "expiring"
        self.assertEqual(acct(tokens=[dict(t, expires=NOW + 60, revoked=NOW - 5)]), [])
        self.assertEqual(acct(tokens=[dict(t, expires=None)]), [])


class A6Disk(unittest.TestCase):
    def test_threshold(self):
        d = {"mount": "/", "min_free_mb": 2048, "projects": ["demo"]}
        self.assertEqual(acct(disks=[dict(d, free_mb=4096)]), [])
        r = acct(disks=[dict(d, free_mb=4095)])
        self.assertEqual(kinds(r), ["A6"])
        r = acct(disks=[dict(d, free_mb=1640)])[0]
        self.assertIn("1.6 GB free", r["reason"])
        self.assertIn("2.0 GB", r["reason"])
        self.assertEqual(r["id"], "A6:-:/")
        self.assertEqual(r["sig"], acct(disks=[dict(d, free_mb=1500)])[0]["sig"])
        self.assertEqual(acct(disks=[dict(d, free_mb=None)]), [])


class A7Policy(unittest.TestCase):
    def test_slot_and_guard(self):
        rows = acct(policy=[{"project": PROJ, "reason": "slot", "used": 2, "max": 2, "since": NOW - 50},
                            {"project": {"id": "p2", "name": "other"}, "reason": "plan_guard"}])
        self.assertEqual(kinds(rows), ["A7", "A7"])
        self.assertEqual(rows[0]["severity"], "info")
        self.assertIn("2 of 2", rows[0]["reason"])
        self.assertEqual(rows[0]["project"], PROJ)
        self.assertEqual(acct(policy=[{"project": PROJ, "reason": "slot", "used": 1, "max": 2}]), [])


class P1Paused(unittest.TestCase):
    def test_user_stop_kinds(self):
        r = proj(pending=12, alive=False, stop_flag=NOW - 600)
        self.assertEqual(kinds(r), ["P1"])
        self.assertEqual((r[0]["since"], r[0]["severity"]), (NOW - 600, "warn"))
        self.assertIn("12 steps wait", r[0]["reason"])
        # Kit 4.5: running with a stop flag is "stopping" (pink), not a warning; held it is paused
        self.assertEqual(proj(pending=3, alive=True, stop_flag=NOW - 60, step="S009i"), [])
        r = proj(pending=3, alive=True, stop_flag=NOW - 60, step="S009i", hold={"t": NOW - 30, "until": 0}, wait="hold")
        self.assertEqual(kinds(r), ["P1"])
        r = proj(pending=3, alive=True, hold={"t": NOW - 300, "until": 0}, wait="hold")
        self.assertEqual((kinds(r), r[0]["since"]), (["P1"], NOW - 300))
        r = proj(pending=3, alive=False, stop_after=NOW - 900)
        self.assertEqual((kinds(r), r[0]["since"]), (["P1"], NOW - 900))
        sigs = {proj(pending=3, alive=False, stop_flag=NOW - 600)[0]["sig"],
                proj(pending=3, alive=False, hold={"t": NOW - 600, "until": 0})[0]["sig"],
                proj(pending=3, alive=False, stop_after=NOW - 600)[0]["sig"]}
        self.assertEqual(len(sigs), 3)

    def test_never_for_an_error_stop(self):
        for wait in ("usage", "env", "budget", "guard", "blocked", "gate"):
            self.assertEqual(proj(pending=3, alive=True, wait=wait, stop_flag=NOW - 5), [], wait)
        self.assertEqual(proj(pending=3, alive=False), [])                         # crash / kill / sign-in
        self.assertEqual(proj(pending=3, alive=True, stop_after=NOW - 5), [])      # not happened yet: running
        self.assertEqual(proj(pending=0, alive=False, stop_flag=NOW - 5,
                              queue=[{"slug": "x", "held": False}]), [])           # nothing pending
        self.assertEqual(proj(pending=3, alive=False, hold={"t": NOW - 9, "until": NOW - 1}), [])  # hold ended

    def test_sig_ignores_figures(self):
        a = proj(pending=12, alive=False, stop_flag=NOW - 600)[0]
        b = proj(pending=11, alive=False, stop_flag=NOW - 600)[0]
        self.assertEqual(a["sig"], b["sig"])
        self.assertNotEqual(a["reason"], b["reason"])


class P2Unmonitored(unittest.TestCase):
    def test_from_the_monitoring_list_alone(self):
        opened = []
        real_open, real_stat = builtins.open, os.stat

        def count_open(*a, **k):
            opened.append(a[0])
            return real_open(*a, **k)

        def count_stat(*a, **k):
            opened.append(a[0])
            return real_stat(*a, **k)

        with mock.patch("builtins.open", count_open), mock.patch("os.stat", count_stat):
            rows = W.unmonitored({"p9": {"t": NOW - 7200, "by": "web"}}, {"p9": "orchard"}, now=NOW)
            rows2 = W.project_kinds({"project": {"id": "p9", "name": "orchard"}, "monitored": False,
                                     "monitor_t": NOW - 7200, "pending": 5, "alive": False,
                                     "stop_flag": NOW}, now=NOW)
        self.assertEqual(opened, [])
        self.assertEqual(kinds(rows), ["P2"])
        self.assertEqual(rows, rows2)                                   # nothing else, though facts were given
        r = rows[0]
        self.assertEqual((r["id"], r["severity"], r["since"], r["project"]),
                         ("P2:orchard:-", "info", NOW - 7200, {"id": "p9", "name": "orchard"}))
        self.assertIn("not monitored", r["reason"])
        self.assertEqual(r["links"][0]["kind"], "monitor")


class P3Idle(unittest.TestCase):
    def test_idle_held(self):
        r = proj(pending=0, alive=False, queue=[], last_line_t=NOW - 99)
        self.assertEqual((kinds(r), r[0]["sig"], r[0]["since"]), (["P3"], "idle", NOW - 99))
        r = proj(pending=0, alive=False, queue=[{"slug": "a", "held": True}, {"slug": "b", "held": True}])
        self.assertEqual((kinds(r), r[0]["sig"]), (["P3"], "held"))
        self.assertIn("2 programs queued, all held", r[0]["reason"])
        self.assertEqual(proj(pending=0, alive=False, queue=[{"slug": "a", "held": False}]), [])
        self.assertEqual(proj(pending=0, alive=True, queue=[]), [])
        self.assertEqual(proj(pending=1, alive=False, queue=[], stop_flag=None), [])
        self.assertEqual(proj(pending=0, alive=False), [])               # queue not known: no guess


class P4Autostart(unittest.TestCase):
    def test_off(self):
        self.assertEqual(kinds(proj(pending=8, alive=True, autostart="off")), ["P4"])
        self.assertIn("8 steps pending", proj(pending=8, alive=True, autostart="off")[0]["reason"])
        self.assertEqual(proj(pending=0, alive=True, autostart="off"), [])
        self.assertEqual(proj(pending=8, alive=True, autostart="on"), [])
        self.assertEqual(proj(pending=8, alive=True, autostart="unknown"), [])


class P5Kit(unittest.TestCase):
    def test_versions(self):
        r = proj(kit_version="4.4.0", kit_installed="4.5.0")
        self.assertEqual((kinds(r), r[0]["sig"]), (["P5"], "4.4.0>4.5.0"))
        self.assertEqual(proj(kit_version="4.5.0", kit_installed="4.5.0"), [])
        self.assertEqual(proj(kit_version="4.10.0", kit_installed="4.9.1"), [])
        self.assertEqual(proj(kit_version=None, kit_installed="4.5.0"), [])


class P6Schedule(unittest.TestCase):
    def test_pending_rules(self):
        rules = [{"id": "r1", "kind": "pause-at", "at": NOW + 3600, "state": "pending", "created": NOW - 10,
                  "by": "owner"},
                 {"id": "r2", "kind": "stop-after-step", "step": "S012", "state": "pending", "created": NOW - 5},
                 {"id": "r3", "kind": "pause-at", "at": NOW - 5, "state": "fired", "created": NOW - 99}]
        rows = proj(schedule=rules)
        self.assertEqual([r["id"] for r in rows], ["P6:demo:r1", "P6:demo:r2"])
        self.assertEqual(rows[0]["since"], NOW - 10)
        self.assertIn("Stop after S012", rows[1]["reason"])


class P7Dirty(unittest.TestCase):
    def test_outside_the_loop(self):
        rows = proj(dirty=["kit/web/app.css", "loopster/PROGRESS.md", "kit/web/brand.js"], running=False)
        self.assertEqual(kinds(rows), ["P7"])
        self.assertEqual(rows[0]["figures"]["count"], 2)
        self.assertIn("kit/web/app.css", rows[0]["reason"])
        self.assertEqual(proj(dirty=["loopster/TASKS.md"], running=False), [])
        self.assertEqual(proj(dirty=[], running=False), [])
        self.assertEqual(proj(running=False), [])                          # git missing: nothing

    def test_while_a_step_runs(self):
        rows = proj(dirty=["a.py", "b.py"], running=True, baseline_dirty=["b.py"])
        self.assertEqual(rows[0]["figures"]["paths"], ["b.py"])
        self.assertEqual(proj(dirty=["a.py"], running=True, baseline_dirty=[]), [])

    def test_more_and_sig(self):
        paths = ["f%d" % i for i in range(6)]
        r = proj(dirty=paths, running=False)[0]
        self.assertIn("and 4 more", r["reason"])
        self.assertEqual(r["sig"], proj(dirty=list(reversed(paths)), running=False)[0]["sig"])
        self.assertNotEqual(r["sig"], proj(dirty=paths[:5], running=False)[0]["sig"])


class P8Budget(unittest.TestCase):
    def test_threshold(self):
        b = {"key": "LOOPSTER_PROGRAM_TOKEN_BUDGET", "limit": 200_000_000}
        self.assertEqual(proj(budgets=[dict(b, used=159_000_000)]), [])
        r = proj(budgets=[dict(b, used=160_000_000)])
        self.assertEqual(kinds(r), ["P8"])
        r = proj(budgets=[dict(b, used=164_000_000)])[0]
        self.assertIn("82 %", r["reason"])
        self.assertIn("164M of 200M", r["reason"])
        self.assertEqual(r["sig"], proj(budgets=[dict(b, used=161_000_000)])[0]["sig"])
        self.assertEqual(proj(budgets=[dict(b, used=200_000_000)]), [])       # at 100 % it is a problem
        self.assertEqual(proj(budgets=[dict(b, limit=0, used=5)]), [])        # not set
        c = proj(budgets=[{"key": "LOOPSTER_DAY_COST_CAP", "limit": 20.0, "used": 17.5}])[0]
        self.assertIn("$17.50 of $20.00", c["reason"])


class OrderAndSummary(unittest.TestCase):
    def test_order(self):
        recs = [
            {"id": "P4:b:-", "severity": "info", "project": {"id": "pb", "name": "b"}, "since": 5},
            {"id": "P1:b:-", "severity": "warn", "project": {"id": "pb", "name": "b"}, "since": 9},
            {"id": "A1:-:five_hour", "severity": "warn", "project": None, "since": 1},
            {"id": "P1:a:-", "severity": "warn", "project": {"id": "pa", "name": "a"}, "since": 2},
            {"id": "P7:a:-", "severity": "warn", "project": {"id": "pa", "name": "a"}, "since": None},
        ]
        got = [r["id"] for r in W.order(recs, selected="pb")]
        self.assertEqual(got, ["P1:b:-", "A1:-:five_hour", "P1:a:-", "P7:a:-", "P4:b:-"])
        got = [r["id"] for r in W.order(recs)]
        self.assertEqual(got, ["A1:-:five_hour", "P1:a:-", "P7:a:-", "P1:b:-", "P4:b:-"])

    def test_summary(self):
        rows = acct(plan=plan(five=95)) + proj(kit_version="1.0", kit_installed="2.0")
        s = W.summary(rows)
        self.assertEqual((s["warn"], s["info"]), (1, 1))
        rows2 = acct(plan=plan(five=96)) + proj(kit_version="1.0", kit_installed="2.0")
        self.assertEqual(W.summary(rows2)["sig"], s["sig"])                    # figures only: same sig
        self.assertNotEqual(W.summary(rows[:1])["sig"], s["sig"])

    def test_reason_masked_and_cut(self):
        r = acct(account_errors=["token sk-ant-api03-" + "a" * 40 + " " + "word " * 60])[0]
        self.assertNotIn("sk-ant-api03-aaaa", r["reason"])
        self.assertLessEqual(len(r["reason"]), 200)
        self.assertTrue(r["reason"].endswith("…"))


# ---- 4.5 S009k: step kinds S1–S3 and plan and record kinds R1–R3 -------------------------------------------
LADDER = ["sonnet-high", "opus-medium", "opus-high", "opus-xhigh", "fable-high"]


def run(step=None, **facts):
    base = {"project": PROJ, "ladder": LADDER}
    base["running"] = [dict({"id": "S009a", "attempt": 1, "started": NOW - 1500, "est_secs": 1500,
                             "est_tokens": 4000000, "tokens": 1000000, "rung": "opus-high",
                             "tag_rung": "opus-high"}, **(step or {}))]
    base.update(facts)
    return W.step_kinds(base, now=NOW)


def recs(**facts):
    base = {"project": PROJ}
    base.update(facts)
    return W.record_kinds(base, now=NOW)


class S1Long(unittest.TestCase):
    def test_threshold(self):
        self.assertNotIn("S1", kinds(run({"started": NOW - 2249})))           # 149.9 %
        at = [r for r in run({"started": NOW - 2250}) if r["kind"] == "S1"]   # 150 %
        self.assertEqual(len(at), 1)
        r = [r for r in run({"started": NOW - 2280}) if r["kind"] == "S1"][0]
        self.assertEqual(r["id"], "S1:demo:S009a")
        self.assertEqual((r["severity"], r["step"]), ("warn", "S009a"))
        self.assertEqual(r["reason"], "S009a at 38 m of 25 m expected (152 %)")
        self.assertEqual(r["figures"], {"elapsed_s": 2280, "expected_s": 1500, "pct": 152})
        self.assertEqual(r["since"], NOW - 2280 + 2250)                         # the moment it crossed
        self.assertEqual(r["links"][0], {"kind": "step", "label": "Step details", "step": "S009a", "tab": "work"})

    def test_no_est_tag_no_s1(self):
        self.assertNotIn("S1", kinds(run({"started": NOW - 99999, "est_secs": None})))

    def test_setting_and_sig(self):
        self.assertIn("S1", kinds(run({"started": NOW - 1800}, settings={"LOOPSTER_WARN_TIME_PCT": 120})))
        a = [r for r in run({"started": NOW - 2280}) if r["kind"] == "S1"][0]
        b = [r for r in run({"started": NOW - 2330}) if r["kind"] == "S1"][0]
        c = [r for r in run({"started": NOW - 3000}) if r["kind"] == "S1"][0]
        self.assertEqual(a["sig"], b["sig"])
        self.assertNotEqual(a["sig"], c["sig"])                                # 200 %: a new band


class S2Tokens(unittest.TestCase):
    def test_threshold(self):
        self.assertNotIn("S2", kinds(run({"tokens": 5999999})))
        r = [r for r in run({"tokens": 7100000, "est_tokens": 4200000}) if r["kind"] == "S2"][0]
        self.assertEqual(r["reason"], "S009a used 7.1M of 4.2M expected (169 %)")
        self.assertEqual(r["id"], "S2:demo:S009a")
        self.assertEqual(r["figures"]["pct"], 169)

    def test_no_tok_tag_no_s2(self):
        self.assertNotIn("S2", kinds(run({"tokens": 99000000, "est_tokens": None})))
        self.assertNotIn("S2", kinds(run({"tokens": None})))

    def test_program_done_steps(self):
        rows = [r for r in run(done={"tokens": 61000000, "expected": 38000000}) if r["kind"] == "S2"]
        self.assertEqual([r["id"] for r in rows], ["S2:demo:program"])
        self.assertEqual(rows[0]["reason"], "Done steps used 61M of 38M expected (160 %)")
        self.assertIsNone(rows[0]["step"])
        self.assertEqual([r for r in run(done={"tokens": 50, "expected": 38}) if r["kind"] == "S2"], [])
        self.assertEqual([r for r in run(done={"tokens": 50, "expected": 0}) if r["kind"] == "S2"], [])


class S3Retry(unittest.TestCase):
    def test_first_attempt_on_its_tag_none(self):
        self.assertNotIn("S3", kinds(run()))

    def test_attempt_rung_fallback(self):
        r = [r for r in run({"attempt": 2, "rung": "opus-xhigh", "attempt_started": NOW - 30}) if r["kind"] == "S3"][0]
        self.assertEqual(r["reason"], "S009a attempt 2, on opus-xhigh (tag opus-high)")
        self.assertEqual((r["severity"], r["since"], r["sig"]), ("info", NOW - 30, "S009a:2:opus-xhigh"))
        self.assertIn("S3", kinds(run({"rung": "opus-xhigh"})))                # stronger rung on attempt 1
        self.assertNotIn("S3", kinds(run({"rung": "opus-medium"})))            # weaker: not an upgrade
        r = [r for r in run({"fallback": True, "rung": "fable-high"}) if r["kind"] == "S3"][0]
        self.assertIn("Fable fallback", r["reason"])

    def test_parallel_one_row_per_step(self):
        rows = W.step_kinds({"project": PROJ, "ladder": LADDER, "running": [
            {"id": "S1", "attempt": 2, "rung": "opus-high", "tag_rung": "opus-high"},
            {"id": "S2", "attempt": 3, "rung": "opus-high", "tag_rung": "opus-high"}]}, now=NOW)
        self.assertEqual(sorted(r["id"] for r in rows), ["S3:demo:S1", "S3:demo:S2"])

    def test_missing_facts(self):
        self.assertEqual(W.step_kinds({"project": PROJ}, now=NOW), [])
        self.assertEqual(W.step_kinds({"project": PROJ, "running": [{"id": "S1"}]}, now=NOW), [])


class R1Stale(unittest.TestCase):
    def test_brief_and_knowledge(self):
        self.assertEqual(recs(brief_stale=None, knowledge_stale=None), [])
        self.assertEqual(recs(brief_stale={"text": "  ", "t": NOW}), [])
        r = recs(brief_stale={"text": "changed: loopster/RULES.md\nchanged: docs/a.md\nchanged: kit/x.py\n", "t": NOW - 9})[0]
        self.assertEqual((r["kind"], r["severity"], r["since"]), ("R1", "info", NOW - 9))
        self.assertTrue(r["reason"].startswith("Brief stale: 3 sources changed (loopster/RULES.md, docs/a.md"), r["reason"])
        k = recs(knowledge_stale={"count": 5, "anchors": ["k-a", "k-b", "k-c", "k-d", "k-e"]})[0]
        self.assertEqual(k["reason"], "5 knowledge entries stale")
        self.assertEqual(recs(knowledge_stale={"count": 0, "anchors": []}), [])
        both = recs(brief_stale={"text": "changed: a.md", "t": 1}, knowledge_stale={"count": 1, "anchors": ["k-a"]})
        self.assertEqual(len(both), 1)
        self.assertIn("1 knowledge entry stale", both[0]["reason"])


class R2Lint(unittest.TestCase):
    def test_codes_per_program(self):
        rows = recs(lint=[{"program": "loop-kit-4-6-help", "codes": ["W2", "W8", "W2", "W2"]},
                          {"program": "clean", "codes": []}])
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["id"], r["severity"]), ("R2:demo:loop-kit-4-6-help", "info"))
        self.assertEqual(r["reason"], "loop-kit-4-6-help: 4 warnings (W2 ×3, W8 ×1)")
        self.assertEqual(r["links"][0]["kind"], "editor")


class R3OwnerQueue(unittest.TestCase):
    L = ["- 2026-11-25 · old thing · p S001 · owner: do it · meanwhile: x",
         "- 2026-12-06 · decision · p S009i · owner: confirm or change it · meanwhile: y",
         "- 2026-12-07 · cred · p S009j · owner: provide key · meanwhile: z"]

    def test_no_mark_last_seven_days(self):
        r = recs(owner_queue={"lines": self.L, "seen": None})[0]
        self.assertEqual((r["kind"], r["severity"]), ("R3", "warn"))
        self.assertEqual(r["figures"]["unseen"], 2)                             # 11-25 is older than 7 days
        self.assertTrue(r["reason"].startswith("2 owner-queue lines not seen, the newest: "), r["reason"])
        self.assertIn("provide key", r["reason"])
        self.assertEqual(r["links"][0]["kind"], "owner_queue")

    def test_mark(self):
        mark = {"lines": 2, "hash": W.line_hash(self.L[1])}
        r = recs(owner_queue={"lines": self.L, "seen": mark})
        self.assertEqual(r[0]["figures"]["unseen"], 1)
        mark = {"lines": 3, "hash": W.line_hash(self.L[2])}
        self.assertEqual(recs(owner_queue={"lines": self.L, "seen": mark}), [])
        self.assertEqual(recs(owner_queue={"lines": [], "seen": None}), [])
        self.assertEqual(recs(owner_queue=None), [])

    def test_sig(self):
        a = recs(owner_queue={"lines": self.L, "seen": None})[0]["sig"]
        b = recs(owner_queue={"lines": self.L + ["- 2026-12-07 · more · p S9 · owner: x · meanwhile: y"],
                              "seen": None})[0]["sig"]
        self.assertNotEqual(a, b)



# ---- 4.11 S015: health kinds (HEALTH.md § 3, § 6) ------------------------------------------------------------------
class P9RunnerStopped(unittest.TestCase):
    STOP = {"state": "stopped_unexpectedly", "cause": "reboot", "cause_text": "the computer restarted",
            "exit": None, "last_seen": NOW - 600, "notified": False}

    def test_record(self):
        r = [x for x in proj(runner_stopped=self.STOP) if x["kind"] == "P9"]
        self.assertEqual(len(r), 1)
        r = r[0]
        self.assertEqual((r["severity"], r["label"], r["id"]), ("warn", "Runner stopped unexpectedly", "P9:demo:runner"))
        self.assertIn("because the computer restarted. Nobody asked it to stop.", r["reason"])
        self.assertIn("loopster/start.sh", r["todo"])
        self.assertIn("autostart.sh enable", r["todo"])

    def test_sig_changes_with_cause_and_time(self):
        sig = lambda st: [x for x in proj(runner_stopped=st) if x["kind"] == "P9"][0]["sig"]
        a = sig(self.STOP)
        self.assertEqual(a, sig(dict(self.STOP, notified=True)))
        self.assertNotEqual(a, sig(dict(self.STOP, cause="gone", cause_text="it was killed or crashed")))
        self.assertNotEqual(a, sig(dict(self.STOP, last_seen=NOW - 60)))

    def test_none_or_missing(self):
        self.assertNotIn("P9", kinds(proj(runner_stopped=None)))
        self.assertNotIn("P9", kinds(proj()))
        self.assertNotIn("P9", kinds(proj(runner_stopped={"state": "stopped_unexpectedly"})))  # no time: no guess


class A8Machine(unittest.TestCase):
    BUSY = {"load_per_cpu": 1.8, "mem_free_pct": 40, "disks": [{"mount": "/", "free_mb": 3 * 1024, "projects": ["demo"]}]}

    def test_record(self):
        r = [x for x in acct(machine=self.BUSY, machine_policy={}) if x["kind"] == "A8"]
        self.assertEqual(len(r), 1)
        r = r[0]
        self.assertEqual((r["id"], r["severity"], r["label"]), ("A8:-:machine", "warn", "Machine very busy"))
        self.assertIn("load 1.8 per processor (warning at 1.5)", r["reason"])
        self.assertIn("3.0 GB free on the disk of demo", r["reason"])
        self.assertIn("machine policy", r["todo"])
        self.assertEqual(r["sig"], "A8:disks,load_per_cpu")

    def test_policy_and_a6(self):
        self.assertNotIn("A8", kinds(acct(machine={"load_per_cpu": 1.8}, machine_policy={"warn_load_per_cpu": 2})))
        # the disk A6 already names is left out of A8
        rows = acct(machine={"disks": [{"mount": "/", "free_mb": 3 * 1024}]}, machine_policy={},
                    disks=[{"mount": "/", "free_mb": 3 * 1024, "min_free_mb": 2048, "projects": ["demo"]}])
        self.assertEqual(kinds(rows), ["A6"])

    def test_quiet_or_unknown(self):
        self.assertNotIn("A8", kinds(acct(machine={"load_per_cpu": 0.3, "mem_free_pct": 60})))
        self.assertNotIn("A8", kinds(acct(machine=None)))
        self.assertNotIn("A8", kinds(acct()))


class A9WebStopped(unittest.TestCase):
    LAST = {"last_seen": NOW - 4000, "cause": "reboot", "started_again": NOW - 3600}

    def test_record(self):
        r = [x for x in acct(web_last_stop=self.LAST) if x["kind"] == "A9"]
        self.assertEqual(len(r), 1)
        r = r[0]
        self.assertEqual((r["severity"], r["label"], r["id"]), ("info", "Web dashboard had stopped", "A9:-:web"))
        self.assertIn("because the computer restarted. It was started again at", r["reason"])
        self.assertEqual(r["todo"], "Nothing to do: it is running again.")
        self.assertNotEqual(r["sig"], [x for x in acct(web_last_stop=dict(self.LAST, cause="gone"))][0]["sig"])

    def test_gone_after_a_day(self):
        self.assertNotIn("A9", kinds(acct(web_last_stop=dict(self.LAST, started_again=NOW - 24 * 3600 - 1))))
        self.assertIn("A9", kinds(acct(web_last_stop=dict(self.LAST, started_again=NOW - 24 * 3600 + 60))))
        self.assertNotIn("A9", kinds(acct(web_last_stop=None)))
        self.assertNotIn("A9", kinds(acct(web_last_stop={"cause": "reboot"})))


if __name__ == "__main__":
    unittest.main()
