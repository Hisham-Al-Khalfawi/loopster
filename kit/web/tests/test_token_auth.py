"""Scoped tokens in the server (FEATURES § 13.3, § 13.6, § 13.10; S050): the route-to-permission table covers
every route and every value of the multiplexed routes; admin token, scoped token, missing, bad, revoked, expired
and unreadable-store answers; permission and scope refusals (403 with the permission); the token routes; audit
actors; the hub's accounts/sessions parts only for sessions.view. Fixture platforms in a temp dir, a temp
LOOPSTER_HOME for tokens.json, a free port."""
import http.client
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "engine"))
sys.path.insert(0, str(HERE))
import server as web_server  # noqa: E402
import permissions  # noqa: E402
import tokens  # noqa: E402
import hub  # noqa: E402
import chat  # noqa: E402
import controls  # noqa: E402
import test_controls_api as base  # noqa: E402


def needs(method, path, data):
    return web_server.request_needs(method, path, data)


class RouteTableTest(unittest.TestCase):
    """§ 13.6: a route, action, op, policy key, chat kind, cloud action or hub verb without a permission fails."""

    def test_every_route_has_a_row(self):
        routes = ["GET " + r for r in web_server.ROUTES] + ["POST " + r for r in web_server.POST_ROUTES] + \
                 ["GET " + r for r in web_server.PREFIX_ROUTES] + \
                 ["POST " + web_server.HOOK_ROUTE, "POST " + web_server.CHANNEL_REPLY_ROUTE]
        unmapped = [r for r in routes if r not in web_server.ROUTE_PERMS]
        self.assertEqual(unmapped, [], "routes without a permission row")
        stale = [r for r in web_server.ROUTE_PERMS if r not in routes]
        self.assertEqual(stale, [], "rows for routes that do not exist")

    def test_every_permission_named_is_in_the_catalogue(self):
        ids = permissions.by_id()
        for route, rule in web_server.ROUTE_PERMS.items():
            if rule in ("none", "outside", "any") or rule.startswith("by "):
                continue
            self.assertIn(rule, ids, route)

    def check(self, path, data):
        got = needs("POST", path, data)
        self.assertTrue(got, (path, data))
        for perm, _, _ in got:
            self.assertIn(perm, permissions.by_id(), (path, data))

    def test_multiplexed_values_all_map(self):
        for a in web_server.FULL_ACTIONS:
            self.check("/api/action", {"p": "x", "action": a})
        for key in controls.CATALOGUE:
            for op in ("set", "unset"):
                self.check("/api/control", {"p": "x", "op": op, "key": key})
        for op in ("reset", "undo", "preset", "override"):
            self.check("/api/control", {"p": "x", "op": op})
        for k in ("max_active_workers", "priority", "plan_guard", "remote_control", "channel"):
            self.check("/api/policy", {"set": {k: 1}})
        for kind in chat.KINDS:  # each target kind of chat.parse_target
            with mock.patch.object(chat, "parse_target", return_value=(kind, "x")):
                self.check("/api/chat", {"p": "x", "target": kind + ":x"})
        self.check("/api/chat", {"p": "x", "target": "note"})
        for a in ("new", "add", "remove", "send"):
            self.check("/api/cloud", {"action": a})
        for t in ("queue", "queued:010-x.md"):
            self.check("/api/draft/submit", {"p": "x", "target": t})
        self.assertEqual(needs("POST", "/api/draft/submit", {"p": "x", "target": "running"}), [])
        for verb in list(hub.ACTION_VERBS) + list(hub.FULL_VERBS):
            args = {"op": "set", "key": "PAUSE_SECONDS"} if verb == "control" else \
                {"target": "queue"} if verb == "draft-submit" else \
                {"target": "note:S001"} if verb == "chat-send" else \
                {"action": "new"} if verb == "cloud" else \
                {"set": {"priority": 1}} if verb == "policy-set" else {}
            self.check("/api/hub/action", {"h": "h1", "p": "x", "verb": verb, "args": args})

    def test_unknown_values_map_to_none(self):
        self.assertIsNone(needs("POST", "/api/action", {"action": "bogus"}))
        self.assertIsNone(needs("POST", "/api/control", {"op": "set", "key": "NO_SUCH_KEY"}))
        self.assertIsNone(needs("POST", "/api/policy", {"set": {"bogus": 1}}))
        self.assertIsNone(needs("POST", "/api/cloud", {"action": "bogus"}))
        self.assertIsNone(needs("POST", "/api/hub/action", {"h": "h1", "verb": "bogus"}))

    def test_hub_needs_the_hub_permission_and_the_own_one_for_the_host(self):
        got = needs("POST", "/api/hub/action", {"h": "h1", "p": "x", "verb": "pause"})
        self.assertEqual([(p, h) for p, _, h in got], [("hub.actions", "h1"), ("runner.pause", "h1")])
        got = needs("POST", "/api/hub/action", {"h": "h1", "p": "x", "verb": "controls-show"})
        self.assertEqual([p for p, _, _ in got], ["hub.view"])
        got = needs("POST", "/api/hub/action", {"h": "h1", "p": "x", "verb": "draft-submit",
                                                 "args": {"target": "running"}})
        self.assertEqual([p for p, _, _ in got], ["hub.full", "request.note", "request.append-step"])

    def test_hub_control_goes_by_the_op_the_remote_runs(self):
        # S055: the remote's api_control runs args.op; a key next to reset/preset/override must not decide
        hub = lambda args: [p for p, _, _ in needs("POST", "/api/hub/action",  # noqa: E731
                                                   {"h": "h1", "p": "x", "verb": "control", "args": args})]
        self.assertEqual(hub({"op": "set", "key": "PAUSE_SECONDS"}), ["hub.full", permissions.settings_perm(
            "PAUSE_SECONDS")])
        self.assertEqual(hub({"op": "unset", "key": "PAUSE_SECONDS"})[1], permissions.settings_perm("PAUSE_SECONDS"))
        self.assertEqual(hub({"op": "reset", "key": "PAUSE_SECONDS"}), ["hub.full", "settings.reset"])
        self.assertEqual(hub({"op": "undo", "key": "PAUSE_SECONDS"}), ["hub.full", "settings.reset"])
        self.assertEqual(hub({"op": "preset", "verb": "apply", "name": "x", "key": "PAUSE_SECONDS"}),
                         ["hub.full", "settings.presets"])
        self.assertEqual(hub({"op": "override", "verb": "clear", "all": True, "key": "PAUSE_SECONDS"}),
                         ["hub.full", "settings.overrides"])
        self.assertIsNone(needs("POST", "/api/hub/action", {"h": "h1", "p": "x", "verb": "control",
                                                            "args": {"key": "PAUSE_SECONDS"}}))

    def test_hub_new_verbs_need_their_own_permission(self):
        # HUB-REMOTE § 3.2: the hub permission of the level, then the machine route's own one per field
        def hub(verb, args=None):
            got = needs("POST", "/api/hub/action", {"h": "h1", "p": "x", "verb": verb, "args": args or {}})
            return None if got is None else [(p, h) for p, _, h in got]
        self.assertEqual(hub("retry-now"), [("hub.actions", "h1"), ("request.retry-now", "h1")])
        for verb in ("resolve", "skip", "gate-answer"):
            self.assertEqual(hub(verb), [("hub.full", "h1"), ("request." + verb, "h1")])
        self.assertEqual(hub("scheduler-start"), [("hub.full", "h1"), ("scheduler.start", "h1")])
        for target, perm in (("note", "chat.note"), ("note:S001", "chat.note"), ("bg:abc", "chat.background"),
                             ("cloud:abc", "chat.cloud"), ("channel:abc", "chat.channel")):
            self.assertEqual(hub("chat-send", {"target": target, "text": "hi"}), [("hub.full", "h1"), (perm, "h1")])
        for action, perm in (("new", "cloud.new"), ("add", "cloud.register"), ("remove", "cloud.register"),
                             ("send", "cloud.send")):
            self.assertEqual(hub("cloud", {"action": action}), [("hub.full", "h1"), (perm, "h1")])
        self.assertEqual(hub("policy-set", {"set": {"priority": 1, "max_active_workers": 2}}),
                         [("hub.full", "h1"), ("policy.max-active-workers", "h1"), ("policy.priority", "h1")])
        # nothing a hub can never do, nor a value without a permission
        for verb, args in (("chat-send", {}), ("chat-send", {"target": "bogus:x"}), ("chat-send", {"target": 1}),
                           ("cloud", {}), ("cloud", {"action": "bogus"}), ("policy-set", {}),
                           ("policy-set", {"set": {}}), ("policy-set", {"set": {"bogus": 1}})):
            self.assertIsNone(hub(verb, args), (verb, args))
        # the machine-only keys: hub.full only, so the route's plain refusal (403, both sides) answers (S008c)
        for ch in ({"remote_control": "full"}, {"channel": True}, {"priority": 1, "remote_control": "full"}):
            self.assertEqual(hub("policy-set", {"set": ch}), [("hub.full", "h1")], ch)

    def test_hub_draft_submit_running_ignores_a_request_field(self):
        # S055: the remote's submit_running decides note and/or append-step from the draft, not from args
        got = needs("POST", "/api/hub/action", {"h": "h1", "p": "x", "verb": "draft-submit",
                                                 "args": {"target": "running", "request": "note"}})
        self.assertEqual([p for p, _, _ in got], ["hub.full", "request.note", "request.append-step"])

    def test_hub_get_by_path(self):
        """HUB-REMOTE § 2.2: hub.view for the machine, then the read table's own permission; outside it: none."""
        got = needs("GET", "/api/hub/get", {"h": "h1", "path": "/api/step?p=x&id=S001"})
        self.assertEqual([(p, h) for p, _, h in got], [("hub.view", "h1")])
        got = needs("GET", "/api/hub/get", {"h": "h1", "path": "/api/live?p=x"})
        self.assertEqual([(p, h) for p, _, h in got], [("hub.view", "h1"), ("view.live", "h1")])
        for route, row in hub.REMOTE_READS.items():
            got = needs("GET", "/api/hub/get", {"h": "h1", "path": route})
            self.assertEqual([p for p, _, _ in got], ["hub.view"] + ([row[1]] if row[1] else []), route)
            for perm, _, _ in got:
                self.assertIn(perm, permissions.by_id(), route)
        for path in ("/api/tokens", "/api/config", "/api/permissions", "/events", None):
            self.assertIsNone(needs("GET", "/api/hub/get", {"h": "h1", "path": path}), path)

    def test_hub_live_follow_needs_both(self):
        """HUB-REMOTE § 2.3: the remote Live screen needs hub.view and view.live for that machine."""
        got = needs("GET", "/api/hub/live-follow", {"h": "h1", "p": "x"})
        self.assertEqual([(p, h) for p, _, h in got], [("hub.view", "h1"), ("view.live", "h1")])
        self.assertIsNone(needs("GET", "/api/hub/live-follow", {"p": "x"}))

    def test_hub_machines_by_op(self):
        for op in ("keys", "check", "hide", "remove"):
            self.assertEqual(needs("POST", "/api/hub/machines", {"op": op, "name": "box"}), [("hub.machines", None, None)])
        self.assertEqual(needs("POST", "/api/hub/machines", {"op": "level", "name": "box", "level": "full"}),
                         [("hub.levels", None, "box")])
        self.assertIsNone(needs("POST", "/api/hub/machines", {"op": "bogus"}))
        self.assertIsNone(needs("POST", "/api/hub/machines", {"op": "level", "name": 3}))
        cat = permissions.by_id()
        self.assertEqual((cat["hub.machines"]["risk"], cat["hub.machines"]["scope"]), ("change", "machine"))
        self.assertEqual((cat["hub.levels"]["risk"], cat["hub.levels"]["scope"]), ("runs code", "host"))

    def test_policy_needs_each_key(self):
        got = needs("POST", "/api/policy", {"set": {"priority": "x", "channel": "on"}})
        self.assertEqual(sorted(p for p, _, _ in got), ["policy.channel", "policy.priority"])

    def test_principal_scope(self):
        entry = {"id": "t00000001", "label": "a", "perms": ["runner.pause", "hub.actions", "hub.view"],
                 "platforms": ["p1"], "hosts": ["h1"]}
        who = web_server.Principal(False, entry, "web:t00000001:a")
        self.assertTrue(who.in_scope("runner.pause", "p1")[0])
        self.assertEqual(who.in_scope("runner.pause", "p2"), (False, "token not valid for this project"))
        self.assertEqual(who.in_scope("runner.pause", None)[0], False)  # no platform named: needs "*"
        self.assertTrue(who.in_scope("hub.actions", host="h1")[0])
        self.assertEqual(who.in_scope("hub.actions", host="h2"), (False, "token not valid for this host"))
        # a remote platform: only the host scope applies
        self.assertTrue(who.in_scope("runner.pause", web_server._ANY, "h1")[0])
        self.assertFalse(who.in_scope("runner.pause", web_server._ANY, "h2")[0])
        self.assertTrue(web_server.Principal(True, actor="web:admin:abcdef").in_scope("runner.pause", "zz")[0])


class ServerTokenTest(base.ControlsApiBase):
    """A 3.7 fixture platform, the admin token and scoped tokens from a temp tokens.json."""

    @classmethod
    def setUpClass(cls):
        cls.kithome = Path(tempfile.mkdtemp(prefix="loopkithome."))
        cls.khpatch = mock.patch.dict(os.environ, {"LOOPSTER_HOME": str(cls.kithome)})
        cls.khpatch.start()
        super().setUpClass()
        cls.store = tokens.Store(cls.kithome / "tokens.json")

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.khpatch.stop()
        import shutil
        shutil.rmtree(cls.kithome, True)

    def setUp(self):
        self.httpd.auth._bad.clear()
        self.httpd.auth._locked_until = None

    def req(self, method, path, body=None, token=base.TOKEN):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        data = json.dumps(body).encode() if body is not None else None
        h = {"Host": "127.0.0.1:%d" % self.port}
        if token:
            h["X-Loop-Token"] = token
        if method == "POST":
            h.update({"Origin": "http://127.0.0.1:%d" % self.port, "Content-Type": "application/json",
                      "Content-Length": str(len(data))})
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        return r.status, json.loads(raw) if raw else None

    def make(self, label, perms, **kw):
        entry, secret = self.store.create(label, perms, **kw)
        self.addCleanup(lambda: self.store.revoke(entry["id"]) if self.store.get(entry["id"])["state"] == "active"
                        else None)
        return entry, secret

    def tokens_log(self):
        p = Path(os.environ["LOOPSTER_WEB_STATE"]) / "tokens.log"
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def test_admin_token_routes(self):
        st, d = self.req("GET", "/api/token/me")
        self.assertEqual((st, d["admin"]), (200, True))
        self.assertTrue(d["actor"].startswith("web:admin:"))
        st, d = self.req("GET", "/api/permissions", token=None)
        self.assertEqual(st, 200)
        self.assertEqual(len(d["catalogue"]), len(permissions.catalogue()))
        self.assertEqual(sorted(d["presets"]), sorted(permissions.PRESETS))
        st, d = self.req("POST", "/api/tokens", {"action": "create", "label": "web-made", "preset": "viewer",
                                                  "expires_days": 3})
        self.assertEqual(st, 200, d)
        self.assertTrue(d["secret"].startswith("lt1." + d["token"]["id"] + "."))
        self.assertNotIn("hash", d["token"])
        st, lst = self.req("GET", "/api/tokens")
        self.assertEqual(st, 200)
        self.assertIn(d["token"]["id"], [t["id"] for t in lst["tokens"]])
        self.assertNotIn(d["secret"], json.dumps(lst))
        self.assertNotIn("sha256:", json.dumps(lst))
        st, me = self.req("GET", "/api/token/me", token=d["secret"])
        self.assertEqual((st, me["label"], me["admin"]), (200, "web-made", False))
        self.assertNotIn("lt1.", json.dumps(me))
        st, r = self.req("POST", "/api/tokens", {"action": "create", "label": "bad", "perms": ["admin.tokens"]})
        self.assertEqual(st, 400, r)
        st, r = self.req("POST", "/api/tokens", {"action": "revoke", "id": d["token"]["id"]})
        self.assertEqual(st, 200, r)
        log = self.tokens_log()
        self.assertIn("create %s web-made" % d["token"]["id"], log)
        self.assertIn("revoke %s by web:admin:" % d["token"]["id"], log)
        self.assertNotIn(d["secret"], log)
        self.assertNotIn(d["secret"].split(".")[2][:8], log)

    def test_panel_data_maps_hosts_and_script(self):
        """S052: /api/permissions carries the page's control-to-permission maps; GET /api/tokens the hosts.conf
        names for the host picker (empty without the file); /tokens.js is served and loaded before app.js."""
        st, d = self.req("GET", "/api/permissions", token=None)
        self.assertEqual(st, 200)
        m = d["maps"]
        self.assertEqual(m["action"], permissions.ACTION_PERM)
        self.assertEqual(m["control_op"], permissions.CONTROL_OP_PERM)
        self.assertEqual(m["policy"], permissions.POLICY_PERM)
        self.assertEqual(m["chat"], permissions.CHAT_PERM)
        self.assertEqual(m["cloud"], permissions.CLOUD_PERM)
        st, lst = self.req("GET", "/api/tokens")
        self.assertEqual((st, lst["hosts"]), (200, []))
        (self.kithome / "hosts.conf").write_text("[alpha]\nssh = me@alpha.invalid\n", encoding="utf-8")
        os.chmod(self.kithome / "hosts.conf", 0o600)
        self.addCleanup(lambda: (self.kithome / "hosts.conf").unlink())
        st, lst = self.req("GET", "/api/tokens")
        self.assertEqual(lst["hosts"], ["alpha"])
        self.assertEqual(web_server.STATIC["/tokens.js"][0], "tokens.js")
        html = (Path(web_server.__file__).parent / "index.html").read_text(encoding="utf-8")
        self.assertLess(html.index('<script src="/tokens.js" defer></script>'), html.index("/app.js"))

    def test_401_statuses_and_lockout(self):
        st, d = self.req("GET", "/api/accounts", token=None)
        self.assertEqual((st, d["error"]), (401, "token needed"))
        entry, secret = self.make("rev", ["sessions.view"])
        self.assertEqual(self.req("GET", "/api/accounts", token=secret)[0], 200)
        self.store.revoke(entry["id"])
        for _ in range(7):  # revoked tokens never count toward the lock-out
            st, d = self.req("GET", "/api/accounts", token=secret)
            self.assertEqual((st, d["error"]), (401, "token revoked"))
        self.assertEqual(self.req("GET", "/api/token/me")[0], 200)
        # an expired token: created in the past through the store's clock
        e2, s2 = self.store.create("old2", ["sessions.view"], expires_days=1, now=time.time() - 3 * 86400)
        st, d = self.req("GET", "/api/accounts", token=s2)
        self.assertEqual((st, d["error"]), (401, "token expired"))
        self.assertIn("expired %s" % e2["id"], self.tokens_log())
        # a wrong secret for a known id counts like any bad token: 5 → 429
        bad = secret[:-4] + "AAAA"
        for _ in range(5):
            self.assertEqual(self.req("GET", "/api/accounts", token=bad)[0], 401)
        self.assertEqual(self.req("GET", "/api/token/me")[0], 429)

    def test_403_permission_and_scope(self):
        _, secret = self.make("viewer1", ["chat.view", "notify.test"], platforms=["someotherid"])
        st, d = self.req("POST", "/api/policy", {"set": {"max_active_workers": 2}}, token=secret)
        self.assertEqual((st, d["permission"]), (403, "policy.max-active-workers"))
        self.assertEqual(d["error"], "needs permission policy.max-active-workers")
        st, d = self.req("POST", "/api/action", {"p": self.pid_new, "action": "pause", "args": {}}, token=secret)
        self.assertEqual((st, d["permission"]), (403, "runner.pause"))
        st, d = self.req("GET", "/api/chat?p=" + self.pid_new, token=secret)
        self.assertEqual((st, d["error"]), (403, "token not valid for this project"))
        self.assertEqual(self.req("GET", "/api/tokens", token=secret)[1]["permission"], "admin.tokens")
        st, d = self.req("POST", "/api/tokens", {"action": "revoke-all"}, token=secret)
        self.assertEqual((st, d["permission"]), (403, "admin.tokens"))
        st, d = self.req("POST", "/api/token/rotate", {}, token=secret)
        self.assertEqual((st, d["permission"]), (403, "admin.rotate"))
        st, d = self.req("POST", "/api/action", {"p": self.pid_new, "action": "bogus"}, token=secret)
        self.assertEqual(st, 400)
        self.assertIn("refused ", self.tokens_log())
        # the admin still does it, and still gets the route's own 400 for an unknown action
        self.assertEqual(self.req("POST", "/api/action", {"p": self.pid_new, "action": "bogus"})[0], 400)

    def test_scoped_write_and_audit_actor(self):
        entry, secret = self.make("ops1", ["runner.pause", "runner.release"], platforms=[self.pid_new])
        st, d = self.req("POST", "/api/action", {"p": self.pid_new, "action": "pause",
                                                 "args": {"hours": "2"}}, token=secret)
        self.assertEqual(st, 200, d)
        st, d = self.req("POST", "/api/action", {"p": self.pid_new, "action": "release", "args": {}},
                         token=secret)
        self.assertEqual(st, 200, d)
        actor = "web:%s:ops1" % entry["id"]
        self.assertTrue(any(e.get("actor") == actor for e in self.audit()), self.audit()[-3:])
        log = self.state(self.new, "controls.log").read_text(encoding="utf-8")
        self.assertNotIn(secret, log)
        self.assertEqual(self.req("POST", "/api/action", {"p": self.pid_old, "action": "pause", "args": {}},
                                  token=secret)[1]["error"], "token not valid for this project")
        self.assertIsNotNone(self.store.get(entry["id"])["last_used"])

    def test_unreadable_store_refuses_scoped_tokens_only(self):
        _, secret = self.make("cor", ["sessions.view"])
        path = self.kithome / "tokens.json"
        good = path.read_bytes()
        try:
            path.write_text("{not json", encoding="utf-8")
            self.assertEqual(self.req("GET", "/api/accounts", token=secret)[0], 401)
            self.assertEqual(self.req("GET", "/api/accounts")[0], 200)
            self.assertIn("tokens.json unreadable; scoped tokens refused", self.tokens_log())
        finally:
            path.write_bytes(good)
        self.assertEqual(self.req("GET", "/api/accounts", token=secret)[0], 200)

    def test_hub_cards_hide_sessions_without_sessions_view(self):
        h = web_server.Handler.__new__(web_server.Handler)
        h.server = self.httpd
        h.headers = http.client.HTTPMessage()
        self.assertIsNone(h.optional_principal())
        _, secret = self.make("hubv", ["sessions.view"])
        h.headers["X-Loop-Token"] = secret
        who = h.optional_principal()
        self.assertEqual(who.label, "hubv")
        h.headers.replace_header("X-Loop-Token", "lt1.t00000000.nope")
        n = len(self.httpd.auth._bad)
        self.assertIsNone(h.optional_principal())
        self.assertEqual(len(self.httpd.auth._bad), n, "a no-token route never counts a bad token")


if __name__ == "__main__":
    unittest.main()
