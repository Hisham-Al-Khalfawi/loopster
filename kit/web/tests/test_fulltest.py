"""Scheduled full test step (OWNER-UX § 6n.1 item 5, 4.7 S008b): LOOPSTER_TESTS_FINAL=program|build makes new_program
insert one "Full test" step S<n>ft before the docs or release topic (else at the end); `build` only while the queue
is empty; never a second one; `off` (default) leaves the installed TASKS.md unchanged."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "engine"))
sys.path.insert(0, str(KIT))
import fulltest  # noqa: E402
import plan_lint  # noqa: E402
import controls  # noqa: E402
import testlevel  # noqa: E402
import common  # noqa: E402

HEAD = """# Loop tasks — demo

Program: demo.

## Context loading

- `cat loopster/RULES.md`.

## T1 — build

Context: nothing.

- [ ] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: `true`
- [ ] **S002** {rung:opus-medium est:5m tok:1M after:S001} two. Verify: `true`
  - Note from S001: keep it.
"""
RELEASE = """
## T2 — Docs and release

- [ ] **S003** {rung:opus-medium est:5m tok:1M} Release notes. Verify: `true`
"""
PLAIN = HEAD
WITH_RELEASE = HEAD + RELEASE


class InsertTests(unittest.TestCase):
    def test_before_docs_or_release_topic(self):
        out, sid = fulltest.insert(WITH_RELEASE)
        self.assertEqual(sid, "S002ft")
        lines = out.splitlines()
        ft = [i for i, ln in enumerate(lines) if ln.startswith("- [ ] **S002ft**")]
        self.assertEqual(len(ft), 1)
        self.assertLess(lines.index("  - Note from S001: keep it."), ft[0])
        self.assertEqual(lines[ft[0] + 1], "")
        self.assertEqual(lines[ft[0] + 2], "## T2 — Docs and release")
        self.assertIn("{rung:opus-high est:20m tok:5M tests:full}", lines[ft[0]])
        self.assertEqual(out.replace(fulltest.step_line("S002ft") + "\n\n", ""), WITH_RELEASE)

    def test_heading_words(self):
        for h in ("## T9 — Documentation", "## T9 — docs", "## T9 — Release 4.7", "## T9 — Releases"):
            out, sid = fulltest.insert(HEAD + "\n" + h + "\n\n- [ ] **S003** {rung:opus-medium} x. Verify: `true`\n")
            self.assertLess(out.index("**S002ft**"), out.index(h), h)
        out, _ = fulltest.insert(HEAD + "\n## T9 — Releasing nothing\n\n- [ ] **S003** x. Verify: `true`\n")
        self.assertGreater(out.index("**S003ft**"), out.index("**S003**"))

    def test_at_the_end_after_notes(self):
        out, sid = fulltest.insert(PLAIN)
        self.assertEqual(sid, "S002ft")
        self.assertTrue(out.startswith(PLAIN))
        self.assertEqual(out, PLAIN + fulltest.step_line("S002ft") + "\n")

    def test_release_section_of_the_first_step_is_not_the_target(self):
        text = "# t\n\n## Context loading\n\n- x\n\n## T1 — Release\n\n- [ ] **S001** {rung:opus-medium} a. Verify: `true`\n"
        out, sid = fulltest.insert(text)
        self.assertEqual(sid, "S001ft")
        self.assertGreater(out.index("**S001ft**"), out.index("**S001**"))

    def test_nested_ids_use_the_number(self):
        text = HEAD.replace("**S002**", "**S002b**")
        self.assertEqual(fulltest.insert(text)[1], "S002ft")

    def test_never_a_second(self):
        once, _ = fulltest.insert(WITH_RELEASE)
        self.assertEqual(fulltest.insert(once), (once, None))
        done = once.replace("- [ ] **S002ft**", "- [x] **S002ft**")
        self.assertEqual(fulltest.insert(done), (done, None))

    def test_no_steps(self):
        self.assertEqual(fulltest.insert("# t\n\n## Context loading\n"), ("# t\n\n## Context loading\n", None))

    def test_rung(self):
        self.assertIn("{rung:opus-xhigh ", fulltest.insert(PLAIN, rung="opus-xhigh")[0])

    def test_lints_clean_and_runs_full_as_a_barrier(self):
        out, sid = fulltest.insert(WITH_RELEASE)
        res = plan_lint.lint(out)
        self.assertEqual(res["errors"], [])
        # W7 only: the suites' commands are the project's own (loopster/RULES.md), so the Verify clause names none.
        self.assertEqual([w["id"] for w in res["warnings"] if w.get("step") == sid], ["W7"], res["warnings"])
        step = common.find_step(common.parse_tasks(out), sid)
        self.assertEqual(testlevel.resolve(step, "changed", "fast"), ("full", "tag"))
        self.assertEqual(step.tag["after"], [])

    def test_catalogue(self):
        c = controls.CATALOGUE
        self.assertEqual(c["LOOPSTER_TESTS_FINAL"]["default"], "off")
        self.assertEqual(c["LOOPSTER_TESTS_FINAL"]["choices"], ("off", "program", "build"))
        self.assertEqual(c["LOOPSTER_TESTS_FINAL_RUNG"]["default"], "opus-high")
        for k in ("LOOPSTER_TESTS_FINAL", "LOOPSTER_TESTS_FINAL_RUNG"):
            self.assertTrue(controls.help_record(k)[2]["what"])


class CliTests(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="fulltest."))
        self.addCleanup(shutil.rmtree, self.d, True)
        self.f = self.d / "t.md"
        self.f.write_text(WITH_RELEASE, encoding="utf-8")
        self.q = self.d / "queue"
        self.q.mkdir()

    def run_cli(self, *args):
        r = subprocess.run([sys.executable, "-B", str(KIT / "engine" / "fulltest.py"), "insert", str(self.f), *args],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_program_once(self):
        self.assertIn("fulltest: inserted S002ft (opus-high)", self.run_cli("--mode", "program"))
        self.assertIn("already has a full test step", self.run_cli("--mode", "program"))
        self.assertEqual(self.f.read_text(encoding="utf-8").count("**S002ft**"), 1)

    def test_off(self):
        self.assertIn("nothing inserted", self.run_cli("--mode", "off"))
        self.assertEqual(self.f.read_text(encoding="utf-8"), WITH_RELEASE)

    def test_build_only_with_an_empty_queue(self):
        (self.q / "20261207000000-other.md").write_text("x\n", encoding="utf-8")
        self.assertIn("wait in the queue", self.run_cli("--mode", "build", "--queue-dir", str(self.q)))
        self.assertEqual(self.f.read_text(encoding="utf-8"), WITH_RELEASE)
        (self.q / "20261207000000-other.md").unlink()
        (self.q / "briefs").mkdir()
        self.assertIn("inserted S002ft", self.run_cli("--mode", "build", "--queue-dir", str(self.q)))

    def test_usage(self):
        r = subprocess.run([sys.executable, "-B", str(KIT / "engine" / "fulltest.py"), "insert", str(self.f),
                            "--mode", "always"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)


@unittest.skipIf(os.name == "nt", "POSIX only: kit/install.sh fixture (Windows: selftest.ps1 section tests)")
class NewProgramTests(unittest.TestCase):
    """loopster/new_program.sh on a fixture platform: install, queue, build mode, no second step."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fulltest."))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "plat"
        self.repo.mkdir()
        self.env = dict(os.environ, HOME=str(self.tmp / "home"), GIT_CONFIG_NOSYSTEM="1",
                        LOOPSTER_CONTROLS_ACTOR="tester")  # Queued-by: tester (FEATURES § 20.4)
        for k in ("LOOPSTER_TESTS_FINAL", "LOOPSTER_TESTS_FINAL_RUNG", "LOOPSTER_PLAN_REVIEW"):
            self.env.pop(k, None)
        for cmd in (["git", "init", "-q"], ["git", "config", "user.email", "selftest@example.invalid"],
                    ["git", "config", "user.name", "selftest"]):
            subprocess.run(cmd, cwd=self.repo, check=True, env=self.env)
        (self.repo / "f").write_text("x\n", encoding="utf-8")
        subprocess.run(["git", "add", "f"], cwd=self.repo, check=True, env=self.env)
        subprocess.run(["git", "commit", "-qm", "init"], cwd=self.repo, check=True, env=self.env)
        subprocess.run([str(KIT / "install.sh"), str(self.repo)], check=True, env=self.env, capture_output=True)
        rules = self.repo / "loopster" / "RULES.md"
        rules.write_text("".join(ln for ln in rules.read_text(encoding="utf-8").splitlines(keepends=True)
                                 if "PROJECT-SPECIFICS-PENDING" not in ln), encoding="utf-8")
        subprocess.run(["git", "commit", "-qm", "specifics", "--", "loopster/RULES.md"], cwd=self.repo, check=True,
                       env=self.env, capture_output=True)

    def new_program(self, slug, text, **env):
        f = self.tmp / f"{slug}.md"
        f.write_text(text, encoding="utf-8")
        r = subprocess.run([str(self.repo / "loopster" / "new_program.sh"), slug, str(f), "--no-start"],
                           env=dict(self.env, **env), capture_output=True, text=True, cwd=self.repo)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def queued(self, slug):
        q = list((self.repo / "loopster" / "queue").glob(f"*-{slug}.md"))
        self.assertEqual(len(q), 1)
        return q[0].read_text(encoding="utf-8")

    def test_off_by_default(self):
        self.new_program("demo", WITH_RELEASE)
        self.assertEqual((self.repo / "loopster" / "TASKS.md").read_text(encoding="utf-8"),
                         "<!-- program: demo -->\nQueued-by: tester\n" + WITH_RELEASE)

    def test_program_and_build(self):
        self.new_program("demo", WITH_RELEASE, LOOPSTER_TESTS_FINAL="program", LOOPSTER_TESTS_FINAL_RUNG="opus-xhigh")
        tasks = (self.repo / "loopster" / "TASKS.md").read_text(encoding="utf-8")
        self.assertEqual(tasks, "<!-- program: demo -->\nQueued-by: tester\n" + fulltest.insert(WITH_RELEASE, rung="opus-xhigh")[0])
        # Queued while the queue is empty: build inserts it (at the end: no docs or release topic).
        self.new_program("two", PLAIN, LOOPSTER_TESTS_FINAL="build")
        self.assertEqual(self.queued("two").count("**S002ft**"), 1)
        # Another program waits in the queue: build inserts none; a rung off the ladder falls back to opus-high.
        self.new_program("three", PLAIN, LOOPSTER_TESTS_FINAL="build")
        self.assertNotIn("ft**", self.queued("three"))
        r = self.new_program("four", PLAIN, LOOPSTER_TESTS_FINAL="program", LOOPSTER_TESTS_FINAL_RUNG="nope-x")
        self.assertIn("LOOPSTER_TESTS_FINAL_RUNG 'nope-x' is not on the ladder", r.stderr)
        self.assertIn("{rung:opus-high est:20m", self.queued("four"))
        # A program that already has one gets no second.
        once = fulltest.insert(PLAIN)[0]
        self.new_program("five", once, LOOPSTER_TESTS_FINAL="program")
        self.assertEqual(self.queued("five").count("ft**"), 1)


if __name__ == "__main__":
    unittest.main()
