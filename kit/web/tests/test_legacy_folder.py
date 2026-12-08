"""A 4.9 web page reads a platform still on a 4.x `loop/` folder (S022a, RENAME.md § 5): `aliases.platform_folder` /
`log_path`, discovery, `Platform.loop`, the tree with its steps and step times, the log. A migrated platform
(`loopster/` plus the `loop` link) is listed once, from `loopster/`.

names: old-file — the fixtures build 4.x folders (`loop/`, `run_loop.sh`, `loop.log`) on purpose."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
import server as web_server  # noqa: E402
import model  # noqa: E402
from engine import aliases  # noqa: E402
from test_model import BETA, rec, write  # noqa: E402
from unittest import mock  # noqa: E402

KIT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(KIT, "engine"))
sys.path.insert(0, KIT)
import cloud  # noqa: E402
import doctor  # noqa: E402
import scheduled  # noqa: E402
import sessions  # noqa: E402

LOG = ("[2026-11-02 09:00:00 UTC] --- iteration 1 [x-beta]: step S001\n"
       "[2026-11-02 10:00:00 UTC] step done: S001 [x-beta]\n")
DONE_AT = 1793613600  # 2026-11-02 10:00:00 UTC


def make_4x(root):
    """A 4.x platform: loop/run_loop.sh, loop/loop.log, TASKS, PROGRESS, metrics."""
    lp = os.path.join(root, "loop")
    write(os.path.join(lp, "run_loop.sh"), "#!/bin/bash\n")
    write(os.path.join(lp, "TASKS.md"), BETA)
    write(os.path.join(lp, "PROGRESS.md"), "# Loop progress log\n\n---\n\n### S001 — DONE — 2026-11-02 10:00 UTC\n")
    write(os.path.join(lp, "metrics.jsonl"), json.dumps(rec("x-beta", "S001", "done", 120, 50, "haiku-low",
                                                            started=DONE_AT - 3600)) + "\n")
    write(os.path.join(lp, "loop.log"), LOG)
    write(os.path.join(lp, "OWNER_QUEUE.md"), "# Owner queue\n\n- 2026-11-02 · pick a colour\n")
    return lp


def make_migrated(root):
    """A migrated platform: loopster/runner.sh, loopster/loopster.log and the `loop` link to it."""
    lp = os.path.join(root, "loopster")
    write(os.path.join(lp, "runner.sh"), "#!/bin/bash\n")
    write(os.path.join(lp, "TASKS.md"), BETA)
    write(os.path.join(lp, "loopster.log"), LOG)
    os.symlink("loopster", os.path.join(root, "loop"))
    return lp


class HelperTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="loopster-legacy-")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_platform_folder(self):
        old, new, none = (os.path.join(self.tmp, n) for n in ("old", "new", "none"))
        make_4x(old)
        os.makedirs(os.path.join(none, "loop"))
        self.assertEqual(aliases.platform_folder(old), "loop")
        self.assertIsNone(aliases.platform_folder(none))
        win = os.path.join(self.tmp, "win")
        write(os.path.join(win, "loop", "run_loop.ps1"), "")
        self.assertEqual(aliases.platform_folder(win, ps1=True), "loop")
        self.assertIsNone(aliases.platform_folder(win, ps1=False))
        if os.name != "nt":
            make_migrated(new)
            self.assertEqual(aliases.platform_folder(new), "loopster")

    def test_log_path(self):
        self.assertEqual(aliases.log_path(os.path.join("r", "loop")), os.path.join("r", "loop", "loop.log"))
        self.assertEqual(aliases.log_path(os.path.join("r", "loopster")), os.path.join("r", "loopster", "loopster.log"))
        self.assertEqual(aliases.log_name("loopster" + os.sep), "loopster.log")


class LegacyPlatformTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="loopster-legacy-")
        self.old = os.path.join(self.tmp, "scan", "old")
        self.loop = make_4x(self.old)
        self._env = os.environ.get("LOOPSTER_WEB_ROOTS")
        self._run = web_server._run

    def tearDown(self):
        web_server._run = self._run
        if self._env is None:
            os.environ.pop("LOOPSTER_WEB_ROOTS", None)
        else:
            os.environ["LOOPSTER_WEB_ROOTS"] = self._env
        shutil.rmtree(self.tmp)

    def test_is_platform_and_folder(self):
        self.assertTrue(web_server.is_platform(self.old))
        p = web_server.Platform(self.old, ["scan"])
        self.assertEqual(p.loop, os.path.join(os.path.realpath(self.old), "loop"))

    def test_step_times_read_loop_log(self):
        t = model.step_times(self.loop)
        self.assertEqual(t[("x-beta", "S001")]["finished"], DONE_AT)

    def test_owner_queue_default_in_the_4x_folder(self):
        self.assertEqual(model.owner_queue(self.loop), ["- 2026-11-02 · pick a colour"])

    def test_tree_lists_steps_with_times(self):
        p = web_server.Platform(self.old, ["scan"])
        tree = p.tree()[1]
        steps = {s["id"]: s for ph in tree["programs"][0]["phases"] for s in ph["steps"]}
        self.assertIn("S001", steps)
        self.assertEqual(steps["S001"]["finished"], DONE_AT)
        self.assertEqual([e for e in p.log_events() if e.get("type") == "step_done"][0]["step"], "S001")
        self.assertEqual(p.log_offset(), len(LOG.encode()))

    @unittest.skipIf(os.name == "nt", "symlink fixture (the Windows junction is kit/win/tests)")
    def test_discover_lists_4x_and_migrated_once(self):
        new = os.path.join(self.tmp, "scan", "new")
        make_migrated(new)
        os.environ["LOOPSTER_WEB_ROOTS"] = os.path.join(self.tmp, "scan")
        web_server._run = lambda cmd: ""
        found = web_server.Registry().discover()
        self.assertEqual(found, {os.path.realpath(self.old): ["scan"], os.path.realpath(new): ["scan"]})
        self.assertEqual(web_server.Platform(new, ["scan"]).loop, os.path.join(os.path.realpath(new), "loopster"))


@unittest.skipIf(os.name == "nt", "symlink fixture (the Windows junction is kit/win/tests)")
class EngineReadersTest(unittest.TestCase):
    """S022b: the engine readers (scheduled, cloud, sessions, doctor) find a 4.x `loop/` platform; a migrated one
    (`loopster/` plus the `loop` link) once."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="loopster-legacy-eng-"))
        self.scan = os.path.join(self.tmp, "scan")
        self.old = os.path.join(self.scan, "old")
        self.new = os.path.join(self.scan, "grp", "new")
        make_4x(self.old)
        make_migrated(self.new)
        self.want = [self.new, self.old]

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_scheduled(self):
        self.assertTrue(scheduled.is_platform(self.old))
        self.assertTrue(scheduled.is_platform(self.new))
        with mock.patch.dict(os.environ, {"LOOPSTER_WEB_ROOTS": self.scan}), \
                mock.patch.object(scheduled, "_live_roots", lambda: [self.old, self.new]):
            self.assertEqual(scheduled.platform_roots(), self.want)
            self.assertEqual(scheduled.find_platform(sessions.platform_id(self.old)), self.old)
        self.assertEqual(scheduled.platform_dir(self.old), Path(self.old) / "loop")
        self.assertEqual(scheduled.platform_dir(self.new), Path(self.new) / "loopster")

    def test_cloud(self):
        self.assertEqual(cloud.find_platform(self.old), (sessions.platform_id(self.old), self.old))
        self.assertEqual(cloud.find_platform(cwd=os.path.join(self.old, "loop")),
                         (sessions.platform_id(self.old), self.old))
        self.assertEqual(cloud.find_platform(self.new), (sessions.platform_id(self.new), self.new))

    def test_sessions(self):
        env = {"LOOPSTER_WEB_ROOTS": self.scan, "HOME": self.tmp}
        with mock.patch.object(web_server, "_run", lambda cmd: ""):
            self.assertEqual(sessions.platform_roots(env), self.want)

    def test_doctor_discover_and_checks(self):
        class Env:
            run = staticmethod(lambda cmd: (1, ""))
            setting = staticmethod(lambda k: self.scan if k == "LOOPSTER_WEB_ROOTS" else None)
        found = doctor.discover(Env(), [])
        self.assertEqual(sorted(set(found)), self.want)
        self.assertEqual(len(found), 2)
        self.assertEqual(doctor.platform_dir(self.old), Path(self.old) / "loop")
        self.assertEqual(doctor.platform_dir(self.new), Path(self.new) / "loopster")


if __name__ == "__main__":
    unittest.main()
