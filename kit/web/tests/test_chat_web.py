"""The web chat box (4.1 S040, FEATURES § 12.8): GET /api/chat (token-only read: targets and log), POST /api/chat
(token and Origin; chat.send refusals keep their status), the `/events` `chat` event without text (any change of
loopster/.state/chat.jsonl: a web send, a CLI send or a channel reply), and the page: /chat.js served, loaded by
index.html, no HTML sinks, fetches only the chat routes, the drawer toggle for the policy key `channel`."""
import http.client
import json
import os
import re
import sys
import threading
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_channel as tc  # noqa: E402

KIT = HERE.parent.parent
sys.path.insert(0, str(KIT / "web"))
sys.path.insert(0, str(KIT / "engine"))
import server as web_server  # noqa: E402
import channels  # noqa: E402
import chat  # noqa: E402

TOKEN = tc.TOKEN
WEB = KIT / "web"


class ChatRoutesTest(tc.Base):
    def setUp(self):
        super().setUp()
        self.httpd = web_server.make_server(0, roots=[self.root], token=TOKEN)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def req(self, method, path, body=None, token=True, origin=True):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        h = {"Host": "127.0.0.1:%d" % self.port}
        if token:
            h["X-Loop-Token"] = TOKEN
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h.update({"Content-Type": "application/json", "Content-Length": str(len(data))})
            if origin:
                h["Origin"] = "http://127.0.0.1:%d" % self.port
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        out = r.status, json.loads(r.read() or b"{}")
        c.close()
        return out

    def test_get_needs_token(self):
        self.assertEqual(self.req("GET", "/api/chat?p=" + self.pid, token=False)[0], 401)
        code, data = self.req("GET", "/api/chat?p=" + self.pid)
        self.assertEqual(code, 200)
        self.assertEqual(data["project"], self.pid)
        self.assertEqual([t["target"] for t in data["targets"]], ["note:S001"])
        self.assertTrue(data["targets"][0]["default"])
        self.assertIs(data["channel"], False)
        self.assertEqual(data["log"], [])
        self.assertIn("next attempt", data["note_running"])

    def test_get_unknown_project(self):
        self.assertEqual(self.req("GET", "/api/chat?p=nope")[0], 404)
        self.assertEqual(self.req("GET", "/api/chat")[0], 400)

    def test_post_needs_token_and_origin(self):
        body = {"p": self.pid, "target": "note:S001", "text": "hi"}
        self.assertEqual(self.req("POST", "/api/chat", body, token=False)[0], 401)
        self.assertEqual(self.req("POST", "/api/chat", body, origin=False)[0], 403)

    def test_post_refusals_keep_status(self):
        self.assertEqual(self.req("POST", "/api/chat", {"p": "nope", "target": "note:S001", "text": "x"})[0], 404)
        code, data = self.req("POST", "/api/chat", {"p": self.pid, "target": "channel:0123456789abcdef", "text": "x"})
        self.assertEqual((code, data["error"]), (403, chat.CHANNEL_OFF))
        self.assertEqual(self.req("POST", "/api/chat", {"p": self.pid, "target": "mail:x", "text": "x"})[0], 400)
        self.assertEqual(self.req("POST", "/api/chat", {"p": self.pid, "target": "note:S001", "text": 5})[0], 400)
        self.policy("on")
        code, _ = self.req("POST", "/api/chat", {"p": self.pid, "target": "channel:0123456789abcdef", "text": "x"})
        self.assertEqual(code, 404)
        cid, _secret = self.register()
        code, data = self.req("POST", "/api/chat", {"p": self.pid, "target": "channel:" + cid, "text": "/clear"})
        self.assertEqual(code, 400)

    def test_post_channel_queues_logs_and_lists(self):
        self.policy("on")
        cid, _secret = self.register()
        code, data = self.req("GET", "/api/chat?p=" + self.pid)
        self.assertIn("channel:" + cid, [t["target"] for t in data["targets"]])
        self.assertIs(data["channel"], True)
        code, data = self.req("POST", "/api/chat", {"p": self.pid, "target": "channel:" + cid, "text": "hello there"})
        self.assertEqual(code, 200, data)
        self.assertIs(data["ok"], True)
        self.assertEqual(data["entry"]["actor"][:4], "web:")
        self.assertNotIn(TOKEN, json.dumps(data))
        log = self.req("GET", "/api/chat?p=" + self.pid)[1]["log"]
        self.assertEqual([(e["text"], e["from"]) for e in log], [("hello there", "user")])
        self.assertEqual([m["content"] for m in channels.take(cid)], ["hello there"])

    def test_chat_event_without_text(self):
        """A change of chat.jsonl (here a channel-style reply appended by another process) sends `chat`."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request("GET", "/events?p=" + self.pid, headers={"Host": "127.0.0.1:%d" % self.port})
        r = c.getresponse()
        self.assertEqual(r.status, 200)
        buf = b""
        while b"event: snapshot" not in buf:
            buf += r.fp.readline()
        time.sleep(1.2)
        chat.append_log(self.root, {"time": time.time(), "actor": "session", "target": "channel:" + "a" * 16,
                                    "text": "secret words", "result": "", "from": "session"})
        end = time.monotonic() + 10
        got = None
        while time.monotonic() < end:
            line = r.fp.readline()
            if line.startswith(b"event: chat"):
                got = r.fp.readline()
                break
        c.close()
        self.assertIsNotNone(got, "no chat event")
        self.assertTrue(got.startswith(b"data: "))
        self.assertNotIn(b"secret words", got)
        self.assertIn("t", json.loads(got[6:]))


class ChatPageTest(unittest.TestCase):
    def test_static_and_index(self):
        self.assertEqual(web_server.STATIC["/chat.js"][0], "chat.js")
        html = (WEB / "index.html").read_text()
        self.assertIn('<script src="/chat.js" defer></script>', html)
        self.assertLess(html.index("/chat.js"), html.index("/app.js"))
        self.assertIn('id="chat"', html)

    def test_no_html_sinks_and_only_chat_routes(self):
        js = (WEB / "chat.js").read_text()
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function",
                    ".style."):
            self.assertNotIn(bad, js)
        self.assertEqual(set(re.findall(r'"(/api/[a-z/]+)', js)), {"/api/chat"})

    def test_drawer_toggle_and_chat_event(self):
        app = (WEB / "app.js").read_text()
        self.assertIn("Chat into terminal sessions (preview)", app)
        self.assertIn("channel:", app.replace(" ", ""))
        self.assertIn('addEventListener("chat"', app)


if __name__ == "__main__":
    unittest.main()
