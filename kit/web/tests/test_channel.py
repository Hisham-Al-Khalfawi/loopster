"""Preview channel route into terminal sessions (FEATURES § 12.9, S039): the machine policy key `channel`
(default off), the registrations and queues in engine/channels.py, the routes GET /api/channels,
GET /api/channel/poll and POST /api/channel/reply (403 while the key is off), the chat target, the
`loop-kit chat channel` setup text, and the stdio MCP server engine/channel/server.py driven by a JSON-RPC
harness over its stdin and stdout (no real Claude session)."""
import contextlib
import http.client
import io
import json
import os
import queue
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
KIT = Path(HERE).resolve().parents[1]
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, str(KIT / "engine"))
sys.path.insert(0, str(KIT))

import server as web_server  # noqa: E402
import channels  # noqa: E402
import chat  # noqa: E402
import controls  # noqa: E402

TOKEN = "t0ken-for-channel-tests-" + "q" * 20
SERVER = KIT / "engine" / "channel" / "server.py"
TASKS = "# Tasks\n\n## Steps\n\n- [ ] **S001** {rung:opus-medium est:5m tok:1M} One. Verify: true.\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="channel-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.kit = self.tmp / "home" / ".claude" / "loop-kit"
        self.kit.mkdir(parents=True)
        self.root = os.path.realpath(str(self.tmp / "projects" / "proj"))
        Path(self.root, "loopster", ".state").mkdir(parents=True)
        Path(self.root, "loopster", "runner.sh").write_text("#!/bin/sh\n")
        Path(self.root, "loopster", "TASKS.md").write_text(TASKS)
        self.env = {"HOME": str(self.tmp / "home"), "LOOPSTER_HOME": str(self.kit),
                    "LOOPSTER_CONFIG": str(self.tmp / "none.env"), "LOOPSTER_POLICY": str(self.kit / "policy.json"),
                    "LOOPSTER_WEB_STATE": str(self.kit / "web" / "state"), "LOOPSTER_WEB_ROOTS": str(self.tmp / "projects"),
                    "LOOPSTER_CONTROLS_ACTOR": "tester"}
        p = mock.patch.dict(os.environ, self.env)
        p.start()
        self.addCleanup(p.stop)
        self.pid = chat.platform_id(self.root)

    def policy(self, value):
        with contextlib.redirect_stderr(io.StringIO()):
            controls.policy_set({"channel": value})

    def register(self):
        """A registration as the server makes it, owned by this (live) test process."""
        return channels.register(self.root, os.getpid(), os.getpid())


class PolicyTest(Base):
    def test_key_default_off_and_values(self):
        self.assertFalse(channels.on())
        self.assertFalse(chat.channel_on())
        self.assertEqual(controls.validate_policy({"channel": "on"}), {"channel": "on"})
        self.assertEqual(controls.validate_policy({"channel": "off"}), {"channel": "off"})
        with self.assertRaises(controls.ControlError):
            controls.validate_policy({"channel": "yes"})
        self.assertEqual(controls.policy_cli_changes("channel", ["on"]), {"channel": "on"})
        with self.assertRaises(controls.ControlError):
            controls.policy_cli_changes("channel", ["maybe"])
        self.policy("on")
        self.assertTrue(channels.on())
        self.assertTrue(chat.channel_on())

    def test_turning_off_drops_queued_messages(self):
        self.policy("on")
        cid, _ = self.register()
        channels.enqueue(cid, "hello", "admin", self.pid, self.root)
        self.assertTrue(channels.queue_path(cid).exists())
        self.policy("off")
        self.assertFalse(channels.queue_path(cid).exists())
        self.assertEqual(channels.take(cid), [])


class RegistryTest(Base):
    def test_register_file_private_and_check(self):
        self.policy("on")
        cid, secret = self.register()
        self.assertRegex(cid, r"^[0-9a-f]{16}$")
        self.assertRegex(secret, r"^[0-9a-f]{64}$")
        f = channels.state_dir() / (cid + ".json")
        if os.name != "nt":
            self.assertEqual(f.stat().st_mode & 0o777, 0o600)
            self.assertEqual(channels.state_dir().stat().st_mode & 0o777, 0o700)
        self.assertEqual(channels.check("%s:%s" % (cid, secret)), cid)
        for bad in ("%s:%s" % (cid, "0" * 64), cid, "", "x:y", "%s:%s" % ("f" * 16, secret)):
            self.assertIsNone(channels.check(bad), bad)
        ids = [c["id"] for c in channels.live()]
        self.assertEqual(ids, [cid])
        self.assertNotIn(secret, json.dumps(channels.live()))
        channels.unregister(cid)
        self.assertFalse(f.exists())

    def test_dead_parent_is_removed(self):
        self.policy("on")
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()
        cid, _ = channels.register(self.root, os.getpid(), p.pid)
        self.assertEqual(channels.live(), [])
        self.assertFalse((channels.state_dir() / (cid + ".json")).exists())

    def test_queue_limits(self):
        self.policy("on")
        cid, _ = self.register()
        now = 1_800_000_000.0
        for i in range(10):
            channels.enqueue(cid, "m%d" % i, "admin", self.pid, self.root, now=now)
        with self.assertRaises(channels.Full):
            channels.enqueue(cid, "rate", "admin", self.pid, self.root, now=now + 1)
        for i in range(10):
            channels.enqueue(cid, "n%d" % i, "admin", self.pid, self.root, now=now + 61)
        with self.assertRaises(channels.Full):          # 20 waiting
            channels.enqueue(cid, "full", "admin", self.pid, self.root, now=now + 200)
        got = channels.take(cid)
        self.assertEqual(len(got), 20)
        self.assertEqual(set(got[0]), {"msg_id", "content", "sender", "project"})
        self.assertEqual(channels.msg_root(cid, got[0]["msg_id"]), self.root)
        with self.assertRaises(channels.Unknown):
            channels.enqueue("0" * 16, "x", "admin", self.pid, self.root)


class ChatTest(Base):
    def test_chat_target_and_send(self):
        self.policy("on")
        cid, _ = self.register()
        t = chat.targets(self.root, collect=lambda: {"accounts": []})
        self.assertIn("channel:" + cid, [x["target"] for x in t["targets"]])
        r = chat.send(self.root, "channel:" + cid, "hello there", actor="admin")
        self.assertTrue(r["ok"])
        msgs = channels.take(cid)
        self.assertEqual([(m["content"], m["sender"], m["project"]) for m in msgs], [("hello there", "admin", self.pid)])
        with self.assertRaises(chat.NotFound):
            chat.send(self.root, "channel:" + "e" * 16, "hi", actor="admin")

    def test_chat_target_hidden_while_off(self):
        self.policy("on")
        cid, _ = self.register()
        self.policy("off")
        t = chat.targets(self.root, collect=lambda: {"accounts": []})
        self.assertNotIn("channel:" + cid, [x["target"] for x in t["targets"]])

    def test_chat_channel_setup_text(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = chat.main(["channel"])
        text = out.getvalue()
        self.assertEqual(rc, 0)
        self.assertIn("claude mcp add --scope user loopster -- ", text)
        self.assertIn(str(SERVER.resolve()), text)
        self.assertIn('"mcpServers"', text)
        self.assertIn("claude --dangerously-load-development-channels server:loopster", text)
        self.assertIn("off", text)


class ServerHarness:
    """engine/channel/server.py over newline-delimited JSON-RPC on stdin and stdout."""

    def __init__(self, env, cwd):
        self.p = subprocess.Popen([sys.executable, "-B", str(SERVER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, env=env, cwd=cwd)
        self.lines = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        self.n = 0

    def _read(self):
        for line in self.p.stdout:
            self.lines.put(json.loads(line.decode("utf-8")))

    def send(self, method, params=None, notify=False):
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        if not notify:
            self.n += 1
            msg["id"] = self.n
        self.p.stdin.write((json.dumps(msg) + "\n").encode())
        self.p.stdin.flush()
        return None if notify else self.n

    def next(self, timeout=10):
        return self.lines.get(timeout=timeout)

    def call(self, method, params=None):
        mid = self.send(method, params)
        while True:
            m = self.next()
            if m.get("id") == mid:
                return m

    def close(self):
        try:
            self.p.stdin.close()
        except OSError:
            pass
        try:
            self.p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()
        self.p.stdout.close()


class RoutesTest(Base):
    def setUp(self):
        super().setUp()
        self.httpd = web_server.make_server(0, roots=[self.root], token=TOKEN)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def req(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        h = {"Host": "127.0.0.1:%d" % self.port}
        h.update(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h.update({"Content-Type": "application/json", "Content-Length": str(len(data))})
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        out = r.status, json.loads(r.read() or b"{}")
        c.close()
        return out

    def test_routes_answer_403_while_off(self):
        cid = "0123456789abcdef"
        hdr = {channels.HEADER: cid + ":" + "0" * 64}
        for method, path, body, h in (("GET", "/api/channels", None, {"X-Loop-Token": TOKEN}),
                                      ("GET", "/api/channel/poll?id=" + cid + "&wait=0", None, hdr),
                                      ("POST", "/api/channel/reply", {"msg_id": "a" * 12, "text": "x"}, hdr)):
            code, data = self.req(method, path, body, h)
            self.assertEqual(code, 403, path)
            self.assertEqual(data.get("error"), "the terminal chat channel is off on this machine", path)
        with self.assertRaises(chat.Refused):
            chat.send(self.root, "channel:" + cid, "hi")

    def test_channels_list_needs_token(self):
        self.policy("on")
        cid, secret = self.register()
        self.assertEqual(self.req("GET", "/api/channels")[0], 401)
        code, data = self.req("GET", "/api/channels", headers={"X-Loop-Token": TOKEN})
        self.assertEqual(code, 200)
        self.assertEqual([(c["id"], c["project"]) for c in data["channels"]], [(cid, self.pid)])
        self.assertNotIn(secret, json.dumps(data))

    def test_poll_and_reply_check_the_secret(self):
        self.policy("on")
        cid, secret = self.register()
        bad = {channels.HEADER: cid + ":" + "0" * 64}
        good = {channels.HEADER: cid + ":" + secret}
        self.assertEqual(self.req("GET", "/api/channel/poll?id=%s&wait=0" % cid, headers=bad)[0], 403)
        self.assertEqual(self.req("GET", "/api/channel/poll?id=%s&wait=0" % cid, headers=good), (200, {"messages": []}))
        chat.send(self.root, "channel:" + cid, "ping", actor="admin")
        code, data = self.req("GET", "/api/channel/poll?id=%s&wait=5" % cid, headers=good)
        self.assertEqual(code, 200)
        [m] = data["messages"]
        self.assertEqual((m["content"], m["sender"], m["project"]), ("ping", "admin", self.pid))
        self.assertEqual(self.req("POST", "/api/channel/reply", {"msg_id": m["msg_id"], "text": "pong"}, bad)[0], 403)
        self.assertEqual(self.req("POST", "/api/channel/reply", {"msg_id": "b" * 12, "text": "x"}, good)[0], 404)
        self.assertEqual(self.req("POST", "/api/channel/reply", {"msg_id": m["msg_id"], "text": "pong\x07"}, good),
                         (200, {"ok": True}))
        last = chat.read_log(self.root, 1)[0]
        self.assertEqual((last["from"], last["text"], last["target"]), ("session", "pong", "channel:" + cid))

    def server_env(self):
        env = dict(os.environ)
        env.update(self.env)
        env["LOOPSTER_WEB_PORT"] = str(self.port)
        return env

    def test_server_off_registers_nothing(self):
        h = ServerHarness(self.server_env(), self.root)
        self.addCleanup(h.close)
        r = h.call("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                  "clientInfo": {"name": "test", "version": "0"}})["result"]
        self.assertEqual(r["capabilities"]["experimental"], {"claude/channel": {}})
        self.assertNotIn("claude/channel/permission", json.dumps(r["capabilities"]))
        self.assertEqual(r["protocolVersion"], "2025-06-18")
        self.assertEqual(r["serverInfo"]["name"], "loopster")
        self.assertIn("off on this machine", r["instructions"])
        h.send("notifications/initialized", notify=True)
        tools = h.call("tools/list")["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], ["reply"])
        res = h.call("tools/call", {"name": "reply", "arguments": {"msg_id": "a" * 12, "text": "x"}})["result"]
        self.assertTrue(res.get("isError"))
        self.assertEqual(h.call("ping")["result"], {})
        self.assertEqual(h.call("nope/nope")["error"]["code"], -32601)
        d = channels.state_dir()
        self.assertEqual(list(d.glob("*.json")) if d.exists() else [], [])

    def test_server_round_trip(self):
        self.policy("on")
        h = ServerHarness(self.server_env(), self.root)
        self.addCleanup(h.close)
        r = h.call("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                  "clientInfo": {"name": "test", "version": "0"}})["result"]
        self.assertIn("reply tool", r["instructions"])
        h.send("notifications/initialized", notify=True)
        [c] = channels.live()
        self.assertEqual(c["cwd"], self.root)
        self.assertEqual(c["pid"], h.p.pid)
        chat.send(self.root, "channel:" + c["id"], "hello session", actor="admin")
        n = h.next(timeout=15)
        self.assertEqual(n["method"], "notifications/claude/channel")
        self.assertNotIn("id", n)
        self.assertEqual(n["params"]["content"], "hello session")
        meta = n["params"]["meta"]
        self.assertEqual((meta["sender"], meta["project"]), ("admin", self.pid))
        res = h.call("tools/call", {"name": "reply", "arguments": {"msg_id": meta["msg_id"], "text": "hi back"}})
        self.assertFalse(res["result"].get("isError"), res)
        last = chat.read_log(self.root, 1)[0]
        self.assertEqual((last["from"], last["text"]), ("session", "hi back"))
        h.close()
        self.assertEqual(channels.live(), [])


class FileTransportTest(Base):
    """4.12 (HUB-REMOTE § 4.2): the channel server reads its own queue file and writes its replies to the chat
    log itself, so terminal chat works while `loopster web` is off on this machine."""

    def server_env(self):
        import socket
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()                                # nothing listens there: no web server
        env = dict(os.environ)
        env.update(self.env)
        env["LOOPSTER_WEB_PORT"] = str(port)
        return env

    def start(self):
        h = ServerHarness(self.server_env(), self.root)
        self.addCleanup(h.close)
        h.call("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                              "clientInfo": {"name": "test", "version": "0"}})
        h.send("notifications/initialized", notify=True)
        [c] = channels.live()
        return h, c["id"]

    def test_message_and_reply_without_web_server(self):
        self.policy("on")
        h, cid = self.start()
        out = chat.send(self.root, "channel:" + cid, "hello offline", actor="admin")
        self.assertNotIn("loopster web", out["result"])
        n = h.next(timeout=10)
        self.assertEqual(n["method"], "notifications/claude/channel")
        self.assertEqual(n["params"]["content"], "hello offline")
        meta = n["params"]["meta"]
        self.assertEqual((meta["sender"], meta["project"]), ("admin", self.pid))
        self.assertEqual(channels.take(cid), [])
        bad = h.call("tools/call", {"name": "reply", "arguments": {"msg_id": "b" * 12, "text": "x"}})["result"]
        self.assertTrue(bad.get("isError"))
        res = h.call("tools/call", {"name": "reply", "arguments": {"msg_id": meta["msg_id"], "text": "back\x07 here"}})
        self.assertFalse(res["result"].get("isError"), res)
        last = chat.read_log(self.root, 1)[0]
        self.assertEqual((last["from"], last["actor"], last["text"], last["target"], last["msg_id"]),
                         ("session", "session", "back here", "channel:" + cid, meta["msg_id"]))
        if os.name == "posix":
            self.assertEqual(chat.log_path(self.root).stat().st_mode & 0o777, 0o600)

    def test_nothing_delivered_or_replied_while_off(self):
        self.policy("on")
        h, cid = self.start()
        chat.send(self.root, "channel:" + cid, "first", actor="admin")
        meta = h.next(timeout=10)["params"]["meta"]
        self.policy("off")
        res = h.call("tools/call", {"name": "reply", "arguments": {"msg_id": meta["msg_id"], "text": "late"}})
        self.assertTrue(res["result"].get("isError"))
        self.assertIn("off", res["result"]["content"][0]["text"])
        self.assertEqual([r.get("from") for r in chat.read_log(self.root, 0)], ["user"])   # no reply logged


if __name__ == "__main__":
    unittest.main()
