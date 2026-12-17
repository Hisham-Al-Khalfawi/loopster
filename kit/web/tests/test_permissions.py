"""The permission catalogue (FEATURES § 13.4, § 13.5): every controls group, /api/action action, request action,
hub verb, chat target kind, cloud action and policy key has exactly one permission; admin-only ids are never
grantable; presets; implied permissions; machine permissions need platform scope "all"."""
import inspect
import re
import sys
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "engine"))
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(KIT / "web"))
import permissions  # noqa: E402
import controls  # noqa: E402
import hub  # noqa: E402
import chat  # noqa: E402
import server as web_server  # noqa: E402

RISKS = {"view sensitive", "change", "runs code", "admin only"}
SCOPES = {"platform", "machine", "host"}


class Catalogue(unittest.TestCase):
    def setUp(self):
        self.cat = permissions.catalogue()
        self.ids = permissions.by_id()

    def test_entries_well_formed_and_unique(self):
        seen = set()
        for e in self.cat:
            self.assertEqual(set(e), {"id", "group", "label", "allows", "risk", "scope", "admin_only", "implies"})
            self.assertRegex(e["id"], r"^[a-z]+\.[a-z-]+\Z")
            self.assertNotIn(e["id"], seen)
            seen.add(e["id"])
            self.assertIn(e["risk"], RISKS)
            self.assertIn(e["scope"], SCOPES)
            self.assertTrue(e["allows"] and e["label"] and e["group"])
            self.assertEqual(e["admin_only"], e["risk"] == "admin only")
            for i in e["implies"]:
                self.assertIn(i, self.ids)
        self.assertEqual(len(self.cat), 73)  # hub.machines, hub.levels (HUB-REMOTE § 1.8) + FEATURES § 13.4 table + request.retry-now/resolve/skip (§ 14.7) + view.monitor (OWNER-UX § 6c.2 D) + settings.warnings, queue.seen (§ 6k.2) + policy.warn-usage-pct (S009t) + request.gate-answer (OWNER-UX § 6.7) + policy.warn-health (4.11 S010) + policy.capacity (4.13 S004)

    def test_admin_only(self):
        self.assertEqual(sorted(e["id"] for e in self.cat if e["admin_only"]), ["admin.rotate", "admin.tokens"])

    def test_settings_group_per_controls_group(self):
        groups = {v["group"] for v in controls.CATALOGUE.values()}
        for g in groups:
            self.assertIn(g, permissions.SETTINGS_INFO, "controls group %r has no permission entry" % g)
            self.assertIn(permissions.settings_perm_for_group(g), self.ids)
        for key in controls.CATALOGUE:
            self.assertIn(permissions.settings_perm(key), self.ids)
        self.assertIsNone(permissions.settings_perm("NO_SUCH_KEY"))
        self.assertEqual(permissions.settings_perm("LOOPSTER_PARALLEL"), "settings.throughput")

    def test_every_web_action_mapped(self):
        for a in web_server.FULL_ACTIONS:
            self.assertIn(permissions.ACTION_PERM.get(a), self.ids, "action %s" % a)
        self.assertEqual(set(permissions.ACTION_PERM), set(web_server.FULL_ACTIONS))

    def test_every_request_action_mapped(self):
        for a in controls.REQUEST_ACTIONS:
            self.assertIn(permissions.REQUEST_PERM.get(a), self.ids, "request action %s" % a)
        self.assertEqual(permissions.REQUEST_PERM["queue-edit"], "queue.edit")
        self.assertEqual(permissions.REQUEST_PERM["queue-program"], "queue.program")
        self.assertEqual(self.ids["request.append-step"]["risk"], "runs code")
        self.assertEqual(self.ids["queue.program"]["risk"], "runs code")

    def test_control_ops(self):
        src = inspect.getsource(web_server.Handler.api_control)
        ops = re.search(r'op not in \(([^)]*)\)', src).group(1)
        ops = set(re.findall(r'"([a-z-]+)"', ops))
        self.assertEqual(ops, set(permissions.CONTROL_OP_PERM) | {"set", "unset"})
        self.assertEqual(permissions.for_control("set", "LOOPSTER_PARALLEL"), "settings.throughput")
        self.assertEqual(permissions.for_control("unset", "SOFT_LIMIT"), "settings.time")
        self.assertEqual(permissions.for_control("reset"), "settings.reset")
        self.assertEqual(permissions.for_control("undo"), "settings.reset")
        self.assertEqual(permissions.for_control("preset"), "settings.presets")
        self.assertEqual(permissions.for_control("override"), "settings.overrides")
        self.assertIsNone(permissions.for_control("set", "NO_SUCH_KEY"))
        self.assertIsNone(permissions.for_control("bogus"))

    def test_policy_keys(self):
        src = inspect.getsource(web_server.Handler.api_policy_post)
        self.assertIn("k not in C.POLICY_KEYS", src)      # the route takes exactly the controls policy keys
        import controls
        self.assertEqual(set(controls.POLICY_KEYS), set(permissions.POLICY_PERM))
        for p in permissions.POLICY_PERM.values():
            self.assertEqual(self.ids[p]["scope"], "machine")
        for k in controls.CAPACITY_LEVELS:
            self.assertEqual(permissions.POLICY_PERM[k], "policy.capacity")
        self.assertEqual(self.ids["policy.capacity"]["risk"], self.ids["policy.warn-health"]["risk"])

    def test_chat_kinds_cloud_draft(self):
        self.assertEqual(set(permissions.CHAT_PERM), set(chat.KINDS))
        src = inspect.getsource(web_server.Handler.api_cloud_post)
        acts = re.search(r'action not in \(([^)]*)\)', src).group(1)
        self.assertEqual(set(re.findall(r'"([a-z]+)"', acts)), set(permissions.CLOUD_PERM))
        for p in list(permissions.CHAT_PERM.values()) + list(permissions.CLOUD_PERM.values()):
            self.assertIn(p, self.ids)
        self.assertEqual(permissions.for_draft_submit("queue"), "queue.program")
        self.assertEqual(permissions.for_draft_submit("queued:foo.md"), "queue.edit")
        self.assertEqual(permissions.for_draft_submit("running", "note"), "request.note")
        self.assertEqual(permissions.for_draft_submit("running", "append-step"), "request.append-step")
        self.assertIsNone(permissions.for_draft_submit("running", "bogus"))
        self.assertIsNone(permissions.for_draft_submit("elsewhere"))

    def test_hub_verbs(self):
        verbs = set(hub.ACTION_VERBS) | set(hub.FULL_VERBS)
        self.assertEqual(set(permissions.HUB_VERB_PERM), verbs)
        self.assertTrue(set(web_server.REMOTE_POST) <= verbs)
        self.assertTrue(set(web_server.REMOTE_GET) <= verbs)
        for v in verbs:
            want = ("hub.full" if v in hub.FULL_VERBS else
                    "hub.view" if v in web_server.REMOTE_READ else "hub.actions")
            self.assertEqual(permissions.HUB_VERB_PERM[v], want, v)
            if v in web_server.REMOTE_READ:
                self.assertIsNone(permissions.hub_own_perm(v))
            elif v not in ("control", "draft-submit", "chat-send", "cloud", "policy-set"):
                self.assertIn(permissions.hub_own_perm(v), self.ids, v)
        self.assertEqual(permissions.hub_own_perm("pause"), "runner.pause")
        self.assertEqual(permissions.hub_own_perm("control", key="LOOPSTER_PARALLEL"), "settings.throughput")
        self.assertEqual(permissions.hub_own_perm("draft-save"), "editor.drafts")
        self.assertEqual(permissions.hub_own_perm("draft-submit", target="queue"), "queue.program")
        self.assertIsNone(permissions.hub_own_perm("chat"))
        self.assertEqual(permissions.hub_own_perm("retry-now"), "request.retry-now")
        self.assertEqual(permissions.hub_own_perm("chat-send", target="bg:x"), "chat.background")
        self.assertEqual(permissions.hub_own_perm("cloud", action="send"), "cloud.send")
        self.assertEqual(permissions.hub_own_perm("policy-set", key="priority"), "policy.priority")
        for k in ("remote_control", "channel"):  # never from a hub (HUB-REMOTE § 3.2)
            self.assertIsNone(permissions.hub_own_perm("policy-set", key=k))
        self.assertEqual(self.ids["hub.full"]["implies"], ["hub.actions"])
        self.assertEqual(self.ids["hub.actions"]["implies"], ["hub.view"])

    def test_every_mapped_permission_exists(self):
        for table in (permissions.ACTION_PERM, permissions.REQUEST_PERM, permissions.CONTROL_OP_PERM,
                      permissions.POLICY_PERM, permissions.CHAT_PERM, permissions.CLOUD_PERM,
                      permissions.HUB_VERB_PERM):
            for k, p in table.items():
                self.assertIn(p, self.ids, k)
                self.assertFalse(self.ids[p]["admin_only"])


class Grant(unittest.TestCase):
    def test_implied_added_and_sorted(self):
        self.assertEqual(permissions.normalize(["hub.full", "runner.pause"]),
                         ["hub.actions", "hub.full", "hub.view", "runner.pause"])

    def test_refusals(self):
        for bad in (["admin.tokens"], ["admin.rotate"], ["no.such"], [], [3], "runner.pause"):
            with self.assertRaises(permissions.GrantError):
                permissions.normalize(bad)
        with self.assertRaises(permissions.GrantError):
            permissions.normalize(["policy.channel"], platforms=["alpha-123456"])
        with self.assertRaises(permissions.GrantError):
            permissions.normalize(["sessions.view", "runner.pause"], platforms=["alpha-123456"])
        self.assertEqual(permissions.normalize(["runner.pause"], platforms=["alpha-123456"]), ["runner.pause"])
        self.assertEqual(permissions.normalize(["policy.channel"], platforms="*"), ["policy.channel"])

    def test_presets(self):
        p = permissions.PRESETS
        self.assertEqual(set(p), {"viewer", "operator", "editor"})
        self.assertEqual(set(permissions.preset("viewer")),
                         {"view.work", "view.live", "chat.view", "sessions.view", "hub.view"})
        self.assertTrue(set(permissions.preset("viewer")) < set(permissions.preset("operator")))
        self.assertTrue(set(permissions.preset("operator")) < set(permissions.preset("editor")))
        ed = set(permissions.preset("editor"))
        for never in ("settings.worker", "settings.safety", "scheduler.start", "runner.autostart",
                      "runner.upgrade", "chat.background", "chat.cloud", "chat.channel", "cloud.new",
                      "cloud.register", "cloud.send", "accounts.manage", "admin.tokens", "admin.rotate"):
            self.assertNotIn(never, ed)
        for e in permissions.catalogue():
            if e["group"] in ("Requests", "Queue"):
                self.assertIn(e["id"], ed)
            if e["group"] == "Machine policy":
                self.assertNotIn(e["id"], ed)
        self.assertIn("hub.full", ed)
        self.assertIn("settings.throughput", ed)
        for name in p:  # every preset is grantable as is
            self.assertEqual(permissions.normalize(permissions.preset(name)), sorted(permissions.preset(name)))
        with self.assertRaises(permissions.GrantError):
            permissions.preset("root")


if __name__ == "__main__":
    unittest.main()
