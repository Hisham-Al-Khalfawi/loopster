"""Logs and commits tests (S004): git log -> programs/steps, PROGRESS entries, owner queue, loopster.log events."""
import calendar
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import model  # noqa: E402


def ts(s):
    return calendar.timegm(time.strptime(s, "%Y-%m-%d %H:%M:%S"))


LOG = """[2026-11-16 22:30:00 UTC] === loop start: repo=/x soft limit=15m, safety cap=60m push disabled while running; model ladder a b
[2026-11-16 22:30:01 UTC] active program: one
[2026-11-16 22:30:02 UTC] --- iteration 1 [one]: step S001 (2 unchecked) ---
----- worker output (iteration 1, exit 0) -----
[2026-11-16 22:31:00 UTC] step done: S999 [fake] — inside worker output, not an event
some worker text
----- end worker output -----
[2026-11-16 22:34:44 UTC] iteration 1 finished in 282s.
[2026-11-16 22:34:45 UTC] step done: S001 [one] — 1/2 steps (50%), 282s; next: S002
[2026-11-16 22:34:46 UTC] trial: S002 shifted sonnet-high -> sonnet-medium
[2026-11-16 22:34:47 UTC] --- iteration 2 [one]: step S002 (1 unchecked) ---
[2026-11-16 22:40:00 UTC] iteration 2: claude exited with status 1 after 313s.
[2026-11-16 22:40:01 UTC] step S002 not finished on sonnet-medium; next attempt escalates to sonnet-high.
[2026-11-16 22:40:02 UTC] Fable usage limit reached at step S002; continuing on opus-high now (Fable skipped for 60 min)
[2026-11-16 22:40:03 UTC] account usage limit reached; waiting 133 min (until 20:31 UTC), then retrying step S002 (wait 1/12).
[2026-11-16 22:40:04 UTC] environment fault (S002: db down); waiting 1 min (until 22:41 UTC)
[2026-11-16 22:40:05 UTC] step S002 stuck (3 failed attempts); inserted S002dx before it
[2026-11-16 22:40:06 UTC] deferred: S002 S003
[2026-11-16 22:40:07 UTC] continue: S002 after 40 turns — fresh session on opus-high
[2026-11-16 22:40:08 UTC] no progress this iteration (no step ticked, no commit): 1 in a row
[2026-11-16 22:40:09 UTC] archived program one -> loopster/archive/20261116-2240-one
[2026-11-16 22:40:10 UTC] started program two (3 steps)
[2026-11-16 22:40:11 UTC] queued program three
[2026-11-16 22:40:12 UTC] stop requested by stop flag: stopping after the finished step; loopster/start.sh clears the flag.
[2026-11-16 22:40:13 UTC] === loop end ===
"""


def git(repo, *args, when=None):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t")
    if when is not None:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = "@%d +0000" % when
    subprocess.run(["git", "-C", repo] + list(args), check=True, env=env, capture_output=True)


def prog(key, slug, state, ids):
    return {"key": key, "slug": slug, "state": state,
            "phases": [{"steps": [{"id": i, "key": "%s/%s" % (key, i)} for i in ids]}]}


class LogEvents(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.path = os.path.join(self.d, "loopster.log")
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(LOG)

    def tearDown(self):
        shutil.rmtree(self.d)

    def test_types(self):
        ev, off = model.read_log(self.path)
        self.assertEqual(off, os.path.getsize(self.path))
        types = [e["type"] for e in ev]
        self.assertEqual(types, [
            "loop_start", "other", "iteration_start", "iteration_end", "step_done", "trial", "iteration_start",
            "iteration_end", "escalation", "fable_fallback", "usage_wait", "env_fault", "stuck", "deferred",
            "continue", "no_progress", "program_archived", "program_started", "program_queued", "stop", "stop"])
        done = ev[4]
        self.assertEqual((done["step"], done["program"], done["t"]), ("S001", "one", ts("2026-11-16 22:34:45")))
        self.assertEqual(done["text"], "step done: S001 [one] — 1/2 steps (50%), 282s; next: S002")
        self.assertNotIn("S999", [e["step"] for e in ev])  # worker output block skipped
        self.assertEqual(ev[8]["step"], "S002")
        self.assertEqual(ev[10]["step"], "S002")
        self.assertEqual(ev[16]["program"], "one")
        self.assertEqual(ev[17]["program"], "two")
        self.assertEqual(ev[19]["program"], "two")  # carried from the last program line

    def test_tail_offsets(self):
        t = model.LogTail(self.path)
        first = t.poll()
        self.assertEqual(len(first), 21)
        self.assertEqual(t.poll(), [])
        with open(self.path, "a", encoding="utf-8") as f:
            f.write("[2026-11-16 23:00:00 UTC] --- iteration 3 [two]: step S001 (3 unchecked) ---\n[2026-11-16 23:0")
        ev = t.poll()
        self.assertEqual([(e["type"], e["program"], e["step"]) for e in ev], [("iteration_start", "two", "S001")])
        with open(self.path, "a", encoding="utf-8") as f:  # the partial line completes
            f.write("5:00 UTC] step done: S001 [two] — 1/3 steps (33%), 300s; next: S002\n")
        self.assertEqual([e["type"] for e in t.poll()], ["step_done"])
        with open(self.path, "w", encoding="utf-8") as f:  # shrunk (rotated) file: offset resets
            f.write("[2026-11-17 00:00:00 UTC] === loop end ===\n")
        self.assertEqual([e["type"] for e in t.poll()], ["stop"])

    def test_last_events(self):
        ev = model.last_events(self.path, 3)
        self.assertEqual([e["type"] for e in ev], ["program_queued", "stop", "stop"])
        ev = model.last_events(self.path, 3, chunk=64)  # small chunks: reads back until it has 3
        self.assertEqual([e["type"] for e in ev], ["program_queued", "stop", "stop"])
        self.assertEqual(len(model.last_events(self.path, 1000)), 21)
        self.assertEqual(model.last_events(os.path.join(self.d, "none.log"), 5), [])


class Progress(unittest.TestCase):
    def test_entries(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "PROGRESS.md")
            with open(p, "w", encoding="utf-8") as f:
                f.write("# Loop progress log\n\n```\n### <step id> — <DONE | INCOMPLETE> — <time>\n- Did: x\n```\n\n---\n\n"
                        "### S001 — INCOMPLETE — 2026-11-30 20:22 UTC\n- Did: half\n\n"
                        "### S001 — DONE — 2026-11-30 20:40 UTC\n- Did: all\n- Defect: important in S000 — bad\n\n"
                        "### S002 — DONE — 2026-11-30 21:00 UTC\n- Did: two\n")
            e = model.progress_entries(p)
            self.assertEqual(sorted(e), ["S001", "S002"])
            self.assertEqual([x["status"] for x in e["S001"]], ["INCOMPLETE", "DONE"])
            self.assertEqual(e["S001"][1]["time"], "2026-11-30 20:40 UTC")
            self.assertEqual(e["S001"][1]["text"], "- Did: all\n- Defect: important in S000 — bad")
            self.assertEqual(model.progress_entries(os.path.join(d, "none.md")), {})
        finally:
            shutil.rmtree(d)


class OwnerQueue(unittest.TestCase):
    def test_lines(self):
        d = tempfile.mkdtemp()
        try:
            loop = os.path.join(d, "loopster")
            os.makedirs(os.path.join(d, "docs"))
            os.makedirs(loop)
            self.assertEqual(model.owner_queue(loop), [])
            with open(os.path.join(loop, "OWNER_QUEUE.md"), "w", encoding="utf-8") as f:
                f.write("# Owner queue\n\n- a · b\n- c · d\ntext\n")
            self.assertEqual(model.owner_queue(loop), ["- a · b", "- c · d"])
            with open(os.path.join(loop, "models.conf"), "w", encoding="utf-8") as f:
                f.write('LOOPSTER_OWNER_QUEUE="docs/OQ.md"\n')
            with open(os.path.join(d, "docs", "OQ.md"), "w", encoding="utf-8") as f:
                f.write("- moved\n")
            self.assertEqual(model.owner_queue(loop), ["- moved"])
        finally:
            shutil.rmtree(d)


class Commits(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp()
        git(self.repo, "init", "-q")
        base = ts("2026-11-16 10:00:00")
        self.subjects = [
            (0, "chore: kit install"),
            (100, "chore(loopster): start program one"),
            (200, "feat: a [S001]"),
            (300, "chore(loopster): handoff S002"),
            (400, "feat: b [S002]"),
            (500, "chore(loopster): archive finished program one"),
            (600, "chore(loopster): start program two"),
            (700, "feat: c [S001]"),
            (800, "chore(loopster): continue S002"),
            (900, "feat: x [S077]"),
        ]
        for dt, s in self.subjects:
            git(self.repo, "commit", "-q", "--allow-empty", "-m", s, when=base + dt)
        self.base = base
        self.programs = [prog("a:20261116-1008-one", "one", "done", ["S001", "S002"]),
                         prog("active:two", "two", "active", ["S001", "S002"]),
                         prog("q:20261116100000-three", "three", "queued", ["S001"])]

    def tearDown(self):
        shutil.rmtree(self.repo, ignore_errors=os.name == "nt")  # read-only git objects on Windows

    def test_git_log_cached(self):
        c = model.git_commits(self.repo)
        self.assertEqual(len(c), 10)
        self.assertEqual(c[0][2], "feat: x [S077]")  # newest first, as git log
        self.assertIs(model.git_commits(self.repo), c)  # same HEAD: cached
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "feat: y [S003]", when=self.base + 1000)
        self.assertEqual(len(model.git_commits(self.repo)), 11)
        self.assertEqual(model.git_commits(os.path.join(self.repo, "nope")), [])

    def test_windows_and_map(self):
        c = model.git_commits(self.repo)
        w = model.program_windows(c, self.programs)
        self.assertEqual(w["a:20261116-1008-one"], (self.base + 100, self.base + 500))
        self.assertEqual(w["active:two"], (self.base + 600, None))
        self.assertNotIn("q:20261116100000-three", w)
        m = model.map_commits(c, self.programs)
        self.assertEqual([x["subject"] for x in m["a:20261116-1008-one/S001"]], ["feat: a [S001]"])
        self.assertEqual([x["subject"] for x in m["a:20261116-1008-one/S002"]],
                         ["chore(loopster): handoff S002", "feat: b [S002]"])
        self.assertEqual([x["subject"] for x in m["active:two/S001"]], ["feat: c [S001]"])
        self.assertEqual([x["subject"] for x in m["active:two/S002"]], ["chore(loopster): continue S002"])
        self.assertEqual(m["active:two/S001"][0]["t"], self.base + 700)
        self.assertEqual(len(m["active:two/S001"][0]["sha"]) >= 7, True)
        self.assertNotIn("active:two/S077", m)  # no such step in the program: unmapped

    def test_archive_without_end_commit(self):
        # the window of an archived program with no archive commit ends at the next start commit
        c = [("h3", self.base + 600, "chore(loopster): start program two"),
             ("h2", self.base + 200, "feat: a [S001]"),
             ("h1", self.base + 100, "chore(loopster): start program one")]
        w = model.program_windows(c, self.programs[:2])
        self.assertEqual(w["a:20261116-1008-one"], (self.base + 100, self.base + 600))
        # no start commit at all: window ends at the archive dir time + 1 h
        w = model.program_windows([], self.programs[:1])
        self.assertEqual(w["a:20261116-1008-one"], (None, ts("2026-11-16 10:08:00") + 3600))


if __name__ == "__main__":
    unittest.main()
