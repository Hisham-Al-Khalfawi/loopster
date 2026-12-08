"""The demo platforms (kit/demo/make_demo.py, FEATURES § 8.1): built data reads as a full status, the stand-in
runner finishes steps without Claude, and nothing in the output names this machine."""
import getpass
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
REPO = KIT.parent
DEMO = KIT / "demo" / "make_demo.py"
NOW = "2026-06-01T10:00:00Z"
NOW_EPOCH = 1780308000

sys.path.insert(0, str(KIT))
import status  # noqa: E402


sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from slowmark import slow  # noqa: E402  (run.py skips it unless --all or --slow)


def run(*args, **kw):
    return subprocess.run([sys.executable, "-B", *map(str, args)], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=kw.pop("timeout", 120), **kw)


class DemoBuildTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="loop-demo-test-"))
        cls.out = cls.tmp / "demo"
        r = run(DEMO, "--out", cls.out, "--now", NOW, "--version", "4.10.0")
        assert r.returncode == 0, r.stderr
        cls.shop = cls.out / "acme-shop" / "loopster"
        cls.api = cls.out / "acme-api" / "loopster"

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_shop_status_has_every_demo_feature(self):
        d = status.collect(str(self.shop), now=NOW_EPOCH, runner_active=False, facts={})
        self.assertEqual(d["program"], "checkout-v2")
        self.assertEqual((d["steps_done"], d["steps_total"]), (11, 31))
        by_id = {s["id"]: s for s in d["done_steps"]}
        self.assertEqual(by_id["S011"]["outcome"], "deferred")
        self.assertEqual(len(by_id["S003"]["rungs_tried"]), 1)          # a retry on the same rung
        self.assertEqual(by_id["S007"]["rungs_tried"], ["opus-medium", "opus-high"])  # an escalation
        self.assertEqual(by_id["S009"]["verify"], "✗✓")                # verify failed, reopened, passed
        self.assertGreaterEqual(len({s["rung"] for s in d["done_steps"]}), 4)  # several rungs

    def test_status_cli_prints_the_full_table(self):
        r = run(KIT / "status.py", "--loop", self.shop)
        self.assertEqual(r.returncode, 0, r.stderr)
        for head in ("**Done**", "**Done by provider · model · effort**", "**Done steps**", "**Remaining**", "Deferred steps"):
            self.assertIn(head, r.stdout)

    def test_logs_archive_queue_and_plan_warnings(self):
        log = (self.shop / "loopster.log").read_text(encoding="utf-8")
        for line in ("verify failed: S009", "next attempt escalates to opus-high", "usage limit reached",
                     "undo: S004 reverted", "deferred: S011", "sandbox: off", "step done: S012",
                     "vendor switch: S012 opus-high → codex:gpt-5.5-high (usage limit)", "gate open: S013",
                     "blocked: S014 — worker:", "blocked: S015 — owner action:", "skip ahead: S016",
                     "account: claude runs on work from S007 on"):
            self.assertIn(line, log)
        self.assertEqual(len(list((self.shop / "archive").iterdir())), 1)
        self.assertEqual(len(list((self.api / "archive").iterdir())), 2)  # knowledge-files (adoption), rate-limits
        self.assertEqual(len(list((self.api / "queue").glob("*.md"))), 1)
        self.assertRegex((self.out / "README.txt").read_text(encoding="utf-8"), r"warning W2 S002")
        self.assertIn("2026-06-01", log)  # the frozen clock

    def test_newer_features(self):
        """S011r: fallback on another provider, tier tags, people and accounts, a blocked and parked step, an owner
        action, a deferred step's dependent, an open stage gate, warnings, the chosen version."""
        recs = [json.loads(l) for l in (self.shop / "metrics.jsonl").read_text(encoding="utf-8").splitlines()]
        s12 = [r for r in recs if r.get("step") == "S012" and r["outcome"] == "done"]
        self.assertEqual((s12[0]["agent"], s12[0]["provider"], s12[0]["base_rung"]), ("codex", "openai", "opus-high"))
        self.assertIn("work", {r.get("account") for r in recs})       # a second Claude account from S007 on
        self.assertEqual(s12[0]["account"], "default")
        tasks = (self.shop / "TASKS.md").read_text(encoding="utf-8")
        for text in ("Queued-by: dana", "**S013** {gate}", "- Q1: Which mailer", "{tier:t2 est:12m tok:1.5M after:S012}",
                     "- [~] **S025**", "  - Deferred 2026-06-01 ", "depends on deferred S011"):
            self.assertIn(text, tasks)
        arch = next((self.shop / "archive").iterdir()) / "TASKS.md"
        self.assertIn("Queued-by: web:t7:lee", arch.read_text(encoding="utf-8"))
        b = json.loads((self.shop / ".state" / "blocked.json").read_text(encoding="utf-8"))
        kinds = {e["step"]: e for e in b["blocked"]}
        self.assertEqual(kinds["S014"]["parked"]["ref"], "loopster/parked/S014")
        self.assertEqual(kinds["S015"]["kind"], "owner_action")
        gate = json.loads((self.shop / ".state" / "gates" / "S013.json").read_text(encoding="utf-8"))
        self.assertEqual((gate["status"], gate["strategy"]), ("open", "continue"))
        r = run(KIT / "status.py", "--loop", self.shop, env=dict(os.environ, LOOPSTER_DEMO_NOW=NOW))
        self.assertEqual(r.returncode, 0, r.stderr)
        for text in ("S014 blocked", "S015 blocked", "S011 deferred", "held up: S025", "Open gates: S013",
                     "Warnings (", "| openai | codex: gpt-5.5 · high |", "S012 [openai"):
            self.assertIn(text, r.stdout)
        people = run(self.shop / "engine" / "people.py", "--loop", self.shop)
        self.assertEqual(people.returncode, 0, people.stderr)
        self.assertIn("dana", people.stdout)
        self.assertIn("lee (web token)", people.stdout)
        self.assertEqual((self.shop / "KIT_VERSION").read_text(encoding="utf-8").strip(), "4.10.0")
        queue = (self.shop / "OWNER_QUEUE.md").read_text(encoding="utf-8")
        for text in ("checkout-v2 S014 blocked", "checkout-v2 S015 owner action", "S013"):
            self.assertIn(text, queue)
        cur = (self.shop / ".state" / "current").read_text(encoding="utf-8")
        self.assertIn("step=S016", cur)

    def test_knowledge_brief_pitfall_adopt_and_activity(self):
        """Knowledge files (fresh), the program's brief, a learned pitfall, adopt log lines, kept worker streams and
        the running step's live stream (Live screen on)."""
        for repo in (self.shop.parent, self.api.parent):
            r = run(repo / "loopster" / "engine" / "knowledge.py", "check", "--repo", repo)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with tempfile.TemporaryDirectory() as empty:
            r = run(self.shop / "engine" / "brief.py", "check", "--repo", self.shop.parent, "--steps",
                    "loopster/TASKS.md", cwd=str(self.shop.parent), env=dict(os.environ, CLAUDE_CONFIG_DIR=empty))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Brief: `loopster/briefs/checkout-v2.md`", (self.shop / "TASKS.md").read_text(encoding="utf-8"))
        r = run(self.shop / "engine" / "pitfalls.py", "list", cwd=str(self.shop.parent))
        self.assertIn("k-pit-3f9a1c07", r.stdout, r.stderr)
        shop_log = (self.shop / "loopster.log").read_text(encoding="utf-8")
        api_log = (self.api / "loopster.log").read_text(encoding="utf-8")
        self.assertIn("adopt: no brief step for catalogue (4 open steps < 10)", shop_log)
        self.assertIn("adopt: knowledge files first (missing: map.md, facts.md, contracts.md)", api_log)
        self.assertTrue(any(d.name.endswith("-knowledge-files") for d in (self.api / "archive").iterdir()))
        self.assertIn("LOOPSTER_LIVE_VIEW=on", (self.shop / "models.conf").read_text(encoding="utf-8"))
        sys.path.insert(0, str(self.shop / "engine"))
        try:
            import activity
            live = activity.events(str(self.shop), "checkout-v2", "S016")
            self.assertEqual([a["running"] for a in live["attempts"]], [True])
            self.assertEqual(live["events"][-1]["kind"], "tool_call")      # the test run is still going
            kept = activity.events(str(self.shop), "checkout-v2", "S009", attempt=2)
            self.assertEqual(len(kept["attempts"]), 2)
            self.assertEqual(kept["events"][-1]["kind"], "end")
        finally:
            sys.path.remove(str(self.shop / "engine"))
            sys.modules.pop("activity", None)

    def test_version_option(self):
        """--version: a copy of the kit with that VERSION for `serve` (server and kit home); the kit's own stays."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("make_demo_mod", DEMO)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        own = (REPO / "VERSION").read_text(encoding="utf-8")
        k = mod.demo_kit(self.tmp / "v", "4.10.0")
        self.assertEqual((k / "VERSION").read_text(encoding="utf-8").strip(), "4.10.0")
        self.assertTrue((k / "web" / "server.py").is_file())
        self.assertFalse((k / "web" / "tests").exists())
        self.assertEqual((REPO / "VERSION").read_text(encoding="utf-8"), own)
        bad = run(DEMO, "--out", self.tmp / "y", "--version", "four")
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("is not a version", bad.stderr)

    def test_nothing_names_this_machine(self):
        home = str(Path.home())
        user = getpass.getuser()
        for p in self.out.rglob("*"):
            if p.is_file() and p.suffix in (".md", ".log", ".jsonl", ".txt", ".conf", "") and "__pycache__" not in p.parts:
                text = p.read_text(encoding="utf-8", errors="replace")
                if p.name == "current":  # the runner's own state: `out=` names its temp stream (never shown)
                    text = "\n".join(x for x in text.splitlines() if not x.startswith("out="))
                self.assertNotIn(home, text, p)
                self.assertNotIn(str(self.tmp), text, p)
                # CI accounts ("runner" on GitHub Actions) are ordinary words in the demo's logs.
                if len(user) > 3 and user.lower() not in ("runner", "runneradmin", "ubuntu", "admin", "user"):
                    self.assertIsNone(re.search(r"\b%s\b" % re.escape(user), text), p)

    def test_unknown_state_is_refused(self):
        r = run(DEMO, "--out", self.tmp / "x", "--state", "later")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not in this version", r.stderr)


class DemoStatesTest(unittest.TestCase):
    """The `editor` and `hub` states: a draft with one plan-check error and one warning; two fake hosts the hub
    reads through the stand-in ssh."""
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="loop-demo-states-"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_editor_draft_has_one_error_and_one_warning(self):
        out = self.tmp / "editor"
        r = run(DEMO, "--out", out, "--now", NOW, "--state", "editor")
        self.assertEqual(r.returncode, 0, r.stderr)
        loop = out / "acme-shop" / "loopster"
        drafts = list((loop / ".state" / "drafts").glob("d-*.json"))
        self.assertEqual(len(drafts), 1)
        sys.path.insert(0, str(loop / "engine"))
        try:
            import common
            text = common.draft_render(common.draft_check(json.loads(drafts[0].read_text(encoding="utf-8"))))
        finally:
            sys.path.remove(str(loop / "engine"))
            sys.modules.pop("common", None)
        (self.tmp / "draft.md").write_text(text, encoding="utf-8")
        r = run(loop / "engine" / "plan_lint.py", "check", self.tmp / "draft.md")
        self.assertIn("1 errors, 1 warnings", r.stdout + r.stderr)

    def test_hub_hosts_answer_through_the_stand_in_ssh(self):
        out = self.tmp / "hub"
        r = run(DEMO, "--out", out, "--now", NOW, "--state", "hub")
        self.assertEqual(r.returncode, 0, r.stderr)
        hub = out / "hub"
        if os.name != "nt":
            self.assertEqual((hub / "hosts.conf").stat().st_mode & 0o077, 0)
        else:
            self.skipTest("the stand-in ssh is a Python script with a shebang (POSIX)")
        r = run(KIT / "engine" / "hub.py", "test", hub / "hosts.conf",
                env=dict(os.environ, LOOPSTER_HUB_SSH=str(hub / "fake-ssh.py")))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("alpha.example.org    ok   kit", r.stdout)
        self.assertIn("2 platform(s)", r.stdout)
        self.assertIn("beta.example.org     ok   kit", r.stdout)
        beta = hub / "beta.example.org" / "south-pos" / "loopster"
        self.assertIn("usage limit reached; waiting until", (beta / "loopster.log").read_text(encoding="utf-8"))


class StandInRunnerTest(unittest.TestCase):
    @slow
    def test_finishes_steps_and_holds_the_lock(self):
        tmp = Path(tempfile.mkdtemp(prefix="loop-demo-run-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        self.assertEqual(run(DEMO, "--out", tmp).returncode, 0)
        loop = tmp / "acme-shop" / "loopster"
        p = subprocess.Popen([sys.executable, "-B", str(DEMO), "run", "--loop", str(loop), "--interval", "1.5",
                              "--steps", "2"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.time() + 10
            seen_running = False
            while time.time() < deadline and p.poll() is None:
                d = status.collect(str(loop), facts={})
                if d["runner_active"] and d["current"] and d["current"]["id"] == "S016":
                    seen_running = True
                    break
                time.sleep(0.2)
            self.assertTrue(seen_running, "the stand-in runner never showed S016 as running")
            self.assertEqual(p.wait(30), 0, p.stderr.read())
        finally:
            if p.poll() is None:
                p.kill()
            p.stdout.close()
            p.stderr.close()
        d = status.collect(str(loop), runner_active=False, facts={})
        self.assertEqual(d["steps_done"], 13)
        log = (loop / "loopster.log").read_text(encoding="utf-8")
        self.assertIn("step done: S016 [checkout-v2]", log)
        self.assertIn("step done: S018 [checkout-v2]", log)  # S017 waits for the open gate S013
        self.assertFalse((loop / ".state" / "current").exists())


if __name__ == "__main__":
    unittest.main()
