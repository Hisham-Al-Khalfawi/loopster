"""Warnings in the terminal (OWNER-UX § 6k.2 CLI; 4.5 S009m): the Warnings section of `status.py` after Problems
(`!` warn, `i` info, the reason with its figures, the what-to-do line indented; nothing when there are none), one
`Warnings: n — …` line in `--steps`, `warnings` in `--json`, the R3 seen mark read only, nothing written into the
loop; `dashboard.py` one warnings line under the problems line (amber for warn, muted for info, NO_COLOR)."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, KIT)
sys.path.insert(0, os.path.join(KIT, "engine"))
import warns  # noqa: E402
from test_model import write  # noqa: E402
from test_monitor import git, make_plat  # noqa: E402

TODAY = time.strftime("%Y-%m-%d", time.gmtime())
QLINE = "- %s · key · x-beta S002 · owner: provide the key · meanwhile: stub" % TODAY


def porcelain(root):
    return subprocess.run(["git", "-C", root, "status", "--porcelain"], capture_output=True, text=True).stdout


def rec(kind, sev, reason, todo="Do it", project=None):
    return {"id": "%s:-:-" % kind, "kind": kind, "label": warns.LABELS.get(kind, kind), "severity": sev,
            "project": project, "step": None, "since": None, "reason": reason, "todo": todo, "links": [],
            "figures": {}, "sig": "x"}


class Formatters(unittest.TestCase):
    def test_cli_lines(self):
        rs = [rec("P1", "warn", "Paused by the user (stop flag) since Sun 22:10; 2 steps wait", "Resume: x"),
              rec("A2", "info", "No plan usage recorded", "Open a session")]
        lines = warns.cli_lines(rs)
        self.assertEqual(lines[0], "Warnings (2)")
        self.assertEqual(lines[1], " ! Project paused · Paused by the user (stop flag) since Sun 22:10; 2 steps wait")
        self.assertEqual(lines[2], "    Resume: x")
        self.assertEqual(lines[3], " i Plan usage unknown · No plan usage recorded")
        self.assertEqual(lines[4], "    Open a session")
        self.assertEqual(warns.cli_lines([]), [])
        col = warns.cli_lines(rs, colour=True)
        self.assertTrue(col[1].startswith("\033[33m"))
        self.assertTrue(col[3].startswith("\033[2m"))

    def test_steps_line(self):
        self.assertIsNone(warns.steps_line([]))
        self.assertEqual(warns.steps_line([rec("P1", "warn", "Paused")]), "Warnings: 1 — Paused")
        self.assertEqual(warns.steps_line([rec("P1", "warn", "Paused"), rec("A2", "info", "No plan"),
                                           rec("P4", "info", "Autostart")]), "Warnings: 3 — Paused; +2 more")


class Cli(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="loop-warn-cli-")
        cls.root = make_plat(cls.tmp, "alpha")
        write(os.path.join(cls.root, "loopster", "OWNER_QUEUE.md"), "# Owner queue\n\n%s\n" % QLINE)
        write(os.path.join(cls.root, "loopster", "models.conf"), 'LOOPSTER_TZ="UTC"\n')
        git(cls.root, "add", "loopster")
        git(cls.root, "commit", "-q", "-m", "queue")
        cls.state = os.path.join(cls.tmp, "webstate")
        cls.kithome = os.path.join(cls.tmp, "kithome")
        os.makedirs(cls.kithome)
        cls.plan = os.path.join(cls.tmp, "plan.json")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def env(self, **kw):
        e = dict(os.environ, LOOPSTER_WEB_STATE=self.state, LOOPSTER_HOME=self.kithome, LOOPSTER_PLAN_USAGE=self.plan,
                 LOOPSTER_CONFIG="")
        e.pop("NO_COLOR", None)
        e.update(kw)
        return e

    def status(self, *args, **env):
        r = subprocess.run([sys.executable, "-B", os.path.join(KIT, "status.py"), "--loop",
                            os.path.join(self.root, "loopster")] + list(args), capture_output=True, text=True,
                           timeout=60, env=self.env(**env))
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def stop_flag(self, on):
        p = os.path.join(self.root, ".git", "loop-stop")
        if on:
            write(p, "")
        elif os.path.exists(p):
            os.unlink(p)

    def tearDown(self):
        self.stop_flag(False)
        for p in (self.plan, os.path.join(self.state, "owner-queue-seen.json")):
            if os.path.exists(p):
                os.unlink(p)

    def test_json_table_and_steps(self):
        self.stop_flag(True)
        before = porcelain(self.root)
        d = json.loads(self.status("--json"))
        kinds = {w["kind"] for w in d["warnings"]}
        self.assertIn("P1", kinds)          # stop flag with steps pending
        self.assertIn("R3", kinds)          # an owner-queue line from today, no seen mark
        self.assertIn("A2", kinds)          # no plan-usage record
        self.assertNotIn("P2", kinds)
        self.assertNotIn("A5", kinds)
        p1 = next(w for w in d["warnings"] if w["kind"] == "P1")
        self.assertEqual(p1["project"]["name"], "alpha")
        self.assertEqual(p1["id"], "P1:alpha:-")
        self.assertEqual([w["severity"] for w in d["warnings"]],
                         sorted((w["severity"] for w in d["warnings"]), key=lambda s: s != "warn"))
        table = self.status()
        self.assertIn("\nWarnings (", table)
        self.assertIn("\n ! Project paused · Paused by the user (stop flag)", table)
        self.assertIn("\n i Plan usage unknown · No plan usage recorded", table)
        self.assertIn("\n    Resume", table)
        steps = self.status("--steps")
        self.assertRegex(steps, r"\nWarnings: \d+ — .+; \+\d+ more\n")
        self.assertEqual(porcelain(self.root), before)
        self.assertFalse(os.path.exists(os.path.join(self.root, "loopster", "__pycache__")))
        self.assertFalse(os.path.exists(os.path.join(self.state, "owner-queue-seen.json")))

    def test_nothing_when_none(self):
        now = int(time.time())
        write(self.plan, json.dumps({"updated": now, "five_hour": {"used_percentage": 10, "resets_at": now + 3600},
                                     "seven_day": {"used_percentage": 20, "resets_at": now + 86400}}))
        pid = "alpha-" + hashlib.sha1(self.root.encode()).hexdigest()[:6]
        write(os.path.join(self.state, "owner-queue-seen.json"), json.dumps(
            {"version": 1, "seen": {pid: {"lines": 1, "hash": warns.line_hash(QLINE), "t": now}}}))
        d = json.loads(self.status("--json"))
        kinds = {w["kind"] for w in d["warnings"]}
        self.assertNotIn("R3", kinds)       # the web server's seen mark, read only
        self.assertNotIn("A2", kinds)
        self.assertNotIn("A1", kinds)
        # what is left is only autostart/idle info for this fixture: no warn row without the stop flag
        self.assertFalse([w for w in d["warnings"] if w["severity"] == "warn"], d["warnings"])
        if not d["warnings"]:
            self.assertNotIn("Warnings", self.status())
            self.assertNotIn("Warnings", self.status("--steps"))

    def test_high_plan_usage_is_a1(self):
        now = int(time.time())
        write(self.plan, json.dumps({"updated": now, "five_hour": {"used_percentage": 95, "resets_at": now + 3600}}))
        d = json.loads(self.status("--json"))
        self.assertIn("A1", {w["kind"] for w in d["warnings"]})


class Dashboard(unittest.TestCase):
    def setUp(self):
        import dashboard
        self.D = dashboard
        self.col = dashboard.USE_COLOR

    def tearDown(self):
        self.D.USE_COLOR = self.col

    def test_line(self):
        D = self.D
        D.USE_COLOR = True
        self.assertIsNone(D.warnings_line({"warnings": []}, 100))
        self.assertIsNone(D.warnings_line({}, 100))
        w = D.warnings_line({"warnings": [rec("P1", "warn", "Paused"), rec("A2", "info", "No plan")]}, 100)
        self.assertIn("Warnings: 2 — Paused; +1 more", w)
        self.assertIn("38;5;%dm" % D.WARN, w)
        i = D.warnings_line({"warnings": [rec("A2", "info", "No plan")]}, 100)
        self.assertTrue(i.startswith("\x1b[2m"))
        long = D.warnings_line({"warnings": [rec("P1", "warn", "x" * 300)]}, 60)
        self.assertLessEqual(len(long.replace("\x1b[38;5;%dm" % D.WARN, "").replace("\x1b[0m", "")), 60)
        D.USE_COLOR = False
        self.assertEqual(D.warnings_line({"warnings": [rec("A2", "info", "No plan")]}, 100), "Warnings: 1 — No plan")


if __name__ == "__main__":
    unittest.main()
