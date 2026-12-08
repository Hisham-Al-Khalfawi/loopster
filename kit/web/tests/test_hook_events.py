"""Live session events (FEATURES § 12.3, S029): the in-memory event store (only the listed fields, ring buffer,
session cap, rate), the `POST /api/hooks/event` route (peer address, per-account secret, 413, 415, 429, 405
under --read-only, `{}` answer), `GET /api/sessions/events`, and `loop-kit sessions hooks install|remove`
(backup, diff, foreign hooks kept, invalid JSON refused, `--dry-run` writes nothing, secret file 0600)."""
import contextlib
import http.client
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
KIT = Path(HERE).resolve().parents[1]
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, str(KIT / "engine"))
import server as web_server  # noqa: E402
import hookevents  # noqa: E402
import sessions  # noqa: E402

SID = "0f8fad5b-d9cb-469f-a165-70867728950e"
SECRET = "ab" * 32
TOKEN = "t0ken-for-hook-tests-" + "z" * 20


def ev(name="PreToolUse", sid=SID, **extra):
    d = {"hook_event_name": name, "session_id": sid, "cwd": "/w/p", "transcript_path": "/x.jsonl",
         "permission_mode": "default"}
    d.update(extra)
    return d


class StoreTest(unittest.TestCase):
    def test_only_listed_fields_are_kept(self):
        s = hookevents.EventStore()
        s.add("default", ev("PreToolUse", tool_name="Bash", tool_input={"command": "rm -rf /"}), now=100)
        s.add("default", ev("Notification", notification_type="permission_prompt", message="m" * 500,
                            title="t"), now=101)
        s.add("default", ev("SessionEnd", reason="logout"), now=102)
        s.add("default", ev("UserPromptSubmit", prompt="secret plans"), now=103)
        s.add("default", ev("Stop", last_assistant_message="bye", stop_hook_active=False), now=104)
        got = s.events("default", SID)
        self.assertEqual([e["event"] for e in got], ["PreToolUse", "Notification", "SessionEnd",
                                                     "UserPromptSubmit", "Stop"])
        self.assertEqual(got[0], {"event": "PreToolUse", "session_id": SID, "cwd": "/w/p", "time": 100,
                                  "tool": "Bash"})
        self.assertEqual(got[1]["type"], "permission_prompt")
        self.assertEqual(len(got[1]["message"]), 200)
        self.assertEqual(got[2]["reason"], "logout")
        text = json.dumps(got)
        for banned in ("rm -rf", "secret plans", "bye", "x.jsonl", "permission_mode", "title"):
            self.assertNotIn(banned, text)
        self.assertEqual(s.last("default", SID), {"event": "Stop", "time": 104, "tool": None})
        self.assertIsNone(s.last("other", SID))

    def test_bad_events_refused(self):
        s = hookevents.EventStore()
        for bad in ({}, {"hook_event_name": "Stop"}, ev(sid="../x"), ev(name="Bad Name!"), ev(sid=7),
                    ev(name=["x"])):
            with self.assertRaises(ValueError):
                s.add("default", bad, now=1)
        self.assertEqual(s.events("default", SID), [])

    def test_ring_buffer_and_session_cap(self):
        s = hookevents.EventStore()
        for i in range(hookevents.RING + 5):
            s.add("a", ev("PreToolUse", tool_name="T%d" % i), now=i)
        got = s.events("a", SID)
        self.assertEqual(len(got), hookevents.RING)
        self.assertEqual(got[0]["tool"], "T5")
        for i in range(hookevents.MAX_SESSIONS + 1):
            s.add("b", ev(sid="s-%d" % i), now=i)
        self.assertEqual(s.events("b", "s-0"), [])  # least recently updated dropped
        self.assertEqual(len(s.events("b", "s-%d" % hookevents.MAX_SESSIONS)), 1)

    def test_session_id_lowercased(self):
        s = hookevents.EventStore()
        s.add("a", ev(sid=SID.upper()), now=1)
        self.assertEqual(len(s.events("a", SID)), 1)

    def test_rate_per_account(self):
        s = hookevents.EventStore()
        self.assertTrue(all(s.allow("a", now=10.0 + i / 1000) for i in range(hookevents.RATE)))
        self.assertFalse(s.allow("a", now=10.5))
        self.assertTrue(s.allow("b", now=10.5))
        self.assertTrue(s.allow("a", now=11.2))


class RouteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="hookev."))
        cls.env = mock.patch.dict(os.environ, {"LOOPSTER_WEB_STATE": str(cls.tmp / "state")})
        cls.env.start()
        d = cls.tmp / "state" / "hooks"
        d.mkdir(parents=True)
        (d / "default.secret").write_text(SECRET + "\n", encoding="utf-8")
        cls.httpd = web_server.make_server(0, roots=[], token=TOKEN)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.env.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def post(self, body, header="default:" + SECRET, ctype="application/json", port=None, extra=()):
        c = http.client.HTTPConnection("127.0.0.1", port or self.port, timeout=10)
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        h = {"Content-Type": ctype, "Content-Length": str(len(raw)), "Host": "127.0.0.1:%d" % (port or self.port)}
        if header is not None:
            h["X-Loopster-Hook"] = header
        h.update(extra)
        c.request("POST", "/api/hooks/event", body=raw, headers=h)
        r = c.getresponse()
        out = r.status, r.read()
        c.close()
        return out

    def get(self, path):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", path, headers={"X-Loop-Token": TOKEN})  # token-only read (FEATURES § 13.6)
        r = c.getresponse()
        out = r.status, json.loads(r.read() or b"null")
        c.close()
        return out

    def test_accepts_and_stores(self):
        code, body = self.post(ev("PreToolUse", sid="11111111-2222-3333-4444-555555555555", tool_name="Read",
                                  tool_input={"file_path": "/etc/passwd"}))
        self.assertEqual((code, json.loads(body)), (200, {}))
        code, data = self.get("/api/sessions/events?account=default&session=11111111-2222-3333-4444-555555555555")
        self.assertEqual(code, 200)
        self.assertEqual([e["tool"] for e in data["events"]], ["Read"])
        self.assertNotIn("passwd", json.dumps(data))
        last = self.httpd.hook_events.last("default", "11111111-2222-3333-4444-555555555555")
        self.assertEqual(last["event"], "PreToolUse")

    def test_needs_no_write_token_or_origin(self):
        code, _ = self.post(ev("Stop"))
        self.assertEqual(code, 200)

    def test_secret_checked(self):
        for header in (None, "default:" + "cd" * 32, "default", "nobody:" + SECRET, "../x:" + SECRET, ""):
            code, body = self.post(ev("Stop"), header=header)
            self.assertEqual(code, 403, header)
            self.assertNotIn(b"secret", body)

    def test_peer_address_checked(self):
        with mock.patch.object(web_server, "HOOK_PEERS", frozenset({"10.9.9.9"})):
            code, _ = self.post(ev("Stop"))
        self.assertEqual(code, 403)

    def test_limits(self):
        code, _ = self.post(b"{" + b" " * (hookevents.BODY_MAX + 1) + b"}")
        self.assertEqual(code, 413)
        code, _ = self.post(ev("Stop"), ctype="text/plain")
        self.assertEqual(code, 415)
        code, _ = self.post(b"[1,2]")
        self.assertEqual(code, 400)
        code, _ = self.post(b"not json")
        self.assertEqual(code, 400)
        code, _ = self.post(ev(sid="bad id/.."))
        self.assertEqual(code, 400)

    def test_rate_limit(self):
        with mock.patch.object(self.httpd.hook_events, "allow", return_value=False):
            code, _ = self.post(ev("Stop"))
        self.assertEqual(code, 429)

    def test_events_read_checks(self):
        self.assertEqual(self.get("/api/sessions/events?account=default")[0], 400)
        self.assertEqual(self.get("/api/sessions/events?account=../x&session=" + SID)[0], 400)
        code, data = self.get("/api/sessions/events?account=default&session=" + "9" * 8)
        self.assertEqual((code, data["events"]), (200, []))

    def test_read_only_server_refuses(self):
        httpd = web_server.make_server(0, roots=[], read_only=True)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            code, _ = self.post(ev("Stop"), port=httpd.server_address[1])
            self.assertEqual(code, 405)
        finally:
            httpd.shutdown()
            httpd.server_close()


FAKE_CLAUDE = """#!/usr/bin/env python3
import sys
if sys.argv[1:] == ["--version"]:
    print("%s (Claude Code)")
"""


@unittest.skipIf(os.name == "nt", "POSIX file modes; Windows ACL path covered by accounts tests")
class InstallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hookinst."))
        self.kit = self.tmp / "kit"
        self.kit.mkdir()
        self.cfg = self.tmp / "home" / ".claude"
        self.cfg.mkdir(parents=True)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.fake("2.1.337")
        self.envp = mock.patch.dict(os.environ, {
            "HOME": str(self.tmp / "home"), "LOOPSTER_HOME": str(self.kit), "LOOPSTER_WEB_PORT": "8799",
            "LOOPSTER_WEB_STATE": str(self.kit / "web" / "state"), "CLAUDE_CONFIG_DIR": "",
            "PATH": str(self.bin) + os.pathsep + os.environ.get("PATH", "")})
        self.envp.start()
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        os.environ.pop("LOOPSTER_CLAUDE_BIN", None)  # the self-test exports its stub worker there
        self.settings = self.cfg / "settings.json"
        self.foreign = {"type": "command", "command": "echo hi"}
        self.settings.write_text(json.dumps({"model": "opus", "hooks": {
            "PreToolUse": [{"matcher": "Bash", "hooks": [self.foreign]}]}}, indent=2) + "\n", encoding="utf-8")
        os.chmod(self.settings, 0o640)

    def tearDown(self):
        self.envp.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def fake(self, version):
        p = self.bin / "claude"
        p.write_text(FAKE_CLAUDE % version, encoding="utf-8")
        p.chmod(0o755)

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = sessions.main(list(argv))
        return rc, out.getvalue(), err.getvalue()

    def ours(self, s):
        return [h for groups in s.get("hooks", {}).values() for g in groups for h in g.get("hooks", [])
                if hookevents.is_ours(h)]

    def backups(self):
        return sorted(self.cfg.glob("settings.json.loopster-*.bak"))

    def test_dry_run_writes_nothing(self):
        before = self.settings.read_bytes()
        rc, out, _ = self.run_cli("hooks", "install", "--account", "default", "--dry-run")
        self.assertEqual(rc, 0)
        self.assertIn("+", out)
        self.assertIn("/api/hooks/event", out)
        self.assertEqual(self.settings.read_bytes(), before)
        self.assertEqual(self.backups(), [])
        self.assertFalse((self.kit / "web" / "state" / "hooks").exists())

    def test_install_and_remove(self):
        rc, out, _ = self.run_cli("hooks", "install", "--account", "default")
        self.assertEqual(rc, 0, out)
        s = json.loads(self.settings.read_text(encoding="utf-8"))
        self.assertEqual(s["model"], "opus")
        self.assertIn(self.foreign, s["hooks"]["PreToolUse"][0]["hooks"])
        ours = self.ours(s)
        self.assertEqual(len(ours), len(hookevents.EVENTS))
        for ev_name in hookevents.EVENTS:
            self.assertEqual(len([h for g in s["hooks"][ev_name] for h in g["hooks"] if hookevents.is_ours(h)]), 1)
        sec = (self.kit / "web" / "state" / "hooks" / "default.secret")
        secret = sec.read_text(encoding="utf-8").strip()
        self.assertRegex(secret, r"^[0-9a-f]{64}$")
        self.assertEqual(stat.S_IMODE(sec.stat().st_mode), 0o600)
        h = ours[0]
        self.assertEqual(h["url"], "http://127.0.0.1:8799/api/hooks/event")
        self.assertEqual(h["headers"], {"X-Loopster-Hook": "default:" + secret})
        self.assertEqual((h["type"], h["timeout"], h["onFailure"]), ("http", 2, "continue"))
        self.assertNotIn(secret, out)  # the diff masks the secret
        self.assertEqual(stat.S_IMODE(self.settings.stat().st_mode), 0o640)
        self.assertEqual(len(self.backups()), 1)
        self.assertEqual(stat.S_IMODE(self.backups()[0].stat().st_mode), 0o600)
        # a second install replaces its own handlers, never duplicates them
        rc, _, _ = self.run_cli("hooks", "install", "--account", "default")
        self.assertEqual(rc, 0)
        s = json.loads(self.settings.read_text(encoding="utf-8"))
        self.assertEqual(len(self.ours(s)), len(hookevents.EVENTS))
        rc, out, _ = self.run_cli("hooks", "remove", "--account", "default")
        self.assertEqual(rc, 0)
        s = json.loads(self.settings.read_text(encoding="utf-8"))
        self.assertEqual(self.ours(s), [])
        self.assertEqual(s["hooks"], {"PreToolUse": [{"matcher": "Bash", "hooks": [self.foreign]}]})
        self.assertFalse(sec.exists())
        self.assertIn("-", out)

    def test_old_claude_gets_no_on_failure(self):
        self.fake("2.1.200")
        rc, _, _ = self.run_cli("hooks", "install", "--account", "default")
        self.assertEqual(rc, 0)
        self.assertTrue(all("onFailure" not in h for h in self.ours(json.loads(self.settings.read_text()))))

    def test_invalid_json_refused(self):
        self.settings.write_text("{not json", encoding="utf-8")
        rc, _, err = self.run_cli("hooks", "install", "--account", "default")
        self.assertEqual(rc, 1)
        self.assertIn("not valid JSON", err)
        self.assertEqual(self.settings.read_text(encoding="utf-8"), "{not json")
        self.assertEqual(self.backups(), [])

    def test_missing_settings_created(self):
        self.settings.unlink()
        rc, _, _ = self.run_cli("hooks", "install", "--account", "default")
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.ours(json.loads(self.settings.read_text()))), len(hookevents.EVENTS))

    def test_warnings(self):
        self.settings.write_text(json.dumps({"disableAllHooks": True, "allowedHttpHookUrls": ["https://x/*"]}))
        rc, out, err = self.run_cli("hooks", "install", "--account", "default", "--dry-run")
        self.assertEqual(rc, 0)
        self.assertIn("disableAllHooks", out + err)
        self.assertIn("allowedHttpHookUrls", out + err)

    def test_unknown_account(self):
        rc, _, err = self.run_cli("hooks", "install", "--account", "nobody")
        self.assertEqual(rc, 1)
        self.assertIn("nobody", err)


if __name__ == "__main__":
    unittest.main()
