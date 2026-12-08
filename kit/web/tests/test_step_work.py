"""Step work in the terminal and Claude Code (OWNER-UX § 6f; 4.9 S004): `status.py --step <id>` prints what the
step did (state, tests level and source, PROGRESS fields with the Verify results, attempts, files changed by its
commits in this program's window, final message, how it went) and `--step <id> --follow` prints the live feed of
its attempts as events are appended, a new attempt included, never a provisional message, and leaves on Ctrl+C.
Fixtures: the recorded stream activity_stream.jsonl, a fixture Loopster folder in a temporary git repository, a
running attempt read from a runner temp file; planted secrets are built at run time and must come out masked."""
import gzip
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(KIT / "engine"))
import activity  # noqa: E402
import status as S  # noqa: E402

STREAM = (HERE / "activity_stream.jsonl").read_text(encoding="utf-8").splitlines()
SECRET = "gh" + "p_" + "PLANTEDstepwork0123456789abcd"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.org", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.org", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}


def git(root, *args):
    subprocess.run(["git", "-C", str(root)] + list(args), check=True, capture_output=True,
                   env=dict(os.environ, **GIT_ENV))


def commit(root, paths, subject):
    for p, text in paths.items():
        f = root / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
    git(root, "add", *paths)
    git(root, "commit", "-q", "-m", subject)


def fixture(root):
    """A git repository with a Loopster folder: program demo, S001 done (two attempts kept), S002 running."""
    git(root, "init", "-q")
    loop = root / "loopster"
    loop.mkdir()
    for f in ("status.py", "metrics.py", "os_compat.py", "config.py"):
        (loop / f).write_bytes((KIT / f).read_bytes())
    (loop / "engine").symlink_to(KIT / "engine")
    (root / ".gitignore").write_text("loopster/\n", encoding="utf-8")
    commit(root, {"src/old.py": "x\n"}, "feat(app): an older program's step [S001]")
    commit(root, {"notes.txt": "start\n"}, "chore(loopster): start program demo")
    (loop / "TASKS.md").write_text(
        "<!-- program: demo -->\n# Loopster tasks — demo\n\n## T1 — One\n\n"
        "- [x] **S001** {rung:opus-medium est:5m tests:changed} First thing: add the app. Verify: `python3 -m unittest`.\n"
        "- [ ] **S002** {rung:opus-high est:5m} Second thing. Verify: true.\n"
        "- [ ] **S003** {rung:opus-high est:5m} Third thing. Verify: true.\n", encoding="utf-8")
    (loop / "PROGRESS.md").write_text(
        "# progress\n\n---\n\n### S001 — INCOMPLETE — 2026-12-07 03:10 UTC\n- Did: half of it\n- Why: turn budget\n\n"
        "### S001 — DONE — 2026-12-07 03:20 UTC\n- Did: added src/app.py with token=%s inside\n"
        "- Verified: `python3 -m unittest` → 2 tests OK\n- Decision (Claude-chosen): plain module — simplest\n"
        "- Handoff: none\n" % SECRET, encoding="utf-8")
    commit(root, {"src/app.py": "x = 2\n", "tests/test_app.py": "pass\n"}, "feat(app): add the app [S001]")
    commit(root, {"src/other.py": "y\n"}, "feat(app): something else [S009]")
    tmp = root / "raw"
    tmp.mkdir()
    for n, lines in ((1, STREAM[:6]), (2, STREAM)):
        raw = tmp / ("claude-loop-iter.A%d" % n)
        raw.write_text("\n".join(lines) + "\n", encoding="utf-8")
        activity.keep(loop, raw, "demo", "S001", n, rung="opus-medium")
    return loop


def running(loop, root, lines, attempt=1, step="S002"):
    raw = root / "raw" / ("claude-loop-iter.R%s%d" % (step, attempt))
    raw.write_text("".join(x + "\n" for x in lines), encoding="utf-8")
    st = loop / ".state"
    st.mkdir(exist_ok=True)
    (st / "current").write_text("program=demo\nstep=%s\nattempt=%d\nrung=opus-high\nstarted=%d\nout=%s\n"
                                % (step, attempt, int(time.time()), raw), encoding="utf-8")
    return raw


class StepWorkTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        self.loop = fixture(self.root)

    def tearDown(self):
        self.td.cleanup()

    def test_done_step_what_it_did(self):
        w = S.step_work(str(self.loop), None, "S001")
        self.assertEqual((w["program"], w["state"], w["tests"]), ("demo", "done", "changed"))
        self.assertEqual(w["tests_from"], "tag")
        self.assertEqual(w["last_entry"]["status"], "DONE")
        fields = dict(w["fields"])
        self.assertEqual(fields["Verify results"], "`python3 -m unittest` → 2 tests OK")
        self.assertIn("plain module", fields["Decision (Claude-chosen)"])
        self.assertEqual([a["attempt"] for a in w["attempts"]], [1, 2])
        self.assertTrue(all(a["kept"] for a in w["attempts"]))
        self.assertEqual(w["attempts"][1]["outcome"], "ok")
        # only this program's S001 commit (after its start commit), never the older program's, never S009
        self.assertEqual([c["subject"] for c in w["commits"]], ["feat(app): add the app [S001]"])
        self.assertEqual(sorted(p for _, p in w["commits"][0]["files"]), ["src/app.py", "tests/test_app.py"])
        self.assertIn("STEP_DONE S001", w["final"])
        text = S.render_step_work(w)
        for want in ("S001 · demo — First thing", "State: done", "tests changed (set by step tag)",
                     "Verify: `python3 -m unittest`.", "What it did (PROGRESS DONE, 2026-12-07 03:20 UTC):",
                     "  Verify results: `python3 -m unittest` → 2 tests OK", "PROGRESS entries: INCOMPLETE",
                     "Files changed (1 commit):", "    A src/app.py", "a2 · ", "stream kept",
                     "Final message: The tests pass now.", "how it went", "--step S001 --follow"):
            self.assertIn(want, text)
        blob = text + json.dumps(w, default=str)
        self.assertNotIn(SECRET, blob)
        self.assertIn("***", fields["Did"])

    def test_running_and_unknown_steps(self):
        running(self.loop, self.root, STREAM[:4])
        w = S.step_work(str(self.loop), None, "S002")
        self.assertEqual((w["state"], len(w["attempts"]), w["attempts"][0]["running"]), ("running", 1, True))
        self.assertEqual(w["commits"], [])
        self.assertIn("No PROGRESS entry yet.", S.render_step_work(w))
        self.assertEqual(S.step_work(str(self.loop), None, "S003")["state"], "todo")
        self.assertIsNone(S.step_work(str(self.loop), None, "S077"))

    def test_follow_prints_new_events_and_a_new_attempt(self):
        raw = running(self.loop, self.root, STREAM[:3])
        out, calls = [], {"n": 0}
        partial = json.dumps({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {
            "type": "text_delta", "text": "half a sentence wi"}}})

        def sleep(_secs):
            now["t"] += 1
            calls["n"] += 1
            if calls["n"] == 1:
                with open(raw, "a", encoding="utf-8") as f:
                    f.write(STREAM[3] + "\n" + STREAM[4] + "\n" + partial + "\n")
            elif calls["n"] == 2:
                with open(raw, "a", encoding="utf-8") as f:
                    f.write("\n".join(STREAM[5:]) + "\n")
            elif calls["n"] == 3:
                running(self.loop, self.root, STREAM[:2], attempt=2)

        now = {"t": 0.0}
        rc = S.follow_feed(str(self.loop), "demo", "S002", out.append, tail=None, secs=5, poll=1,
                           clock=lambda: now["t"], sleep=sleep)
        self.assertEqual(rc, 0)
        text = "\n".join(out)
        self.assertEqual(out[0], "— attempt 1 (running) —")
        self.assertIn("→ Bash(grep -n -m1", text)
        self.assertIn("← Bash ok: 71:- [ ] **S001**", text)
        self.assertIn("■ The tests pass now. STEP_DONE S001", text)
        self.assertNotIn("half a sentence", text)
        self.assertIn("— attempt 2 (running) —", text)
        # each event once, in order
        lines = [x for x in out if not x.startswith("—")]
        self.assertEqual(len([x for x in lines if "session started" in x]), 2)  # attempt 1 and attempt 2
        self.assertEqual(len([x for x in lines if "Find the next step" in x]), 1)
        self.assertLess(text.index("→ Bash(grep"), text.index("■ The tests pass"))

    def test_follow_tail_on_a_finished_step(self):
        out = []
        S.follow_feed(str(self.loop), "demo", "S001", out.append, tail=3, secs=0, clock=lambda: 0.0,
                      sleep=lambda s: None)
        self.assertEqual(out[0], "— attempt 2 —")
        self.assertEqual(len(out), 4, out)
        self.assertIn("■ The tests pass now.", out[-1])

    def test_full_adds_the_text_masked(self):
        line = S.event_line({"t": 0, "kind": "tool_result", "summary": "Bash ok: x",
                             "text": activity.mask("token=%s\nsecond" % SECRET)}, full=True)
        self.assertIn("second", line)
        self.assertNotIn(SECRET, line)


class SkillTests(unittest.TestCase):
    def test_skill_answers_what_a_step_did_or_is_doing(self):
        text = (KIT.parent / "skills" / "status" / "SKILL.md").read_text(encoding="utf-8")
        for want in ("what did S027 do", "what is S028 doing", 'status.py" --step <id>', "--follow --tail 30 --for 0",
                     "## What a step did or is doing"):
            self.assertIn(want, text)


@unittest.skipIf(os.name == "nt", "SIGINT to a child process: POSIX only")
class StepCliTests(unittest.TestCase):
    def run_cli(self, loop, *args):
        e = {k: v for k, v in os.environ.items() if k not in ("NO_COLOR", "FORCE_COLOR")}
        return subprocess.run([sys.executable, "-B", str(loop / "status.py")] + list(args), capture_output=True,
                              text=True, env=e, timeout=60)

    def test_step_and_follow_on_a_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            loop = fixture(root)
            p = self.run_cli(loop, "--step", "S001")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("Files changed (1 commit):", p.stdout)
            j = json.loads(self.run_cli(loop, "--step", "S001", "--json").stdout)
            self.assertEqual(j["state"], "done")
            bad = self.run_cli(loop, "--step", "S077")
            self.assertEqual(bad.returncode, 1)
            self.assertIn("No step S077", bad.stdout)

            raw = running(loop, root, STREAM[:3])
            proc = subprocess.Popen([sys.executable, "-B", str(loop / "status.py"), "--step", "S002", "--follow"],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1,
                                    # A job started in the background (loopster/detach.sh, cron) ignores SIGINT, and
                                    # Python then installs no Ctrl+C handler: give the feed the default disposition.
                                    preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
            try:
                got = []
                deadline = time.time() + 20
                while time.time() < deadline and not any("thinking" in x for x in got):
                    got.append(proc.stdout.readline())
                self.assertTrue(any("thinking" in x for x in got), got)
                with open(raw, "a", encoding="utf-8") as f:
                    f.write(STREAM[3] + "\n")
                deadline = time.time() + 20
                while time.time() < deadline and not any("→ Bash(grep" in x for x in got):
                    got.append(proc.stdout.readline())
                self.assertTrue(any("→ Bash(grep" in x for x in got), got)
            finally:
                proc.send_signal(signal.SIGINT)
                rest, err = proc.communicate(timeout=20)
            self.assertEqual(proc.returncode, 0, err)
            self.assertIn("Left the feed of S002.", rest)
            self.assertNotIn("Traceback", err)


if __name__ == "__main__":
    unittest.main()
