"""People (FEATURES § 20.4, 4.8 S005): new_program writes `Queued-by: <actor>` after the program line; the runner
records it as the attempt's actor; kit/engine/people.py lists people with their programs, steps, time, tokens, cost
and controls."""
import json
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
import people  # noqa: E402
import overview  # noqa: E402


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def jl(*recs):
    return "".join(json.dumps(r) + "\n" for r in recs)


class Names(unittest.TestCase):
    def test_kinds_and_display(self):
        self.assertEqual(people.kind_of("alice"), "os")
        self.assertEqual(people.kind_of("web:t3:laptop"), "web")
        self.assertEqual(people.kind_of("web:admin:a1b2c3"), "admin")
        self.assertEqual(people.kind_of("unknown"), "unknown")
        self.assertEqual(people.kind_of(""), "unknown")
        self.assertEqual(people.display_name("alice"), "alice")
        self.assertEqual(people.display_name("web:t3:laptop"), "laptop (web token)")
        self.assertEqual(people.display_name("web:admin:a1b2c3"), "admin (web)")
        self.assertEqual(people.display_name("unknown"), "Unknown (before 4.8)")

    def test_valid_actor(self):
        self.assertTrue(people.valid_actor("web:t3:laptop"))
        self.assertFalse(people.valid_actor("two words"))
        self.assertFalse(people.valid_actor("x" * 65))
        self.assertFalse(people.valid_actor(""))


class QueuedBy(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="people."))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_header_only(self):
        p = self.tmp / "TASKS.md"
        write(p, "<!-- program: demo -->\nQueued-by: web:t3:laptop\r\n# Tasks\n\n## T1\n\nQueued-by: other\n")
        self.assertEqual(people.queued_by(p), "web:t3:laptop")
        write(p, "<!-- program: demo -->\n# Tasks\n\n## T1\nQueued-by: other\n")
        self.assertIsNone(people.queued_by(p))
        write(p, "<!-- program: demo -->\nQueued-by: bad actor!\n")
        self.assertIsNone(people.queued_by(p))
        self.assertIsNone(people.queued_by(self.tmp / "missing.md"))


class Reader(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="people."))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.loop = self.tmp / "plat" / "loopster"
        self.state = self.tmp / "state"
        write(self.loop / "TASKS.md", "<!-- program: new -->\nQueued-by: alice\n# Tasks\n- [ ] **S001** x\n")
        write(self.loop / "queue" / "20261207-later.md", "<!-- program: later -->\nQueued-by: web:t3:laptop\n# T\n")
        write(self.loop / "archive" / "20261201-old" / "TASKS.md", "<!-- program: old -->\n# Tasks\n")
        write(self.loop / "archive" / "20261201-old" / "metrics.jsonl", jl(
            {"program": "old", "step": "S001", "rung": "opus-high", "outcome": "done", "secs": 100, "ended": 1000,
             "tokens_total": 50, "cost_usd": 0.5},
        ))
        write(self.loop / "metrics.jsonl", jl(
            {"program": "new", "step": "S001", "rung": "opus-high", "outcome": "incomplete", "secs": 60,
             "ended": 2000, "tokens_total": 10, "cost_usd": 0.1, "actor": "alice", "account": "default"},
            {"program": "new", "step": "S001", "rung": "opus-high", "outcome": "done", "secs": 40, "ended": 3000,
             "tokens_total": 20, "cost_usd": 0.2, "actor": "alice"},
            {"program": "new", "step": "S002", "rung": "opus-high", "outcome": "limit", "secs": 5, "ended": 3100,
             "actor": "alice"},
            {"kind": "verify", "program": "new", "step": "S001", "rung": "opus-high", "tokens_total": 7,
             "cost_usd": 0.07, "ended": 3050, "actor": "alice"},
        ))
        write(self.loop / ".state" / "controls.log", jl(
            {"actor": "alice", "kind": "set", "key": "LOOPSTER_TESTS", "t": 2500},
            {"actor": "web:t3:laptop", "kind": "action", "key": "pause", "t": 2600},
            {"actor": "web:t3:laptop", "kind": "request", "key": "note", "t": 900},
        ) + "not json\n")
        write(self.state / "monitor.log", "2026-12-07T10:00:00Z web:admin:a1b2c3 plat-1 plat off\n")
        write(self.state / "hub-actions.log", jl(
            {"t": 2700, "host": "h", "platform": "p", "verb": "pause", "actor": "web:admin:a1b2c3", "status": 200}))

    def rows(self, **kw):
        return {r["actor"]: r for r in people.people([str(self.loop)], state_dir=str(self.state), **kw)}

    def test_programs_and_attempts(self):
        rows = self.rows()
        me = rows["alice"]
        self.assertEqual(me["name"], "alice")
        self.assertEqual(me["kind"], "os")
        self.assertEqual(me["programs"], {"count": 1, "slugs": ["new"]})
        self.assertEqual(me["attempts"], 3)
        self.assertEqual(me["counted"], 2)  # the limit line does not count
        self.assertEqual(me["finished"], 1)
        self.assertEqual(me["steps"], 1)  # § 19.2: steps finished (S002 has only a limit line)
        self.assertEqual(me["retried_steps"], 1)  # S001 finished after two counted attempts
        self.assertEqual(me["secs"], 105)
        self.assertEqual(me["tokens"], 37)  # verify line's tokens count in the totals
        self.assertEqual(me["tokens_missing"], 1)
        self.assertAlmostEqual(me["cost_usd"], 0.37)
        self.assertIn("rw", me)
        self.assertEqual(me["controls"], {"set": 1})
        laptop = rows["web:t3:laptop"]
        self.assertEqual(laptop["name"], "laptop (web token)")
        self.assertEqual(laptop["programs"], {"count": 1, "slugs": ["later"]})
        self.assertEqual(laptop["attempts"], 0)
        self.assertEqual(laptop["controls"], {"action": 1, "request": 1})
        unk = rows["unknown"]
        self.assertEqual(unk["name"], "Unknown (before 4.8)")
        self.assertEqual(unk["attempts"], 1)
        self.assertEqual(unk["programs"]["slugs"], ["old"])
        admin = rows["web:admin:a1b2c3"]
        self.assertEqual(admin["kind"], "admin")
        self.assertEqual(admin["controls"], {"monitor": 1, "hub": 1})

    def test_retried_steps_need_a_finish(self):
        # a step attempted twice without a finish is neither a step nor a retried step of the row (§ 19.2)
        with open(self.loop / "metrics.jsonl", "a", encoding="utf-8") as f:
            for t in (3300, 3400):
                f.write(jl({"program": "new", "step": "S004", "rung": "opus-high", "outcome": "incomplete",
                            "secs": 1, "ended": t, "actor": "alice"}))
        me = self.rows()["alice"]
        self.assertEqual((me["steps"], me["retried_steps"], me["counted"]), (1, 1, 4))

    def test_project_scoped_controls(self):
        # a project's own view (project page, status.py, Overview with project=): its controls.log, the monitor
        # switches of this project only, no hub actions (those act on other machines' projects)
        scoped = sorted(people.controls([str(self.loop)], str(self.state), project_only=True))
        self.assertEqual(scoped, [("alice", "set"), ("web:t3:laptop", "action"), ("web:t3:laptop", "request")])
        pid = people.platform_id(str(self.loop))
        self.assertTrue(pid.startswith("plat-"))
        with open(self.state / "monitor.log", "a", encoding="utf-8") as f:
            f.write("2026-12-07T11:00:00Z web:admin:a1b2c3 %s plat on\n" % pid)
        scoped = people.controls([str(self.loop)], str(self.state), project_only=True)
        self.assertEqual([c for c in scoped if c[1] == "monitor"], [("web:admin:a1b2c3", "monitor")])
        info = overview.people_info([str(self.loop)], str(self.state), None, None, project_only=True)
        self.assertEqual(info["web:admin:a1b2c3"]["controls"], {"monitor": 1})
        self.assertEqual(overview.people_info([str(self.loop)], str(self.state), None, None)
                         ["web:admin:a1b2c3"]["controls"], {"monitor": 2, "hub": 1})

    def test_queued_by_counts_for_old_lines(self):
        # a line without actor counts for its program's Queued-by person
        with open(self.loop / "metrics.jsonl", "a", encoding="utf-8") as f:
            f.write(jl({"program": "new", "step": "S003", "rung": "opus-high", "outcome": "done", "secs": 1,
                        "ended": 3200}))
        self.assertEqual(self.rows()["alice"]["attempts"], 4)

    def test_time_window(self):
        rows = self.rows(since=2500)
        self.assertEqual(rows["alice"]["attempts"], 2)
        self.assertEqual(rows["web:t3:laptop"]["controls"], {"action": 1})
        self.assertEqual(rows["unknown"]["attempts"], 0)

    def test_cli_json(self):
        r = subprocess.run([sys.executable, "-B", str(KIT / "engine" / "people.py"), "--loop", str(self.loop),
                            "--state", str(self.state), "--json"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        actors = [p["actor"] for p in json.loads(r.stdout)["people"]]
        self.assertIn("alice", actors)
        r = subprocess.run([sys.executable, "-B", str(KIT / "engine" / "people.py"), "--loop", str(self.loop),
                            "--state", str(self.state)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("laptop (web token)", r.stdout)


@unittest.skipIf(os.name == "nt", "POSIX only: kit/install.sh fixture (Windows: kit/win/tests)")
class NewProgram(unittest.TestCase):
    """loopster/new_program.sh writes Queued-by after the program line; an existing line is kept."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="people."))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "plat"
        self.repo.mkdir()
        self.env = dict(os.environ, HOME=str(self.tmp / "home"), GIT_CONFIG_NOSYSTEM="1")
        self.env.pop("LOOPSTER_CONTROLS_ACTOR", None)
        for cmd in (["git", "init", "-q"], ["git", "config", "user.email", "selftest@example.invalid"],
                    ["git", "config", "user.name", "selftest"]):
            subprocess.run(cmd, cwd=self.repo, check=True, env=self.env)
        (self.repo / "f").write_text("x\n", encoding="utf-8")
        subprocess.run(["git", "add", "f"], cwd=self.repo, check=True, env=self.env)
        subprocess.run(["git", "commit", "-qm", "init"], cwd=self.repo, check=True, env=self.env)
        subprocess.run([str(KIT / "install.sh"), str(self.repo)], check=True, env=self.env, capture_output=True)
        self.steps = self.tmp / "steps.md"

    def new_program(self, slug, text, **env):
        self.steps.write_text(text, encoding="utf-8")
        r = subprocess.run([str(self.repo / "loopster" / "new_program.sh"), slug, str(self.steps), "--no-start"],
                           env=dict(self.env, **env), capture_output=True, text=True, cwd=self.repo)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_os_user_then_web_actor_then_kept(self):
        steps = ("# Loop tasks — demo\n\nProgram: demo.\n\n## Context loading\n\n- `cat loopster/RULES.md`.\n\n"
                 "## T1 — first\n\nContext: nothing.\n\n"
                 "- [ ] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: `true`\n")
        self.new_program("demo", steps)
        lines = (self.repo / "loopster" / "TASKS.md").read_text(encoding="utf-8").splitlines()
        user = subprocess.run(["id", "-un"], capture_output=True, text=True).stdout.strip()
        self.assertEqual(lines[:2], ["<!-- program: demo -->", "Queued-by: " + user])
        self.new_program("two", steps, LOOPSTER_CONTROLS_ACTOR="web:t3:laptop")
        q = sorted((self.repo / "loopster" / "queue").glob("*-two.md"))[0]
        self.assertEqual(people.queued_by(q), "web:t3:laptop")
        self.new_program("three", "Queued-by: web:admin:a1b2c3\n" + steps, LOOPSTER_CONTROLS_ACTOR="bad actor")
        q = sorted((self.repo / "loopster" / "queue").glob("*-three.md"))[0]
        text = q.read_text(encoding="utf-8")
        self.assertEqual(text.count("Queued-by:"), 1)
        self.assertEqual(people.queued_by(q), "web:admin:a1b2c3")


if __name__ == "__main__":
    unittest.main()
