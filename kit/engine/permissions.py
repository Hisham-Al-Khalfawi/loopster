#!/usr/bin/env python3
"""The permission catalogue for scoped tokens (FEATURES § 13.4, § 13.5).

One entry per permission: id, group, label, allows (one plain sentence), risk (`view sensitive`, `change`,
`runs code`; `admin only` for the two items no token but the admin token holds), scope (`platform`, `machine`,
`host`), admin_only, implies. The `settings.<group>` entries come from the groups of `controls.CATALOGUE`; the
tables below map every /api/action action, request action, controls op, policy key, chat target kind, cloud
action and hub verb to its permission. `test_permissions.py` checks them against the tables of `controls.py`,
`server.py`, `hub.py` and `chat.py`, so a new key, action or verb without a permission fails a test.

API: catalogue(); by_id(); settings_perm(key); for_action(a); for_control(op, key); for_draft_submit(target,
request); hub_own_perm(verb, key, target, request, op); normalize(perms, platforms) -> sorted ids with implied
ones added, or GrantError; preset(name).
"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))  # kit folder: controls.py

VIEW, CHANGE, RUNS, ADMIN = "view sensitive", "change", "runs code", "admin only"
PLATFORM, MACHINE, HOST = "platform", "machine", "host"


class GrantError(ValueError):
    """A permission list that cannot be granted (unknown id, admin-only id, machine-wide with a platform list)."""


# Settings, one per controls group: (allows, risk). A controls group missing here fails test_permissions.
SETTINGS_INFO = {
    "Time": ("change the Time settings", CHANGE),
    "Runner": ("change the Runner settings", CHANGE),
    "Models": ("change the Models settings (rungs pick only adapters the machine owner set up)", CHANGE),
    "Retries": ("change the Retries settings", CHANGE),
    "Budget": ("change the Budget settings", CHANGE),
    "Worker": ("change the Worker settings (MCP servers, hooks, plugins, memory in workers)", RUNS),
    "Safety": ("change the Safety settings (sandbox, runner verification, plan review)", RUNS),
    "Throughput": ("change the Throughput settings", CHANGE),
    "Notifications": ("change the Notifications settings", CHANGE),
    "Warnings": ("change the Warnings settings (thresholds of the Warnings list)", CHANGE),  # OWNER-UX § 6k.2
}

# (id, group, allows, risk, scope); the settings.<group> rows are inserted where "@settings" stands.
_TABLE = (
    ("runner.pause", "Runner", "pause the runner (now, for hours, until a time, indefinitely)", CHANGE, PLATFORM),
    ("runner.release", "Runner", "release a pause or an owner hold", CHANGE, PLATFORM),
    ("runner.resume", "Runner", "resume or start the runner now", CHANGE, PLATFORM),
    ("runner.stop", "Runner", "stop the runner", CHANGE, PLATFORM),
    ("runner.stop-after-program", "Runner", "stop after the current program, and cancel that", CHANGE, PLATFORM),
    ("runner.kill", "Runner", "kill the running step (confirm = its id)", CHANGE, PLATFORM),
    ("runner.autostart", "Runner", "turn start at boot on or off", CHANGE, PLATFORM),
    ("runner.upgrade", "Runner", "schedule a kit upgrade of the project's Loopster", CHANGE, PLATFORM),
    ("schedule.add", "Schedule", "add a scheduled control (every kind)", CHANGE, PLATFORM),
    ("schedule.cancel", "Schedule", "cancel a scheduled control", CHANGE, PLATFORM),
    ("scheduler.start", "Schedule", "start the machine scheduler", CHANGE, MACHINE),
    ("request.note", "Requests", "add a note to a step (it wins over the step's wording)", RUNS, PLATFORM),
    ("request.append-step", "Requests", "append a step to the running program", RUNS, PLATFORM),
    ("request.defer", "Requests", "defer a step", CHANGE, PLATFORM),
    ("request.undefer", "Requests", "bring a deferred step back", CHANGE, PLATFORM),
    ("request.undo-step", "Requests", "undo a finished step (revert its commit, untick it)", CHANGE, PLATFORM),
    ("request.cancel", "Requests", "cancel a pending request", CHANGE, PLATFORM),
    ("request.retry-now", "Requests", "re-check a blocked step now, or end the current wait's back-off", CHANGE,
     PLATFORM),
    ("request.resolve", "Requests", "mark a blocked step resolved: it runs next without a check", CHANGE, PLATFORM),
    ("request.skip", "Requests", "set a step aside now (block it, park its work, skip ahead)", CHANGE, PLATFORM),
    ("request.gate-answer", "Requests", "answer the questions of a stage gate (they become notes under the steps "
     "they affect)", CHANGE, PLATFORM),
    ("queue.reorder", "Queue", "reorder queued programs", CHANGE, PLATFORM),
    ("queue.hold", "Queue", "hold a queued program", CHANGE, PLATFORM),
    ("queue.release", "Queue", "release a held program", CHANGE, PLATFORM),
    ("queue.remove", "Queue", "remove a queued program", CHANGE, PLATFORM),
    ("queue.restore", "Queue", "restore a removed program", CHANGE, PLATFORM),
    ("queue.program", "Queue", "queue a new program", RUNS, PLATFORM),
    ("queue.edit", "Queue", "replace the steps of a queued program (from the program editor)", RUNS, PLATFORM),
    "@settings",
    ("settings.reset", "Settings", "reset every setting, or undo the last change", RUNS, PLATFORM),
    ("settings.presets", "Settings", "apply, save or delete a preset", RUNS, PLATFORM),
    ("settings.overrides", "Settings", "set or clear a per-program rung or tests-level override", CHANGE, PLATFORM),
    ("settings.save-defaults", "Settings", "save the current settings as the project's defaults", CHANGE, PLATFORM),
    ("policy.max-active-workers", "Machine policy", "change max_active_workers", CHANGE, MACHINE),
    ("policy.priority", "Machine policy", "change priority", CHANGE, MACHINE),
    ("policy.plan-guard", "Machine policy", "change plan_guard", CHANGE, MACHINE),
    ("policy.remote-control", "Machine policy", "change remote_control (lets hubs act on this machine)", RUNS,
     MACHINE),
    ("policy.warn-usage-pct", "Machine policy", "change warn_usage_pct (the plan-usage % at which the logo turns "
     "amber and the Warnings section warns)", CHANGE, MACHINE),
    ("policy.warn-health", "Machine policy", "change the machine-load warning levels", CHANGE, MACHINE),
    ("policy.capacity", "Machine policy", "change how much memory stays free and when the processors count as full",
     CHANGE, MACHINE),
    ("policy.channel", "Machine policy", "turn the preview chat channel into terminal sessions on or off", RUNS,
     MACHINE),
    ("notify.test", "Notifications", "send a test notification", CHANGE, PLATFORM),
    ("editor.drafts", "Program editor", "save and delete drafts", CHANGE, PLATFORM),
    ("chat.view", "Chat", "read a project's chat targets and log", VIEW, PLATFORM),
    ("chat.note", "Chat", "send a chat note to a Loopster step", RUNS, PLATFORM),
    ("chat.background", "Chat", "send a message to a background session", RUNS, PLATFORM),
    ("chat.cloud", "Chat", "send a chat message to a cloud session of the project", RUNS, PLATFORM),
    ("chat.channel", "Chat", "list terminal sessions on the preview channel and send to them", RUNS, PLATFORM),
    ("sessions.view", "Sessions", "see accounts, Claude Code sessions, their live events and cloud sessions", VIEW,
     MACHINE),
    ("cloud.new", "Sessions", "create a cloud session with a task", RUNS, MACHINE),
    ("cloud.register", "Sessions", "register or forget a cloud session", CHANGE, MACHINE),
    ("cloud.send", "Sessions", "send a message to a cloud session", RUNS, MACHINE),
    ("accounts.manage", "Sessions", "add or remove an account (reserved for a later web route)", CHANGE, MACHINE),
    ("hub.view", "Hub", "through the hub: read a host's controls and schedule, and its accounts and sessions "
     "(with sessions.view)", VIEW, HOST),
    ("hub.actions", "Hub", "through the hub: the runner and schedule buttons (level actions)", CHANGE, HOST),
    ("hub.full", "Hub", "through the hub: every verb of level full", RUNS, HOST),
    ("hub.machines", "Hub", "see machines found from your SSH sessions, create the hub keys, hide or remove machines",
     CHANGE, MACHINE),
    ("hub.levels", "Hub", "set how much this hub may do on a found machine", RUNS, HOST),
    ("view.work", "Views", "the Work view: live feed, attempt replays and diffs", VIEW, PLATFORM),
    ("view.live", "Views", "the Live screen stream", VIEW, PLATFORM),
    ("view.monitor", "Views", "turn the dashboard's monitoring of a project on or off; its Loopster keeps running",
     CHANGE, PLATFORM),
    ("queue.seen", "Views", "mark the owner queue as read (the Warnings list)", CHANGE, PLATFORM),
    ("admin.tokens", "Admin only", "create, list, show and revoke tokens", ADMIN, MACHINE),
    ("admin.rotate", "Admin only", "rotate the admin token", ADMIN, MACHINE),
)
IMPLIES = {"hub.full": ["hub.actions"], "hub.actions": ["hub.view"]}

# POST /api/action {action} (web_server.FULL_ACTIONS)
ACTION_PERM = {
    "pause": "runner.pause", "release": "runner.release", "resume": "runner.resume", "stop": "runner.stop",
    "stop-after-program": "runner.stop-after-program", "kill": "runner.kill", "autostart": "runner.autostart",
    "upgrade": "runner.upgrade", "note": "request.note", "append-step": "request.append-step",
    "defer": "request.defer", "undefer": "request.undefer", "undo-step": "request.undo-step",
    "request-cancel": "request.cancel", "queue-reorder": "queue.reorder", "queue-hold": "queue.hold",
    "queue-release": "queue.release", "queue-remove": "queue.remove", "queue-restore": "queue.restore",
    "queue-program": "queue.program", "save-defaults": "settings.save-defaults", "notify-test": "notify.test",
    "schedule-add": "schedule.add", "schedule-cancel": "schedule.cancel", "scheduler-start": "scheduler.start",
    "retry-now": "request.retry-now", "resolve": "request.resolve", "skip": "request.skip",
    "gate-answer": "request.gate-answer",
}
# controls.REQUEST_ACTIONS (request files, whichever route writes them)
REQUEST_PERM = {a: p for a, p in ACTION_PERM.items() if a in (
    "note", "append-step", "defer", "undefer", "undo-step", "queue-reorder", "queue-hold", "queue-release",
    "queue-remove", "queue-restore", "queue-program", "save-defaults")}
REQUEST_PERM["queue-edit"] = "queue.edit"
REQUEST_PERM.update({a: ACTION_PERM[a] for a in ("retry-now", "resolve", "skip", "gate-answer")})
# POST /api/control {op}: set and unset go by the key's controls group (settings_perm)
CONTROL_OP_PERM = {"reset": "settings.reset", "undo": "settings.reset", "preset": "settings.presets",
                   "override": "settings.overrides",
                   # FEATURES § 21.3 (S024): the tier map goes with LOOPSTER_VENDOR_POLICY (group Throughput)
                   "tiers": "settings.throughput"}
# POST /api/policy {set: {key: …}}: each key needs its own permission
POLICY_PERM = {"max_active_workers": "policy.max-active-workers", "priority": "policy.priority",
               "plan_guard": "policy.plan-guard", "remote_control": "policy.remote-control",
               "channel": "policy.channel", "warn_usage_pct": "policy.warn-usage-pct",
               **{k: "policy.warn-health" for k in ("warn_load_per_cpu", "warn_cpu_pressure_pct", "warn_cpu_busy_pct",
                                                    "warn_free_memory_pct", "warn_free_disk_gb")},
               "keep_free_memory_gb": "policy.capacity", "start_max_load_per_cpu": "policy.capacity"}
# POST /api/chat {target}: by target kind (chat.KINDS)
CHAT_PERM = {"note": "chat.note", "bg": "chat.background", "cloud": "chat.cloud", "channel": "chat.channel"}
# POST /api/cloud {action}
CLOUD_PERM = {"new": "cloud.new", "add": "cloud.register", "remove": "cloud.register", "send": "cloud.send"}
# the hub permission of each remote verb (hub.ACTION_VERBS + hub.FULL_VERBS)
_HUB_VIEW = ("controls-show", "schedule-show")
_HUB_ACTIONS = ("pause", "release", "resume", "stop", "stop-after-program", "kill", "schedule-add",
                "schedule-cancel", "retry-now")
_HUB_FULL = ("control", "save-defaults", "note", "append-step", "defer", "undefer", "undo-step", "request-cancel",
             "queue-reorder", "queue-hold", "queue-release", "queue-remove", "queue-restore", "queue-program",
             "draft-save", "draft-delete", "draft-submit", "draft-check", "drafts", "draft-get", "draft-base",
             "templates", "template", "undo-plan", "whatif", "upgrade", "autostart", "notify-test",
             "resolve", "skip", "gate-answer", "scheduler-start", "chat-send", "cloud", "policy-set")
# machine policy keys a hub can never set: the machine owner's own veto (HUB-REMOTE § 3.2)
HUB_POLICY_NEVER = frozenset({"remote_control", "channel"})
HUB_VERB_PERM = dict([(v, "hub.view") for v in _HUB_VIEW] + [(v, "hub.actions") for v in _HUB_ACTIONS]
                     + [(v, "hub.full") for v in _HUB_FULL])
_HUB_READ = frozenset(_HUB_VIEW + ("drafts", "draft-get", "draft-base", "templates", "template", "undo-plan",
                                   "whatif", "draft-check"))

PRESETS_BASE = {
    "viewer": ("view.work", "view.live", "chat.view", "sessions.view", "hub.view"),
    "operator": ("runner.pause", "runner.release", "runner.resume", "runner.stop", "runner.stop-after-program",
                 "runner.kill", "schedule.add", "schedule.cancel", "notify.test", "hub.actions", "request.retry-now", "view.monitor",
                 "queue.seen"),
}
_EDITOR_NOT = ("settings.worker", "settings.safety")

_CACHE = {}


def _group_slug(group):
    return re.sub(r"[^a-z0-9]+", "-", group.lower()).strip("-")


def settings_perm_for_group(group):
    return "settings." + _group_slug(group)


def _controls_groups():
    import controls  # noqa: E402  (kit folder)
    groups = []
    for spec in controls.CATALOGUE.values():
        if spec["group"] not in groups:
            groups.append(spec["group"])
    return groups, {k: v["group"] for k, v in controls.CATALOGUE.items()}


def _label(allows):
    text = allows.split(" (")[0]
    return text[:1].upper() + text[1:]


def _entry(pid, group, allows, risk, scope):
    return {"id": pid, "group": group, "label": _label(allows), "allows": allows, "risk": risk, "scope": scope,
            "admin_only": risk == ADMIN, "implies": list(IMPLIES.get(pid, ()))}


def catalogue():
    """Every permission, in catalogue order (copies)."""
    if "cat" not in _CACHE:
        groups, key_group = _controls_groups()
        known = list(SETTINGS_INFO) + [g for g in groups if g not in SETTINGS_INFO]
        out = []
        for row in _TABLE:
            if row == "@settings":
                for g in known:
                    if g not in groups and g in SETTINGS_INFO:
                        continue  # a group the controls catalogue no longer has
                    allows, risk = SETTINGS_INFO.get(g, ("change the %s settings" % g, RUNS))
                    out.append(_entry(settings_perm_for_group(g), "Settings", allows, risk, PLATFORM))
            else:
                out.append(_entry(*row))
        _CACHE["cat"] = out
        _CACHE["key_group"] = key_group
    return [dict(e, implies=list(e["implies"])) for e in _CACHE["cat"]]


def by_id():
    return {e["id"]: e for e in catalogue()}


def ids():
    catalogue()
    return [e["id"] for e in _CACHE["cat"]]


def settings_perm(key):
    """The settings.<group> permission of a controls key, or None for an unknown key."""
    catalogue()
    g = _CACHE["key_group"].get(key)
    return settings_perm_for_group(g) if g else None


def for_action(action):
    return ACTION_PERM.get(action)


def for_control(op, key=None):
    """POST /api/control: set and unset by the key's group; None for an unknown op or key."""
    if op in ("set", "unset"):
        return settings_perm(key) if isinstance(key, str) else None
    return CONTROL_OP_PERM.get(op)


def for_draft_submit(target, request=None):
    """POST /api/draft/submit: queue -> queue.program, queued:<file> -> queue.edit, running -> the request made."""
    if target == "queue":
        return "queue.program"
    if isinstance(target, str) and target.startswith("queued:"):
        return "queue.edit"
    if target == "running":
        return {"note": "request.note", "append-step": "request.append-step"}.get(request)
    return None


def hub_own_perm(verb, key=None, target=None, request=None, op="set", action=None):
    """The permission a remote verb's local route needs (FEATURES § 13.7); None for read verbs and unknown verbs.
    `control` goes by OP, the op the remote's /api/control runs (set and unset by KEY's group); `chat-send` by
    TARGET's kind, `cloud` by ACTION, `policy-set` by one policy KEY (never remote_control or channel)."""
    if verb not in HUB_VERB_PERM or verb in _HUB_READ:
        return None
    if verb == "control":
        return for_control(op, key) if isinstance(op, str) else None
    if verb == "chat-send":
        return CHAT_PERM.get(target.split(":", 1)[0]) if isinstance(target, str) else None
    if verb == "cloud":
        return CLOUD_PERM.get(action) if isinstance(action, str) else None
    if verb == "policy-set":
        return POLICY_PERM.get(key) if isinstance(key, str) and key not in HUB_POLICY_NEVER else None
    if verb in ("draft-save", "draft-delete"):
        return "editor.drafts"
    if verb == "draft-submit":
        return for_draft_submit(target, request)
    return ACTION_PERM.get(verb)


def normalize(perms, platforms="*"):
    """Sorted permission ids with implied ones added; GrantError for an empty list, an unknown or admin-only id,
    or a machine-wide permission on a token limited to listed platforms."""
    if not isinstance(perms, (list, tuple)) or not perms:
        raise GrantError("pick at least one permission")
    cat = by_id()
    out = set()
    for p in perms:
        if not isinstance(p, str) or p not in cat:
            raise GrantError("unknown permission %s" % str(p)[:40])
        if cat[p]["admin_only"]:
            raise GrantError("%s is admin only and cannot be granted" % p)
        out.add(p)
    todo = list(out)
    while todo:
        for i in IMPLIES.get(todo.pop(), ()):
            if i not in out:
                out.add(i)
                todo.append(i)
    if platforms != "*":
        machine = sorted(p for p in out if cat[p]["scope"] == MACHINE)
        if machine:
            raise GrantError("machine-wide permission %s needs platform scope all" % machine[0])
    return sorted(out)


def preset(name):
    """The permission ids of a built-in preset (FEATURES § 13.5); GrantError for an unknown name."""
    if name == "viewer":
        return list(PRESETS_BASE["viewer"])
    if name == "operator":
        return preset("viewer") + list(PRESETS_BASE["operator"])
    if name == "editor":
        extra = [e["id"] for e in catalogue()
                 if (e["group"] == "Settings" and e["id"] not in _EDITOR_NOT) or e["group"] in ("Requests", "Queue")]
        base = preset("operator")
        return base + [x for x in extra if x not in base] + ["editor.drafts", "chat.note", "hub.full"]
    raise GrantError("unknown preset %s (viewer, operator, editor)" % str(name)[:40])


PRESETS = ("viewer", "operator", "editor")
