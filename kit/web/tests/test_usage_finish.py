"""Usage block and finish times in the terminal (OWNER-UX §§ 1, 2; 4.9 S002): config.fmt_when, dashboard.usage_lines,
the finish time of each finished step in `status.py` (table and --steps) and in `dashboard.py`."""
import calendar
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(KIT / "engine"))
import config  # noqa: E402
import dashboard as D  # noqa: E402
import status as S  # noqa: E402


def ep(text):
    return calendar.timegm(time.strptime(text, "%Y-%m-%d %H:%M"))


NOW = ep("2026-12-08 15:00")  # a Tuesday


class FmtWhenTests(unittest.TestCase):
    def test_today_other_day_other_year(self):
        self.assertEqual(config.fmt_when(ep("2026-12-08 14:32"), NOW, value="UTC", clock=24), "14:32")
        self.assertEqual(config.fmt_when(ep("2026-12-07 14:32"), NOW, value="UTC", clock=24), "Mon 14:32")
        self.assertEqual(config.fmt_when(ep("2025-11-30 14:32"), NOW, value="UTC", clock=24), "2025-11-30 14:32")
        self.assertEqual(config.fmt_when(None, NOW), "")

    def test_twelve_hour_clock(self):
        self.assertEqual(config.fmt_when(ep("2026-12-08 14:32"), NOW, value="UTC", clock=12), "2:32 pm")
        self.assertEqual(config.fmt_when(ep("2026-12-08 00:05"), NOW, value="UTC", clock=12), "12:05 am")
        self.assertEqual(config.fmt_when(ep("2026-12-07 12:00"), NOW, value="UTC", clock=12), "Mon 12:00 pm")

    def test_zone_moves_the_day(self):
        # 23:30 UTC on Dec 7 is 02:30 on Dec 8 at +3: today there
        self.assertEqual(config.fmt_when(ep("2026-12-07 23:30"), NOW, value="+3", clock=24), "02:30")
        self.assertEqual(config.fmt_when(ep("2026-12-07 23:30"), NOW, value="UTC", clock=24), "Mon 23:30")

    def test_clock_setting(self):
        with mock.patch.dict(os.environ, {"LOOPSTER_CLOCK": "12"}):
            self.assertEqual(config.clock_hours(), 12)
            self.assertEqual(config.fmt_when(ep("2026-12-08 14:32"), NOW, value="UTC"), "2:32 pm")
        self.assertEqual(config.clock_hours("24"), 24)
        self.assertEqual(config.clock_hours("12h"), 12)
        self.assertEqual(config.clock_hours("bogus"), 24)


def plan_record():
    return {"updated": NOW - 180, "rate_limits": {
        "five_hour": {"used_percentage": 37, "resets_at": NOW + 2 * 3600 + 14 * 60},
        "seven_day": {"used_percentage": 22, "resets_at": ep("2026-12-10 10:00")},
        "spend_limit": {"used_percentage": 25, "resets_at": ep("2026-12-31 00:00"), "used_usd": 12.4,
                        "limit_usd": 50, "period": "monthly"},
        "seven_day_opus": {"used_percentage": 5, "resets_at": NOW - 60}}}


class UsageLinesTests(unittest.TestCase):
    def lines(self, rec, now=NOW):
        return D.usage_lines(D.usage_view(rec, now), now, lambda ts: config.fmt_when(ts, now, value="UTC", clock=24))

    def test_block(self):
        out = self.lines(plan_record())
        self.assertEqual(out[0], "Plan usage limits")
        self.assertRegex(out[1], r"^  Current session · Resets in 2 hr 14 min · █{7}░{13} 37% used$")
        self.assertRegex(out[2], r"^  Weekly limits · All models · Resets Thu 10:00 · █{4}░{16} 22% used$")
        self.assertIn("Spend limit · $12.40 of $50.00 this month · Resets Thu 00:00", out[3])
        self.assertEqual(out[4], "  Seven day opus · Reset at 14:59; no newer figure yet")
        self.assertEqual(out[5], "  Last updated 3 min ago")
        self.assertEqual(len(out), 6)

    def test_stale_and_not_available(self):
        out = self.lines(plan_record(), NOW + 3600)
        self.assertIn(D.USAGE_STALE_NOTE, out[-1])
        self.assertEqual(self.lines(None), [D.USAGE_HINT])
        self.assertNotIn("0%", self.lines({})[0])


def fixture(root, plan):
    loop = root / "loopster"
    loop.mkdir()
    for f in ("status.py", "metrics.py", "os_compat.py", "config.py", "dashboard.py"):
        (loop / f).write_bytes((KIT / f).read_bytes())
    (loop / "engine").symlink_to(KIT / "engine")
    (loop / "TASKS.md").write_text("<!-- program: demo -->\n# Loopster tasks — demo\n\n## T1 — One\n\n"
                                   "- [x] **S001** {rung:opus-medium est:5m} First. Verify: true.\n"
                                   "- [x] **S002** {rung:opus-medium est:5m} Second. Verify: true.\n"
                                   "- [ ] **S003** {rung:opus-medium est:5m} Third. Verify: true.\n", encoding="utf-8")
    (loop / "PROGRESS.md").write_text("# progress\n", encoding="utf-8")
    today = time.strftime("%Y-%m-%d", time.gmtime())
    (loop / "loopster.log").write_text(
        "[2025-01-02 09:00:00 UTC] --- iteration 1 [demo]: step S001\n"
        "[2025-01-02 09:10:00 UTC] step done: S001 [demo] — 1/3 steps\n"
        "[2025-01-02 09:12:00 UTC] step done: S001 [other] — not this program\n"
        "[%s 00:01:00 UTC] step done: S002 [demo] — 2/3 steps\n" % today, encoding="utf-8")
    (root / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    return loop


class StatusCliTests(unittest.TestCase):
    def run_status(self, *args, plan=None):
        now = time.time()
        plan = plan if plan is not None else {"updated": now - 150, "rate_limits": {
            "five_hour": {"used_percentage": 40, "resets_at": now + 3600 + 30 * 60 + 30},
            "seven_day": {"used_percentage": 10, "resets_at": now + 3 * 86400}}}
        with tempfile.TemporaryDirectory() as tmp:
            loop = fixture(Path(tmp), plan)
            e = {k: v for k, v in os.environ.items() if k not in ("NO_COLOR", "FORCE_COLOR")}
            e.update(LOOPSTER_CONFIG=str(Path(tmp) / "none.env"), LOOPSTER_PLAN_USAGE=str(Path(tmp) / "plan.json"),
                     LOOPSTER_TZ="UTC", LOOPSTER_CLOCK="24")
            p = subprocess.run([sys.executable, "-B", str(loop / "status.py"), *args],
                               capture_output=True, text=True, env=e, cwd=tmp, timeout=60)
            self.assertEqual(p.returncode, 0, p.stderr)
            return p.stdout

    def test_steps_view(self):
        out = self.run_status("--steps")
        self.assertIn("- **Plan usage limits:**\n  Current session · Resets in 1 hr 30 min · ", out)
        self.assertIn("40% used", out)
        self.assertRegex(out, r"  Weekly limits · All models · Resets \w{3} \d\d:\d\d · ")
        self.assertIn("  Last updated 2 min ago", out)
        self.assertIn("- **Done:** 2\n", out)
        self.assertIn("  - S001 — First · 2025-01-02 09:10 [done]", out)
        self.assertIn("  - S002 — Second · 00:01 [done]", out)

    def test_not_available_and_table(self):
        out = self.run_status("--steps", plan={})
        self.assertIn("- **Plan usage limits:** Plan usage is not available", out)
        table = self.run_status()
        self.assertIn("Plan usage", table)
        self.assertIn("| Finished |", table)
        self.assertIn("2025-01-02 09:10", table)

    def test_json_has_finished_epochs(self):
        d = json.loads(self.run_status("--json"))
        fin = {x["id"]: x["finished"] for x in d["done_steps"]}
        self.assertEqual(fin["S001"], ep("2025-01-02 09:10"))
        self.assertTrue(d["usage"]["available"])


class FinishTimesTests(unittest.TestCase):
    def test_gate_lines_take_the_iteration_program(self):
        with tempfile.TemporaryDirectory() as tmp:
            loop = Path(tmp) / "loopster"
            loop.mkdir()
            (loop / "loopster.log").write_text(
                "[2026-12-08 10:00:00 UTC] --- iteration 4 [demo]: step S004\n"
                "[2026-12-08 10:01:00 UTC] gate answered: S005 (owner)\n"
                "[2026-12-08 10:02:00 UTC] --- iteration 5 [other]: step S001\n"
                "[2026-12-08 10:03:00 UTC] gate default taken: S006\n"
                "[2026-12-08 10:04:00 UTC] step done: S007 [demo] — x\n"
                "[2026-12-08 10:05:00 UTC] step done: S007 [demo] — again\n", encoding="utf-8")
            t = S.finish_times(str(loop), "demo")
        self.assertEqual(t, {"S005": ep("2026-12-08 10:01"), "S007": ep("2026-12-08 10:05")})

    def test_impossible_date_is_skipped(self):
        """A damaged log line (month 13) is skipped, never a crash: the web snapshot calls this (500 before)."""
        with tempfile.TemporaryDirectory() as tmp:
            loop = Path(tmp) / "loopster"
            loop.mkdir()
            (loop / "loopster.log").write_text(
                "[2026-12-08 10:00:00 UTC] --- iteration 4 [demo]: step S004\n"
                "[2026-13-02 10:05:00 UTC] step done: S099 [demo]\n"
                "[2026-12-08 10:04:00 UTC] step done: S004 [demo] — x\n", encoding="utf-8")
            t = S.finish_times(str(loop), "demo")
        self.assertEqual(t, {"S004": ep("2026-12-08 10:04")})


class DashboardFinishedTests(unittest.TestCase):
    def test_finished_lines_newest_first(self):
        saved = (D.USE_COLOR, D.STEP_PAINT, D.TZ_SPEC)
        try:
            D.USE_COLOR, D.STEP_PAINT, D.TZ_SPEC = False, None, "UTC"
            with mock.patch.dict(os.environ, {"LOOPSTER_CLOCK": "24"}):
                st = {"done_steps": [
                    {"id": "S001", "name": "First", "finished": ep("2025-01-02 09:10"), "outcome": "done"},
                    {"id": "S002", "name": "Second", "finished": None, "outcome": "deferred"},
                    {"id": "S003", "name": "Third", "finished": ep("2026-12-08 14:32"), "outcome": "done"}]}
                out = D.finished_lines(st, NOW, lambda s: "%-12s" % s)
        finally:
            D.USE_COLOR, D.STEP_PAINT, D.TZ_SPEC = saved
        self.assertEqual(out[0], "   Finished S003 · Third  14:32 [done]")
        self.assertEqual(out[1], "            S002 · Second [halt]")
        self.assertEqual(out[2], "            S001 · First  2025-01-02 09:10 [done]")

    def test_token_lines_show_usage_block(self):
        out = D.token_lines({}, [], [], plan_record(), NOW, lambda s: s)
        text = "\n".join(out)
        self.assertIn("14 Plan usage limits", text)
        self.assertIn("Current session · Resets in 2 hr 14 min", text)
        self.assertNotIn("Left this week", text)
        none = "\n".join(D.token_lines({}, [], [], None, NOW, lambda s: s))
        self.assertIn("Plan usage is not available", none)

    def test_token_lines_fit_the_room(self):
        # S006: the live screen never scrolls, so every usage row fits one screen row (ROOM columns after the label):
        # the bar goes first, the percentage stays; the not-available hint wraps without splitting the command
        saved = D.USE_COLOR
        D.USE_COLOR = False
        try:
            for plan in (plan_record(), None):
                out = [ln for ln in D.token_lines({}, [], [], plan, NOW, lambda s: "", room=70)
                       if ln and not ln.startswith("TOKENS")]   # the section heading is not a labelled row
                self.assertTrue(all(len(ln) <= 70 for ln in out), [ln for ln in out if len(ln) > 70])
            text = "\n".join(D.token_lines({}, [], [], plan_record(), NOW, lambda s: "", room=70))
            self.assertIn("37% used", text)
            self.assertIn("25% used", text)
            none = "\n".join(D.token_lines({}, [], [], None, NOW, lambda s: "", room=70))
            self.assertIn('"python3 ~/.claude/loopster/statusline.py"', none.replace("\n", " "))
            self.assertIn("first reply).", none)
        finally:
            D.USE_COLOR = saved


if __name__ == "__main__":
    unittest.main()
