"""Warnings reuse the work the snapshot already did (4.11 S005).

Warnings.project_facts() takes the status (collect()) result the platform's shared snapshot computed instead of
computing it again, and _lint_codes() lints a program file once per file version and ladder."""
import os
import sys
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
import server as web_server  # noqa: E402
import test_snapshot_cache as base  # noqa: E402

_w = base._w


class WarningsReuseTest(unittest.TestCase):
    # the S004 fixture (a small loop, a counting Platform.status), without its tests
    setUp = base.SnapshotCacheTest.setUp
    tearDown = base.SnapshotCacheTest.tearDown
    bump = base.SnapshotCacheTest.bump

    def facts(self):
        return web_server.Warnings(None).project_facts(self.plat, time.time(), "4.11.0", {})

    def test_no_second_collect_after_a_snapshot(self):
        self.plat.snapshot()
        self.facts()
        self.assertEqual(self.calls, 1)

    def test_snapshot_after_warnings_reuses_their_collect(self):
        self.facts()
        self.plat.snapshot()
        self.assertEqual(self.calls, 1)

    def test_a_change_computes_again(self):
        self.plat.snapshot()
        self.bump("loopster.log", "2026-12-08 10:01:00 step done: S002\n")
        self.facts()
        self.assertEqual(self.calls, 2)

    def test_facts_match_a_fresh_status(self):
        self.plat.snapshot()
        shared = self.facts()
        self.plat._snap = (0, None, None)
        self.plat._st = (0, None, None)
        fresh = self.facts()
        self.assertEqual(shared, fresh)


class LintCacheTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp(prefix="loopster-lintcache-")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp))
        self.path = os.path.join(self.tmp, "queue", "demo.md")
        _w(self.path, "<!-- program: demo -->\n# Tasks\n\n## T1 — A\n\n- [ ] **S001** Do it. Verify: true\n")
        self.w = web_server.Warnings(None)
        self.n = 0
        real = web_server._engine("plan_lint").lint

        def counting(*a, **kw):
            self.n += 1
            return real(*a, **kw)
        p = mock.patch.object(web_server._engine("plan_lint"), "lint", counting)
        p.start()
        self.addCleanup(p.stop)

    def test_unchanged_file_is_not_linted_again(self):
        a = self.w._lint_codes(self.path, ["opus-medium"])
        b = self.w._lint_codes(self.path, ["opus-medium"])
        self.assertEqual(self.n, 1)
        self.assertEqual(a, b)

    def test_changed_file_or_ladder_lints_again(self):
        self.w._lint_codes(self.path, ["opus-medium"])
        self.w._lint_codes(self.path, ["opus-high"])
        self.assertEqual(self.n, 2)
        _w(self.path, "- [ ] **S002** More. Verify: true\n", "a")
        self.w._lint_codes(self.path, ["opus-high"])
        self.assertEqual(self.n, 3)

    def test_gone_file_drops_its_entry(self):
        self.w._lint_codes(self.path, None)
        os.remove(self.path)
        self.assertIsNone(self.w._lint_codes(self.path, None))
        self.assertNotIn(self.path, self.w._lint)


if __name__ == "__main__":
    unittest.main()
