"""Policy, what-if and live controls events (S020, CONTROLS §§ 9.4, 9.5, 9.7) on fixture platforms
only (a 3.7 fixture and an old-kit fixture, built as in test_controls_api). LOOPSTER_POLICY points into the temp
folder, so the real machine policy is never read or written.
"""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_controls_api as base  # noqa: E402

STEPS = """# Loop tasks — demo

## Context loading

- `cat loopster/RULES.md`.

## T1 — first

- [ ] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: true
- [ ] **S002** {rung:opus-high est:10m tok:3M} two. Verify: true
- [ ] **S003** {rung:opus-xhigh} three. Verify: true
"""


def mtimes(repo):
    out = {}
    for d, _, files in os.walk(repo / "loopster"):
        for f in files:
            p = os.path.join(d, f)
            out[p] = os.stat(p).st_mtime_ns
    return out


class Base(base.ControlsApiBase):
    @classmethod
    def setUpClass(cls):
        old, base.STEPS = base.STEPS, STEPS  # this file's fixture steps, restored for test_controls_api
        try:
            super().setUpClass()
        finally:
            base.STEPS = old


class PolicyApi(Base):
    def test_policy_get_lists_platforms(self):
        st, body = self.request("GET", "/api/policy")
        self.assertEqual(st, 200)
        self.assertTrue(body["valid"])
        self.assertFalse(body["path_is_default"])
        self.assertNotIn("path", body)
        ids = {p["id"]: p for p in body["platforms"]}
        self.assertTrue(ids[self.pid_new]["bound"])
        self.assertFalse(ids[self.pid_old]["bound"])
        self.assertIn("max", body["slots"])

    def test_policy_post_set_remove_invalid(self):
        st, body = self.request("POST", "/api/policy", {"set": {"max_active_workers": 2}})
        self.assertEqual(st, 200, body)
        self.assertEqual(body["policy"]["max_active_workers"], 2)
        self.assertEqual(json.loads(Path(os.environ["LOOPSTER_POLICY"]).read_text(encoding="utf-8"))["max_active_workers"], 2)
        self.assertTrue(any(e.get("actor") == base.ACTOR for e in body["log"]), body["log"])
        st, body = self.request("POST", "/api/policy", {"set": {"max_active_workers": None}})
        self.assertEqual(st, 200, body)
        self.assertNotIn("max_active_workers", body["policy"])
        st, body = self.request("POST", "/api/policy", {"set": {"max_active_workers": 99}})
        self.assertEqual(st, 400, body)
        st, body = self.request("POST", "/api/policy", {"set": {"bogus": 1}})
        self.assertEqual(st, 400, body)
        st, body = self.request("POST", "/api/policy", {"set": {"max_active_workers": 1}}, token=None)
        self.assertEqual(st, 401)


class WhatIf(Base):
    def test_ceiling_lowers_tokens_and_writes_nothing(self):
        before = mtimes(self.new)
        st, body = self.request("POST", "/api/whatif", {"p": self.pid_new, "values": {"LOOPSTER_CEILING_RUNG": "opus-medium"}},
                                token=None)
        self.assertEqual(st, 200, body)
        self.assertEqual(body["errors"], {})
        self.assertLess(body["after"]["tokens"], body["before"]["tokens"])
        self.assertLess(body["after"]["cost"], body["before"]["cost"])
        changed = {s["id"]: (s["before"], s["after"]) for s in body["steps"]}
        self.assertEqual(changed, {"S002": ("opus-high", "opus-medium"), "S003": ("opus-xhigh", "opus-medium")})
        self.assertEqual(mtimes(self.new), before)
        self.assertFalse((self.new / "loopster" / ".state" / "controls.json").exists())

    def test_override_and_unchanged(self):
        st, body = self.request("POST", "/api/whatif", {"p": self.pid_new, "overrides": {"S001": "haiku-low"}})
        self.assertEqual(st, 200, body)
        self.assertEqual([(s["id"], s["after"]) for s in body["steps"]], [("S001", "haiku-low")])
        st, body = self.request("POST", "/api/whatif", {"p": self.pid_new})
        self.assertEqual(st, 200, body)
        self.assertEqual(body["before"], body["after"])
        self.assertEqual(body["steps"], [])

    def test_invalid_value_in_errors(self):
        st, body = self.request("POST", "/api/whatif", {"p": self.pid_new, "values": {"LOOPSTER_CEILING_RUNG": "nope-high"}})
        self.assertEqual(st, 200, body)
        self.assertIn("LOOPSTER_CEILING_RUNG", body["errors"])
        st, body = self.request("POST", "/api/whatif", {"p": self.pid_new, "values": {"NOT_A_KEY": "1"}})
        self.assertEqual(st, 200, body)
        self.assertIn("NOT_A_KEY", body["errors"])

    def test_window_wait(self):
        st, body = self.request("POST", "/api/whatif", {"p": self.pid_new, "values": {
            "LOOPSTER_RUN_WINDOWS": "daily 00:00-00:01", "LOOPSTER_RUN_TZ": "UTC"}})
        self.assertEqual(st, 200, body)
        self.assertGreater(body["after"]["finish"], body["before"]["finish"])
        self.assertTrue(body["waits"] and body["waits"][0]["kind"] == "window")

    def test_refusals(self):
        c = base.http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        data = json.dumps({"p": self.pid_new}).encode()
        c.request("POST", "/api/whatif", body=data, headers={
            "Host": "127.0.0.1:%d" % self.port, "Origin": "http://evil.example", "Content-Type": "application/json",
            "Content-Length": str(len(data))})
        r = c.getresponse()
        r.read()
        c.close()
        self.assertEqual(r.status, 403)
        st, body = self.request("POST", "/api/whatif", {"p": self.pid_old})
        self.assertEqual(st, 409, body)
        st, body = self.request("POST", "/api/whatif", {"p": self.pid_new, "overrides": {"S001": "$(x)"}})
        self.assertEqual(st, 400, body)


class ReadOnlyWhatIf(Base):
    read_only = True

    def test_no_post_routes(self):
        st, _ = self.request("POST", "/api/whatif", {"p": self.pid_new})
        self.assertEqual(st, 405)
        st, body = self.request("GET", "/api/policy")
        self.assertEqual(st, 200)


class ControlsEvent(Base):
    def test_overlay_write_sends_controls_event(self):
        plat = self.httpd.registry.get(self.pid_new)
        client = base.web_server.Client()
        plat.watch.clients = {client}
        try:
            plat.watch.start(plat.snapshot())
            subprocess.run([sys.executable, "-B", str(self.new / "loopster" / "controls.py"), "--loop-dir",
                            str(self.new / "loopster"), "set", "PAUSE_SECONDS", "30"], check=True, capture_output=True)
            plat.watch.tick()
            events = []
            while not client.q.empty():
                events.append(client.q.get_nowait())
            ctl = [json.loads(d) for e, d in events if e == "controls"]
            self.assertEqual(len(ctl), 1, events)
            self.assertIn("overlay", ctl[0]["changed"])
            self.assertIn("audit", ctl[0]["changed"])
            self.assertEqual(set(ctl[0]), {"changed", "t"})
            plat.watch.tick()
            self.assertTrue(client.q.empty())
        finally:
            plat.watch.clients = set()


if __name__ == "__main__":
    unittest.main()
