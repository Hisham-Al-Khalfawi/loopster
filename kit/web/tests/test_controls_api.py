"""Control routes (S019, CONTROLS §§ 8, 9): GET /api/controls, POST /api/control, POST /api/action
on fixture platforms only: a 3.7 fixture and an old-kit fixture (no loopster/KIT_VERSION, no loopster/controls.py).

Every child gets HOME, LOOPSTER_WEB_STATE, LOOPSTER_PRESETS, LOOPSTER_POLICY and LOOPSTER_CRONTAB_BIN inside the temp folder.
The fixtures' loopster/start.sh (except --stop) and loopster/autostart.sh are stubs that record their argv, so no
runner or crontab entry is ever started.
"""
import atexit
import hashlib
import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import server as web_server  # noqa: E402

KIT = Path(HERE).resolve().parents[1]
TOKEN = "t0ken-for-control-tests-" + "y" * 20
ACTOR = "web:admin:" + hashlib.sha256(TOKEN.encode()).hexdigest()[:6]
STEPS = """# Loop tasks — demo

## Context loading

- `cat loopster/RULES.md`.

## T1 — first

- [ ] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: true
- [ ] **S002** {rung:opus-medium est:5m tok:1M} two. Verify: true
"""
STUB = """#!/usr/bin/env bash
if [ "${1:-}" = "--stop" ] && [ -x "$(dirname "$0")/start.real.sh" ]; then exec "$(dirname "$0")/start.real.sh" "$@"; fi
echo "$(basename "$0") $*" >>"$(dirname "$0")/.stub-calls"
echo "stub $(basename "$0") $*"
"""


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


_PLATFORMS = {}  # (name, kit, STEPS) -> a built platform; built once per process, every class copies it


def make_platform(tmp, name, kit):
    """A fixture platform at tmp/roots/<name>: a copy of one built once per process (install.sh is slow and an
    installed platform holds no absolute path)."""
    if os.name == "nt":  # runs kit/install.sh and loopster/*.sh (POSIX; Windows: kit/win/tests)
        raise unittest.SkipTest("POSIX only: bash install fixture")
    key = (name, kit, STEPS)  # test_policy_whatif swaps STEPS for its own fixture steps
    if key not in _PLATFORMS:
        base = Path(tempfile.mkdtemp(prefix="loopctlapi-template."))
        atexit.register(shutil.rmtree, base, True)
        _PLATFORMS[key] = build_platform(base, name, kit)
    repo = tmp / "roots" / name
    repo.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(_PLATFORMS[key], repo, symlinks=True)
    return repo


def build_platform(tmp, name, kit):
    repo = tmp / "roots" / name
    repo.mkdir(parents=True)
    for cmd in (["init", "-q"], ["config", "user.email", "selftest@example.invalid"], ["config", "user.name", "selftest"]):
        git(repo, *cmd)
    (repo / "f").write_text("x\n", encoding="utf-8")
    git(repo, "add", "f")
    git(repo, "commit", "-qm", "init")
    subprocess.run([str(KIT / "install.sh"), str(repo)], check=True, capture_output=True)
    steps = tmp / ("steps-%s.md" % name)
    steps.write_text(STEPS, encoding="utf-8")
    subprocess.run([str(repo / "loopster" / "new_program.sh"), "demo", str(steps), "--no-start"], check=True,
                   capture_output=True, cwd=repo)
    loop = repo / "loopster"
    if kit == "3.7":
        (loop / "KIT_VERSION").write_text("3.7.0\n", encoding="utf-8")  # a 3.7 platform: the page reads its installed KIT_VERSION
        git(repo, "add", "loopster/KIT_VERSION")
    else:
        for f in ("KIT_VERSION", "controls.py"):
            if (loop / f).exists():
                git(repo, "rm", "-q", "loopster/" + f)
    os.rename(loop / "start.sh", loop / "start.real.sh")
    for f in ("start.sh", "autostart.sh"):
        (loop / f).write_text(STUB, encoding="utf-8")
        (loop / f).chmod(0o755)
    git(repo, "add", "-A", "loopster")
    git(repo, "commit", "-qm", "fixture %s" % kit)
    return repo


class ControlsApiBase(unittest.TestCase):
    read_only = False

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="loopctlapi."))
        env = {"HOME": str(cls.tmp / "home"), "LOOPSTER_WEB_STATE": str(cls.tmp / "webstate"),
               "LOOPSTER_PRESETS": str(cls.tmp / "presets.json"), "LOOPSTER_POLICY": str(cls.tmp / "policy.json"),
               "LOOPSTER_CRONTAB_BIN": str(cls.tmp / "no-crontab"), "GIT_CONFIG_NOSYSTEM": "1",
               "LOOPSTER_WEB_ROOTS": str(cls.tmp / "roots")}
        (cls.tmp / "home").mkdir()
        cls.envpatch = mock.patch.dict(os.environ, env)
        cls.envpatch.start()
        cls.new = make_platform(cls.tmp, "plat37", "3.7")
        cls.old = make_platform(cls.tmp, "platold", "old")
        cls.httpd = web_server.make_server(0, roots=[str(cls.new), str(cls.old)],
                                         token=None if cls.read_only else TOKEN, read_only=cls.read_only)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.pid_new = web_server.platform_id(os.path.realpath(cls.new))
        cls.pid_old = web_server.platform_id(os.path.realpath(cls.old))

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.envpatch.stop()
        shutil.rmtree(cls.tmp, True)

    def request(self, method, path, body=None, token=TOKEN):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        data = json.dumps(body).encode() if body is not None else None
        h = {"Host": "127.0.0.1:%d" % self.port}
        if method == "POST":
            h.update({"Origin": "http://127.0.0.1:%d" % self.port, "Content-Type": "application/json",
                      "Content-Length": str(len(data))})
            if token:
                h["X-Loop-Token"] = token
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        return r.status, json.loads(raw) if raw else None

    def get(self, pid):
        return self.request("GET", "/api/controls?p=" + pid)

    def control(self, **body):
        return self.request("POST", "/api/control", body)

    def action(self, pid, action, args=None, confirm=None):
        body = {"p": pid, "action": action, "args": args or {}}
        if confirm is not None:
            body["confirm"] = confirm
        return self.request("POST", "/api/action", body)

    def state(self, repo, name):
        return repo / "loopster" / ".state" / name

    def audit(self):
        p = self.state(self.new, "controls.log")
        return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


class FullKitTest(ControlsApiBase):
    def test_get_shape(self):
        code, v = self.get(self.pid_new)
        self.assertEqual(code, 200)
        self.assertEqual(v["platform"], self.pid_new)
        self.assertEqual(v["kit_version"], "3.7.0")
        self.assertEqual(v["server"], {"read_only": False})
        self.assertTrue(v["capabilities"]["full"])
        self.assertIsNone(v["capabilities"]["reason"])
        for a in ("stop", "resume", "autostart", "pause", "kill", "note", "request-cancel"):
            self.assertIn(a, v["capabilities"]["actions"])
        keys = [c["key"] for c in v["catalogue"]]
        self.assertIn("SOFT_LIMIT", keys)
        self.assertEqual(set(v["values"]), set(keys))
        self.assertIn(v["values"]["SOFT_LIMIT"]["source"], ("default", "env", "models.conf", "overlay"))
        for k in ("overrides", "overlay_error", "state", "requests", "audit", "presets"):
            self.assertIn(k, v)
        self.assertFalse(v["state"]["runner_active"])
        self.assertIn("Balanced", v["presets"]["builtin"])
        self.assertNotIn(str(self.new), json.dumps(v["capabilities"]))

    def test_child_processes_bounded(self):
        """S021: GET /api/controls needs no token and forks a child, so children are capped server-wide."""
        busy = web_server.threading.BoundedSemaphore(1)
        busy.acquire()
        with mock.patch.object(web_server, "_CHILDREN", busy), mock.patch.object(web_server, "CHILD_WAIT", 0.1):
            code, v = self.get(self.pid_new)
            self.assertEqual(code, 503, v)
            self.assertIn("busy", v["error"])
            code, r = self.request("POST", "/api/whatif", {"p": self.pid_new, "values": {}}, token=None)
            self.assertEqual(code, 503, r)
        busy.release()
        self.assertEqual(self.get(self.pid_new)[0], 200)

    def test_set_reaches_overlay_with_actor(self):
        code, r = self.control(p=self.pid_new, op="set", key="PAUSE_SECONDS", value="45")
        self.assertEqual(code, 200, r)
        self.assertTrue(r["ok"])
        ov = json.loads(self.state(self.new, "controls.json").read_text(encoding="utf-8"))
        self.assertEqual(ov["values"]["PAUSE_SECONDS"], "45")
        last = self.audit()[-1]
        self.assertEqual((last["kind"], last["key"], last["actor"], last["src"]), ("set", "PAUSE_SECONDS", ACTOR, "web"))
        self.assertEqual(r["audit"]["actor"], ACTOR)
        code, v = self.get(self.pid_new)
        self.assertEqual(v["values"]["PAUSE_SECONDS"]["source"], "overlay")
        self.assertIn("below", v["values"]["PAUSE_SECONDS"])
        self.assertNotIn(TOKEN, self.state(self.new, "controls.log").read_text(encoding="utf-8"))
        code, r = self.control(p=self.pid_new, op="unset", key="PAUSE_SECONDS")
        self.assertEqual(code, 200, r)

    def test_control_refusals(self):
        code, r = self.control(p=self.pid_new, op="set", key="NOT_A_KEY", value="1")
        self.assertEqual((code, r["field"]), (400, "key"))
        code, r = self.control(p=self.pid_new, op="set", key="SOFT_LIMIT", value="banana")
        self.assertEqual(code, 400)
        self.assertFalse(r["ok"])
        self.assertNotIn(str(self.new), r["error"])
        code, r = self.control(p=self.pid_new, op="set", key="SOFT_LIMIT", value="1m\n$(id)")
        self.assertEqual((code, r["field"]), (400, "value"))
        code, r = self.control(p=self.pid_new, op="rm")
        self.assertEqual((code, r["field"]), (400, "op"))
        code, r = self.control(p="nope-000000", op="reset")
        self.assertEqual(code, 404)
        code, r = self.control(p=self.pid_new, op="preset", verb="apply", name="../x")
        self.assertEqual((code, r["field"]), (400, "name"))
        code, r = self.control(p=self.pid_new, op="override", verb="set", program="demo", target="S1;rm", rung="opus-high")
        self.assertEqual((code, r["field"]), (400, "target"))

    def test_trailing_newline_refused(self):
        """S021: Python's `$` also matches before a final newline; ids with one must be refused."""
        code, r = self.action(self.pid_new, "note", {"step": "S001\n", "text": "x"})
        self.assertEqual((code, r["field"]), (400, "step"))
        code, r = self.action(self.pid_new, "stop-after-program", {"program": "demo\n"})
        self.assertEqual((code, r["field"]), (400, "program"))
        code, r = self.control(p=self.pid_new, op="preset", verb="apply", name="Economy\n")
        self.assertEqual((code, r["field"]), (400, "name"))
        C = web_server.kit_controls()
        for bad in ("S001\n", "demo\n"):
            self.assertIsNone(C.STEP_ID_RE.match(bad))
            self.assertIsNone(C.SLUG_RE.match(bad))
        self.assertIsNone(C.ENTRY_RE.match("x.md\n"))
        self.assertIsNone(C.PRESET_NAME_RE.match("Economy\n"))

    def test_step_injection_and_confirmation(self):
        for action in ("defer", "kill", "note", "undefer"):
            code, r = self.action(self.pid_new, action, {"step": "S1;rm -rf /", "mode": "retry", "text": "x"},
                                  confirm="S1;rm -rf /")
            self.assertEqual((code, r["field"]), (400, "step"), action)
        code, r = self.action(self.pid_new, "kill", {"step": "S001", "mode": "retry"}, confirm="S002")
        self.assertEqual((code, r["field"]), (400, "confirm"))
        code, r = self.action(self.pid_new, "defer", {"step": "S002"})
        self.assertEqual((code, r["field"]), (400, "confirm"))
        code, r = self.action(self.pid_new, "queue-remove", {"entry": "010-other.md"}, confirm="wrong")
        self.assertEqual((code, r["field"]), (400, "confirm"))
        code, r = self.action(self.pid_new, "kill", {"step": "S001", "mode": "retry"}, confirm="S001")
        self.assertEqual(code, 409)
        self.assertEqual(r["error"], "no step is running")
        code, r = self.action(self.pid_new, "rm-rf", {})
        self.assertEqual((code, r["field"]), (400, "action"))

    def test_pause_release(self):
        code, r = self.action(self.pid_new, "pause", {"hours": "2", "reason": "maintenance"})
        self.assertEqual(code, 200, r)
        hold = self.state(self.new, "owner_hold").read_text(encoding="utf-8")
        self.assertIn("by=" + ACTOR, hold)
        self.assertIn("reason=maintenance", hold)
        code, r = self.action(self.pid_new, "pause", {"hours": "2", "indefinite": True})
        self.assertEqual(code, 400)
        code, r = self.action(self.pid_new, "release")
        self.assertEqual(code, 200, r)
        self.assertFalse(self.state(self.new, "owner_hold").exists())
        code, r = self.action(self.pid_new, "release")
        self.assertEqual((code, r["error"]), (409, "not paused"))

    def test_stop_after_program_and_upgrade(self):
        code, r = self.action(self.pid_new, "stop-after-program", {"program": "demo"})
        self.assertEqual(code, 200, r)
        self.assertIn("program=demo", self.state(self.new, "owner_stop_after_program").read_text(encoding="utf-8"))
        code, r = self.action(self.pid_new, "stop-after-program", {"program": "other"})
        self.assertEqual(code, 400)
        code, r = self.action(self.pid_new, "stop-after-program", {"program": "demo", "stay": "yes"})
        self.assertEqual((code, r.get("field")), (400, "stay"), r)
        code, r = self.action(self.pid_new, "stop-after-program", {"program": "demo", "stay": True})
        self.assertEqual(code, 200, r)
        self.assertIn("stay=1", self.state(self.new, "owner_stop_after_program").read_text(encoding="utf-8"))
        code, r = self.action(self.pid_new, "resume")
        self.assertEqual(code, 200, r)
        self.assertFalse(self.state(self.new, "owner_stop_after_program").exists())
        self.assertIn("start.sh \n", (self.new / "loopster" / ".stub-calls").read_text(encoding="utf-8") + "\n")
        code, r = self.action(self.pid_new, "upgrade", {"at": "step"})
        self.assertEqual((code, r["error"]), (409, "kit is current"))

    def test_override_preset_undo_upgrade(self):
        code, r = self.control(p=self.pid_new, op="override", verb="set", program="demo", target="S002",
                               rung="opus-high")
        self.assertEqual(code, 200, r)
        ov = json.loads(self.state(self.new, "controls.json").read_text(encoding="utf-8"))
        self.assertEqual(ov["overrides"]["demo"]["S002"], "opus-high")
        code, r = self.control(p=self.pid_new, op="override", verb="clear", all=True)
        self.assertEqual(code, 200, r)
        code, r = self.control(p=self.pid_new, op="preset", verb="apply", name="Economy")
        self.assertEqual(code, 200, r)
        self.assertEqual(r["audit"]["kind"], "preset")
        code, r = self.control(p=self.pid_new, op="undo")
        self.assertEqual(code, 200, r)
        kit = Path(os.environ["HOME"]) / ".claude" / "loop-kit"
        kit.mkdir(parents=True, exist_ok=True)
        (kit / "VERSION").write_text("9.9.9\n", encoding="utf-8")
        try:
            code, r = self.action(self.pid_new, "upgrade", {"at": "program"})
            self.assertEqual(code, 200, r)
            self.assertIn("at=program", self.state(self.new, "owner_upgrade").read_text(encoding="utf-8"))
            code, v = self.get(self.pid_new)
            self.assertEqual(v["state"]["upgrade_available"], {"from": "3.7.0", "to": "9.9.9"})
            code, r = self.action(self.pid_new, "upgrade", {"cancel": True})
            self.assertEqual(code, 200, r)
            self.assertFalse(self.state(self.new, "owner_upgrade").exists())
        finally:
            (kit / "VERSION").unlink()

    def test_note_request_applied_and_committed(self):
        code, r = self.action(self.pid_new, "note", {"step": "S002", "text": "from the web"})
        self.assertEqual(code, 200, r)
        self.assertEqual(r["result"], "applied")
        self.assertEqual(git(self.new, "log", "-1", "--format=%s"), "chore(loopster): owner note via web")
        self.assertIn("Note from owner", (self.new / "loopster" / "TASKS.md").read_text(encoding="utf-8"))
        self.assertEqual(git(self.new, "status", "--short", "--", "loopster/TASKS.md"), "")
        self.assertEqual(os.listdir(os.path.join(os.environ["LOOPSTER_WEB_STATE"], "tmp")), [])
        code, r = self.action(self.pid_new, "request-cancel", {"id": "../../etc"})
        self.assertEqual((code, r["field"]), (400, "id"))


class OldKitTest(ControlsApiBase):
    def test_get_gated(self):
        code, v = self.get(self.pid_old)
        self.assertEqual(code, 200)
        self.assertEqual(v["kit_version"], "3.0")
        self.assertEqual(v["capabilities"], {"full": False, "actions": ["stop", "resume", "autostart"],
                                             "reason": "needs kit 3.7 (installed: 3.0)"})
        self.assertEqual(v["catalogue"], [])

    def test_three_actions_run_own_scripts(self):
        code, r = self.action(self.pid_old, "stop")
        self.assertEqual(code, 200, r)
        self.assertTrue((self.old / ".git" / "loop-stop").exists())
        code, r = self.action(self.pid_old, "resume")
        self.assertEqual(code, 200, r)
        code, r = self.action(self.pid_old, "autostart", {"state": "on"})
        self.assertEqual(code, 200, r)
        code, r = self.action(self.pid_old, "autostart", {"state": "maybe"})
        self.assertEqual(code, 400)
        calls = (self.old / "loopster" / ".stub-calls").read_text(encoding="utf-8").splitlines()
        self.assertEqual([c.strip() for c in calls], ["start.sh", "autostart.sh enable"])

    def test_everything_else_409(self):
        for action, args in (("pause", {"hours": "1"}), ("kill", {"step": "S001", "mode": "retry"}),
                             ("note", {"step": "S001", "text": "x"}), ("upgrade", {"at": "step"})):
            code, r = self.action(self.pid_old, action, args, confirm="S001")
            self.assertEqual(code, 409, action)
            self.assertEqual(r["error"], "needs kit 3.7 (installed: 3.0)")
        code, r = self.control(p=self.pid_old, op="set", key="SOFT_LIMIT", value="20m")
        self.assertEqual((code, r["error"]), (409, "needs kit 3.7 (installed: 3.0)"))
        st = self.old / "loopster" / ".state"
        for f in ("controls.json", "owner_hold", "controls.log", "requests"):
            self.assertFalse((st / f).exists(), f)


class ReadOnlyTest(ControlsApiBase):
    read_only = True

    def test_read_only(self):
        code, v = self.get(self.pid_new)
        self.assertEqual(code, 200)
        self.assertEqual(v["capabilities"], {"full": False, "actions": [], "reason": "server is read-only"})
        code, r = self.request("POST", "/api/action", {"p": self.pid_new, "action": "stop"})
        self.assertEqual(code, 405)


if __name__ == "__main__":
    unittest.main()
