"""Notifications kit/engine/notify.py (FEATURES § 7, S014): every channel against local fakes (HTTP server on a free
port, a socket SMTP server, a mocked smtplib for STARTTLS / implicit TLS, recorded desktop commands), rate limit,
digest, quiet hours, deduplication, retries, ids vs full text, and secrets kept out of every file and argv.
Nothing leaves 127.0.0.1."""
import io
import json
import os
import socket
import stat
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT / "engine"))
import notify  # noqa: E402

TASKS = """# t
## T1 — x

- [x] **S001** {rung:sonnet-medium est:5m tok:1M} Build the parser module. Verify: ok.
- [ ] **S002** {rung:opus-high est:5m tok:1M} Wire the parser into the runner. Verify: ok.
- [ ] **S003** {rung:sonnet-medium est:5m tok:1M} Document it. Verify: ok.
"""
TOKEN = "tok-SECRET-" + "1234567890"
TG_TOKEN = "123456:" + "TGSECRETabcdef"
HOOK_SECRET = "hook-SECRET-xyz"
SMTP_PW = "smtp-SECRET-pw"
ALL = " ".join(notify.EVENTS)


class FakeHTTP:
    """Records every request; /redirect answers 302 to /target, /fail answers 500."""

    def __init__(self):
        self.requests = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                outer.requests.append({"path": self.path, "headers": dict(self.headers), "body": body})
                if self.path == "/redirect":
                    self.send_response(302)
                    self.send_header("Location", "/target")
                elif self.path.startswith("/fail"):
                    self.send_response(500)
                else:
                    self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = "http://127.0.0.1:%d" % self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class FakeSMTP:
    """A tiny plain SMTP server (no STARTTLS): records envelope and data."""

    def __init__(self):
        self.messages = []
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        try:
            conn, _ = self.sock.accept()
        except OSError:
            return
        f = conn.makefile("rb")
        conn.sendall(b"220 fake ESMTP\r\n")
        msg = {"rcpt": [], "data": b""}
        while True:
            line = f.readline()
            if not line:
                break
            cmd = line.strip().upper()
            if cmd.startswith(b"EHLO") or cmd.startswith(b"HELO"):
                conn.sendall(b"250-fake\r\n250 8BITMIME\r\n")
            elif cmd.startswith(b"MAIL FROM"):
                msg["from"] = line.strip()
                conn.sendall(b"250 ok\r\n")
            elif cmd.startswith(b"RCPT TO"):
                msg["rcpt"].append(line.strip())
                conn.sendall(b"250 ok\r\n")
            elif cmd == b"DATA":
                conn.sendall(b"354 go\r\n")
                while True:
                    d = f.readline()
                    if d in (b".\r\n", b""):
                        break
                    msg["data"] += d
                self.messages.append(msg)
                conn.sendall(b"250 queued\r\n")
            elif cmd == b"QUIT":
                conn.sendall(b"221 bye\r\n")
                break
            else:
                conn.sendall(b"250 ok\r\n")
        conn.close()
        self.sock.close()


class MockSMTP:
    """smtplib stand-in recording the call sequence (for STARTTLS and implicit TLS)."""
    calls = []
    starttls_offered = True

    def __init__(self, host, port, timeout=None, context=None):
        MockSMTP.calls.append(("connect", type(self).__name__, host, port, context is not None))

    def ehlo(self):
        MockSMTP.calls.append(("ehlo",))

    def has_extn(self, name):
        return MockSMTP.starttls_offered

    def starttls(self, context=None):
        MockSMTP.calls.append(("starttls", context is not None))

    def login(self, user, pw):
        MockSMTP.calls.append(("login", user))

    def send_message(self, msg):
        MockSMTP.calls.append(("send", msg["Subject"], msg.get_content()))

    def quit(self):
        MockSMTP.calls.append(("quit",))


class MockSMTPSSL(MockSMTP):
    pass


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "myplat"
        self.loop = self.repo / "loopster"
        (self.loop / ".state").mkdir(parents=True)
        (self.loop / "TASKS.md").write_text(TASKS, encoding="utf-8")
        self.http = FakeHTTP()
        self.t = [1_800_000_000.0]
        self.cfg = dict(notify.DEFAULTS, LOOPSTER_NOTIFY="on", LOOPSTER_NOTIFY_EVENTS=ALL)
        self.secrets = {"NOTIFY_NTFY_URL": self.http.base + "/loop-topic", "NOTIFY_NTFY_TOKEN": TOKEN}

    def tearDown(self):
        self.http.close()
        self.tmp.cleanup()

    def notifier(self, **kw):
        kw.setdefault("settings", self.cfg)
        kw.setdefault("secrets", self.secrets)
        kw.setdefault("offset", 0)
        return notify.Notifier(self.loop, now=lambda: self.t[0], **kw)

    def files_text(self):
        out = ""
        for p in list((self.loop / ".state" / "notify").glob("*")) + [self.loop / "loopster.log"]:
            if p.is_file():
                out += p.read_text(encoding="utf-8")
        return out


class Channels(Base):
    def test_ntfy_headers_and_body(self):
        n = self.notifier()
        self.assertEqual(n.emit("stuck", "prog-a", "S002", "keeps failing"), 1)
        r = self.http.requests[-1]
        self.assertEqual(r["path"], "/loop-topic")
        self.assertEqual(r["headers"]["Title"], "[myplat] stuck")
        self.assertEqual(r["headers"]["Priority"], "high")
        self.assertEqual(r["headers"]["Tags"], "stuck")
        self.assertEqual(r["headers"]["Authorization"], "Bearer " + TOKEN)
        self.assertEqual(r["body"].decode(), "[myplat] stuck: prog-a S002 · 1/3 steps")

    def test_ntfy_topic_only_uses_public_server(self):
        seen = []
        notify.send_ntfy({"NOTIFY_NTFY_URL": "loop-abc"}, {"event": "all_done"}, "t", "b",
                         post=lambda u, d, h: seen.append((u, h)))
        self.assertEqual(seen[0][0], "https://ntfy.sh/loop-abc")
        self.assertEqual(seen[0][1]["Priority"], "default")
        self.assertNotIn("Authorization", seen[0][1])

    def test_telegram_plain_text(self):
        self.secrets = {"NOTIFY_TELEGRAM_TOKEN": TG_TOKEN, "NOTIFY_TELEGRAM_CHAT": "42",
                        "NOTIFY_TELEGRAM_API": self.http.base}
        self.notifier().emit("program_done", "prog-a", "S003")
        r = self.http.requests[-1]
        self.assertEqual(r["path"], "/bot%s/sendMessage" % TG_TOKEN)
        body = json.loads(r["body"])
        self.assertEqual(body, {"chat_id": "42", "text": "[myplat] program done: prog-a S003 · 1/3 steps",
                                "disable_web_page_preview": True})
        self.assertNotIn("parse_mode", body)
        self.assertNotIn(TG_TOKEN, self.files_text())

    def test_webhook_json_and_hmac(self):
        import hashlib
        import hmac
        self.secrets = {"NOTIFY_WEBHOOK_URL": self.http.base + "/hook", "NOTIFY_WEBHOOK_SECRET": HOOK_SECRET}
        self.notifier().emit("env_fault", "prog-a", "S002", until=None)
        r = self.http.requests[-1]
        body = json.loads(r["body"])
        self.assertEqual(set(body), {"event", "platform", "program", "step", "text", "ts", "kit_version"})
        self.assertEqual((body["event"], body["platform"], body["step"]), ("env_fault", "myplat", "S002"))
        sig = hmac.new(HOOK_SECRET.encode(), r["body"], hashlib.sha256).hexdigest()
        self.assertEqual(r["headers"]["X-Loop-Signature"], "sha256=" + sig)

    def test_no_redirect_followed(self):
        with self.assertRaises(notify.NotifyError):
            notify.http_post(self.http.base + "/redirect", b"x", {})
        self.assertEqual([r["path"] for r in self.http.requests], ["/redirect"])

    def test_https_required_except_localhost(self):
        for url in ("http://example.com/x", "ftp://127.0.0.1/x", "file:///etc/passwd"):
            with self.assertRaises(notify.NotifyError):
                notify.check_url(url)
        notify.check_url("https://example.com/x")
        notify.check_url("http://localhost:8799/x")

    def test_email_plain_to_localhost_fake_server(self):
        srv = FakeSMTP()
        s = {"NOTIFY_SMTP_HOST": "127.0.0.1", "NOTIFY_SMTP_PORT": str(srv.port), "NOTIFY_SMTP_FROM": "a@example.org",
             "NOTIFY_SMTP_TO": "b@example.org"}
        notify.send_email(s, {}, "[p] stuck", "[p] stuck: prog S002")
        self.assertEqual(len(srv.messages), 1)
        m = srv.messages[0]
        self.assertIn(b"b@example.org", m["rcpt"][0])
        self.assertIn(b"Subject: [p] stuck", m["data"])
        self.assertIn(b"[p] stuck: prog S002", m["data"])

    def test_email_starttls_and_login(self):
        MockSMTP.calls, MockSMTP.starttls_offered = [], True
        s = {"NOTIFY_SMTP_HOST": "smtp.example.org", "NOTIFY_SMTP_PORT": "587", "NOTIFY_SMTP_USER": "u",
             "NOTIFY_SMTP_PASSWORD": SMTP_PW, "NOTIFY_SMTP_FROM": "a@example.org", "NOTIFY_SMTP_TO": "b@example.org"}
        notify.send_email(s, {}, "T", "B", smtp=MockSMTP, smtp_ssl=MockSMTPSSL)
        names = [c[0] for c in MockSMTP.calls]
        self.assertEqual(names, ["connect", "ehlo", "starttls", "ehlo", "login", "send", "quit"])
        self.assertEqual(MockSMTP.calls[0][1], "MockSMTP")
        self.assertTrue(MockSMTP.calls[2][1])           # STARTTLS with a verifying context

    def test_email_implicit_tls_465(self):
        MockSMTP.calls = []
        s = {"NOTIFY_SMTP_HOST": "smtp.example.org", "NOTIFY_SMTP_PORT": "465", "NOTIFY_SMTP_FROM": "a@example.org",
             "NOTIFY_SMTP_TO": "b@example.org"}
        notify.send_email(s, {}, "T", "B", smtp=MockSMTP, smtp_ssl=MockSMTPSSL)
        self.assertEqual(MockSMTP.calls[0][1], "MockSMTPSSL")
        self.assertTrue(MockSMTP.calls[0][4])
        self.assertNotIn("starttls", [c[0] for c in MockSMTP.calls])

    def test_email_refuses_plain_to_remote(self):
        MockSMTP.calls, MockSMTP.starttls_offered = [], False
        s = {"NOTIFY_SMTP_HOST": "smtp.example.org", "NOTIFY_SMTP_FROM": "a@x", "NOTIFY_SMTP_TO": "b@x"}
        try:
            with self.assertRaises(notify.NotifyError):
                notify.send_email(s, {}, "T", "B", smtp=MockSMTP, smtp_ssl=MockSMTPSSL)
        finally:
            MockSMTP.starttls_offered = True
        self.assertNotIn("send", [c[0] for c in MockSMTP.calls])

    def test_desktop_commands_keep_text_out_of_scripts(self):
        title, body = "[p] stuck", 'S002 "quoted" & $(rm -rf x)'
        argv, env = notify.desktop_command(title, body, "linux")
        self.assertEqual(argv, ["notify-send", title, body])
        argv, env = notify.desktop_command(title, body, "darwin")
        self.assertEqual(argv[0], "osascript")
        self.assertEqual(argv[-2:], [title, body])
        self.assertFalse(any(body in a for a in argv[:-2]))
        argv, env = notify.desktop_command(title, body, "windows")
        self.assertEqual(argv[:2], ["powershell.exe", "-NoProfile"])
        self.assertEqual(env, {"LOOPSTER_NOTIFY_TITLE": title, "LOOPSTER_NOTIFY_BODY": body})
        import base64
        script = base64.b64decode(argv[-1]).decode("utf-16-le")
        self.assertEqual(script, notify.WIN_TOAST)
        self.assertNotIn("S002", script)

    def test_desktop_through_run(self):
        seen = []

        class R:
            returncode = 0

        def run(argv, **kw):
            seen.append((argv, kw["env"]))
            return R()

        self.secrets = {"NOTIFY_DESKTOP": "1"}
        self.notifier(run=run, plat="windows").emit("all_done", "prog-a")
        argv, env = seen[0]
        self.assertEqual(env["LOOPSTER_NOTIFY_BODY"], "[myplat] all done: prog-a · 1/3 steps")
        self.assertFalse(any("all done" in a for a in argv))

    @unittest.skipIf(os.name == "nt", "POSIX fake executable")
    def test_desktop_fake_notify_send_on_path(self):
        bindir = Path(self.tmp.name) / "bin"
        bindir.mkdir()
        rec = Path(self.tmp.name) / "argv.txt"
        fake = bindir / "notify-send"
        fake.write_text('#!/bin/sh\nfor a in "$@"; do printf "%%s\\n" "$a"; done > %s\n' % rec, encoding="utf-8")
        fake.chmod(0o755)
        old = os.environ["PATH"]
        os.environ["PATH"] = str(bindir) + os.pathsep + old
        try:
            notify.send_desktop({}, {}, "[p] t", "body $(x)", plat="linux")
        finally:
            os.environ["PATH"] = old
        self.assertEqual(rec.read_text().splitlines(), ["[p] t", "body $(x)"])


class Policy(Base):
    def test_off_means_nothing(self):
        n = self.notifier(settings=dict(self.cfg, LOOPSTER_NOTIFY="off"))
        self.assertEqual(n.emit("stuck", "p", "S002"), 0)
        self.assertFalse((self.loop / ".state" / "notify").exists())
        self.assertEqual(self.http.requests, [])

    def test_events_filter_and_default_set(self):
        self.assertEqual(notify.DEFAULTS["LOOPSTER_NOTIFY_EVENTS"].split(),
                         ["program_done", "all_done", "stuck", "deferred", "owner_queue", "env_fault",
                          "runner_stopped", "blocked", "waiting_blocked", "gate_open", "gate_default",
                          "owner_action", "signin_expiring", "looping", "stopped_unexpectedly"])
        n = self.notifier(settings=dict(notify.DEFAULTS, LOOPSTER_NOTIFY="on"))
        self.assertEqual(n.emit("step_done", "p", "S001"), 0)
        self.assertEqual(n.emit("deferred", "p", "S002"), 1)
        # 4.7 S002 (OWNER-UX § 6.5): stage gate events are on by default; gate_open is urgent
        self.assertIn("gate_open", notify.URGENT)
        self.assertEqual(n.emit("gate_open", "p", "S003"), 1)
        self.assertEqual(n.emit("gate_default", "p", "S004"), 1)
        # 4.7 S005 (OWNER-UX § 6d.1): a step set aside for an owner action is urgent and on by default
        self.assertIn("owner_action", notify.URGENT)
        self.assertEqual(notify.EVENT_NAMES["owner_action"], "owner action needed")
        self.assertEqual(n.emit("owner_action", "p", "S005"), 1)
        # 4.7 S007 (OWNER-UX § 6d.3): the sign-in expiry warning is urgent and on by default; stuck and deferred too
        self.assertIn("signin_expiring", notify.URGENT)
        self.assertEqual(notify.EVENT_NAMES["signin_expiring"], "sign-in expiring")
        self.assertEqual(n.emit("signin_expiring", "p", None), 1)
        self.assertTrue({"stuck", "deferred"} <= notify.URGENT)
        # 4.11 S011 (HEALTH.md § 3): a runner or the web dashboard stopped without being asked; urgent, on by default
        self.assertIn("stopped_unexpectedly", notify.URGENT)
        self.assertEqual(notify.EVENT_NAMES["stopped_unexpectedly"], "stopped unexpectedly")
        self.assertEqual(n.emit("stopped_unexpectedly", "p", None), 1)
        # 4.7 S016 (FEATURES § 18.3): pitfall events exist, are not urgent and are off by default
        for ev, name in (("pitfall_learned", "pitfall learned"), ("pitfall_dropped", "pitfall dropped")):
            self.assertIn(ev, notify.EVENTS)
            self.assertNotIn(ev, notify.URGENT)
            self.assertEqual(notify.EVENT_NAMES[ev], name)
            self.assertEqual(n.emit(ev, "p", "S006"), 0)

    def test_problem_events_4_2(self):
        # FEATURES § 14.5/14.10: four new events, blocked and waiting_blocked urgent and on by default
        for ev in ("blocked", "skip_ahead", "unblocked", "waiting_blocked"):
            self.assertIn(ev, notify.EVENTS)
        self.assertTrue({"blocked", "waiting_blocked"} <= notify.URGENT)
        self.assertFalse({"skip_ahead", "unblocked"} & notify.URGENT)
        self.assertEqual(notify.EVENT_NAMES["skip_ahead"], "skipped ahead")
        self.assertEqual(notify.EVENT_NAMES["waiting_blocked"], "waiting on blocked")
        n = self.notifier(settings=dict(notify.DEFAULTS, LOOPSTER_NOTIFY="on"))
        self.assertEqual(n.emit("skip_ahead", "p", "S005"), 0)
        self.assertEqual(n.emit("blocked", "p", "S003", "S003 env; held up: 2"), 1)

    def test_problem_message_title_60_no_probe_output(self):
        ev = {"event": "blocked", "program": "p", "step": "S003", "done": 2, "total": 9, "until": 600,
              "title": "x" * 100, "detail": "S003 env; held up: 4"}
        t, b = notify.format_message(ev, "plat", "full", 0)
        self.assertEqual(t, "[plat] blocked")
        self.assertIn("\n" + "x" * 60 + "\n", b)
        self.assertNotIn("x" * 61, b)
        self.assertIn("held up: 4", b)
        self.assertIn("until 00:10", b)
        ev["detail"] = "S003 env; held up: 4; probe output: secret stuff"
        b = notify.format_message(ev, "plat", "full", 0)[1]
        self.assertNotIn("probe output", b)
        self.assertNotIn("secret", b)

    def test_unknown_event_refused(self):
        with self.assertRaises(ValueError):
            self.notifier().emit("bogus", "p")

    def test_channel_selection(self):
        self.secrets["NOTIFY_WEBHOOK_URL"] = self.http.base + "/hook"
        self.assertEqual(self.notifier().channels(), ["ntfy", "webhook"])
        self.assertEqual(self.notifier(settings=dict(self.cfg, LOOPSTER_NOTIFY_CHANNELS="webhook")).channels(),
                         ["webhook"])

    def test_dedup_same_event_same_step_10_minutes(self):
        n = self.notifier()
        self.assertEqual(n.emit("stuck", "p", "S002"), 1)
        self.t[0] += 300
        self.assertEqual(n.emit("stuck", "p", "S002"), 0)
        self.assertEqual(n.emit("stuck", "p", "S003"), 1)
        self.t[0] += 301
        self.assertEqual(n.emit("stuck", "p", "S002"), 1)

    def test_rate_limit_then_digest(self):
        n = self.notifier(settings=dict(self.cfg, LOOPSTER_NOTIFY_RATE="2"))
        sent = [n.emit("step_done", "p", s) for s in ("S010", "S011", "S012", "S013")]
        self.assertEqual(sent, [1, 1, 0, 0])
        held = (self.loop / ".state" / "notify" / "held.jsonl").read_text().splitlines()
        self.assertEqual(len(held), 2)
        self.t[0] += 3601
        self.assertEqual(n.flush(), 1)
        body = self.http.requests[-1]["body"].decode()
        self.assertTrue(body.startswith("[myplat] 2 events since "), body)
        self.assertIn("2 × step done (S012–S013)", body)
        self.assertFalse((self.loop / ".state" / "notify" / "held.jsonl").exists())

    def test_digest_gap(self):
        n = self.notifier(settings=dict(self.cfg, LOOPSTER_NOTIFY_RATE="1", LOOPSTER_NOTIFY_DIGEST="2h"))
        n.emit("stuck", "p", "S001")
        n.emit("stuck", "p", "S002")             # held (rate)
        self.t[0] += 3601
        self.assertEqual(n.flush(), 1)           # first digest: none sent before
        n.emit("deferred", "p", "S003")         # rate used by the digest → held
        self.t[0] += 3601
        self.assertEqual(n.flush(), 0)           # rate ok, but the 2 h digest gap holds it
        self.t[0] += 3600
        self.assertEqual(n.flush(), 1)
        self.assertIn("deferred (S003)", self.http.requests[-1]["body"].decode())

    def test_quiet_hours_then_one_digest(self):
        # t = 1_800_000_000 → 08:00 UTC; quiet 07:30-09:00
        self.assertEqual(notify.clock(self.t[0], 0), "08:00")
        n = self.notifier(settings=dict(self.cfg, LOOPSTER_NOTIFY_QUIET="07:30-09:00"))
        for s in ("S001", "S002", "S003"):
            self.assertEqual(n.emit("stuck", "p", s), 0)
        self.assertEqual(self.http.requests, [])
        self.t[0] += 3600                        # 09:00: window over
        self.assertEqual(n.flush(), 1)
        self.assertIn("3 × stuck (S001–S003)", self.http.requests[-1]["body"].decode())

    def test_quiet_window_parse(self):
        day = 1_800_000_000 - 8 * 3600           # 00:00 UTC
        self.assertTrue(notify.in_quiet("22:00-07:00", day + 23 * 3600, 0))
        self.assertTrue(notify.in_quiet("22:00-07:00", day + 6 * 3600, 0))
        self.assertFalse(notify.in_quiet("22:00-07:00", day + 12 * 3600, 0))
        self.assertTrue(notify.in_quiet("22:00-07:00", day + 20 * 3600, 3 * 3600))   # 23:00 at GMT+3
        self.assertFalse(notify.in_quiet("", day, 0))
        self.assertFalse(notify.in_quiet("bad", day, 0))

    def test_lock_held_leaves_event_in_outbox(self):
        n = self.notifier()
        (self.loop / ".state" / "notify").mkdir(parents=True)
        lock = self.loop / ".state" / "notify" / "lock"
        lock.write_text("1 1\n")
        self.assertEqual(n.emit("stuck", "p", "S002"), 0)
        self.assertTrue((self.loop / ".state" / "notify" / "outbox.jsonl").exists())
        lock.unlink()
        self.assertEqual(n.flush(), 1)
        self.assertFalse((self.loop / ".state" / "notify" / "outbox.jsonl").exists())

    def test_stale_lock_taken_over(self):
        (self.loop / ".state" / "notify").mkdir(parents=True)
        lock = self.loop / ".state" / "notify" / "lock"
        lock.write_text("1 1\n")
        old = os.path.getmtime(lock) - notify.LOCK_STALE - 10
        os.utime(lock, (old, old))
        self.assertEqual(self.notifier().emit("stuck", "p", "S002"), 1)


class Failures(Base):
    def test_retry_three_times_then_dropped(self):
        self.secrets = {"NOTIFY_NTFY_URL": self.http.base + "/fail", "NOTIFY_NTFY_TOKEN": TOKEN}
        n = self.notifier()
        self.assertEqual(n.emit("stuck", "p", "S002"), 0)
        self.assertEqual(n.emit("deferred", "p", "S003"), 0)   # retries S002 (try 2) and sends S003 (try 1)
        self.assertEqual(n.flush(), 0)                         # S002 try 3 → dropped; S003 try 2
        nlog = (self.loop / ".state" / "notify" / "notify.log").read_text()
        self.assertIn("ntfy: dropped stuck S002 after 3 tries", nlog)
        self.assertNotIn("dropped deferred", nlog)
        self.assertEqual(len([r for r in self.http.requests if r["path"] == "/fail"]), 5)
        loop_log = (self.loop / "loopster.log").read_text().splitlines()
        self.assertEqual(len(loop_log), 1)                     # once per hour per channel
        self.assertTrue(loop_log[0].endswith("notify: ntfy failing (HTTP 500)"), loop_log)

    def test_secrets_never_written(self):
        self.secrets = {"NOTIFY_NTFY_URL": self.http.base + "/fail/" + TOKEN, "NOTIFY_NTFY_TOKEN": TOKEN,
                        "NOTIFY_WEBHOOK_URL": "http://127.0.0.1:1/" + HOOK_SECRET,
                        "NOTIFY_WEBHOOK_SECRET": HOOK_SECRET}
        cfg = dict(self.cfg, LOOPSTER_NOTIFY_DETAIL="full", LOOPSTER_NOTIFY_RATE="1")
        n = self.notifier(settings=cfg)
        n.emit("stuck", "p", "S002", "token is %s and %s" % (TOKEN, HOOK_SECRET))
        n.emit("deferred", "p", "S003", "again " + TOKEN)
        text = self.files_text()
        self.assertTrue(text)
        self.assertNotIn(TOKEN, text)
        self.assertNotIn(HOOK_SECRET, text)
        self.assertIn("***", text)
        for r in self.http.requests:
            self.assertNotIn(TOKEN.encode(), r["body"])

    def test_webhook_url_is_a_secret(self):
        # S024: Slack/Discord-style webhook URLs carry their secret in the path; no HMAC secret set here
        url = "https://hooks.example.invalid/services/" + HOOK_SECRET
        self.assertEqual(notify.mask("posting to %s failed" % url, {"NOTIFY_WEBHOOK_URL": url}),
                         "posting to *** failed")

    def test_send_test_error_is_masked(self):
        # S024: `notify.py test` prints its error, and the page's "Send test" shows that output
        def post(url, data, headers):
            raise notify.NotifyError("refused %s with %s" % (url, TOKEN))
        n = self.notifier(post=post)
        with self.assertRaises(notify.NotifyError) as cm:
            n.test("ntfy")
        self.assertNotIn(TOKEN, str(cm.exception))
        self.assertNotIn("loop-topic", str(cm.exception))
        self.assertIn("***", str(cm.exception))

    def test_status_has_no_values(self):
        p = Path(self.tmp.name) / "kh" / "notify.env"
        notify.write_secrets({"NOTIFY_TELEGRAM_TOKEN": TG_TOKEN, "NOTIFY_TELEGRAM_CHAT": "42"}, p)
        st = notify.status(None, p)
        self.assertEqual(st["channels"]["telegram"], "configured")
        self.assertEqual(st["channels"]["ntfy"], "not configured")
        dump = json.dumps(st)
        self.assertNotIn(TG_TOKEN, dump)
        self.assertNotIn("42", dump)


class Content(Base):
    def test_ids_vs_full(self):
        ev = {"event": "stuck", "program": "prog-a", "step": "S002", "done": 1, "total": 3,
              "title": "Wire the parser into the runner. Verify: ok.", "detail": "3 failed attempts"}
        t, b = notify.format_message(ev, "plat", "ids")
        self.assertEqual((t, b), ("[plat] stuck", "[plat] stuck: prog-a S002 · 1/3 steps"))
        t, b = notify.format_message(ev, "plat", "full")
        self.assertEqual(b.splitlines(), ["[plat] stuck: prog-a S002 · 1/3 steps",
                                          "Wire the parser into the runner. Verify: ok.", "3 failed attempts"])

    def test_wait_end_time(self):
        ev = {"event": "usage_wait", "program": "p", "until": 1_800_000_000 + 2 * 3600 + 40 * 60}
        self.assertTrue(notify.format_message(ev, "x", "ids", 0)[1].endswith("until 10:40"))
        self.assertTrue(notify.format_message(ev, "x", "ids", 3 * 3600)[1].endswith("until 13:40"))

    def test_ids_mode_records_no_title_or_detail(self):
        self.notifier().emit("stuck", "prog-a", "S002", "a reason with /srv/private/path")
        self.assertNotIn("/srv/private", self.files_text())
        self.assertNotIn("Wire the parser", self.http.requests[-1]["body"].decode())

    def test_full_mode_title_from_tasks(self):
        self.notifier(settings=dict(self.cfg, LOOPSTER_NOTIFY_DETAIL="full")).emit("stuck", "prog-a", "S002", "why")
        lines = self.http.requests[-1]["body"].decode().splitlines()
        self.assertEqual(lines[1], "Wire the parser into the runner. Verify: ok.")
        self.assertEqual(lines[2], "why")

    def test_label_setting(self):
        self.notifier(settings=dict(self.cfg, LOOPSTER_NOTIFY_LABEL="Shop")).emit("all_done", "p")
        self.assertTrue(self.http.requests[-1]["body"].decode().startswith("[Shop] all done: p"))


class Secrets(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "kit" / "notify.env"

    def tearDown(self):
        self.tmp.cleanup()

    def test_parse_never_sources(self):
        v = notify.parse_env('# c\nNOTIFY_NTFY_URL="$(touch /tmp/x)"\nexport NOTIFY_DESKTOP=1\nPATH=/bad\n'
                             'junk line\nNOTIFY_SMTP_TO=\'a@b\'\n')
        self.assertEqual(v, {"NOTIFY_NTFY_URL": "$(touch /tmp/x)", "NOTIFY_DESKTOP": "1", "NOTIFY_SMTP_TO": "a@b"})

    @unittest.skipIf(os.name == "nt", "POSIX modes")
    def test_write_mode_0600_and_wider_mode_reported(self):
        notify.write_secrets({"NOTIFY_NTFY_URL": "loop-x"}, self.path)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.path.parent.stat().st_mode), 0o700)
        self.assertIsNone(notify.mode_problem(self.path))
        self.path.chmod(0o644)
        self.assertIn("644", notify.mode_problem(self.path))

    def test_merge_and_remove(self):
        notify.write_secrets({"NOTIFY_NTFY_URL": "loop-x", "NOTIFY_DESKTOP": "1"}, self.path)
        notify.write_secrets({"NOTIFY_DESKTOP": ""}, self.path)
        self.assertEqual(notify.read_secrets(self.path), {"NOTIFY_NTFY_URL": "loop-x"})
        with self.assertRaises(ValueError):
            notify.write_secrets({"NOTIFY_X": "a\nNOTIFY_Y=b"}, self.path)

    def test_windows_acl_through_icacls(self):
        seen = []

        class R:
            returncode = 0

        old = notify.common.PLATFORM
        notify.common.PLATFORM = "windows"
        try:
            notify.write_secrets({"NOTIFY_DESKTOP": "1"}, self.path, run=lambda a, **k: seen.append(a) or R())
        finally:
            notify.common.PLATFORM = old
        self.assertEqual(seen[0][0], "icacls")
        self.assertIn("/inheritance:r", seen[0])

    def test_setup_uses_getpass_for_secrets(self):
        asked, secret_asked = [], []
        out = io.StringIO()
        notify.setup("telegram", ask=lambda p: asked.append(p) or "42",
                     ask_secret=lambda p: secret_asked.append(p) or TG_TOKEN, path=self.path, out=out)
        self.assertEqual(notify.read_secrets(self.path),
                         {"NOTIFY_TELEGRAM_TOKEN": TG_TOKEN, "NOTIFY_TELEGRAM_CHAT": "42"})
        self.assertEqual(len(secret_asked), 1)
        self.assertNotIn(TG_TOKEN, out.getvalue())

    def test_setup_ntfy_random_topic(self):
        notify.setup("ntfy", ask=lambda p: "", ask_secret=lambda p: "", path=self.path, out=io.StringIO())
        topic = notify.read_secrets(self.path)["NOTIFY_NTFY_URL"]
        self.assertRegex(topic, r"^loopster-[a-z0-9]{16}$")


class Cli(unittest.TestCase):
    def test_emit_off_by_default(self):
        with tempfile.TemporaryDirectory() as d:
            loop = Path(d) / "loopster"
            loop.mkdir()
            (loop / "TASKS.md").write_text(TASKS, encoding="utf-8")
            env = {k: v for k, v in os.environ.items() if not k.startswith("LOOPSTER_NOTIFY")}
            old = dict(os.environ)
            os.environ.clear()
            os.environ.update(env)
            os.environ["LOOPSTER_HOME"] = str(Path(d) / "kh")
            os.environ["LOOPSTER_CONFIG"] = ""
            try:
                self.assertEqual(notify.main(["--loop", str(loop), "emit", "--event", "stuck", "--program", "p"]), 0)
            finally:
                os.environ.clear()
                os.environ.update(old)
            self.assertFalse((loop / ".state" / "notify").exists())

    def test_usage(self):
        import contextlib
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(notify.main([]), notify.common.USAGE)
            with self.assertRaises(SystemExit):
                notify.main(["emit", "--event", "bogus"])


if __name__ == "__main__":
    unittest.main()
