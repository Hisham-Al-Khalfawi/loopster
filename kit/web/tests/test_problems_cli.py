"""CLI views of the problems model (FEATURES § 14.7; S015): the Problems section of `status.py --steps` and of the
table (first, nothing when there is no problem), step labels in the remaining list, `skip ahead` on the current row,
blocked time, `Next:` on the first ready step, `--json` problems; `deps.py view` (`loop-kit deps`) text, step trees
and JSON; `loop-kit problems|deps`; the dashboard's problems line and labels; the start.sh lean-worker status."""
import io
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(KIT / "engine"))
import problems as pr  # noqa: E402
import deps  # noqa: E402
import test_problems as tp  # noqa: E402

PY = [sys.executable, "-B"]


def run(argv, cwd=None):
    r = subprocess.run(PY + argv, capture_output=True, text=True, cwd=cwd, timeout=60)
    return r.returncode, r.stdout, r.stderr


class Fixture(tp.Base):
    """S002 blocked (parked 2 files) holds up S003; S004 runs as a skip-ahead attempt."""

    def blocked_fixture(self):
        self.blocked_json([tp.block_row("S002", since=tp.NOW - 25 * 60, next_check=tp.NOW + 300)])
        self.write(".state/current", f"program={tp.PROG}\nstep=S004\nskip_ahead=1\nblocked=S002\n")
        self.write("models.conf", 'LOOPSTER_TZ="UTC"\n')
        self.write("loopster.log", "\n".join(self.log_lines) + "\n")

    def status(self, *args):
        return run([str(KIT / "status.py"), "--loop", str(self.loop)] + list(args))


class Section(Fixture):
    def test_section_lines_format(self):
        self.blocked_fixture()
        d = pr.build(str(self.loop), now=tp.NOW, env=self.env)
        lines = pr.section_lines(d, "UTC", tp.NOW)
        self.assertEqual(lines[0], "Problems (1)")
        self.assertEqual(lines[1], " !! S002 blocked 25 min · probe `pg_isready -h localhost` exited 2")
        self.assertIn("Loopster runs the steps that do not depend on it (now: S004)", lines[2])
        self.assertIn("held up: S003", lines[2])
        self.assertIn("next check", lines[2])
        self.assertEqual(lines[3], "    owner: loopster controls request retry-now --step S002 | resolve --step S002"
                                   " | defer --step S002")
        coloured = pr.section_lines(d, "UTC", tp.NOW, colour=True)
        self.assertTrue(coloured[1].startswith("\033[31m"))

    def test_info_only_prints_nothing(self):
        self.log(60, "step S003 not finished on sonnet-high; next attempt escalates to opus-high")
        d = self.build()
        self.assertTrue(d["problems"])
        self.assertEqual(pr.section_lines(d), [])
        self.assertIsNone(pr.headline(d))

    def test_more_than_five(self):
        d = {"problems": [{"kind": "deferred", "severity": "amber", "label": "Deferred", "step": f"S00{i}",
                           "since": None, "reason": "r", "now": "n", "next_check": None, "held_up": [],
                           "actions": ["undefer", "note"]} for i in range(1, 8)]}
        lines = pr.section_lines(d, "", 0)
        self.assertEqual(lines[0], "Problems (7)")
        self.assertEqual(lines[-1], " … and 2 more: loopster problems")

    def test_labels_and_headline(self):
        self.blocked_fixture()
        d = pr.build(str(self.loop), now=tp.NOW, env=self.env)
        self.assertEqual(pr.step_labels(d), {"S002": ["blocked", "parked"], "S003": ["held up by S002"]})
        self.assertEqual(pr.step_labels(d, short=True)["S003"], ["held up"])
        sev, text = pr.headline(d, "UTC")
        self.assertEqual(sev, "red")
        self.assertTrue(text.startswith("Problems: 1 — S002 blocked (probe `pg_isready"), text)


class Status(Fixture):
    def test_steps_view_problems_first_and_labels(self):
        self.blocked_fixture()
        rc, out, err = self.status("--steps")
        self.assertEqual(rc, 0, err)
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("**Steps · "), lines[0])
        self.assertEqual(lines[2], "Problems (1)")
        self.assertIn("  - S002 [blocked, parked] — ", out)
        self.assertIn("  - S003 [held up by S002] — ", out)
        self.assertLess(out.index("Problems (1)"), out.index("**Finished:**"))

    def test_table_and_json(self):
        self.blocked_fixture()
        rc, out, err = self.status()
        self.assertEqual(rc, 0, err)
        self.assertEqual(out.splitlines()[2], "Problems (1)")
        rc, out, err = self.status("--json")
        d = json.loads(out)
        self.assertEqual([p["id"] for p in d["problems"]], ["blocked:S002"])
        self.assertNotIn("detail", d["problems"][0])
        # S004 runs: the first ready step after it is S005? no: S005 waits for S004; the next is S001's successors
        self.assertNotIn(d["next_steps"][0]["id"], ("S002", "S003"))

    def test_no_problem_no_section(self):
        self.write("loopster.log", "\n".join(self.log_lines) + "\n")
        rc, out, _ = self.status("--steps")
        self.assertNotIn("Problems", out)
        self.assertNotIn("[", out.split("**Remaining:**")[1].replace(" [todo]\n", "\n"))  # no labels; § 6l state marks only
        rc, out, _ = self.status("--json")
        self.assertEqual(json.loads(out)["problems"], [])
        rc, out, _ = self.status()
        self.assertNotIn("Problems", out)
        self.assertNotIn("Blocked time", out)


    def test_blocked_time(self):
        self.write("loopster.log", "\n".join(self.log_lines) + "\n")
        self.write("metrics.jsonl", json.dumps({"program": tp.PROG, "step": "S001", "outcome": "done",
                                                "rung": "sonnet-high", "started": tp.NOW - 4000, "ended": tp.NOW - 2740,
                                                "secs": 1260, "returned": True, "blocked_secs": 1500}) + "\n")
        rc, out, err = self.status("--all-steps")
        self.assertEqual(rc, 0, err)
        self.assertIn("(+25m blocked)", out)
        self.assertRegex(out, r"\| Blocked time \| 25m")
        self.assertEqual(json.loads(self.status("--json")[1])["blocked_secs"], 1500)


class DepsView(Fixture):
    def test_text(self):
        self.blocked_fixture()
        rc, out, err = run([str(KIT / "engine" / "deps.py"), "view", "--loop-dir", str(self.loop)])
        self.assertEqual(rc, 0, err)
        lines = out.splitlines()
        self.assertEqual(lines[0], f"{tp.PROG} — 5 steps: 1 done, 1 running, 1 parked, 1 held up, 1 waiting")
        self.assertIn("  S002  parked      after S001 · parked 2 files · holds up 1", lines)
        self.assertIn("  S003  waiting     after S001, S002 · held up by S002", lines)
        self.assertIn("  S004  running     after S001 (skip ahead)", lines)

    def test_step_tree_and_json(self):
        self.blocked_fixture()
        rc, out, err = run([str(KIT / "engine" / "deps.py"), "view", "--loop-dir", str(self.loop), "--step", "S003"])
        self.assertEqual(rc, 0, err)
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("S003  waiting — third step"), lines[0])
        self.assertEqual(lines[1], "Depends on")
        self.assertEqual(lines[2], "  S001  done")
        self.assertTrue(lines[3].startswith("  S002  parked  (probe `pg_isready"), lines[3])
        self.assertIn("parked 2 files)", lines[3])
        self.assertIn("Holds up (0 in all)", lines)
        rc, out, _ = run([str(KIT / "engine" / "deps.py"), "view", "--loop-dir", str(self.loop), "--step", "S002",
                          "--json"])
        d = json.loads(out)
        self.assertEqual((d["step"], d["depends_on"], d["holds_up"]), ("S002", ["S001"], ["S003"]))
        self.assertEqual({s["id"]: s["display_state"] for s in d["steps"]}["S002"], "parked")

    def test_unknown_step_and_program(self):
        self.write("loopster.log", "\n".join(self.log_lines) + "\n")
        rc, _, err = run([str(KIT / "engine" / "deps.py"), "view", "--loop-dir", str(self.loop), "--step", "S099"])
        self.assertEqual(rc, 2, err)
        rc, _, err = run([str(KIT / "engine" / "deps.py"), "view", "--loop-dir", str(self.loop), "--program", "nope"])
        self.assertEqual(rc, 2, err)

    def test_queued_and_archived(self):
        self.write("loopster.log", "\n".join(self.log_lines) + "\n")
        self.write("queue/01-next-one.md", tp.tasks().replace(tp.PROG, "next-one"))
        self.write("archive/2026-12-01-old-one/TASKS.md", tp.tasks().replace(tp.PROG, "old-one"))
        g, states, _, facts = deps.view_model(str(self.loop), "next-one")
        self.assertEqual(facts["origin"], "queued")
        self.assertEqual(states["S002"], "ready")
        g, states, _, facts = deps.view_model(str(self.loop), "old-one")
        self.assertEqual(set(states.values()), {"done"})


class LoopKit(Fixture):
    def test_problems_and_deps_subcommands(self):
        self.blocked_fixture()
        (self.loop / "engine").symlink_to(KIT / "engine")
        lk = str(KIT / "engine" / "cli.py")
        rc, out, err = run([lk, "--kit", str(KIT), "problems", "--repo", str(self.repo)])
        self.assertEqual(rc, 0, err)
        self.assertIn("Blocked · S002", out)
        rc, out, err = run([lk, "--kit", str(KIT), "problems", "--repo", str(self.repo), "--json"])
        self.assertEqual(json.loads(out)["problems"][0]["id"], "blocked:S002")
        rc, out, err = run([lk, "--kit", str(KIT), "deps", "--repo", str(self.repo), "--step", "S002"])
        self.assertEqual(rc, 0, err)
        self.assertTrue(out.startswith("S002  parked — second step"), out)

    def test_older_kit_message(self):
        self.write("loopster.log", "\n")
        lk = str(KIT / "engine" / "cli.py")
        rc, _, err = run([lk, "--kit", str(KIT), "problems", "--repo", str(self.repo)])
        self.assertEqual(rc, 1)
        self.assertIn("this project's Loopster has no problems view (kit older than 4.2)", err)
        rc, _, err = run([lk, "--kit", str(KIT), "deps", "--repo", str(self.repo)])
        self.assertIn("kit older than 4.2", err)


class Dashboard(Fixture):
    def test_once_shows_problems_line_and_labels(self):
        self.blocked_fixture()
        for name in ("status.py", "metrics.py", "os_compat.py", "lib.sh", "engine"):
            if (KIT / name).exists():
                (self.loop / name).symlink_to(KIT / name)
        r = subprocess.run(PY + [str(KIT / "dashboard.py"), "--repo", str(self.repo), "--once"],
                           capture_output=True, text=True, timeout=60, env=dict(os.environ, LOOPSTER_TZ="UTC"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Problems: 1 — S002 blocked", r.stdout)
        self.assertIn("[blocked, parked]", r.stdout)
        self.assertIn("[held up]", r.stdout)
        self.assertIn("e problems", r.stdout)

    def test_skip_ahead_running_line_and_problems_view(self):
        sys.path.insert(0, str(KIT))
        import dashboard as dash
        data = dash.Data(str(self.repo), None)
        cur = {"id": "S004", "name": "fourth", "rung": "sonnet-high", "attempt": "1", "started": tp.NOW - 60,
               "est_secs": 300, "skip_ahead": ["S002"]}
        data.status = {"program": tp.PROG, "current": cur, "runner_active": True, "remaining_list": [],
                       "problems": [{"severity": "red", "step": "S002", "label": "Blocked", "reason": "probe exited 2",
                                     "kind": "blocked", "next_check": None}]}
        data.read_at = tp.NOW
        data.problems_text = "Problems (1: 1 red, 0 amber, 0 info)\n !! Blocked · S002\n"
        text = "\n".join(dash.render(data, tp.NOW, 120))
        self.assertIn("skip ahead (S002 blocked)", text)
        self.assertIn("Problems: 1 — S002 blocked (probe exited 2)", text)
        text = "\n".join(dash.render(data, tp.NOW, 120, 40, view="problems"))
        self.assertIn(" !! Blocked · S002", text)


class StatusCurrent(unittest.TestCase):
    def test_skip_ahead_and_blocked_time(self):
        sys.path.insert(0, str(KIT))
        import status
        out = []
        c = {"id": "S004", "topic": "T1", "name": "fourth", "rung": "sonnet-high", "base_rung": "sonnet-high",
             "attempt": "1", "resumed": False, "started": None, "elapsed": 60, "est_secs": 300, "est_tokens": 1,
             "tokens_so_far": None, "pct_expected_tokens": None, "rungs_tried": [], "models_so_far": [],
             "projected_secs": None, "projected_tokens": None, "projected_rest_secs": None, "projected_end": None,
             "prior_secs": None, "skip_ahead": ["S002"]}
        status.render_current(out, {"current": c, "running": [c]})
        self.assertIn("skip ahead (S002 blocked)", "\n".join(out))
        self.assertEqual(status.ftime_blocked(21 * 60, 25 * 60), "21m (+25m blocked)")


if __name__ == "__main__":
    unittest.main()
