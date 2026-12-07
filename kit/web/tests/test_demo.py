"""The demo platforms (kit/demo/make_demo.py, FEATURES § 8.1): built data reads as a full status, the stand-in
runner finishes steps without Claude, and nothing in the output names this machine."""
import getpass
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
        r = run(DEMO, "--out", cls.out, "--now", NOW)
        assert r.returncode == 0, r.stderr
        cls.shop = cls.out / "acme-shop" / "loop"
        cls.api = cls.out / "acme-api" / "loop"

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_shop_status_has_every_demo_feature(self):
        d = status.collect(str(self.shop), now=NOW_EPOCH, runner_active=False, facts={})
        self.assertEqual(d["program"], "checkout-v2")
        self.assertEqual((d["steps_done"], d["steps_total"]), (12, 30))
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
        log = (self.shop / "loop.log").read_text(encoding="utf-8")
        for line in ("verify failed: S009", "next attempt escalates to opus-high", "usage limit reached",
                     "undo: S004 reverted", "deferred: S011", "sandbox: off", "step done: S013"):
            self.assertIn(line, log)
        self.assertEqual(len(list((self.shop / "archive").iterdir())), 1)
        self.assertEqual(len(list((self.api / "archive").iterdir())), 1)
        self.assertEqual(len(list((self.api / "queue").glob("*.md"))), 1)
        self.assertRegex((self.out / "README.txt").read_text(encoding="utf-8"), r"warning W2 S002")
        self.assertIn("2026-06-01", log)  # the frozen clock

    def test_nothing_names_this_machine(self):
        home = str(Path.home())
        user = getpass.getuser()
        for p in self.out.rglob("*"):
            if p.is_file() and p.suffix in (".md", ".log", ".jsonl", ".txt", ".conf", "") and "__pycache__" not in p.parts:
                text = p.read_text(encoding="utf-8", errors="replace")
                self.assertNotIn(home, text, p)
                self.assertNotIn(str(self.tmp), text, p)
                # CI accounts ("runner" on GitHub Actions) are ordinary words in the demo's logs.
                if len(user) > 3 and user.lower() not in ("runner", "runneradmin", "ubuntu", "admin", "user"):
                    self.assertIsNone(re.search(r"\b%s\b" % re.escape(user), text), p)

    def test_unknown_state_is_refused(self):
        r = run(DEMO, "--out", self.tmp / "x", "--state", "hub")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not in this version", r.stderr)


class StandInRunnerTest(unittest.TestCase):
    @slow
    def test_finishes_steps_and_holds_the_lock(self):
        tmp = Path(tempfile.mkdtemp(prefix="loop-demo-run-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        self.assertEqual(run(DEMO, "--out", tmp).returncode, 0)
        loop = tmp / "acme-shop" / "loop"
        p = subprocess.Popen([sys.executable, "-B", str(DEMO), "run", "--loop", str(loop), "--interval", "1.5",
                              "--steps", "2"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.time() + 10
            seen_running = False
            while time.time() < deadline and p.poll() is None:
                d = status.collect(str(loop), facts={})
                if d["runner_active"] and d["current"] and d["current"]["id"] == "S014":
                    seen_running = True
                    break
                time.sleep(0.2)
            self.assertTrue(seen_running, "the stand-in runner never showed S014 as running")
            self.assertEqual(p.wait(30), 0, p.stderr.read())
        finally:
            if p.poll() is None:
                p.kill()
            p.stdout.close()
            p.stderr.close()
        d = status.collect(str(loop), runner_active=False, facts={})
        self.assertEqual(d["steps_done"], 14)
        log = (loop / "loop.log").read_text(encoding="utf-8")
        self.assertIn("step done: S015 [checkout-v2]", log)
        self.assertFalse((loop / ".state" / "current").exists())


if __name__ == "__main__":
    unittest.main()
