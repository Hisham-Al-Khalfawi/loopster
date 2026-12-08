"""engine/migrate.py: a 4.x platform's folder moves to loopster/ (RENAME.md § 6.1). names: old"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "engine"))
import migrate  # noqa: E402


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo)] + list(args), capture_output=True, text=True, check=True).stdout


def write(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


class MigrateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "app"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        git(self.repo, "config", "user.email", "t@example.invalid")
        git(self.repo, "config", "user.name", "t")
        old = self.repo / "loop"
        write(old / "KIT_VERSION", "4.8.0\n")
        write(old / "run_loop.sh", "#!/bin/sh\n")
        write(old / "loop_os.py", "\n")
        write(old / "TASKS.md", "- [x] **S001** one. Verify: true\n")
        write(old / "RULES.md", "# rules\n")
        write(old / "archive" / "p1" / "TASKS.md", "# archived\n")
        write(old / "models.conf", "LOOP_TZ=UTC\nLOOPSTER_TESTS=full\nLOOP_TESTS=fast  # kept: the new key wins\n")
        write(self.repo / ".gitignore", "# --- autonomous loop runtime files ---\n/loop/*.log\n/loop/.state/\n"
                                        "build/loop/cache\n")
        write(self.repo / ".gitattributes", "# loop-kit: loop files are LF on every OS\nloop/** text eol=lf\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "4.8")
        git(self.repo, "branch", "loop/parked/S002")
        write(old / "loop.log", "old line\n")
        write(old / ".state" / "controls.json", json.dumps(
            {"version": 1, "updated": 0, "values": {"LOOP_PAUSE_ALERT": "on"}, "overrides": {}}))
        write(old / "queue" / "001-next.md", "# queued\n")

    def tearDown(self):
        self.tmp.cleanup()

    def run_cmd(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = migrate.main(list(argv) + ["--repo", str(self.repo)])
        return rc, out.getvalue() + err.getvalue()

    def test_needed_pre_post(self):
        self.assertEqual(self.run_cmd("needed")[0], 0)
        rc, out = self.run_cmd("pre")
        self.assertEqual(rc, 0, out)
        new = self.repo / "loopster"
        self.assertFalse((self.repo / "loop").exists())
        self.assertEqual((new / "TASKS.md").read_text(), "- [x] **S001** one. Verify: true\n")
        self.assertEqual((new / "queue" / "001-next.md").read_text(), "# queued\n")
        self.assertFalse((new / "run_loop.sh").exists())
        self.assertFalse((new / "loop_os.py").exists())
        self.assertEqual((new / "loopster.log").read_text(), "old line\n")
        conf = (new / "models.conf").read_text()
        self.assertIn("LOOPSTER_TZ=UTC\n", conf)
        self.assertIn("LOOP_TESTS=fast  # kept", conf)
        self.assertEqual(json.loads((new / ".state" / "controls.json").read_text())["values"],
                         {"LOOPSTER_PAUSE_ALERT": "on"})
        gi = (self.repo / ".gitignore").read_text().splitlines()
        self.assertEqual(gi, ["# --- Loopster runtime files ---", "/loopster/*.log", "/loopster/.state/",
                              "build/loop/cache", "/loop"])
        self.assertIn("build/loopster/cache", (new / "OWNER_QUEUE.md").read_text())
        self.assertEqual((self.repo / ".gitattributes").read_text(),
                         "# loopster: Loopster files are LF on every OS\nloopster/** text eol=lf\n")
        self.assertTrue(git(self.repo, "branch", "--list", "loopster/parked/S002").strip())
        staged = git(self.repo, "diff", "--cached", "--name-status", "-M")
        self.assertIn("loopster/archive/p1/TASKS.md", staged)
        self.assertNotIn("loop/archive", git(self.repo, "ls-files"))
        # a second pre changes nothing; post makes the link and finishes
        self.assertEqual(self.run_cmd("pre")[0], 0)
        self.assertEqual(self.run_cmd("post")[0], 0)
        self.assertTrue(migrate.is_link(self.repo / "loop"))
        self.assertEqual((self.repo / "loop" / "TASKS.md").read_text(), (new / "TASKS.md").read_text())
        self.assertEqual(self.run_cmd("needed")[0], 1)
        st = json.loads((new / ".state" / "migration.json").read_text())
        self.assertTrue(st["finished"])
        self.assertEqual(st["from"], "4.8.0")

    def test_dirty_moved_file_stops(self):
        write(self.repo / "loop" / "RULES.md", "# changed\n")
        rc, out = self.run_cmd("pre")
        self.assertEqual(rc, 5)
        self.assertIn("loop/RULES.md", out)
        self.assertTrue((self.repo / "loop" / "run_loop.sh").exists())
        self.assertFalse((self.repo / "loopster").exists())

    def test_own_files_may_be_dirty(self):
        write(self.repo / "loop" / "TASKS.md", "- [x] **S001** one. Verify: true\n- [ ] **S002** two\n")
        self.assertEqual(self.run_cmd("pre")[0], 0)
        self.assertIn("S002", (self.repo / "loopster" / "TASKS.md").read_text())

    def test_clone_leftovers_merge(self):
        # a clone that pulled the move: loopster/ tracked, loop/ holds runtime files only
        self.assertEqual(self.run_cmd("pre")[0], 0)
        git(self.repo, "commit", "-qm", "move")
        write(self.repo / "loopster" / "runner.sh", "#!/bin/sh\n")
        (self.repo / "loopster" / ".state" / "migration.json").unlink()
        write(self.repo / "loop" / ".state" / "attempts", "S001=1\n")
        write(self.repo / "loop" / "fresh.log", "x\n")
        self.assertEqual(self.run_cmd("needed")[0], 0)
        self.assertEqual(self.run_cmd("pre")[0], 0)
        self.assertFalse((self.repo / "loop").exists())
        self.assertEqual((self.repo / "loopster" / ".state" / "attempts").read_text(), "S001=1\n")
        self.assertTrue((self.repo / "loopster" / "fresh.log").exists())

    def test_needed_without_kit_version(self):
        """A 4.x folder installed without KIT_VERSION (a kit run from its source tree, or an older one) is still
        a platform: recognised by its runner script, never left beside a new empty loopster/ folder."""
        (self.repo / "loop" / "KIT_VERSION").unlink()  # names: old
        self.assertIn("run_loop.sh", migrate.needed(self.repo))  # names: old
        (self.repo / "loop" / "run_loop.sh").unlink()  # names: old
        write(self.repo / "loop" / "run_loop.ps1", "\n")  # names: old
        self.assertIn("run_loop.ps1", migrate.needed(self.repo))  # names: old

    def test_not_a_platform(self):
        # a project folder that happens to be called loop/ is never touched
        other = Path(self.tmp.name) / "other"
        write(other / "loop" / "main.c", "int main(){}\n")
        write(other / "loopster" / "runner.sh", "#!/bin/sh\n")
        git(other, "init", "-q")
        self.assertEqual(migrate.needed(other), "")


if __name__ == "__main__":
    unittest.main()
