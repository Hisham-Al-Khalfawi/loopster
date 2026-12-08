"""Learned pitfalls kit/engine/pitfalls.py (FEATURES § 18.1, 4.7 S015): normalizing, error lines, command shapes,
pairing a failure with its fix in one attempt and across attempts, 3 confirmations, contradictions before and
after writing, attempts without a transcript, the limit of 20, the `k-pitfalls` area through knowledge.py
(learned_put / learned_remove, check, stale, stamp), brief inlining, the CLI and privacy of the state file."""
import datetime
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT / "engine"))
sys.path.insert(0, str(HERE))
import knowledge  # noqa: E402
import pitfalls  # noqa: E402
from test_knowledge import Repo  # noqa: E402

SLUG = "demo-prog"
NOT_FOUND = "Exit code 127\n/bin/bash: line 1: pytest: command not found"


def iso(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


class Fixture:
    """A project with knowledge files, metrics, PROGRESS and a fake Claude config folder holding transcripts."""

    def __init__(self, knowledge_files=True):
        self.r = Repo()
        if knowledge_files:
            self.r.std()
        self.root = self.r.root
        self.cfg = self.root.parent / (self.root.name + "-cfg")
        (self.cfg / "projects" / "p").mkdir(parents=True)
        self.t = 1_800_000_000
        self.n = 0
        self.progress = ["# Loop progress log", "", "---", ""]

    def attempt(self, step, calls, outcome="done", transcript=True, why=None, status=None):
        """calls: [(command, error text or None)]; error text = a failed call."""
        self.n += 1
        sid = f"sess-{self.n}"
        started = self.t
        lines, ts = [{"type": "user", "timestamp": iso(started), "message": {"role": "user", "content": "go"}}], started
        for i, (cmd, err) in enumerate(calls):
            ts += 2
            cid = f"t{self.n}-{i}"
            lines.append({"type": "assistant", "timestamp": iso(ts), "message": {
                "id": f"m{self.n}-{i}", "role": "assistant",
                "content": [{"type": "tool_use", "id": cid, "name": "Bash", "input": {"command": cmd}}]}})
            res = {"type": "tool_result", "tool_use_id": cid, "content": err if err else "ok"}
            if err:
                res["is_error"] = True
            lines.append({"type": "user", "timestamp": iso(ts + 1), "message": {"role": "user", "content": [res]}})
        ended = ts + 5
        self.t = ended + 60
        if transcript:
            (self.cfg / "projects" / "p" / f"{sid}.jsonl").write_text(
                "\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
        rec = {"program": SLUG, "step": step, "attempt": 1, "started": started, "ended": ended,
               "outcome": outcome, "session_id": sid}
        with open(self.root / "loopster" / "metrics.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
        st = status or {"done": "DONE", "incomplete": "INCOMPLETE", "failed": "FAILED"}.get(outcome, "INCOMPLETE")
        when = datetime.datetime.fromtimestamp(ended, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M")
        self.progress += [f"### {step} — {st} — {when} UTC", "- Did: things"]
        if why:
            self.progress.append(f"- Why: {why}")
        self.progress.append("")
        (self.root / "loopster" / "PROGRESS.md").write_text("\n".join(self.progress) + "\n", encoding="utf-8")
        return started

    def pytest_attempt(self, step, ok_first=False):
        if ok_first:
            return self.attempt(step, [("pytest -q tests/", None)])
        return self.attempt(step, [("cd src && pytest -q tests/", NOT_FOUND), ("ls", None),
                                   ("python3 -m pytest -q tests/", None)])

    def apply(self, **kw):
        return pitfalls.apply(self.root, cfg=str(self.cfg), now=self.t - 30, **kw)

    def state(self):
        return json.loads((self.root / "loopster" / ".state" / "pitfalls.json").read_text())

    def facts(self):
        return (self.root / "loopster" / "knowledge" / "facts.md").read_text()

    def cli(self, *args):
        env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.cfg))
        p = subprocess.run([sys.executable, "-B", str(KIT / "engine" / "pitfalls.py"), *args, "--repo", str(self.root)],
                           capture_output=True, text=True, env=env, timeout=60)
        return p.returncode, p.stdout, p.stderr

    def close(self):
        self.r.close()
        import shutil
        shutil.rmtree(self.cfg, ignore_errors=True)


class TestNormalize(unittest.TestCase):
    def test_spec_example(self):
        line = pitfalls.error_line(NOT_FOUND)
        self.assertEqual(line, "/bin/bash: line 1: pytest: command not found")
        self.assertEqual(pitfalls.normalize(line), "<path>: line <n>: pytest: command not found")

    def test_rules_in_order(self):
        n = pitfalls.normalize('step S012b failed at 3f9a1c2b7 "quoted text" in  /a/b.py, code 42')
        self.assertEqual(n, "step <id> failed at <hex> <str> in <path>, code <n>")
        self.assertLessEqual(len(pitfalls.normalize("x " * 200)), 100)

    def test_secrets_masked_and_personal_data_dropped(self):
        n = pitfalls.normalize("auth failed token=abcd1234efgh5678ijkl9012")  # gitleaks:allow (synthetic)
        self.assertNotIn("abcd1234", n)
        self.assertIsNone(pitfalls.normalize("mail me at someone@example.com please"))

    def test_error_line(self):
        tb = "Traceback (most recent call last):\n  File \"x.py\", line 3\nValueError: bad value"
        self.assertEqual(pitfalls.error_line(tb), "ValueError: bad value")
        self.assertEqual(pitfalls.error_line("Exit code 1\nsomething\nlast words\n\n"), "last words")
        self.assertEqual(pitfalls.error_line([{"type": "text", "text": "fatal: not a git repository"}]),
                         "fatal: not a git repository")

    def test_command_shape(self):
        cs = pitfalls.command_shape
        self.assertEqual(cs("cd src && /usr/bin/pytest -q tests/")[0], "pytest")
        self.assertEqual(cs("git commit -m 'x'")[0], "git commit")
        self.assertEqual(cs("python3 -m pytest -q")[0], "python3 -m pytest")
        self.assertEqual(cs("FOO=1 npm test")[0], "npm test")
        self.assertEqual(cs("python3 -B kit/x.py --a")[0], "python3")
        self.assertEqual(cs("pytest -q tests/")[1], ["-q", "tests/"])
        self.assertIsNone(cs("cd x; true"))


class TestMining(unittest.TestCase):
    def setUp(self):
        self.f = Fixture()

    def tearDown(self):
        self.f.close()

    def test_three_confirmations_write_one_entry(self):
        self.f.pytest_attempt("S001")
        self.f.pytest_attempt("S002")
        out = self.f.apply()
        self.assertEqual(out["learned"], [])
        self.assertEqual(out["mined"], 2)
        cands = [c for c in self.f.state()["candidates"].values() if c.get("fix")]
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0]["state"], "candidate")
        self.assertEqual(cands[0]["fix"], "python3 -m pytest")
        self.f.pytest_attempt("S003")
        out = self.f.apply()
        self.assertEqual(len(out["learned"]), 1)
        got = out["learned"][0]
        self.assertTrue(got["anchor"].startswith("k-pit-"))
        self.assertEqual(got["title"], "`pytest` not found → `python3 -m pytest`")
        self.assertEqual(out["files"], ["loopster/knowledge/facts.md"])
        facts = self.f.facts()
        self.assertIn("## Learned pitfalls {#k-pitfalls}", facts)
        self.assertIn(f"{{#{got['anchor']}}}", facts)
        self.assertIn(f"evidence {SLUG} S001/1, S002/1, S003/1", facts)
        self.assertIn('- When: `pytest` fails with "<path>: line <n>: pytest: command not found".', facts)
        self.assertIn("- Do instead: `python3 -m pytest`.", facts)
        self.assertEqual(knowledge.check(self.f.root, knowledge.load(self.f.root)).errors, [])
        again = self.f.apply()
        self.assertEqual((again["mined"], again["learned"], again["files"]), (0, [], []))

    def test_dry_run_writes_nothing(self):
        for s in ("S001", "S002", "S003"):
            self.f.pytest_attempt(s)
        out = self.f.apply(dry_run=True)
        self.assertEqual(len(out["learned"]), 1)
        self.assertNotIn("k-pitfalls", self.f.facts())
        self.assertFalse((self.f.root / "loopster" / ".state" / "pitfalls.json").exists())

    def test_contradiction_before_confirmation_resets(self):
        self.f.pytest_attempt("S001")
        self.f.pytest_attempt("S002")
        self.f.pytest_attempt("S003", ok_first=True)
        self.f.pytest_attempt("S004")
        out = self.f.apply()
        self.assertEqual(out["learned"], [])
        c = next(c for c in self.f.state()["candidates"].values() if c.get("fix"))
        self.assertEqual(len(c["evidence"]), 1)
        self.assertEqual(c["contradicted"], [f"{SLUG} S003/1"])

    def test_contradiction_after_writing_drops_and_needs_three_new(self):
        for s in ("S001", "S002", "S003"):
            self.f.pytest_attempt(s)
        anchor = self.f.apply()["learned"][0]["anchor"]
        self.f.pytest_attempt("S004", ok_first=True)
        out = self.f.apply()
        self.assertEqual([d["anchor"] for d in out["dropped"]], [anchor])
        self.assertIn("contradicted by", out["dropped"][0]["reason"])
        self.assertNotIn(anchor, self.f.facts())
        self.assertNotIn("k-pitfalls", self.f.facts())
        self.assertEqual(knowledge.check(self.f.root, knowledge.load(self.f.root)).errors, [])
        for s in ("S005", "S006"):
            self.f.pytest_attempt(s)
        self.assertEqual(self.f.apply()["learned"], [])
        self.f.pytest_attempt("S007")
        self.assertEqual([x["anchor"] for x in self.f.apply()["learned"]], [anchor])

    def test_contradiction_in_the_same_second_as_the_write(self):
        # the runner writes the pitfall, then starts the next attempt within the same second; `started` is whole
        # seconds, `written_at` is not: the attempt still counts as after the write (selftest guardpit flake)
        for s in ("S001", "S002", "S003"):
            self.f.pytest_attempt(s)
        anchor = pitfalls.apply(self.f.root, cfg=str(self.f.cfg), now=self.f.t + 0.6)["learned"][0]["anchor"]
        self.f.pytest_attempt("S004", ok_first=True)
        out = self.f.apply()
        self.assertEqual([d["anchor"] for d in out["dropped"]], [anchor])

    def test_cross_attempt_pairing(self):
        for s in ("S001", "S002", "S003"):
            self.f.attempt(s, [("pytest -q tests/", NOT_FOUND)], outcome="incomplete", why="pytest missing")
            self.f.attempt(s, [("python3 -m pytest -q tests/", None)], outcome="done")
        out = self.f.apply()
        self.assertEqual(len(out["learned"]), 1)
        self.assertIn(f"{SLUG} S001/1", out["learned"][0]["evidence"])

    def test_failure_without_fix_is_seen_only_and_no_transcript_counts_seen(self):
        self.f.attempt("S001", [("pytest -q tests/", NOT_FOUND), ("ls", None)], outcome="incomplete")
        self.f.attempt("S002", [], outcome="failed", transcript=False,
                       why="/bin/bash: line 9: pytest: command not found")
        self.f.apply()
        c = list(self.f.state()["candidates"].values())
        self.assertEqual(len(c), 1)
        self.assertIsNone(c[0]["fix"])
        self.assertEqual(c[0]["seen"], 2)
        self.assertEqual(c[0]["evidence"], [])
        rc, out, _ = self.f.cli("candidates", "--json")
        self.assertEqual((rc, json.loads(out)), (0, []))
        rc, out, _ = self.f.cli("candidates", "--all", "--json")
        self.assertEqual(json.loads(out)[0]["seen"], 2)

    def test_limit(self):
        old = pitfalls.LIMIT
        pitfalls.LIMIT = 1
        try:
            for s in ("S001", "S002", "S003"):
                self.f.pytest_attempt(s)
                self.f.attempt(s, [("make build", "make: *** [all] Error 2"), ("make -B build", None)])
            out = self.f.apply()
            self.assertEqual(len(out["learned"]), 1)
            rows = pitfalls.list_rows(pitfalls.load_state(self.f.root))
            self.assertEqual(len(rows), 2)
            self.assertIn("limit 1", " ".join(r["status"] for r in rows))
        finally:
            pitfalls.LIMIT = old

    def test_no_knowledge_files_learns_but_writes_nothing(self):
        f = Fixture(knowledge_files=False)
        try:
            (f.root / "loopster" / "knowledge").rmdir()
            for s in ("S001", "S002", "S003"):
                f.pytest_attempt(s)
            out = f.apply()
            self.assertEqual(len(out["learned"]), 1)
            self.assertTrue(out["learned"][0].get("kept"))
            self.assertEqual(out["files"], [])
            self.assertEqual(f.apply()["learned"], [])
        finally:
            f.close()

    def test_state_holds_no_transcript_text(self):
        self.f.attempt("S001", [("cat /home/someone/secret-notes.txt", "cat: /home/someone/secret-notes.txt: denied"),
                                ("pytest -q tests/", NOT_FOUND), ("python3 -m pytest -q tests/", None)])
        self.f.apply()
        raw = (self.f.root / "loopster" / ".state" / "pitfalls.json").read_text()
        for bad in ("/home/someone", "secret-notes", "/bin/bash", "tests/"):
            self.assertNotIn(bad, raw)

    def test_rebuild_from_facts_when_state_is_lost(self):
        for s in ("S001", "S002", "S003"):
            self.f.pytest_attempt(s)
        anchor = self.f.apply()["learned"][0]["anchor"]
        (self.f.root / "loopster" / ".state" / "pitfalls.json").unlink()
        out = self.f.apply()
        self.assertEqual((out["learned"], out["dropped"]), ([], []))
        rows = pitfalls.list_rows(pitfalls.load_state(self.f.root))
        self.assertEqual([r["anchor"] for r in rows], [anchor])
        self.assertEqual(self.f.facts().count(anchor), 1)


class TestCli(unittest.TestCase):
    def setUp(self):
        self.f = Fixture()
        for s in ("S001", "S002", "S003"):
            self.f.pytest_attempt(s)

    def tearDown(self):
        self.f.close()

    def test_apply_list_drop(self):
        rc, out, err = self.f.cli("apply", "--json")
        self.assertEqual(rc, 0, err)
        anchor = json.loads(out)["learned"][0]["anchor"]
        rc, out, _ = self.f.cli("list")
        self.assertIn(anchor, out)
        self.assertEqual(self.f.cli("drop", "k-pit-00000000")[0], 3)
        rc, out, err = self.f.cli("drop", anchor, "--by", "review", "--reason", "pytest is installed now")
        self.assertEqual(rc, 0, err)
        self.assertIn(f"dropped {anchor}", out)
        self.assertNotIn(anchor, self.f.facts())
        c = next(c for c in self.f.state()["candidates"].values() if c.get("anchor") == anchor)
        self.assertEqual((c["state"], c["dropped_by"]), ("dropped", "review"))
        self.assertEqual(json.loads(self.f.cli("list", "--json")[1]), [])

    def test_apply_text_lines(self):
        rc, out, _ = self.f.cli("apply")
        self.assertEqual(rc, 0)
        self.assertRegex(out, r"^learned k-pit-[0-9a-f]{8} `pytest` not found → `python3 -m pytest`")

    def test_loop_kit_dispatch(self):
        self.f.cli("apply")
        for shell in ("bash", "pwsh"):
            p = subprocess.run([sys.executable, "-B", str(KIT / "engine" / "cli.py"), "--kit", str(KIT), "--shell",
                                shell, "pitfalls", "list", "--json", "--repo", str(self.f.root)],
                               capture_output=True, text=True, timeout=60)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(len(json.loads(p.stdout)), 1, shell)

    def test_propose_counts_only_attempts_that_showed_the_failure(self):
        self.f.attempt("S009", [("tox -e py", "tox: error: env py missing")], outcome="incomplete")
        self.f.cli("apply")
        rc, out, err = self.f.cli("propose", "--failure", "tox -e py: tox: error: env py missing",
                                  "--fix", "tox -e py3", "--evidence", f"{SLUG} S009/1,{SLUG} S001/1", "--json")
        self.assertEqual(rc, 0, err)
        got = json.loads(out)
        self.assertTrue(got["proposed"])
        self.assertEqual(got["evidence"], [f"{SLUG} S009/1"])


class TestRunnerMode(unittest.TestCase):
    """`apply --runner` (S016): the lines both runners relay — log, notify event, files to commit, commit message —
    the owner-queue line, a facts.md dirty by someone else left alone, a slow run skipped."""

    def setUp(self):
        self.f = Fixture()
        for s in ("S001", "S002", "S003"):
            self.f.pytest_attempt(s)
        self.git("init", "-q")
        self.git("add", "loopster")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "fixture")
        self.q = self.f.root / "loopster" / "OWNER_QUEUE.md"

    def tearDown(self):
        self.f.close()

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.f.root), *args], check=True)

    def run_mode(self, **kw):
        return pitfalls.runner_lines(self.f.root, "demo-prog", "S003", "loopster/OWNER_QUEUE.md", cfg=str(self.f.cfg),
                                     now=self.f.t - 30, **kw)

    def test_learned_lines_queue_and_commit(self):
        rows = self.run_mode()
        logs = [r[1] for r in rows if r[0] == "log"]
        self.assertEqual(len(logs), 1)
        self.assertRegex(logs[0], r"^pitfall learned: k-pit-[0-9a-f]{8} — `pytest` not found → `python3 -m pytest` "
                                  r"\(3 confirmations: demo-prog S001/1, demo-prog S002/1, demo-prog S003/1\)$")
        anchor = logs[0].split()[2]
        self.assertIn(("event", "pitfall_learned", "`pytest` not found → `python3 -m pytest`"), rows)
        self.assertEqual([r[1] for r in rows if r[0] == "file"], ["loopster/knowledge/facts.md", "loopster/OWNER_QUEUE.md"])
        self.assertIn(("msg", f"chore(loopster): pitfall learned {anchor} [S003]"), rows)
        q = self.q.read_text()
        self.assertRegex(q, r"- \d{4}-\d\d-\d\d · pitfall learned: `pytest` not found → `python3 -m pytest` · "
                            rf"demo-prog S003 · owner: keep it, or drop it with loopster pitfalls drop {anchor} · "
                            r"meanwhile: workers follow it\n")
        self.assertEqual(self.run_mode(), [])

    def test_dropped_lines(self):
        anchor = [r for r in self.run_mode() if r[0] == "log"][0][1].split()[2]
        self.git("add", "loopster")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "runner")
        self.f.pytest_attempt("S004", ok_first=True)
        rows = pitfalls.runner_lines(self.f.root, "demo-prog", "S004", "loopster/OWNER_QUEUE.md", cfg=str(self.f.cfg),
                                     now=self.f.t - 30)
        self.assertIn(("log", f"pitfall dropped: {anchor} — `pytest` not found → `python3 -m pytest` "
                              "(contradicted by demo-prog S004/1)"), rows)
        self.assertIn(("event", "pitfall_dropped", "`pytest` not found → `python3 -m pytest`"), rows)
        self.assertEqual([r[1] for r in rows if r[0] == "file"], ["loopster/knowledge/facts.md"])
        self.assertIn(("msg", f"chore(loopster): pitfall dropped {anchor} [S004]"), rows)

    def test_dirty_facts_left_alone_and_kept_for_next_run(self):
        facts = self.f.root / "loopster" / "knowledge" / "facts.md"
        before = facts.read_text() + "\nsomeone else's line\n"
        facts.write_text(before)
        rows = self.run_mode()
        self.assertEqual(rows, [("log", "pitfalls: facts.md has uncommitted changes; not written")])
        self.assertEqual(facts.read_text(), before)
        self.assertFalse(self.q.exists())
        self.git("checkout", "-q", "--", "loopster/knowledge/facts.md")
        self.assertEqual(len([r for r in self.run_mode() if r[0] == "log"]), 1)

    def test_no_knowledge_files_kept_in_state(self):
        self.git("rm", "-q", "loopster/knowledge/facts.md")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "no facts")
        rows = self.run_mode()
        log = [r[1] for r in rows if r[0] == "log"][0]
        self.assertTrue(log.endswith("(kept in loopster/.state: this project has no knowledge files)"), log)
        self.assertEqual([r[1] for r in rows if r[0] == "file"], ["loopster/OWNER_QUEUE.md"])

    def test_slow_run_is_skipped_and_writes_nothing(self):
        with self.assertRaises(pitfalls.Slow):
            self.run_mode(deadline=0)
        self.assertNotIn("k-pitfalls", self.f.facts())
        self.assertFalse((self.f.root / "loopster" / ".state" / "pitfalls.json").exists())

    def test_proposer_prompt_line_only_for_review_steps(self):
        tasks = self.f.root / "loopster" / "TASKS.md"
        tasks.write_text("# Tasks\n\n## T1 — Work\n\n- [ ] **S001** {rung:opus-high} Build it. Verify: x.\n"
                         "- [ ] **S002** {rung:opus-high} Review of T1: read the diff. May insert follow-up steps.\n",
                         encoding="utf-8")
        rc, out, err = self.f.cli("prompt", "--tasks", str(tasks), "--step", "S002")
        self.assertEqual((rc, out.strip()), (0, pitfalls.PROPOSE_LINE), err)
        self.assertIn("loopster pitfalls propose --failure", out)
        for sid in ("S001", "S999"):
            rc, out, _ = self.f.cli("prompt", "--tasks", str(tasks), "--step", sid)
            self.assertEqual((rc, out), (0, ""))

    def test_cli_runner_lines(self):
        rc, out, err = self.f.cli("apply", "--runner", "--program", "demo-prog", "--step", "S003",
                                  "--queue", "loopster/OWNER_QUEUE.md")
        self.assertEqual(rc, 0, err)
        kinds = [ln.split("\t")[0] for ln in out.splitlines()]
        self.assertEqual(kinds, ["log", "event", "file", "file", "msg"])
        rc, out, err = self.f.cli("apply", "--runner")
        self.assertEqual(rc, 2)


class TestKnowledgeArea(unittest.TestCase):
    def setUp(self):
        self.r = Repo().std()
        self.entry = ["Learned: 2026-12-07 · confirmations 3 · evidence demo S1/1, S2/1, S3/1", "",
                      "- When: `x` fails with \"y\".", "- Do instead: `z`."]

    def tearDown(self):
        self.r.close()

    def test_put_and_remove_change_nothing_else(self):
        before = (self.r.root / "loopster/knowledge/facts.md").read_text()
        knowledge.learned_put(self.r.root, "k-pit-0123abcd", "`x` not found → `z`", self.entry)
        mid = (self.r.root / "loopster/knowledge/facts.md").read_text()
        self.assertTrue(mid.startswith(before.rstrip("\n")))
        self.assertIn(knowledge.PITFALL_LEAD, mid)
        k = knowledge.load(self.r.root)
        self.assertEqual(knowledge.check(self.r.root, k).errors, [])
        self.assertEqual(knowledge.stale(self.r.root, k)["state"], "fresh")
        with self.assertRaises(ValueError):
            knowledge.stamp(self.r.root, k, ["k-pit-0123abcd"])
        knowledge.stamp(self.r.root, k, all_entries=True)
        knowledge.learned_put(self.r.root, "k-pit-0123abcd", "`x` not found → `z`", self.entry)
        self.assertEqual((self.r.root / "loopster/knowledge/facts.md").read_text().count("k-pit-0123abcd"), 1)
        knowledge.learned_remove(self.r.root, "k-pit-0123abcd")
        self.assertEqual((self.r.root / "loopster/knowledge/facts.md").read_text(), before)

    def test_check_rules(self):
        knowledge.learned_put(self.r.root, "k-pit-0123abcd", "t", ["Learned: yesterday", "", "- x"])
        errs = knowledge.check(self.r.root, knowledge.load(self.r.root)).errors
        self.assertTrue(any("Learned:" in e for e in errs), errs)
        knowledge.learned_put(self.r.root, "k-pit-0123abcd", "t", self.entry + ["- " + "long words " * 80])
        errs = knowledge.check(self.r.root, knowledge.load(self.r.root)).errors
        self.assertTrue(any("150" in e for e in errs), errs)
        knowledge.learned_remove(self.r.root, "k-pit-0123abcd")
        p = self.r.root / "loopster/knowledge/facts.md"
        p.write_text(p.read_text().replace("Sources: `src/mod.py`", "Learned: 2026-12-07 · confirmations 3 · "
                                           "evidence d S1/1\n\nSources: `src/mod.py`"))
        errs = knowledge.check(self.r.root, knowledge.load(self.r.root)).errors
        self.assertTrue(any("Learned: only" in e for e in errs), errs)

    def test_brief_inlines_the_area_once(self):
        knowledge.learned_put(self.r.root, "k-pit-0123abcd", "`x` not found → `z`", self.entry)
        block = knowledge.inline_block(self.r.root, ["- knowledge: map.md#k-mod-py"])
        self.assertEqual(block.count("<!-- facts.md#k-pitfalls -->"), 1)
        self.assertIn("k-pit-0123abcd", block)
        block = knowledge.inline_block(self.r.root, ["- knowledge: facts.md#k-pitfalls"])
        self.assertEqual(block.count("<!-- facts.md#k-pitfalls -->"), 1)

    def test_learned_list_topic_first(self):   # FEATURES § 18.3 (4.7 S018): the web's step details
        self.assertEqual(knowledge.learned_list(self.r.root, "demo", "S2"), [])
        knowledge.learned_put(self.r.root, "k-pit-0123abcd", "`x` not found → `z`", self.entry)
        knowledge.learned_put(self.r.root, "k-pit-4567cdef", "`a`: boom → `b`",
                              ["Learned: 2026-12-06 · confirmations 4 · evidence other S9/1; demo S7/2, S8/1 +1 more",
                               "", "- When: `a` fails with \"boom\".", "- Do instead: `b`."])
        tasks = "## T1 — a\n\n- [x] **S1** one\n- [ ] **S2** two\n\n## T2 — b\n\n- [ ] **S7** x\n- [ ] **S8** y\n"
        rows = knowledge.learned_list(self.r.root, "demo", "S8", tasks)
        self.assertEqual(rows, [
            {"anchor": "k-pit-4567cdef", "title": "`a`: boom → `b`", "confirmations": 4, "learned": "2026-12-06",
             "in_topic": True},
            {"anchor": "k-pit-0123abcd", "title": "`x` not found → `z`", "confirmations": 3, "learned": "2026-12-07",
             "in_topic": False}])
        self.assertEqual([r["in_topic"] for r in knowledge.learned_list(self.r.root, "demo", "S2", tasks)],
                         [True, False])
        self.assertEqual([r["in_topic"] for r in knowledge.learned_list(self.r.root, "other", "S8", tasks)],
                         [False, False])


if __name__ == "__main__":
    unittest.main()
