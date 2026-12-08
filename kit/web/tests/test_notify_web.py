"""Notifications in the web (S015, FEATURES §§ 7.7, 7.10): GET /api/notify shows each channel configured or not
configured and never a value; POST /api/action notify-test needs the token, a known channel and sends one message
through the platform's own loopster/engine/notify.py (a local fake ntfy server here)."""
import http.server
import json
import os
import sys
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_controls_api as T  # noqa: E402

TOPIC = "loop-secrettopic0123456789"
NTFY_TOKEN = "tk_notify_secret_value_42"


class _Fake(http.server.BaseHTTPRequestHandler):
    posts = []

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("Content-Length") or 0)
        _Fake.posts.append((self.path, self.rfile.read(n).decode("utf-8", "replace")))
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *a):
        pass


class NotifyWebTest(T.ControlsApiBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.fake = http.server.HTTPServer(("127.0.0.1", 0), _Fake)
        threading.Thread(target=cls.fake.serve_forever, daemon=True).start()
        kh = cls.tmp / "kithome"
        kh.mkdir(mode=0o700)
        env = kh / "notify.env"
        env.write_text("NOTIFY_NTFY_URL=http://127.0.0.1:%d/%s\nNOTIFY_NTFY_TOKEN=%s\n"
                       % (cls.fake.server_address[1], TOPIC, NTFY_TOKEN), encoding="utf-8")
        env.chmod(0o600)
        os.environ["LOOPSTER_HOME"] = str(kh)   # restored by the base class's env patch

    @classmethod
    def tearDownClass(cls):
        cls.fake.shutdown()
        cls.fake.server_close()
        super().tearDownClass()

    def test_1_status_shows_configured_only(self):
        code, r = self.request("GET", "/api/notify?p=" + self.pid_new)
        self.assertEqual(code, 200, r)
        self.assertEqual(r["channels"]["ntfy"], "configured")
        self.assertEqual(r["channels"]["telegram"], "not configured")
        self.assertFalse(r["on"])
        raw = json.dumps(r)
        for secret in (TOPIC, NTFY_TOKEN, "127.0.0.1:%d" % self.fake.server_address[1]):
            self.assertNotIn(secret, raw)

    def test_2_send_test_needs_token_and_channel(self):
        n0 = len(_Fake.posts)
        code, _ = self.request("POST", "/api/action", {"p": self.pid_new, "action": "notify-test",
                                                       "args": {"channel": "ntfy"}}, token=None)
        self.assertEqual(code, 401)
        code, r = self.action(self.pid_new, "notify-test", {"channel": "pager"})
        self.assertEqual((code, r["field"]), (400, "channel"))
        code, r = self.action(self.pid_new, "notify-test", {"channel": "ntfy; rm -rf /"})
        self.assertEqual(code, 400)
        self.assertEqual(len(_Fake.posts), n0)

    def test_3_send_test_sends_one_message(self):
        n0 = len(_Fake.posts)
        code, r = self.action(self.pid_new, "notify-test", {"channel": "ntfy"})
        self.assertEqual(code, 200, r)
        self.assertEqual(r["result"], "done")
        self.assertEqual(len(_Fake.posts), n0 + 1)
        self.assertEqual(_Fake.posts[-1][0], "/" + TOPIC)
        self.assertNotIn(NTFY_TOKEN, json.dumps(r))
        # the top-level "channel" of FEATURES § 7.7 works too
        code, r = self.request("POST", "/api/action", {"p": self.pid_new, "action": "notify-test", "channel": "ntfy"})
        self.assertEqual(code, 200, r)
        self.assertEqual(len(_Fake.posts), n0 + 2)

    def test_4_unconfigured_channel_fails_cleanly(self):
        code, r = self.action(self.pid_new, "notify-test", {"channel": "telegram"})
        self.assertEqual(code, 500, r)
        self.assertIn("not configured", r["error"])

    def test_5_capabilities_list_the_action(self):
        code, r = self.get(self.pid_new)
        self.assertEqual(code, 200, r)
        self.assertIn("notify-test", r["capabilities"]["actions"])


if __name__ == "__main__":
    unittest.main()
