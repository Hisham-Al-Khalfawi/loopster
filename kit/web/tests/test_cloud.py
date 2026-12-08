"""Claude Code cloud sessions (4.1 S031, FEATURES § 12.5): `kit/engine/cloud.py` (ids and links, the registry,
create, register, send with the message on stdin, remove, rate and one child at a time), `loop-kit cloud` and the
web routes `GET /api/cloud` / `POST /api/cloud` (token). A fake `claude` on PATH records argv, stdin and cwd; no
real cloud session is contacted."""
import http.client
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
WEB = HERE.parent
KIT = WEB.parent
sys.path.insert(0, str(WEB))
sys.path.insert(0, str(KIT / "engine"))
sys.path.insert(0, str(KIT))
import cloud  # noqa: E402
import server as web_server  # noqa: E402

SID = "session_01AbCdEfGh"
TOKEN = "t" * 43
FAKE_CLAUDE = r"""#!/usr/bin/env python3
import json, os, sys
argv = sys.argv[1:]
stdin = "" if sys.stdin is None or sys.stdin.closed else sys.stdin.read()
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps({"argv": argv, "stdin": stdin, "cwd": os.getcwd(),
                        "cfg": os.environ.get("CLAUDE_CONFIG_DIR", "")}) + "\n")
mode = os.environ.get("FAKE_MODE", "")
if argv[:1] == ["--cloud"]:
    if mode == "nolink":
        print("Created.\nline2\nline3\nline4\nline5\nline6")
    else:
        print("Creating cloud session...\nOpen https://claude.ai/code/session_01NewNewNew?x=1 to follow it")
    sys.exit(0)
if mode == "config":
    sys.stderr.write("Not logged in to claude.ai (token sk-abcdefghijk)\n"); sys.exit(1)
sid = argv[argv.index("--cloud") + 1]
if "Gone" in sid:
    print(json.dumps({"ok": False, "session_id": sid, "error": "session archived\x1b[31m"}))
else:
    print(json.dumps({"ok": True, "session_id": sid, "url": "https://claude.ai/code/" + sid}))
"""


class Base(unittest.TestCase):
    def setUp(self):
        cloud._tries.clear()
        self.tmp = Path(tempfile.mkdtemp(prefix="cloud-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / "home"
        self.kit = self.home / ".claude" / "loop-kit"
        self.kit.mkdir(parents=True)
        (self.home / ".claude-work").mkdir()
        self.root = os.path.realpath(str(self.tmp / "proj"))
        os.makedirs(os.path.join(self.root, "loopster", ".state"))
        Path(self.root, "loopster", "runner.sh").write_text("#!/bin/sh\n")
        Path(self.root, "loopster", "TASKS.md").write_text("# t\n\n## A\n\n- [ ] **S001** {rung:opus-high est:5m} x\n")
        bindir = self.tmp / "bin"
        bindir.mkdir()
        fake = bindir / "claude"
        fake.write_text(FAKE_CLAUDE)
        fake.chmod(0o755)
        self.log = self.tmp / "fake.log"
        env = {"HOME": str(self.home), "PATH": str(bindir) + os.pathsep + os.environ.get("PATH", ""),
               "LOOPSTER_HOME": str(self.kit), "LOOPSTER_CONFIG": str(self.tmp / "none.env"),
               "FAKE_LOG": str(self.log), "LOOPSTER_WEB_ROOTS": str(self.tmp / "none"),
               "LOOPSTER_WEB_STATE": str(self.tmp / "state"), "FAKE_MODE": ""}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        for k in ("CLAUDE_CONFIG_DIR", "LOOPSTER_CLAUDE_BIN"):
            os.environ.pop(k, None)

    def accounts(self):
        conf = self.kit / "accounts.conf"
        conf.write_text("[default]\nconfig_dir = ~/.claude\n\n[work]\nconfig_dir = ~/.claude-work\n")
        os.chmod(conf, 0o600)

    def calls(self):
        return [json.loads(x) for x in self.log.read_text().splitlines()] if self.log.exists() else []

    def reg(self):
        return json.loads((self.kit / "cloud-sessions.json").read_text())


class IdTest(Base):
    def test_id_and_url_forms(self):
        for ref in (SID, "claude.ai/code/" + SID, "https://claude.ai/code/" + SID, "https://claude.ai/code/" + SID
                    + "?tab=1&x=y", "cse_" + "a" * 64):
            self.assertIn(cloud.parse_ref(ref), (SID, "cse_" + "a" * 64), ref)
        self.assertEqual(cloud.link(SID), "https://claude.ai/code/" + SID)

    def test_other_links_refused(self):
        for bad in ("", "session_short", "sess_01AbCdEfGh", "http://claude.ai/code/" + SID,
                    "https://evil.example/code/" + SID, "https://claude.ai.evil.com/code/" + SID,
                    "https://claude.ai/chat/" + SID, "javascript:alert(1)", SID + "/../x", SID + " ",
                    "https://claude.ai/code/" + SID + "#frag", "cse_" + "a" * 65, "https://user@claude.ai/code/" + SID,
                    "session_01AbCd-fGh", SID + "\n"):
            with self.assertRaises(cloud.CloudError, msg=bad):
                cloud.parse_ref(bad)
        with self.assertRaises(cloud.CloudError):
            cloud.link("javascript:x")

    def test_find_link_in_output(self):
        self.assertEqual(cloud.find_id("see https://claude.ai/code/session_01NewNewNew?x=1 now"), "session_01NewNewNew")
        self.assertIsNone(cloud.find_id("see https://claude.ai/chat/session_01NewNewNew"))
        self.assertIsNone(cloud.find_id("nothing here"))


class RegistryTest(Base):
    def test_add_list_remove(self):
        e = cloud.add("https://claude.ai/code/" + SID, title="Fix it", platform="proj-abc123", now=100)
        self.assertEqual(e["id"], SID)
        self.assertEqual(e["account"], "default")
        d = self.reg()
        self.assertEqual(d["version"], 1)
        self.assertEqual([s["id"] for s in d["sessions"]], [SID])
        self.assertEqual(sorted(d["sessions"][0]), sorted(cloud.FIELDS))
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(os.stat(self.kit / "cloud-sessions.json").st_mode), 0o600)
        rows = cloud.list_sessions()
        self.assertEqual(rows[0]["link"], "https://claude.ai/code/" + SID)
        with self.assertRaises(cloud.CloudError):
            cloud.add(SID)  # duplicate
        cloud.remove(SID)
        self.assertEqual(self.reg()["sessions"], [])
        with self.assertRaises(cloud.NotRegistered):
            cloud.remove(SID)
        self.assertEqual(self.calls(), [])  # remove never runs claude (never archives the cloud session)

    def test_unknown_account_and_cap(self):
        with self.assertRaises(cloud.CloudError):
            cloud.add(SID, account="nobody")
        self.accounts()
        self.assertEqual(cloud.add(SID, account="work")["account"], "work")
        with mock.patch.object(cloud, "MAX_ENTRIES", 1):
            with self.assertRaises(cloud.CloudError):
                cloud.add("cse_0123456789")

    def test_no_registry_writes_nothing(self):
        self.assertEqual(cloud.list_sessions(), [])
        self.assertFalse((self.kit / "cloud-sessions.json").exists())

    def test_junk_registry_entries_dropped(self):
        (self.kit / "cloud-sessions.json").write_text(json.dumps({"version": 1, "sessions": [
            {"id": "javascript:x"}, "junk", {"id": SID, "title": "<b>x</b>" * 50, "account": "default"}]}))
        rows = cloud.list_sessions()
        self.assertEqual([r["id"] for r in rows], [SID])
        self.assertLessEqual(len(rows[0]["title"]), 80)


class CreateTest(Base):
    def test_create_registers_the_link(self):
        r = cloud.create("Fix the flaky test", root=self.root, platform="proj-1", now=50)
        self.assertTrue(r["ok"])
        self.assertEqual(r["id"], "session_01NewNewNew")
        c = self.calls()[0]
        self.assertEqual(c["argv"], ["--cloud", "Fix the flaky test"])
        self.assertEqual(os.path.realpath(c["cwd"]), self.root)
        self.assertEqual(c["stdin"], "")
        e = self.reg()["sessions"][0]
        self.assertEqual((e["id"], e["title"], e["platform"], e["created"]), ("session_01NewNewNew",
                                                                              "Fix the flaky test", "proj-1", 50))

    def test_create_without_link_prints_tail(self):
        os.environ["FAKE_MODE"] = "nolink"
        r = cloud.create("x" * 100, root=self.root)
        self.assertFalse(r["ok"])
        self.assertEqual(r["tail"], ["line2", "line3", "line4", "line5", "line6"])
        self.assertIn("loopster cloud add", r["error"])
        self.assertFalse((self.kit / "cloud-sessions.json").exists())

    def test_task_checks(self):
        for bad in ("", "-p", "/clear", "!rm", "a\x00b", "x" * 4001):
            with self.assertRaises(cloud.CloudError, msg=repr(bad)):
                cloud.create(bad, root=self.root)
        self.assertEqual(self.calls(), [])

    def test_cmd_metacharacters_refused_for_claude_cmd(self):
        with self.assertRaises(cloud.CloudError):
            cloud.check_task("a & del x", exe="C:\\bin\\claude.cmd")
        cloud.check_task("a & b", exe="/usr/bin/claude")

    def test_account_environment(self):
        self.accounts()
        cloud.create("task", account="work", root=self.root)
        self.assertEqual(self.calls()[0]["cfg"], str(self.home / ".claude-work"))

    def test_timeout(self):
        def boom(*a, **k):
            raise subprocess.TimeoutExpired("claude", 120)
        with self.assertRaises(cloud.ChildError) as cm:
            cloud.create("task", root=self.root, run=boom)
        self.assertEqual(cm.exception.code, 504)


class SendTest(Base):
    def test_message_on_stdin_and_result(self):
        cloud.add(SID)
        r = cloud.send(SID, "please also update the docs", now=1000)
        self.assertTrue(r["ok"])
        c = self.calls()[0]
        self.assertEqual(c["argv"], ["-p", "--cloud", SID, "--output-format", "json"])
        self.assertEqual(c["stdin"], "please also update the docs")
        self.assertNotIn("please", " ".join(c["argv"]))
        e = self.reg()["sessions"][0]
        self.assertEqual((e["last_sent"], e["last_result"]), (1000, "sent"))

    def test_archived_session_error_cleaned(self):
        gone = "session_GoneGoneGone"
        cloud.add(gone)
        r = cloud.send(gone, "hi", now=1000)
        self.assertFalse(r["ok"])
        self.assertEqual(r["result"], "error: session archived[31m")
        self.assertNotIn("\x1b", self.reg()["sessions"][0]["last_result"])

    def test_config_error_masked(self):
        cloud.add(SID)
        os.environ["FAKE_MODE"] = "config"
        r = cloud.send(SID, "hi", now=1000)
        self.assertFalse(r["ok"])
        self.assertTrue(r["result"].startswith("configuration error: Not logged in"))
        self.assertNotIn("sk-abcdefghijk", r["result"])

    def test_rate_and_checks(self):
        cloud.add(SID)
        cloud.send(SID, "one", now=1000)
        with self.assertRaises(cloud.RateLimited):
            cloud.send(SID, "two", now=1003)
        cloud.send(SID, "three", now=1006)
        for bad in ("", "/compact", "!ls", "a\x00", "x" * 8001):
            with self.assertRaises(cloud.CloudError, msg=repr(bad)):
                cloud.send(SID, bad, now=5000)
        with self.assertRaises(cloud.NotRegistered):
            cloud.send("cse_0123456789", "hi", now=5000)
        self.assertEqual(len(self.calls()), 2)

    def test_one_child_at_a_time(self):
        cloud.add(SID)
        with cloud._child_lock:
            with self.assertRaises(cloud.Busy):
                cloud.send(SID, "hi", now=1000)


class CliTest(Base):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cloud.main(list(argv))
        return rc, out.getvalue(), err.getvalue()

    def test_cli_flow(self):
        rc, out, _ = self.run_cli("add", "https://claude.ai/code/" + SID, "--title", "T", "--project", self.root)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.reg()["sessions"][0]["platform"], web_server.platform_id(self.root))
        rc, out, _ = self.run_cli("list", "--json")
        self.assertEqual(json.loads(out)[0]["id"], SID)
        rc, out, _ = self.run_cli("list")
        self.assertIn("https://claude.ai/code/" + SID, out)
        rc, out, _ = self.run_cli("send", SID, "hello")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.calls()[-1]["stdin"], "hello")
        rc, out, _ = self.run_cli("remove", SID)
        self.assertEqual(rc, 0)
        rc, _, err = self.run_cli("add", "https://evil.example/x")
        self.assertEqual(rc, 1)
        self.assertIn("cloud:", err)

    def test_cli_new_states_the_upload(self):
        cwd = os.getcwd()
        os.chdir(os.path.join(self.root, "loopster"))
        self.addCleanup(os.chdir, cwd)
        rc, out, _ = self.run_cli("new", "Do the thing")
        self.assertEqual(rc, 0, out)
        self.assertIn("uploads a copy of the local repository", out)
        self.assertEqual(os.path.realpath(self.calls()[0]["cwd"]), self.root)
        self.assertEqual(self.reg()["sessions"][0]["platform"], web_server.platform_id(self.root))


class WebTest(Base):
    def serve(self):
        httpd = web_server.make_server(0, roots=[self.root], token=TOKEN,
                                     token_path=str(self.tmp / "token"))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        self.port = httpd.server_address[1]

    def req(self, method, path, body=None, token=TOKEN):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        data = json.dumps(body).encode() if body is not None else None
        h = {"Host": "127.0.0.1:%d" % self.port}
        if token:  # GET /api/cloud is a token-only read too (FEATURES § 13.6, sessions.view)
            h["X-Loop-Token"] = token
        if method == "POST":
            h.update({"Origin": "http://127.0.0.1:%d" % self.port, "Content-Type": "application/json"})
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        out = json.loads(r.read() or b"null")
        c.close()
        return r.status, out

    def test_get_and_post_flow(self):
        self.serve()
        st, d = self.req("GET", "/api/cloud")
        self.assertEqual(st, 200)
        self.assertEqual(d["sessions"], [])
        self.assertIn("uploads a copy of the local repository", d["statement"])
        self.assertEqual(self.req("POST", "/api/cloud", {"action": "add", "ref": SID}, token=None)[0], 401)
        st, d = self.req("POST", "/api/cloud", {"action": "add", "ref": "https://claude.ai/code/" + SID,
                                                "title": "T", "project": web_server.platform_id(self.root)})
        self.assertEqual(st, 200, d)
        st, d = self.req("GET", "/api/cloud")
        self.assertEqual(d["sessions"][0]["link"], "https://claude.ai/code/" + SID)
        st, d = self.req("POST", "/api/cloud", {"action": "send", "id": SID, "message": "hi there"})
        self.assertEqual(st, 200, d)
        self.assertTrue(d["ok"])
        self.assertEqual(self.calls()[-1]["stdin"], "hi there")
        self.assertEqual(self.req("POST", "/api/cloud", {"action": "send", "id": SID, "message": "again"})[0], 429)
        log = Path(self.root, "loopster", ".state", "controls.log").read_text()
        self.assertIn('"cloud"', log)
        self.assertNotIn("hi there", log)
        st, d = self.req("POST", "/api/cloud", {"action": "remove", "id": SID})
        self.assertEqual(st, 200, d)
        self.assertEqual(self.req("POST", "/api/cloud", {"action": "remove", "id": SID})[0], 404)

    def test_post_errors(self):
        self.serve()
        self.assertEqual(self.req("POST", "/api/cloud", {"action": "bogus"})[0], 400)
        self.assertEqual(self.req("POST", "/api/cloud", {"action": "add", "ref": "https://evil.example/x"})[0], 400)
        self.assertEqual(self.req("POST", "/api/cloud", {"action": "new", "task": "x",
                                                         "project": web_server.platform_id(self.root)})[0], 400)
        self.assertEqual(self.req("POST", "/api/cloud", {"action": "new", "task": "x", "confirm": True,
                                                         "project": "nope-000000"})[0], 404)
        st, d = self.req("POST", "/api/cloud", {"action": "new", "task": "Do it", "confirm": True,
                                                "project": web_server.platform_id(self.root)})
        self.assertEqual(st, 200, d)
        self.assertEqual(d["id"], "session_01NewNewNew")
        self.assertEqual(os.path.realpath(self.calls()[-1]["cwd"]), self.root)


class PageTest(unittest.TestCase):
    def test_page_has_cloud_card_and_safe_links(self):
        js = (WEB / "sessions.js").read_text(encoding="utf-8")
        html = (WEB / "sessions.html").read_text(encoding="utf-8")
        self.assertIn('id="cloud-card"', html)
        self.assertIn("/api/cloud", js)
        self.assertIn("noopener noreferrer", js)
        self.assertIn("X-Loop-Token", js)
        self.assertNotIn("localStorage.setItem", js)


if __name__ == "__main__":
    unittest.main()
