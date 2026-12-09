"""Parsed TASKS files are cached by path and file version (4.11 S002).

kit/status.py parse_tasks(path) and kit/engine/common.py parse_tasks(text) / parse_tasks_file(path) parse a
program once until its file (or text) changes. A hit hands out a fresh copy: callers add fields to the step dicts
(status.annotate) and must not change what the next caller gets. Entries of files that are gone are dropped."""
import builtins
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

KIT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, KIT)
sys.path.insert(0, os.path.join(KIT, "engine"))
import status as S  # noqa: E402
import common as C  # noqa: E402

TEXT = """<!-- program: demo -->
# Tasks

## T1 — First

- [x] **S001** {rung:opus-medium est:5m tok:1M} Do the first thing. Files: a. Verify: true
- [ ] **S002** {rung:opus-high est:7m tok:2M after:S001} Do the second thing. Verify: true
  - Note from S001: mind the gap
"""


class _Counting:
    """Counts open() calls on one path while delegating to the real open."""

    def __init__(self, path):
        self.path, self.n, self.real = os.path.abspath(path), 0, builtins.open

    def __call__(self, file, *a, **kw):
        if isinstance(file, str) and os.path.abspath(file) == self.path:
            self.n += 1
        return self.real(file, *a, **kw)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "TASKS.md")
        self.write(TEXT)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def write(self, text, path=None):
        with open(path or self.path, "w", encoding="utf-8") as f:
            f.write(text)


class StatusParseCache(Base):
    def test_second_call_does_not_read_the_file(self):
        first = S.parse_tasks(self.path)
        spy = _Counting(self.path)
        with mock.patch("builtins.open", spy):
            again = S.parse_tasks(self.path)
        self.assertEqual(spy.n, 0)
        self.assertEqual(first, again)
        self.assertEqual(again[0], "demo")
        self.assertEqual([s["id"] for s in again[1]], ["S001", "S002"])

    def test_changed_file_is_read_again(self):
        S.parse_tasks(self.path)
        st = os.stat(self.path)
        self.write(TEXT.replace("- [ ] **S002**", "- [x] **S002**"))
        os.utime(self.path, ns=(st.st_atime_ns, st.st_mtime_ns))   # same mtime, same size: content still seen
        _, steps = S.parse_tasks(self.path)
        self.assertTrue(steps[1]["done"])
        self.write(TEXT + "- [ ] **S003** {est:1m} Third. Verify: true\n")
        self.assertEqual(len(S.parse_tasks(self.path)[1]), 3)

    def test_caller_change_does_not_leak(self):
        _, steps = S.parse_tasks(self.path)
        steps[0]["title"] = "changed"
        steps[0]["tag"]["est"] = "99m"
        steps[0]["extra"] = 1
        steps.append({"id": "S999"})
        _, again = S.parse_tasks(self.path)
        self.assertEqual(len(again), 2)
        self.assertNotEqual(again[0]["title"], "changed")
        self.assertEqual(again[0]["tag"]["est"], "5m")
        self.assertNotIn("extra", again[0])

    def test_missing_file_and_gone_entries(self):
        self.assertEqual(S.parse_tasks(os.path.join(self.dir, "nope.md")), (None, []))
        S.parse_tasks(self.path)
        self.assertIn(os.path.abspath(self.path), S._PARSE_CACHE)
        os.remove(self.path)
        self.assertEqual(S.parse_tasks(self.path), (None, []))
        self.assertNotIn(os.path.abspath(self.path), S._PARSE_CACHE)

    def test_cache_is_bounded(self):
        with mock.patch.object(S, "_PARSE_CACHE_MAX", 4):
            for i in range(10):
                p = os.path.join(self.dir, "q%d.md" % i)
                self.write(TEXT, p)
                S.parse_tasks(p)
            self.assertLessEqual(len(S._PARSE_CACHE), 4)


class CommonParseCache(Base):
    def test_text_parsed_once(self):
        C.parse_tasks(TEXT)
        with mock.patch.object(C, "_lines", side_effect=AssertionError("parsed again")):
            steps = C.parse_tasks(TEXT)
        self.assertEqual([s.id for s in steps], ["S001", "S002"])
        self.assertEqual(steps[1].notes, ["Note from S001: mind the gap"])

    def test_text_caller_change_does_not_leak(self):
        steps = C.parse_tasks(TEXT)
        steps[0].mark = "x" if steps[0].mark == " " else " "
        steps[1].notes.append("mine")
        steps[1].block.append("mine")
        steps[1].tag["after"].append("S777")
        steps.pop()
        again = C.parse_tasks(TEXT)
        self.assertEqual(len(again), 2)
        self.assertEqual(again[0].mark, "x")
        self.assertEqual(again[1].notes, ["Note from S001: mind the gap"])
        self.assertNotIn("mine", again[1].block)
        self.assertEqual(again[1].tag["after"], ["S001"])

    def test_file_second_call_does_not_read(self):
        first = C.parse_tasks_file(self.path)
        spy = _Counting(self.path)
        with mock.patch("builtins.open", spy):
            again = C.parse_tasks_file(self.path)
        self.assertEqual(spy.n, 0)
        self.assertEqual([s.as_dict() for s in first], [s.as_dict() for s in again])

    def test_file_changed_is_read_again(self):
        C.parse_tasks_file(self.path)
        self.write(TEXT.replace("- [ ] **S002**", "- [x] **S002**"))
        self.assertEqual(C.parse_tasks_file(self.path)[1].mark, "x")
        os.remove(self.path)
        self.assertEqual(C.parse_tasks_file(self.path), [])

    def test_text_cache_is_bounded(self):
        with mock.patch.object(C, "_PARSE_TEXT_MAX", 3):
            for i in range(8):
                C.parse_tasks(TEXT + "\n<!-- %d -->\n" % i)
            self.assertLessEqual(len(C._PARSE_TEXT_CACHE), 3)


def _w(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _prog(slug, n, done=0):
    rows = ["<!-- program: %s -->" % slug, "# Tasks", "", "## T1 — Work", ""]
    for i in range(1, n + 1):
        rows.append("- [%s] **S%03d** {rung:opus-medium est:%dm tok:1M} Step %d. Verify: true"
                    % ("x" if i <= done else " ", i, 4 + i, i))
    return "\n".join(rows) + "\n"


class BuildRows(unittest.TestCase):
    """4.11 S003: build_data() keeps each queued and archived program's row per file version and calibration;
    collect(build_programs=False) leaves out the per-program list while every total stays the same."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="loop-build-rows-")
        self.loop = os.path.join(self.tmp, "loopster")
        os.makedirs(os.path.join(self.loop, ".state"))
        _w(os.path.join(self.loop, "TASKS.md"), _prog("demo-c", 6, done=2))
        for i, slug in enumerate(("demo-a", "demo-b")):
            d = os.path.join(self.loop, "archive", "2026120%d-1200-%s" % (i + 1, slug))
            _w(os.path.join(d, "TASKS.md"), _prog(slug, 4, done=4))
            _w(os.path.join(d, "metrics.jsonl"), "".join(json.dumps(
                {"program": slug, "step": "S%03d" % k, "outcome": "done", "secs": 300 + k, "tokens_total": 900 + k,
                 "rung": "opus-medium", "started": 1000 * k, "ended": 1000 * k + 300, "attempt": 1}) + "\n"
                for k in range(1, 5)))
        self.queued = os.path.join(self.loop, "queue", "20261208120000-demo-d.md")
        _w(self.queued, _prog("demo-d", 5))
        _w(os.path.join(self.loop, "queue", "20261208120100-demo-e.md"), _prog("demo-e", 3))
        self.env = os.environ.get("LOOPSTER_WEB_STATE")
        os.environ["LOOPSTER_WEB_STATE"] = os.path.join(self.tmp, "state")
        S._ROW_CACHE.clear()

    def tearDown(self):
        import shutil
        if self.env is None:
            os.environ.pop("LOOPSTER_WEB_STATE", None)
        else:
            os.environ["LOOPSTER_WEB_STATE"] = self.env
        shutil.rmtree(self.tmp, ignore_errors=True)

    def collect(self, **kw):
        return S.collect(self.loop, now=9000, runner_active=False, facts={}, **kw)

    def test_totals_match_without_the_program_rows(self):
        full = self.collect()["build"]
        lean = self.collect(build_programs=False)["build"]
        self.assertEqual(len(full["programs"]), 5)
        self.assertEqual([r["state"] for r in full["programs"]], ["done", "done", "active", "queued", "queued"])
        self.assertNotIn("programs", lean)
        self.assertEqual({k: v for k, v in full.items() if k != "programs"}, lean)

    def test_unchanged_programs_are_not_annotated_again(self):
        self.collect()
        real, seen = S.annotate, []

        def spy(loop_dir, steps, *a, **kw):
            seen.append(len(steps))
            return real(loop_dir, steps, *a, **kw)
        with mock.patch.object(S, "annotate", spy):
            self.collect()
        self.assertEqual(seen, [6])  # the active program only

    def test_cold_and_warm_results_are_the_same(self):
        S._ROW_CACHE.clear()
        cold = json.dumps(self.collect(), sort_keys=True, default=str)
        warm = json.dumps(self.collect(), sort_keys=True, default=str)
        self.assertEqual(cold, warm)

    def test_changed_queue_file_changes_the_totals(self):
        before = self.collect(build_programs=False)
        _w(self.queued, _prog("demo-d", 7))
        after = self.collect(build_programs=False)
        self.assertEqual(after["build"]["steps_total"], before["build"]["steps_total"] + 2)
        self.assertEqual(after["build"]["expected_secs_left"] - before["build"]["expected_secs_left"], (10 + 11) * 60)

    def test_changed_archive_metrics_change_the_row(self):
        before = self.collect()["build"]
        p = os.path.join(self.loop, "archive", "20261201-1200-demo-a", "metrics.jsonl")
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps({"program": "demo-a", "step": "S001", "outcome": "no_progress", "secs": 50,
                                "rung": "opus-medium", "started": 1, "ended": 51, "attempt": 2}) + "\n")
        after = self.collect()["build"]
        self.assertNotEqual(after["pace"], before["pace"])

    def test_calibration_change_recomputes(self):
        self.collect()
        with mock.patch.object(S.lm, "calibration", lambda *a, **k: {"opus-medium": (1, 1, "x")}):
            real, seen = S.annotate, []

            def spy(loop_dir, steps, *a, **kw):
                seen.append(len(steps))
                return real(loop_dir, steps, *a, **kw)
            with mock.patch.object(S, "annotate", spy):
                self.collect()
        self.assertEqual(sorted(seen), [3, 4, 4, 5, 6])


if __name__ == "__main__":
    unittest.main()
