"""Worktrees kit/engine/worktrees.py (FEATURES § 5.3, § 5.4, S002): create, remove, prune, crash recovery
(stale with and without commits ahead), the ignore line, handoff parse and validation, and the runner's
record of a handoff (tick, PROGRESS entry, notes, owner-queue lines)."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT / "engine"))
import common  # noqa: E402
import worktrees  # noqa: E402

GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.invalid", "GIT_CONFIG_NOSYSTEM": "1"}

TASKS = ("<!-- program: t -->\n# Loop tasks — t\n\n## Context loading\n- none\n\n## T1 — work\n\n"
         "- [ ] **S001** {rung:opus-medium est:7m tok:2M par} Do S001. Verify: `true`\n"
         "- [ ] **S002** {rung:opus-medium est:7m tok:2M par} Do S002. Verify: `true`\n"
         "  - Note from S000: older note\n"
         "- [ ] **S003** {rung:opus-medium est:7m tok:2M} Record. Verify: `true`\n")
PROGRESS = "# Loop progress log\n\n---\n\n### S000 — DONE — 2026-12-01 10:00 UTC\n- Did: x\n"


def handoff(sid="S001", status="DONE", marker=None, heading=None, notes="", queue="", probe=""):
    marker = marker if marker is not None else ("STEP_DONE " + sid if status == "DONE" else "STEP_INCOMPLETE " + sid)
    heading = heading if heading is not None else f"### {sid} — {status} — 2026-12-05 10:12 UTC"
    text = f"status: {status}\nmarker: {marker}\n--- progress\n{heading}\n- Did: a\n- Verified: b\n- Commit: c\n- Handoff: none\n"
    if notes:
        text += "--- notes\n" + notes
    if queue:
        text += "--- owner-queue\n" + queue
    if probe:
        text += "--- probe\n" + probe
    return text


class GitRepo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = os.path.realpath(self.tmp.name)
        self._env = {k: os.environ.get(k) for k in GIT_ENV}
        os.environ.update(GIT_ENV)
        self.git("init", "-q", "-b", "main")
        Path(self.repo, "loopster").mkdir()
        Path(self.repo, "loopster", "TASKS.md").write_text(TASKS, encoding="utf-8")
        Path(self.repo, "loopster", "PROGRESS.md").write_text(PROGRESS, encoding="utf-8")
        Path(self.repo, "a.txt").write_text("a\n", encoding="utf-8")
        Path(self.repo, ".gitignore").write_text("/loopster/.state/\n", encoding="utf-8")
        self.git("add", "loopster/TASKS.md", "loopster/PROGRESS.md", "a.txt", ".gitignore")
        self.git("commit", "-q", "-m", "init")

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def git(self, *args, cwd=None):
        return subprocess.run(["git", "-C", cwd or self.repo] + list(args), check=True, capture_output=True,
                              text=True).stdout.strip()

    def branches(self):
        return set(self.git("branch", "--format=%(refname:short)").split())

    def status(self):
        return self.git("status", "--porcelain")

    def commit_in(self, wt, name="b.txt", text="b\n"):
        Path(wt, name).write_text(text, encoding="utf-8")
        self.git("add", name, cwd=wt)
        self.git("commit", "-q", "-m", "work", cwd=wt)

    def write_handoff(self, wt, sid, text):
        p = Path(worktrees.handoff_path(wt, sid))
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


class TestLifecycle(GitRepo):
    def test_create_makes_branch_and_worktree_from_head(self):
        info = worktrees.create(self.repo, "S001")
        wt = Path(self.repo, "loopster", ".worktrees", "S001")
        self.assertEqual(info["worktree"], str(wt))
        self.assertEqual(info["branch"], "loopster/S001")
        self.assertTrue((wt / "a.txt").is_file())
        self.assertIn("loopster/S001", self.branches())
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=str(wt)), self.git("rev-parse", "HEAD"))
        self.assertEqual(info["base"], self.git("rev-parse", "HEAD"))
        self.assertEqual(self.status(), "", "the worktree folder must not show in the main tree")

    def test_create_refuses_bad_id_and_existing(self):
        with self.assertRaises(worktrees.WorktreeError):
            worktrees.create(self.repo, "../x")
        worktrees.create(self.repo, "S001")
        with self.assertRaises(worktrees.WorktreeError):
            worktrees.create(self.repo, "S001")

    def test_list_names_only_loop_worktrees(self):
        worktrees.create(self.repo, "S001")
        worktrees.create(self.repo, "S002")
        self.assertEqual([w["step"] for w in worktrees.list_worktrees(self.repo)], ["S001", "S002"])

    def test_remove_deletes_worktree_and_branch(self):
        worktrees.create(self.repo, "S001")
        worktrees.remove(self.repo, "S001")
        self.assertFalse(Path(self.repo, "loopster", ".worktrees", "S001").exists())
        self.assertNotIn("loopster/S001", self.branches())
        self.assertEqual(worktrees.list_worktrees(self.repo), [])

    def test_remove_keep_branch(self):
        wt = worktrees.create(self.repo, "S001")["worktree"]
        self.commit_in(wt)
        worktrees.remove(self.repo, "S001", keep_branch=True)
        self.assertIn("loopster/S001", self.branches())

    def test_remove_with_dirty_files_and_missing(self):
        wt = worktrees.create(self.repo, "S001")["worktree"]
        Path(wt, "junk.txt").write_text("x", encoding="utf-8")
        worktrees.remove(self.repo, "S001")
        self.assertFalse(Path(wt).exists())
        worktrees.remove(self.repo, "S001")           # nothing left: no error

    def test_prune_after_folder_deleted(self):
        import shutil
        wt = worktrees.create(self.repo, "S001")["worktree"]
        shutil.rmtree(wt)
        worktrees.prune(self.repo)
        self.assertEqual(worktrees.list_worktrees(self.repo), [])

    def test_ahead_counts_commits(self):
        wt = worktrees.create(self.repo, "S001")["worktree"]
        self.assertEqual(worktrees.ahead(self.repo, "S001"), 0)
        self.commit_in(wt)
        self.assertEqual(worktrees.ahead(self.repo, "S001"), 1)

    def test_ensure_ignored_without_gitignore_line(self):
        Path(self.repo, ".gitignore").write_text("", encoding="utf-8")
        self.git("commit", "-q", "-am", "no ignore")
        worktrees.create(self.repo, "S001")
        self.assertEqual(self.status(), "")
        self.assertEqual(Path(self.repo, ".gitignore").read_text(encoding="utf-8"), "",
                         "tracked .gitignore stays untouched; the line goes to info/exclude")
        worktrees.ensure_ignored(self.repo)
        excl = Path(self.git("rev-parse", "--git-common-dir"))
        excl = excl if excl.is_absolute() else Path(self.repo, excl)
        self.assertEqual((excl / "info" / "exclude").read_text(encoding="utf-8").count(worktrees.IGNORE_LINE), 1)

    def test_gitignore_line_constant(self):
        self.assertEqual(worktrees.IGNORE_LINE, "/loopster/.worktrees/")


class TestRecover(GitRepo):
    def test_done_handoff_is_left_for_merge(self):
        wt = worktrees.create(self.repo, "S001")["worktree"]
        self.commit_in(wt)
        self.write_handoff(wt, "S001", handoff("S001"))
        got = worktrees.recover(self.repo)
        self.assertEqual(got, [{"step": "S001", "action": "merge", "branch": "loopster/S001", "worktree": wt}])
        self.assertTrue(Path(wt).is_dir())

    def test_stale_with_commits_keeps_branch(self):
        wt = worktrees.create(self.repo, "S001")["worktree"]
        self.commit_in(wt)
        got = worktrees.recover(self.repo, now=1700000000)
        self.assertEqual(got[0]["action"], "stale")
        self.assertEqual(got[0]["branch"], "loopster/stale/S001-1700000000")
        self.assertFalse(Path(wt).exists())
        self.assertIn("loopster/stale/S001-1700000000", self.branches())
        self.assertNotIn("loopster/S001", self.branches())

    def test_stale_without_commits_drops_branch(self):
        wt = worktrees.create(self.repo, "S002")["worktree"]
        self.write_handoff(wt, "S002", handoff("S002", "INCOMPLETE"))
        got = worktrees.recover(self.repo)
        self.assertEqual(got, [{"step": "S002", "action": "removed", "branch": None, "worktree": wt}])
        self.assertNotIn("loopster/S002", self.branches())
        self.assertEqual(self.status(), "")

    def test_live_worker_untouched(self):
        wt = worktrees.create(self.repo, "S001")["worktree"]
        self.assertEqual(worktrees.recover(self.repo, live=["S001"]), [])
        self.assertTrue(Path(wt).is_dir())

    def test_deleted_folder_with_branch_left(self):
        import shutil
        wt = worktrees.create(self.repo, "S001")["worktree"]
        self.commit_in(wt)
        shutil.rmtree(wt)
        got = worktrees.recover(self.repo, now=5)
        self.assertEqual([(g["step"], g["action"], g["branch"]) for g in got],
                         [("S001", "stale", "loopster/stale/S001-5")])

    def test_other_branches_untouched(self):
        self.git("branch", "loopster/conflict/S009")
        self.git("branch", "feature")
        self.assertEqual(worktrees.recover(self.repo), [])
        self.assertTrue({"loopster/conflict/S009", "feature"} <= self.branches())

    def test_kept_blocked_step_keeps_worktree_and_branch(self):
        # kit 4.2 (FEATURES § 14.3): a blocked par step keeps loopster/.worktrees/<id> and loopster/<id> through recovery
        wt = worktrees.create(self.repo, "S001")["worktree"]
        self.commit_in(wt)
        Path(wt, "half.txt").write_text("half\n", encoding="utf-8")
        self.write_handoff(wt, "S001", handoff("S001", "ENV_FAULT"))
        wt2 = worktrees.create(self.repo, "S002")["worktree"]
        got = worktrees.recover(self.repo, keep=["S001"])
        self.assertEqual(got, [{"step": "S001", "action": "kept", "branch": "loopster/S001", "worktree": wt},
                               {"step": "S002", "action": "removed", "branch": None, "worktree": wt2}])
        self.assertTrue(Path(wt, "half.txt").is_file())
        self.assertIn("loopster/S001", self.branches())
        self.assertNotIn("loopster/S002", self.branches())


class TestReuse(GitRepo):
    def test_reuse_returns_the_kept_worktree_and_drops_its_old_handoff(self):
        wt = worktrees.create(self.repo, "S001")["worktree"]
        self.commit_in(wt)
        Path(wt, "half.txt").write_text("half\n", encoding="utf-8")
        self.write_handoff(wt, "S001", handoff("S001", "ENV_FAULT"))
        info = worktrees.create(self.repo, "S001", reuse=True)
        self.assertEqual((info["worktree"], info["branch"], info.get("reused")), (wt, "loopster/S001", True))
        self.assertEqual(info["base"], self.git("rev-parse", "HEAD", cwd=wt))
        self.assertTrue(Path(wt, "half.txt").is_file(), "the step's work stays")
        self.assertFalse(Path(worktrees.handoff_path(wt, "S001")).exists(), "an old handoff is never read again")

    def test_reuse_without_a_worktree_creates_one(self):
        info = worktrees.create(self.repo, "S001", reuse=True)
        self.assertTrue(Path(info["worktree"], "a.txt").is_file())
        self.assertFalse(info.get("reused"))

    def test_without_reuse_an_existing_worktree_is_refused(self):
        worktrees.create(self.repo, "S001")
        with self.assertRaises(worktrees.WorktreeError):
            worktrees.create(self.repo, "S001")

    def test_reuse_and_keep_cli(self):
        wt = worktrees.create(self.repo, "S001")["worktree"]
        code, obj = self.run_cli("recover", "--repo", self.repo, "--keep", "S001", "--json")
        self.assertEqual((code, obj["recovered"][0]["action"]), (common.OK, "kept"))
        code, obj = self.run_cli("create", "--repo", self.repo, "--step", "S001", "--reuse", "--json")
        self.assertEqual((code, obj["worktree"], obj["reused"]), (common.OK, wt, True))

    def run_cli(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = worktrees.main(list(args))
        return code, json.loads(buf.getvalue())


class TestHandoff(unittest.TestCase):
    def test_parse_every_status(self):
        for st in worktrees.STATUSES:
            h = worktrees.parse_handoff(handoff("S041", st, marker=""), "S041")
            self.assertEqual(h["status"], st)
            self.assertTrue(h["progress"].startswith(f"### S041 — {st} — "))

    def test_parse_sections(self):
        h = worktrees.parse_handoff(handoff("S041", "ENV_FAULT", marker="LOOPSTER_ENV_FAULT",
                                            notes="S047: rebuild the web\nS048: also this\n",
                                            queue="- 2026-12-05 · x · p S041 · owner: y · meanwhile: z\n",
                                            probe="python3 -c 'import socket'\n"), "S041")
        self.assertEqual(h["marker"], "LOOPSTER_ENV_FAULT")
        self.assertEqual(h["notes"], [("S047", "rebuild the web"), ("S048", "also this")])
        self.assertEqual(h["owner_queue"], ["- 2026-12-05 · x · p S041 · owner: y · meanwhile: z"])
        self.assertEqual(h["probe"], "python3 -c 'import socket'")
        self.assertTrue(h["progress"].endswith("- Handoff: none"))

    def test_crlf_same(self):
        t = handoff("S041", notes="S047: n\n")
        self.assertEqual(worktrees.parse_handoff(t.replace("\n", "\r\n"), "S041"),
                         worktrees.parse_handoff(t, "S041"))

    def test_invalid(self):
        bad = {
            "unknown status": handoff("S041", "DONE").replace("status: DONE", "status: GREAT"),
            "no status": handoff("S041").replace("status: DONE\n", ""),
            "bad heading": handoff("S041", heading="### S041 - DONE - today"),
            "heading status differs": handoff("S041", heading="### S041 — FAILED — 2026-12-05 10:12 UTC"),
            "wrong id in heading": handoff("S041", heading="### S042 — DONE — 2026-12-05 10:12 UTC"),
            "wrong id in marker": handoff("S041", marker="STEP_DONE S042"),
            "no progress": "status: DONE\nmarker: STEP_DONE S041\n",
            "bad note line": handoff("S041", notes="rebuild everything\n"),
            "unknown section": handoff("S041") + "--- extra\nx\n",
        }
        for why, text in bad.items():
            with self.subTest(why), self.assertRaises(worktrees.HandoffError):
                worktrees.parse_handoff(text, "S041")
        with self.assertRaises(worktrees.HandoffError):
            worktrees.parse_handoff(handoff("S041"), "S042")


class TestRecord(unittest.TestCase):
    def test_done_ticks_appends_notes_queue(self):
        h = worktrees.parse_handoff(handoff("S001", notes="S002: do it differently\nS003: record this\n",
                                            queue="- q1\n- q2\n"), "S001")
        tasks, progress, queue = worktrees.apply_handoff(TASKS, PROGRESS, "# Owner queue\n\n- q1\n", h)
        self.assertIn("- [x] **S001**", tasks)
        self.assertIn("- [ ] **S002**", tasks)
        lines = tasks.split("\n")
        i = lines.index("  - Note from S000: older note")
        self.assertEqual(lines[i + 1], "  - Note from S001: do it differently")
        j = next(k for k, x in enumerate(lines) if x.startswith("- [ ] **S003**"))
        self.assertEqual(lines[j + 1], "  - Note from S001: record this")
        self.assertTrue(progress.startswith(PROGRESS))
        self.assertTrue(progress.endswith("\n\n### S001 — DONE — 2026-12-05 10:12 UTC\n- Did: a\n- Verified: b\n"
                                          "- Commit: c\n- Handoff: none\n"))
        self.assertEqual(queue, "# Owner queue\n\n- q1\n- q2\n")

    def test_incomplete_does_not_tick(self):
        h = worktrees.parse_handoff(handoff("S001", "INCOMPLETE"), "S001")
        tasks, progress, queue = worktrees.apply_handoff(TASKS, PROGRESS, "", h)
        self.assertEqual(tasks, TASKS)
        self.assertIn("### S001 — INCOMPLETE — ", progress)
        self.assertEqual(queue, "")

    def test_note_for_unknown_step_is_reported(self):
        h = worktrees.parse_handoff(handoff("S001", notes="S099: lost\n"), "S001")
        with self.assertRaises(worktrees.HandoffError):
            worktrees.apply_handoff(TASKS, PROGRESS, "", h)

    def test_done_for_ticked_step_refused(self):
        h = worktrees.parse_handoff(handoff("S001"), "S001")
        with self.assertRaises(worktrees.HandoffError):
            worktrees.apply_handoff(TASKS.replace("- [ ] **S001**", "- [x] **S001**"), PROGRESS, "", h)


class TestCli(GitRepo):
    def run_cli(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = worktrees.main(list(argv))
        out = buf.getvalue()
        return code, (json.loads(out) if out.strip().startswith("{") else out)

    def test_create_list_remove(self):
        code, obj = self.run_cli("create", "--repo", self.repo, "--step", "S001", "--json")
        self.assertEqual(code, common.OK)
        self.assertEqual(obj["branch"], "loopster/S001")
        code, obj = self.run_cli("list", "--repo", self.repo, "--json")
        self.assertEqual([w["step"] for w in obj["worktrees"]], ["S001"])
        code, obj = self.run_cli("remove", "--repo", self.repo, "--step", "S001", "--json")
        self.assertEqual(code, common.OK)

    def test_usage_and_refusal(self):
        self.assertEqual(self.run_cli("create", "--repo", self.repo, "--step", "bad", "--json")[0], common.USAGE)
        self.assertEqual(self.run_cli("nope")[0], common.USAGE)
        self.run_cli("create", "--repo", self.repo, "--step", "S001", "--json")
        self.assertEqual(self.run_cli("create", "--repo", self.repo, "--step", "S001", "--json")[0], common.REFUSED)

    def test_handoff_and_record(self):
        wt = worktrees.create(self.repo, "S001")["worktree"]
        self.write_handoff(wt, "S001", handoff("S001", notes="S002: n\n", queue="- q\n"))
        code, obj = self.run_cli("handoff", "--worktree", wt, "--step", "S001", "--json")
        self.assertEqual((code, obj["status"]), (common.OK, "DONE"))
        code, obj = self.run_cli("record", "--repo", self.repo, "--worktree", wt, "--step", "S001", "--json")
        self.assertEqual(code, common.OK)
        self.assertEqual(obj["status"], "DONE")
        self.assertIn("- [x] **S001**", Path(self.repo, "loopster", "TASKS.md").read_text(encoding="utf-8"))
        self.assertEqual(Path(self.repo, "loopster", "OWNER_QUEUE.md").read_text(encoding="utf-8"), "- q\n")
        self.assertEqual(sorted(obj["files"]), ["loopster/OWNER_QUEUE.md", "loopster/PROGRESS.md", "loopster/TASKS.md"])

    def test_invalid_handoff_is_check_failed(self):
        wt = worktrees.create(self.repo, "S001")["worktree"]
        code, obj = self.run_cli("handoff", "--worktree", wt, "--step", "S001", "--json")
        self.assertEqual(code, common.FAILED)
        self.assertFalse(obj["ok"])
        self.write_handoff(wt, "S001", "status: MAYBE\n")
        code, obj = self.run_cli("record", "--repo", self.repo, "--worktree", wt, "--step", "S001", "--json")
        self.assertEqual(code, common.FAILED)
        self.assertEqual(Path(self.repo, "loopster", "TASKS.md").read_text(encoding="utf-8"), TASKS)

    def test_recover_cli(self):
        wt = worktrees.create(self.repo, "S001")["worktree"]
        self.commit_in(wt)
        code, obj = self.run_cli("recover", "--repo", self.repo, "--live", "", "--json")
        self.assertEqual(code, common.OK)
        self.assertEqual(obj["recovered"][0]["action"], "stale")


class TestMergeBack(GitRepo):
    """§ 5.5 (S004): rebase onto the main HEAD, refuse loop-file edits, abort on a conflict, fast-forward, re-queue a
    conflicting step as serial with a runner note, retire a branch that is not merged."""

    def advance_main(self, name="m.txt", text="m\n"):
        Path(self.repo, name).write_text(text, encoding="utf-8")
        self.git("add", name)
        self.git("commit", "-q", "-m", "main moves")

    def test_rebase_then_fast_forward(self):
        wt = worktrees.create(self.repo, "S001")["worktree"]
        self.commit_in(wt, "b.txt")
        self.advance_main()
        got = worktrees.rebase(self.repo, "S001")
        self.assertEqual(got, {"step": "S001", "ok": True, "files": [], "reason": ""})
        self.assertEqual(self.git("rev-parse", "HEAD~1", cwd=wt), self.git("rev-parse", "HEAD"))
        ff = worktrees.fast_forward(self.repo, "S001")
        self.assertTrue(ff["ok"])
        self.assertEqual(ff["sha"], self.git("rev-parse", "HEAD"))
        self.assertTrue(Path(self.repo, "b.txt").is_file() and Path(self.repo, "m.txt").is_file())
        self.assertEqual(self.status(), "")

    def test_forced_conflict_aborts_the_rebase(self):
        wt = worktrees.create(self.repo, "S002")["worktree"]
        self.commit_in(wt, "a.txt", "from S002\n")
        self.advance_main("a.txt", "from main\n")
        got = worktrees.rebase(self.repo, "S002")
        self.assertEqual((got["ok"], got["files"], got["reason"]), (False, ["a.txt"], "conflict"))
        self.assertEqual(self.git("status", "--porcelain", cwd=wt), "", "the rebase must be aborted")
        self.assertFalse(Path(self.git("rev-parse", "--git-path", "rebase-merge", cwd=wt)).exists())
        self.assertEqual(Path(self.repo, "a.txt").read_text(encoding="utf-8"), "from main\n")
        self.assertEqual(worktrees.fast_forward(self.repo, "S002")["ok"], False)

    def test_loop_file_edit_is_refused_before_rebase(self):
        wt = worktrees.create(self.repo, "S001")["worktree"]
        self.commit_in(wt, "loopster/TASKS.md", TASKS + "- [ ] **S009** sneaked in\n")
        head = self.git("rev-parse", "HEAD", cwd=wt)
        got = worktrees.rebase(self.repo, "S001")
        self.assertEqual((got["ok"], got["files"], got["reason"]), (False, ["loopster/TASKS.md"], "loop-files"))
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=wt), head)

    def test_conflict_requeues_serial_with_runner_note(self):
        wt = worktrees.create(self.repo, "S002")["worktree"]
        self.commit_in(wt, "a.txt", "from S002\n")
        got = worktrees.conflict(self.repo, "S002", ["a.txt", "c.txt"])
        self.assertEqual(got["branch"], "loopster/conflict/S002")
        self.assertEqual(got["files"], ["loopster/TASKS.md"])
        self.assertFalse(Path(wt).exists())
        self.assertIn("loopster/conflict/S002", self.branches())
        self.assertNotIn("loopster/S002", self.branches())
        self.assertTrue(Path(self.repo, "loopster", ".state", "serial", "S002").is_file())
        tasks = Path(self.repo, "loopster", "TASKS.md").read_text(encoding="utf-8").split("\n")
        i = tasks.index("  - Note from S000: older note")
        self.assertEqual(tasks[i + 1], "  - Note from runner: merge conflict with a.txt c.txt; re-run alone on the "
                                       "main tree (earlier work on branch loopster/conflict/S002)")
        self.assertTrue(tasks[i + 2].startswith("- [ ] **S003**"))
        # a second conflict of the same step replaces the branch and does not repeat an identical note
        wt = worktrees.create(self.repo, "S002")["worktree"]
        self.commit_in(wt, "a.txt", "again\n")
        got = worktrees.conflict(self.repo, "S002", ["a.txt", "c.txt"])
        self.assertEqual(got["files"], [])
        self.assertEqual(Path(self.repo, "loopster", "TASKS.md").read_text(encoding="utf-8").count("Note from runner"), 1)
        self.assertEqual(self.git("show", "loopster/conflict/S002:a.txt"), "again")

    def test_discard_keeps_work_as_stale(self):
        wt = worktrees.create(self.repo, "S001")["worktree"]
        self.commit_in(wt)
        self.write_handoff(wt, "S001", handoff("S001"))
        got = worktrees.discard(self.repo, "S001", now=7)
        self.assertEqual((got["action"], got["branch"]), ("stale", "loopster/stale/S001-7"))
        self.assertFalse(Path(wt).exists())
        self.assertEqual(worktrees.recover(self.repo), [])

    def test_cli(self):
        cli = TestCli.run_cli
        wt = worktrees.create(self.repo, "S002")["worktree"]
        self.commit_in(wt, "a.txt", "from S002\n")
        self.advance_main("a.txt", "from main\n")
        code, obj = cli(self, "rebase", "--repo", self.repo, "--step", "S002", "--json")
        self.assertEqual((code, obj["reason"], obj["files"]), (common.FAILED, "conflict", ["a.txt"]))
        code, obj = cli(self, "conflict", "--repo", self.repo, "--step", "S002", "--files", "a.txt", "--json")
        self.assertEqual((code, obj["files"]), (common.OK, ["loopster/TASKS.md"]))
        wt = worktrees.create(self.repo, "S001")["worktree"]
        self.commit_in(wt)
        code, obj = cli(self, "rebase", "--repo", self.repo, "--step", "S001", "--json")
        self.assertEqual(code, common.OK)
        code, obj = cli(self, "ff", "--repo", self.repo, "--step", "S001", "--json")
        self.assertEqual((code, obj["sha"]), (common.OK, self.git("rev-parse", "HEAD")))
        code, obj = cli(self, "discard", "--repo", self.repo, "--step", "S001", "--json")
        self.assertEqual((code, obj["action"]), (common.OK, "removed"))


if __name__ == "__main__":
    unittest.main()
