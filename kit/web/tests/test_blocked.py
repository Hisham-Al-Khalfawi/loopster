"""Blocked state engine kit/engine/blocked.py (FEATURES §§ 14.2, 14.5; S007): loopster/.state/blocked.json, the block
clock (tick: counting / blocked / paused, the same-fault rule, persistence), reset, mark / clear / checked, the
re-check back-off, due and check-due, held-up refresh from deps.py, a file of another program or a broken file moved
aside, and the CLI the runners call."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT / "engine"))
import blocked as bl  # noqa: E402

PROG = "loop-kit-demo"
TASKS = f"""<!-- program: {PROG} -->
# Tasks

## T1 — one

- [x] **S001** {{rung:sonnet-high est:5m tok:1M}} first. Verify: true
- [ ] **S002** {{rung:sonnet-high est:5m tok:1M after:S001}} second. Verify: true
- [ ] **S003** {{rung:sonnet-high est:5m tok:1M after:S002}} third. Verify: true
- [ ] **S004** {{rung:sonnet-high est:5m tok:1M par}} fourth. Verify: true
"""


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="blocked."))
        self.path = self.tmp / "blocked.json"

    def load(self, program=PROG):
        st, msg = bl.load(self.path, program, now=1000)
        return st, msg

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = bl.main(list(args) + ["--state", str(self.path)])
        return rc, out.getvalue(), err.getvalue()


class Clock(Base):
    def test_new_state_shape(self):
        st, msg = self.load()
        self.assertEqual(msg, "")
        self.assertEqual(st, {"version": 1, "program": PROG, "clocks": {}, "blocked": [], "history": {}})

    def test_counts_until_limit(self):
        st, _ = self.load()
        r = bl.tick(st, "S002", "probe", "probe:pg_isready", 120, 300, reason="probe exited 2", now=100)
        self.assertEqual(r["result"], "counting")
        self.assertEqual(r["waited"], 120)
        r = bl.tick(st, "S002", "probe", "probe:pg_isready", 120, 300, now=220)
        self.assertEqual(r["result"], "counting")
        r = bl.tick(st, "S002", "probe", "probe:pg_isready", 60, 300, now=280)
        self.assertEqual(r["result"], "blocked")
        c = st["clocks"]["S002"]
        self.assertEqual((c["started"], c["waited"], c["updated"], c["kind"]), (100, 300, 280, "probe"))
        self.assertEqual(c["reason"], "probe exited 2")            # kept when a later tick gives none

    def test_off_and_zero_secs(self):
        st, _ = self.load()
        self.assertEqual(bl.tick(st, "S002", "worker", "", 30, 0, now=1)["result"], "paused")
        self.assertEqual(st["clocks"], {})
        self.assertEqual(bl.tick(st, "S002", "worker", "", 0, 300, now=1)["result"], "counting")

    def test_already_blocked_step(self):
        st, _ = self.load()
        bl.mark(st, "S002", "probe", "probe:x", "r", now=10)
        self.assertEqual(bl.tick(st, "S002", "probe", "probe:x", 5, 300, now=20)["result"], "blocked")
        self.assertNotIn("S002", st["clocks"])

    def test_same_fault_pauses(self):
        st, _ = self.load()
        bl.mark(st, "S002", "probe", "probe:pg_isready", "r", now=10)
        r = bl.tick(st, "S004", "probe", "probe:pg_isready", 30, 300, now=20)
        self.assertEqual((r["result"], r["same_fault"]), ("paused", "S002"))
        self.assertNotIn("S004", st["clocks"])
        # another probe is another fault
        self.assertEqual(bl.tick(st, "S004", "probe", "probe:other", 30, 300, now=20)["result"], "counting")

    def test_every_sandbox_fault_is_the_same(self):
        st, _ = self.load()
        bl.mark(st, "S002", "sandbox", "sandbox:bwrap missing", "r", now=10)
        self.assertEqual(bl.tick(st, "S004", "sandbox", "sandbox:other", 30, 300, now=20)["same_fault"], "S002")

    def test_empty_fault_and_owner_never_same(self):
        st, _ = self.load()
        bl.mark(st, "S002", "worker", "", "r", now=10)
        bl.mark(st, "S003", "owner", "owner", "owner text", now=10, by="cli")
        self.assertEqual(bl.tick(st, "S004", "worker", "", 30, 300, now=20)["result"], "counting")
        self.assertEqual(bl.tick(st, "S004", "owner", "owner", 30, 300, now=20)["result"], "counting")

    def test_owner_action_never_same(self):
        # 4.7 S005: an owner-action block is set aside at once, never through a clock: it pauses no other clock
        st, _ = self.load()
        bl.mark(st, "S002", "owner_action", "owner_action:S002", "owner:install bwrap", probe="command -v bwrap", now=10)
        self.assertEqual(bl.tick(st, "S004", "owner_action", "owner_action:S002", 30, 300, now=20)["result"], "counting")
        self.assertEqual(bl.entry(st, "S002")["probe"], "command -v bwrap")

    def test_reset(self):
        st, _ = self.load()
        bl.tick(st, "S002", "worker", "", 30, 300, now=1)
        bl.tick(st, "S004", "worker", "", 30, 300, now=1)
        self.assertTrue(bl.reset(st, "S002"))
        self.assertEqual(list(st["clocks"]), ["S004"])
        self.assertFalse(bl.reset(st, "S002"))
        bl.reset(st, None)
        self.assertEqual(st["clocks"], {})

    def test_reason_one_line_200_chars(self):
        st, _ = self.load()
        bl.tick(st, "S002", "worker", "", 1, 300, reason="a\nb" + "x" * 500, now=1)
        r = st["clocks"]["S002"]["reason"]
        self.assertEqual(len(r), 200)
        self.assertTrue(r.startswith("a b"))


class MarkClear(Base):
    def test_mark_moves_clock_into_entry(self):
        st, _ = self.load()
        bl.tick(st, "S002", "probe", "probe:pg", 300, 300, reason="probe exited 2", now=400)
        e, first = bl.mark(st, "S002", "probe", "probe:pg", "probe exited 2", probe="pg", now=410,
                           parked={"ref": "loopster/parked/S002", "sha": "a" * 40, "base": "b" * 40, "files": ["k.py"]},
                           held_up=["S003"])
        self.assertTrue(first)
        self.assertNotIn("S002", st["clocks"])
        self.assertEqual((e["since"], e["clock_started"], e["waited"]), (410, 400, 300))
        self.assertEqual((e["scope"], e["probe"], e["by"], e["checks"], e["last_check"]), ("step", "pg", "runner", 0, 0))
        self.assertEqual(e["next_check"], 470)
        self.assertEqual(e["held_up"], ["S003"])
        self.assertEqual(e["parked"]["files"], ["k.py"])
        self.assertEqual(st["history"]["S002"], {"blocks": 1, "last_unblocked": 0})
        self.assertEqual(bl.ids(st), ["S002"])

    def test_mark_again_replaces_and_counts(self):
        st, _ = self.load()
        bl.mark(st, "S002", "worker", "", "r", now=1)
        e, first = bl.mark(st, "S002", "worker", "", "r2", now=2)
        self.assertFalse(first)
        self.assertEqual(len(st["blocked"]), 1)
        self.assertEqual(st["history"]["S002"]["blocks"], 2)
        self.assertIsNone(e["parked"])

    def test_clear(self):
        st, _ = self.load()
        bl.mark(st, "S002", "worker", "", "r", now=1)
        bl.mark(st, "S004", "worker", "", "r", now=1)
        bl.tick(st, "S003", "worker", "", 1, 300, now=1)
        self.assertEqual(bl.clear(st, ["S002"], now=50), ["S002"])
        self.assertEqual(bl.ids(st), ["S004"])
        self.assertEqual(st["history"]["S002"]["last_unblocked"], 50)
        self.assertEqual(bl.clear(st, ["S009"], now=50), [])
        self.assertEqual(bl.clear(st, None, now=60), ["S004"])            # --all
        self.assertEqual(st["blocked"], [])
        self.assertIn("S003", st["clocks"])                               # clearing blocks keeps other clocks

    def test_checked_backoff(self):
        st, _ = self.load()
        bl.mark(st, "S002", "probe", "probe:x", "r", now=0)
        nexts = []
        for t in (100, 200, 300, 400, 500, 600, 700):
            e = bl.checked(st, "S002", "probe exited 2", backoff_max=600, now=t)
            nexts.append(e["next_check"] - t)
        self.assertEqual(nexts, [60, 120, 240, 480, 600, 600, 600])
        self.assertEqual((e["checks"], e["last_check"], e["check_result"]), (7, 700, "probe exited 2"))
        self.assertIsNone(bl.checked(st, "S009", "x", now=1))

    def test_backoff_max_below_a_minute(self):
        # § 14.4 "at most ENV_BACKOFF_MAX", as the 4.1 env_backoff_secs: a cap below 60 s is honoured (S010)
        st, _ = self.load()
        e, _ = bl.mark(st, "S002", "probe", "probe:x", "r", backoff_max=5, now=0)
        self.assertEqual(e["next_check"], 5)
        self.assertEqual([bl.checked(st, "S002", "x", backoff_max=5, now=t)["next_check"] - t for t in (10, 20)], [5, 5])
        e, _ = bl.mark(st, "S003", "probe", "probe:y", "r", now=0)
        self.assertEqual(e["next_check"], 60)                             # default: the first re-check after 1 min
        rc, out, _ = self.run_cli("mark", "--step", "S004", "--kind", "worker", "--reason", "r", "--backoff-max", "1s",
                                  "--now", "100", "--program", PROG)
        self.assertEqual((rc, out), (0, "first\n"))
        rc, out, _ = self.run_cli("due", "--now", "100", "--program", PROG)
        self.assertEqual(out, "S004 101 1\n")

    def test_due_and_check_due(self):
        st, _ = self.load()
        self.assertIsNone(bl.due(st, now=0))
        bl.mark(st, "S004", "worker", "", "r", now=0)       # next 60
        bl.mark(st, "S002", "worker", "", "r", now=30)      # next 90
        self.assertEqual(bl.due(st, now=10), {"step": "S004", "next_check": 60, "in": 50})
        self.assertEqual(bl.check_due(st, now=59), [])
        self.assertEqual(bl.check_due(st, now=100), ["S004", "S002"])
        self.assertEqual(bl.check_due(st, now=100, tasks_text=TASKS), ["S002", "S004"])   # file order

    def test_refresh_held(self):
        st, _ = self.load()
        bl.mark(st, "S002", "worker", "", "r", now=0)
        bl.refresh_held(st, TASKS)
        self.assertEqual(st["blocked"][0]["held_up"], ["S003"])

    def test_refresh_held_drops_closed_steps(self):
        # S013: an entry whose step is ticked or deferred (the owner's defer, a manual tick) holds nothing back
        st, _ = self.load()
        bl.mark(st, "S002", "worker", "", "r", now=0)
        bl.mark(st, "S004", "worker", "", "r", now=0)
        bl.mark(st, "S009", "worker", "", "r", now=0)          # not in the file: kept (never dropped on a guess)
        closed = TASKS.replace("- [ ] **S002**", "- [~] **S002**").replace("- [ ] **S004**", "- [x] **S004**")
        self.assertEqual(bl.drop_closed(st, closed, now=5), ["S002", "S004"])
        self.assertEqual(bl.ids(st), ["S009"])
        self.assertEqual(st["history"]["S002"]["last_unblocked"], 5)
        self.assertEqual(bl.drop_closed(st, "", now=6), [])     # unreadable tasks: nothing dropped

    def test_bad_values(self):
        st, _ = self.load()
        with self.assertRaises(ValueError):
            bl.tick(st, "x2", "worker", "", 1, 300)
        with self.assertRaises(ValueError):
            bl.mark(st, "S002", "Bad Kind", "", "r")


class File(Base):
    def test_save_load_roundtrip(self):
        st, _ = self.load()
        bl.tick(st, "S002", "worker", "", 30, 300, now=1)
        bl.save(self.path, st)
        st2, msg = self.load()
        self.assertEqual((st2, msg), (st, ""))
        self.assertEqual([p.name for p in self.tmp.iterdir()], ["blocked.json"])    # atomic, no temp left

    def test_other_program_moved_aside(self):
        st, _ = self.load("other-prog")
        bl.mark(st, "S002", "worker", "", "r", now=1)
        bl.save(self.path, st)
        st2, msg = self.load()
        self.assertEqual(st2["blocked"], [])
        self.assertEqual(st2["program"], PROG)
        self.assertIn("blocked.json.bad-1000", msg)
        self.assertIn("other-prog", msg)
        self.assertTrue((self.tmp / "blocked.json.bad-1000").exists())
        self.assertFalse(self.path.exists())

    def test_broken_file_moved_aside(self):
        self.path.write_text("{not json", encoding="utf-8")
        st, msg = self.load()
        self.assertEqual(st["blocked"], [])
        self.assertIn("cannot be read", msg)
        self.assertTrue((self.tmp / "blocked.json.bad-1000").exists())

    def test_no_program_given_keeps_file(self):
        st, _ = self.load()
        bl.mark(st, "S002", "worker", "", "r", now=1)
        bl.save(self.path, st)
        st2, msg = bl.load(self.path, "", now=5)
        self.assertEqual((bl.ids(st2), msg), (["S002"], ""))


class Cli(Base):
    def test_tick_mark_list_clear(self):
        args = ["--program", PROG, "--now", "100"]
        rc, out, _ = self.run_cli("tick", "--step", "S002", "--kind", "probe", "--fault", "probe:pg", "--secs", "200",
                                  "--after", "5m", "--reason", "probe exited 2", *args)
        self.assertEqual((rc, out), (0, "counting\n"))
        rc, out, _ = self.run_cli("tick", "--step", "S002", "--kind", "probe", "--fault", "probe:pg", "--secs", "100",
                                  "--after", "300", "--json", *args)
        self.assertEqual(json.loads(out)["result"], "blocked")
        rc, out, _ = self.run_cli("mark", "--step", "S002", "--kind", "probe", "--fault", "probe:pg", "--reason",
                                  "probe exited 2", "--probe", "pg", "--parked-ref", "loopster/parked/S002",
                                  "--parked-sha", "a" * 40, "--parked-base", "b" * 40, "--parked-files", "k.py,d/c.md",
                                  "--held-up", "S003", *args)
        self.assertEqual((rc, out), (0, "first\n"))
        rc, out, _ = self.run_cli("ids", *args)
        self.assertEqual(out, "S002\n")
        rc, out, _ = self.run_cli("list", *args)
        self.assertIn("S002 blocked probe", out)
        rc, out, _ = self.run_cli("list", "--json", *args)
        data = json.loads(out)
        self.assertEqual(data["blocked"][0]["parked"]["files"], ["k.py", "d/c.md"])
        rc, out, _ = self.run_cli("due", *args)
        self.assertEqual(out, "S002 160 60\n")
        rc, out, _ = self.run_cli("check-due", "--now", "200", "--program", PROG)
        self.assertEqual(out, "S002\n")
        rc, out, _ = self.run_cli("checked", "--step", "S002", "--result", "probe exited 2", "--backoff-max", "30m",
                                  "--now", "200", "--program", PROG)
        self.assertEqual((rc, out), (0, "S002 next 260\n"))
        rc, out, _ = self.run_cli("clear", "--step", "S002", *args)
        self.assertEqual((rc, out), (0, "S002\n"))
        rc, out, _ = self.run_cli("ids", *args)
        self.assertEqual(out, "\n")

    def test_tick_off_writes_nothing(self):
        rc, out, _ = self.run_cli("tick", "--step", "S002", "--kind", "worker", "--secs", "15", "--after", "0",
                                  "--program", PROG)
        self.assertEqual((rc, out), (0, "paused\n"))
        self.assertFalse(self.path.exists())

    def test_reset_and_clear_all(self):
        self.run_cli("tick", "--step", "S002", "--kind", "worker", "--secs", "15", "--after", "5m", "--program", PROG)
        rc, out, _ = self.run_cli("reset", "--step", "S002", "--program", PROG)
        self.assertEqual((rc, out), (0, "S002\n"))
        self.run_cli("mark", "--step", "S004", "--kind", "owner", "--reason", "owner says", "--by", "cli",
                     "--program", PROG)
        rc, out, _ = self.run_cli("clear", "--all", "--program", PROG)
        self.assertEqual(out, "S004\n")

    def test_refresh_held_cli(self):
        tasks = self.tmp / "TASKS.md"
        tasks.write_text(TASKS, encoding="utf-8")
        self.run_cli("mark", "--step", "S002", "--kind", "worker", "--reason", "r", "--program", PROG)
        rc, out, _ = self.run_cli("refresh-held", "--tasks", str(tasks), "--program", PROG)
        self.assertEqual((rc, out), (0, "S002 S003\n"))

    def test_refresh_held_cli_drops_closed(self):
        tasks = self.tmp / "TASKS.md"
        tasks.write_text(TASKS.replace("- [ ] **S002**", "- [x] **S002**"), encoding="utf-8")
        self.run_cli("mark", "--step", "S002", "--kind", "probe", "--reason", "r", "--program", PROG)
        rc, out, _ = self.run_cli("refresh-held", "--tasks", str(tasks), "--program", PROG, "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["dropped"], ["S002"])
        rc, out, _ = self.run_cli("ids", "--program", PROG)
        self.assertEqual((rc, out), (0, "\n"))

    def test_program_moved_aside_logged(self):
        self.run_cli("mark", "--step", "S002", "--kind", "worker", "--reason", "r", "--program", "old-prog")
        rc, out, err = self.run_cli("ids", "--program", PROG, "--now", "77")
        self.assertEqual((rc, out), (0, "\n"))
        self.assertIn("blocked.json.bad-77", err)

    def test_usage_errors(self):
        self.assertEqual(self.run_cli("tick", "--step", "S002", "--kind", "worker", "--secs", "1",
                                      "--after", "soon")[0], 2)
        self.assertEqual(self.run_cli("tick", "--step", "nope", "--kind", "worker", "--secs", "1",
                                      "--after", "1")[0], 2)
        self.assertEqual(self.run_cli("frobnicate")[0], 2)
        self.assertEqual(self.run_cli("clear")[0], 2)                      # --step or --all


class Catalogue(unittest.TestCase):
    def test_block_after_setting(self):
        sys.path.insert(0, str(KIT))
        import controls
        e = controls.CATALOGUE["LOOPSTER_BLOCK_AFTER"]
        self.assertEqual((e["group"], e["type"], e["default"], e["since"], e["applies"]),
                         ("Throughput", "duration", "5m", "4.2", "next"))
        self.assertEqual(controls.validate_value("LOOPSTER_BLOCK_AFTER", "0"), "0")
        self.assertEqual(controls.validate_value("LOOPSTER_BLOCK_AFTER", "5s"), "5s")
        self.assertEqual(controls.validate_value("LOOPSTER_BLOCK_AFTER", "24h"), "24h")
        for bad in ("4s", "25h", "soon"):
            with self.assertRaises(controls.ControlError):
                controls.validate_value("LOOPSTER_BLOCK_AFTER", bad)


if __name__ == "__main__":
    unittest.main()
