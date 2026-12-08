"""Parking kit/engine/parking.py (FEATURES § 14.3; S008), in temporary git repositories: park commits exactly a
step's attempt files (staged and unstaged changes, new files, deletions, a staged rename) to loopster/parked/<id> without
moving HEAD, verifies the commit and only then cleans those paths; foreign (baseline) files, loopster/ files, ignored files
and nested repositories are left alone; unpark brings the files back (as they were, or by a clean three-way merge),
all or nothing; a conflict keeps the branch, writes nothing and adds the runner's note under the step; drop and list;
the CLI and its exit codes."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT / "engine"))
import parking as pk  # noqa: E402

PROG = "loop-kit-demo"
LINES = "".join(f"line {i}\n" for i in range(1, 11))
TASKS = f"""<!-- program: {PROG} -->
# Tasks

## T1 — one

- [x] **S009** {{rung:sonnet-high est:5m tok:1M}} ninth. Verify: true
- [ ] **S010** {{rung:sonnet-high est:5m tok:1M after:S009}} tenth. Verify: true
- [ ] **S011** {{rung:sonnet-high est:5m tok:1M par}} eleventh. Verify: true
"""


def git(repo, *args, check=True):
    p = subprocess.run(["git", "-C", str(repo)] + list(args), capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if check and p.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {p.stderr.strip()}")
    return p.stdout


def write(repo, rel, text):
    p = Path(repo) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")


def read(repo, rel):
    return (Path(repo) / rel).read_text(encoding="utf-8")


def status(repo):
    """{path: XY} of `git status` (renames as their new path)."""
    out, res, skip = git(repo, "status", "--porcelain=v1", "-z", "--untracked-files=all"), {}, False
    for f in out.split("\0"):
        if skip or not f:
            skip = False
            continue
        res[f[3:]] = f[:2]
        skip = "R" in f[:2]
    return res


def baseline(repo, step, program=PROG):
    """loopster/.state/baseline.dirty as the runner's baseline_ensure writes it (lib.sh dirty_snapshot)."""
    lines = [f"# program={program} step={step}", "# started=1"]
    for path, xy in status(repo).items():
        if path in ("loopster/TASKS.md", "loopster/PROGRESS.md") or path.startswith("loopster/archive/"):
            continue
        h = git(repo, "hash-object", "--", path, check=False).strip() or "-"
        lines.append(f"{h} {xy} {path}")
    write(repo, "loopster/.state/baseline.dirty", "\n".join(lines) + "\n")


def commit(repo, subject, **files):
    for rel, text in files.items():
        write(repo, rel, text)
        git(repo, "add", "--", rel)
    git(repo, "commit", "-q", "-m", subject)


class Base(unittest.TestCase):
    def setUp(self):
        self.repo = Path(tempfile.mkdtemp(prefix="parking."))
        self.addCleanup(shutil.rmtree, self.repo, True)
        r = self.repo
        git(r, "init", "-q")
        git(r, "symbolic-ref", "HEAD", "refs/heads/main")
        for k, v in (("user.name", "Test"), ("user.email", "test@example.invalid"), ("commit.gpgsign", "false"),
                     ("core.autocrlf", "false")):
            git(r, "config", k, v)
        write(r, ".gitignore", "*.o\nloopster/.state/\n")
        for rel, text in (("a.txt", LINES), ("b.txt", "bee\n"), ("c.txt", "sea\n"), ("gone.txt", "gone\n"),
                          ("ren_src.txt", "moving\n"), ("owner.txt", "owner\n"), ("other.txt", "other\n"),
                          ("loopster/TASKS.md", TASKS), ("loopster/PROGRESS.md", "# progress\n")):
            write(r, rel, text)
        git(r, "add", "-A")
        git(r, "commit", "-q", "-m", "init")
        self.head = git(r, "rev-parse", "HEAD").strip()

    def park(self, step="S010", **kw):
        kw.setdefault("kind", "probe")
        kw.setdefault("reason", "probe `pg_isready` exited 2")
        return pk.park(str(self.repo), step, now=kw.pop("now", 5000), **kw)

    def unpark(self, step="S010", **kw):
        return pk.unpark(str(self.repo), step, now=kw.pop("now", 6000), date="2026-12-06", program=PROG, **kw)

    def branch_file(self, rel, step="S010"):
        p = subprocess.run(["git", "-C", str(self.repo), "show", f"loopster/parked/{step}:{rel}"], capture_output=True,
                           text=True)
        return p.stdout if p.returncode == 0 else None

    def branches(self):
        return sorted(git(self.repo, "for-each-ref", "--format=%(refname:short)", "refs/heads/loopster/").split())

    def dirty_attempt(self):
        """The owner's file dirty before the step, then the step's own work of every kind."""
        r = self.repo
        write(r, "owner.txt", "owner edit\n")
        baseline(r, "S010")
        write(r, "a.txt", LINES.replace("line 2\n", "line 2 step\n"))
        git(r, "add", "a.txt")                                       # staged change
        write(r, "b.txt", "bee step\n")                              # unstaged change
        (r / "gone.txt").unlink()                                    # unstaged deletion
        git(r, "rm", "-q", "c.txt")                                  # staged deletion
        git(r, "mv", "ren_src.txt", "ren_dst.txt")                   # staged rename
        write(r, "newdir/sub/new.txt", "new\n")                      # new file in new directories
        write(r, "newdir/build.o", "ignored\n")                      # ignored: never touched
        write(r, "loopster/PROGRESS.md", "# progress\nentry\n")          # loop file: never parked
        write(r, "owner.txt", "owner edit again\n")                  # foreign file changed during the attempt


class ParkTest(Base):
    def test_park_commits_attempt_files_without_moving_head_then_cleans(self):
        r = self.repo
        self.dirty_attempt()
        res = self.park()
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["status"], "parked")
        want = ["a.txt", "b.txt", "c.txt", "gone.txt", "newdir/sub/new.txt", "ren_dst.txt", "ren_src.txt"]
        self.assertEqual(res["files"], want)
        self.assertEqual(res["ref"], "loopster/parked/S010")
        self.assertEqual(res["base"], self.head)
        self.assertEqual(sorted(res["deleted"]), ["c.txt", "gone.txt", "ren_src.txt"])
        # HEAD and the checked-out branch did not move
        self.assertEqual(git(r, "rev-parse", "HEAD").strip(), self.head)
        self.assertEqual(git(r, "symbolic-ref", "--short", "HEAD").strip(), "main")
        # the commit: parent HEAD, subject without [id], body
        self.assertEqual(git(r, "rev-parse", "loopster/parked/S010^").strip(), self.head)
        self.assertEqual(git(r, "rev-parse", "loopster/parked/S010").strip(), res["sha"])
        msg = git(r, "log", "-1", "--format=%B", "loopster/parked/S010")
        self.assertTrue(msg.startswith("chore(loopster): park S010\n"), msg)
        self.assertIn("Blocked: probe: probe `pg_isready` exited 2", msg)
        self.assertIn(f"Base: {self.head}", msg)
        self.assertIn("Files: " + ", ".join(want), msg)
        # its content: the step's work, nothing else
        self.assertEqual(self.branch_file("a.txt"), LINES.replace("line 2\n", "line 2 step\n"))
        self.assertEqual(self.branch_file("b.txt"), "bee step\n")
        self.assertEqual(self.branch_file("newdir/sub/new.txt"), "new\n")
        self.assertEqual(self.branch_file("ren_dst.txt"), "moving\n")
        for gone in ("c.txt", "gone.txt", "ren_src.txt", "newdir/build.o"):
            self.assertIsNone(self.branch_file(gone), gone)
        self.assertEqual(self.branch_file("owner.txt"), "owner\n")
        self.assertEqual(self.branch_file("loopster/PROGRESS.md"), "# progress\n")
        # the tree: only the foreign file and the loop file stay dirty, with their content
        self.assertEqual(status(r), {"owner.txt": " M", "loopster/PROGRESS.md": " M"})
        self.assertEqual(read(r, "owner.txt"), "owner edit again\n")
        self.assertEqual(read(r, "loopster/PROGRESS.md"), "# progress\nentry\n")
        self.assertEqual(read(r, "a.txt"), LINES)
        self.assertEqual(read(r, "ren_src.txt"), "moving\n")
        self.assertFalse((r / "ren_dst.txt").exists())
        self.assertFalse((r / "newdir" / "sub").exists())            # the empty directory the step created
        self.assertEqual(read(r, "newdir/build.o"), "ignored\n")      # ignored file kept (so newdir stays)

    def test_nothing_to_park(self):
        write(self.repo, "owner.txt", "owner edit\n")
        baseline(self.repo, "S010dx")
        write(self.repo, "loopster/PROGRESS.md", "# progress\nx\n")
        res = self.park("S010dx")
        self.assertTrue(res["ok"])
        self.assertEqual(res["status"], "nothing")
        self.assertEqual(self.branches(), [])
        self.assertEqual(status(self.repo), {"owner.txt": " M", "loopster/PROGRESS.md": " M"})

    def test_diagnose_step_parks_under_its_own_id(self):
        baseline(self.repo, "S010dx")
        write(self.repo, "b.txt", "dx\n")
        res = self.park("S010dx")
        self.assertEqual(res["ref"], "loopster/parked/S010dx")
        self.assertEqual(self.branch_file("b.txt", "S010dx"), "dx\n")
        self.assertEqual(status(self.repo), {})

    def test_fail_closed_on_another_steps_baseline(self):
        baseline(self.repo, "S009")
        write(self.repo, "b.txt", "step\n")
        res = self.park()
        self.assertFalse(res["ok"])
        self.assertIn("baseline", res["reason"])
        self.assertEqual(self.branches(), [])
        self.assertEqual(read(self.repo, "b.txt"), "step\n")

    def test_diagnose_step_parks_on_its_steps_baseline(self):
        # the runner's baseline of S010dx is S010's (baseline_ensure "${next_step%dx}"); it parks under S010dx
        baseline(self.repo, "S010")
        write(self.repo, "b.txt", "dx\n")
        res = self.park(step="S010dx")
        self.assertEqual((res["status"], res["ref"], res["files"]), ("parked", "loopster/parked/S010dx", ["b.txt"]))
        self.assertEqual(self.branch_file("b.txt", step="S010dx"), "dx\n")

    def test_fail_closed_without_baseline(self):
        write(self.repo, "b.txt", "step\n")
        res = self.park()
        self.assertFalse(res["ok"])
        self.assertEqual(read(self.repo, "b.txt"), "step\n")

    def test_nested_repository_is_left_in_place(self):
        baseline(self.repo, "S010")
        nested = self.repo / "nested"
        nested.mkdir()
        git(nested, "init", "-q")
        write(nested, "x.txt", "x\n")
        write(self.repo, "b.txt", "step\n")
        res = self.park()
        self.assertEqual(res["files"], ["b.txt"])
        self.assertEqual([s["path"] for s in res["skipped"]], ["nested/"])
        self.assertEqual(read(nested, "x.txt"), "x\n")

    def test_owner_queue_outside_loop_is_never_parked(self):
        baseline(self.repo, "S010")
        write(self.repo, "OWNER.md", "- line\n")
        write(self.repo, "b.txt", "step\n")
        res = self.park(owner_queue="OWNER.md")
        self.assertEqual(res["files"], ["b.txt"])
        self.assertEqual(read(self.repo, "OWNER.md"), "- line\n")


class UnparkTest(Base):
    def test_restore_after_another_step_committed(self):
        r = self.repo
        self.dirty_attempt()
        self.park()
        commit(r, "feat: other work [S011]", **{"other.txt": "other changed\n"})
        baseline(r, "S010")                                          # the step's new baseline, before unpark
        res = self.unpark()
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["status"], "restored")
        self.assertEqual(sorted(res["files"]), ["a.txt", "b.txt", "c.txt", "gone.txt", "newdir/sub/new.txt",
                                                "ren_dst.txt", "ren_src.txt"])
        self.assertEqual(read(r, "a.txt"), LINES.replace("line 2\n", "line 2 step\n"))
        self.assertEqual(read(r, "b.txt"), "bee step\n")
        self.assertEqual(read(r, "newdir/sub/new.txt"), "new\n")
        self.assertEqual(read(r, "ren_dst.txt"), "moving\n")
        for gone in ("c.txt", "gone.txt", "ren_src.txt"):
            self.assertFalse((r / gone).exists(), gone)
        st = status(r)
        self.assertEqual(st["a.txt"], " M")                         # unstaged
        self.assertEqual(st["c.txt"], " D")
        self.assertEqual(st["newdir/sub/new.txt"], "??")             # untracked
        self.assertEqual(st["owner.txt"], " M")
        self.assertEqual(read(r, "owner.txt"), "owner edit again\n")  # foreign file untouched throughout
        self.assertEqual(read(r, "other.txt"), "other changed\n")
        self.assertEqual(self.branches(), ["loopster/parked/S010"])      # stays until the step is done
        self.assertEqual(self.unpark()["status"], "already")         # the next attempt does not restore again
        self.assertEqual(pk.drop(str(r), "S010")["status"], "removed")
        self.assertEqual(self.branches(), [])

    def test_none_without_a_branch(self):
        self.assertEqual(self.unpark()["status"], "none")

    def test_three_way_merge_when_head_changed_the_file(self):
        r = self.repo
        baseline(r, "S010")
        write(r, "a.txt", LINES.replace("line 2\n", "line 2 step\n"))
        self.park()
        commit(r, "fix: later [S011]", **{"a.txt": LINES.replace("line 9\n", "line 9 head\n")})
        res = self.unpark()
        self.assertEqual(res["status"], "restored", res)
        self.assertEqual(res["merged"], ["a.txt"])
        self.assertEqual(read(r, "a.txt"), LINES.replace("line 2\n", "line 2 step\n").replace("line 9\n", "line 9 head\n"))

    def test_conflict_writes_nothing_keeps_branch_and_notes_the_step(self):
        r = self.repo
        baseline(r, "S010")
        write(r, "a.txt", LINES.replace("line 2\n", "line 2 step\n"))
        write(r, "b.txt", "bee step\n")
        parked = self.park()
        commit(r, "fix: same line [S011]", **{"a.txt": LINES.replace("line 2\n", "line 2 head\n")})
        res = self.unpark(tasks="loopster/TASKS.md")
        self.assertFalse(res["ok"])
        self.assertEqual(res["status"], "conflict")
        self.assertEqual(res["conflicts"], ["a.txt"])
        self.assertEqual(read(r, "b.txt"), "bee\n")                  # all or nothing: b.txt not restored either
        self.assertEqual(read(r, "a.txt"), LINES.replace("line 2\n", "line 2 head\n"))
        self.assertEqual(self.branches(), ["loopster/parked/S010"])
        note = (f"  - Note from runner (2026-12-06): parked work conflicts with a.txt (changed since by S011); it is "
                f"kept on branch loopster/parked/S010 (git diff {parked['base'][:12]} loopster/parked/S010); this attempt "
                f"starts clean")
        self.assertEqual(res["note"], note)
        lines = read(r, "loopster/TASKS.md").split("\n")
        i = next(n for n, x in enumerate(lines) if x.startswith("- [ ] **S010**"))
        self.assertEqual(lines[i + 1], note)
        self.assertEqual(res["files"], ["loopster/TASKS.md"])
        self.assertEqual(res["owner_queue"], f"- 2026-12-06 · parked work of S010 not restored · {PROG} S010 · owner: "
                         "compare branch loopster/parked/S010 with the step's result, then delete it (git branch -D "
                         "loopster/parked/S010) · meanwhile: the step ran from a clean tree")
        # later attempts do not try again (no second note); the branch is the owner's to compare
        again = self.unpark(tasks="loopster/TASKS.md")
        self.assertEqual(again["status"], "kept")
        self.assertEqual(read(r, "loopster/TASKS.md").count("Note from runner"), 1)
        self.assertEqual(pk.drop(str(r), "S010")["status"], "kept")
        # the step is blocked again with new work: the kept branch is renamed first, never replaced
        baseline(r, "S010")
        write(r, "b.txt", "second try\n")
        res2 = self.park(now=7000)
        self.assertEqual(res2["renamed"], "loopster/parked/S010-7000")
        self.assertEqual(self.branches(), ["loopster/parked/S010", "loopster/parked/S010-7000"])
        self.assertEqual(git(r, "rev-parse", "loopster/parked/S010-7000").strip(), parked["sha"])

    def test_conflict_when_the_path_is_dirty_now(self):
        r = self.repo
        baseline(r, "S010")
        write(r, "b.txt", "bee step\n")
        self.park()
        write(r, "b.txt", "someone else\n")
        res = self.unpark()
        self.assertEqual(res["status"], "conflict")
        self.assertEqual(res["conflicts"], ["b.txt"])
        self.assertEqual(read(r, "b.txt"), "someone else\n")

    @unittest.skipIf(os.name == "nt", "symlinks and the executable bit are POSIX here")
    def test_odd_names_symlink_and_executable_bit_round_trip(self):
        r = self.repo
        baseline(r, "S010")
        write(r, "we ird*[x].txt", "odd\n")
        write(r, "run.sh", "#!/bin/sh\n")
        os.chmod(r / "run.sh", 0o755)
        os.symlink("b.txt", r / "link")
        res = self.park()
        self.assertEqual(res["files"], ["link", "run.sh", "we ird*[x].txt"])
        self.assertEqual(status(r), {})
        res = self.unpark()
        self.assertEqual(res["status"], "restored", res)
        self.assertEqual(read(r, "we ird*[x].txt"), "odd\n")
        self.assertTrue(os.access(r / "run.sh", os.X_OK))
        self.assertEqual(os.readlink(r / "link"), "b.txt")
        self.assertEqual(set(status(r).values()), {"??"})

    def test_park_again_after_restore_replaces_the_branch(self):
        r = self.repo
        baseline(r, "S010")
        write(r, "b.txt", "bee step\n")
        self.park()
        baseline(r, "S010")
        self.unpark()
        write(r, "c.txt", "sea step\n")
        res = self.park(now=8000)
        self.assertIsNone(res["renamed"])
        self.assertEqual(self.branches(), ["loopster/parked/S010"])
        self.assertEqual(res["files"], ["b.txt", "c.txt"])
        self.assertEqual(self.branch_file("b.txt"), "bee step\n")
        self.assertEqual(self.unpark(now=9000)["status"], "restored")


class CliTest(Base):
    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = pk.main(list(args))
        return rc, out.getvalue(), err.getvalue()

    def test_park_unpark_list_drop_json(self):
        baseline(self.repo, "S010")
        write(self.repo, "b.txt", "bee step\n")
        rc, out, _ = self.cli("park", "--repo", str(self.repo), "--step", "S010", "--kind", "probe", "--reason", "r",
                              "--json")
        self.assertEqual(rc, 0)
        data = json.loads(out)
        self.assertEqual((data["status"], data["files"]), ("parked", ["b.txt"]))
        rc, out, _ = self.cli("list", "--repo", str(self.repo))
        self.assertEqual(rc, 0)
        self.assertTrue(out.startswith("loopster/parked/S010 "), out)
        rc, out, _ = self.cli("unpark", "--repo", str(self.repo), "--step", "S010")
        self.assertEqual((rc, out.strip()), (0, "restored 1"))
        rc, out, _ = self.cli("drop", "--repo", str(self.repo), "--step", "S010")
        self.assertEqual((rc, out.strip()), (0, "removed"))

    def test_text_output_of_park(self):
        baseline(self.repo, "S010")
        write(self.repo, "b.txt", "bee step\n")
        rc, out, _ = self.cli("park", "--repo", str(self.repo), "--step", "S010")
        self.assertEqual(rc, 0)
        self.assertRegex(out.strip(), r"^parked 1 loopster/parked/S010 [0-9a-f]{40,64} [0-9a-f]{40,64}$")
        rc, out, _ = self.cli("park", "--repo", str(self.repo), "--step", "S010")
        self.assertEqual((rc, out.strip()), (0, "nothing"))

    def test_failures_and_usage(self):
        write(self.repo, "b.txt", "step\n")
        rc, out, _ = self.cli("park", "--repo", str(self.repo), "--step", "S010")
        self.assertEqual(rc, 1)
        self.assertTrue(out.startswith("failed: "), out)
        self.assertEqual(self.cli("park", "--repo", str(self.repo), "--step", "bad")[0], 2)
        self.assertEqual(self.cli()[0], 2)
        self.assertEqual(self.cli("unpark", "--repo", str(self.repo))[0], 2)


if __name__ == "__main__":
    unittest.main()
