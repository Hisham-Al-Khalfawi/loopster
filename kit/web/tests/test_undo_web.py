"""Undo step in the web (S034, FEATURES § 4.5): GET /api/undo-plan lists the dry run; POST /api/action undo-step
needs the token, the typed step id and a done step; it is applied at once when no runner is active."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_controls_api as T  # noqa: E402

git = T.git


class UndoWebTest(T.ControlsApiBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        repo = cls.new
        (repo / "code.txt").write_text("step one\n", encoding="utf-8")
        git(repo, "add", "code.txt")
        git(repo, "commit", "-qm", "feat(demo): step one [S001]")
        tasks = repo / "loopster" / "TASKS.md"
        tasks.write_text(tasks.read_text(encoding="utf-8").replace("- [ ] **S001**", "- [x] **S001**", 1), encoding="utf-8")
        git(repo, "add", "loopster/TASKS.md")
        git(repo, "commit", "-qm", "chore(loopster): tick S001 [S001]")

    def plan(self, pid, step):
        return self.request("GET", "/api/undo-plan?p=%s&step=%s" % (pid, step))

    def test_1_plan_lists_commits_and_files(self):
        code, r = self.plan(self.pid_new, "S001")
        self.assertEqual(code, 200, r)
        self.assertEqual(r["step"], "S001")
        self.assertEqual([c["subject"] for c in r["commits"]],
                         ["chore(loopster): tick S001 [S001]", "feat(demo): step one [S001]"])
        self.assertEqual(r["files"], ["code.txt"])
        self.assertEqual(r["refusals"], [])
        code, r = self.plan(self.pid_new, "S002")
        self.assertEqual(code, 200, r)
        self.assertIn(1, [x["n"] for x in r["refusals"]])

    def test_2_plan_rejects_bad_step_and_old_kit(self):
        code, r = self.plan(self.pid_new, "S1;rm")
        self.assertEqual(code, 400)
        code, r = self.plan(self.pid_old, "S001")
        self.assertEqual(code, 409, r)

    def test_3_post_needs_token_and_confirm(self):
        code, _ = self.request("POST", "/api/action", {"p": self.pid_new, "action": "undo-step",
                                                       "args": {"step": "S001"}, "confirm": "S001"}, token=None)
        self.assertEqual(code, 401)
        code, r = self.action(self.pid_new, "undo-step", {"step": "S001"})
        self.assertEqual((code, r["field"]), (400, "confirm"))
        code, r = self.action(self.pid_new, "undo-step", {"step": "S001", "force": "yes"}, confirm="S001")
        self.assertEqual((code, r["field"]), (400, "force"))
        code, r = self.action(self.pid_new, "undo-step", {"step": "S002"}, confirm="S002")
        self.assertEqual(code, 409, r)
        self.assertIn("S002", r["error"])
        self.assertIn("- [x] **S001**", (self.new / "loopster" / "TASKS.md").read_text(encoding="utf-8"))

    def test_4_post_applies_undo(self):
        code, r = self.action(self.pid_new, "undo-step", {"step": "S001", "reason": "wrong approach"},
                              confirm="S001")
        self.assertEqual(code, 200, r)
        self.assertEqual(r["result"], "applied")
        self.assertIn("- [ ] **S001**", (self.new / "loopster" / "TASKS.md").read_text(encoding="utf-8"))
        self.assertFalse((self.new / "code.txt").exists())
        self.assertEqual(git(self.new, "log", "-1", "--format=%s"), "chore(loopster): owner undo S001 via web")
        self.assertIn("### S001 — UNDONE", (self.new / "loopster" / "PROGRESS.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
