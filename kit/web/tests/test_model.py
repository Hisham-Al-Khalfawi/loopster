"""Tree model tests (S003): build -> programs -> phases -> steps on a temp loop fixture."""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import model  # noqa: E402

HEAD = """<!-- program: {slug} -->
# Loop tasks — {slug}

## Context loading

- read things

## Step format

`- [ ] **S000** example`

"""


def tasks(slug, body):
    return HEAD.format(slug=slug) + body


ALPHA = tasks("x-alpha", """## T1 — First

Context: alpha context.

- [x] **S001** {rung:sonnet-medium est:10m tok:1M} Alpha one: do it. Verify: ok.
- [x] **S002** {rung:opus-high est:5m tok:2M} Alpha two. Verify: ok.
""")

BETA = tasks("x-beta", """## T1 — Build

Context: beta context.

- [x] **S001** {rung:haiku-low est:4m tok:500k} Beta one. Verify: ok.
- [ ] **S002** {rung:opus-medium est:12m tok:2.4M} Beta two: running. Verify: ok.

## T2 — Review

- [~] **S003** {rung:opus-high est:14m tok:2.6M} Beta deferred. Verify: ok.
- [ ] **S004** Beta untagged. Verify: ok.
""")

GAMMA = tasks("x-gamma", """## T1 — Later

- [ ] **S001** {rung:sonnet-high est:8m tok:1M} Gamma one. Verify: ok.
""")

DELTA = tasks("y-delta", """## T1 — Last

- [ ] **S001** {rung:sonnet-high est:8m tok:1M} Delta one. Verify: ok.
- [ ] **S002** {rung:sonnet-high est:8m tok:1M} Delta two. Verify: ok.
""")


def rec(program, step, outcome, secs, tokens, rung, cost=1.0, started=1000, attempt=1, est_secs=None):
    r = {"program": program, "step": step, "outcome": outcome, "secs": secs, "tokens_total": tokens,
         "rung": rung, "base_rung": rung, "cost_usd": cost, "started": started, "ended": started + secs,
         "attempt": attempt, "base_context": 30000}
    if est_secs:
        r["est_secs"], r["est_tokens"], r["est_source"] = est_secs, 1000000, "tag"
    return r


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


class TreeModelTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="loop-web-model-")
        lp = self.loop = os.path.join(self.tmp, "loopster")
        arch = os.path.join(lp, "archive", "20261101-1000-x-alpha")
        write(os.path.join(arch, "TASKS.md"), ALPHA)
        write(os.path.join(arch, "metrics.jsonl"), "\n".join(json.dumps(r) for r in [
            rec("x-alpha", "S001", "no_progress", 300, 100, "sonnet-medium", started=100),
            rec("x-alpha", "S001", "done", 400, 200, "sonnet-high", started=500, attempt=2),
            rec("x-alpha", "S002", "done", 250, 300, "opus-high", started=1000),
        ]) + "\n")
        write(os.path.join(lp, "TASKS.md"), BETA)
        write(os.path.join(lp, "metrics.jsonl"), "\n".join(json.dumps(r) for r in [
            rec("x-beta", "S001", "done", 120, 50, "haiku-low", cost=0.5, started=2000),
            rec("x-beta", "S002", "handoff", 600, 70, "opus-medium", started=2200),
        ]) + "\n")
        write(os.path.join(lp, "queue", "20261102120000-y-delta.md"), DELTA)
        write(os.path.join(lp, "queue", "20261102110000-x-gamma.md"), GAMMA)
        write(os.path.join(lp, ".state", "current"),
              "program=x-beta\nstep=S002\nrung=opus-high\nattempt=2\nstarted=3000\n")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def tree(self, active=True):
        return model.build_tree(self.loop, runner_active=active, now=4000)

    def test_programs_in_run_order_with_unique_keys(self):
        t = self.tree()
        progs = t["programs"]
        self.assertEqual([p["key"] for p in progs],
                         ["a:20261101-1000-x-alpha", "active:x-beta", "q:20261102110000-x-gamma",
                          "q:20261102120000-y-delta"])
        self.assertEqual([p["state"] for p in progs], ["done", "active", "queued", "queued"])
        self.assertEqual([p["slug"] for p in progs], ["x-alpha", "x-beta", "x-gamma", "y-delta"])
        self.assertEqual(t["prefix"], "x-")
        self.assertEqual(model.count_build(t), {"programs_total": 4, "steps_total": 9})
        self.assertEqual(model.count_build(t, "x-"), {"programs_total": 4, "steps_total": 9})
        self.assertEqual(model.count_build(t, "z-"), {"programs_total": 3, "steps_total": 7})

    def test_phases_exclude_header_sections_and_keep_context(self):
        beta = self.tree()["programs"][1]
        self.assertEqual([(ph["key"], ph["name"]) for ph in beta["phases"]],
                         [("active:x-beta#0", "T1 — Build"), ("active:x-beta#1", "T2 — Review")])
        self.assertEqual(beta["phases"][0]["context"], "beta context.")
        self.assertIsNone(beta["phases"][1]["context"])
        self.assertEqual([s["id"] for s in beta["phases"][1]["steps"]], ["S003", "S004"])

    def test_metrics_joined_per_program(self):
        progs = self.tree()["programs"]
        a1 = progs[0]["phases"][0]["steps"][0]
        b1 = progs[1]["phases"][0]["steps"][0]
        g1 = progs[2]["phases"][0]["steps"][0]
        self.assertEqual(a1["key"], "a:20261101-1000-x-alpha/S001")
        self.assertEqual(b1["key"], "active:x-beta/S001")
        self.assertEqual((a1["attempts"], a1["secs"], a1["tokens"], a1["cost"]), (2, 700, 300, 2.0))
        self.assertEqual(a1["rungs_tried"], ["sonnet-medium", "sonnet-high"])
        self.assertEqual(a1["final_rung"], "sonnet-high")
        self.assertEqual(a1["outcome"], "done")
        self.assertEqual(a1["base_context_median"], 30000)
        self.assertEqual((a1["started"], a1["ended"]), (100, 900))
        self.assertEqual((b1["attempts"], b1["secs"], b1["tokens"], b1["cost"]), (1, 120, 50, 0.5))
        self.assertEqual(b1["tag"], {"rung": "haiku-low", "est": 240, "tok": 500000})
        self.assertEqual((g1["attempts"], g1["secs"], g1["tokens"]), (0, None, None))
        self.assertEqual(g1["state"], "pending")

    def test_step_states(self):
        beta = self.tree()["programs"][1]
        steps = [s for ph in beta["phases"] for s in ph["steps"]]
        self.assertEqual([s["state"] for s in steps], ["done", "running", "deferred", "pending"])
        self.assertEqual(steps[1]["outcome"], "handoff")
        self.assertEqual(steps[1]["rungs_tried"], ["opus-medium", "opus-high"])
        self.assertEqual(steps[3]["tag"], {"rung": None, "est": None, "tok": None})
        self.assertEqual(steps[0]["name"], "Beta one")
        # no runner: the leftover .state/current is not a running step
        beta = self.tree(active=False)["programs"][1]
        self.assertEqual(beta["phases"][0]["steps"][1]["state"], "pending")

    def test_figures_per_program(self):
        progs = self.tree()["programs"]
        f = progs[0]["figures"]
        self.assertEqual((f["steps_total"], f["steps_done"], f["steps_left"]), (2, 2, 0))
        self.assertEqual((f["actual_secs"], f["actual_tokens"]), (950, 600))
        self.assertAlmostEqual(f["pace"], (600 + 300) / 950)
        f = progs[1]["figures"]
        self.assertEqual((f["steps_total"], f["steps_done"], f["steps_deferred"], f["steps_left"]), (4, 1, 1, 2))
        self.assertEqual(progs[0]["title"], "X alpha")

    def test_no_files_written(self):
        before = sorted(os.path.join(d, f) for d, _, fs in os.walk(self.tmp) for f in fs)
        self.tree()
        after = sorted(os.path.join(d, f) for d, _, fs in os.walk(self.tmp) for f in fs)
        self.assertEqual(before, after)



class ParallelLogLineTest(unittest.TestCase):
    """A parallel attempt's lines end with ` · worker=w<n>` (FEATURES § 5.7): same event, worker read apart (S003)."""

    def test_step_done_with_worker(self):
        ev = model.parse_log_line("[2026-12-05 10:00:00 UTC] step done: S002 [par] — 2/3 steps (67%), 4s; next: S003 · worker=w2")
        self.assertEqual((ev["type"], ev["step"], ev["program"], ev.get("worker")), ("step_done", "S002", "par", "w2"))

    def test_safety_cap_line_with_worker(self):
        ev = model.parse_log_line("[2026-12-05 10:00:00 UTC] iteration 3 hit the 6s limit (safety cap; session killed) after 6s. · worker=w1")
        self.assertEqual((ev["type"], ev.get("worker")), ("iteration_end", "w1"))

    def test_serial_line_has_no_worker_key(self):
        ev = model.parse_log_line("[2026-12-05 10:00:00 UTC] step done: S003 [par] — 3/3 steps (100%), 4s; next: ")
        self.assertEqual(ev["type"], "step_done")
        self.assertNotIn("worker", ev)


if __name__ == "__main__":
    unittest.main()


def _log_at(epoch, text):
    import time as _t
    return "[%s UTC] %s\n" % (_t.strftime("%Y-%m-%d %H:%M:%S", _t.gmtime(epoch)), text)


class StepTimesTest(unittest.TestCase):
    """OWNER-UX § 2 (4.5 S003): finished = the last `step done:` (or gate answered / default taken) line;
    started = the first attempt of the current run (after an unblock or an earlier `step done:`, i.e. an undo)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="loop-web-times-")
        lp = self.loop = os.path.join(self.tmp, "loopster")
        arch = os.path.join(lp, "archive", "20261101-1000-x-alpha")
        write(os.path.join(arch, "TASKS.md"), ALPHA)
        write(os.path.join(arch, "metrics.jsonl"), "\n".join(json.dumps(r) for r in [
            rec("x-alpha", "S001", "no_progress", 300, 100, "sonnet-medium", started=100),
            rec("x-alpha", "S001", "done", 400, 200, "sonnet-high", started=500, attempt=2),
            rec("x-alpha", "S002", "done", 250, 300, "opus-high", started=1000),   # no step done line: no time
        ]) + "\n")
        write(os.path.join(lp, "TASKS.md"), BETA)
        write(os.path.join(lp, "metrics.jsonl"), "\n".join(json.dumps(r) for r in [
            rec("x-beta", "S001", "done", 100, 50, "haiku-low", started=2000),         # first run, then undone
            rec("x-beta", "S001", "done", 120, 50, "haiku-low", started=2600),         # the current run
            rec("x-beta", "S002", "handoff", 100, 70, "opus-medium", started=2200),    # before the unblock
            rec("x-beta", "S002", "handoff", 100, 70, "opus-medium", started=2900),
        ]) + "\n")
        write(os.path.join(lp, "loopster.log"), "".join([
            _log_at(50, "active program: x-alpha"),
            _log_at(900, "step done: S001 [x-alpha] — 1/2 (50%), 400s; next: S002"),
            _log_at(1990, "started program x-beta"),
            _log_at(2100, "step done: S001 [x-beta] — 1/4 (25%), 100s; next: S002"),
            _log_at(2500, "unblocked: S002 — probe passed; runs next"),
            _log_at(2720, "step done: S001 [x-beta] — 1/4 (25%), 120s; next: S002"),
            _log_at(2800, "gate answered: S003 — Q1=SQLite (by web)"),
        ]))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_step_times_from_the_log(self):
        t = model.step_times(self.loop)
        self.assertEqual(t[("x-alpha", "S001")]["finished"], 900)
        self.assertEqual(t[("x-beta", "S001")]["finished"], 2720)
        self.assertEqual(t[("x-beta", "S001")]["done"], [2100, 2720])  # the earlier one: then undone
        self.assertEqual(t[("x-beta", "S002")]["unblocked"], 2500)
        self.assertEqual(t[("x-beta", "S003")]["finished"], 2800)  # gate line, program carried over

    def test_tree_rows_carry_started_and_finished(self):
        progs = model.build_tree(self.loop, runner_active=False, now=4000)["programs"]
        a = {s["id"]: s for ph in progs[0]["phases"] for s in ph["steps"]}
        b = {s["id"]: s for ph in progs[1]["phases"] for s in ph["steps"]}
        self.assertEqual((a["S001"]["started"], a["S001"]["finished"]), (100, 900))
        self.assertIsNone(a["S002"]["finished"])             # never a guess
        self.assertEqual((b["S001"]["started"], b["S001"]["finished"]), (2600, 2720))
        self.assertEqual(b["S002"]["started"], 2900)
        self.assertIsNone(b["S002"]["finished"])             # not done: no finish time
        self.assertIsNone(b["S004"]["started"])

    def test_wire_rows_carry_started_and_finished(self):
        import server as web_server
        self.assertIn("started", web_server.STEP_FIELDS)
        self.assertIn("finished", web_server.STEP_FIELDS)
        self.assertEqual(web_server.STEP_FIELDS[-1], "rw_pending")
