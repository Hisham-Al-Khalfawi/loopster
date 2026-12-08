"""Tests for the undo-step control of kit/controls.py (S033, FEATURES § 4) on fixture repositories.

Each test builds a fixture platform (test_requests.Fixture: a git repo with the kit installed and a small
program), fakes the commits a loop would have made for some steps, and undoes one. No real platform is touched.
"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_requests import KIT, Fixture, git  # noqa: E402
import controls  # noqa: E402
from slowmark import slow  # noqa: E402  (run.py skips it unless --all or --slow)


def A(a, z=0):
    """src/a.py: the first and last lines are far apart, so changes to them merge without conflict."""
    return f"a = {a}\nk1\nk2\nk3\nz = {z}\n"


class UndoFixture(Fixture):
    def setUp(self):
        super().setUp()
        (self.repo / "src").mkdir()
        (self.repo / "src" / "a.py").write_text(A(0), encoding="utf-8")
        (self.repo / "src" / "b.py").write_text("b = 0\n", encoding="utf-8")
        self.commit("chore: base files", ["src/a.py", "src/b.py"])

    def commit(self, msg, paths):
        git(self.repo, "add", "--", *paths)
        git(self.repo, "commit", "-qm", msg, "--", *paths)
        return git(self.repo, "rev-parse", "HEAD")

    def write(self, rel, text):
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def tick(self, sid):
        t = self.tasks.read_text(encoding="utf-8").replace(f"- [ ] **{sid}**", f"- [x] **{sid}**")
        self.tasks.write_text(t, encoding="utf-8")

    def progress(self, line):
        p = self.loop / "PROGRESS.md"
        p.write_text(p.read_text(encoding="utf-8") + line, encoding="utf-8")

    def do_s001(self):
        """S001: two code commits, a handoff commit between them, then done."""
        self.write("src/a.py", A(1))
        self.write("src/new.py", "new = 1\n")
        self.progress("\n### S001 — INCOMPLETE — x\n- half\n")
        self.s1 = [self.commit("feat: half [S001]", ["src/a.py", "src/new.py"])]
        self.s1.append(self.commit("chore(loopster): handoff S001", ["loopster/PROGRESS.md"]))
        self.write("src/a.py", A(2))
        self.tick("S001")
        self.progress("\n### S001 — DONE — x\n- did\n")
        self.s1.append(self.commit("feat: rest [S001]", ["src/a.py", "loopster/TASKS.md", "loopster/PROGRESS.md"]))

    def do_s002(self, path="src/b.py", text="b = 1\n"):
        self.write(path, text)
        self.tick("S002")
        self.progress("\n### S002 — DONE — x\n- did\n")
        return self.commit("feat: two [S002]", [path, "loopster/TASKS.md", "loopster/PROGRESS.md"])

    def state(self):
        wts = git(self.repo, "worktree", "list", "--porcelain")
        return (git(self.repo, "rev-parse", "HEAD"), git(self.repo, "status", "--short"), wts,
                git(self.repo, "for-each-ref"))

    def undo(self, sid, **kw):
        req = controls.make_request(self.loop, "undo-step", dict(step=sid, **kw), source="cli")
        return req, controls.apply_requests(self.loop)

    def assert_refused(self, sid, text, **kw):
        before = self.state()
        with self.assertRaises(controls.ConflictError) as cm:
            controls.make_request(self.loop, "undo-step", dict(step=sid, **kw), source="cli")
        self.assertIn(text, str(cm.exception))
        self.assertEqual(self.state(), before)
        log = (self.loop / ".state" / "controls.log").read_text(encoding="utf-8")
        self.assertIn("rejected", log.splitlines()[-1])
        return cm.exception


class UndoApplyTests(UndoFixture):
    def test_undo_two_code_commits_and_handoff(self):
        self.do_s001()
        attempts = self.loop / ".state" / "attempts"
        attempts.write_text("demo S001 2\ndemo S002 1\n", encoding="utf-8")
        (self.loop / ".state" / "resume-note").write_text("step=S001\n", encoding="utf-8")
        plan = controls.undo_plan(self.loop, "S001")
        self.assertEqual(plan["refusals"], [])
        self.assertEqual([c["sha"] for c in plan["commits"]], [s[:12] for s in reversed(self.s1)])
        self.assertEqual(plan["files"], ["src/a.py", "src/new.py"])
        req, res = self.undo("S001", reason="wrong approach")
        self.assertEqual(res["applied"], 1, res)
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s"), "chore(loopster): owner undo S001 via cli")
        self.assertEqual(git(self.repo, "status", "--short"), "")
        self.assertEqual((self.repo / "src" / "a.py").read_text(encoding="utf-8"), A(0))
        self.assertFalse((self.repo / "src" / "new.py").exists())
        tasks = self.tasks.read_text(encoding="utf-8")
        self.assertIn("- [ ] **S001**", tasks)
        self.assertRegex(tasks, r"\*\*S001\*\*[^\n]*\n  - Note from undo \(\d{4}-\d\d-\d\d, cli\): wrong approach; "
                                r"reverted [0-9a-f]{7,}")
        prog = (self.loop / "PROGRESS.md").read_text(encoding="utf-8")
        self.assertIn("### S001 — INCOMPLETE — x", prog)
        self.assertIn("### S001 — DONE — x", prog)
        self.assertRegex(prog, r"### S001 — UNDONE — \d{4}-\d\d-\d\d")
        self.assertEqual(attempts.read_text(encoding="utf-8"), "demo S002 1\n")
        self.assertFalse((self.loop / ".state" / "resume-note").exists())
        self.assertNotIn("undo-wt", git(self.repo, "worktree", "list"))
        self.assertIn("undo: S001 reverted 3 commits", (self.loop / "loopster.log").read_text(encoding="utf-8"))
        rec = [json.loads(x) for x in (self.loop / "metrics.jsonl").read_text(encoding="utf-8").splitlines()][-1]
        self.assertEqual((rec["kind"], rec["step"], rec["commits"], rec["source"]), ("undo", "S001", 3, "cli"))
        # only code and the three loop files changed in the undo commit
        changed = sorted(git(self.repo, "diff", "--name-only", "HEAD~1", "HEAD").split())
        self.assertEqual(changed, ["loopster/PROGRESS.md", "loopster/TASKS.md", "src/a.py", "src/new.py"])

    def test_plan_matches_apply(self):
        self.do_s001()
        plan = controls.undo_plan(self.loop, "S001")
        self.undo("S001")
        body = git(self.repo, "log", "-1", "--format=%b")
        for c in plan["commits"]:
            self.assertIn(c["sha"][:7], body)
        self.assertEqual(sorted(git(self.repo, "diff", "--name-only", "HEAD~1", "HEAD", "--", "src").split()),
                         plan["files"])

    @slow
    def test_second_undo_reverts_only_new_commits(self):
        self.do_s001()
        self.undo("S001")
        self.write("src/a.py", A(9))
        self.tick("S001")
        new = self.commit("feat: again [S001]", ["src/a.py", "loopster/TASKS.md"])
        plan = controls.undo_plan(self.loop, "S001")
        self.assertEqual([c["sha"] for c in plan["commits"]], [new[:12]])
        _, res = self.undo("S001")
        self.assertEqual(res["applied"], 1, res)
        self.assertEqual((self.repo / "src" / "a.py").read_text(encoding="utf-8"), A(0))

    def test_force_overrides_later_step_and_inserted_done(self):
        self.do_s001()
        self.do_s002(path="src/a.py", text=A(2, 1))
        self.assert_refused("S001", "S002")
        _, res = self.undo("S001", force=True)
        self.assertEqual(res["applied"], 1, res)
        self.assertIn("- [x] **S002**", self.tasks.read_text(encoding="utf-8"))

    def test_conflict_refused_tree_untouched(self):
        self.do_s001()
        self.write("src/a.py", A(3))
        self.commit("chore: owner edit", ["src/a.py"])
        req = controls.make_request(self.loop, "undo-step", {"step": "S001"}, source="cli")
        before = self.state()
        res = controls.apply_requests(self.loop)
        self.assertEqual(res["failed"], 1, res)
        self.assertIn("conflict", res["results"][0]["info"])
        self.assertEqual(self.state(), before)
        self.assertTrue((self.loop / ".state" / "requests" / "failed" / (req["id"] + ".json")).is_file())

    @slow
    def test_cli_plan_and_refusal_exit_codes(self):
        self.do_s001()
        cli = [sys.executable, "-B", str(KIT / "controls.py"), "--loop-dir", str(self.loop)]
        r = subprocess.run(cli + ["undo-plan", "--step", "S001", "--json"], capture_output=True, text=True,
                           env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["step"], "S001")
        r = subprocess.run(cli + ["request", "undo-step", "--step", "S002"], capture_output=True, text=True,
                           env=self.env)
        self.assertEqual(r.returncode, 3, r.stderr)
        r = subprocess.run(cli + ["request", "undo-step", "--step", "S001", "--reason", "x", "--force"],
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("- [ ] **S001**", self.tasks.read_text(encoding="utf-8"))


class UndoRefusalTests(UndoFixture):
    def test_1_not_done(self):
        self.assert_refused("S002", "not done")
        self.assert_refused("S999", "no step S999")

    def test_2_running(self):
        self.do_s001()
        (self.loop / ".state" / "current").write_text("program=demo\nstep=S001\n", encoding="utf-8")
        self.assert_refused("S001", "running")
        (self.loop / ".state" / "current").unlink()
        (self.loop / ".state" / "workers").mkdir()
        (self.loop / ".state" / "workers" / "w1").write_text("step=S001\n", encoding="utf-8")
        self.assert_refused("S001", "running")

    def test_3_dirty(self):
        self.do_s001()
        self.write("src/b.py", "dirty\n")
        self.assert_refused("S001", "uncommitted")
        git(self.repo, "checkout", "--", "src/b.py")
        self.write("stray.txt", "x\n")
        self.assert_refused("S001", "uncommitted")

    def test_4_loop_files_only(self):
        self.tick("S001")
        self.commit("chore: tick [S001]", ["loopster/TASKS.md"])
        self.assert_refused("S001", "changed code")

    def test_5_merge_commit(self):
        git(self.repo, "checkout", "-qb", "side")
        self.write("src/b.py", "b = 5\n")
        self.commit("side", ["src/b.py"])
        git(self.repo, "checkout", "-q", "-")
        git(self.repo, "merge", "-q", "--no-ff", "--no-commit", "side")
        self.tick("S001")
        git(self.repo, "add", "loopster/TASKS.md")
        git(self.repo, "commit", "-qm", "merge side [S001]")
        self.assert_refused("S001", "merge commit")

    def test_6_later_step_same_file(self):
        self.do_s001()
        self.do_s002(path="src/a.py", text=A(2, 1))
        e = self.assert_refused("S001", "S002")
        self.assertIn("src/a.py", str(e))
        self.assertIn("--force", str(e))

    def test_6_later_step_other_file_ok(self):
        self.do_s001()
        self.do_s002()
        self.assertEqual(controls.undo_plan(self.loop, "S001")["refusals"], [])

    def test_7_inserted_step_done(self):
        t = self.tasks.read_text(encoding="utf-8").replace("- [ ] **S002**", "- [ ] **S001a** {rung:opus-medium est:5m tok:1M} "
                                                            "ins. Verify: true\n- [ ] **S002**")
        self.tasks.write_text(t, encoding="utf-8")
        self.write("src/a.py", A(1))
        self.tick("S001")
        self.commit("feat: one [S001]", ["src/a.py", "loopster/TASKS.md"])
        plan = controls.undo_plan(self.loop, "S001")
        self.assertEqual(plan["inserted"], ["S001a"])
        self.assertEqual(plan["refusals"], [])
        self.tick("S001a")
        self.commit("chore: tick", ["loopster/TASKS.md"])
        self.assert_refused("S001", "S001a")
        _, res = self.undo("S001", force=True)
        self.assertEqual(res["applied"], 1, res)
        self.assertIn("S001a", self.tasks.read_text(encoding="utf-8").split("**S001**")[1].split("\n- [")[0])

    def test_other_program_commits_ignored(self):
        """A commit of an earlier program with the same id is outside the range."""
        self.write("src/b.py", "b = old\n")
        self.commit("feat: old program [S001]", ["src/b.py"])
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "chore(loopster): start program demo")
        self.write("src/a.py", A(1))
        self.tick("S001")
        new = self.commit("feat: one [S001]", ["src/a.py", "loopster/TASKS.md"])
        self.assertEqual([c["sha"] for c in controls.undo_plan(self.loop, "S001")["commits"]], [new[:12]])


if __name__ == "__main__":
    unittest.main()
