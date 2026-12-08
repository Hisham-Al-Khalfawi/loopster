"""Write-path security (S018, CONTROLS § 6): token file, POST checks in order, rate limit, rotate,
--read-only, --start / --token / --stop token handling."""
import contextlib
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
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import server as web_server  # noqa: E402

TOKEN = "t0ken-for-tests-" + "x" * 27


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class ServerBase(unittest.TestCase):
    read_only = False

    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="loop-web-auth-")
        self.addCleanup(shutil.rmtree, self.state)
        self.token_path = os.path.join(self.state, "token")
        web_server.write_token(self.token_path, TOKEN)
        self.clock = Clock()
        self.httpd = web_server.make_server(0, roots=[self.state], token=None if self.read_only else TOKEN,
                                          token_path=self.token_path, read_only=self.read_only, clock=self.clock)
        self.port = self.httpd.server_address[1]
        t = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        t.start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def raw(self, method, path, headers, body=b""):
        """A request with exactly these headers (no automatic Host / Content-Length)."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        for k, v in headers:
            c.putheader(k, v)
        c.endheaders(body or None)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r, data

    def headers(self, token=TOKEN, origin="default", ctype="application/json", length=None, host=None, body=b"{}"):
        h = [("Host", host or "127.0.0.1:%d" % self.port)]
        if origin == "default":
            origin = "http://127.0.0.1:%d" % self.port
        if origin is not None:
            h.append(("Origin", origin))
        if ctype is not None:
            h.append(("Content-Type", ctype))
        if length != "omit":
            h.append(("Content-Length", str(len(body) if length is None else length)))
        if token is not None:
            h.append(("X-Loop-Token", token))
        return h

    def post(self, path="/api/token/rotate", body=b"{}", **kw):
        return self.raw("POST", path, self.headers(body=body, **kw), body)


class WriteAuthTest(ServerBase):
    def test_success_rotates_the_token(self):
        r, data = self.post()
        self.assertEqual(r.status, 200, data)
        got = json.loads(data)
        self.assertTrue(got["ok"])
        new = got["token"]
        self.assertNotEqual(new, TOKEN)
        self.assertGreaterEqual(len(new), 43)
        self.assertEqual(r.getheader("Cache-Control"), "no-store")
        with open(self.token_path, encoding="utf-8") as f:
            self.assertEqual(f.read().strip(), new)
        if os.name != "nt":  # POSIX modes (Windows: profile ACL)
            self.assertEqual(stat.S_IMODE(os.stat(self.token_path).st_mode), 0o600)
        self.assertEqual(self.post()[0].status, 401)  # the old token stops working at once
        self.assertEqual(self.post(token=new)[0].status, 200)

    def test_charset_and_localhost_origin_accepted(self):
        r, _ = self.post(ctype="application/json; charset=utf-8", origin="http://localhost:%d" % self.port,
                         host="localhost:%d" % self.port)
        self.assertEqual(r.status, 200)

    def test_405_method_or_route(self):
        for path in ("/api/platforms", "/", "/api/token/rotate/x", "/api/nope"):
            r, _ = self.post(path)
            self.assertEqual(r.status, 405, path)
        for m in ("PUT", "DELETE", "PATCH"):
            r, _ = self.raw(m, "/api/token/rotate", self.headers())
            self.assertEqual(r.status, 405, m)

    def test_options_preflight_405_without_cors(self):
        r, _ = self.raw("OPTIONS", "/api/token/rotate", [
            ("Host", "127.0.0.1:%d" % self.port), ("Origin", "http://evil.example"),
            ("Access-Control-Request-Method", "POST"), ("Access-Control-Request-Headers", "x-loop-token")])
        self.assertEqual(r.status, 405)
        self.assertFalse([k for k, _ in r.getheaders() if k.lower().startswith("access-control-")])

    def test_403_host(self):
        for host in ("evil.example:%d" % self.port, "127.0.0.1:1", "localhost"):
            r, _ = self.post(host=host)
            self.assertEqual(r.status, 403, host)

    def test_403_origin_missing_or_foreign(self):
        for origin in (None, "http://evil.example", "null", "http://127.0.0.1:1", "https://127.0.0.1:%d" % self.port,
                       "http://127.0.0.1:%d/" % self.port):
            r, data = self.post(origin=origin)
            self.assertEqual(r.status, 403, origin)

    def test_415_content_type(self):
        for ct in (None, "text/plain", "multipart/form-data; boundary=x", "application/x-www-form-urlencoded",
                   "application/jsonx", "application/json; charset=latin-1"):
            r, _ = self.post(ctype=ct)
            self.assertEqual(r.status, 415, ct)

    def test_411_missing_length(self):
        r, _ = self.post(length="omit", body=b"")
        self.assertEqual(r.status, 411)

    def test_413_too_large(self):
        r, _ = self.raw("POST", "/api/token/rotate", self.headers(length=16 * 1024 + 1))
        self.assertEqual(r.status, 413)
        body = b'{"x":"' + b"a" * (16 * 1024 - 8) + b'"}'
        self.assertEqual(len(body), 16 * 1024)
        self.assertEqual(self.post(body=body)[0].status, 200)

    def test_400_transfer_encoding(self):
        h = self.headers(length="omit") + [("Transfer-Encoding", "chunked")]
        r, _ = self.raw("POST", "/api/token/rotate", h, b"2\r\n{}\r\n0\r\n\r\n")
        self.assertEqual(r.status, 400)

    def test_400_bad_json(self):
        for body in (b"not json", b"[1]", b"\xff\xfe"):
            r, data = self.post(body=body)
            self.assertEqual(r.status, 400, body)
            self.assertFalse(json.loads(data)["ok"])

    def test_401_bad_token_without_detail(self):
        for token in (None, "wrong", TOKEN + "x", TOKEN[:-1], "é", "lt1.t0000000.x"):
            r, data = self.post(token=token)
            self.assertEqual(r.status, 401, token)  # FEATURES § 13.3: 401 = the token itself is not valid
            self.assertEqual(json.loads(data), {"ok": False, "error": "token needed" if token is None else
                                                "bad token", "field": None})
            self.clock.now += 61  # keep the rate limit out of this test

    def test_checks_run_in_order(self):
        # Host before Origin, Origin before Content-Type, Content-Type before size, size before token
        self.assertEqual(self.post(host="evil.example", origin=None)[0].status, 403)
        self.assertEqual(self.post(origin="http://evil.example", ctype="text/plain")[0].status, 403)
        self.assertEqual(self.raw("POST", "/api/token/rotate", self.headers(ctype="text/plain", length=10 ** 6))[0]
                         .status, 415)
        self.assertEqual(self.raw("POST", "/api/token/rotate", self.headers(token="bad", length=10 ** 6))[0]
                         .status, 413)
        # earlier refusals never count as bad tokens
        for _ in range(6):
            self.post(token="bad", ctype="text/plain")
            self.post(token="bad", origin=None)
        self.assertEqual(self.post()[0].status, 200)

    def test_429_after_five_bad_tokens_for_60s(self):
        for _ in range(5):
            self.assertEqual(self.post(token="bad")[0].status, 401)
            self.clock.now += 5
        r, data = self.post()  # valid token, still refused
        self.assertEqual(r.status, 429)
        self.assertFalse(json.loads(data)["ok"])
        self.clock.now += 54  # 59 s after the 5th bad token
        self.assertEqual(self.post()[0].status, 429)
        self.clock.now += 2
        r, data = self.post()
        self.assertEqual(r.status, 200, data)

    def test_bad_tokens_spread_over_more_than_a_minute_do_not_lock(self):
        for _ in range(8):
            self.assertEqual(self.post(token="bad")[0].status, 401)
            self.clock.now += 16
        self.assertEqual(self.post()[0].status, 200)

    def test_get_routes_unchanged(self):
        r, _ = self.raw("GET", "/api/platforms", [("Host", "127.0.0.1:%d" % self.port)])
        self.assertEqual(r.status, 200)
        for _ in range(5):
            self.post(token="bad")
        r, _ = self.raw("GET", "/api/platforms", [("Host", "127.0.0.1:%d" % self.port)])
        self.assertEqual(r.status, 200)  # GET is never rate limited


class ReadOnlyTest(ServerBase):
    read_only = True

    def test_every_post_405(self):
        for path in ("/api/token/rotate", "/api/control", "/api/action", "/api/platforms"):
            r, _ = self.post(path)
            self.assertEqual(r.status, 405, path)
            self.assertEqual(r.getheader("Allow"), "GET, HEAD")
        with open(self.token_path, encoding="utf-8") as f:
            self.assertEqual(f.read().strip(), TOKEN)  # not rotated


class TokenFileTest(unittest.TestCase):
    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="loop-web-auth-")
        self.addCleanup(shutil.rmtree, self.state, ignore_errors=os.name == "nt")  # server may still hold a handle on Windows
        for p in (mock.patch.dict(os.environ, {"LOOPSTER_WEB_STATE": self.state}),
                  mock.patch.object(web_server, "session_exists", return_value=False),
                  mock.patch.object(web_server, "port_free", return_value=True)):
            p.start()
            self.addCleanup(p.stop)
        self.calls = []

        def tmux(*args):
            self.calls.append(args)
            return subprocess.CompletedProcess(args, 0, "", "")
        p = mock.patch.object(web_server, "_tmux", side_effect=tmux)
        p.start()
        self.addCleanup(p.stop)

    def run_main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = web_server.main(list(argv))
        return code, out.getvalue()

    def token_file(self):
        return os.path.join(self.state, "token")

    def test_write_token_mode_0600(self):
        path = self.token_file()
        web_server.write_token(path, "abc")
        if os.name != "nt":  # POSIX modes (Windows: profile ACL)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        web_server.write_token(path, "def")  # replace keeps the mode
        if os.name != "nt":  # POSIX modes (Windows: profile ACL)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(web_server.read_token(path), "def")
        self.assertEqual([n for n in os.listdir(self.state) if n != "token"], [])  # no temp file left

    @unittest.skipIf(os.name == "nt", "POSIX launcher (Windows starts through os_compat; kit/win/tests)")
    def test_start_creates_token_and_prints_fragment_url(self):
        with mock.patch.object(web_server, "server_state", side_effect=[None, (4321, 8799)]):
            code, out = self.run_main("--start", "--port", "8799")
        self.assertEqual(code, 0, out)
        token = web_server.read_token(self.token_file())
        self.assertGreaterEqual(len(token), 43)
        if os.name != "nt":  # POSIX modes (Windows: profile ACL)
            self.assertEqual(stat.S_IMODE(os.stat(self.token_file()).st_mode), 0o600)
        if os.name != "nt":  # POSIX modes (Windows: profile ACL)
            self.assertEqual(stat.S_IMODE(os.stat(self.state).st_mode), 0o700)
        self.assertIn("http://127.0.0.1:8799/#token=%s" % token, out)
        cmd = [a for call in self.calls for a in call]
        self.assertTrue(cmd)
        self.assertFalse([a for a in cmd if token in a])  # never in argv or the passed environment
        self.assertNotIn("--read-only", cmd)

    def test_start_makes_a_new_token_every_time(self):
        web_server.write_token(self.token_file(), "old-token")
        with mock.patch.object(web_server, "server_state", side_effect=[None, (4321, 8799)]):
            self.run_main("--start", "--port", "8799")
        self.assertNotEqual(web_server.read_token(self.token_file()), "old-token")

    @unittest.skipIf(os.name == "nt", "POSIX launcher (Windows starts through os_compat; kit/win/tests)")
    def test_start_read_only_has_no_token(self):
        web_server.write_token(self.token_file(), "old-token")
        with mock.patch.object(web_server, "server_state", side_effect=[None, (4321, 8799)]):
            code, out = self.run_main("--start", "--read-only", "--port", "8799")
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(self.token_file()))
        self.assertNotIn("#token=", out)
        self.assertIn("--read-only", [a for call in self.calls for a in call])

    def test_token_prints_url_again(self):
        web_server.write_token(self.token_file(), "tok123")
        with mock.patch.object(web_server, "server_state", return_value=(4321, 8799)):
            code, out = self.run_main("--token")
        self.assertEqual(code, 0)
        self.assertIn("http://127.0.0.1:8799/#token=tok123", out)

    def test_token_when_stopped_or_read_only(self):
        with mock.patch.object(web_server, "server_state", return_value=None):
            self.assertEqual(self.run_main("--token")[0], 3)
        with mock.patch.object(web_server, "server_state", return_value=(4321, 8799)):
            code, out = self.run_main("--token")
        self.assertEqual(code, 1)
        self.assertIn("read-only", out)

    def test_stop_removes_token(self):
        web_server.write_token(self.token_file(), "tok123")
        with mock.patch.object(web_server, "server_state", return_value=None):
            self.run_main("--stop")
        self.assertFalse(os.path.exists(self.token_file()))

    def test_detached_server_reads_the_file_and_logs_no_token(self):
        web_server.write_token(self.token_file(), "tok-from-file")
        token, path = web_server.boot_token(read_only=False, detached=True)
        self.assertEqual((token, path), ("tok-from-file", self.token_file()))
        self.assertEqual(web_server.boot_token(read_only=True, detached=True), (None, None))
        token, path = web_server.boot_token(read_only=False, detached=False)  # foreground: own token, no file
        self.assertIsNone(path)
        self.assertNotEqual(token, "tok-from-file")
        self.assertEqual(web_server.serve_banner(8799, "tok-from-file", detached=True), "loopster web: http://127.0.0.1:8799/")


if __name__ == "__main__":
    unittest.main()
