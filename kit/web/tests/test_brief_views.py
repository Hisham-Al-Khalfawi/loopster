"""Brief views (FEATURES § 15.5; S032): LOOPSTER_BRIEF in the controls catalogue; status.py's `brief` object and line
(on, off, stale; none without a brief, so the 4.1 output stays byte for byte); the terminal dashboard's program
line; the tree's `brief` flag; GET /api/brief (with, without, queued, unsupported, masked); `brief.py gain`.
Fixture platforms in temporary directories, a free port (test_controls_api)."""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(KIT / "engine"))
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(HERE))
import brief  # noqa: E402
import controls  # noqa: E402
import status as S  # noqa: E402
import model  # noqa: E402
import test_controls_api as base  # noqa: E402

RULES = "# Rules\n\n- Never push.\n- Stage explicit paths only.\n"
TASKS = """<!-- program: demo -->
# Loop tasks — demo

Spec / plan: none.
Brief: `loopster/briefs/demo.md`

## Context loading
- `cat loopster/RULES.md`.

## T1 — first

- [x] **S001** {rung:sonnet-high est:5m tok:1M} first step. Verify: true
- [ ] **S002** {rung:sonnet-high est:5m tok:1M} second step. Verify: true

## T2 — second

- [ ] **S003** {rung:sonnet-high est:5m tok:1M} third step. Verify: true
"""
SECRET = "sk-ant-api03-" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6"


def brief_text(slug="demo", rules=RULES, extra=""):
    sha = brief.fingerprint(rules)
    return (f"{brief.MARKER}\n# Brief: {slug}\n\nBuilt: 2026-12-06 10:00 UTC · kit 4.2.0\n\n## Sources\n\n"
            f"- `rules` · `loopster/RULES.md` · whole · sha256:{sha}\n\n## Shared\n\n### Owner decisions\n\n- none\n"
            f"{extra}\n## Topic T1 — first\n\n### Files\n\n- `kit/x.py` the x\n\n"
            "## Topic T2 — second\n\n### Files\n\n- `<img src=x onerror=alert(1)>`\n\n"
            "## Not applicable\n\n- `rules` § \"Rules\" \"Never push\": the runner disables push\n")


def make_repo(root, with_brief=True, tasks=TASKS):
    loop = root / "loopster"
    (loop / "briefs").mkdir(parents=True)
    (loop / "RULES.md").write_text(RULES, encoding="utf-8")
    (loop / "TASKS.md").write_text(tasks if with_brief else tasks.replace("Brief: `loopster/briefs/demo.md`\n", ""),
                                   encoding="utf-8")
    if with_brief:
        (loop / "briefs" / "demo.md").write_text(brief_text(), encoding="utf-8")
    return loop


class CatalogueTest(unittest.TestCase):
    def test_loop_brief_key(self):
        k = controls.CATALOGUE["LOOPSTER_BRIEF"]
        self.assertEqual((k["group"], k["type"], k["default"], k["since"], k["applies"]),
                         ("Worker", "bool", "1", "4.2", "next"))
        controls.validate_value("LOOPSTER_BRIEF", "0")

    def test_loop_knowledge_key(self):
        """FEATURES § 16.5 (S037): Worker, bool, default 1, since 4.2, applies next, read by worker_launch_prep."""
        k = controls.CATALOGUE["LOOPSTER_KNOWLEDGE"]
        self.assertEqual((k["group"], k["type"], k["default"], k["since"], k["applies"], k["read_by"]),
                         ("Worker", "bool", "1", "4.2", "next", "worker_launch_prep"))
        controls.validate_value("LOOPSTER_KNOWLEDGE", "0")
        with self.assertRaises(Exception):
            controls.validate_value("LOOPSTER_KNOWLEDGE", "2")


class StatusBriefTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="briefviews."))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.tmp / "claude")})
        self.env.start()
        self.addCleanup(self.env.stop)
        os.environ.pop("LOOPSTER_BRIEF", None)

    def test_no_brief_no_line(self):
        loop = make_repo(self.tmp, with_brief=False)
        self.assertIsNone(S.brief_of(str(loop)))
        self.assertEqual(S.brief_lines({"brief": None}), [])

    def test_on_stale_off(self):
        loop = make_repo(self.tmp)
        st = S.brief_of(str(loop))
        self.assertEqual((st["state"], st["file"], st["stale"]), ("on", "loopster/briefs/demo.md", []))
        self.assertEqual(S.brief_lines({"brief": st}), ["brief: on", ""])
        (loop / "RULES.md").write_text(RULES + "- A new rule.\n", encoding="utf-8")
        st = S.brief_of(str(loop))
        self.assertEqual((st["state"], st["stale"]), ("stale", ["rules"]))
        self.assertEqual(brief.state_line(st), "brief: stale (rules)")
        (loop / "models.conf").write_text('LOOPSTER_BRIEF="0"\n', encoding="utf-8")
        st = S.brief_of(str(loop))
        self.assertEqual(brief.state_line(st), "brief: off (LOOPSTER_BRIEF=0)")
        # the owner overlay wins over models.conf (the runner's order)
        self.assertEqual(S.brief_of(str(loop), {"overlay": {"LOOPSTER_BRIEF": "1"}})["state"], "stale")

    def test_missing_brief_file_is_off(self):
        loop = make_repo(self.tmp)
        (loop / "briefs" / "demo.md").unlink()
        self.assertEqual(brief.state_line(S.brief_of(str(loop))), "brief: off (missing loopster/briefs/demo.md)")

    def test_render_steps_line(self):
        d = {"program": "demo", "generated": 0, "runner_active": False, "archived": False, "wait": None,
             "brief": {"state": "on", "file": "loopster/briefs/demo.md", "stale": [], "reason": None},
             "steps_done": 1, "steps_total": 3, "progress_steps": 1 / 3, "current": None, "running": [],
             "remaining_list": [], "deferred_ids": [], "controls": {}, "build": {}}
        with mock.patch.object(S, "run_state", lambda d: "stopped"):
            text = S.render_steps(d)
            self.assertIn("\nbrief: on\n", text)
            d["brief"] = None
            self.assertNotIn("brief:", S.render_steps(d))


    def test_dashboard_program_line(self):
        import glob
        import subprocess
        loop = make_repo(self.tmp)
        subprocess.run(["git", "init", "-q", str(self.tmp)], check=True)
        for f in glob.glob(str(KIT / "*.py")) + glob.glob(str(KIT / "*.sh")) + [str(KIT / "engine")]:
            os.symlink(f, loop / os.path.basename(f))
        env = dict(os.environ, NO_COLOR="1", COLUMNS="140")

        def program_line():
            r = subprocess.run([sys.executable, "-B", str(KIT / "dashboard.py"), "--repo", str(self.tmp), "--once"],
                               capture_output=True, text=True, env=env, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr)
            return next(ln for ln in r.stdout.split("\n") if "1  Program" in ln)
        self.assertTrue(program_line().rstrip().endswith("brief on"))
        (loop / "RULES.md").write_text(RULES + "- New.\n", encoding="utf-8")
        self.assertTrue(program_line().rstrip().endswith("brief stale"))
        (loop / "TASKS.md").write_text(TASKS.replace("Brief: `loopster/briefs/demo.md`\n", ""), encoding="utf-8")
        self.assertNotIn("brief", program_line())


class ModelFlagTest(unittest.TestCase):
    def test_has_brief(self):
        tmp = Path(tempfile.mkdtemp(prefix="briefflag."))
        self.addCleanup(shutil.rmtree, tmp, True)
        loop = make_repo(tmp)
        self.assertTrue(model._has_brief(str(loop), "demo", "active", str(loop / "TASKS.md")))
        (loop / "briefs" / "demo.md").unlink()
        self.assertFalse(model._has_brief(str(loop), "demo", "active", str(loop / "TASKS.md")))
        (loop / "queue" / "briefs").mkdir(parents=True)
        self.assertFalse(model._has_brief(str(loop), "next", "queued", str(loop / "queue" / "1-next.md")))
        (loop / "queue" / "briefs" / "next.md").write_text("x", encoding="utf-8")
        self.assertTrue(model._has_brief(str(loop), "next", "queued", str(loop / "queue" / "1-next.md")))
        arch = loop / "archive" / "2026-12-01-old"
        arch.mkdir(parents=True)
        self.assertFalse(model._has_brief(str(loop), "old", "done", str(arch / "TASKS.md")))
        (arch / "brief.md").write_text("x", encoding="utf-8")
        self.assertTrue(model._has_brief(str(loop), "old", "done", str(arch / "TASKS.md")))


def metric(rung, brief_state, turns, attempt=1, outcome="done"):
    r = {"program": "p", "step": "S001", "rung": rung, "attempt": attempt, "outcome": outcome,
         "num_turns": turns, "tokens_total": turns * 1000, "secs": turns * 10}
    if brief_state:
        r["brief"] = brief_state
    return r


class GainTest(unittest.TestCase):
    def test_gain(self):
        tmp = Path(tempfile.mkdtemp(prefix="briefgain."))
        self.addCleanup(shutil.rmtree, tmp, True)
        rows = [metric("opus-high", None, 40) for _ in range(5)] + [metric("opus-high", "on", 30) for _ in range(4)]
        rows += [metric("opus-high", "on", 30, attempt=2), metric("opus-high", "on", 30, outcome="continue"),
                 metric("opus-high", "off", 10), metric("sonnet-medium", None, 20)]
        (tmp / "metrics.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows) + "not json\n", encoding="utf-8")
        arch = tmp / "archive" / "2026-12-01-p"
        arch.mkdir(parents=True)
        (arch / "metrics.jsonl").write_text(json.dumps(metric("opus-high", "on", 30)) + "\n", encoding="utf-8")
        g = brief.gain(str(tmp))
        oh = next(r for r in g["rungs"] if r["rung"] == "opus-high")
        self.assertEqual((oh["sides"]["none"]["count"], oh["sides"]["on"]["count"]), (5, 5))
        self.assertEqual(oh["sides"]["on"]["num_turns"]["median"], 30)
        self.assertAlmostEqual(oh["change_pct"]["num_turns"], -25.0)
        sm = next(r for r in g["rungs"] if r["rung"] == "sonnet-medium")
        self.assertFalse(sm["sides"]["none"]["enough"])
        self.assertIsNone(sm["change_pct"]["num_turns"])
        text = brief.gain_text(g)
        self.assertIn("not enough data", text)
        self.assertIn("num_turns -25%", text)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(brief.main(["gain", "--loop-dir", str(tmp), "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue())["version"], 1)


class BriefRouteTest(base.ControlsApiBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        loop = cls.new / "loopster"
        (loop / "RULES.md").write_text(RULES, encoding="utf-8")
        (loop / "TASKS.md").write_text(TASKS, encoding="utf-8")
        (loop / "briefs").mkdir(exist_ok=True)
        (loop / "briefs" / "demo.md").write_text(brief_text(extra="- key " + SECRET + "\n"), encoding="utf-8")
        (loop / "queue" / "briefs").mkdir(parents=True, exist_ok=True)
        (loop / "queue" / "010-other.md").write_text(
            "<!-- program: other -->\n# Loop tasks — other\n\n## T1 — one\n\n"
            "- [ ] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: true\n", encoding="utf-8")
        (loop / "queue" / "briefs" / "other.md").write_text(brief_text("other"), encoding="utf-8")
        (loop / "queue" / "020-plain.md").write_text(
            "<!-- program: plain -->\n# Loop tasks — plain\n\n## T1 — one\n\n"
            "- [ ] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: true\n", encoding="utf-8")
        old = cls.old / "loopster" / "engine" / "brief.py"
        if old.exists():
            os.remove(old)

    def test_active_brief(self):
        st, d = self.request("GET", "/api/brief?p=" + self.pid_new)
        self.assertEqual(st, 200, d)
        self.assertEqual((d["version"], d["slug"], d["file"], d["state"]), (1, "demo", "loopster/briefs/demo.md", "on"))
        self.assertEqual(d["sources"], [{"key": "rules", "path": "loopster/RULES.md", "part": "whole", "state": "fresh"}])
        self.assertEqual([t["id"] for t in d["topics"]], ["T1", "T2"])
        self.assertEqual(d["current_topic"], "T1")
        self.assertTrue(d["not_applicable"][0].startswith("- `rules`"))
        self.assertNotIn(SECRET, json.dumps(d))
        self.assertIn("***", d["shared"])
        self.assertIn("<img src=x onerror=alert(1)>", d["topics"][1]["text"])   # text, the page never renders HTML

    def test_stale_source_marked(self):
        rules = self.new / "loopster" / "RULES.md"
        rules.write_text(RULES + "- Changed.\n", encoding="utf-8")
        try:
            st, d = self.request("GET", "/api/brief?p=" + self.pid_new)
            self.assertEqual((st, d["state"], d["stale"], d["sources"][0]["state"]), (200, "stale", ["rules"], "stale"))
        finally:
            rules.write_text(RULES, encoding="utf-8")

    def test_queued_without_and_unsupported(self):
        st, tree = self.request("GET", "/api/tree?p=" + self.pid_new)
        self.assertEqual(st, 200)
        keys = {p["slug"]: p for p in tree["programs"]}
        self.assertTrue(keys["demo"].get("brief"))
        self.assertTrue(keys["other"].get("brief"))
        self.assertNotIn("brief", keys["plain"])
        st, d = self.request("GET", "/api/brief?p=%s&program=%s" % (self.pid_new, keys["other"]["key"]))
        self.assertEqual((st, d["slug"], d["file"]), (200, "other", "loopster/queue/briefs/other.md"))
        st, _ = self.request("GET", "/api/brief?p=%s&program=%s" % (self.pid_new, keys["plain"]["key"]))
        self.assertEqual(st, 404)
        self.assertEqual(self.request("GET", "/api/brief?p=%s&program=bad/key" % self.pid_new)[0], 400)
        st, d = self.request("GET", "/api/brief?p=" + self.pid_old)
        self.assertEqual((st, d), (200, {"version": 1, "unsupported": "kit older than 4.2"}))


if __name__ == "__main__":
    unittest.main()
