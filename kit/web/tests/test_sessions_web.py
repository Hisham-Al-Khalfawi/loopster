"""Accounts and sessions view (4.1 S030, FEATURES §§ 12.1-12.4): `GET /api/accounts`, `GET /api/sessions`
(with `last_event` from the hook events), the `/sessions` page and its script, the hub dump's `accounts` and
`sessions` keys (no pid, root, config_dir or event buffer) and the hub's allowlist for them."""
import http.client
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
WEB = HERE.parent
KIT = WEB.parent
sys.path.insert(0, str(WEB))
sys.path.insert(0, str(KIT / "engine"))
sys.path.insert(0, str(KIT))
import server as web_server  # noqa: E402

TOKEN = "s" * 43  # the four session reads are token-only (FEATURES § 13.6, sessions.view)
import hub  # noqa: E402
import sessions  # noqa: E402

UUID = "0f8fad5b-d9cb-469f-a165-70867728950e"
FAKE_CLAUDE = r"""#!/usr/bin/env python3
import json, os, sys
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
cfg = os.path.basename(os.environ.get("CLAUDE_CONFIG_DIR", "") or "default")
if cfg.endswith("broken"):
    sys.stderr.write("auth failed\n"); sys.exit(3)
print(os.environ["FAKE_SAMPLE"])
"""


class Base(unittest.TestCase):
    def setUp(self):
        sessions.clear_cache()
        self.addCleanup(sessions.clear_cache)
        self.tmp = Path(tempfile.mkdtemp(prefix="sessweb-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / "home"
        self.kit = self.home / ".claude" / "loop-kit"
        self.kit.mkdir(parents=True)
        (self.home / ".claude-work").mkdir()
        (self.home / ".claude-broken").mkdir()
        self.root = os.path.realpath(str(self.tmp / "proj"))
        os.makedirs(os.path.join(self.root, "loopster"))
        Path(self.root, "loopster", "runner.sh").write_text("#!/bin/sh\n")
        Path(self.root, "loopster", "TASKS.md").write_text("# t\n\n## A\n\n- [ ] **S001** {rung:opus-high est:5m} x\n")
        bindir = self.tmp / "bin"
        bindir.mkdir()
        fake = bindir / "claude"
        fake.write_text(FAKE_CLAUDE)
        fake.chmod(0o755)
        self.log = self.tmp / "fake.log"
        sample = [{"cwd": self.root, "kind": "interactive", "startedAt": 1796500000000, "pid": 4242,
                   "status": "waiting", "waitingFor": "permission prompt", "sessionId": UUID, "name": "fix tests"},
                  {"cwd": "/elsewhere", "kind": "background", "startedAt": 1796500002000, "id": "bg_1",
                   "state": "blocked", "sessionId": "7c9e6679-7425-40de-944b-e07fc1f90ae7"}]
        env = {"HOME": str(self.home), "PATH": str(bindir) + os.pathsep + os.environ.get("PATH", ""),
               "LOOPSTER_HOME": str(self.kit), "LOOPSTER_CONFIG": str(self.tmp / "none.env"), "LOOPSTER_TZ": "+03:00",
               "FAKE_LOG": str(self.log), "FAKE_SAMPLE": json.dumps(sample), "LOOPSTER_WEB_ROOTS": str(self.tmp / "none"),
               "LOOPSTER_WEB_STATE": str(self.tmp / "state"), "LOOPSTER_PLAN_USAGE": str(self.tmp / "none-usage.json")}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        for k in ("CLAUDE_CONFIG_DIR", "LOOPSTER_CLAUDE_BIN"):
            os.environ.pop(k, None)

    def write_conf(self):
        conf = self.kit / "accounts.conf"
        conf.write_text("[default]\nconfig_dir = ~/.claude\n\n[work]\nconfig_dir = ~/.claude-work\nnote = Team plan\n"
                        "\n[broken]\nconfig_dir = ~/.claude-broken\n")
        os.chmod(conf, 0o600)
        usage = self.kit / "plan-usage"
        usage.mkdir()
        now = int(time.time())
        (usage / "work.json").write_text(json.dumps({
            "five_hour": {"used_percentage": 42, "resets_at": now + 3600},
            "seven_day": {"used_percentage": 7.5, "resets_at": now + 86400}, "updated": now - 60}))

    def calls(self):
        return [json.loads(x) for x in self.log.read_text().splitlines()] if self.log.exists() else []

    def serve(self):
        httpd = web_server.make_server(0, roots=[self.root], token=TOKEN)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        self.httpd = httpd
        port = httpd.server_address[1]

        def get(path):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
            c.request("GET", path, headers={"Host": "127.0.0.1:%d" % port, "X-Loop-Token": TOKEN})
            r = c.getresponse()
            body = r.read()
            c.close()
            return r.status, json.loads(body) if r.getheader("Content-Type", "").startswith("application/json") else body
        return get


class AccountsRouteTest(Base):
    def test_no_accounts_conf_lists_default_only(self):
        st, d = self.serve()("/api/accounts")
        self.assertEqual(st, 200)
        self.assertEqual([a["label"] for a in d["accounts"]], ["default"])
        self.assertTrue(d["accounts"][0]["default"])
        self.assertIsNone(d["accounts"][0]["plan_usage"])
        self.assertFalse(d["configured"])
        self.assertEqual(self.calls(), [])  # reading accounts runs no claude child

    def test_accounts_with_plan_usage(self):
        self.write_conf()
        st, d = self.serve()("/api/accounts")
        self.assertEqual(st, 200)
        self.assertTrue(d["configured"])
        work = next(a for a in d["accounts"] if a["label"] == "work")
        self.assertEqual(work["config_dir"], "~/.claude-work")
        self.assertEqual(work["note"], "Team plan")
        self.assertEqual(work["plan_usage"]["five_hour"]["used_percentage"], 42)
        self.assertIn("resets_at", work["plan_usage"]["seven_day"])
        self.assertFalse(work["hooks"])
        self.assertNotIn(str(self.home), json.dumps(d))  # home folder written as ~

    def test_refused_file_reports_error(self):
        self.write_conf()
        os.chmod(self.kit / "accounts.conf", 0o666)
        st, d = self.serve()("/api/accounts")
        self.assertEqual(st, 200)
        self.assertEqual([a["label"] for a in d["accounts"]], ["default"])
        self.assertTrue(any("writable" in e for e in d["errors"]))


class SessionsRouteTest(Base):
    def test_sessions_per_account_with_platform_and_errors(self):
        self.write_conf()
        get = self.serve()
        st, d = get("/api/sessions")
        self.assertEqual(st, 200)
        by = {a["label"]: a for a in d["accounts"]}
        self.assertEqual(sorted(by), ["broken", "default", "work"])
        self.assertIn("exit 3", by["broken"]["error"])
        s = by["default"]["sessions"][0]
        self.assertEqual(s["platform"], web_server.platform_id(self.root))
        self.assertEqual(s["waiting_for"], "permission prompt")
        self.assertEqual(s["actions"], [])
        self.assertIsNone(s["last_event"])
        bg = by["default"]["sessions"][1]
        self.assertIsNone(bg["platform"])
        self.assertEqual(bg["actions"], ["message"])

    def test_last_event_joined(self):
        get = self.serve()
        self.httpd.hook_events.add("default", {"hook_event_name": "PreToolUse", "session_id": UUID.upper(),
                                               "cwd": self.root, "tool_name": "Bash", "tool_input": {"x": 1}})
        st, d = get("/api/sessions")
        s = d["accounts"][0]["sessions"][0]
        self.assertEqual((s["last_event"]["event"], s["last_event"]["tool"]), ("PreToolUse", "Bash"))
        self.assertNotIn("tool_input", json.dumps(d))

    def test_account_filter_all_and_errors(self):
        self.write_conf()
        get = self.serve()
        st, d = get("/api/sessions?account=work&all=1")
        self.assertEqual(st, 200)
        self.assertEqual([a["label"] for a in d["accounts"]], ["work"])
        self.assertIn(["agents", "--json", "--all"], self.calls())
        self.assertEqual(get("/api/sessions?account=nobody")[0], 404)
        self.assertEqual(get("/api/sessions?account=Bad%20Label")[0], 400)


class DumpTest(Base):
    def dump(self):
        out = __import__("io").StringIO()
        self.assertEqual(web_server.dump([], roots=[self.root], out=out), 0)
        return json.loads(out.getvalue())

    def test_dump_without_accounts_conf_runs_no_claude(self):
        d = self.dump()
        self.assertEqual([a["label"] for a in d["accounts"]], ["default"])
        self.assertIsNone(d["sessions"])
        self.assertEqual(self.calls(), [])

    def test_dump_accounts_and_sessions(self):
        self.write_conf()
        d = self.dump()
        self.assertEqual(d["dump"], 1)  # schema unchanged
        work = next(a for a in d["accounts"] if a["label"] == "work")
        self.assertEqual(sorted(work), ["default", "label", "note", "plan_usage"])
        text = json.dumps(d["sessions"])
        for bad in ('"pid"', '"root"', '"config_dir"', '"last_event"', '"events"'):
            self.assertNotIn(bad, text)
        dflt = next(g for g in d["sessions"] if g["label"] == "default")
        self.assertEqual(dflt["sessions"][0]["platform"], web_server.platform_id(self.root))
        # the hub keeps the keys through its allowlist
        checked = hub.check_dump(d)
        self.assertEqual(checked["accounts"], d["accounts"])
        self.assertEqual(checked["sessions"], d["sessions"])


class HubAllowlistTest(unittest.TestCase):
    BASE = {"dump": 1, "kit_version": "4.0.0", "platforms": []}

    def test_old_remote_has_no_keys(self):
        out = hub.check_dump(dict(self.BASE))
        self.assertNotIn("accounts", out)
        self.assertNotIn("sessions", out)

    def test_unknown_and_private_keys_dropped(self):
        d = dict(self.BASE, accounts=[{"label": "a", "config_dir": "/home/x/.claude", "token": "t", "default": True},
                                      "junk"],
                 sessions=[{"label": "a", "error": None, "age": 3, "events": [1],
                            "sessions": [{"kind": "interactive", "pid": 5, "root": "/r", "name": "n" * 9000,
                                          "transcript_path": "/t", "actions": []}, 7]}])
        out = hub.check_dump(d)
        self.assertEqual(out["accounts"], [{"label": "a", "default": True}])
        g = out["sessions"][0]
        self.assertNotIn("events", g)
        self.assertEqual(sorted(g["sessions"][0]), ["actions", "kind", "name"])
        self.assertEqual(len(g["sessions"][0]["name"]), hub.STR_MAX)
        self.assertEqual(len(g["sessions"]), 1)

    def test_bad_shapes_become_null(self):
        out = hub.check_dump(dict(self.BASE, accounts="x", sessions=None))
        self.assertIsNone(out["accounts"])
        self.assertIsNone(out["sessions"])

    def test_card_keeps_reported_keys_only(self):
        p = hub.Poller([], ssh=["/bin/false"])
        p.hosts["h"] = {"name": "h", "ssh": "h", "os": "linux", "interval": 30, "control": "off", "port": 22}
        p.order = ["h"]
        with mock.patch.object(p, "entry", return_value={"data": {"platforms": [], "sessions": None}, "error": None,
                                                         "at": 1, "error_at": None, "next": 2}):
            card = p.card("h")
        self.assertNotIn("accounts", card)
        self.assertIn("sessions", card)


class PageTest(unittest.TestCase):
    def read(self, name):
        return (WEB / name).read_text(encoding="utf-8")

    def test_static_routes(self):
        self.assertEqual(web_server.STATIC["/sessions"][0], "sessions.html")
        self.assertEqual(web_server.STATIC["/sessions.js"][0], "sessions.js")

    def test_page_text_only_and_no_writes(self):
        html, js = self.read("sessions.html"), self.read("sessions.js")
        self.assertIn('<script src="/sessions.js" defer></script>', html)
        self.assertFalse(re.search(r"<script(?![^>]*\ssrc=)", html), "inline script")
        self.assertNotIn("style=", html)
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function",
                    ".style."):
            self.assertNotIn(bad, js, bad)
        # the one write: POST /api/cloud with the token (4.1 S031, § 12.5); sessions are never written to
        self.assertEqual(re.findall(r'fetch\("(/api/[a-z/]+)", \{ method: "POST"', js), ["/api/cloud"])
        self.assertEqual(js.count('method: "POST"'), 1)
        # /api/hub/hosts: the Machine picker's list on a hub (4.12 S010g); a machine's reads go through remote.js;
        # /api/sessions/events: another machine's live events of one session (4.12 S010h)
        self.assertEqual(sorted(set(re.findall(r'"(/api/[a-z/]+)', js))), ["/api/accounts", "/api/cloud", "/api/config",
                                                                          "/api/hub/hosts", "/api/sessions",
                                                                          "/api/sessions/events"])
        self.assertIn("view-only", js)

    def test_dashboard_and_hub_link_the_view(self):
        self.assertIn('href="/sessions"', self.read("index.html"))
        self.assertIn('<script src="/sessions.js" defer></script>', self.read("overview.html"))


if __name__ == "__main__":
    unittest.main()
