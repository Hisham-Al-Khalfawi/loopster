"""Optional plan review step (FEATURES § 3.4, S032): LOOPSTER_PLAN_REVIEW=on makes new_program insert `## T0 — Plan
review` with step S000r before the first step; once only; `off` leaves the installed TASKS.md as 3.x."""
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
import plan_review  # noqa: E402
import plan_lint  # noqa: E402
import controls  # noqa: E402

STEPS = """# Loop tasks — demo

Program: demo.

## Context loading

- `cat loopster/RULES.md`.

## T1 — first

Context: nothing.

- [ ] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: `true`
- [ ] **S002** {rung:opus-medium est:5m tok:1M} record. Verify: `true`
"""


def git(repo, *args, env=None):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
                          env=env).stdout.strip()


class InsertTests(unittest.TestCase):
    def test_inserts_section_before_first_step_section(self):
        out = plan_review.insert(STEPS)
        lines = out.splitlines()
        t0 = lines.index("## T0 — Plan review")
        self.assertLess(lines.index("## Context loading"), t0)
        self.assertLess(t0, lines.index("## T1 — first"))
        step = [ln for ln in lines if ln.startswith("- [ ] **S000r**")]
        self.assertEqual(len(step), 1)
        self.assertIn("{rung:opus-high est:10m tok:2.2M}", step[0])
        self.assertIn("never reword, reorder or delete steps", step[0])
        # Everything else is unchanged.
        self.assertEqual(out.replace(plan_review.section(), ""), STEPS)

    def test_rung_option(self):
        self.assertIn("{rung:opus-xhigh est:10m tok:2.2M}", plan_review.insert(STEPS, rung="opus-xhigh"))

    def test_idempotent(self):
        once = plan_review.insert(STEPS)
        self.assertEqual(plan_review.insert(once), once)
        self.assertIsNone(plan_review.insert(once, strict=True))

    def test_steps_without_section_heading(self):
        text = "# t\n\n## Context loading\n\n- x\n- [ ] **S001** {rung:opus-medium est:5m tok:1M} a. Verify: `true`\n"
        out = plan_review.insert(text)
        self.assertLess(out.index("**S000r**"), out.index("**S001**"))
        self.assertLess(out.index("## Context loading"), out.index("## T0 — Plan review"))

    def test_lints_clean(self):
        res = plan_lint.lint(plan_review.insert(STEPS))
        self.assertEqual(res["errors"], [])
        self.assertFalse([w for w in res["warnings"] if w.get("step") == "S000r"], res["warnings"])

    def test_cli_in_place(self):
        d = Path(tempfile.mkdtemp(prefix="planrev."))
        self.addCleanup(shutil.rmtree, d, True)
        f = d / "t.md"
        f.write_text(STEPS, encoding="utf-8")
        run = [sys.executable, "-B", str(KIT / "engine" / "plan_review.py"), "insert", str(f)]
        r = subprocess.run(run + ["--rung", "opus-high"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("plan_review: inserted S000r", r.stdout)
        r = subprocess.run(run, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("already has S000r", r.stdout)
        self.assertEqual(f.read_text(encoding="utf-8").count("**S000r**"), 1)

    def test_catalogue(self):
        self.assertEqual(controls.CATALOGUE["LOOPSTER_PLAN_REVIEW"]["default"], "off")
        self.assertEqual(controls.CATALOGUE["LOOPSTER_PLAN_REVIEW"]["choices"], ("off", "on"))
        self.assertEqual(controls.CATALOGUE["LOOPSTER_PLAN_REVIEW_RUNG"]["default"], "opus-high")


@unittest.skipIf(os.name == "nt", "POSIX only: kit/install.sh fixture (Windows: kit/win/tests)")
class NewProgramTests(unittest.TestCase):
    """loopster/new_program.sh on a fixture platform (kit/install.sh), install then queue."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="planrev."))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "plat"
        self.repo.mkdir()
        self.env = dict(os.environ, HOME=str(self.tmp / "home"), GIT_CONFIG_NOSYSTEM="1",
                        LOOPSTER_CONTROLS_ACTOR="tester")  # Queued-by: tester (FEATURES § 20.4)
        self.env.pop("LOOPSTER_PLAN_REVIEW", None)
        self.env.pop("LOOPSTER_PLAN_REVIEW_RUNG", None)
        for cmd in (["git", "init", "-q"], ["git", "config", "user.email", "selftest@example.invalid"],
                    ["git", "config", "user.name", "selftest"]):
            subprocess.run(cmd, cwd=self.repo, check=True, env=self.env)
        (self.repo / "f").write_text("x\n", encoding="utf-8")
        subprocess.run(["git", "add", "f"], cwd=self.repo, check=True, env=self.env)
        subprocess.run(["git", "commit", "-qm", "init"], cwd=self.repo, check=True, env=self.env)
        subprocess.run([str(KIT / "install.sh"), str(self.repo)], check=True, env=self.env, capture_output=True)
        # Project specifics filled, so install_program adds no S000 step and the comparisons stay exact.
        rules = self.repo / "loopster" / "RULES.md"
        rules.write_text("".join(ln for ln in rules.read_text(encoding="utf-8").splitlines(keepends=True)
                                 if "PROJECT-SPECIFICS-PENDING" not in ln), encoding="utf-8")
        git(self.repo, "commit", "-qm", "specifics", "--", "loopster/RULES.md", env=self.env)
        self.steps = self.tmp / "steps.md"
        self.steps.write_text(STEPS, encoding="utf-8")

    def new_program(self, slug, **env):
        r = subprocess.run([str(self.repo / "loopster" / "new_program.sh"), slug, str(self.steps), "--no-start"],
                           env=dict(self.env, **env), capture_output=True, text=True, cwd=self.repo)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def test_off_is_3x(self):
        self.new_program("demo")
        tasks = (self.repo / "loopster" / "TASKS.md").read_text(encoding="utf-8")
        self.assertEqual(tasks, "<!-- program: demo -->\nQueued-by: tester\n" + STEPS)

    def test_on_inserts_once_at_install_and_queue(self):
        self.new_program("demo", LOOPSTER_PLAN_REVIEW="on")
        tasks = (self.repo / "loopster" / "TASKS.md").read_text(encoding="utf-8")
        self.assertEqual(tasks.count("## T0 — Plan review"), 1)
        self.assertEqual(tasks.count("**S000r**"), 1)
        self.assertEqual(tasks, "<!-- program: demo -->\nQueued-by: tester\n" + plan_review.insert(STEPS))
        # Queued program (the active one has open steps) gets its own review step.
        self.new_program("demo-two", LOOPSTER_PLAN_REVIEW="on", LOOPSTER_PLAN_REVIEW_RUNG="opus-xhigh")
        queued = list((self.repo / "loopster" / "queue").glob("*-demo-two.md"))
        self.assertEqual(len(queued), 1)
        q = queued[0].read_text(encoding="utf-8")
        self.assertEqual(q.count("**S000r**"), 1)
        self.assertIn("{rung:opus-xhigh est:10m tok:2.2M}", q)

    def test_with_project_specifics_step(self):
        rules = self.repo / "loopster" / "RULES.md"
        rules.write_text(rules.read_text(encoding="utf-8") + "PROJECT-SPECIFICS-PENDING\n", encoding="utf-8")
        git(self.repo, "commit", "-qm", "pending", "--", "loopster/RULES.md", env=self.env)
        self.new_program("demo", LOOPSTER_PLAN_REVIEW="on")
        tasks = (self.repo / "loopster" / "TASKS.md").read_text(encoding="utf-8")
        self.assertEqual(tasks.count("**S000**"), 1)
        self.assertEqual(tasks.count("**S000r**"), 1)
        self.assertLess(tasks.index("**S000r**"), tasks.index("**S001**"))

    def test_models_conf_and_existing_step(self):
        conf = self.repo / "loopster" / "models.conf"
        conf.write_text(conf.read_text(encoding="utf-8") + '\nLOOPSTER_PLAN_REVIEW="on"\n', encoding="utf-8")
        self.steps.write_text(plan_review.insert(STEPS), encoding="utf-8")     # a program that already has S000r
        self.new_program("demo")
        tasks = (self.repo / "loopster" / "TASKS.md").read_text(encoding="utf-8")
        self.assertEqual(tasks.count("**S000r**"), 1)


if __name__ == "__main__":
    unittest.main()
