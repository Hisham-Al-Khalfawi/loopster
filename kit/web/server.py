#!/usr/bin/env python3
"""Loopster web dashboard server (PLAN §§ 4-7, 10).

A read-only HTTP server on 127.0.0.1 (port 8765 or --port) for every project with Loopster on this machine. Fixed
routes only: "/", "/overview", "/overview.js", "/hub" (302 to /overview), "/hub.js", "/charts.js", "/explain.js", "/cardlog.js", "/filters.js", "/nest.js", "/worktime.js", "/stepstate.js", "/panel.js", "/drawer.js", "/alerts.js", "/stale.js", "/editor.js", "/brief.js", "/app.js", "/app.css" (static whitelist), "/api/platforms", "/api/snapshot?p=<id>",
"/api/tree?p=<id>" (ETag / 304), "/api/log?p=<id>&n=<lines>[&since=<epoch s>][&until=<epoch s>][&kind=<types>]", "/api/step?p=<id>&program=<key>&step=<id>",
"/api/series", "/api/series/projects", "/api/timeline" (CHARTS § 5: chart series, ETag / 304),
"/api/undo-plan?p=<id>&step=<id>" (FEATURES § 4.5: the undo dry run),
"/api/problems?p=<id>", "/api/deps?p=<id>[&program=<key>]" (FEATURES § 14.8: the problems model, the dependency graph),
"/api/gates?p=<id>" (OWNER-UX § 6.7: the stage gates of the active program, their questions and answers),
"/api/warnings[?p=<id>]" (OWNER-UX § 6k.2: warnings of every project, the account and the machine),
"/api/brief?p=<id>[&program=<key>]" (FEATURES § 15.5: a program's brief, read only, masked),
"/api/hub/hosts", "/api/hub/platform?h=<host>&p=<id>" (FEATURES § 10: only with --hub; GET only, read over SSH by
engine/hub.py). `--dump summary|platform <id>|…` prints the JSON a hub reads (scope also from SSH_ORIGINAL_COMMAND;
HUB-REMOTE.md § 2.1).
`--remote-action` (FEATURES § 12.7) runs one hub control request read from stdin through the same route code, under
this machine's own `remote_control` cap; `POST /api/hub/action` (hub only, token) sends one to a host.
"/sessions", "/sessions.js", "/api/accounts", "/api/sessions[?all=1&account=<a>]", "/api/sessions/events" (FEATURES
§§ 12.1-12.4: the accounts and sessions view; the dump adds `accounts` and `sessions`). "/api/cloud" and
POST "/api/cloud" (token; FEATURES § 12.5: Claude Code cloud sessions through engine/cloud.py).
"/chat.js", "/api/chat?p=" (token-only read) and POST "/api/chat" (token; FEATURES § 12.8: the chat box through
engine/chat.py).
"/events?p=<id>" (Server-Sent Events: snapshot, log, tree, platforms, controls, chat (no text), ping heartbeat
every 15 s).
Platforms are discovered from tmux runner sessions, autostart crontab lines and a scan of $LOOPSTER_WEB_ROOTS.
A watcher polls each platform's fixed file set every 1 s only while that platform has SSE clients.
GET and HEAD, plus POST on a fixed route list (POST_ROUTES) only; 405 otherwise. A Host header other than
127.0.0.1:<port> or localhost:<port> gets 403.
A platform is chosen by its id only (<basename>-<sha1(root)[:6]>); no request value is ever joined onto a path.

Read-only: writes no platform file (no __pycache__ either), runs git with read commands only and
GIT_OPTIONAL_LOCKS=0, never flocks a platform's lock (runner state from /proc/locks), never imports a
platform's own code (figures come from the kit's status.py / model.py next to this folder).

Write path (CONTROLS § 6): `--start` creates a fresh token (secrets.token_urlsafe(32)) in
$LOOPSTER_WEB_STATE/token (mode 0600) and prints http://127.0.0.1:<port>/#token=<t>; the detached server reads it
from that file (never argv or the environment). Every POST passes, in order: route list (405), Host guard (403),
Origin = http://127.0.0.1:<port> or http://localhost:<port> (403; missing = 403), Content-Type
application/json (415), no Transfer-Encoding (400), Content-Length (411) of at most 16 KB (413), the bad-token
lock-out (429 for 60 s after 5 bad tokens within 60 s), X-Loop-Token (401 when missing, unknown, revoked or
expired: FEATURES § 13.3), then a JSON object (400), then the permission the request needs (ROUTE_PERMS,
`request_needs`; 403 {"error": "needs permission <id>", "permission": <id>}) and the token's scope (403). The
admin token (this file's token) holds every permission; scoped tokens (`lt1.<id>.<secret>`) come from
<kit home>/tokens.json (kit/engine/tokens.py, permissions.py). `--read-only` registers no POST route and creates no token.

On demand: `--start` runs it detached in tmux session `loopster-web`, `--stop` ends it, `--status` reports it
(exit 0 running, 3 stopped), `--token` prints the URL with the token again; without any of these it serves in
the foreground (with its own in-memory token, printed once). Its own pid, log and token live in
$LOOPSTER_WEB_STATE (default <kit home>/web/state/), the only files it writes.
"""
import argparse
import collections
import getpass
import glob
import gzip
import hashlib
import hmac
import json
import os
import queue
import re
import secrets
import shlex
import signal
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit

sys.dont_write_bytecode = True  # never leave __pycache__ in a kit or platform folder
WEB = os.path.dirname(os.path.abspath(__file__))
if WEB not in sys.path:
    sys.path.insert(0, WEB)
import model  # noqa: E402  (puts the kit folder on sys.path)
SCHEDULER_PY = os.path.join(os.path.dirname(WEB), "engine", "scheduler.py")  # tests point it at a stand-in
import config  # noqa: E402  (machine config, GENERALIZE § 2)
import os_compat  # noqa: E402  (Windows seams, WINDOWS § 5)
import status as S  # noqa: E402
import dashboard as D  # noqa: E402
from engine import aliases  # noqa: E402  (the 4.x loop/ folder until it migrates, RENAME.md § 5)  names: old
from engine import capacity  # noqa: E402  (how many steps fit now, CAPACITY.md § 7.3; asked by HealthMonitor only)
from engine import health  # noqa: E402  (the web marker of an unexpected stop, HEALTH.md § 2)

HOST = "127.0.0.1"
DEFAULT_PORT = 8765  # built-in default; the machine's LOOPSTER_WEB_PORT changes it (default_port())


def default_port():
    """LOOPSTER_WEB_PORT (environment > config.env), else 8765; --port still wins."""
    try:
        return int(config.get("LOOPSTER_WEB_PORT", warn=False) or DEFAULT_PORT)
    except ValueError:
        return DEFAULT_PORT
STATIC = {"/": ("index.html", "text/html; charset=utf-8"),
          "/charts.js": ("charts.js", "text/javascript; charset=utf-8"),
          "/explain.js": ("explain.js", "text/javascript; charset=utf-8"),
          "/cardlog.js": ("cardlog.js", "text/javascript; charset=utf-8"),
          "/filters.js": ("filters.js", "text/javascript; charset=utf-8"),
          "/nest.js": ("nest.js", "text/javascript; charset=utf-8"),
          "/worktime.js": ("worktime.js", "text/javascript; charset=utf-8"),
          "/stepstate.js": ("stepstate.js", "text/javascript; charset=utf-8"),
          "/panel.js": ("panel.js", "text/javascript; charset=utf-8"),
          "/warnlist.js": ("warnlist.js", "text/javascript; charset=utf-8"),
          "/live.js": ("live.js", "text/javascript; charset=utf-8"),
          "/remote.js": ("remote.js", "text/javascript; charset=utf-8"),  # the bridge to other machines (HUB-REMOTE § 5.2)
          "/monitor.js": ("monitor.js", "text/javascript; charset=utf-8"),
          "/drawer.js": ("drawer.js", "text/javascript; charset=utf-8"),
          "/alerts.js": ("alerts.js", "text/javascript; charset=utf-8"),
          "/stale.js": ("stale.js", "text/javascript; charset=utf-8"),
          "/editor.js": ("editor.js", "text/javascript; charset=utf-8"),
          "/overview": ("overview.html", "text/html; charset=utf-8"),
          "/overview.js": ("overview.js", "text/javascript; charset=utf-8"),
          "/hub.js": ("hub.js", "text/javascript; charset=utf-8"),
          "/sessions": ("sessions.html", "text/html; charset=utf-8"),
          "/sessions.js": ("sessions.js", "text/javascript; charset=utf-8"),
          "/chat.js": ("chat.js", "text/javascript; charset=utf-8"),
          "/tokens.js": ("tokens.js", "text/javascript; charset=utf-8"),
          "/depmap.js": ("depmap.js", "text/javascript; charset=utf-8"),
          "/brief.js": ("brief.js", "text/javascript; charset=utf-8"),
          "/view.js": ("view.js", "text/javascript; charset=utf-8"),
          "/aliases.js": ("aliases.js", "text/javascript; charset=utf-8"),
          "/tokencheck.js": ("tokencheck.js", "text/javascript; charset=utf-8"),
          "/tips.js": ("tips.js", "text/javascript; charset=utf-8"),
          "/docs.js": ("docs.js", "text/javascript; charset=utf-8"),
          "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/brand.js": ("brand.js", "text/javascript; charset=utf-8"),
          "/health.js": ("health.js", "text/javascript; charset=utf-8"),  # top-bar health chips
          "/app.css": ("app.css", "text/css; charset=utf-8")}


def hub_redirect(query):
    """FEATURES § 19.1: where an old `/hub?<query>` link lands: `/overview`, `host` → `server` and, with a host,
    `p` → `project`; other keys are dropped (the hub page moved into the Overview, 4.8 S009)."""
    q = parse_qs(query or "", keep_blank_values=False)
    host = (q.get("host") or [""])[0]
    keep = [("server", host)] if host else []
    if host and (q.get("p") or [""])[0]:
        keep.append(("project", q["p"][0]))
    return "/overview" + ("?" + urlencode(keep) if keep else "")


# The brand images (OWNER-UX § 6c): logo layers (CSS masks), favicon and touch icon, served from web/brand/.
BRAND_IMAGES = ("lobster-body", "lobster-claws", "lobster", "wordmark",
                "icon-16", "icon-32", "icon-64", "icon-180", "icon-256")
STATIC.update({"/brand/%s.png" % n: ("brand/%s.png" % n, "image/png") for n in BRAND_IMAGES})
# Page files from memory (4.11 S008b1): a busy server shares one interpreter lock, so every open/read of a static
# request waits its turn; the bytes are kept per name, keyed by (mtime_ns, size), so an edited file is read again.
STATIC_CACHE = {}


def static_body(name):
    """The bytes of page file `name` (a STATIC value) from memory, read again when its (mtime_ns, size) changed.
    Raises OSError when the file is gone."""
    path = os.path.join(WEB, name)
    st = os.stat(path)
    key = (st.st_mtime_ns, st.st_size)
    hit = STATIC_CACHE.get(name)
    if hit is not None and hit[0] == key:
        return hit[1]
    with open(path, "rb") as f:
        body = f.read()
    STATIC_CACHE[name] = (key, body)
    return body
# Docs in the dashboard (OWNER-UX § 6g, 4.6 S004): the public docs pages and images setup installs into
# <kit home>/docs/ (LOOPSTER_WEB_DOCS in tests), served read-only without a token from what is installed there only:
# a page is a regular file <name>.md directly in that folder, an image a regular file of images/ (one sub-folder
# level at most) with an image extension; names are checked against these patterns before any path is built.
DOCS_ONLINE = "https://github.com/halkhalfawi-cpu/loopster/blob/main/docs/"
DOCS_PAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}\Z")
DOCS_DIR_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}\Z")
DOCS_IMAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}\.(png|jpg|jpeg|gif|webp)\Z")
DOCS_IMAGE_TYPES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif",
                    "webp": "image/webp"}
DOCS_MAX = 2 << 20  # bytes of one page or image


def docs_dir():
    return os.environ.get("LOOPSTER_WEB_DOCS") or os.path.join(os.path.dirname(WEB), "docs")


def docs_pages():
    """{page name: path} of the installed pages (regular files, no links), README first, then by name."""
    d = docs_dir()
    try:
        names = os.listdir(d)
    except OSError:
        return {}
    out = {}
    for n in sorted(names, key=lambda x: (x != "README.md", x.lower())):
        stem = n[:-3] if n.endswith(".md") else None
        p = os.path.join(d, n)
        if stem and DOCS_PAGE_RE.match(stem) and os.path.isfile(p) and not os.path.islink(p):
            out[stem] = p
    return out


def docs_read(path):
    with open(path, "rb") as f:
        return f.read(DOCS_MAX).decode("utf-8", "replace")


def docs_title(text, page):
    """The first `# ` heading outside code blocks, else the page name."""
    fence = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fence = not fence
        elif not fence and line.startswith("# "):
            return line[2:].strip().replace("`", "") or page
    return page


def docs_image(rest):
    """The path of an installed image for the URL part after /docs/images/, or None."""
    parts = rest.split("/")
    if not 1 <= len(parts) <= 2 or not all(DOCS_DIR_RE.match(x) for x in parts[:-1]):
        return None
    m = DOCS_IMAGE_RE.match(parts[-1])
    if not m:
        return None
    base = os.path.realpath(os.path.join(docs_dir(), "images"))
    p = os.path.join(base, *parts)
    if os.path.islink(p) or not os.path.isfile(p) or not os.path.realpath(p).startswith(base + os.sep):
        return None
    return p, DOCS_IMAGE_TYPES[m.group(1).lower()]


CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
SECURITY_HEADERS = (("Content-Security-Policy", CSP), ("X-Content-Type-Options", "nosniff"),
                    ("Referrer-Policy", "no-referrer"), ("X-Frame-Options", "DENY"))
GZIP_MIN = 8 << 10
POST_MAX = 16 * 1024  # request body limit (CONTROLS § 6.6)
DRAFT_POST_MAX = 256 * 1024  # FEATURES § 9.3: the program editor's routes only
DRAFT_ID_RE = re.compile(r"^d-[0-9a-f]{12}\Z")
DRAFT_TARGET_RE = re.compile(r"^(queue|running|queued:[A-Za-z0-9_][A-Za-z0-9_.-]{0,199})\Z")
SHA256_RE = re.compile(r"^[0-9a-f]{64}\Z")
NOTE_PREFIX_RE = re.compile(r"^-\s+(?:Note from [^:]{1,80}:\s*)?")
EDITOR_CHECK_LOCK = threading.Lock()  # one plan check at a time (bounded CPU for a no-token route)
JSON_CT_RE = re.compile(r"^application/json\s*(;\s*charset=\"?utf-8\"?\s*)?$", re.I)
BAD_TOKEN_LIMIT = 5  # bad tokens within BAD_TOKEN_WINDOW seconds → every POST gets 429 for LOCKOUT seconds
BAD_TOKEN_WINDOW = 60.0
LOCKOUT = 60.0
STEP_RE = re.compile(r"^S[0-9A-Za-z]{1,16}\Z")
STEP_LINE_RE = re.compile(r"^- \[[ x~]\] \*\*([^*\s]+)\*\*")
ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,120}\Z")
KIT_VERSION_RE = re.compile(r"\(kit (\d+(?:\.\d+)*)\)")
# Chart series routes (CHARTS § 5): strict arguments, answers cached per (tree version, args)
SERIES_LEVELS = ("phase", "topic", "step")
SERIES_UNITS = ("steps", "time", "count")
SERIES_KEY_RE = re.compile(r"^(all|build|(a|q|active):[A-Za-z0-9._-]{1,200})\Z")
EPOCH_RE = re.compile(r"^[0-9]{1,12}\Z")
POINTS_RE = re.compile(r"^[0-9]{1,9}\Z")
POINTS_DEFAULT, POINTS_MIN, POINTS_MAX = 1000, 50, 4000
RANGE_AHEAD = 400 * 86400  # `to` at most now + 400 days
SERIES_LRU = 64  # answers kept per platform (dropped when the tree version changes)
SERIES_TTL = 60  # an answer whose projection moves with "now" is reused for at most this many seconds
LOG_EVENTS_MAX = 200000  # typed loopster.log events kept per platform for the wait bands
# Controls (CONTROLS §§ 6.8, 8, 9): argument shapes checked before any child runs; the platform's own
# loopster/controls.py is the authority on value rules.
CONTROLS_MIN = (3, 7, 0)
OLD_ACTIONS = ("stop", "resume", "autostart")
REQUEST_ACTIONS = ("note", "append-step", "defer", "undefer", "queue-reorder", "queue-hold", "queue-release",
                   "queue-remove", "queue-restore", "queue-program", "save-defaults", "undo-step")
PROBLEM_ACTIONS = ("retry-now", "resolve", "skip")  # FEATURES § 14.8: request actions on blocked steps (kit 4.2)
REQUEST_ACTIONS += PROBLEM_ACTIONS + ("gate-answer",)  # OWNER-UX § 6.7: stage gate answers (kit 4.7)
PROBLEMS_UNSUPPORTED = "kit older than 4.2"
GATES_UNSUPPORTED = "kit older than 4.7"
GATE_QID_RE = re.compile(r"^Q[0-9]{1,2}\Z")
SCHEDULE_ACTIONS = ("schedule-add", "schedule-cancel", "scheduler-start")
FULL_ACTIONS = OLD_ACTIONS + ("stop-after-program", "pause", "release", "kill", "upgrade") + REQUEST_ACTIONS + (
    "request-cancel", "notify-test") + SCHEDULE_ACTIONS
# Scheduled controls (FEATURES § 12.6, S035): shapes only; the platform's engine/scheduled.py checks the rest.
SCHED_KINDS = {"pause-at": "time", "resume-at": "time", "start-at": "time", "pause-after-step": "step",
               "stop-after-step": "step", "resume-after": "watch",
               "retry-now": "time", "resolve": "time", "skip": "time"}   # S023b: + step, reason (FEATURES § 14.7)
SCHED_TIME_RE = re.compile(r"^([0-9]{9,11}|\+[0-9]{1,5}[mh]|[0-2]?[0-9]:[0-5][0-9]|[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.+Z-]{4,30})\Z")
SCHED_RULE_RE = re.compile(r"^r[0-9a-f]{8}\Z")
SCHED_PLAT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}\Z")
SCHED_TIMEOUT = 20
# Notifications (FEATURES § 7.7): "Send test" runs the platform's engine/notify.py, one at a time, 20 s at most.
NOTIFY_CHANNELS = ("ntfy", "telegram", "email", "desktop", "webhook")
NOTIFY_TEST_TIMEOUT = 20
NOTIFY_TEST_LOCK = threading.Lock()
CTL_STEP_RE = re.compile(r"^S[0-9a-z]{1,16}\Z")
TOPIC_RE = re.compile(r"^[^\x00-\x1f\x7f]{1,120}\Z")  # /api/deps topic: 1-120 printable characters
DEPS_LIMIT, DEPS_LIMIT_MAX = 2000, 5000  # /api/deps scope=project: step rows in full (FEATURES § 14.9a E)


def topic_of(section):
    """A `## ` section's short name: the text before " — " in its heading, else the heading cut to 16 characters
    (as depmap.js sectionShort)."""
    n = (section or "").strip()
    if not n:
        return "steps"
    m = re.match(r"^(\S+)\s+[—–-]\s+", n)
    return m.group(1) if m else (n if len(n) <= 16 else n[:15] + "…")


def shown_edges(g, shown):
    """Edges over the shown set (FEATURES § 14.9a E): A -> B when A is in depends_on(B) and no other shown step C
    lies between them; the transitive reduction of the closure limited to `shown` (file order kept)."""
    keep = set(shown)
    up = {b: [a for a in g.depends_on(b) if a in keep] for b in shown}
    sets = {b: set(v) for b, v in up.items()}
    edges = []
    for b in shown:
        # the graph has no cycle (engine/deps.py), so a is never in sets[a]: a lies behind another shown step of
        # up[b] exactly when it is in the union of their sets (one C-level union per row, not a pair loop: 4.4 S014)
        via = set().union(*(sets[c] for c in up[b]))
        edges.extend([a, b] for a in up[b] if a not in via)
    return edges
CTL_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}\Z")
CTL_PHASE_RE = re.compile(r"^T[0-9]{1,3}[a-z]?\Z")
CTL_PRESET_RE = re.compile(r"^[A-Za-z0-9 _-]{1,40}\Z")
CTL_ENTRY_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,199}\Z")
CTL_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,63}\Z")
CTL_RUNG_RE = re.compile(r"^[a-z]+-(low|medium|high|xhigh)\Z")
TESTS_LEVELS = ("full", "smart", "changed", "fast", "off")   # engine/testlevel.LEVELS (OWNER-UX § 6n.1)
CTL_REQ_ID_RE = re.compile(r"^[0-9]{8}T[0-9]{6}\.[0-9]{6}-[0-9a-f]{6}\Z")
CTL_UNTIL_RE = re.compile(r"^[0-9][0-9T:.+Z-]{0,39}\Z")
CTL_HOURS_RE = re.compile(r"^[0-9]{1,3}(\.[0-9]{1,2})?\Z")
CTL_VALUE_MAX = 400
CTL_TEXT_MAX = 4000
CTL_PROGRAM_MAX = 15 * 1024
CHILD_TIMEOUT = 30
SHOW_TIMEOUT = 10
# Children the server runs for controls at once, server-wide (S021, CONTROLS-SECURITY F1): GET /api/controls and
# POST /api/whatif need no token, so without a cap a flood (also a cross-site page's no-cors GETs) forks freely.
CHILD_SLOTS = 4
CHILD_WAIT = 5.0  # seconds to wait for a free slot, then 503
_CHILDREN = threading.BoundedSemaphore(CHILD_SLOTS)
OUTPUT_MAX = 4096
DISCOVER_EVERY = 10
REDISCOVER_LIVE = 60  # discovery while SSE clients are connected
TICK = 1.0  # watcher poll interval
SLOT_FRESH = 120  # a slots/waiting/<id> heartbeat older than this is stale (CONTROLS § 5)
DEBOUNCE_QUIET, DEBOUNCE_CAP = 0.3, 2.0
HEARTBEAT = 15.0
CLIENT_QUEUE = 256  # a client this far behind is dropped
TMUX_RE = re.compile(r"^loop(?:ster)?-.+-[0-9a-f]{6}$")  # names: old (4.x sessions are loop-<name>-<hash>)
CRON_RE = re.compile(r"#\s*(?:loopster|loop-kit) ([0-9a-f]{6}) (/.*?)\s*$")  # 4.x tag read until 5.0  names: old

# collect() keys that change while a step runs (PLAN § 5); every other key goes in the tree's "status".
SNAPSHOT_KEYS = (
    "generated", "program", "archived", "runner_active", "wait", "waiting_until", "controls", "stop_flag", "autostart",
    "interrupted", "deferred_count", "deferred_ids", "owner_queue_lines", "steps_total", "steps_done",
    "progress_steps", "progress_time", "pace", "pace_text", "token_ratio", "tokens_text", "current", "running", "remaining",
    "remaining_steps", "remaining_expected_secs", "remaining_projected_secs", "remaining_expected_tokens",
    "remaining_projected_tokens", "eta_busy", "eta_wall", "wait_ratio", "next_steps", "build",
    # FEATURES § 23.6 (4.10): the project's provider badge facts
    "multi_provider", "provider_badges", "show_provider_badges", "provider_names")
# compact step rows of /api/tree (PLAN § 3): one list per step, field names sent once
STEP_FIELDS = ("id", "state", "rung", "est_secs", "est_tokens", "secs", "tokens", "cost", "attempts",
               "final_rung", "ended", "name", "started", "finished",
               "parent",   # OWNER-UX § 6h: the step's parent id (display nesting, engine/nesting.py), else null
               "run_started", "spans",   # OWNER-UX § 6i: the running attempt's start; [start, end] per attempt
               "tests", "tests_from", "tests_default",   # OWNER-UX § 6n.1: effective tests level, source, default
               "provider", "providers",   # FEATURES § 23.6 (4.10): finishing attempt's provider, one entry per attempt
               "maker",   # 4.11 S026: an OpenRouter step's model maker ("OpenRouter · Anthropic"), else null
               # reading and working time (FEATURES § 17.5): the step sums, then what the cells' tooltips and the
               # topic sums need (§ 17.4); a step's rw_source is transcript | partial | none
               "read_secs", "work_secs", "read_tokens", "work_tokens", "rw_source",
               "read_turns", "work_turns", "orient_secs", "orient_tokens", "rw_n", "rw_attempts", "rw_timed", "rw_pending")
# step field -> its key in the step's § 17.4 level (rw_n = the level's attempts: every metrics record of the step)
RW_STEP_FIELDS = dict((f, "attempts" if f == "rw_n" else f) for f in STEP_FIELDS[STEP_FIELDS.index("read_secs"):])
NAME_MAX = 160

# lib.sh status_facts with the lock probe replaced by the value the server already knows: never flock (PLAN § 6)
# 4.11 S004: the longest a shared snapshot is handed out again while the project's state keys stay the same (the
# figures relative to now, the lib.sh facts' own 60 s and files outside the keys catch up within it)
SNAPSHOT_TTL = 30
FACTS_SH = '. "$1/lib.sh"; loop_runner_active() { return "$2"; }; status_facts'


class BadRequest(Exception):
    pass


class Conflict(Exception):
    """409: the version gate or a state conflict (CONTROLS § 9)."""


class MonitoringOff(Conflict):
    """409 {"error": "monitoring off", "monitored": false} (OWNER-UX § 6c.2 D): the project's monitoring is off, so
    nothing of its loop is read; decided before any file under the repository is opened."""

    def __init__(self):
        super().__init__("monitoring off")


class Forbidden(Exception):
    """403 for a valid token that lacks the permission or the scope (FEATURES § 13.3 steps 4-5)."""

    def __init__(self, msg, perm):
        super().__init__(msg)
        self.perm = perm


class ChildFailed(Exception):
    """500 (a child that failed) or 504 (past its timeout); also a refusal with its own code and FIELD."""

    def __init__(self, code, msg, field=None):
        super().__init__(msg)
        self.code = code
        self.field = field


class NotFound(Exception):
    pass


def platform_id(root):
    """<basename>-<first 6 hex of sha1(root)>: lib.sh path_hash, so it equals the runner's tmux suffix."""
    return "%s-%s" % (os.path.basename(root.rstrip("/")) or "root", hashlib.sha1(root.encode()).hexdigest()[:6])


def _stat_key(path):
    try:
        st = os.stat(path)
        return "%d:%d" % (st.st_mtime_ns, st.st_size)
    except OSError:
        return "-"


def _proc_lock_keys():
    """{(major, minor, inode)} of every file lock the kernel lists (Linux), else None."""
    try:
        with open("/proc/locks", encoding="ascii", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    keys = set()
    for line in lines:
        parts = line.split()
        if len(parts) < 6 or parts[1] == "->":  # "->" lines are waiters, not holders
            continue
        dev = parts[5].split(":")
        if len(dev) != 3:
            continue
        try:
            keys.add((int(dev[0], 16), int(dev[1], 16), int(dev[2])))
        except ValueError:
            continue
    return keys


def _pid_runs(pid_file):
    try:
        with open(pid_file, encoding="ascii") as f:
            pid = int(f.read().strip())
    except (OSError, ValueError):
        return False
    return os_compat.pid_alive(pid)


def _runner_pid_runs(pid_file):
    """Windows runner: loopster/.state/runner.pid (`pid=`, `created=` FILETIME ticks, written by runner.ps1)
    names a live process with that creation time (read-only; the lock is never probed)."""
    vals = {}
    try:
        with open(pid_file, encoding="utf-8", errors="replace") as f:
            for line in f:
                k, _, v = line.strip().partition("=")
                vals[k] = v
    except OSError:
        return False
    try:
        pid = int(vals.get("pid", ""))
        created = int(vals["created"]) if vals.get("created") else None
    except ValueError:
        return False
    return os_compat.pid_alive(pid, created=created)


def is_platform(root):
    """A repository root with Loopster installed: loopster/runner.sh, or on Windows also loopster/runner.ps1; until it
    migrates, a 4.x loop/ folder too (RENAME.md § 5, `aliases.platform_folder`)."""  # names: old
    return aliases.platform_folder(root, ps1=os_compat.IS_WINDOWS) is not None


def _run(cmd):
    """stdout of a read-only command (tmux list-sessions, crontab -l), "" when it fails or is missing."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=5,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout if r.returncode == 0 else ""


def tmux_roots(text):
    """Roots of runner tmux sessions `loopster-<name>-<path hash>` (4.x: `loop-…`; names: old) (`session_name<TAB>session_path` lines)."""
    out = []
    for line in text.splitlines():
        name, _, path = line.partition("\t")
        if TMUX_RE.match(name) and path.startswith("/"):
            out.append(path)
    return out


WIN_PATH_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|[\\/])")
TASKS_PS = ("Get-ScheduledTask -TaskPath '\\loopster\\', '\\loop-kit\\' -ErrorAction SilentlyContinue"  # names: old
            " | ForEach-Object { $_.Description }")


def task_roots(text):
    """Roots named by the descriptions of the `\\loopster\\` (and 4.x) scheduled tasks (Windows autostart), one per line."""
    return [line.strip() for line in text.splitlines() if WIN_PATH_RE.match(line.strip())]


def cron_roots(text):
    """Roots of autostart crontab lines ending `# loopster <hash> <root>` (or the 4.x tag); the hash must be the root's."""
    out = []
    for line in text.splitlines():
        m = CRON_RE.search(line)
        if m and hashlib.sha1(m.group(2).encode()).hexdigest()[:6] == m.group(1):
            out.append(m.group(2))
    return out


class LogTailSafe(model.LogTail):
    """LogTail that skips a line the parser rejects (e.g. an impossible timestamp) instead of losing the batch."""

    def _events(self, lines):
        out = []
        for line in lines:
            try:
                out += model.LogTail._events(self, [line])
            except (ValueError, OverflowError):
                continue
        return out


def kit_gate(loop):
    """(installed kit version or None, full controls?) (CONTROLS § 1.7): loopster/KIT_VERSION first, else the 3.6
    regex on status.py (3.0 for every kit before 3.7); full only from 3.7.0 with loopster/controls.py present."""
    ver = None
    try:
        with open(os.path.join(loop, "KIT_VERSION"), encoding="utf-8", errors="replace") as f:
            ver = f.read(40).strip() or None
    except OSError:
        pass
    if ver is None or not re.match(r"^[0-9]{1,4}(\.[0-9]{1,4}){0,3}$", ver):
        ver = None
        try:
            with open(os.path.join(loop, "status.py"), encoding="utf-8", errors="replace") as f:
                m = KIT_VERSION_RE.search(f.read(400))
            ver = m.group(1) if m else None
        except OSError:
            pass
    try:
        full = ver is not None and tuple(int(x) for x in ver.split(".")) >= CONTROLS_MIN
    except ValueError:
        full = False
    return ver, full and os.path.isfile(os.path.join(loop, "controls.py"))


def tests_capable(loop):
    """OWNER-UX § 6n.1 (4.7 S008c): does this platform's controls.py know tests overrides (`override … --tests`,
    a bare `--rung` on clear)? Feature test on its engine (a kit version gate would refuse an unreleased kit)."""
    try:
        with open(os.path.join(loop, "engine", "testlevel.py"), encoding="utf-8", errors="replace") as f:
            return "def load_overrides" in f.read()
    except OSError:
        return False


CTL_TIER_RE = re.compile(r"^t[1-6]$")
CTL_CANDIDATE_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}:[A-Za-z0-9][A-Za-z0-9._:/-]{0,95}$|^[a-z][a-z0-9.-]{0,63}$")


def tiers_args(data):
    """controls.py argv of POST /api/control {op: "tiers"} (FEATURES § 21.3, S024): verb set with `tier` and
    `candidates` (1–6 `<agent>:<model>[-<effort>]`), verb reset with an optional `tier`. The shape is checked
    here; controls.py validates the candidates against the platform's agents and ladder."""
    verb = data.get("verb")
    if verb not in ("set", "reset"):
        raise field_error("bad verb", "verb")
    tier = data.get("tier")
    if verb == "reset" and tier is None:
        return ["tiers", "reset"]
    tier = ctl_match(tier, CTL_TIER_RE, "tier")
    if verb == "reset":
        return ["tiers", "reset", "--", tier]
    cands = data.get("candidates")
    if not isinstance(cands, list) or not 1 <= len(cands) <= 6:
        raise field_error("give 1 to 6 candidates", "candidates")
    return ["tiers", "set", "--", tier] + [ctl_match(c, CTL_CANDIDATE_RE, "candidates") for c in cands]


def override_args(data, tests_ok):
    """controls.py argv of POST /api/control {op: override} (CONTROLS § 7.3, OWNER-UX § 6n.1): verb set with
    `rung` and/or `tests`; verb clear with `kind` rung (the default, as before 4.7) or tests, for one `target`
    or `all`. A tests target may be the program slug itself (the whole phase). TESTS_OK: tests_capable."""
    verb, kind = data.get("verb"), data.get("kind")
    if verb not in ("set", "clear"):
        raise field_error("bad verb", "verb")
    if kind not in (None, "rung", "tests"):
        raise field_error("bad kind", "kind")
    tests = data.get("tests") if verb == "set" else None
    if (kind == "tests" or tests is not None) and not tests_ok:
        raise Conflict("this platform's kit has no tests overrides (needs kit 4.7)")
    # a bare --rung / --tests on clear: that kind only (a 4.7 controls.py clears both without one)
    flag = ["--" + (kind or "rung")] if verb == "clear" and tests_ok else []
    if verb == "clear" and data.get("all") is True:
        return ["override", "clear", "--all"] + flag
    program = ctl_match(data.get("program"), CTL_SLUG_RE, "program")
    target = data.get("target")
    if not (isinstance(target, str) and (CTL_STEP_RE.match(target) or CTL_PHASE_RE.match(target)
                                         or (target == program and (kind == "tests" or tests is not None)))):
        raise field_error("bad target", "target")
    args = ["override", verb, "--program=" + program, "--target=" + target]
    if verb == "clear":
        return args + flag
    rung = data.get("rung")
    if rung is None and tests is None:
        raise field_error("set needs rung or tests", "rung")
    if rung is not None:
        args.append("--rung=" + ctl_match(rung, CTL_RUNG_RE, "rung"))
    if tests is not None:
        if tests not in TESTS_LEVELS:
            raise field_error("bad tests level", "tests")
        args.append("--tests=" + tests)
    return args


def needs_kit(ver):
    return "needs kit 3.7 (installed: %s)" % (ver or "unknown")


def run_child(argv, cwd, timeout, fail_msg):
    """A control child: fixed argv, no shell, at most CHILD_SLOTS at once server-wide (CONTROLS § 6.8).
    Returns (rc, stdout, stderr); raises ChildFailed 503 (no free slot), 504 (timeout) or 500 (cannot run)."""
    if not _CHILDREN.acquire(timeout=CHILD_WAIT):
        raise ChildFailed(503, "server busy: too many control processes at once; try again")
    try:
        r = subprocess.run(argv, shell=False, cwd=cwd, timeout=timeout, close_fds=True, start_new_session=True,
                           env=child_env(), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           errors="replace")
    except subprocess.TimeoutExpired:
        raise ChildFailed(504, "timed out after %d s" % timeout)
    except OSError:
        raise ChildFailed(500, fail_msg)
    finally:
        _CHILDREN.release()
    return r.returncode, r.stdout, r.stderr


def child_env():
    """PATH, HOME and the LOOPSTER_* variables (tests) only; never a variable that redirects controls.py."""
    env = {k: v for k, v in os.environ.items()
           if k in ("PATH", "HOME") or (k.startswith("LOOPSTER_") and k != "LOOPSTER_DIR" and not k.startswith("LOOPSTER_CONTROLS_"))}
    env.setdefault("PATH", "/usr/bin:/bin")
    return env


class Platform:
    """One platform (project with Loopster): a repository root with loopster/runner.sh. Every method only reads."""

    overview_rows = None  # the registry's OverviewCache rows: the snapshot's providers/models/accounts/people (§ 19.3)
    capacity_lines = ()  # how many steps fit now and why: HealthMonitor's last sample (CAPACITY.md § 7.3)
    warn_source = None  # the registry's Warnings.summary: the snapshot's `warnings` (OWNER-UX § 6k.2)

    def __init__(self, root, found):
        self.root = os.path.realpath(root)
        # loopster/, or a 4.x loop/ until it migrates (its own scripts, old file names: RENAME.md § 5)  names: old
        self.loop = os.path.join(self.root, aliases.platform_folder(self.root, ps1=os_compat.IS_WINDOWS) or "loopster")
        self.id = platform_id(self.root)
        self.name = os.path.basename(self.root)
        self.found = list(found)
        self._lock = threading.Lock()
        self._git_dir = None
        self._facts = (0, None, None)  # (time, runner_active, facts)
        self._tree = (None, None, None)  # (version, tree, payload bytes)
        self._avg = (None, None)  # (version, running program's overall averages row)
        self._recs = (None, [])  # (tree version, deduplicated metrics records of every program)
        self._rw = None  # reading/working time cache (FEATURES § 17.3): {"rows", "retry", "sidecar"}, loaded lazily
        self._rw_gen = 0  # bumped whenever the cache gains rows: part of the tree version
        self._rw_pending = False  # attempts left uncomputed by the last fill (2 s budget)
        self._probe = (0, False)  # lib.sh probe result where /proc/locks and .lock.d are missing
        self._series_lock = threading.Lock()
        self._series = collections.OrderedDict()  # (args) -> (moving, time, body bytes), for _series_ver only
        self._series_ver = None
        self._proj = {}  # unit -> (tree version, time, projects-level series)
        self._log = None  # (LogTailSafe of loopster.log, typed events so far)
        self._wmark = (None, "")  # (loopster.log offset, hash of its wait intervals)
        self._sr = (None, {})  # (tree version, {step key: step_report.summary}) of every finished step (S009c)
        self._sr_arch = {}  # (archived program key, done step ids) -> {step: summary}: their files no longer change
        self._sr_lock = threading.Lock()
        self._snap_lock = threading.Lock()  # one per platform: two requests at once compute the snapshot once
        self._snap = (0, None, None)  # (time, snapshot_key, snapshot without `warnings`) (4.11 S004)
        self._st = (0, None, None)  # (time, snapshot_key, status(programs=False)): shared with warnings (4.11 S005)
        self._small = {}  # path -> (stat key, value) of the tiny files watched_files() reads (4.11 S007)
        self.watch = Watch(self)

    # ---- cheap facts -------------------------------------------------------------------------------------
    def git_dir(self):
        if self._git_dir is None:
            out = model._git(self.root, "rev-parse", "--absolute-git-dir")
            self._git_dir = (out or "").strip() or os.path.join(self.root, ".git")
        return self._git_dir

    def runner_active(self, locks=None):
        if os_compat.IS_WINDOWS:  # no /proc/locks, and a lock probe could fool a start.ps1 (WINDOWS § 5.8)
            return _runner_pid_runs(os.path.join(self.loop, ".state", "runner.pid"))
        lock = os.path.join(self.loop, ".lock")
        locks = _proc_lock_keys() if locks is None else locks
        if locks is not None:
            try:
                st = os.stat(lock)
            except OSError:
                return False
            return (os.major(st.st_dev), os.minor(st.st_dev), st.st_ino) in locks
        pid_file = os.path.join(self.loop, ".lock.d", "pid")
        if os.path.exists(pid_file):
            return _pid_runs(pid_file)
        t, v = self._probe
        if time.time() - t >= 10:
            v = S.runner_active(self.loop)
            self._probe = (time.time(), v)
        return v

    def watched_files(self):
        """The fixed file set whose (mtime, size) keys make the tree version (PLAN § 6)."""
        L, g = self.loop, self.git_dir()
        files = [os.path.join(L, n) for n in ("TASKS.md", "PROGRESS.md", "metrics.jsonl", "models.conf", "queue",
                                              "archive", os.path.join(".state", "current"),
                                              os.path.join(".state", "workers"),
                                              os.path.join(".state", "controls.json"),   # § 6n.1 tests overrides
                                              os.path.join(".state", "attempts"), os.path.join(".lock.d", "pid"))]
        files += [self._by_stat(os.path.join(L, "models.conf"), lambda: model.owner_queue_path(L)),
                  os.path.join(g, "HEAD"), os.path.join(g, "packed-refs"), os.path.join(g, "loop-stop")]
        head = self._by_stat(os.path.join(g, "HEAD"), lambda: self._read_head(g))
        if head.startswith("ref: refs/"):
            files.append(os.path.join(g, head[5:]))
        return files

    def _by_stat(self, path, compute):
        """COMPUTE() kept while PATH's (mtime_ns, size, inode) stay the same: the 1 s watcher tick then only stats
        (4.11 S007)."""
        try:
            st = os.stat(path)
            key = (st.st_mtime_ns, st.st_size, st.st_ino)
        except OSError:
            key = None
        hit = self._small.get(path)
        if hit is not None and hit[0] == key:
            return hit[1]
        value = compute()
        self._small[path] = (key, value)
        return value

    @staticmethod
    def _read_head(g):
        try:
            with open(os.path.join(g, "HEAD"), encoding="utf-8") as f:
                return f.read().strip()
        except OSError:
            return ""

    def controls_keys(self):
        """{changed-name: stat key} of the files behind the SSE `controls` event (CONTROLS § 9.7)."""
        st = os.path.join(self.loop, ".state")
        keys = {n: _stat_key(os.path.join(st, f)) for n, f in (
            ("overlay", "controls.json"), ("audit", "controls.log"), ("wait", "wait"), ("hold", "owner_hold"),
            ("kill", "owner_kill"), ("upgrade", "owner_upgrade"), ("stop", "owner_stop_after_program"))}
        req = os.path.join(st, "requests")
        try:
            n = sum(1 for e in os.scandir(req) if e.name.endswith(".json"))
        except OSError:
            n = -1
        keys["requests"] = "%s:%d" % (_stat_key(req), n)
        keys["stop"] += "|" + _stat_key(os.path.join(self.git_dir(), "loop-stop"))
        try:
            keys["policy"] = _stat_key(str(kit_controls().policy_path()))
        except Exception:  # no kit controls.py next to the server: no policy to watch
            keys["policy"] = "-"
        return keys

    def tree_version(self, active=None):
        active = self.runner_active() if active is None else active
        keys = [_stat_key(p) for p in self.watched_files()] + ["active=%d" % bool(active), "rw=%d" % self._rw_gen]
        return hashlib.sha1("|".join(keys).encode()).hexdigest()[:16]

    def facts(self, active):
        """lib.sh status_facts without its lock probe, cached 60 s."""
        t, a, f = self._facts
        if f is not None and a == active and time.time() - t < 60:
            return f
        try:
            r = subprocess.run(["bash", "-c", FACTS_SH, "_", S.HERE, "0" if active else "1"], capture_output=True,
                               text=True, errors="replace", timeout=30, env=S.lib_env(self.loop) or None)
            f = dict(line.split(": ", 1) for line in r.stdout.splitlines() if ": " in line)
        except (OSError, subprocess.SubprocessError):
            f = {}
        self._facts = (time.time(), active, f)
        return f

    def log_offset(self):
        """Byte offset just past the last complete line of loopster.log."""
        path = aliases.log_path(self.loop)
        try:
            with open(path, "rb") as f:
                size = f.seek(0, 2)
                start = max(0, size - (64 << 10))
                f.seek(start)
                i = f.read().rfind(b"\n")
        except OSError:
            return 0
        return start + i + 1 if i >= 0 else 0

    def run_script(self, argv, timeout=CHILD_TIMEOUT):
        """One of the platform's own scripts: fixed argv, no shell, cwd = the repository root (CONTROLS § 6.8).
        Returns (rc, stdout, stderr); raises ChildFailed(504) past the timeout, ChildFailed(503) when every
        child slot stays busy for CHILD_WAIT seconds."""
        return run_child(argv, self.root, timeout, "could not run the platform's script")

    ctl_source = "web"  # --remote-action sets "hub" when the platform's controls.py knows it (§ 12.7)

    def controls_argv(self, actor, *args):
        head = [sys.executable, "-B", os.path.join(self.loop, "controls.py"), "--loop-dir", self.loop]
        if actor:
            head += ["--source", self.ctl_source, "--actor", actor]
        return head + list(args)

    def clean(self, text):
        """Child output for the page: no repository or state path, at most OUTPUT_MAX characters."""
        text = (text or "").replace(self.root, "<repo>").replace(state_dir(), "<state>")
        return text[:OUTPUT_MAX]

    def summary(self, locks=None):
        """The /api/platforms row: cheap reads only (no collect())."""
        active = self.runner_active(locks)
        slug, steps = S.parse_tasks(os.path.join(self.loop, "TASKS.md"))
        step = None
        if active:
            cur = S.read_kv(os.path.join(self.loop, ".state", "current")) or {}
            step = cur.get("step") if cur.get("program") == slug else None
        kit = kit_gate(self.loop)[0]
        row = {"id": self.id, "name": self.name, "root": self.root, "found": self.found, "runner_active": active,
               "program": slug if steps else None, "step": step, "steps_done": sum(1 for s in steps if s["done"]),
               "steps_total": len(steps), "kit_version": kit}
        row.update(self.logo_facts(active))
        row["live_view"] = self.live_view()  # 4.5 S009f: the page hides the Live item without a request
        if self.has_problems():  # FEATURES § 14.8: the overview's problem dot (red + amber, and red alone)
            try:
                c = _engine("problems").build(self.loop).get("counts") or {}
                row.update(problems=c.get("red", 0) + c.get("amber", 0), problems_red=c.get("red", 0))
            except Exception:  # noqa: BLE001 — a damaged state file never fails the list
                pass
        return row

    def live_view(self):
        """True when the platform's LOOPSTER_LIVE_VIEW is `on` (OWNER-UX § 6f.2; models.conf, then the controls overlay)."""
        try:
            return str(kit_controls().get_value(self.loop, "LOOPSTER_LIVE_VIEW", environ={}) or "").lower() == "on"
        except Exception:  # noqa: BLE001 — an older kit without the key: off
            return False

    def logo_facts(self, active):
        """What the header logo's state needs per loop (OWNER-UX § 6c; brand.js logoState): the stop flag, a live
        owner hold, a stop after program, a pending kit upgrade stop (stop_pending) and, while the runner is alive, the kind of its wait (`loopster/.state/wait`).
        Cheap file reads."""
        st = os.path.join(self.loop, ".state")
        out = {"stop_flag": os.path.exists(os.path.join(self.git_dir(), "loop-stop")), "hold": False, "wait": None,
               # 4.4 S020 (OWNER-UX § 6c.2 B): a stop after program the owner asked for (paused once it happened)
               "stop_after": os.path.exists(os.path.join(st, "owner_stop_after_program"))}
        h = S.read_kv(os.path.join(st, "owner_hold"))
        if h is not None:
            u = (h.get("until") or "").strip()
            out["hold"] = u.isdigit() and (int(u) == 0 or int(u) > time.time())  # the runner ignores a bad until
        # 4.5 S009z: a pending kit upgrade the runner stops for (CONTROLS § 4; at=step|program, anything else ignored)
        u = S.read_kv(os.path.join(st, "owner_upgrade"))
        at = (u.get("at") or "").strip() if u else ""
        out["stop_pending"] = {"kind": "upgrade", "at": at} if at in ("step", "program") else None
        w = S.read_kv(os.path.join(st, "wait")) if active else None
        if w and w.get("kind"):
            out["wait"] = {"kind": self.clean(str(w.get("kind")))[:20]}
        return out

    # ---- figures -----------------------------------------------------------------------------------------
    def status(self, active, now=None, programs=True):
        """S.collect of this project; PROGRAMS False skips `build.programs` (only the tree's wire sends it)."""
        return S.collect(self.loop, now=now, runner_active=active, facts=self.facts(active), build_programs=programs)

    def snapshot_key(self, active, version=None, avg_ready=None):
        """What the snapshot depends on, from stat calls only: the tree version (watched files, runner state), the
        files Watch.state() adds (plan usage, wait, blocked, guard), loopster.log, the controls files and whether
        the tree's averages row is ready for this version. VERSION and AVG_READY: tree() takes the key before it
        computes (4.11 S008), so a file that changes meanwhile leaves an old key, never newer key + older figures."""
        version = self.tree_version(active) if version is None else version
        st = os.path.join(self.loop, ".state")
        files = (D.PLAN_FILE, os.path.join(st, "wait"), os.path.join(st, "blocked.json"),
                 os.path.join(st, "guard.json"), aliases.log_path(self.loop))
        ready = self._avg[0] == version if avg_ready is None else avg_ready
        return (version, bool(active), ready, tuple(_stat_key(f) if f else "-" for f in files),
                tuple(sorted(self.controls_keys().items())))

    def snapshot(self):
        """The /api/snapshot dict. One shared result per project state (4.11 S004): kept while snapshot_key() is
        the same and for at most SNAPSHOT_TTL s; callers get a copy with the current `generated` (the page's clock
        skew) and the registry's warnings read now. A lock per platform: concurrent callers compute it once."""
        active = self.runner_active()
        key = self.snapshot_key(active)
        with self._snap_lock:
            at, k, snap = self._snap
            now = time.time()
            if snap is None or k != key or not 0 <= now - at < SNAPSHOT_TTL:
                snap = self._snapshot(active, self._shared_status(active, key))
                self._snap = (now, key, snap)
            else:
                snap = dict(snap, generated=int(now))
        snap = dict(snap)
        snap["capacity_lines"] = [] if snap.get("archived") else list(self.capacity_lines)
        if self.warn_source is not None:  # every project's and the machine's: the page refetches on a new sig
            snap["warnings"] = self.warn_source()
        return snap

    def shared_status(self, active=None):
        """status(programs=False) of the current project state, the one the shared snapshot uses (4.11 S005):
        warnings read it instead of running collect() again. Read only: callers must not change it."""
        if active is None:
            active = self.runner_active()
        key = self.snapshot_key(active)
        with self._snap_lock:
            return self._shared_status(active, key)

    def _shared_status(self, active, key):
        """Under _snap_lock: the kept status while KEY is the same and for at most SNAPSHOT_TTL s, else a new one."""
        at, k, st = self._st
        now = time.time()
        if st is None or k != key or not 0 <= now - at < SNAPSHOT_TTL:
            st = self.status(active, programs=False) or {}
            self._st = (now, key, st)
        return st

    def _seed_status(self, active, st, key):
        """The tree's fresh status (with `build.programs`) also serves the shared one (4.11 S007): a watcher tick
        that rebuilds the tree and then the snapshot runs collect() once, not twice. Totals are the same either
        way (status.collect); only `build.programs` is left out, as status(programs=False) does. KEY was taken
        before ST was computed (4.11 S008)."""
        with self._snap_lock:
            at, k, old = self._st
            if old is not None and k == key and 0 <= time.time() - at < SNAPSHOT_TTL:
                return
            if isinstance(st.get("build"), dict):
                st = dict(st, build={k: v for k, v in st["build"].items() if k != "programs"})
            self._st = (time.time(), key, st)

    def _snapshot(self, active, st=None):
        if st is None:
            st = self.status(active, programs=False) or {}
        snap = {k: st.get(k) for k in SNAPSHOT_KEYS}
        if isinstance(snap["build"], dict):
            snap["build"] = {k: v for k, v in snap["build"].items() if k != "programs"}
        snap["runner_active"] = active
        version = self.tree_version(active)
        snap["avg"] = self._avg[1] if self._avg[0] == version else None
        snap["plan"] = D.read_plan_usage()
        snap["usage"] = D.usage_view(snap["plan"])
        snap["tokens"] = token_panel(self.records(version), st, snap["plan"], st.get("generated") or int(time.time()))
        snap["tree_version"] = version
        snap["log_offset"] = self.log_offset()
        snap["problems"] = self.snapshot_problems(st)
        if self.overview_rows is not None:  # FEATURES § 19.3: the § 19.2 rows of this project over all its history
            try:
                snap.update(self.overview_rows(self))
            except Exception:  # noqa: BLE001 — a broken aggregate never breaks the snapshot
                pass
        return snap

    # ---- problems and dependencies (FEATURES § 14.8) -------------------------------------------------------
    def has_problems(self):
        """Kit 4.2 or later: the platform's loopster/engine/problems.py exists (its own code is never imported)."""
        return os.path.isfile(os.path.join(self.loop, "engine", "problems.py"))

    def snapshot_problems(self, st):
        """The snapshot's {"counts", "items"}: status.py's problem list (the kit's problems.py, no detail)."""
        counts = {"red": 0, "amber": 0, "info": 0}
        if not self.has_problems():
            return {"counts": counts, "items": [], "unsupported": PROBLEMS_UNSUPPORTED}
        items = st.get("problems") or []
        for p in items:
            if p.get("severity") in counts:
                counts[p["severity"]] += 1
        return {"counts": counts, "items": items}

    def problems(self):
        """GET /api/problems: the § 14.6 dict with `detail` (the kit's engine/problems.py on this platform)."""
        if not self.has_problems():
            return {"version": 1, "unsupported": PROBLEMS_UNSUPPORTED, "problems": []}
        try:
            return _engine("problems").build(self.loop)
        except Exception:  # noqa: BLE001 — a damaged state file never fails the page
            raise ChildFailed(500, "the problems of this project could not be read")

    def gates(self):
        """GET /api/gates (OWNER-UX § 6.7): every stage gate of the active program with its state, questions,
        answers and time left (the kit's engine/gates.py, read only; no token: the questions are plan text)."""
        if not os.path.isfile(os.path.join(self.loop, "engine", "gates.py")):
            return {"version": 1, "unsupported": GATES_UNSUPPORTED, "gates": []}
        try:
            with open(os.path.join(self.loop, "TASKS.md"), encoding="utf-8") as f:
                text = f.read()
        except OSError:
            return {"version": 1, "generated": int(time.time()), "gates": []}
        try:
            gs = _engine("gates").summary(text, os.path.join(self.loop, ".state"))
        except Exception:  # noqa: BLE001 — a damaged state file never fails the page
            raise ChildFailed(500, "the stage gates of this project could not be read")
        return {"version": 1, "generated": int(time.time()), "program": _engine("common").program_slug(text) or None,
                "gates": gs}

    def deps_model(self, prog):
        """(graph, display state per id, [problems] per id, facts) of a tree program (its key came from the tree)."""
        dp = _engine("deps")
        key = prog["key"]
        origin = "active" if key.startswith("active:") else "queued" if key.startswith("q:") else "archived"
        per = {}
        if origin == "active" and self.has_problems():
            g, states, _, facts = dp.view_model(self.loop)
            for p in self.problems().get("problems") or []:
                if p.get("step"):
                    per.setdefault(p["step"], []).append(p["id"])
            return g, states, per, facts
        try:
            with open(self.tasks_path(key), encoding="utf-8") as f:
                text = f.read()
        except OSError:
            raise NotFound("unknown program")
        g = dp.Graph(text)
        states = {s.id: "done" if origin == "archived" else g.state(s.id) for s in g.steps}
        return g, states, per, {"origin": origin, "blocked": [], "running": [], "skip_ahead": False}

    def program(self, key=None):
        _, tree, _ = self.tree()
        progs = tree["programs"]
        prog = next((p for p in progs if (p["key"] == key if key else p["key"].startswith("active:"))), None)
        if prog is None:
            raise NotFound("unknown program" if key else "no active program")
        return prog

    def deps(self, key=None, scope=None, topic=None, step=None, limit=DEPS_LIMIT):
        """GET /api/deps: the § 14.1 graph JSON of a program, each step with its display state and `problem`.
        `scope` (FEATURES § 14.9a E): None = the 4.3 answer; phase = the same plus `scope` and each row's
        `topic`; topic / step = the rows of the drawn set with edges over the shown set; project = every program."""
        if scope == "project":
            return self.deps_project(limit)
        prog = self.program(key)
        g, states, per, facts = self.deps_model(prog)
        obj = self._deps_obj(g, states, per, facts, prog["key"])
        if scope is None:
            return obj
        for s in obj["steps"]:
            s["topic"] = topic_of(s.get("section"))
        obj["scope"] = scope
        if scope == "phase":
            return obj
        if scope == "topic":
            shown = [s["id"] for s in obj["steps"] if s["topic"] == topic]
            if not shown:
                raise NotFound("unknown topic")
            obj["topic"] = topic
        else:
            if g.kind(step) is None:
                raise NotFound("unknown step")
            shown = set(g.depends_on(step)) | set(g.dependents(step)) | {step}
            obj["focus"] = step
        keep = set(shown)
        edges = shown_edges(g, [s["id"] for s in obj["steps"] if s["id"] in keep])
        ups = {}
        for a, b in edges:
            ups.setdefault(b, []).append(a)
        obj["steps"] = [s for s in obj["steps"] if s["id"] in keep]
        for s in obj["steps"]:
            sid = s["id"]
            s["deps"] = ups.get(sid, [])
            s["outside_deps"] = sum(1 for d in g.deps(sid) if d not in keep)
            s["outside_dependents"] = sum(1 for x in g.steps if x.id not in keep and sid in g.deps(x.id))
        obj["edges"] = edges
        return obj

    def _deps_obj(self, g, states, per, facts, key):
        obj = _engine("deps").view_json(g, states, facts)
        for s in obj["steps"]:
            s["problem"] = (per.get(s["id"]) or [None])[0]
        obj["key"] = key
        return obj

    def deps_project(self, limit=DEPS_LIMIT):
        """scope=project: every program of the project in run order (archived oldest first, the active one,
        queued ones in queue order, then the held ones), each with its rows and reduced edges; past `limit`
        step rows the oldest archived programs come as summaries (steps and edges null)."""
        _, tree, _ = self.tree()
        progs = [(p["key"], p["slug"], {"done": "archived", "active": "active"}.get(p["state"], "queued"), False)
                 for p in tree["programs"]]
        hdir = os.path.join(self.loop, "queue", "held")
        known = {p[0] for p in progs}
        for name in sorted(os.listdir(hdir)) if os.path.isdir(hdir) else []:
            if name.endswith(".md") and re.match(r"^[A-Za-z0-9._-]{1,200}$", name[:-3]) and "q:" + name[:-3] not in known:
                progs.append(("q:" + name[:-3], None, "queued", True))
        out, total = [], 0
        for key, slug, kind, held in progs:
            try:
                g, states, per, facts = self.deps_model({"key": key})
            except NotFound:
                continue
            obj = self._deps_obj(g, states, per, facts, key)
            for s in obj["steps"]:
                s["program"] = key
                s["topic"] = topic_of(s.get("section"))
            total += len(obj["steps"])
            out.append({"key": key, "slug": slug or obj.get("program") or key[2:], "kind": kind, "held": held,
                        "total": len(obj["steps"]), "done": sum(1 for s in obj["steps"] if s.get("display_state") == "done"),
                        "steps": obj["steps"], "edges": obj["edges"]})
        rows, summarised = total, 0
        for p in out:
            if rows <= limit or p["kind"] != "archived":
                break
            rows -= p["total"]
            p["steps"] = p["edges"] = None
            summarised += 1
        message = None
        if summarised:
            full = len(out) - summarised
            message = "Showing the newest %d program%s in full and %d older %s as summaries." % (
                full, "" if full == 1 else "s", summarised, "one" if summarised == 1 else "ones")
        return {"scope": "project", "programs": out, "total": total, "limit": limit, "truncated": bool(summarised),
                "message": message}

    def step_deps(self, prog, step_id):
        """/api/step `deps`: direct (reduced) dependencies and dependents with their states, the closure size and
        the step's problem ids; None when the step is not in the graph."""
        g, states, per, _ = self.deps_model(prog)
        if g.kind(step_id) is None:
            return None
        down = [s.id for s in g.steps if step_id in g.deps(s.id)]
        return {"kind": g.kind(step_id), "depends_on": [{"id": d, "state": states[d]} for d in g.deps(step_id)],
                "holds_up": [{"id": d, "state": states[d]} for d in down],
                "holds_up_total": len(g.dependents(step_id)), "problems": per.get(step_id, [])}

    def records(self, version):
        """Every metrics record (active + archived programs), deduplicated as kit/dashboard.py does; cached per
        tree version (metrics.jsonl and archive/ are in the watched set)."""
        if self._recs[0] == version:
            return self._recs[1]
        rows, seen = [], set()
        for path in [os.path.join(self.loop, "metrics.jsonl")] + sorted(glob.glob(os.path.join(self.loop, "archive", "*", "metrics.jsonl"))):
            try:
                f = open(path, encoding="utf-8")
            except OSError:
                continue
            with f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(r, dict) or (r.get("kind") and r.get("kind") not in S.lm.SPEND_KINDS):
                        continue
                    kind = r.get("kind")  # kind: verify = a verifier session (FEATURES § 2.5), keyed apart
                    key = (kind, r.get("session_id"), r.get("step"), r.get("started"), r.get("ended") if kind else None)
                    if key not in seen:
                        seen.add(key)
                        rows.append(r)
        self._recs = (version, rows)
        return rows

    # ---- reading and working time (FEATURES § 17.3) -----------------------------------------------------
    RW_BUDGET = 2.0  # seconds of transcript reading per tree rebuild

    def rw_cache_path(self):
        return os.path.join(state_dir(), "readwork", "%s.json" % self.id)

    def _rw_load(self):
        """the cache file once per server run; its rw_source "none" rows are tried again once (§ 17.3)"""
        if self._rw is not None:
            return self._rw
        rows = {}
        try:
            with open(self.rw_cache_path(), encoding="utf-8") as f:
                doc = json.load(f)
            if isinstance(doc, dict) and doc.get("version") == 1 and isinstance(doc.get("rows"), dict):
                rows = {k: v for k, v in doc["rows"].items() if isinstance(v, dict) and v.get("rw_source")}
        except (OSError, ValueError):
            rows = {}
        retry = {k for k, v in rows.items() if v.get("rw_source") == "none"}
        self._rw = {"rows": rows, "retry": retry, "sidecar": (None, {})}
        return self._rw

    def _rw_sidecar(self):
        """the platform's own loopster/readwork.jsonl (read only), re-read when it changes"""
        c = self._rw_load()
        path = os.path.join(self.loop, S.lm.RW_SIDECAR)
        key = _stat_key(path)
        if c["sidecar"][0] != key:
            c["sidecar"] = (key, S.lm.load_sidecar(self.loop) if os.path.isfile(path) else {})
        return c["sidecar"][1]

    def _rw_save(self):
        path = self.rw_cache_path()
        try:
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            write_private(path, json.dumps({"version": 1, "rows": self._rw["rows"]}, sort_keys=True,
                                           separators=(",", ":")))
        except OSError:
            pass  # the cache is an optimisation: the next rebuild computes the rows again

    def rw_fill(self, records, budget=None):
        """compute the fields of attempts that neither their metrics line, the sidecar nor the cache holds,
        newest first, for at most BUDGET seconds; True when the cache gained rows (the tree version moves)"""
        c = self._rw_load()
        side = self._rw_sidecar()
        budget = self.RW_BUDGET if budget is None else budget
        t0, changed, pending = time.monotonic(), False, False
        for r in reversed(S.lm.rw_candidates(records)):
            k = S.lm.rw_key(r)
            if S.lm.rw_of(r) or k in side or (k in c["rows"] and k not in c["retry"]):
                continue
            if time.monotonic() - t0 >= budget:
                pending = True
                break
            c["rows"][k] = S.lm.rw_compute(r)
            c["retry"].discard(k)
            changed = True
        self._rw_pending = pending
        if changed:
            self._rw_gen += 1
            self._rw_save()
        return changed

    def readwork(self, records):
        """{"<session id>@<started>": nine fields} for RECORDS: metrics line, then sidecar, then cache; an
        attempt not computed yet is absent (shown as "…")"""
        c, side, out = self._rw_load(), self._rw_sidecar(), {}
        for r in S.lm.rw_candidates(records):
            k = S.lm.rw_key(r)
            f = S.lm.rw_of(r) or side.get(k) or c["rows"].get(k)
            if f is not None:
                out[k] = f
        return out

    def tree(self):
        """(version, tree dict, JSON bytes), rebuilt only when the version changed."""
        with self._lock:
            active = self.runner_active()
            version = self.tree_version(active)
            if self._tree[0] == version and not self._rw_pending:
                return self._tree
            if self.rw_fill(self.records(version)):  # § 17.3: at most 2 s of transcripts per rebuild
                version = self.tree_version(active)
            if self._tree[0] == version:
                return self._tree
            now = int(time.time())
            seed_key = self.snapshot_key(active, version, avg_ready=True)  # before status(): see _seed_status
            st = self.status(active, now) or {}
            tree = model.build_tree(self.loop, runner_active=active, now=now,
                                    rw=self.readwork(self.records(version)))
            aggs = model.aggregates(tree, self.loop, now=now,
                                    projected_finish=(st.get("build") or {}).get("projected_finish"), status=st)
            programs = []
            for p in tree["programs"]:
                phases = [{"key": ph["key"], "name": ph["name"], "context": ph["context"],
                           "steps": [[(s.get(f) or "")[:NAME_MAX] if f == "name" else
                                      (s.get("rw") or {}).get(RW_STEP_FIELDS[f]) if f in RW_STEP_FIELDS else s.get(f) for f in STEP_FIELDS]
                                     for s in ph["steps"]], "rw": ph.get("rw")} for ph in p["phases"]]
                programs.append(dict({"key": p["key"], "slug": p["slug"], "state": p["state"], "title": p["title"],
                                      "figures": p["figures"], "phases": phases},
                                     **({"brief": True} if p.get("brief") else {})))   # § 15.5 "Brief" button
            wire = {"version": version, "prefix": tree["prefix"], "step_fields": list(STEP_FIELDS),
                    "programs": programs, "owner_queue": model.owner_queue(self.loop)[-200:],
                    "status": {k: v for k, v in st.items()
                               if (k not in SNAPSHOT_KEYS or k == "build") and k not in ("problems", "problems_tz")},
                    "aggregates": aggs,
                    # parallel mode (FEATURES § 5.7): every running attempt beside the snapshot's `current`
                    "running": model.running_attempts(self.loop, st.get("program")) if active else []}
            self._tree = (version, tree, json.dumps(wire, separators=(",", ":")).encode())
            self._avg = (version, (aggs.get("running") or {}).get("overall"))
            self._seed_status(active, st, seed_key)  # after _avg: the key says "averages ready" for VERSION
            return self._tree

    # ---- chart series (CHARTS § 5) ----------------------------------------------------------------------
    def log_events(self):
        """Typed loopster.log events, read incrementally: each call parses only the bytes added since the last one
        (a shrunk log starts again); at most LOG_EVENTS_MAX newest kept."""
        path = aliases.log_path(self.loop)
        with self._series_lock:
            try:
                size = os.path.getsize(path)
            except OSError:
                size = 0
            if self._log is None or size < self._log[0].offset:
                self._log = (LogTailSafe(path), [])
            tail, events = self._log
            while True:
                off = tail.offset
                events += tail.poll()
                if tail.offset == off:
                    break
            if len(events) > LOG_EVENTS_MAX:
                del events[:len(events) - LOG_EVENTS_MAX]
            return list(events)

    def waits_mark(self):
        """Short hash of the wait intervals in loopster.log (CHARTS § 4.8). loopster.log is not in the tree version, so
        the series and timeline routes add this to their ETag and cache key; recomputed only when the log grew."""
        events = self.log_events()
        with self._series_lock:
            off = self._log[0].offset
            if self._wmark[0] == off:
                return self._wmark[1]
        ws = model.waits(events, int(time.time()))
        key = "|".join("%s:%s:%s" % (w["kind"], w["from"], "open" if w["open"] else w["to"]) for w in ws)
        self._wmark = (off, hashlib.sha1(key.encode()).hexdigest()[:8])
        return self._wmark[1]

    def step_reports(self):
        """{step key: step_report.summary} of every finished step of the tree (OWNER-UX § 6f.1, 4.5 S009c):
        archived programs computed once per server (their files no longer change), the rest per tree version."""
        version, tree, _ = self.tree()
        with self._sr_lock:
            if self._sr[0] == version:
                return self._sr[1]
            SR, log, out = step_report_mod(), None, {}
            for p in tree["programs"]:
                ids = [st["id"] for ph in p["phases"] for st in ph["steps"] if st.get("state") == "done"]
                if not ids or not p.get("slug"):
                    continue
                ck = (p["key"], tuple(ids))
                hit = self._sr_arch.get(ck) if p["state"] == "done" else None
                if hit is None:
                    if log is None:
                        log = SR.read_log(self.loop)
                    hit = dict((sid, SR.summary(r)) for sid, r in SR.reports(
                        self.loop, p["slug"], ids, log=log, arch=self.archive_of(p["key"])).items())
                    if p["state"] == "done":
                        self._sr_arch[ck] = hit
                for sid, v in hit.items():
                    out["%s/%s" % (p["key"], sid)] = v
            self._sr = (version, out)
            return out

    def archive_of(self, program_key):
        """The archive dir of an archived program key ("a:<dir>"), else None."""
        if not program_key.startswith("a:"):
            return None
        d = os.path.join(self.loop, "archive", program_key[2:])
        return d if os.path.isdir(d) else None

    def answer(self, args, make):
        """(tree version, JSON bytes) of a series-route answer: the LRU per (tree version, args); `make(version,
        tree)` returns (answer dict, moving), and a moving answer (projection or running step) lives SERIES_TTL s."""
        args = tuple(args)
        version, tree, _ = self.tree()
        with self._series_lock:
            if self._series_ver != version:
                self._series.clear()
                self._series_ver = version
            hit = self._series.get(args)
            if hit and (not hit[0] or time.time() - hit[1] < SERIES_TTL):
                self._series.move_to_end(args)
                return version, hit[2]
        obj, moving = make(version, tree)
        body = json.dumps(obj, separators=(",", ":")).encode()
        with self._series_lock:
            if self._series_ver == version:
                self._series[args] = (moving, time.time(), body)
                self._series.move_to_end(args)
                while len(self._series) > SERIES_LRU:
                    self._series.popitem(last=False)
        return version, body

    def series(self, version, tree, level, key, unit, lo, hi, n):
        now = int(time.time())
        try:
            d = model.series_payload(tree, level, key, unit, now, model.current_attempt(self.loop, tree))
        except KeyError:
            raise NotFound("unknown key")
        except ValueError:
            raise BadRequest("bad level or unit")
        model.decimate_payload(d, n, lo, hi)
        d.update(version=version, platform=self.name, waits=model.waits(self.log_events(), now, lo, hi))
        return d, bool(d.get("running") or any(s.get("projection") for s in d.get("series", [])))

    def timeline(self, version, tree, key, lo, hi):
        now = int(time.time())
        try:
            d = model.timeline_payload(self.loop, tree, key, events=self.log_events(), now=now, lo=lo, hi=hi)
        except KeyError:
            raise NotFound("unknown key")
        d.update(version=version, platform=self.name, **{"from": lo, "to": hi})
        return d, any(a[2] is None for a in d["attempts"])

    def project_series(self, unit):
        """(tree version, this platform's projects-level series), cached per (version, unit); one with a
        projection is rebuilt after SERIES_TTL s."""
        version, tree, _ = self.tree()
        with self._series_lock:
            hit = self._proj.get(unit)
            if hit and hit[0] == version and (not hit[2]["projection"] or time.time() - hit[1] < SERIES_TTL):
                return version, dict(hit[2])
        s = model.project_series(tree, self.id, self.name, unit, int(time.time()), model.current_attempt(self.loop, tree))
        with self._series_lock:
            self._proj[unit] = (version, time.time(), s)
        return version, dict(s)  # decimation replaces the copy's lists, never the cached ones

    def log(self, n, since=None, until=None, kinds=None):
        """The last `n` loopster.log events; with since / until (epoch s, until exclusive) and kinds (event types) only
        the matching ones (4.4 S009, the Logs filters)."""
        keep = None
        if since is not None or until is not None or kinds:
            def keep(e):
                t = e.get("t")
                return ((since is None or (t is not None and t >= since)) and (until is None or (t is not None and t < until))
                        and (not kinds or e.get("type") in kinds))
        return {"events": model.last_events(aliases.log_path(self.loop), n, keep=keep, since=since),
                "offset": self.log_offset()}

    def brief(self, key=None):
        """GET /api/brief (FEATURES § 15.5): the program's brief read only, every text masked; NotFound (404)
        when the program has none; `unsupported` for a loop without loopster/engine/brief.py (kit older than 4.2)."""
        if not os.path.isfile(os.path.join(self.loop, "engine", "brief.py")):
            return {"version": 1, "unsupported": PROBLEMS_UNSUPPORTED}
        prog = self.program(key)
        pkey = prog["key"]   # came from the tree (archive dir names, queue file names), never from the request
        origin = "active" if pkey.startswith("active:") else "queued" if pkey.startswith("q:") else "archived"
        br = _engine("brief")
        tasks = self.tasks_path(pkey)
        found = br.program_brief(self.root, tasks, origin)
        if not found:
            raise NotFound("this program has no brief")
        path, shown = found
        try:
            with open(tasks, encoding="utf-8", errors="replace") as f:
                tasks_text = f.read()
            with open(path, encoding="utf-8", errors="replace") as f:
                b = br.parse(f.read())
            obj = br.view(br.Ctx(self.root), b, shown, tasks_text=tasks_text)
        except (OSError, ValueError):
            raise ChildFailed(500, "the brief of this program could not be read")
        mask = _engine("sessions").mask
        env = dict(os.environ)
        m = lambda t: mask(t, env) if isinstance(t, str) else t   # noqa: E731
        for k in ("built", "shared", "file"):
            obj[k] = m(obj[k])
        obj["not_applicable"] = [m(x) for x in obj["not_applicable"]]
        obj["sources"] = [{k: m(v) for k, v in src.items()} for src in obj["sources"]]
        obj["topics"] = [{k: m(v) for k, v in t.items()} for t in obj["topics"]]
        obj["key"] = pkey
        return obj

    def tasks_path(self, key):
        if key.startswith("a:"):
            return os.path.join(self.loop, "archive", key[2:], "TASKS.md")
        if key.startswith("q:"):
            path = os.path.join(self.loop, "queue", key[2:] + ".md")
            held = os.path.join(self.loop, "queue", "held", key[2:] + ".md")
            return held if not os.path.isfile(path) and os.path.isfile(held) else path
        return os.path.join(self.loop, "TASKS.md")

    def step(self, program_key, step_id):
        _, tree, _ = self.tree()
        prog = next((p for p in tree["programs"] if p["key"] == program_key), None)
        if prog is None:
            raise NotFound("unknown program")
        skey = "%s/%s" % (program_key, step_id)
        row = next((s for ph in prog["phases"] for s in ph["steps"] if s["key"] == skey), None)
        if row is None:
            raise NotFound("unknown step")
        # the key came from the tree (archive dir names, queue file names), never from the request
        lines, inside = [], False
        for line in model._read_lines(self.tasks_path(prog["key"])):
            m = STEP_LINE_RE.match(line)
            if m:
                inside = m.group(1) == step_id
                if inside:
                    lines.append(line)
                continue
            if inside and line.startswith("  "):
                lines.append(line)
            else:
                inside = False
        commits = model.map_commits(model.git_commits(self.root), tree["programs"]).get(skey, [])
        try:
            deps = self.step_deps(prog, step_id)
        except NotFound:
            deps = None
        try:   # FEATURES § 18.3: the learned pitfalls the step's topic carries (read only; [] without knowledge)
            pits = _engine("knowledge").learned_list(self.root, prog.get("slug"), step_id,
                                                     "\n".join(model._read_lines(self.tasks_path(prog["key"]))))
        except Exception:   # noqa: BLE001 — a broken facts.md never breaks the step details
            pits = []
        return {"program": program_key, "step": step_id, "row": row, "text": "\n".join(lines), "deps": deps,
                "pitfalls": pits,
                "progress": model.program_progress(self.loop, prog).get(skey, []),
                "attempts": model.step_attempts(self.loop, prog, step_id,
                                                rw=self.readwork(self.records(self.tree_version()))),
                "commits": [{"sha": c["sha"], "time": c["t"], "subject": c["subject"]} for c in commits]}


def _json(obj):
    return json.dumps(obj, separators=(",", ":"))


class Client:
    """One SSE connection: the watcher queues (event, data JSON); the handler thread writes them."""

    def __init__(self):
        self.q = queue.Queue(maxsize=CLIENT_QUEUE)
        self.alive = True

    def put(self, event, data):
        try:
            self.q.put_nowait((event, data))
        except queue.Full:  # too far behind: drop it, the browser reconnects
            self.alive = False


class Watch:
    """The change watcher of one platform (PLAN § 6). tick() runs every TICK s only while clients exist: it stats
    the fixed file set, debounces a change, then reads new loopster.log lines (`log`), recomputes the snapshot
    (`snapshot`) and, when the tree version moved, rebuilds the tree (`tree`). Nothing is opened while the
    (mtime, size) keys stay the same."""

    def __init__(self, plat):
        self.plat = plat
        self.clients = set()
        self.recomputes = 0
        self.keys = self.log_key = self.tail = self.last = self.version = None
        self.ctl = {}
        self.chat = None
        self.checked = None  # time.time() of the last finished tick (sent in `ping`: a stuck watcher shows)

    def log_path(self):
        return aliases.log_path(self.plat.loop)

    def state(self, locks=None):
        active = self.plat.runner_active(locks)
        # the problems' own inputs (FEATURES § 14.8): a new, changed or ended problem broadcasts a snapshot
        st = os.path.join(self.plat.loop, ".state")
        files = self.plat.watched_files() + [D.PLAN_FILE, os.path.join(st, "wait"), os.path.join(st, "blocked.json"),
                                                         os.path.join(st, "guard.json")]   # § 18.3: live looping
        return (tuple(_stat_key(f) for f in files), active, self.plat.capacity_lines), _stat_key(self.log_path())

    def start(self, snap):
        """Baseline at the first client: the keys now, the log tail at the snapshot's offset."""
        self.checked = snap.get("generated") or time.time()
        self.keys, self.log_key = self.state()
        self.ctl = self.plat.controls_keys()
        self.chat = self.chat_key()
        self.tail = LogTailSafe(self.log_path(), offset=snap.get("log_offset") or 0)
        try:
            last = model.last_events(self.log_path(), 1)
            self.tail.program = last[-1]["program"] if last else None
        except (OSError, ValueError):
            pass
        self.last, self.version = self._strip(snap), snap.get("tree_version")

    @staticmethod
    def _strip(snap):
        return _json({k: v for k, v in snap.items() if k != "generated"})

    def broadcast(self, event, data):
        for c in list(self.clients):
            c.put(event, data)

    def controls_tick(self):
        """Sends `controls` {changed, t} when a controls file moved; the event carries no values (§ 9.7)."""
        ctl = self.plat.controls_keys()
        changed = [n for n in ctl if ctl[n] != self.ctl.get(n)]
        self.ctl = ctl
        if changed:
            self.broadcast("controls", _json({"changed": changed, "t": int(time.time())}))
        chat = self.chat_key()
        if chat != self.chat:  # a web or CLI send, or a channel reply (FEATURES § 12.8): no text in the event
            self.chat = chat
            self.broadcast("chat", _json({"t": int(time.time())}))
        return bool(changed)

    def chat_key(self):
        return _stat_key(os.path.join(self.plat.loop, ".state", "chat.jsonl"))

    def tick(self, locks=None):
        sent = self.controls_tick()
        keys, log_key = self.state(locks)
        if keys == self.keys and log_key == self.log_key:
            return sent
        quiet = start = time.monotonic()
        while time.monotonic() - start < DEBOUNCE_CAP:  # wait for DEBOUNCE_QUIET s without a further change
            time.sleep(0.1)
            now = self.state()
            if now != (keys, log_key):
                keys, log_key = now
                quiet = time.monotonic()
            elif time.monotonic() - quiet >= DEBOUNCE_QUIET:
                break
        recompute = keys != self.keys
        if log_key != self.log_key:
            try:
                events = self.tail.poll()
            except (OSError, ValueError, OverflowError):
                events = []
            if events:
                self.broadcast("log", _json({"offset": self.tail.offset, "events": events}))
                recompute = recompute or any(e.get("t") for e in events)
        self.keys, self.log_key = keys, log_key
        if not recompute:
            return False
        self.recomputes += 1
        version = self.plat.tree_version(keys[1])
        if version != self.version:
            self.plat.tree()  # fills snapshot["avg"] for the new version
        snap = self.plat.snapshot()
        body = self._strip(snap)
        if body != self.last:
            self.last = body
            self.broadcast("snapshot", _json(snap))
        if snap.get("tree_version") != self.version:
            self.version = snap.get("tree_version")
            self.broadcast("tree", _json({"version": self.version}))
        return True


class Hub:
    """One thread for every watched platform: ticks each with clients every TICK s (one /proc/locks read per
    tick), rediscovers platforms every REDISCOVER_LIVE s, and exits when no client is left."""

    def __init__(self, registry):
        self.registry = registry
        self.lock = threading.Lock()
        self.watched = {}  # platform id -> Platform with clients
        self.thread = None
        self.closing = threading.Event()
        self._disc = time.time()

    def running(self):
        t = self.thread
        return t is not None and t.is_alive()

    def add(self, plat, client, snap):
        with self.lock:
            if not plat.watch.clients:
                plat.watch.start(snap)
            plat.watch.clients = plat.watch.clients | {client}  # copy on write: broadcast iterates freely
            self.watched[plat.id] = plat
            if not self.running():
                self._disc = time.time()
                self.thread = threading.Thread(target=self.run, name="loopster-web-watch", daemon=True)
                self.thread.start()

    def remove(self, plat, client):
        with self.lock:
            plat.watch.clients = plat.watch.clients - {client}
            if not plat.watch.clients:
                self.watched.pop(plat.id, None)

    def close(self):
        self.closing.set()

    @staticmethod
    def drop_clients(plat):
        """End every event stream of PLAT (monitoring turned off): a `monitor` event, then the stream closes."""
        data = _json({"monitored": False})
        for c in list(plat.watch.clients):
            c.put("monitor", data)
            c.alive = False

    def run(self):
        while not self.closing.is_set():
            with self.lock:
                for pid, plat in list(self.watched.items()):  # drop clients that fell behind
                    if not self.registry.is_monitored(pid):  # OWNER-UX § 6c.2 D: its streams end, no more reads
                        self.drop_clients(plat)
                    plat.watch.clients = {c for c in plat.watch.clients if c.alive}
                    if not plat.watch.clients:
                        del self.watched[pid]
                plats = list(self.watched.values())
                if not plats:
                    self.thread = None
                    return
            locks = _proc_lock_keys()
            for plat in plats:
                if not self.registry.is_monitored(plat.id):  # turned off since the list was taken
                    continue
                try:
                    plat.watch.tick(locks)
                    plat.watch.checked = time.time()
                except Exception:  # one bad platform or file must not stop the others
                    pass
            if time.time() - self._disc >= REDISCOVER_LIVE:
                self._disc = time.time()
                self.rediscover(plats)
            self.closing.wait(TICK)

    def rediscover(self, plats):
        try:
            before = sorted(self.registry.platforms)
            found = self.registry.refresh(force=True)
            if sorted(found) == before:
                return
            data = _json(platform_rows(self.registry, found))
        except Exception:
            return
        for plat in plats:
            plat.watch.broadcast("platforms", data)


class Monitor:
    """Project monitoring (OWNER-UX § 6c.2 D): the off-list `$LOOPSTER_WEB_STATE/monitor.json`
    `{"version": 1, "off": {"<platform id>": {"t": <epoch s>, "by": "<actor>"}}}`, re-read when the file changes.
    A missing or damaged file means every project is monitored (a damaged one says so once on stderr)."""

    VERSION = 1

    def __init__(self):
        self._lock = threading.Lock()
        self._key = None
        self._off = {}

    @staticmethod
    def path():
        return _state_file("monitor.json")

    def _read(self, path):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            off = data.get("off") if isinstance(data, dict) else None
            if not isinstance(off, dict):
                raise ValueError("no off object")
            return {k: v if isinstance(v, dict) else {} for k, v in off.items() if isinstance(k, str) and ID_RE.match(k)}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, UnicodeDecodeError):
            sys.stderr.write("loopster web: monitor.json in the web state directory is damaged; every project is "
                             "monitored until it is written again\n")
            return {}

    def off(self):
        """{platform id: {t, by}} of the projects whose monitoring is off."""
        path = self.path()
        try:
            st = os.stat(path)
            key = (path, st.st_mtime_ns, st.st_size, st.st_ino)
        except OSError:
            key = (path, None)
        with self._lock:
            if key != self._key:
                self._key, self._off = key, ({} if key[1] is None else self._read(path))
            return self._off

    def is_on(self, pid):
        return pid not in self.off()

    def set(self, pid, on, actor, name):
        """Turn monitoring of PID on or off: atomic 0600 write, one audit line in monitor.log."""
        path = self.path()
        with self._lock:
            off = dict(self._read(path)) if os.path.exists(path) else {}
            if on:
                off.pop(pid, None)
            else:
                off[pid] = {"t": int(time.time()), "by": actor}
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            write_private(path, _json({"version": self.VERSION, "off": off}) + "\n")
            self._key = None
        try:
            tokens_mod().log_event(_state_file("monitor.log"), "%s %s %s %s" % (
                actor, pid, re.sub(r"\s+", "_", name)[:120], "on" if on else "off"))
        except (OSError, ValueError):
            pass


class Registry:
    """Platforms by id. `roots` (tests, --root) fixes the list; otherwise discovery (PLAN § 4) runs at most
    once per 10 s. `monitor` holds the projects whose monitoring is off (OWNER-UX § 6c.2 D): `get` refuses them
    (MonitoringOff) and `monitored()` leaves them out, so nothing of their loop is read."""

    def __init__(self, roots=None):
        self.fixed = [os.path.realpath(r) for r in roots] if roots else None
        self.platforms = {}
        self._at = 0
        self._lock = threading.Lock()
        self.monitor = Monitor()
        self.warnings = Warnings(self)  # OWNER-UX § 6k.2 (4.5 S009k)
        self.overview = OverviewCache()  # FEATURES § 19.2 (4.8 S008)

    def is_monitored(self, pid):
        return self.monitor.is_on(pid)

    def monitored(self, force=False):
        """The monitored platforms by id: what every path that reads a platform iterates over."""
        off = self.monitor.off()
        return {pid: p for pid, p in self.refresh(force).items() if pid not in off}

    def set_monitored(self, pid, on, actor):
        """POST /api/monitor: store the switch, then drop the project's caches (a fresh Platform reads its loop
        anew once monitored; a watched one's streams end when it is turned off)."""
        plat = self.get(pid, any_state=True)
        self.monitor.set(pid, on, actor, plat.name)
        if not on:  # § 19.2: an unmonitored project's overview cache is deleted (rebuilt when turned on)
            self.overview.forget(pid)
        with self._lock:
            Hub.drop_clients(plat)
            if self.platforms.get(pid) is plat:
                self.platforms[pid] = Platform(plat.root, plat.found)
                self.platforms[pid].warn_source = self.warnings.summary
                self.platforms[pid].overview_rows = self.overview_rows
        return on

    def discover(self):
        off = self.monitor.off()

        def known(root):  # an unmonitored root is listed without a look at its loop
            return platform_id(root) in off or is_platform(root)

        if self.fixed is not None:
            return {r: ["arg"] for r in self.fixed if known(r)}
        found = {}

        def add(root, how):
            if known(os.path.realpath(root)):
                found.setdefault(os.path.realpath(root), set()).add(how)

        if os_compat.IS_WINDOWS:  # no tmux or crontab: the autostart scheduled tasks name their roots
            for root in task_roots(_run(["powershell", "-NoProfile", "-NonInteractive", "-Command", TASKS_PS])):
                add(root, "task")
        else:
            for root in tmux_roots(_run(["tmux", "list-sessions", "-F", "#{session_name}\t#{session_path}"])):
                add(root, "tmux")
            for root in cron_roots(_run(["crontab", "-l"])):
                add(root, "cron")
        exts = (".sh", ".ps1") if os_compat.IS_WINDOWS else (".sh",)
        olds = ("loop", ("run_loop", "runner"))  # 4.x loop/ read until it migrates  names: old
        scripts = [(folder, name + e) for folder, names in (("loopster", ("runner",)), olds)
                   for name in names for e in exts]
        for base in config.web_roots():
            for pat in ("*", os.path.join("*", "*")):
                for folder, script in scripts:
                    for rl in sorted(glob.glob(os.path.join(base, pat, folder, script))):
                        add(os.path.dirname(os.path.dirname(rl)), "scan")
        return {r: sorted(h) for r, h in found.items()}

    def refresh(self, force=False):
        with self._lock:
            if not force and self.platforms and time.time() - self._at < DISCOVER_EVERY:
                return self.platforms
            plats = {pid: p for pid, p in self.platforms.items() if p.watch.clients}  # kept while watched
            for root, how in self.discover().items():
                pid = platform_id(root)
                old = self.platforms.get(pid)
                if old is not None and old.root == root:
                    old.found = sorted(set(how))
                    plats[pid] = old
                else:
                    plats[pid] = Platform(root, sorted(set(how)))
                plats[pid].warn_source = self.warnings.summary
                plats[pid].overview_rows = self.overview_rows
            self.platforms, self._at = plats, time.time()
            return plats

    def overview_rows(self, plat):
        """FEATURES § 19.3: {providers, models, accounts, people} of PLAT over all its history (the § 19.2 row
        objects), from the same aggregate as /api/overview; accounts only those this project used."""
        ov = overview_mod()
        f = ov.parse_query({"range": "all", "server": "local", "project": plat.id}, int(time.time()))
        src = self.overview.aggregate(plat)
        pinfo = ov.people_info([plat.loop], state_dir(), f["since"], f["until"], project_only=True)
        r = ov.rows([("local", plat.id, plat.name, src)], overview_accounts(), pinfo, f)
        r["accounts"] = [a for a in r["accounts"] if a.get("attempts")]
        return r

    def get(self, pid, any_state=False):
        """The platform PID; MonitoringOff when its monitoring is off (unless ANY_STATE: POST /api/monitor)."""
        if not isinstance(pid, str) or not ID_RE.match(pid):
            raise NotFound("unknown platform")
        p = self.platforms.get(pid) or self.refresh(force=pid not in self.platforms).get(pid)
        if p is None:
            raise NotFound("unknown platform")
        if not any_state and not self.is_monitored(pid):
            raise MonitoringOff()
        return p


def platform_row(registry, plat, locks=None):
    """The /api/platforms row: an unmonitored project is only {id, name, monitored: false} (nothing read)."""
    if not registry.is_monitored(plat.id):
        return {"id": plat.id, "name": plat.name, "monitored": False}  # its P2 row is in /api/warnings only
    row = dict(plat.summary(locks), monitored=True, warnings=registry.warnings.summary(plat.id, own=True))
    # the logo body (LOGO-HEALTH.md § 2): after summary(), which fills the caches inline without the worker
    row["runner_stopped"], row["machine_health"] = registry.warnings.logo_health(plat.id)
    return row


def platform_rows(registry, plats=None):
    plats = registry.refresh() if plats is None else plats
    locks = _proc_lock_keys()
    return [platform_row(registry, p, locks) for p in sorted(plats.values(), key=lambda p: p.name)]


def _logo_stop(st):
    """A P9 fact (health.runner_state) as the logo body's {cause, text, since}; None when the runner is fine."""
    if not isinstance(st, dict):
        return None
    since = st.get("last_seen")
    return {"cause": str(st.get("cause") or ""), "text": str(st.get("cause_text") or ""),
            "since": int(since) if isinstance(since, (int, float)) and not isinstance(since, bool) else None}


# ---- warnings (OWNER-UX § 6k.2; 4.5 S009k) -------------------------------------------------------------------
WARN_TTL = 30          # a project's warnings are recomputed at most every 30 s while its files stay the same
WARN_SLOW_TTL = 60     # `git status` and `knowledge stale` at most once a minute per project
MACHINE_TTL = 30       # the machine's load, memory and disk figures are read at most every 30 s (HEALTH.md § 3)
WARN_MIN_GAP = 2.0     # the warnings worker rests at least 2 s between passes; kicks meanwhile fold into one pass
WARN_SETTINGS = ("LOOPSTER_WARN_TIME_PCT", "LOOPSTER_WARN_TOKENS_PCT")   # per project; the usage level is machine policy
BUDGET_KEYS = ("LOOPSTER_PROGRAM_TOKEN_BUDGET", "LOOPSTER_PROGRAM_COST_BUDGET", "LOOPSTER_DAY_TOKEN_CAP", "LOOPSTER_DAY_COST_CAP")


def warns_mod():
    return _engine("warns")


_WARN_USAGE_MIGRATED = []


def warn_usage_pct():
    """The machine's plan-usage warning level (4.5 S009t): the policy key warn_usage_pct, else 90. The first call
    of this server also moves a LOOPSTER_WARN_USAGE_PCT of the machine config.env into the policy, once."""
    try:
        C = kit_controls()
    except Exception:  # noqa: BLE001 — no kit controls.py next to the server: the default
        return warns_mod().USAGE_PCT_DEFAULT
    if not _WARN_USAGE_MIGRATED:
        _WARN_USAGE_MIGRATED.append(True)
        try:
            line = C.migrate_warn_usage(None)
            if line:
                sys.stderr.write("loopster web: policy: %s\n" % line)
        except Exception:  # noqa: BLE001
            pass
    return C.warn_usage_pct()


def action_help():
    """The ⓘ records of the runner actions, requests, presets and policy keys (OWNER-UX § 6b, 4.6 S002): the kit's
    controls.ACTION_HELP next to this server, {name: {kind, what, when, effect, default, range, example, caution}};
    {} without one. The settings' records come with the catalogue."""
    try:
        C = kit_controls()
        return {n: {f: str(r.get(f) or "") for f in ("kind",) + tuple(C.HELP_FIELDS)} for n, r in C.ACTION_HELP.items()}
    except Exception:  # noqa: BLE001 — an older kit without the records: the page shows its own table only
        return {}


def setting_help():
    """The ⓘ records of the settings in this server's kit catalogue, {key: {what, …, caution}}: the tips of a
    platform whose installed kit is older than its records (4.6 S002); {} without a kit controls.py."""
    try:
        C = kit_controls()
        return {k: {f: str((s.get("help") or {}).get(f) or "") for f in C.HELP_FIELDS}
                for k, s in C.CATALOGUE.items() if isinstance(s.get("help"), dict)}
    except Exception:  # noqa: BLE001
        return {}


class OwnerQueueSeen:
    """R3's seen marks (OWNER-UX § 6k.2): `$LOOPSTER_WEB_STATE/owner-queue-seen.json` =
    {"version": 1, "seen": {"<platform id>": {"lines", "hash", "t"}}}; never in a loop. A damaged file = no marks."""

    def __init__(self):
        self._lock = threading.Lock()

    @staticmethod
    def path():
        return _state_file("owner-queue-seen.json")

    def read(self):
        try:
            with open(self.path(), encoding="utf-8") as f:
                data = json.load(f)
            seen = data.get("seen") if isinstance(data, dict) else None
            return {k: v for k, v in (seen or {}).items() if isinstance(v, dict)} if isinstance(seen, dict) else {}
        except (OSError, ValueError, UnicodeDecodeError):
            return {}

    def key(self):
        return _stat_key(self.path())

    def mark(self, pid, lines):
        with self._lock:
            seen = self.read()
            seen[pid] = {"lines": len(lines), "hash": warns_mod().line_hash(lines[-1]) if lines else "",
                         "t": int(time.time())}
            os.makedirs(os.path.dirname(self.path()), mode=0o700, exist_ok=True)
            write_private(self.path(), _json({"version": 1, "seen": seen}) + "\n")
        return seen[pid]


class HubMarks:
    """A hub's own marks for another machine's projects (HUB-REMOTE § 3.2, last row): the monitoring switch and the
    owner-queue "seen" mark per `<machine>/<project>` in `$LOOPSTER_WEB_STATE/hub-marks.json` =
    {"version": 1, "monitor_off": {key: {t, by}}, "seen": {key: {t}}}. Nothing is sent to the machine; this
    machine's own monitor.json and owner-queue-seen.json are not touched. A damaged file = no marks."""

    def __init__(self):
        self._lock = threading.Lock()

    @staticmethod
    def path():
        return _state_file("hub-marks.json")

    @staticmethod
    def key(host, pid):
        return "%s/%s" % (host, pid)

    def read(self):
        try:
            with open(self.path(), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError, UnicodeDecodeError):
            return {"monitor_off": {}, "seen": {}}
        data = data if isinstance(data, dict) else {}
        return {k: {n: v for n, v in data[k].items() if isinstance(n, str) and isinstance(v, dict)}
                if isinstance(data.get(k), dict) else {} for k in ("monitor_off", "seen")}

    def _write(self, change):
        with self._lock:
            data = self.read()
            out = change(data)
            os.makedirs(os.path.dirname(self.path()), mode=0o700, exist_ok=True)
            write_private(self.path(), _json(dict(data, version=1)) + "\n")
        return out

    def set_monitored(self, host, pid, on, actor):
        def change(data):
            if on:
                data["monitor_off"].pop(self.key(host, pid), None)
            else:
                data["monitor_off"][self.key(host, pid)] = {"t": int(time.time()), "by": actor}
            return on
        return self._write(change)

    def mark_seen(self, host, pid):
        def change(data):
            data["seen"][self.key(host, pid)] = {"t": int(time.time())}
            return data["seen"][self.key(host, pid)]
        return self._write(change)

    def view(self, host):
        """{project id: {monitored: false?, seen: {t}?}} of HOST's projects that carry a mark."""
        data, out, pre = self.read(), {}, host + "/"
        for kind, name in (("monitor_off", "monitored"), ("seen", "seen")):
            for k, v in data[kind].items():
                if k.startswith(pre):
                    out.setdefault(k[len(pre):], {})[name] = False if name == "monitored" else v
        return out


class Warnings:
    """The warnings of every monitored project, the account and the machine (OWNER-UX § 6k.2): facts gathered
    read-only from what Loopster records, turned into records by the kit's engine/warns.py. Per-project results
    are cached by the project's file versions (WARN_TTL); `since` falls back to the first time this server saw a
    warning (memory only). Nothing is written into any loop."""

    def __init__(self, registry):
        self.registry = registry
        self.server = None              # make_server sets it: the hub poller and the token store
        self.seen = OwnerQueueSeen()
        self._lock = threading.Lock()
        self._first = {}                # warning id -> first seen (epoch)
        self._proj = {}                 # pid -> (key, time, records)
        self._slow = {}                 # (pid, what) -> (time, value)
        self._lint = {}                 # path -> ((mtime_ns, size, inode, ladder), codes)
        self._acct = (0, None, None)   # (built at, records, the usage warning level they were built with)
        self._stopped = {}              # pid -> this project's P9 fact for the logo body (LOGO-HEALTH.md § 2)
        self._mhealth = None            # {busy, disk_low} from the last account records (A8, A6), None before
        self.background = False        # make_server: requests read the worker's last result (4.11 S006)
        self._wake = threading.Event()
        self._worker = None
        self._stop = False
        self._busy = False
        self._halt = threading.Event()  # close(): ends the rest between passes at once
        self._last_end = None           # monotonic end of the last pass (WARN_MIN_GAP counts from it)
        self.passes = 0                 # finished worker passes (tests)
        self._machine = (None, None)    # (monotonic read time, this machine's facts) — 4.11 S015
        self.machine_reader = health.machine_facts   # tests replace it

    # ---- the background worker (4.11 S006) ----------------------------------------------------------------
    def _kick(self):
        """Ask the worker for a pass (it starts on the first ask); never waits for it."""
        if self._stop:
            return
        with self._lock:
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._work, name="loopster-warnings", daemon=True)
                self._worker.start()
        self._wake.set()

    def _work(self):
        while not self._stop:
            self._wake.wait()
            if self._last_end is not None:     # rest WARN_MIN_GAP after a pass (4.11 S008a); `_wake` stays set,
                rest = WARN_MIN_GAP - (time.monotonic() - self._last_end)  # so kicks fold and idle() waits
                if rest > 0:
                    self._halt.wait(rest)
            self._busy = True
            self._wake.clear()
            if self._stop:
                break
            try:
                self.refresh_all()
            except Exception as e:  # noqa: BLE001 — the worker never dies on a damaged loop
                sys.stderr.write("loopster web: warnings worker: %s\n" % type(e).__name__)
            finally:
                self._last_end = time.monotonic()
                self.passes += 1
                self._busy = False

    def idle(self, timeout=30.0):
        """Wait until no pass runs or is asked for (tests); True when idle."""
        end = time.monotonic() + timeout
        while self._wake.is_set() or self._busy:
            if time.monotonic() > end:
                return False
            time.sleep(0.01)
        return True

    def close(self):
        """Stop the worker (the server is closing)."""
        self._stop = True
        self._halt.set()
        self._wake.set()

    def refresh_all(self, now=None):
        """One worker pass: the account kinds and every monitored project's records, each recomputed only when
        its files changed or WARN_TTL passed (the slow commands keep WARN_SLOW_TTL)."""
        now = int(time.time()) if now is None else int(now)
        reg = self.registry
        allp = reg.refresh()
        off = reg.monitor.off()
        mon = {k: p for k, p in allp.items() if k not in off}
        self.account(list(mon.values()), now)
        kit_installed = dump_kit_version()
        seen = self.seen.read()
        for k, p in sorted(mon.items()):
            if self._stop:
                return
            if not reg.is_monitored(k):  # switched off during this pass: nothing more of its loop is read
                continue
            self.project(p, now, kit_installed, seen)

    # ---- facts -------------------------------------------------------------------------------------------
    def _slow_fact(self, pid, what, fn):
        t, v = self._slow.get((pid, what), (0, None))
        if time.time() - t < WARN_SLOW_TTL and (pid, what) in self._slow:
            return v
        try:
            v = fn()
        except Exception:  # noqa: BLE001 — a fact that cannot be read gives no warning
            v = None
        self._slow[(pid, what)] = (time.time(), v)
        return v

    @staticmethod
    def _mtime(path):
        try:
            return int(os.stat(path).st_mtime)
        except OSError:
            return None

    @staticmethod
    def _values(plat, st):
        """The project's effective values of the warning settings, the budgets and LOOPSTER_TZ (models.conf, then
        the controls overlay)."""
        vals = {}
        for k in WARN_SETTINGS + BUDGET_KEYS + ("LOOPSTER_TZ",):
            v = S._conf(plat.loop, k)
            if v not in (None, ""):
                vals[k] = v
        ov = ((st or {}).get("controls") or {}).get("overlay") or {}
        vals.update({k: v for k, v in ov.items() if k in vals or k in WARN_SETTINGS + BUDGET_KEYS + ("LOOPSTER_TZ",)})
        return vals

    def _git_dirty(self, plat):
        r = subprocess.run(["git", "-C", plat.root, "status", "--porcelain", "--untracked-files=normal"],
                           capture_output=True, text=True, errors="replace", timeout=5, stdin=subprocess.DEVNULL,
                           env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
        if r.returncode != 0:
            return None
        out = []
        for line in r.stdout.splitlines():
            p = line[3:].split(" -> ")[-1].strip().strip('"')
            if p:
                out.append(p)
        return out

    @staticmethod
    def _lines(path):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                return [l.strip() for l in f.read().splitlines() if l.strip()]
        except OSError:
            return None

    def _budgets(self, plat, program, vals, now):
        lm = model.lm
        p_tok, p_cost = lm.parse_count(vals.get("LOOPSTER_PROGRAM_TOKEN_BUDGET")), lm._num(vals.get("LOOPSTER_PROGRAM_COST_BUDGET"))
        d_tok, d_cost = lm.parse_count(vals.get("LOOPSTER_DAY_TOKEN_CAP")), lm._num(vals.get("LOOPSTER_DAY_COST_CAP"))
        out = []
        if (p_tok or p_cost) and program:   # the same sums as metrics.guard_check
            mine = [r for r in lm.load_records([os.path.join(plat.loop, "metrics.jsonl")]) if r.get("program") == program]
            if p_tok:
                out.append({"key": "LOOPSTER_PROGRAM_TOKEN_BUDGET", "used": sum(lm._tok(r) for r in mine), "limit": p_tok})
            if p_cost:
                out.append({"key": "LOOPSTER_PROGRAM_COST_BUDGET", "used": sum(lm._cost(r) for r in mine), "limit": p_cost})
        if d_tok or d_cost:
            day = [r for r in lm.load_records(lm.history_files(plat.loop))
                   if isinstance(r.get("ended"), int) and now - lm.DAY < r["ended"] <= now]
            if d_tok:
                out.append({"key": "LOOPSTER_DAY_TOKEN_CAP", "used": sum(lm._tok(r) for r in day), "limit": d_tok})
            if d_cost:
                out.append({"key": "LOOPSTER_DAY_COST_CAP", "used": sum(lm._cost(r) for r in day), "limit": d_cost})
        return out

    def _lint_codes(self, path, ladder):
        """plan_lint's W codes of one program file, linted once per file version and ladder (4.11 S005)."""
        try:
            s = os.stat(path)
        except OSError:
            self._lint.pop(path, None)
            return None
        fp = (s.st_mtime_ns, s.st_size, s.st_ino, _json(ladder))
        hit = self._lint.get(path)
        if hit and hit[0] == fp:
            return hit[1]
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                res = _engine("plan_lint").lint(f.read(), ladder=ladder)
            codes = [w.get("id") for w in res.get("warnings") or () if str(w.get("id", "")).startswith("W")]
        except Exception:  # noqa: BLE001
            codes = None
        self._lint[path] = (fp, codes)
        return codes

    def _knowledge(self, plat):
        k = _engine("knowledge")
        kn = k.load(plat.root)
        if kn is None:
            return None
        rows = k.stale_rows(plat.root, kn.entries)
        return {"count": len(rows), "anchors": [r["anchor"] for r in rows]}

    def project_facts(self, plat, now, kit_installed, seen):
        """(P facts, S facts, R facts) of one monitored project."""
        L, sd = plat.loop, os.path.join(plat.loop, ".state")
        active = plat.runner_active()
        st = plat.shared_status(active)  # the snapshot's collect(), not a second one (4.11 S005)
        proj = {"id": plat.id, "name": plat.name}
        vals = self._values(plat, st)
        sets = {k: vals[k] for k in WARN_SETTINGS if k in vals}
        tz = vals.get("LOOPSTER_TZ") or ""
        archived = bool(st.get("archived")) or not st
        pending = 0 if archived else st.get("remaining_steps")
        running = [c for c in (st.get("running") or []) if c.get("id")]
        hold = S.read_kv(os.path.join(sd, "owner_hold"))
        qdir = os.path.join(L, "queue")
        queue = None
        if os.path.isdir(qdir):
            queue = [{"slug": n[:-3], "held": False} for n in sorted(os.listdir(qdir)) if n.endswith(".md")]
            hdir = os.path.join(qdir, "held")
            if os.path.isdir(hdir):
                queue += [{"slug": n[:-3], "held": True} for n in sorted(os.listdir(hdir)) if n.endswith(".md")]
        try:
            rules = [r for r in _engine("scheduled").read(L).get("rules") or [] if r.get("state") == "pending"]
        except Exception:  # noqa: BLE001 — no or broken schedule file: no P6
            rules = None
        w = S.read_kv(os.path.join(sd, "wait")) if active else None
        try:
            stopped = health.runner_state(L, active=bool(active))   # P9 (4.11 S015)
        except Exception:  # noqa: BLE001
            stopped = None
        pf = {"project": proj, "monitored": True, "pending": pending, "alive": active, "runner_stopped": stopped,
              "step": running[0]["id"] if running else None, "wait": (w or {}).get("kind"),
              "stop_flag": self._mtime(os.path.join(plat.git_dir(), "loop-stop")),
              "hold": dict(hold, t=self._mtime(os.path.join(sd, "owner_hold"))) if hold is not None else None,
              "stop_after": self._mtime(os.path.join(sd, "owner_stop_after_program")),
              "queue": queue, "last_line_t": self._mtime(aliases.log_path(L)),
              "autostart": st.get("autostart"), "kit_version": kit_gate(L)[0], "kit_installed": kit_installed,
              "schedule": rules, "running": bool(running),
              "dirty": self._slow_fact(plat.id, "git", lambda: self._git_dirty(plat)),
              "baseline_dirty": self._lines(os.path.join(sd, "baseline.dirty")) if running else None,
              "budgets": self._budgets(plat, None if archived else st.get("program"), vals, now),
              "settings": sets, "tz": tz}
        if pf["queue"] is None:
            pf.pop("queue")
        # the step kinds: tags straight from TASKS.md (a step without `est:`/`tok:` gets no S1/S2)
        steps = {}
        try:
            steps = {s["id"]: s for s in S.parse_tasks(os.path.join(L, "TASKS.md"))[1]}
        except (OSError, ValueError, TypeError):
            pass
        lm = model.lm
        rows = []
        for c in running:
            tag = (steps.get(c["id"]) or {}).get("tag") or {}
            rows.append({"id": c["id"], "attempt": c.get("attempt"), "started": c.get("started"),
                         "est_secs": lm.parse_duration(tag.get("est")) if tag.get("est") else None,
                         "est_tokens": lm.parse_tokens(tag.get("tok")) if tag.get("tok") else None,
                         "tokens": c.get("tokens_so_far"), "rung": c.get("rung"),
                         "tag_rung": tag.get("rung") or c.get("base_rung"), "fallback": c.get("fallback")})
        done_tok = done_exp = 0
        for s in steps.values():
            tag = s.get("tag") or {}
            if s.get("done") and tag.get("tok"):
                row = next((d for d in st.get("done_steps") or [] if d.get("id") == s["id"]), None)
                if row and row.get("tokens"):
                    done_tok += row["tokens"]
                    done_exp += lm.parse_tokens(tag["tok"]) or 0
        sf = {"project": proj, "settings": sets, "ladder": S.ladder(L), "running": rows,
              "done": {"tokens": done_tok, "expected": done_exp} if done_exp and not archived else None}
        # plan and records
        brief = os.path.join(sd, "brief-stale")
        btext = None
        try:
            with open(brief, encoding="utf-8", errors="replace") as f:
                btext = f.read(20000)
        except OSError:
            pass
        lint = []
        ladder = S.ladder(L)
        progs = [("active", os.path.join(L, "TASKS.md"))] if not archived else []
        if os.path.isdir(qdir):
            progs += [(re.sub(r"^\d{8,}-", "", n[:-3]), os.path.join(qdir, n))  # <stamp>-<slug>.md
                      for n in sorted(os.listdir(qdir)) if n.endswith(".md")]
        for name, path in progs:
            codes = self._lint_codes(path, ladder)
            if codes:
                lint.append({"program": (st.get("program") or name) if name == "active" else name, "codes": codes})
        oq = model.owner_queue(L)
        rf = {"project": proj,
              "brief_stale": {"text": btext, "t": self._mtime(brief)} if btext is not None else None,
              "knowledge_stale": self._slow_fact(plat.id, "knowledge", lambda: self._knowledge(plat)),
              "lint": lint, "owner_queue": {"lines": oq, "seen": seen.get(plat.id)}}
        return pf, sf, rf

    def account_facts(self, plats, now):
        facts = {"plan": D.read_plan_usage(), "tz": config.display_tz(warn=False),
                 "warn_usage_pct": warn_usage_pct()}   # A1/A3: the machine policy's level (4.5 S009t)
        try:
            acc = accounts_mod()
            r = acc.read()
            facts["accounts"] = [{"label": a["label"], "usage": acc.plan_usage(a["label"], acc.kit_home())}
                                 for a in r["accounts"] if not a.get("default")]
            facts["account_errors"] = [str(e) for e in r["errors"]]
        except Exception:  # noqa: BLE001 — no accounts module or file: no A3
            pass
        poller = getattr(self.server, "hub_poller", None)
        if poller is not None:  # the poller's cache only: never a poll from here
            try:
                facts["hosts"] = [{"name": k[0], "error": e.get("error"), "error_at": None, "fails": e.get("fails")}
                                  for k, e in sorted(dict(poller.cache).items()) if k[1] == "summary"]
            except Exception:  # noqa: BLE001
                pass
        auth = getattr(self.server, "auth", None)
        if auth is not None and auth.store is not None:
            try:
                facts["tokens"] = [{"id": t.get("id"), "label": t.get("label"), "expires": t.get("expires"),
                                    "revoked": t.get("revoked")} for t in auth.store.list(now)]
            except Exception:  # noqa: BLE001
                pass
        disks = {}
        for p in plats:
            try:
                u = shutil_disk_usage(p.root)
                dev = os.stat(p.root).st_dev
            except OSError:
                continue
            mn = model.lm._num(S._conf(p.loop, "LOOPSTER_MIN_FREE_MB")) or 2048
            d = disks.setdefault(dev, {"mount": _mount_of(p.root), "free_mb": u.free // (1 << 20),
                                       "min_free_mb": mn, "projects": []})
            d["min_free_mb"] = max(d["min_free_mb"], mn)
            d["projects"].append(p.name)
        facts["disks"] = list(disks.values())
        facts["machine"] = self.machine_facts(plats)            # A8 (4.11 S015): cached, read in the worker only
        facts["machine_policy"] = health._policy()
        facts["web_last_stop"] = self._web_last_stop()           # A9
        return facts

    # ---- health (4.11 S015, HEALTH.md § 3) --------------------------------------------------------------------
    def machine_facts(self, plats):
        """This machine's figures, read at most every MACHINE_TTL (None when they cannot be read)."""
        t, facts = self._machine
        if t is not None and time.monotonic() - t < MACHINE_TTL:
            return facts
        try:
            facts = self.machine_reader([p.root for p in plats], quick=True)
        except Exception:  # noqa: BLE001 — a reader that fails gives no figures and no A8
            facts = None
        self._machine = (time.monotonic(), facts)
        return facts

    def machine_view(self):
        """The last figures the worker read, for the Overview's Machine line; never reads anything."""
        facts = self._machine[1]
        if not isinstance(facts, dict):
            return None
        keys = ("load_per_cpu", "cpu_pressure", "cpu_busy", "mem_free_pct", "read_at")
        out = {k: facts[k] for k in keys if isinstance(facts.get(k), (int, float)) and not isinstance(facts.get(k), bool)}
        free = [d.get("free_mb") for d in facts.get("disks") or () if isinstance(d, dict)
                and isinstance(d.get("free_mb"), (int, float))]
        if free:
            out["disk_free_mb"] = min(free)
        return out

    @staticmethod
    def _web_last_stop():
        try:
            with open(_state_file(health.WEB_LAST_STOP), encoding="utf-8") as f:
                d = json.loads(f.read(4000))
            return d if isinstance(d, dict) else None
        except (OSError, ValueError):
            return None

    # ---- records -----------------------------------------------------------------------------------------
    def _since(self, recs, now):
        with self._lock:
            for r in recs:
                first = self._first.setdefault(r["id"], now)
                if r.get("since") is None:
                    r["since"] = first
        return recs

    @staticmethod
    def _project_key(plat, kit_installed, seen):
        """What a project's records depend on besides time (stat calls and small reads only)."""
        return (plat.tree_version(), "|".join(sorted("%s=%s" % kv for kv in plat.controls_keys().items())),
                kit_installed, _json(seen.get(plat.id)), _stat_key(os.path.join(plat.loop, ".state", "brief-stale")),
                _stat_key(os.path.join(plat.loop, "queue")))

    def project(self, plat, now, kit_installed, seen):
        key = self._project_key(plat, kit_installed, seen)
        hit = self._proj.get(plat.id)
        if hit and hit[0] == key and now - hit[1] < WARN_TTL:
            return hit[2]
        W = warns_mod()
        try:
            pf, sf, rf = self.project_facts(plat, now, kit_installed, seen)
            self._stopped[plat.id] = _logo_stop(pf.get("runner_stopped"))
            recs = W.project_kinds(pf, now) + W.step_kinds(sf, now) + W.record_kinds(rf, now)
        except Exception as e:  # noqa: BLE001 — a damaged loop never fails the list
            sys.stderr.write("loopster web: warnings of %s could not be built: %s\n" % (plat.name, type(e).__name__))
            recs = []
            self._stopped.pop(plat.id, None)
        self._proj[plat.id] = (key, now, recs)
        return recs

    def account(self, plats, now):
        t, recs, lvl = self._acct
        level = warn_usage_pct()          # a changed machine level rebuilds at once (4.5 S009t)
        if recs is not None and now - t < WARN_TTL and lvl == level:
            return recs
        try:
            recs = warns_mod().account_kinds(self.account_facts(plats, now), now)
            kinds = {r.get("kind") for r in recs}
            self._mhealth = {"busy": "A8" in kinds, "disk_low": "A6" in kinds}
        except Exception as e:  # noqa: BLE001
            sys.stderr.write("loopster web: account warnings could not be built: %s\n" % type(e).__name__)
            recs = []
            self._mhealth = None
        self._acct = (now, recs, level)
        return recs

    def answer(self, pid=None, principal=None, now=None):
        """(records, loading): every warning (or PID's plus the account and machine kinds), ordered, with the read
        rules of § 6k.2 applied for PRINCIPAL (None = no token). In background mode (the server) nothing slow runs
        here: the records are the worker's last finished ones, LOADING is True while a part has none yet or its
        files changed since, and the worker is asked for a pass."""
        now = int(time.time()) if now is None else int(now)
        W = warns_mod()
        reg = self.registry
        allp = reg.refresh()
        off = reg.monitor.off()
        mon = {k: p for k, p in allp.items() if k not in off}
        if pid is not None:
            if pid not in allp:
                raise NotFound("unknown platform")
            if pid in off:
                return self._since(W.unmonitored({pid: off[pid]}, {pid: allp[pid].name}, now), now), False
        names = {k: p.name for k, p in allp.items()}
        bg, loading = self.background, False
        if bg:
            _t, acct, lvl = self._acct
            loading = acct is None or lvl != warn_usage_pct()
            recs = list(acct or ())
        else:
            recs = list(self.account(list(mon.values()), now))
        recs += W.unmonitored({k: v for k, v in off.items() if k in allp and (pid is None or k == pid)}, names, now)
        kit_installed = dump_kit_version()
        seen = self.seen.read()
        for k, p in sorted(mon.items()):
            if pid is None or k == pid:
                if not bg:
                    recs += self.project(p, now, kit_installed, seen)
                    continue
                hit = self._proj.get(k)
                if hit is None or hit[0] != self._project_key(p, kit_installed, seen):
                    loading = True
                recs += hit[2] if hit else []
        if bg:
            self._kick()
        recs = [dict(r) for r in self._since(recs, now)]
        return W.order(visible(recs, principal), selected=pid), loading

    def logo_health(self, pid):
        """(runner_stopped, machine_health) for project PID's logo body (LOGO-HEALTH.md § 2), from the stored
        results of the last pass only (never reads anything); None before a pass or after a failed one."""
        mh = self._mhealth
        return self._stopped.get(pid), (dict(mh) if mh is not None else None)

    def build(self, pid=None, principal=None, now=None):
        """The records of answer() (computed here unless in background mode)."""
        return self.answer(pid, principal, now)[0]

    def summary(self, pid=None, principal=None, own=False):
        """{"warn", "info", "sig"}; OWN: only the rows of project PID (the /api/platforms row). While the worker
        has not finished (background mode) also "loading": true, and the sig differs from the finished one, so
        the page fetches the list again once it is ready."""
        try:
            recs, loading = self.answer(pid, principal)
            if own:
                recs = [r for r in recs if (r.get("project") or {}).get("id") == pid]
            s = warns_mod().summary(recs)
            if loading:
                s = dict(s, loading=True, sig="loading:" + s["sig"])
            return s
        except NotFound:
            raise
        except Exception:  # noqa: BLE001
            return {"warn": 0, "info": 0, "sig": ""}


def visible(recs, principal):
    """§ 6k.2 read rules: A3 rows only with sessions.view, A4 only with hub.view, A5 only for the admin."""
    def ok(r):
        k = r.get("kind")
        if k == "A3":
            return principal is not None and principal.holds("sessions.view")
        if k == "A4":
            return principal is not None and principal.holds("hub.view")
        if k == "A5":
            return principal is not None and principal.admin
        return True
    return [r for r in recs if ok(r)]


def shutil_disk_usage(path):
    import shutil
    return shutil.disk_usage(path)


def _mount_of(path):
    p = os.path.realpath(path)
    while not os.path.ismount(p):
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    return p


def write_token(path, token):
    """Write `token` to `path` atomically; the file never exists with a mode wider than 0600."""
    write_private(path, token + "\n", ".token")


def write_private(path, text, tmp_prefix=None):
    """Write TEXT to PATH atomically; the file never exists with a mode wider than 0600 (owner-only ACL on
    Windows)."""
    tmp = os.path.join(os.path.dirname(path), "%s.%d.%d.tmp" % (
        tmp_prefix or "." + os.path.basename(path), os.getpid(), threading.get_ident()))
    try:
        os.unlink(tmp)
    except FileNotFoundError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os_compat.O_BINARY, 0o600)
    try:
        if os_compat.IS_WINDOWS:  # owner-only ACL on the still empty file; a rename keeps it (WINDOWS § 5.2)
            os.close(fd)
            fd = None
            if not restrict_acl(tmp):
                raise OSError("icacls could not restrict %s to the current user" % tmp)
            fd = os.open(tmp, os.O_WRONLY | os.O_TRUNC | os_compat.O_BINARY)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            fd = None
            f.write(text)
        os_compat.replace(tmp, path)
    except BaseException:
        if fd is not None:
            os.close(fd)
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def restrict_acl(path):
    """Windows: only the current user may read or write PATH (inheritance removed, one grant), via icacls."""
    try:
        r = subprocess.run(["icacls", path, "/inheritance:r", "/grant:r", "%s:(R,W)" % os_compat.user_name()],
                           capture_output=True, text=True, errors="replace", timeout=20, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def read_token(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip() or None
    except OSError:
        return None


def new_token():
    return secrets.token_urlsafe(32)


class Principal:
    """Who a request runs as: the admin token (every permission) or one scoped token (its entry, no hash)."""

    def __init__(self, admin, entry=None, actor=None):
        self.admin, self.entry, self.actor = admin, entry, actor

    @property
    def id(self):
        return "admin" if self.admin else self.entry["id"]

    @property
    def label(self):
        return "admin" if self.admin else self.entry["label"]

    def holds(self, perm):
        return self.admin or perm in self.entry["perms"]

    def in_scope(self, perm, platform=None, host=None):
        """(ok, message) for the token's platform or host scope (FEATURES § 13.3 step 5)."""
        if self.admin:
            return True, None
        scope = perms_mod().by_id().get(perm, {}).get("scope")
        if scope == "platform" and platform is not _ANY:
            if self.entry["platforms"] != "*" and platform not in self.entry["platforms"]:
                return False, "token not valid for this project"
        if scope == "host" or (host is not None and scope == "platform"):
            if self.entry["hosts"] != "*" and host not in self.entry["hosts"]:
                return False, "token not valid for this host"
        return True, None


_ANY = object()  # "no particular platform" for a platform permission's scope check


class Auth:
    """The admin token in memory, its file (None = in memory only), the scoped-token store and the bad-token
    lock-out (FEATURES § 13.3)."""

    def __init__(self, token, path=None, clock=time.monotonic, store=None):
        self._token = token
        self.path = path
        self.clock = clock
        self.store = store  # tokens.Store, or None: scoped tokens refused
        self._bad = collections.deque()
        self._locked_until = None
        self._lock = threading.Lock()
        self._said = {}  # tokens.log rate limit: key -> last time (unreadable store, expired, refused)

    def locked(self):
        with self._lock:
            if self._locked_until is None:
                return False
            if self.clock() < self._locked_until:
                return True
            self._locked_until = None
            return False

    def _count_bad(self):
        now = self.clock()
        self._bad.append(now)
        while self._bad and self._bad[0] <= now - BAD_TOKEN_WINDOW:
            self._bad.popleft()
        if len(self._bad) >= BAD_TOKEN_LIMIT:
            self._locked_until = now + LOCKOUT
            self._bad.clear()

    def verify(self, given, count=True):
        """(status, Principal or None): ok, missing, bad (counted toward the lock-out when COUNT), revoked,
        expired, unreadable (tokens.json corrupt: every scoped token refused, the admin token still works)."""
        if given is None:
            return "missing", None
        raw = given.encode("utf-8", "surrogateescape")
        with self._lock:
            if hmac.compare_digest(raw, self._token.encode("utf-8")):
                return "ok", Principal(True, actor=self._admin_actor())
        status, entry = ("bad", None) if self.store is None else self.store.verify(given)
        if status == "ok":
            self.store.touch(entry["id"])
            return "ok", Principal(False, entry, "web:%s:%s" % (entry["id"], entry["label"]))
        if status == "bad" and count:
            with self._lock:
                self._count_bad()
        if status == "unreadable":
            self.say("unreadable", "tokens: tokens.json unreadable; scoped tokens refused",
                     every=None, key2=self.store._stat_key())
        elif status == "expired" and entry:
            self.say("expired " + entry["id"], "expired %s" % entry["id"], every=None)
        return status, None

    def say(self, key, text, every=60, key2=None):
        """One tokens.log line per KEY (and KEY2 change), at most once per EVERY seconds (None = once)."""
        now = time.time()
        with self._lock:
            last = self._said.get(key)
            if last is not None and (last[1] == key2) and (every is None or now - last[0] < every):
                return
            self._said[key] = (now, key2)
        try:
            tokens_mod().log_event(os.path.join(state_dir(), "tokens.log"), text)
        except Exception:
            pass

    def check(self, given):
        """Whether `given` is the admin token; a bad one counts toward the lock-out (older callers)."""
        status, who = self.verify(given)
        return status == "ok" and who.admin

    def _admin_actor(self):
        return "web:admin:" + hashlib.sha256(self._token.encode("utf-8")).hexdigest()[:6]

    def actor(self):
        """The admin's audit actor, `web:admin:<first 6 hex of sha256(token)>` (never the token itself)."""
        with self._lock:
            return self._admin_actor()

    def rotate(self):
        """A new token: written to the file first (when there is one), then swapped in memory."""
        with self._lock:
            token = new_token()
            if self.path:
                write_token(self.path, token)
            self._token = token
            return token


class Handler(BaseHTTPRequestHandler):
    server_version = "loopster-web"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # quiet: the launcher's log keeps errors only
        pass

    # ---- responses ---------------------------------------------------------------------------------------
    def send(self, code, body=b"", ctype="application/json; charset=utf-8", headers=(), api=True):
        gz = (len(body) > GZIP_MIN and "gzip" in (self.headers.get("Accept-Encoding") or "")
              and not ctype.startswith("image/"))  # PNGs are compressed already
        if gz:
            body = gzip.compress(body, 6)
        self.send_response(code)
        for k, v in SECURITY_HEADERS:
            self.send_header(k, v)
        for k, v in headers:
            self.send_header(k, v)
        if api:
            self.send_header("Cache-Control", "no-store")
        if code != 304:
            self.send_header("Content-Type", ctype)
            if gz:
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Vary", "Accept-Encoding")
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD" and code != 304:
            self.wfile.write(body)

    def send_json(self, obj, headers=()):
        self.send(200, json.dumps(obj, separators=(",", ":")).encode(), headers=headers)

    def error(self, code, msg, headers=()):
        self.send(code, json.dumps({"error": msg}).encode(), headers=headers)

    def reject_method(self):
        self.close_connection = True
        self.error(405, "method not allowed", headers=(("Allow", "GET, HEAD"),))

    do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_TRACE = do_CONNECT = reject_method

    def post_error(self, code, msg, field=None):
        self.send(code, json.dumps({"ok": False, "error": msg, "field": field}).encode())

    # ---- tokens and permissions (FEATURES § 13.3) -----------------------------------------------------------
    principal = None  # the Principal of this request once `authenticate` passed
    chat_src = "web"  # the chat log's audit source (RemoteHandler: "hub")

    def actor(self):
        """The audit actor of this request: the token's (`web:admin:<6 hex>`, `web:<id>:<label>`)."""
        return self.principal.actor if self.principal is not None else self.server.auth.actor()

    def deny(self, code, msg, **extra):
        body = {"ok": False, "error": msg, "field": None} if self.command == "POST" else {"error": msg}
        body.update(extra)
        self.send(code, json.dumps(body).encode())
        return False

    def given_token(self):
        tokens = self.headers.get_all("X-Loop-Token") or []
        return tokens[0] if len(tokens) == 1 else None  # none or more than one = no token

    def authenticate(self):
        """§ 13.3 steps 1-3: True with self.principal set; else the 401 (403 read-only, 429 lock-out) is sent."""
        auth = getattr(self.server, "auth", None)
        if auth is None:
            return self.deny(403, "forbidden")
        if auth.locked():
            self.close_connection = True
            return self.deny(429, "too many bad tokens; try again in a minute")
        status, who = auth.verify(self.given_token())
        if status != "ok":
            self.close_connection = True
            return self.deny(401, {"missing": "token needed", "revoked": "token revoked",
                                   "expired": "token expired"}.get(status, "bad token"))
        self.principal = who
        return True

    def optional_principal(self):
        """The Principal of a token sent to a no-token route, or None (nothing counted, nothing refused)."""
        auth = getattr(self.server, "auth", None)
        if auth is None or auth.locked():
            return None
        status, who = auth.verify(self.given_token(), count=False)
        return who if status == "ok" else None

    def need(self, perm, platform=None, host=None):
        """§ 13.3 steps 4-5 for one permission: Forbidden when the token lacks it or is out of scope."""
        who = self.principal
        if who is None:
            raise Forbidden("token needed", perm)
        if perm == "any":
            return
        if not who.holds(perm):
            self.server.auth.say("refused %s %s" % (who.id, perm), "refused %s %s" % (who.id, perm))
            raise Forbidden("needs permission " + perm, perm)
        ok, msg = who.in_scope(perm, platform, host)
        if not ok:
            raise Forbidden(msg, perm)

    def authorize(self, method, path, data):
        """Every permission `request_needs` names; a value that maps to none: the admin goes on to the route
        (its own 400), a scoped token gets the 400 here."""
        needs = request_needs(method, path, data)
        if needs is None:
            return True if self.principal.admin else self.deny(400, "unknown value: no permission matches it")
        for perm, plat, host in needs:
            self.need(perm, plat, host)
        return True

    def do_POST(self):
        """Writes: every check of CONTROLS § 6.6, in order, before the body is parsed."""
        auth = getattr(self.server, "auth", None)
        if urlsplit(self.path).path == HOOK_ROUTE and auth is not None:
            return self.hook_event()
        if urlsplit(self.path).path == CHANNEL_REPLY_ROUTE and auth is not None:
            return self.channel_reply()
        route = POST_ROUTES.get(urlsplit(self.path).path) if auth is not None else None
        if route is None:
            return self.reject_method()
        self.close_connection = True  # until the body has been read
        if not self.host_ok():
            return self.post_error(403, "forbidden host")
        port = self.server.server_address[1]
        origins = self.headers.get_all("Origin") or []
        if len(origins) != 1 or origins[0] not in ("http://127.0.0.1:%d" % port, "http://localhost:%d" % port):
            return self.post_error(403, "forbidden origin")
        ctypes = self.headers.get_all("Content-Type") or []
        if len(ctypes) != 1 or not JSON_CT_RE.match(ctypes[0].strip()):
            return self.post_error(415, "content type must be application/json")
        if self.headers.get_all("Transfer-Encoding"):
            return self.post_error(400, "transfer encoding not allowed")
        lengths = self.headers.get_all("Content-Length") or []
        if not lengths:
            return self.post_error(411, "content length required")
        if len(lengths) != 1 or not re.match(r"^[0-9]{1,9}$", lengths[0].strip()):
            return self.post_error(400, "bad content length")
        n = int(lengths[0])
        limit = DRAFT_POST_MAX if urlsplit(self.path).path in DRAFT_ROUTES or \
            urlsplit(self.path).path == HUB_ACTION_ROUTE else POST_MAX
        if n > limit:
            return self.post_error(413, "body larger than %d bytes" % limit)
        try:
            body = self.rfile.read(n)
        except OSError:
            return
        if len(body) != n:
            return
        self.close_connection = False
        if auth.locked():
            self.close_connection = True
            return self.post_error(429, "too many bad tokens; try again in a minute")
        path = urlsplit(self.path).path
        if path not in POST_NO_TOKEN and not self.authenticate():
            return
        try:
            data = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return self.post_error(400, "body is not valid JSON")
        if not isinstance(data, dict):
            return self.post_error(400, "body must be a JSON object")
        try:
            if path not in POST_NO_TOKEN and not self.authorize("POST", path, data):
                return
            if path not in MONITOR_FREE and _remote_h(data) is None:
                self.check_monitored(_pid(data.get("p")))
            route(self, data)
        except Forbidden as e:
            self.deny(403, str(e), permission=e.perm)
        except BadRequest as e:
            self.post_error(400, str(e), getattr(e, "field", None))
        except MonitoringOff as e:
            self.send(409, json.dumps({"ok": False, "error": str(e), "field": None, "monitored": False}).encode())
        except NotFound as e:
            self.post_error(404, str(e))
        except Conflict as e:
            self.post_error(409, str(e))
        except ChildFailed as e:
            self.post_error(e.code, str(e), e.field)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:  # never leak a trace, a path or a token
            self.post_error(500, "internal error")

    def hook_event(self):
        """POST /api/hooks/event (FEATURES § 12.3): a Claude Code http hook adds one event to memory. No write
        token or Origin (Claude Code sends neither); instead the socket's peer must be loopback and the header
        X-Loopster-Hook must hold the account's secret. Answers `{}` so it never steers Claude."""
        self.close_connection = True
        ev = hookevents_mod()
        if self.client_address[0] not in HOOK_PEERS or not self.host_ok():
            return self.error(403, "forbidden")
        values = self.headers.get_all(ev.HEADER) or []
        label = ev.check_header(values[0]) if len(values) == 1 else None
        if label is None:
            return self.error(403, "forbidden")
        ctypes = self.headers.get_all("Content-Type") or []
        if len(ctypes) != 1 or not JSON_CT_RE.match(ctypes[0].strip()):
            return self.error(415, "content type must be application/json")
        if self.headers.get_all("Transfer-Encoding"):
            return self.error(400, "transfer encoding not allowed")
        lengths = self.headers.get_all("Content-Length") or []
        if not lengths:
            return self.error(411, "content length required")
        if len(lengths) != 1 or not re.match(r"^[0-9]{1,9}$", lengths[0].strip()):
            return self.error(400, "bad content length")
        n = int(lengths[0])
        if n > ev.BODY_MAX:
            return self.error(413, "body larger than %d bytes" % ev.BODY_MAX)
        try:
            body = self.rfile.read(n)
        except OSError:
            return
        if len(body) != n:
            return
        self.close_connection = False
        store = self.server.hook_events
        if not store.allow(label):
            return self.error(429, "too many events")
        try:
            e = store.add(label, json.loads(body.decode("utf-8")))
        except (UnicodeDecodeError, ValueError):
            return self.error(400, "not a hook event")
        try:
            ev.write_event(label, e)   # the ring file too, for the hub (HUB-REMOTE.md § 4.1); best effort
        except Exception:
            pass
        self.send_json({})

    # ---- preview channel into terminal sessions (FEATURES § 12.9) -----------------------------------------
    def channel_session(self):
        """(channels module, channel id) for the channel server's own routes, or None after the error was sent:
        loopback peer, then the policy key (403 OFF while off, queued messages dropped), then the header
        X-Loopster-Channel: <id>:<secret> compared in constant time with the registration file."""
        ch = channels_mod()
        if self.client_address[0] not in HOOK_PEERS or not self.host_ok() or self.server.auth is None:
            self.close_connection = True
            self.error(403, "forbidden")
            return None
        if not ch.on():
            ch.drop_all()
            self.close_connection = True
            self.error(403, ch.OFF)
            return None
        values = self.headers.get_all(ch.HEADER) or []
        cid = ch.check(values[0]) if len(values) == 1 else None
        if cid is None:
            self.close_connection = True
            self.error(403, "forbidden")
            return None
        return ch, cid

    def api_channels(self, q):
        """GET /api/channels (token): the live terminal-session channels and their projects; 403 while off."""
        ch = channels_mod()
        if not ch.on():
            return self.error(403, ch.OFF)
        plats = self.server.registry.monitored()
        out = []
        for c in ch.live():
            proj = next((p.id for p in plats.values() if ch.in_project(c, p.root)), None)
            out.append(dict(c, project=proj))
        self.send_json({"channels": out})

    def api_channel_poll(self, q):
        """GET /api/channel/poll?id=<id>[&wait=<s>]: the long poll of a channel server started by 4.11 (held up
        to 25 s, one open poll per channel; 4.12 servers read their queue file, HUB-REMOTE § 4.2); answers the queued messages and removes them from the queue."""
        got = self.channel_session()
        if got is None:
            return None
        ch, cid = got
        if one(q, "id") not in (None, cid):
            return self.error(403, "forbidden")
        try:
            wait = max(0, min(int(one(q, "wait") or ch.POLL_HOLD), ch.POLL_HOLD))
        except ValueError:
            raise BadRequest("bad wait")
        with self.server.channel_lock:
            if cid in self.server.channel_polls:
                return self.error(409, "a poll is already open for this channel")
            self.server.channel_polls.add(cid)
        try:
            end = time.monotonic() + wait
            while True:
                if not ch.on():
                    ch.drop_all()
                    return self.error(403, ch.OFF)
                msgs = ch.take(cid)
                if msgs or time.monotonic() >= end:
                    break
                time.sleep(CHANNEL_TICK)
        finally:
            with self.server.channel_lock:
                self.server.channel_polls.discard(cid)
        self.send_json({"messages": msgs})

    def channel_reply(self):
        """POST /api/channel/reply {msg_id, text}: the `reply` tool of a terminal session started by 4.11 (4.12
        channel servers write the chat log themselves, HUB-REMOTE § 4.2). No write token or
        Origin; loopback and the channel secret instead. Adds the reply to the chat log of the project the
        message came from (from: session); the text is untrusted (cleaned, capped)."""
        got = self.channel_session()
        if got is None:
            return None
        ch, cid = got
        self.close_connection = True
        ctypes = self.headers.get_all("Content-Type") or []
        if len(ctypes) != 1 or not JSON_CT_RE.match(ctypes[0].strip()):
            return self.error(415, "content type must be application/json")
        if self.headers.get_all("Transfer-Encoding"):
            return self.error(400, "transfer encoding not allowed")
        lengths = self.headers.get_all("Content-Length") or []
        if len(lengths) != 1 or not re.match(r"^[0-9]{1,9}$", lengths[0].strip()):
            return self.error(411, "content length required")
        n = int(lengths[0])
        if n > POST_MAX:
            return self.error(413, "body larger than %d bytes" % POST_MAX)
        try:
            body = self.rfile.read(n)
        except OSError:
            return None
        if len(body) != n:
            return None
        self.close_connection = False
        try:
            data = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return self.error(400, "body is not valid JSON")
        if not isinstance(data, dict):
            return self.error(400, "body must be a JSON object")
        cm = chat_mod()
        try:
            cm.channel_reply(cid, data.get("msg_id"), data.get("text"))
        except cm.ChatError as e:
            return self.error(e.status, str(e))
        self.send_json({"ok": True})

    def api_chat(self, q):
        """GET /api/chat?p= (FEATURES § 12.8; token-only read, the log holds message text): the project's chat
        targets (chat.targets: notes, background, cloud, channel sessions only while on) and its last 50 entries."""
        plat = self.platform(q)
        cm = chat_mod()
        out = cm.targets(plat.root)
        out["log"] = cm.read_log(plat.root, CHAT_LOG_N)
        self.send_json(out)

    def api_chat_post(self, data):
        """POST /api/chat {p, target, text} (token, Origin): chat.send outside any server lock (a bg or cloud
        child can take 60 s); refusals keep their status (400 target/text, 403 channel off, 404 unknown target,
        409 busy, 429 rate). The `/events` `chat` event follows from the log file change."""
        pid, target, text = data.get("p"), data.get("target"), data.get("text")
        if not isinstance(pid, str) or not pid:
            raise BadRequest("missing p")
        if not isinstance(target, str) or not isinstance(text, str):
            raise BadRequest("target and text must be text")
        plats = self.server.registry.refresh()
        if pid not in plats:
            raise NotFound("no project %r on this server" % pid)
        cm = chat_mod()
        try:
            r = cm.send(plats[pid].root, target, text, actor=self.actor(), src=self.chat_src)
        except cm.ChatError as e:
            return self.post_error(getattr(e, "status", 400), str(e))
        self.send_json(r)

    def api_accounts(self, q):
        """GET /api/accounts (FEATURES § 12.1): labels, notes, default flag, plan usage (§ 12.4), config_dir with
        ~ and whether this kit's hooks are installed; reads files only, runs no claude child."""
        self.send_json(accounts_view())

    def api_sessions(self, q):
        """GET /api/sessions[?all=1&account=<a>] (FEATURES § 12.2): every account's sessions, `last_event` joined
        from the in-memory hook events (§ 12.3); an unknown account is a 404."""
        account = one(q, "account") or None
        if account is not None and not ACCOUNT_RE.match(account):
            raise BadRequest("bad account")
        all_ = one(q, "all") in ("1", "true")
        self.send_json(sessions_view(self.server.registry, account, all_, self.server.hook_events))

    def api_session_events(self, q):
        """GET /api/sessions/events?account=&session=: one session's events (§ 12.3), from this server's memory,
        else from the ring file that command hooks and the server write (HUB-REMOTE.md § 4.1; the hub's `get` has
        no memory and reads the file)."""
        ev = hookevents_mod()
        label, sid = one(q, "account"), one(q, "session")
        if not label or not ACCOUNT_RE.match(label) or not sid or not ev.SESSION_RE.match(sid):
            raise BadRequest("account and session required")
        store = self.server.hook_events
        events = store.events(label, sid) if store is not None else []
        if not events:
            events = ev.file_events(label, sid)
        self.send_json({"account": label, "session": sid.lower(), "events": events})

    def api_cloud(self, q):
        """GET /api/cloud (FEATURES § 12.5): the registered cloud sessions with their checked links, the projects
        a New form may pick, and the statement shown before a create; reads files only, runs no claude child."""
        self.send_json(cloud_view(self.server.registry))

    def api_cloud_post(self, data):
        """POST /api/cloud {action: new|add|send|remove} (token): one claude child at a time; audit line
        `cloud <action> <id>` in the project's controls.log (never the task or message text)."""
        cl = cloud_mod()
        action = data.get("action")
        if action not in ("new", "add", "send", "remove"):
            raise BadRequest("action must be new, add, send or remove")
        plats = self.server.registry.monitored()  # OWNER-UX § 6c.2 D: an unmonitored project is not offered

        def project():
            pid = data.get("project")
            if pid in (None, ""):
                return None, None
            if not isinstance(pid, str) or pid not in plats:
                raise NotFound("no project %r on this server" % pid)
            return pid, plats[pid].root

        def text(key):
            v = data.get(key)
            if v is not None and not isinstance(v, str):
                raise BadRequest("%s must be text" % key)
            return v

        try:
            account = text("account") or None
            if action == "new":
                if data.get("confirm") is not True:
                    raise BadRequest("confirm the create: " + cl.STATEMENT)
                pid, root = project()
                if root is None:
                    raise BadRequest("pick the project the cloud session works on")
                r = cl.create(text("task") or "", account=account, root=root, platform=pid)
                cl.audit(root, "new", r["id"] or "-", result="ok" if r["ok"] else "no link", src=self.chat_src)
                out = {"ok": r["ok"], "id": r["id"], "error": r.get("error"), "tail": r.get("tail", [])}
            elif action == "add":
                pid, root = project()
                e = cl.add(text("ref") or "", title=text("title"), account=account, platform=pid)
                cl.audit(root, "add", e["id"], src=self.chat_src)
                out = {"ok": True, "id": e["id"]}
            elif action == "send":
                r = cl.send(text("id") or "", text("message") or "")
                cl.audit(_cloud_root(plats, r["id"]), "send", r["id"], result="ok" if r["ok"] else "error",
                         src=self.chat_src)
                out = r
            else:
                e = cl.remove(text("id") or "")
                cl.audit(plats[e["platform"]].root if e.get("platform") in plats else None, "remove", e["id"],
                         src=self.chat_src)
                out = {"ok": True, "id": e["id"]}
        except cl.NotRegistered as e:
            raise NotFound(str(e))
        except cl.Busy as e:
            raise Conflict(str(e))
        except (cl.RateLimited, cl.ChildError) as e:
            raise ChildFailed(e.code, str(e))
        except cl.CloudError as e:
            raise BadRequest(str(e))
        self.send_json(out)

    def api_token_rotate(self, data):
        self.send_json({"ok": True, "token": self.server.auth.rotate()})

    def token_store(self):
        st = self.server.auth.store
        if st is None:
            raise NotFound("this server has no token store")
        return st

    def api_tokens(self, q):
        """GET /api/tokens (admin.tokens): every scoped token's fields but the hash (FEATURES § 13.6)."""
        T = tokens_mod()
        try:
            names = hosts_conf_names()
            names += [n for n in remembered_machine_names() if n not in names]  # HUB-REMOTE § 1.8
            self.send_json({"tokens": self.token_store().list(), "hosts": names})
        except T.CorruptError as e:
            raise Conflict(str(e))

    def api_token_me(self, q):
        """GET /api/token/me (any valid token): its own label, permissions, scope and expiry; never a secret."""
        who = self.principal
        if who.admin:
            return self.send_json({"admin": True, "label": "admin", "actor": who.actor})
        e = who.entry
        out = {k: e.get(k) for k in ("id", "label", "perms", "platforms", "hosts", "created", "expires")}
        self.send_json(dict(out, admin=False, actor=who.actor))

    def api_permissions(self, q):
        """GET /api/permissions (no token): the catalogue and the presets (§ 13.4, § 13.5)."""
        P = perms_mod()
        maps = {"action": P.ACTION_PERM, "control_op": P.CONTROL_OP_PERM, "policy": P.POLICY_PERM,
                "chat": P.CHAT_PERM, "cloud": P.CLOUD_PERM}  # the page greys out what a scoped token cannot use
        self.send_json({"catalogue": P.catalogue(), "presets": {n: P.preset(n) for n in P.PRESETS}, "maps": maps})

    def api_tokens_post(self, data):
        """POST /api/tokens {action: create|revoke|revoke-all} (admin.tokens). create answers the secret once;
        token events go to <web state>/tokens.log (§ 13.10), never a secret or a hash."""
        T, P, st = tokens_mod(), perms_mod(), self.token_store()
        log = os.path.join(state_dir(), "tokens.log")
        action, by = data.get("action"), self.actor()
        try:
            if action == "create":
                perms = data.get("perms") or []
                if not isinstance(perms, list):
                    raise BadRequest("perms must be a list")
                if data.get("preset") not in (None, ""):
                    perms = P.preset(data.get("preset")) + perms
                entry, secret = st.create(data.get("label"), perms, platforms=data.get("platforms", "*"),
                                          hosts=data.get("hosts", "*"),
                                          expires_days=data.get("expires_days", T.DEFAULT_DAYS), created_by=by)
                scope = "platforms=%s hosts=%s" % tuple(v if v == "*" else ",".join(v)
                                                        for v in (entry["platforms"], entry["hosts"]))
                T.log_event(log, "create %s %s %d perms %s by %s" % (entry["id"], entry["label"],
                                                                      len(entry["perms"]), scope, by))
                return self.send_json({"ok": True, "token": entry, "secret": secret})
            if action == "revoke":
                tid = data.get("id")
                if not isinstance(tid, str):
                    raise BadRequest("id must be a token id")
                st.revoke(tid, by=by)
                T.log_event(log, "revoke %s by %s" % (tid, by))
                return self.send_json({"ok": True, "id": tid})
            if action == "revoke-all":
                n = st.revoke_all(by=by)
                T.log_event(log, "revoke-all %d by %s" % (n, by))
                return self.send_json({"ok": True, "revoked": n})
        except (T.RefusedError, P.GrantError) as e:
            raise BadRequest(str(e))
        except T.CorruptError as e:
            raise Conflict(str(e))
        raise BadRequest("action must be create, revoke or revoke-all")

    # ---- controls (CONTROLS §§ 8, 9) ---------------------------------------------------------------------
    def api_controls(self, q):
        """GET: the controls view of one platform. 3.7: its own `controls.py show --json --full`; older kits:
        a view the server builds itself (catalogue [], the three gated actions)."""
        plat = self.platform(q)
        ver, full = kit_gate(plat.loop)
        read_only = getattr(self.server, "auth", None) is None
        if read_only:
            caps = {"full": False, "actions": [], "reason": "server is read-only"}
        elif full:
            caps = {"full": True, "actions": list(FULL_ACTIONS), "reason": None}
        else:
            caps = {"full": False, "actions": list(OLD_ACTIONS), "reason": needs_kit(ver)}
        if full:
            rc, out, err = plat.run_script(plat.controls_argv(None, "show", "--json", "--full"), SHOW_TIMEOUT)
            try:
                view = json.loads(out) if rc == 0 else None
            except ValueError:
                view = None
            if not isinstance(view, dict):
                raise ChildFailed(500, plat.clean(err).strip() or "controls.py show failed")
        else:
            view = old_kit_view(plat)
        view.update(platform=plat.id, kit_version=ver, server={"read_only": read_only}, capabilities=caps)
        self.send_json(view)

    def api_undo_plan(self, q):
        """GET /api/undo-plan?p=<id>&step=<id>: the platform's own `controls.py undo-plan --json` (FEATURES § 4.5),
        the dry run the "Undo step…" dialog lists; no token, nothing written."""
        plat = self.platform(q)
        step = one(q, "step")
        if not step or not CTL_STEP_RE.match(step):
            raise BadRequest("bad step")
        ver, full = kit_gate(plat.loop)
        if not full:
            raise Conflict(needs_kit(ver))
        rc, out, err = plat.run_script(plat.controls_argv(None, "undo-plan", "--step=" + step, "--json"), SHOW_TIMEOUT)
        try:
            view = json.loads(out) if rc == 0 else None
        except ValueError:
            view = None
        if not isinstance(view, dict):
            msg = plat.clean((err or "").strip().splitlines()[-1] if (err or "").strip() else "")
            if rc == 2 and "invalid choice" in msg:
                raise Conflict("this platform's kit has no undo step (needs kit 4.0)")
            raise ChildFailed(500, msg or "controls.py undo-plan failed")
        for k in ("refusals", "warnings"):
            for r in view.get(k) or []:
                if isinstance(r, dict):
                    r["text"] = plat.clean(str(r.get("text", "")))
        self.send_json(view)

    # ---- machine policy and what-if (CONTROLS §§ 9.4, 9.5) ------------------------------------------------
    def policy_view(self):
        """GET /api/policy body: the policy (read here, never a path), the platforms' ranks, slots and log."""
        C = kit_controls()
        pol, err, _ = C.read_policy()
        sd = C.slots_dir()
        locks = _proc_lock_keys()
        busy = 0
        for i in range(1, C.POLICY_MAX_WORKERS + 1):
            lock = os.path.join(sd, "slot-%d.lock" % i)
            try:
                st = os.stat(lock)
                held = locks is not None and (os.major(st.st_dev), os.minor(st.st_dev), st.st_ino) in locks
            except OSError:
                held = False
            busy += bool(held or _pid_runs(os.path.join(sd, "slot-%d.d" % i, "pid")))
        prio = pol.get("priority") or []
        now = time.time()
        plats = []
        for pid, plat in sorted(self.server.registry.monitored().items()):
            ver, full = kit_gate(plat.loop)
            hb = os.path.join(sd, "waiting", pid)
            try:
                waiting = full and now - os.stat(hb).st_mtime <= SLOT_FRESH
            except OSError:
                waiting = False
            active = plat.runner_active(locks)
            plats.append({"id": pid, "name": os.path.basename(plat.root), "kit_version": ver, "bound": full,
                          "rank": prio.index(pid) if pid in prio else None, "waiting": bool(waiting),
                          "holds_slot": bool(full and active and pol.get("max_active_workers")
                                             and os.path.exists(os.path.join(plat.loop, ".state", "current"))
                                             and not waiting)})
        default = os.path.realpath(str(config.kit_home() / "policy.json"))
        return {"policy": pol, "valid": err is None, "error": "invalid policy file: no limits" if err else None,
                "path_is_default": os.path.realpath(str(C.policy_path())) == default, "platforms": plats,
                "slots": {"max": pol.get("max_active_workers") or 0, "busy": busy},
                "log": C.read_policy_log(20)}

    def api_policy(self, q):
        self.send_json(self.policy_view())

    def api_policy_post(self, data):
        """POST /api/policy {"set": {...partial...}}: the kit's own controls.py next to the server (§ 9.4)."""
        changes = data.get("set")
        if not isinstance(changes, dict) or not changes:
            raise field_error("set must be a non-empty object", "set")
        C = kit_controls()
        for k, v in changes.items():
            if k not in C.POLICY_KEYS:
                raise field_error("unknown policy key %s" % str(k)[:40], "set")
        text = json.dumps(changes)
        if len(text) > CTL_VALUE_MAX * 8:
            raise field_error("policy change too large", "set")
        argv = [sys.executable, "-B", C.__file__, "--source", self.chat_src, "--actor", self.actor(),
                "policy", "set", "--object", text]
        rc, out, err = run_child(argv, os.path.dirname(C.__file__), CHILD_TIMEOUT, "could not run controls.py")
        if rc != 0:
            last = (err or out).strip().splitlines()
            msg = last[-1] if last else "refused"
            msg = msg[len("controls: "):] if msg.startswith("controls: ") else msg
            msg = msg.replace(str(C.policy_path()), "<policy>").replace(state_dir(), "<state>")[:OUTPUT_MAX]
            if rc == 2:
                raise BadRequest(msg)
            raise ChildFailed(500, msg)
        self.send_json(self.policy_view())

    def api_whatif(self, data):
        """POST /api/whatif: the platform's own `controls.py whatif`; no token, nothing written (§ 9.5)."""
        plat, ver, full = self.write_platform(data)
        if not full:
            raise Conflict(needs_kit(ver))
        prop = {}
        values = data.get("values") or {}
        if not isinstance(values, dict) or len(values) > 100:
            raise field_error("values must be an object", "values")
        for k, v in values.items():
            if not CTL_KEY_RE.match(k):
                raise field_error("bad key", "values")
            if not isinstance(v, (str, int, float)) or isinstance(v, bool) or len(str(v)) > CTL_VALUE_MAX:
                raise field_error("bad value for %s" % k, k)
        prop["values"] = {k: str(v) for k, v in values.items()}
        unset = data.get("unset") or []
        if not isinstance(unset, list) or len(unset) > 100 or \
                not all(isinstance(k, str) and CTL_KEY_RE.match(k) for k in unset):
            raise field_error("unset must be a list of keys", "unset")
        prop["unset"] = unset
        preset = data.get("preset")
        if preset is not None:
            prop["preset"] = ctl_match(preset, CTL_PRESET_RE, "preset")
        ov = data.get("overrides") or {}
        if not isinstance(ov, dict) or len(ov) > 200:
            raise field_error("overrides must be an object", "overrides")
        for t, r in ov.items():
            if not (CTL_STEP_RE.match(t) or CTL_PHASE_RE.match(t)):
                raise field_error("bad step or phase id", "overrides")
            if r is not None and not (isinstance(r, str) and CTL_RUNG_RE.match(r)):
                raise field_error("bad rung for %s" % t, t)
        prop["overrides"] = ov
        path = write_temp_text(json.dumps(prop))
        try:
            rc, out, err = plat.run_script(plat.controls_argv(None, "whatif", "--json", path))
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass
        try:
            view = json.loads(out) if rc == 0 else None
        except ValueError:
            view = None
        if not isinstance(view, dict):
            msg = plat.clean((err or "").strip().splitlines()[-1] if (err or "").strip() else "")
            msg = msg[len("controls: "):] if msg.startswith("controls: ") else msg
            if rc == 2:
                raise BadRequest(msg or "refused")
            raise ChildFailed(500, msg or "controls.py whatif failed")
        view["warnings"] = [plat.clean(w) for w in view.get("warnings") or []]
        self.send_json(view)

    def write_platform(self, data):
        pid = data.get("p")
        if not isinstance(pid, str):
            raise field_error("missing p", "p")
        plat = self.server.registry.get(pid)
        ver, full = kit_gate(plat.loop)
        return plat, ver, full

    def run_controls(self, plat, *args):
        rc, out, err = plat.run_script(plat.controls_argv(self.actor(), *args))
        if rc == 0:
            return out
        msg = plat.clean((err or out).strip().splitlines()[-1] if (err or out).strip() else "")
        msg = msg[len("controls: "):] if msg.startswith("controls: ") else msg
        if rc == 3:
            raise Conflict(msg or "refused")
        if rc == 2:
            raise BadRequest(msg or "refused")
        raise ChildFailed(500, msg or "controls.py failed (exit %d)" % rc)

    def api_control(self, data):
        """POST /api/control: overlay changes through the platform's own controls.py (§ 9.2)."""
        plat, ver, full = self.write_platform(data)
        op = data.get("op")
        if op not in ("set", "unset", "reset", "preset", "undo", "override", "tiers"):
            raise field_error("bad op", "op")
        if not full:
            raise Conflict(needs_kit(ver))
        if op == "set":
            args = ["set", "--", ctl_key(data), ctl_text(data.get("value"), "value", CTL_VALUE_MAX, empty=True)]
        elif op == "unset":
            args = ["unset", "--", ctl_key(data)]
        elif op in ("reset", "undo"):
            args = [op]
        elif op == "preset":
            verb = data.get("verb")
            if verb not in ("apply", "save", "delete"):
                raise field_error("bad verb", "verb")
            args = ["preset", verb, "--", ctl_match(data.get("name"), CTL_PRESET_RE, "name")]
        elif op == "tiers":
            if not os.path.isfile(os.path.join(plat.loop, "engine", "tiers.py")):
                raise Conflict("this platform's kit has no tier map (needs kit 4.8)")
            args = tiers_args(data)
        else:
            args = override_args(data, tests_capable(plat.loop))
        out = self.run_controls(plat, *args)
        last = None
        try:
            rows = json.loads(plat.run_script(plat.controls_argv(None, "log", "--n", "1", "--json"),
                                              SHOW_TIMEOUT)[1])
            last = rows[-1] if rows else None
        except (ValueError, ChildFailed, IndexError, TypeError):
            pass
        self.send_json({"ok": True, "result": "done", "output": plat.clean(out), "audit": last})

    def api_action(self, data):
        """POST /api/action: runner, task, queue and request actions (§ 9.3)."""
        plat, ver, full = self.write_platform(data)
        action = data.get("action")
        if action not in FULL_ACTIONS:
            raise field_error("unknown action", "action")
        args = data.get("args")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise field_error("args must be an object", "args")
        if not full and action not in OLD_ACTIONS:
            raise Conflict(needs_kit(ver))
        confirm = data.get("confirm")
        if action in PROBLEM_ACTIONS and not plat.has_problems():
            raise Conflict("problem actions need kit 4.2 on this platform")
        if action in ("kill", "defer", "undo-step", "skip"):
            step = ctl_match(args.get("step"), CTL_STEP_RE, "step")
            if confirm != step:
                raise field_error("type the step id to confirm", "confirm")
        if action == "queue-remove":
            entry = ctl_match(args.get("entry"), CTL_ENTRY_RE, "entry")
            slug = re.sub(r"^[0-9]+-", "", entry[:-3] if entry.endswith(".md") else entry)
            if confirm not in (entry, slug):
                raise field_error("type the program slug to confirm", "confirm")
        script = lambda name: os.path.join(plat.loop, name)  # noqa: E731
        if action == "stop":
            return self.send_script(plat, [script("start.sh"), "--stop"])
        if action == "resume":
            if full:
                self.run_controls(plat, "resume")
            return self.send_script(plat, [script("start.sh")])
        if action == "autostart":
            state = args.get("state")
            if state not in ("on", "off"):
                raise field_error("state must be on or off", "state")
            if not os.path.isfile(script("autostart.sh")):
                raise Conflict("this platform has no loopster/autostart.sh")
            return self.send_script(plat, [script("autostart.sh"), "enable" if state == "on" else "disable"])
        if action in REQUEST_ACTIONS:
            return self.request_action(plat, action, args)
        if action == "notify-test":
            return self.notify_test(plat, args.get("channel", data.get("channel")))
        if action in SCHEDULE_ACTIONS:
            return self.schedule_action(plat, action, args)
        if action == "stop-after-program":
            if args.get("cancel") is True:
                cli = ["stop-after-program", "--cancel"]
            else:
                prog = args.get("program", "current")
                if prog != "current":
                    ctl_match(prog, CTL_SLUG_RE, "program")
                cli = ["stop-after-program", "--program=" + prog]
                stay = args.get("stay", False)
                if not isinstance(stay, bool):
                    raise field_error("stay must be true or false", "stay")
                if stay:
                    cli.append("--stay")
        elif action == "pause":
            forms = [k for k in ("until", "hours", "indefinite") if args.get(k) not in (None, False)]
            if len(forms) != 1:
                raise field_error("give exactly one of until, hours or indefinite", "args")
            if forms[0] == "until":
                cli = ["pause", "--until=" + ctl_match(str(args["until"]), CTL_UNTIL_RE, "until")]
            elif forms[0] == "hours":
                cli = ["pause", "--hours=" + ctl_match(str(args["hours"]), CTL_HOURS_RE, "hours")]
            elif args["indefinite"] is True:
                cli = ["pause", "--indefinite"]
            else:
                raise field_error("indefinite must be true", "indefinite")
            cli.append("--reason=" + ctl_text(args.get("reason", ""), "reason", 120, empty=True))
        elif action == "release":
            cli = ["release"]
        elif action == "kill":
            mode = args.get("mode")
            if mode not in ("retry", "escalate", "defer", "stop"):
                raise field_error("bad mode", "mode")
            cli = ["kill", "--mode=" + mode, "--step=" + args["step"]]
        elif action == "upgrade":
            if args.get("cancel") is True:
                cli = ["upgrade", "--cancel"]
            elif args.get("at") in ("step", "program"):
                cli = ["upgrade", "--at=" + args["at"]]
            else:
                raise field_error("at must be step or program", "at")
        else:  # request-cancel
            cli = ["request-cancel", "--id=" + ctl_match(args.get("id"), CTL_REQ_ID_RE, "id")]
        out = self.run_controls(plat, *cli)
        self.send_json({"ok": True, "result": "done", "output": plat.clean(out)})

    def api_schedule(self, q):
        """GET /api/schedule?p=: the platform's scheduled controls (`controls.py schedule list --json --all`:
        rules newest last, the next one) and whether the machine scheduler runs (FEATURES § 12.6)."""
        plat = self.platform(q)
        ver, full = kit_gate(plat.loop)
        view = {"platform": plat.id, "rules": [], "next": None, "error": None,
                "scheduler": {"running": scheduler_running()}}
        if not full:
            view["error"] = needs_kit(ver)
            return self.send_json(view)
        rc, out, err = plat.run_script(plat.controls_argv(None, "schedule", "list", "--all", "--json"), SHOW_TIMEOUT)
        try:
            got = json.loads(out) if rc == 0 else None
        except ValueError:
            got = None
        if isinstance(got, dict) and isinstance(got.get("rules"), list):
            view.update(rules=got["rules"], next=got.get("next"))
        else:
            text = plat.clean((err or out or "").strip().splitlines()[-1] if (err or out or "").strip() else "")
            view["error"] = (text[len("controls: "):] if text.startswith("controls: ") else text) or \
                "controls.py schedule list failed"
        self.send_json(view)

    def schedule_action(self, plat, action, args):
        """schedule-add | schedule-cancel | scheduler-start (FEATURES § 12.6). Every value is shape-checked
        here; the options go before `--`, so no value can read as an option."""
        if action == "scheduler-start":
            if not os.path.isfile(SCHEDULER_PY):
                raise Conflict("this kit has no engine/scheduler.py")
            return self.send_script(plat, [sys.executable, "-B", SCHEDULER_PY, "start"], SCHED_TIMEOUT)
        if action == "schedule-cancel":
            if args.get("all") is True:
                cli = ["schedule", "cancel", "--all", "--json"]
            else:
                cli = ["schedule", "cancel", "--json", "--", ctl_match(args.get("id"), SCHED_RULE_RE, "id")]
            out = self.run_controls(plat, *cli)
            try:
                ids = json.loads(out.strip().splitlines()[0])
            except (ValueError, IndexError):
                ids = []
            return self.send_json({"ok": True, "result": "done", "cancelled": ids,
                                   "output": "cancelled " + (", ".join(ids) if ids else "nothing")})
        kind = args.get("kind")
        if kind not in SCHED_KINDS:
            raise field_error("kind must be one of " + ", ".join(SCHED_KINDS), "kind")
        vals = args.get("args")
        form = SCHED_KINDS[kind]
        if not isinstance(vals, list) or len(vals) != (2 if form == "watch" else 1):
            raise field_error("args must be a list of %d value(s)" % (2 if form == "watch" else 1), "args")
        opts = ["--json"]
        for k in ("step", "reason"):
            if args.get(k) is not None and kind not in PROBLEM_ACTIONS:
                raise field_error(k + " is for retry-now, resolve and skip only", k)
        if args.get("step") is not None:
            opts.append("--step=" + ctl_match(args["step"], CTL_STEP_RE, "step"))
        if args.get("reason") is not None:
            opts.append("--reason=" + ctl_text(args["reason"], "reason", 200))
        if form == "time":
            pos = [ctl_match(vals[0], SCHED_TIME_RE, "time")]
        elif form == "step":
            pos = [ctl_match(vals[0], CTL_STEP_RE, "step")]
        else:
            target = vals[1]
            if not (isinstance(target, str) and (CTL_STEP_RE.match(target) or CTL_SLUG_RE.match(target))):
                raise field_error("bad step or program", "target")
            pos = [ctl_match(vals[0], SCHED_PLAT_RE, "platform"), target]
        forms = [k for k in ("hours", "until", "indefinite") if args.get(k) not in (None, False)]
        if forms and not kind.startswith("pause-"):
            raise field_error("hours, until and indefinite are for the pause kinds only", forms[0])
        if len(forms) > 1:
            raise field_error("give at most one of hours, until or indefinite", "args")
        if forms == ["hours"]:
            opts.append("--hours=" + ctl_match(str(args["hours"]), CTL_HOURS_RE, "hours"))
        elif forms == ["until"]:
            opts.append("--until=" + ctl_match(str(args["until"]), SCHED_TIME_RE, "until"))
        elif forms == ["indefinite"]:
            if args["indefinite"] is not True:
                raise field_error("indefinite must be true", "indefinite")
            opts.append("--indefinite")
        note = ctl_text(args.get("note", ""), "note", 120, empty=True)
        if note:
            opts.append("--note=" + note)
        out = self.run_controls(plat, "schedule", "add", *opts, "--", kind, *pos)
        lines = out.strip().splitlines()
        try:
            rule = json.loads(lines[0])
        except (ValueError, IndexError):
            rule = None
        hint = any("scheduler is not running" in ln for ln in lines[1:])
        self.send_json({"ok": True, "result": "done", "rule": rule, "scheduler_running": not hint,
                        "output": plat.clean("\n".join(lines[1:]) if hint else "added " + kind)})

    def notify_argv(self, plat, *args):
        path = os.path.join(plat.loop, "engine", "notify.py")
        if not os.path.isfile(path):
            raise Conflict("this platform's kit has no notifications (loopster/engine/notify.py; kit 4.1 or later)")
        return [sys.executable, "-B", path, "--loop", plat.loop] + list(args)

    def notify_test(self, plat, channel):
        """notify-test (FEATURES § 7.7): one test message on <channel>; it changes no file of the platform."""
        if channel not in NOTIFY_CHANNELS:
            raise field_error("channel must be one of " + ", ".join(NOTIFY_CHANNELS), "channel")
        argv = self.notify_argv(plat, "test", "--channel", channel)
        if not NOTIFY_TEST_LOCK.acquire(blocking=False):
            raise Conflict("a notification test is running; try again in a moment")
        try:
            return self.send_script(plat, argv, NOTIFY_TEST_TIMEOUT)
        finally:
            NOTIFY_TEST_LOCK.release()

    def api_notify(self, q):
        """GET /api/notify?p=<id>: each channel configured or not configured, on/off and the events (no values)."""
        plat = self.platform(q)
        rc, out, err = plat.run_script(self.notify_argv(plat, "status", "--json"), SHOW_TIMEOUT)
        try:
            st = json.loads(out) if rc == 0 else None
        except ValueError:
            st = None
        if not isinstance(st, dict) or not isinstance(st.get("channels"), dict):
            raise ChildFailed(500, plat.clean(err).strip() or "notify.py status failed")
        chans = {c: ("configured" if st["channels"].get(c) == "configured" else "not configured") for c in NOTIFY_CHANNELS}
        self.send_json({"platform": plat.id, "channels": chans, "file": "present" if st.get("file") == "present" else "absent",
                        "mode_problem": bool(st.get("mode_problem")), "on": bool(st.get("on")),
                        "events": [e for e in st.get("events") or [] if isinstance(e, str) and CTL_KEY_RE.match(e.upper())]})

    def send_script(self, plat, argv, timeout=CHILD_TIMEOUT):
        rc, out, err = plat.run_script(argv, timeout)
        text = plat.clean((out or "") + (err or "")).strip()
        if rc != 0:
            raise ChildFailed(500, text or "the script failed (exit %d)" % rc)
        self.send_json({"ok": True, "result": "done", "output": text})

    def request_action(self, plat, action, args):
        """`controls.py request <action> … --json`: applied at once unless a runner is active (§ 1.4)."""
        code, obj = self.request_result(plat, action, args)
        if code == 200:
            return self.send_json(obj)
        if code == 409:
            return self.post_error(409, obj["error"])
        self.send(code, json.dumps(obj).encode())

    def request_result(self, plat, action, args, text_max=CTL_PROGRAM_MAX):
        """(HTTP code, answer) of one request: 200 applied, 202 pending, 409 failed when applied."""
        cli = ["request", action, "--json"]
        text = None
        if action == "note":
            if args.get("context") is True:
                cli.append("--context")
            else:
                cli.append("--step=" + ctl_match(args.get("step"), CTL_STEP_RE, "step"))
            text = ctl_text(args.get("text"), "text", CTL_TEXT_MAX)
        elif action == "append-step":
            text = ctl_text(args.get("text"), "text", CTL_TEXT_MAX)
        elif action in ("defer", "undefer"):
            cli.append("--step=" + ctl_match(args.get("step"), CTL_STEP_RE, "step"))
            if action == "defer" and args.get("reason") not in (None, ""):
                cli.append("--reason=" + ctl_text(args.get("reason"), "reason", 200))
        elif action in PROBLEM_ACTIONS:  # FEATURES § 14.7: controls.py gives the refusal texts (exit 2 → 400)
            if action != "retry-now" or args.get("step") not in (None, ""):
                cli.append("--step=" + ctl_match(args.get("step"), CTL_STEP_RE, "step"))
            if action != "retry-now" and args.get("reason") not in (None, ""):
                cli.append("--reason=" + ctl_text(args.get("reason"), "reason", 200))
        elif action == "gate-answer":  # OWNER-UX § 6.7: the platform's controls.py checks the answers
            if not os.path.isfile(os.path.join(plat.loop, "engine", "gates.py")):
                raise Conflict("stage gates need kit 4.7 on this platform")
            cli.append("--step=" + ctl_match(args.get("step"), CTL_STEP_RE, "step"))
            answers = args.get("answers")
            if not isinstance(answers, dict) or not answers or len(answers) > 20:
                raise field_error("answers must be an object {Q1: option number or text}", "answers")
            other = args.get("other") or []
            if not isinstance(other, list) or len(other) > 20:
                raise field_error("other must be a list of question ids", "other")
            for qid, val in answers.items():
                if not (isinstance(qid, str) and GATE_QID_RE.match(qid)):
                    raise field_error("bad question id", "answers")
                if isinstance(val, bool) or not isinstance(val, (str, int)):
                    raise field_error("an answer is an option number or text", "answers")
                cli.append("--answer=%s=%s" % (qid, ctl_text(str(val), "answers", 300)))
            for qid in other:
                if not (isinstance(qid, str) and GATE_QID_RE.match(qid)):
                    raise field_error("bad question id", "other")
                cli.append("--other=" + qid)
            amend = args.get("amend", False)
            if not isinstance(amend, bool):
                raise field_error("amend must be true or false", "amend")
            if amend:
                cli.append("--amend")
            cli.append("--via=web")
        elif action == "undo-step":  # FEATURES § 4.5: the platform's controls.py checks refusals 1–8
            cli.append("--step=" + ctl_match(args.get("step"), CTL_STEP_RE, "step"))
            if args.get("reason") not in (None, ""):
                cli.append("--reason=" + ctl_text(args.get("reason"), "reason", 200))
            force = args.get("force", False)
            if not isinstance(force, bool):
                raise field_error("force must be true or false", "force")
            if force:
                cli.append("--force")
        elif action == "queue-reorder":
            order = args.get("order")
            if not isinstance(order, list) or not order or len(order) > 200:
                raise field_error("order must be a list of queue entries", "order")
            cli += ["--order"] + [ctl_match(e, CTL_ENTRY_RE, "order") for e in order]
        elif action.startswith("queue-") and action not in ("queue-program", "queue-edit"):
            cli.append("--entry=" + ctl_match(args.get("entry"), CTL_ENTRY_RE, "entry"))
        elif action == "queue-program":
            cli.append("--slug=" + ctl_match(args.get("slug"), CTL_SLUG_RE, "slug"))
            text = ctl_text(args.get("text"), "text", text_max, multiline=True)
        elif action == "queue-edit":  # FEATURES § 9.1: only from /api/draft/submit
            cli.append("--entry=" + ctl_match(args.get("entry"), CTL_ENTRY_RE, "entry"))
            cli.append("--sha256=" + ctl_match(args.get("sha256"), SHA256_RE, "sha256"))
            text = ctl_text(args.get("text"), "text", DRAFT_POST_MAX, multiline=True)
        elif action == "save-defaults":
            keys = args.get("keys")
            if keys is not None:
                if not isinstance(keys, list) or not keys or len(keys) > 100:
                    raise field_error("keys must be a list of keys", "keys")
                cli += ["--keys"] + [ctl_key({"key": k}) for k in keys]
        tmp = None
        try:
            if text is not None:
                tmp = write_temp_text(text)
                cli.append("--text-file=" + tmp)
            rc, out, err = plat.run_script(plat.controls_argv(self.actor(), *cli))
        finally:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
        try:
            res = json.loads(out) if out.strip() else None
        except ValueError:
            res = None
        if not isinstance(res, dict) or "request" not in res:
            msg = plat.clean((err or "").strip().splitlines()[-1] if (err or "").strip() else "")
            msg = msg[len("controls: "):] if msg.startswith("controls: ") else msg
            if rc == 3:
                raise Conflict(msg or "refused")
            if rc == 2:
                raise BadRequest(msg or "refused")
            raise ChildFailed(500, msg or "controls.py request failed (exit %d)" % rc)
        rid = res["request"].get("id")
        app = res.get("apply") or {}
        mine = next((r for r in app.get("results", []) if r.get("id") == rid), None)
        if mine and mine.get("status") == "ok":
            return 200, {"ok": True, "result": "applied", "request_id": rid,
                         "commit": plat.clean(str(mine.get("info") or ""))}
        if mine:
            return 409, {"ok": False, "error": plat.clean(str(mine.get("info") or "failed")), "field": None}
        waiting = (app.get("reasons") or ["runner active"])[0]
        return 202, {"ok": True, "result": "pending", "request_id": rid, "waiting": plat.clean(str(waiting))}

    # ---- program editor (FEATURES § 9) ---------------------------------------------------------------------
    def drafts_folder(self, plat):
        return os.path.join(plat.loop, ".state", "drafts")

    def read_draft(self, plat, did):
        if not isinstance(did, str) or not DRAFT_ID_RE.match(did):
            raise field_error("bad draft id", "d")
        try:
            with open(os.path.join(self.drafts_folder(plat), did + ".json"), encoding="utf-8") as f:
                d = json.load(f)
        except FileNotFoundError:
            raise NotFound("no draft %s" % did)
        except (OSError, ValueError):
            raise ChildFailed(500, "draft %s is unreadable" % did)
        if not isinstance(d, dict):
            raise ChildFailed(500, "draft %s is unreadable" % did)
        return d

    def api_drafts(self, q):
        """GET /api/drafts?p=: the platform's drafts with a lint summary (read here, never written)."""
        plat = self.platform(q)
        out = []
        folder = self.drafts_folder(plat)
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            if not name.endswith(".json") or not DRAFT_ID_RE.match(name[:-5]):
                continue
            try:
                d = self.read_draft(plat, name[:-5])
                text = editor_common().draft_render(editor_common().draft_check(d))
                res = editor_lint(plat, text)
                lint = {"errors": len(res["errors"]), "warnings": len(res["warnings"])}
            except (NotFound, ChildFailed, ValueError):
                continue
            out.append({"id": d.get("id"), "rev": d.get("rev"), "title": d.get("title"), "base": d.get("base"),
                        "updated": d.get("updated"), "lint": lint,
                        "steps": sum(len(x.get("steps") or []) for x in d.get("sections") or [])})
        out.sort(key=lambda r: -(r["updated"] or 0))
        self.send_json({"drafts": out, "max": editor_common().DRAFTS_MAX})

    def api_draft(self, q):
        """GET /api/draft?p=&d=: one draft."""
        plat = self.platform(q)
        self.send_json(self.read_draft(plat, one(q, "d")))

    def api_draft_base(self, q):
        """GET /api/draft/base?p=&base=running|queued:<file>: the text a new draft starts from, its SHA-256
        (the `queue-edit` base check) and its parsed draft."""
        plat = self.platform(q)
        base = one(q, "base") or ""
        if base == "running":
            path = os.path.join(plat.loop, "TASKS.md")
        elif base.startswith("queued:") and CTL_ENTRY_RE.match(base[7:]) and not base[7:].startswith((".", "-")):
            path = os.path.join(plat.loop, "queue", base[7:])
            if not os.path.isfile(path):
                path = os.path.join(plat.loop, "queue", "held", base[7:])
        else:
            raise BadRequest("base must be running or queued:<file>")
        try:
            with open(path, "rb") as f:
                raw = f.read(DRAFT_POST_MAX + 1)
        except OSError:
            raise NotFound("no %s" % ("running program" if base == "running" else "queued program " + base[7:]))
        if len(raw) > DRAFT_POST_MAX:
            raise Conflict("the program is larger than the editor's %d KB" % (DRAFT_POST_MAX // 1024))
        text = raw.decode("utf-8", "replace")
        draft = editor_common().draft_parse(text)
        draft.update(base=base, base_sha256=hashlib.sha256(raw).hexdigest())
        self.send_json({"base": base, "base_sha256": draft["base_sha256"], "text": text, "draft": draft,
                        "read_only": base == "running"})

    def api_draft_post(self, data):
        """POST /api/draft {p, op: save|delete, draft|d, rev}: `controls.py draft …` child (§ 9.2)."""
        plat, ver, full = self.write_platform(data)
        if not full:
            raise Conflict(needs_kit(ver))
        op = data.get("op")
        if op == "save":
            draft = data.get("draft")
            try:
                draft = editor_common().draft_check(draft)
            except ValueError as e:
                raise field_error(str(e), "draft")
            rev = data.get("rev", draft["rev"])
            if not isinstance(rev, int) or isinstance(rev, bool):
                raise field_error("rev must be a whole number", "rev")
            draft["rev"] = rev
            path = write_temp_text(json.dumps(draft, ensure_ascii=False))
            try:
                out = self.run_controls(plat, "draft", "save", path, "--json")
            finally:
                try:
                    os.unlink(path)
                except OSError:
                    pass
            try:
                res = json.loads(out)
            except ValueError:
                raise ChildFailed(500, "controls.py draft save failed")
            return self.send_json({"ok": True, "id": res.get("id"), "rev": res.get("rev"),
                                   "updated": res.get("updated")})
        if op == "delete":
            did = data.get("d")
            if not isinstance(did, str) or not DRAFT_ID_RE.match(did):
                raise field_error("bad draft id", "d")
            args = ["draft", "delete", did]
            if data.get("rev") is not None:
                if not isinstance(data["rev"], int) or isinstance(data["rev"], bool):
                    raise field_error("rev must be a whole number", "rev")
                args.append("--rev=%d" % data["rev"])
            self.run_controls(plat, *args)
            return self.send_json({"ok": True, "id": did, "deleted": True})
        raise field_error("op must be save or delete", "op")

    def api_draft_check(self, data):
        """POST /api/draft/check {p, draft} | {p, text}: plan checker and estimate in this process, no child
        (no token; Origin required as every POST). `text` is also the steps-file import: the answer holds the
        parsed draft."""
        pid = data.get("p")
        if not isinstance(pid, str):
            raise field_error("missing p", "p")
        plat = self.server.registry.get(pid)
        C = editor_common()
        out = {}
        try:
            if "text" in data:
                text = C.draft_clean(data.get("text"), DRAFT_POST_MAX, "text")
                draft = C.draft_check(C.draft_parse(text))
                out["draft"] = draft
            else:
                draft = C.draft_check(data.get("draft"))
        except ValueError as e:
            raise field_error(str(e), "draft")
        text = C.draft_render(draft)
        with EDITOR_CHECK_LOCK:
            res = editor_lint(plat, text)
            est = editor_estimate(plat, draft)
        out.update(errors=res["errors"], warnings=res["warnings"], estimate=est, text=text)
        self.send_json(out)

    def api_draft_submit(self, data):
        """POST /api/draft/submit {p, d, rev, target}: lint must pass; then queue-program, queue-edit, or
        note/append-step requests for a draft on the running program (§ 9.1)."""
        plat, ver, full = self.write_platform(data)
        if not full:
            raise Conflict(needs_kit(ver))
        C = editor_common()
        stored = self.read_draft(plat, data.get("d"))
        rev = data.get("rev")
        if rev != stored.get("rev"):
            raise Conflict("draft changed in another tab (rev %s, this one %s): reload it" % (stored.get("rev"), rev))
        try:
            draft = C.draft_check(stored)
        except ValueError as e:
            raise Conflict("stored draft is not valid: %s" % e)
        target = data.get("target")
        if not isinstance(target, str) or not DRAFT_TARGET_RE.match(target):
            raise field_error("target must be queue, queued:<file> or running", "target")
        if target != ("queue" if draft["base"] == "new" else draft["base"]):
            raise Conflict("a draft based on %s cannot be submitted to %s" % (draft["base"], target))
        if target == "running":
            return self.submit_running(plat, draft)
        text = C.draft_render(draft)
        res = editor_lint(plat, text)
        if res["errors"]:
            return self.send(409, json.dumps({"ok": False, "error": "the plan checker reports %d error(s)"
                                              % len(res["errors"]), "field": None,
                                              "errors": res["errors"]}).encode())
        if target == "queue":
            if not draft["slug"]:
                raise field_error("the draft needs a slug", "slug")
            code, obj = self.request_result(plat, "queue-program", {"slug": draft["slug"], "text": text},
                                             text_max=DRAFT_POST_MAX)
        else:
            code, obj = self.request_result(plat, "queue-edit", {"entry": target[7:], "text": text,
                                                                 "sha256": draft["base_sha256"]})
        self.send(code, json.dumps(obj).encode())

    def submit_running(self, plat, draft):
        """Only new notes under pending steps and steps appended at the end: anything else is a 409."""
        C = editor_common()
        try:
            with open(os.path.join(plat.loop, "TASKS.md"), encoding="utf-8") as f:
                cur = C.draft_parse(f.read())
        except OSError:
            raise NotFound("no running program")
        cur_steps = [st for sec in cur["sections"] for st in sec["steps"]]
        new_steps = [st for sec in draft["sections"] for st in sec["steps"]]
        if len(new_steps) < len(cur_steps):
            raise Conflict("the running program only takes notes and appended steps (a step was removed)")
        plan = []
        for a, b in zip(cur_steps, new_steps):
            if C.draft_step_line(a) != C.draft_step_line(b):
                raise Conflict("the running program only takes notes and appended steps (%s changed; reload "
                               "if Loopster ticked it)" % a["id"])
            old = [x for x in a["notes"] if x.strip()]
            new = [x for x in b["notes"] if x.strip()]
            if new[:len(old)] != old:
                raise Conflict("notes under %s can only be added, not changed" % a["id"])
            for x in new[len(old):]:
                if a["mark"] != " ":
                    raise Conflict("notes go under pending steps only (%s is not pending)" % a["id"])
                plan.append(("note", {"step": a["id"], "text": NOTE_PREFIX_RE.sub("", x.strip())}))
        added = new_steps[len(cur_steps):]
        for st in added:
            if st["mark"] != " " or any(x.strip() for x in st["notes"]):
                raise Conflict("an appended step must be pending and have no notes yet (%s)" % st["id"])
            line = C.draft_step_line(dict(st, notes=[]))
            plan.append(("append-step", {"text": line[line.index("**", 8) + 2:].strip()}))
        # everything but the new notes and steps must be the running file as it is now
        same = draft["header"] == cur["header"] and len(draft["sections"]) == len(cur["sections"])
        for i, (ds, cs) in enumerate(zip(draft["sections"], cur["sections"])):
            ids_d, ids_c = [st["id"] for st in ds["steps"]], [st["id"] for st in cs["steps"]]
            same = same and (ds["title"], ds["context"]) == (cs["title"], cs["context"]) and \
                (ids_d[:len(ids_c)] == ids_c if i == len(cur["sections"]) - 1 else ids_d == ids_c)
        if not same:
            raise Conflict("the running program only takes notes and steps appended at its end (the header, a "
                           "section or the order changed)")
        if not plan:
            raise Conflict("nothing to submit: no new note and no appended step")
        for action in sorted({a for a, _ in plan}):
            self.need(perms_mod().REQUEST_PERM[action], plat.id)
        results = []
        for action, args in plan:
            code, obj = self.request_result(plat, action, args)
            results.append(dict(obj, action=action, code=code))
            if code >= 400:
                break
        ok = all(r["code"] < 400 for r in results) and len(results) == len(plan)
        self.send(200 if ok else 409, json.dumps({"ok": ok, "results": results,
                                                  "error": None if ok else results[-1].get("error")}).encode())

    def api_templates(self, q):
        """GET /api/templates: the kit's templates index (§ 8.4)."""
        try:
            self.send_json({"templates": editor_templates().load_index()})
        except editor_templates().TemplateError:
            raise NotFound("the templates are not installed")

    def api_template(self, q):
        """GET /api/template?name=: one template's index entry and text."""
        T = editor_templates()
        try:
            entry, text = T.find(one(q, "name") or "")
        except T.TemplateError as e:  # code 1 = an unreadable file: its message holds a path
            raise NotFound(str(e) if getattr(e, "code", 1) != 1 else "the templates are not installed")
        self.send_json({"template": entry, "text": text})

    def __getattr__(self, name):
        # any other method (PROPFIND, FOO …) gets the same 405 instead of http.server's bare 501
        if name.startswith("do_"):
            return self.reject_method
        raise AttributeError(name)

    # ---- routing -----------------------------------------------------------------------------------------
    def host_ok(self):
        """Exactly one Host header naming this server, and an absolute-form target (if any) naming it too."""
        port = self.server.server_address[1]
        allowed = ("127.0.0.1:%d" % port, "localhost:%d" % port)
        hosts = self.headers.get_all("Host") or []
        if len(hosts) != 1 or hosts[0] not in allowed:
            return False
        if not self.path.startswith("/"):
            parts = urlsplit(self.path)
            return parts.scheme == "http" and parts.netloc in allowed
        return True

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self.host_ok():
            self.close_connection = True
            return self.error(403, "forbidden host")
        try:
            parts = urlsplit(self.path)
            path, q = parts.path, parse_qs(parts.query, keep_blank_values=True)
            if path in STATIC:
                return self.static(path)
            if path == "/hub":  # 4.8 S009: the hub page is part of the Overview now
                return self.send(302, b"", ctype="text/plain; charset=utf-8",
                                 headers=(("Location", hub_redirect(parts.query)),), api=False)
            if path.startswith(DOCS_PAGE_PREFIX):  # OWNER-UX § 6g: no token, read-only, allowlisted names
                return self.docs_page(path[len(DOCS_PAGE_PREFIX):])
            if path.startswith(DOCS_IMAGE_PREFIX):
                return self.docs_image_file(path[len(DOCS_IMAGE_PREFIX):])
            route = ROUTES.get(path)
            if route is None:
                return self.error(404, "not found")
            if ROUTE_PERMS.get("GET " + path) not in ("none", "outside"):
                if path in WORK_ROUTES and self.given_token() is None:
                    return self.deny(403, "the work view needs the write token")
                if not self.authenticate() or \
                        not self.authorize("GET", path, {k: v[0] for k, v in q.items() if v}):
                    return
            if path not in MONITOR_FREE:
                self.check_monitored(one(q, "p"))
            route(self, q)
        except Forbidden as e:
            self.deny(403, str(e), permission=e.perm)
        except BadRequest as e:
            self.error(400, str(e))
        except MonitoringOff as e:
            self.send(409, json.dumps({"error": str(e), "monitored": False}).encode())
        except Conflict as e:
            self.error(409, str(e))
        except NotFound as e:
            self.error(404, str(e))
        except ChildFailed as e:
            self.error(e.code, str(e))
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:  # never leak a trace or a path
            self.error(500, "internal error")

    def static(self, path):
        name, ctype = STATIC[path]
        try:
            body = static_body(name)
        except OSError:
            return self.error(404, "not found")
        self.send(200, body, ctype=ctype, headers=(("Cache-Control", "no-cache"),), api=False)

    def api_docs(self, q):
        """GET /api/docs (OWNER-UX § 6g): the installed docs pages with their titles, and the online docs."""
        pages = docs_pages()
        rows = []
        for page, p in pages.items():
            try:
                rows.append({"page": page, "title": docs_title(docs_read(p), page)})
            except OSError:
                continue
        self.send_json({"pages": rows, "installed": bool(rows), "online": DOCS_ONLINE})

    def docs_page(self, name):
        """GET /api/docs/<page>: one installed page's Markdown; a missing one says so and gives the online page."""
        path = docs_pages().get(name) if DOCS_PAGE_RE.match(name) else None
        text = None
        if path:
            try:
                text = docs_read(path)
            except OSError:
                text = None
        if text is None:
            online = DOCS_ONLINE + name + ".md" if DOCS_PAGE_RE.match(name) else DOCS_ONLINE
            return self.send(404, json.dumps({"error": "This page is not installed with this kit version.",
                                              "online": online}).encode())
        self.send_json({"page": name, "title": docs_title(text, name), "text": text})

    def docs_image_file(self, rest):
        """GET /docs/images/<file>: an installed docs image."""
        hit = docs_image(rest)
        if hit is None:
            return self.error(404, "not found")
        try:
            with open(hit[0], "rb") as f:
                body = f.read(DOCS_MAX)
        except OSError:
            return self.error(404, "not found")
        self.send(200, body, ctype=hit[1], headers=(("Cache-Control", "no-cache"),), api=False)

    def check_monitored(self, pid):
        """OWNER-UX § 6c.2 D: a request naming an unmonitored project (`p`) gets 409 before anything of it is read."""
        if pid is not None and not self.server.registry.is_monitored(pid):
            raise MonitoringOff()

    def platform(self, q):
        pid = one(q, "p")
        if pid is None:
            raise BadRequest("missing p")
        return self.server.registry.get(pid)

    def api_platforms(self, q):
        self.send_json(platform_rows(self.server.registry))

    def api_overview(self, q):
        """FEATURES § 19.2: every monitored project, server, account, model, provider and person (no token)."""
        try:
            f = overview_mod().parse_query(q, int(time.time()), overview_tz)
        except ValueError as e:
            raise field_error("bad %s" % e.args[0], e.args[0])
        self.send_json(overview_answer(self.server.registry, getattr(self.server, "hub_poller", None), f))

    def api_health(self, q):
        """GET /api/health (no token): this machine's figures with their warning states, the
        monitored runners and the dashboard's uptime from the health thread's last sample; ?history=1 adds the last
        24 hours, thinned. Nothing is read here."""
        self.send_json(self.server.health.answer(history=one(q, "history") in ("1", "true", "yes")))

    def api_monitor(self, data):
        """POST /api/monitor {p, on} (OWNER-UX § 6c.2 D, permission view.monitor): turn the dashboard's monitoring
        of a project on or off; its loop keeps running. The only route that names an unmonitored project."""
        pid, on = data.get("p"), data.get("on")
        if not isinstance(pid, str):
            raise field_error("missing p", "p")
        if not isinstance(on, bool):
            raise field_error("on must be true or false", "on")
        host = self.remote_mark_host(data)
        if host is not None:  # another machine's project: the hub's own switch, nothing sent there
            self.hub_marks().set_monitored(host, pid, on, self.actor())
            return self.send_json({"ok": True, "h": host, "p": pid, "monitored": on})
        self.server.registry.set_monitored(pid, on, self.actor())
        self.send_json({"ok": True, "p": pid, "monitored": on})

    def api_config(self, q):
        """Machine display settings for the page (GENERALIZE § 2.5): the display zone, the Loopster version
        shown next to the page title, the account-wide plan usage (OWNER-UX § 6c.2 A: the logo of pages without
        a snapshot) with its Usage rows (OWNER-UX § 1) and whether the server is read-only (§ 6c.2 D: the
        monitoring switch hides); nothing secret."""
        plan = D.read_plan_usage()
        self.send_json({"display_tz": config.display_tz(warn=False),
                        "hub": getattr(self.server, "hub_poller", None) is not None,
                        "version": dump_kit_version(), "plan": plan, "usage": D.usage_view(plan),
                        "warn_usage_pct": warn_usage_pct(), "action_help": action_help(), "setting_help": setting_help(),
                        "read_only": getattr(self.server, "auth", None) is None})

    def api_snapshot(self, q):
        self.send_json(self.platform(q).snapshot())

    def api_tree(self, q):
        plat = self.platform(q)
        version = plat.tree_version()
        etag = '"%s"' % version
        if self.headers.get("If-None-Match") == etag and plat._tree[0] == version:
            return self.send(304, headers=(("ETag", etag),))
        version, _, body = plat.tree()
        etag = '"%s"' % version
        if self.headers.get("If-None-Match") == etag:
            return self.send(304, headers=(("ETag", etag),))
        self.send(200, body, headers=(("ETag", etag),))

    def api_log(self, q):
        plat = self.platform(q)
        n = one(q, "n")
        try:
            n = 200 if n is None else max(1, min(2000, int(n)))
        except ValueError:
            raise BadRequest("bad n")
        # 4.4 S009 (OWNER-UX § 6j): the Logs filters ask for events older than the page's window
        bounds = []
        for name in ("since", "until"):
            v = one(q, name)
            try:
                bounds.append(None if v is None else int(v))
            except ValueError:
                raise BadRequest("bad " + name)
        kinds = one(q, "kind")
        if kinds is not None:
            if len(kinds) > 256 or not re.match(r"^[a-z_]+(,[a-z_]+)*$", kinds):
                raise BadRequest("bad kind")
            kinds = set(kinds.split(","))
        self.send_json(plat.log(n, bounds[0], bounds[1], kinds))

    def events(self, q):
        """SSE stream (PLAN § 5): `retry`, a first `snapshot`, then what the watcher sends; a `ping` event
        {t: server time, checked: the watcher's last finished check} every HEARTBEAT s (4.1 S058: a named event
        reaches the page's JavaScript, a comment does not, so the page can tell a half-open connection). A failed
        write ends the stream and drops the client."""
        plat = self.platform(q)
        snap = plat.snapshot()
        self.close_connection = True
        self.send_response(200)
        for k, v in SECURITY_HEADERS:
            self.send_header(k, v)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command == "HEAD":
            return
        hub, client = self.server.hub, Client()
        hub.add(plat, client, snap)
        try:
            self.wfile.write(b"retry: 3000\n\n" + sse("snapshot", _json(snap)))
            ping_at = time.monotonic() + HEARTBEAT
            while client.alive and not hub.closing.is_set():
                try:  # a ping every HEARTBEAT s, also while other events flow
                    event, data = client.q.get(timeout=max(0.05, ping_at - time.monotonic()))
                    self.wfile.write(sse(event, data))
                except queue.Empty:
                    pass
                if time.monotonic() >= ping_at:
                    ping_at = time.monotonic() + HEARTBEAT
                    checked = plat.watch.checked
                    self.wfile.write(sse("ping", _json({"t": round(time.time(), 1),
                                                        "checked": round(checked, 1) if checked else None})))
        except OSError:  # client gone
            pass
        finally:
            client.alive = False
            hub.remove(plat, client)

    def api_problems(self, q):
        self.send_json(self.platform(q).problems())

    def api_gates(self, q):
        self.send_json(self.platform(q).gates())

    def api_warnings(self, q):
        """GET /api/warnings[?p=<id>] (OWNER-UX § 6k.2): every monitored project's warnings, a P2 row per
        unmonitored one and the account and machine kinds; `p` narrows to that project plus the account and
        machine kinds (an unmonitored `p`: only its P2 row, nothing of its loop read)."""
        pid = one(q, "p")
        recs, loading = self.server.registry.warnings.answer(pid, self.optional_principal())
        s = warns_mod().summary(recs)  # loading (4.11 S006): the worker has not finished; the page shows what it has
        self.send_json({"version": 1, "generated": int(time.time()), "counts": {"warn": s["warn"], "info": s["info"]},
                        "sig": ("loading:" if loading else "") + s["sig"], "loading": loading, "warnings": recs})

    def api_owner_queue_seen(self, data):
        """POST /api/owner-queue/seen {p} (OWNER-UX § 6k.2, permission queue.seen): mark every current
        owner-queue line of the project seen (R3); the mark lives in the web state directory, never in a loop."""
        pid = data.get("p")
        if not isinstance(pid, str):
            raise field_error("missing p", "p")
        host = self.remote_mark_host(data)
        if host is not None:  # another machine's project: the hub's own mark, nothing sent there
            return self.send_json({"ok": True, "h": host, "p": pid, "seen": self.hub_marks().mark_seen(host, pid)})
        plat = self.server.registry.get(pid)
        lines = model.owner_queue(plat.loop)[-200:]
        mark = self.server.registry.warnings.seen.mark(pid, lines)
        self.send_json({"ok": True, "p": pid, "seen": mark})

    def api_deps(self, q):
        plat = self.platform(q)
        program = one(q, "program")
        if program is not None and not re.match(r"^(a|q|active):[A-Za-z0-9._-]{1,200}$", program):
            raise BadRequest("bad program")
        scope, topic, step, limit = one(q, "scope"), one(q, "topic"), one(q, "step"), one(q, "limit")
        if scope is None:
            self.send_json(plat.deps(program))
            return
        if scope not in ("project", "phase", "topic", "step"):
            raise BadRequest("scope must be project, phase, topic or step")
        if topic is not None and not TOPIC_RE.match(topic) or scope == "topic" and topic is None:
            raise BadRequest("bad topic")
        if step is not None and not STEP_RE.match(step) or scope == "step" and step is None:
            raise BadRequest("bad step")
        if limit is None:
            limit = DEPS_LIMIT
        elif not re.match(r"^[0-9]{1,4}$", limit) or not 1 <= int(limit) <= DEPS_LIMIT_MAX:
            raise BadRequest("limit must be 1 to %d" % DEPS_LIMIT_MAX)
        self.send_json(plat.deps(program, scope=scope, topic=topic, step=step, limit=int(limit)))

    def api_brief(self, q):
        plat = self.platform(q)
        program = one(q, "program")
        if program is not None and not re.match(r"^(a|q|active):[A-Za-z0-9._-]{1,200}$", program):
            raise BadRequest("bad program")
        self.send_json(plat.brief(program))

    def api_step(self, q):
        plat = self.platform(q)
        program, step = one(q, "program"), one(q, "step")
        if not step or not STEP_RE.match(step):
            raise BadRequest("bad step")
        if not program or not re.match(r"^(a|q|active):[A-Za-z0-9._-]{1,200}$", program):
            raise BadRequest("bad program")
        self.send_json(plat.step(program, step))

    # ---- Step work view (OWNER-UX § 6f, 4.5 S008): token-only routes (view.work), credentials masked ----------
    def work_target(self, q):
        """(platform, program row of the tree, step id) of a Work view request; the program key must name a
        program of the tree (its slug, never the request, names the activity folder)."""
        plat = self.platform(q)
        program, step = one(q, "program"), one(q, "step")
        if not step or not STEP_RE.match(step):
            raise BadRequest("bad step")
        if not program or not re.match(r"^(a|q|active):[A-Za-z0-9._-]{1,200}$", program):
            raise BadRequest("bad program")
        _, tree, _ = plat.tree()
        prog = next((p for p in tree["programs"] if p["key"] == program), None)
        if prog is None:
            raise NotFound("unknown program")
        return plat, prog, step

    def work_secrets(self):
        """Exact strings masked in every Work view answer: the server's write token and the token of the request."""
        auth = getattr(self.server, "auth", None)
        return tuple(s for s in (getattr(auth, "_token", None), self.given_token()) if isinstance(s, str) and s)

    def api_activity(self, q):
        """GET /api/activity?p=&program=&step=[&attempt=][&since=][&limit=] (view.work): one attempt's events (the
        running one, else the latest), from index `since` (the live feed polls with the answer's `next`), and the
        step's attempts. engine/activity.py events; every string masked."""
        plat, prog, step = self.work_target(q)
        act = activity_mod()

        def num(name, lo, hi, default):
            v = one(q, name)
            if v is None or v == "":
                return default
            if not re.match(r"^[0-9]{1,9}$", v) or not lo <= int(v) <= hi:
                raise BadRequest("bad " + name)
            return int(v)
        attempt = num("attempt", 1, 9999, None)
        since = num("since", 0, 10 ** 9, 0)
        limit = num("limit", 1, act.LIMIT_MAX, act.LIMIT_DEFAULT)
        try:
            out = act.events(plat.loop, prog.get("slug") or "", step, attempt, since, limit,
                             secrets=self.work_secrets())
        except ValueError as e:
            raise BadRequest(str(e))
        out.update({"program": prog["key"], "slug": prog.get("slug")})
        self.send_json(out)

    # ---- Live screen (OWNER-UX § 6f.2, 4.5 S009e): token-only routes (view.live), only with LOOPSTER_LIVE_VIEW=on --------
    def live_gate(self, q):
        """The platform of a Live screen request; NotFound (404) unless its LOOPSTER_LIVE_VIEW is `on` (models.conf, then
        the controls overlay), before anything of its activity is read."""
        plat = self.platform(q)
        if not plat.live_view():
            raise NotFound("the live screen is off (LOOPSTER_LIVE_VIEW)")
        return plat

    def live_num(self, q, name, lo, hi, default):
        v = one(q, name)
        if v is None or v == "":
            return default
        if not re.match(r"^[0-9]{1,9}$", v) or not lo <= int(v) <= hi:
            raise BadRequest("bad " + name)
        return int(v)

    def api_live(self, q):
        """GET /api/live?p=&program=&step=[&attempt=][&since=][&limit=] (view.live): one attempt's events (the running
        one, else the latest) from `since`, a provisional `partial` event last (`next` points at it), the running
        call with its start time and the tail of the detached job it started or waits on (engine/activity.py live)."""
        self.live_gate(q)
        plat, prog, step = self.work_target(q)
        act = activity_mod()
        attempt = self.live_num(q, "attempt", 1, 9999, None)
        since = self.live_num(q, "since", 0, 10 ** 9, 0)
        limit = self.live_num(q, "limit", 1, act.LIMIT_MAX, act.LIMIT_DEFAULT)
        try:
            out = act.live(plat.loop, prog.get("slug") or "", step, attempt, since, limit, secrets=self.work_secrets())
        except ValueError as e:
            raise BadRequest(str(e))
        out.update({"program": prog["key"], "slug": prog.get("slug")})
        self.send_json(out)

    def api_live_history(self, q):
        """GET /api/live-history?p=&program=&step=[&from=][&limit=] (view.live): the step's whole session history,
        every attempt in order, paged from the start (`from` = the answer's `next`); each attempt with rung, model,
        outcome and why it ended (the step report's attempts, OWNER-UX § 6f.1)."""
        self.live_gate(q)
        plat, prog, step = self.work_target(q)
        act, slug = activity_mod(), prog.get("slug") or ""
        start = self.live_num(q, "from", 0, 10 ** 9, 0)
        limit = self.live_num(q, "limit", 1, act.LIMIT_MAX, act.LIMIT_DEFAULT)
        ends = {}
        try:
            r = step_report_mod().report(plat.loop, slug, step, secrets=self.work_secrets(),
                                         arch=plat.archive_of(prog["key"]))
            atts = r.get("attempts") or []
            for k, a in enumerate(atts):
                why = atts[k + 1].get("why") if k + 1 < len(atts) else ""
                ends[a.get("attempt")] = {"outcome": a.get("outcome") or "", "why": why or ""}
        except Exception:  # noqa: BLE001 — no report (no metrics yet): the attempts still show, outcome from the stream
            ends = {}
        try:
            out = act.history(plat.loop, slug, step, start, limit, secrets=self.work_secrets(), ends=ends)
        except ValueError as e:
            raise BadRequest(str(e))
        out.update({"program": prog["key"], "slug": slug})
        self.send_json(out)

    def api_live_follow(self, q):
        """GET /api/live-follow?p= (view.live): what follow mode shows now: the running steps, or between steps the
        next step (or next program) and what the runner waits for (engine/activity.py follow)."""
        plat = self.live_gate(q)
        self.send_json(dict(activity_mod().follow(plat.loop, plat.runner_active()), project=plat.id))

    def api_step_reports(self, q):
        """GET /api/step-reports?p= (OWNER-UX § 6f.1, no token): the Finished steps table's "How it went" cell of
        every finished step, keyed by step key: verdict, its text, the top reason, the marks and the first
        reasons (sentences only, never a command)."""
        plat = self.platform(q)
        self.send_json({"version": 1, "reports": plat.step_reports()})

    def api_step_report(self, q):
        """GET /api/step-report?p=&program=&step= (OWNER-UX § 6f.1): one step's whole report. Without a token
        that holds view.work the longest calls and the repeated commands are left out (`locked`); verdict,
        reasons, kinds and minutes always show."""
        plat, prog, step = self.work_target(q)
        who = self.optional_principal()
        unlocked = who is not None and who.holds("view.work") and who.in_scope("view.work", plat.id)[0]
        SR = step_report_mod()
        r = SR.report(plat.loop, prog.get("slug") or "", step, secrets=self.work_secrets(),
                      arch=plat.archive_of(prog["key"]))
        r = dict(r, locked=False) if unlocked else SR.locked(r)
        r.update({"program": prog["key"], "slug": prog.get("slug")})
        self.send_json(r)

    def api_diff(self, q):
        """GET /api/diff?p=&program=&step= (view.work): the per-file diffs of the step's commits (those the Step
        dialog lists), masked, each file and the whole answer capped (engine/activity.py diffs)."""
        plat, prog, step = self.work_target(q)
        commits = plat.step(prog["key"], step)["commits"]
        out = activity_mod().diffs(plat.root, commits, secrets=self.work_secrets())
        out.update({"program": prog["key"], "step": step})
        self.send_json(out)

    # ---- chart series (CHARTS § 5) -----------------------------------------------------------------------
    def send_answer(self, version, args, body):
        etag = '"%s-%s"' % (version, hashlib.sha1(_json(args).encode()).hexdigest()[:10])
        if self.headers.get("If-None-Match") == etag:
            return self.send(304, headers=(("ETag", etag),))
        self.send(200, body, headers=(("ETag", etag),))

    def cached_answer(self, plat, args, make):
        """304 before any work when the tree is cached at this version and the ETag matches; else the answer.
        The wait bands' mark joins the args: loopster.log is not in the tree version (S007)."""
        args = list(args) + [plat.waits_mark()]
        version = plat.tree_version()
        etag = '"%s-%s"' % (version, hashlib.sha1(_json(args).encode()).hexdigest()[:10])
        if self.headers.get("If-None-Match") == etag and plat._tree[0] == version:
            return self.send(304, headers=(("ETag", etag),))
        version, body = plat.answer(args, make)
        self.send_answer(version, args, body)

    def api_series(self, q):
        series_check(q, ("p", "level", "key", "unit", "from", "to", "points"))
        plat = self.platform(q)
        level = one(q, "level")
        if level not in SERIES_LEVELS:
            raise BadRequest("bad level")
        key = series_key(q)
        if level == "phase":
            key = key or "all"
        elif key is None:
            raise BadRequest("missing key")
        unit = series_unit(q)
        lo, hi = series_range(q)
        n = series_points(q)
        self.cached_answer(plat, ["series", level, key, unit, lo, hi, n],
                           lambda version, tree: plat.series(version, tree, level, key, unit, lo, hi, n))

    def api_timeline(self, q):
        series_check(q, ("p", "key", "from", "to"))
        plat = self.platform(q)
        key = series_key(q) or "build"
        lo, hi = series_range(q)
        self.cached_answer(plat, ["timeline", key, lo, hi],
                           lambda version, tree: plat.timeline(version, tree, key, lo, hi))

    def api_hub_hosts(self, q):
        """Hub view (FEATURES § 10.4): "this machine" from its own discovery, then a card per hosts.conf host."""
        poller = self.hub_poller()
        local = dump_summary(self.server.registry)
        cards = [{"name": hub_mod().LOCAL, "label": "this machine", "local": True, "ok": True, "updated": int(time.time()),
                  "error": None, "kit_version": local["kit_version"], "host_label": local["host_label"],
                  "tz": local["tz"], "generated": local["generated"], "platforms": local["platforms"]}]
        for k in ("accounts", "sessions"):
            if k in local:
                cards[0][k] = local[k]
        # FEATURES § 13.6: accounts and sessions only for a token with sessions.view (+ hub.view for the host)
        who = self.optional_principal()
        out = []
        for c in cards + poller.cards():
            c = dict(c)
            c.pop("overview", None)  # § 19.2: served by /api/overview only
            if not c.get("local") and (poller.hosts.get(c.get("name")) or {}).get("found"):
                c["remembered"] = True
            marks = {} if c.get("local") else self.hub_marks().view(str(c.get("name")))
            if marks and isinstance(c.get("platforms"), list):  # HUB-REMOTE § 3.2: the hub's own marks per project
                c["platforms"] = [dict(r, monitored=False) if isinstance(r, dict) and
                                  (marks.get(r.get("id")) or {}).get("monitored") is False else r
                                  for r in c["platforms"]]  # HUB-REMOTE § 1.6: a found machine the hub remembers; the page offers Remove
            ok = who is not None and who.holds("sessions.view")
            if ok and not c.get("local"):
                ok = who.holds("hub.view") and who.in_scope("hub.view", host=c.get("name"))[0]
            if not ok:
                c.pop("accounts", None)
                c.pop("sessions", None)
            out.append(c)
        body = {"read_only": True, "error": self.server.hub_error, "hosts": out}
        found = getattr(self.server, "hub_found", None)
        if found is not None and who is not None and who.holds("hub.machines"):  # HUB-REMOTE § 1.8
            body["found"] = self.found_for_page(found, who)
        self.send_json(body)

    def found_for_page(self, found, who):
        """The found list with each machine's paste line and the hint texts (HUB-REMOTE § 1.3, § 1.7). The line has
        `--level` only for a token holding `hub.levels` for that machine, and only once a level other than the
        default "off" was chosen there, so pasting it never lowers the machine's own level by surprise."""
        H, finder, levels = hub_mod(), self.server.hub_finder, {}
        if finder is not None and who.holds("hub.levels"):
            with self.server.hub_find_lock:
                for r in found.get("found") or []:
                    e = finder.store.get(r.get("name"))
                    if e and e.get("control") not in (None, "off") and who.in_scope("hub.levels", host=e["name"])[0]:
                        levels[e["name"]] = e["control"]
        return H.found_view(found, hub_label(), H.pub_blob(H.KEY_PATH + ".pub"), H.pub_blob(H.CTL_KEY_PATH + ".pub"),
                            levels)

    def api_hub_machines(self, data):
        """POST /api/hub/machines {op: keys|check|hide|remove|level, name, level} (HUB-REMOTE § 1.8): the found
        machines' buttons. Permissions in request_needs; every call goes to <web state>/hub-machines.log."""
        self.hub_poller()
        H, op = hub_mod(), data.get("op")
        extra = set(data) - {"op", "name", "level"}
        if extra:
            raise field_error("unknown field %s" % str(sorted(extra)[0])[:40], "body")
        if op not in HUB_MACHINE_OPS + ("level",):
            raise field_error("unknown op", "op")
        name, level, out = data.get("name"), data.get("level"), {"ok": True, "op": op}
        if op == "keys":
            out.update(hub_make_keys())
            name = None
        else:
            finder = self.server.hub_finder
            if finder is None:
                raise NotFound("this hub does not look for machines")
            if not isinstance(name, str):
                raise field_error("missing name", "name")
            if op == "level" and level not in H.CONTROL_VALUES:
                raise field_error("level must be one of " + ", ".join(H.CONTROL_VALUES), "level")
            with self.server.hub_find_lock:
                store = finder.store
                e = store.get(name)
                if e is None:
                    raise NotFound("unknown machine")
                if op == "check":
                    if not finder.check_now(name):
                        raise Conflict("This machine was checked a moment ago. Try again in a few seconds.")
                else:
                    pids = finder.open.get(hubfind_mod().machine_resolved(e)["identity"], [])
                    with store.transaction():
                        done = store.set_control(name, level) if op == "level" else \
                            store.hide(name, pids, time.time()) if op == "hide" else store.remove(name, pids, time.time())
                    if not done:
                        raise NotFound("unknown machine")
                    self.server.hub_found = finder.view()
            if op == "remove":
                out["forget"] = "loopster hub forget --hub %s" % hub_label()
        H.audit_action(os.path.join(state_dir(), "hub-machines.log"),
                       {"t": int(time.time()), "op": op, "machine": name,
                        "level": level if op == "level" else None, "actor": self.actor()})
        self.send_json(out)

    def api_hub_platform(self, q):
        poller = self.hub_poller()
        h, pid = one(q, "h"), one(q, "p")
        if not h or not pid or not ID_RE.match(pid):
            raise BadRequest("missing or bad h or p")
        if h == hub_mod().LOCAL:
            plat = self.server.registry.get(pid)
            return self.send_json(dict(dump_platform(plat), host=h, ok=True, updated=int(time.time()), error=None))
        if h not in poller.hosts:
            raise NotFound("unknown host")
        summ = poller.entry(h)["data"] or {}
        if summ.get("forced") is False:  # HUB-REMOTE § 2.1: such a machine is asked for nothing but the summary
            return self.send(409, json.dumps(hub_read_refusal(h, "forced")).encode())
        e = poller.entry(h, "platform", pid)
        d = e["data"] or {}
        out = {"host": h, "ok": e["error"] is None and e["data"] is not None, "updated": e["at"],
               "error": e["error"], "snapshot": d.get("snapshot"), "tree": d.get("tree"), "log": d.get("log")}
        # § 2.2: the bundle's extras only for a token with hub.view for this machine, and (§ 3.1) only while both
        # this hub's level for it and the machine's own are `view` or more
        H = hub_mod()
        level = H.effective_level(poller.hosts[h]["control"], summ.get("remote_control"))
        who = self.optional_principal() if H.LEVELS[level] >= H.LEVELS["view"] else None
        if who is not None and who.holds("hub.view") and who.in_scope("hub.view", host=h)[0]:
            out.update({k: d[k] for k in hub_mod().EXTRA_KEYS if k in d})
        self.send_json(out)

    def api_hub_get(self, q):
        """GET /api/hub/get?h=<machine>&path=<route and query> (HUB-REMOTE § 2.2, § 2.4): one allow-listed read of
        a remote project, from the bundle or the hub's cache when young enough, else over SSH. `hub.view` and the
        route's own permission are checked before this (`request_needs`), on every request, a cache hit too."""
        H = hub_mod()
        poller = self.hub_poller()
        h, path = one(q, "h"), one(q, "path")
        if not h or not path:
            raise BadRequest("missing h or path")
        if h == H.LOCAL:
            raise BadRequest("this machine: use its own page")
        route, pairs = hub_get_path(path)
        if h not in poller.hosts:
            raise NotFound("unknown host")
        if self.hub_read_needs(poller, h):
            return
        if route in H.SESSION_READS:  # HUB-REMOTE § 2.1: accounts, sessions and cloud from one `sessions` read
            return self.hub_read(poller, h, route, pairs, read=poller.sessions_read)
        self.hub_read(poller, h, route, pairs, poller.stream_read(h, route, pairs))

    def hub_read_needs(self, poller, h):
        """Send the 409 refusal and return True when machine H answers only its summary (HUB-REMOTE § 2.1, § 5.6):
        a hub key without its limit, a machine older than 4.12, or a level below `view` on either side."""
        H = hub_mod()
        e = poller.entry(h)
        summ = e["data"]
        if summ is None:
            raise ChildFailed(502, "No answer from %s yet: %s" % (h, e["error"] or "try again in a moment."))
        needs = None
        if summ.get("forced") is False:
            needs = "forced"
        elif (summ.get("remote_api") or 1) < 2:
            needs = "4.12"
        elif H.LEVELS[H.effective_level(poller.hosts[h]["control"], summ.get("remote_control"))] < H.LEVELS["view"]:
            needs = "view" if H.LEVELS.get(summ.get("remote_control"), 0) < H.LEVELS["view"] else "hub-view"
        if needs:
            self.send(409, json.dumps(hub_read_refusal(h, needs)).encode())
        return needs is not None

    def hub_read(self, poller, h, route, pairs, got=None, read=None):
        """Send GOT, else one read of machine H (READ, default `Poller.read`: bundle, cache, else `get`), its
        refusals in plain words."""
        H = hub_mod()
        try:
            status, answer = got or (read or poller.read)(h, route, pairs)
        except H.ReadRefused as err:
            if err.kind == "query":
                raise BadRequest("This read has a value that cannot be sent to another machine.")
            if err.kind == "route":
                raise BadRequest("This part of the page cannot be read from another machine.")
            if err.kind == "cap":
                raise ChildFailed(502, "The answer from %s is too large to show here." % h)
            return self.send(409, json.dumps(hub_read_refusal(h, "view" if err.kind == "level" else "4.12")).encode())
        except ValueError as err:
            raise ChildFailed(502, "%s: %s" % (h, err))
        self.send(status, json.dumps(answer).encode())

    def api_hub_live_follow(self, q):
        """GET /api/hub/live-follow?h=<machine>&p=<id>[&pins=<program>/<step>,…] (HUB-REMOTE § 2.3; view.live and
        hub.view for that machine): what a remote project's Live screen follow mode shows, from the machine's one
        long-lived stream (started or kept by this read, restarted when the pins change; `/api/live` through
        `/api/hub/get` is then answered from it). The third machine's screen, or a stream that failed, reads
        `get /api/live-follow` instead (5 s cache)."""
        H = hub_mod()
        poller = self.hub_poller()
        h, pid = one(q, "h"), one(q, "p")
        if not h or not pid or not ID_RE.match(pid):
            raise BadRequest("missing or bad h or p")
        if h == H.LOCAL:
            raise BadRequest("this machine: use its own page")
        if h not in poller.hosts:
            raise NotFound("unknown host")
        pins = [x for x in (one(q, "pins") or "").split(",") if x]
        try:
            H.remote_command(poller.hosts[h], "follow", [pid] + pins)
        except ValueError:
            raise BadRequest("bad pins")
        if self.hub_read_needs(poller, h):
            return
        try:
            got = poller.live_follow(h, pid, pins)
        except ValueError:
            raise BadRequest("bad pins")
        self.hub_read(poller, h, "/api/live-follow", [("p", pid)], got)

    def api_hub_action(self, data):
        """POST /api/hub/action {h, p, verb, args, confirm} (FEATURES § 12.7): token and Origin (do_POST), the
        host's effective level, the same argument shapes as the local routes, one action at a time per host, at
        most 30 a minute; the request goes on the control key's stdin; audit line in hub-actions.log."""
        poller = self.hub_poller()
        H = hub_mod()
        extra = set(data) - {"h", "p", "verb", "args", "confirm"}
        if extra:
            raise field_error("unknown field %s" % str(sorted(extra)[0])[:40], "body")
        name, pid, verb = data.get("h"), data.get("p"), data.get("verb")
        if name == H.LOCAL:
            raise field_error("this machine: use its own controls", "h")
        if not isinstance(name, str) or name not in poller.hosts:
            raise NotFound("unknown host")
        if not isinstance(pid, str) or not ID_RE.match(pid):
            raise field_error("bad p", "p")
        if not isinstance(verb, str) or H.verb_level(verb) is None:
            raise field_error("unknown verb", "verb")
        args = data.get("args")
        args = {} if args is None else args
        if not isinstance(args, dict):
            raise field_error("args must be an object", "args")
        confirm = data.get("confirm")
        hub_precheck(args, confirm, verb, windows=self.hub_machine_os(poller, name) == "windows")
        level = poller.level(name)
        known = [r.get("id") for r in (poller.entry(name)["data"] or {}).get("platforms") or []]
        if level != "off" and pid not in known:
            raise NotFound("unknown platform on this host")
        if not H.verb_allowed(verb, level):
            raise ChildFailed(403, "remote control is off for this host: hosts.conf control and the remote's "
                                   "remote_control must both allow it" if level == "off" else
                              "%s needs %s on both sides (this host: %s)" % (
                                  verb, "runner buttons" if H.verb_level(verb) == "actions" else "full control",
                                  level))
        if H.verb_api(verb) > 1 and ((poller.entry(name)["data"] or {}).get("remote_api") or 1) < H.verb_api(verb):
            raise Conflict(HUB_READ_REFUSALS["4.12"] % name)  # an older machine never gets a 4.12 verb (§ 3.2)
        actor = "hub:%s:%s" % (hub_label(), self.principal.id if self.principal is not None else "admin")
        request = {"remote_action": 1, "rid": secrets.token_hex(8), "verb": verb, "platform": pid, "args": args,
                   "confirm": confirm, "actor": actor}
        gate = self.server.hub_actions
        try:
            gate.acquire(name)
        except H.GateBusy as e:
            raise Conflict(str(e))
        except H.GateRate as e:
            raise ChildFailed(429, str(e))
        try:
            status, ans = H.run_action(poller.hosts[name], request, ssh=poller.ssh, os_kind=poller.detected.get(name))
        finally:
            gate.release(name)
            poller.after_action(name, pid, verb)
        row = {"t": int(time.time()), "host": name, "platform": pid, "verb": verb, "actor": actor,
               "status": status, "rid": request["rid"]}
        row.update(problem_args(verb, args, confirm) if verb in PROBLEM_VERB_KEYS else
                   remote_args(verb, args) or {})  # step id, chat kind and length, cloud action, policy keys (§ 6.4)
        H.audit_action(os.path.join(state_dir(), "hub-actions.log"), row)
        if not ans["ok"]:
            return self.post_error(status, ans["error"], ans.get("field"))
        self.send(status if status in (200, 202) else 200,
                  json.dumps({"ok": True, "host": name, "status": status, "result": ans["result"]}).encode())

    @staticmethod
    def hub_machine_os(poller, name):
        """The machine's system as the hub knows it (windows, posix or auto): what the poller detected, else the
        host entry's `os` (a found machine's too), else the dump's; never this hub's own system."""
        kind = poller.detected.get(name) or poller.hosts[name].get("os")
        if kind in (None, "auto"):
            kind = (poller.entry(name)["data"] or {}).get("os") or "auto"
        return kind

    def hub_poller(self):
        poller = getattr(self.server, "hub_poller", None)
        if poller is None:
            raise NotFound("not a hub (start with --hub)")
        return poller

    def hub_marks(self):
        marks = getattr(self.server, "hub_marks", None)
        if marks is None:
            marks = self.server.hub_marks = HubMarks()
        return marks

    def remote_mark_host(self, data):
        """The machine named by `h` of POST /api/monitor or /api/owner-queue/seen (HUB-REMOTE § 3.2), or None for
        this machine (no `h`, or "local"). An unknown machine is 404, a bad `h` or `p` 400."""
        host = data.get("h")
        if host is None or host == hub_mod().LOCAL:
            return None
        if not isinstance(host, str) or not host:
            raise field_error("bad h", "h")
        if host not in self.hub_poller().hosts:
            raise NotFound("unknown host")
        if not ID_RE.match(data.get("p") or ""):
            raise field_error("bad p", "p")
        return host

    def api_series_projects(self, q):
        """Cross-project series (CHARTS § 5.2): each platform's part cached per its own version and unit."""
        series_check(q, ("unit", "from", "to", "points"))
        unit = series_unit(q)
        lo, hi = series_range(q)
        n = series_points(q)
        plats = sorted(self.server.registry.monitored().values(), key=lambda p: (p.name, p.id))
        args = ["projects", unit, lo, hi, n]
        vers = sorted("%s:%s" % (p.id, p.tree_version()) for p in plats)
        version = hashlib.sha1("|".join(vers).encode()).hexdigest()[:16]
        etag = '"%s-%s"' % (version, hashlib.sha1(_json(args).encode()).hexdigest()[:10])
        if self.headers.get("If-None-Match") == etag and all(p._tree[0] == p.tree_version() for p in plats):
            return self.send(304, headers=(("ETag", etag),))
        series, errors, vers = [], [], []
        for p in plats:
            try:
                v, s = p.project_series(unit)
            except Exception:  # a platform whose tree fails to load is listed, never fatal (no path leaks)
                errors.append({"p": p.id, "error": "tree failed to load"})
                continue
            vers.append("%s:%s" % (p.id, v))
            series.append(s)
        version = hashlib.sha1("|".join(sorted(vers + ["%s:error" % e["p"] for e in errors])).encode()).hexdigest()[:16]
        now = int(time.time())
        d = {"version": version, "level": "project", "key": "all", "unit": unit, "now": now, "totals_as_of": now,
             "series": series, "errors": errors}
        model.decimate_payload(d, n, lo, hi)
        self.send_answer(version, args, _json(d).encode())


def token_panel(all_rows, st, plan, now):
    """The TOKENS panel figures of kit/dashboard.py token_lines() as data (numbers, epoch seconds, fractions).
    rows = the build's records (program starts with the build prefix, else the program's own)."""
    n = S.num
    b = st.get("build") or {}
    prefix = b.get("prefix") or st.get("program") or ""
    rows = [r for r in all_rows if prefix and str(r.get("program", "")).startswith(prefix)]
    live = n((st.get("current") or {}).get("tokens_so_far"))
    week = (plan or {}).get("seven_day") or {}
    w_start = week["resets_at"] - 7 * 86400 if n(week.get("resets_at")) else now - 7 * 86400
    in_week = [r for r in all_rows if n(r.get("ended")) >= w_start]
    last = {}
    for r in rows:
        if r.get("outcome") == "done" and not r.get("kind"):
            last[(r.get("program"), r.get("step"))] = r
    per_step = {}
    for r in rows:
        if r.get("kind"):  # a verifier session: in spend, cost and the mix, not in efficiency or step sizes
            continue
        k = (r.get("program"), r.get("step"))
        per_step[k] = per_step.get(k, 0) + n(r.get("tokens_total"))
    done_exp = sum(n(r.get("est_tokens")) for r in last.values())
    done_spent = sum(per_step[k] for k in last)
    sizes = sorted(per_step[k] for k in last)
    parts = {"cache_read": 0, "cache_write": 0, "input": 0, "output": 0}
    models = {}
    for r in rows:
        t = r.get("tokens") if isinstance(r.get("tokens"), dict) else {}
        for k in parts:
            parts[k] += n(t.get(k))
        pm = r.get("per_model") if isinstance(r.get("per_model"), dict) else {}
        for name, m in pm.items():
            fam = next((f for f in ("fable", "opus", "sonnet", "haiku") if f in name), name)
            models[fam] = models.get(fam, 0) + n((m or {}).get("total") if isinstance(m, dict) else 0)
        if r.get("kind") and not pm:  # a verifier record: its rung's model takes its tokens
            fam = str(r.get("rung") or "?").split("-", 1)[0]
            models[fam] = models.get(fam, 0) + n(r.get("tokens_total"))
    exp_left = n(b.get("expected_tokens_left"))
    return {
        "spent": sum(n(r.get("tokens_total")) for r in rows) + live, "cost": sum(model.lm.cost_usd(r) or 0.0 for r in rows),
        "sessions": len(rows), "week_tokens": sum(n(r.get("tokens_total")) for r in in_week) + live,
        "week_cost": sum(model.lm.cost_usd(r) or 0.0 for r in in_week), "week_start": w_start,
        "week_known": bool(n(week.get("resets_at"))), "expected_build": done_exp + exp_left, "expected_left": exp_left,
        "projected_left": b.get("projected_tokens_left"), "efficiency": (done_spent / done_exp) if done_exp else None,
        "finished": len(last),
        "last_hour": sum(n(r.get("tokens_total")) for r in all_rows if n(r.get("ended")) >= now - 3600) + live,
        "day_rate": sum(n(r.get("tokens_total")) for r in all_rows if n(r.get("ended")) >= now - 86400) / 24.0,
        "median_step": sizes[len(sizes) // 2] if sizes else 0, "mix": parts,
        "models": sorted(models.items(), key=lambda kv: -kv[1]), "live": live,
    }


def sse(event, data):
    return ("event: %s\n" % event + "".join("data: %s\n" % line for line in data.split("\n")) + "\n").encode()


def one(q, name):
    v = q.get(name)
    if v is None:
        return None
    if len(v) != 1:
        raise BadRequest("repeated %s" % name)
    return v[0]


def series_check(q, allowed):
    """400 on an argument outside `allowed` or a repeated one (CHARTS § 5.1: anything else → 400)."""
    for k in q:
        if k not in allowed:
            raise BadRequest("unknown argument")
        one(q, k)


def series_key(q):
    key = one(q, "key")
    if key is not None and not SERIES_KEY_RE.match(key):
        raise BadRequest("bad key")
    return key


def series_unit(q):
    unit = one(q, "unit") or "steps"
    if unit not in SERIES_UNITS:
        raise BadRequest("bad unit")
    return unit


def series_range(q):
    """(from, to) integer epochs or None: 0 ≤ from < to ≤ now + 400 days."""
    out = []
    for name in ("from", "to"):
        v = one(q, name)
        if v is not None and not EPOCH_RE.match(v):
            raise BadRequest("bad %s" % name)
        out.append(None if v is None else int(v))
    lo, hi = out
    limit = int(time.time()) + RANGE_AHEAD
    if (hi is not None and hi > limit) or (lo is not None and lo >= (limit if hi is None else hi)):
        raise BadRequest("bad range")
    return lo, hi


def series_points(q):
    v = one(q, "points")
    if v is None:
        return POINTS_DEFAULT
    if not POINTS_RE.match(v):
        raise BadRequest("bad points")
    return max(POINTS_MIN, min(POINTS_MAX, int(v)))


def scheduler_running():
    """True when the machine scheduler (FEATURES § 12.6) runs; False when it does not or cannot be read."""
    try:
        return bool(_engine("scheduler").running_pid())
    except Exception:  # noqa: BLE001 — a display value: an older kit or a broken pid file reads as not running
        return False


def field_error(msg, field):
    e = BadRequest(msg)
    e.field = field
    return e


def ctl_match(value, rx, field):
    if not isinstance(value, str) or not rx.match(value):
        raise field_error("bad %s" % field, field)
    return value


def ctl_text(value, field, limit, empty=False, multiline=False):
    """Free text: a string of at most LIMIT characters, no control characters (newlines and tabs only when
    MULTILINE)."""
    if not isinstance(value, str) or (not empty and not value.strip()) or len(value) > limit:
        raise field_error("%s must be text of 1-%d characters" % (field, limit), field)
    allowed = "\n\t" if multiline else ""
    if any((ord(c) < 32 and c not in allowed) or ord(c) == 127 for c in value):
        raise field_error("%s holds control characters" % field, field)
    return value


def ctl_key(data):
    key = data.get("key")
    if not isinstance(key, str) or not CTL_KEY_RE.match(key):
        raise field_error("bad key", "key")
    try:
        import controls as C  # the kit's catalogue next to this server (kit/ or ~/.claude/loopster/)
        if key not in C.CATALOGUE:
            raise field_error("unknown key %s" % key, "key")
    except ImportError:
        pass
    return key


def kit_controls():
    """The kit's own controls.py next to this server (kit/ or ~/.claude/loopster/): the machine policy."""
    import controls
    return controls


def write_temp_text(text):
    """Free text for a child: a 0600 file in $LOOPSTER_WEB_STATE/tmp/ (never argv text)."""
    d = os.path.join(state_dir(), "tmp")
    os.makedirs(d, mode=0o700, exist_ok=True)
    fd, path = tempfile.mkstemp(prefix="text.", dir=d)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def _engine(name):
    """A module of the kit's own engine/ (kit/engine or <kit home>/engine), never platform code."""
    eng = os.path.join(os.path.dirname(WEB), "engine")
    if eng not in sys.path:
        sys.path.append(eng)
    import importlib
    return importlib.import_module(name)


def editor_common():
    return _engine("common")


def perms_mod():
    return _engine("permissions")


def hosts_conf_names():
    """The host names of <kit home>/hosts.conf for the Tokens panel's host picker; [] without a usable file."""
    hub = hub_mod()
    try:
        return [h["name"] for h in hub.read_hosts(hub.default_hosts_file())]
    except hub.HostsError:
        return []


def remembered_machine_names():
    """The names in <kit home>/hub-machines.json (HUB-REMOTE § 1.8), read only; [] without a usable file."""
    hf = hubfind_mod()
    try:
        with open(hf.machines_path(), "r", encoding="utf-8") as f:
            return [e["name"] for e in hf.parse_machines(f.read(1024 * 1024 + 1))[0]]
    except (OSError, ValueError, UnicodeDecodeError):
        return []


def hub_make_keys():
    """The page's "Create the hub keys" (HUB-REMOTE § 1.7): the two key files of `loopster hub key`, made by the
    same `ssh-keygen` call when missing; a key that exists (or half of one) is never replaced."""
    import shutil
    H = hub_mod()
    out = {"created": [], "kept": []}
    for kind, key, comment in (("read", H.KEY_PATH, "loop-hub"), ("control", H.CTL_KEY_PATH, "loop-hub-ctl")):
        path = os.path.expanduser(key)
        if os.path.lexists(path) or os.path.lexists(path + ".pub"):
            out["kept"].append(kind)
            continue
        keygen = shutil.which(os.environ.get("LOOPSTER_HUB_SSH_KEYGEN") or "ssh-keygen")
        if not keygen:
            raise ChildFailed(503, "The hub keys could not be made: ssh-keygen is missing. Install the OpenSSH client.")
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        done = subprocess.run([keygen, "-q", "-t", "ed25519", "-N", "", "-C", comment, "-f", path],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        if done.returncode != 0:
            raise ChildFailed(500, "The hub keys could not be made: ssh-keygen failed.")
        out["created"].append(kind)
    return out


def tokens_mod():
    return _engine("tokens")


def editor_templates():
    return _engine("templates")


def editor_ladder(plat):
    """The platform's LOOPSTER_LADDER without a child: its overlay, else models.conf parsed (never sourced), else
    the environment, else the kit ladder."""
    try:
        with open(os.path.join(plat.loop, ".state", "controls.json"), encoding="utf-8") as f:
            v = (json.load(f).get("values") or {}).get("LOOPSTER_LADDER")
        if isinstance(v, str) and v.split():
            return v.split()
    except (OSError, ValueError, AttributeError):
        pass
    conf = os.path.join(plat.loop, "models.conf")
    try:
        v = os_compat.read_models_conf(conf, keys={"LOOPSTER_LADDER"}).get("LOOPSTER_LADDER") if os.path.isfile(conf) else None
    except Exception:
        v = None
    v = v or os.environ.get("LOOPSTER_LADDER")
    return v.split() if v and v.split() else None


def editor_records(plat):
    lm = model.lm
    return lm.load_records(lm.history_files(plat.loop))


def editor_lint(plat, text):
    return _engine("plan_lint").lint(text, ladder=editor_ladder(plat), records=editor_records(plat))


def editor_estimate(plat, draft):
    """FEATURES § 9.4: per pending step est/tok from its tag, else the rung's calibrated median ("auto");
    totals and per rung."""
    PL = _engine("plan_lint")
    cal = model.lm.calibration(plat.loop, editor_records(plat))
    steps, total = [], {"steps": 0, "minutes": 0.0, "tokens": 0}
    per = {}
    for sec in draft.get("sections") or []:
        for st in sec.get("steps") or []:
            if st.get("mark", " ") != " ":
                continue
            rung = st.get("rung") or ""
            secs, tok, src = cal.get(rung) or (None, None, None)
            m = PL.EST_RE.match(st.get("est") or "")
            mins = (int(m.group(1) or 0) * 60 + int(m.group(2) or 0) + int(m.group(3) or 0) / 60.0) if m else None
            est_auto = mins is None and secs is not None
            mins = mins if mins is not None else (secs / 60.0 if secs is not None else 0.0)
            t = PL._tokens(st.get("tok") or "")
            tok_auto = t is None and tok is not None
            t = int(t) if t is not None else int(tok or 0)
            steps.append({"id": st["id"], "rung": rung, "minutes": round(mins, 1), "tokens": t,
                          "est_auto": est_auto, "tok_auto": tok_auto, "source": src if (est_auto or tok_auto) else "tag"})
            total["steps"] += 1
            total["minutes"] += mins
            total["tokens"] += t
            r = per.setdefault(rung or "-", {"steps": 0, "minutes": 0.0, "tokens": 0})
            r["steps"] += 1
            r["minutes"] += mins
            r["tokens"] += t
    total["minutes"] = round(total["minutes"], 1)
    for r in per.values():
        r["minutes"] = round(r["minutes"], 1)
    return {"steps": steps, "total": total, "per_rung": per}


def old_kit_view(plat):
    """The controls view of a platform older than 3.7: read only, nothing under its loopster/.state/ written."""
    stop_flag = os.path.exists(os.path.join(plat.root, ".git", "loop-stop"))
    cron = _run([os.environ.get("LOOPSTER_CRONTAB_BIN", "crontab"), "-l"])
    autostart = plat.root in cron_roots(cron)
    inst = None
    try:
        with open(os.path.join(str(config.kit_home()), "VERSION"), encoding="utf-8") as f:
            inst = f.read(40).strip() or None
    except OSError:
        pass
    return {"kit_installed": inst, "catalogue": [], "values": {}, "errors": [], "overrides": {},
            "overlay_error": None,
            "state": {"runner_active": plat.runner_active(), "stop_flag": stop_flag, "autostart": autostart},
            "requests": {"pending": [], "failed": []}, "audit": [], "presets": {"builtin": [], "owner": []}}


ROUTES = {"/api/notify": Handler.api_notify, "/api/platforms": Handler.api_platforms, "/api/overview": Handler.api_overview, "/api/health": Handler.api_health, "/api/config": Handler.api_config, "/api/snapshot": Handler.api_snapshot,
          "/api/tree": Handler.api_tree, "/api/log": Handler.api_log, "/api/step": Handler.api_step,
          "/api/problems": Handler.api_problems, "/api/gates": Handler.api_gates, "/api/warnings": Handler.api_warnings, "/api/deps": Handler.api_deps, "/api/brief": Handler.api_brief,
          "/events": Handler.events, "/api/controls": Handler.api_controls, "/api/policy": Handler.api_policy,
          "/api/series": Handler.api_series, "/api/series/projects": Handler.api_series_projects,
          "/api/timeline": Handler.api_timeline, "/api/undo-plan": Handler.api_undo_plan,
          "/api/drafts": Handler.api_drafts, "/api/draft": Handler.api_draft, "/api/draft/base": Handler.api_draft_base,
          "/api/templates": Handler.api_templates, "/api/template": Handler.api_template,
          "/api/hub/hosts": Handler.api_hub_hosts, "/api/hub/platform": Handler.api_hub_platform,
          "/api/hub/get": Handler.api_hub_get, "/api/hub/live-follow": Handler.api_hub_live_follow,
          "/api/sessions/events": Handler.api_session_events, "/api/accounts": Handler.api_accounts,
          "/api/sessions": Handler.api_sessions, "/api/cloud": Handler.api_cloud,
          "/api/schedule": Handler.api_schedule, "/api/channels": Handler.api_channels,
          "/api/channel/poll": Handler.api_channel_poll, "/api/chat": Handler.api_chat,
          "/api/tokens": Handler.api_tokens, "/api/token/me": Handler.api_token_me,
          "/api/permissions": Handler.api_permissions,
          "/api/activity": Handler.api_activity, "/api/diff": Handler.api_diff,
          "/api/step-reports": Handler.api_step_reports, "/api/step-report": Handler.api_step_report,
          "/api/live": Handler.api_live, "/api/live-history": Handler.api_live_history,
          "/api/live-follow": Handler.api_live_follow, "/api/docs": Handler.api_docs}
# GET routes by prefix (OWNER-UX § 6g): the name after the prefix is checked against DOCS_PAGE_RE / docs_image
DOCS_PAGE_PREFIX, DOCS_IMAGE_PREFIX = "/api/docs/", "/docs/images/"
PREFIX_ROUTES = ("/api/docs/<page>", "/docs/images/<file>")
# POST routes (CONTROLS § 6.6.1); POST_NO_TOKEN routes skip only the X-Loop-Token check (§ 9: what-if)
POST_ROUTES = {"/api/token/rotate": Handler.api_token_rotate, "/api/control": Handler.api_control,
               "/api/action": Handler.api_action, "/api/policy": Handler.api_policy_post,
               "/api/whatif": Handler.api_whatif, "/api/draft": Handler.api_draft_post,
               "/api/draft/check": Handler.api_draft_check, "/api/draft/submit": Handler.api_draft_submit,
               "/api/cloud": Handler.api_cloud_post, "/api/hub/action": Handler.api_hub_action,
               "/api/hub/machines": Handler.api_hub_machines,
               "/api/chat": Handler.api_chat_post, "/api/tokens": Handler.api_tokens_post,
               "/api/monitor": Handler.api_monitor, "/api/owner-queue/seen": Handler.api_owner_queue_seen}
POST_NO_TOKEN = frozenset({"/api/whatif", "/api/draft/check"})
# OWNER-UX § 6f (4.5 S008): the Work view routes answer a request without any token with 403 (nothing streamed)
# § 6f.2 (4.5 S009e): so do the Live screen routes (view.live), and they answer 404 while LOOPSTER_LIVE_VIEW is off
WORK_ROUTES = frozenset({"/api/activity", "/api/diff", "/api/live", "/api/live-history", "/api/live-follow"})
DRAFT_ROUTES = frozenset({"/api/draft", "/api/draft/check", "/api/draft/submit"})
# OWNER-UX § 6c.2 D: routes whose `p` is not a project of this server's monitoring (the switch itself; the hub's
# remote ids, while its local platform goes through Registry.get)
MONITOR_FREE = frozenset({"/api/monitor", "/api/hub/action", "/api/hub/platform", "/api/hub/get", "/api/hub/live-follow",
                          "/api/warnings"})  # § 6k.2: an unmonitored `p` gives its P2 row, nothing read
HUB_MACHINE_OPS = ("keys", "check", "hide", "remove")  # HUB-REMOTE § 1.8 (hub.machines); `level`: hub.levels
HUB_ACTION_ROUTE = "/api/hub/action"  # FEATURES § 12.7: body up to DRAFT_POST_MAX (a draft can ride in it)
# Claude Code http hooks (FEATURES § 12.3): own checks (loopback peer, account secret), no write token or Origin
HOOK_ROUTE = "/api/hooks/event"
# the preview channel's reply (FEATURES § 12.9): loopback and the channel secret, no write token or Origin
CHANNEL_REPLY_ROUTE = "/api/channel/reply"
# FEATURES § 13.6: every route and what it needs. "none" = no token (as before 4.1); "outside" = its own
# secret check (hook, channel); "any" = any valid token; a permission id; or "by <field>" = per request, see
# `request_needs`. test_token_auth.py fails for a route of ROUTES or POST_ROUTES without a row here.
ROUTE_PERMS = {
    "GET /api/platforms": "none", "GET /api/overview": "none", "GET /api/health": "none", "GET /api/config": "none", "GET /api/snapshot": "none", "GET /api/tree": "none",
    "GET /api/log": "none", "GET /api/step": "none", "GET /api/series": "none", "GET /api/series/projects": "none",
    "GET /api/timeline": "none", "GET /api/notify": "none", "GET /api/controls": "none", "GET /api/policy": "none",
    "GET /api/schedule": "none", "GET /api/undo-plan": "none", "GET /events": "none", "GET /api/drafts": "none",
    "GET /api/draft": "none", "GET /api/draft/base": "none", "GET /api/templates": "none",
    "GET /api/template": "none", "GET /api/permissions": "none", "GET /api/problems": "none", "GET /api/gates": "none", "GET /api/warnings": "none", "GET /api/deps": "none", "GET /api/brief": "none",
    "GET /api/hub/hosts": "none", "GET /api/hub/platform": "none",  # accounts/sessions parts: sessions.view
    "GET /api/hub/get": "by path",  # HUB-REMOTE § 2.2: hub.view for the machine and the route's own permission
    "GET /api/hub/live-follow": "by host",  # HUB-REMOTE § 2.3: hub.view and view.live for that machine
    "GET /api/accounts": "sessions.view", "GET /api/sessions": "sessions.view",
    "GET /api/sessions/events": "sessions.view", "GET /api/cloud": "sessions.view",
    "GET /api/chat": "chat.view", "GET /api/channels": "chat.channel",
    "GET /api/tokens": "admin.tokens", "GET /api/token/me": "any",
    "GET /api/activity": "view.work", "GET /api/diff": "view.work",  # OWNER-UX § 6f: no token → 403
    "GET /api/live": "view.live", "GET /api/live-history": "view.live",  # § 6f.2: no token → 403, off → 404
    "GET /api/live-follow": "view.live",
    "GET /api/docs": "none", "GET /api/docs/<page>": "none", "GET /docs/images/<file>": "none",  # § 6g
    "GET /api/step-reports": "none", "GET /api/step-report": "none",  # § 6f.1: commands only with view.work
    "GET /api/channel/poll": "outside", "POST /api/channel/reply": "outside", "POST /api/hooks/event": "outside",
    "POST /api/whatif": "none", "POST /api/draft/check": "none",
    "POST /api/action": "by action", "POST /api/control": "by op", "POST /api/policy": "by set",
    "POST /api/draft": "editor.drafts", "POST /api/draft/submit": "by target", "POST /api/cloud": "by action",
    "POST /api/chat": "by target", "POST /api/hub/action": "by verb", "POST /api/hub/machines": "by op", "POST /api/token/rotate": "admin.rotate",
    "POST /api/tokens": "admin.tokens", "POST /api/monitor": "view.monitor",
    "POST /api/owner-queue/seen": "queue.seen",  # OWNER-UX § 6k.2 R3
}


def _pid(v):
    return v if isinstance(v, str) else None


REMOTE_MARK_ROUTES = frozenset({"/api/monitor", "/api/owner-queue/seen"})  # HUB-REMOTE § 3.2: they take `h`


def _remote_h(data):
    """The `h` of a body that names another machine (anything but missing or "local"), else None."""
    h = data.get("h")
    return None if h is None or h == hub_mod().LOCAL else h


def hub_get_path(path):
    """(route, [(key, value)]) of `/api/hub/get`'s `path` (HUB-REMOTE § 5.2: the route and its query, encoded);
    BadRequest for a route outside the read table or a value a machine would refuse."""
    H = hub_mod()
    parts = urlsplit(path) if isinstance(path, str) else None
    if parts is None or parts.scheme or parts.netloc or parts.fragment or \
            (parts.path not in H.REMOTE_READS and parts.path not in H.SESSION_READS):
        raise BadRequest("This part of the page cannot be read from another machine.")
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    if parts.path in H.SESSION_READS:  # one `sessions [all]` read answers them (Poller.sessions_read)
        return parts.path, pairs
    try:
        H.get_words(parts.path, pairs)
    except ValueError:
        raise BadRequest("This read has a value that cannot be sent to another machine.")
    return parts.path, pairs


HUB_READ_REFUSALS = {  # HUB-REMOTE § 2.1, § 5.6: why the hub reads only the summary of a machine
    "4.12": "Needs Loopster 4.12 on %s: run `loopster update` there.",
    "view": "%s allows only the summary. To see more, run `loopster policy set remote_control view` there.",
    "hub-view": "This hub shows only the summary of %s. To see more, choose \"See everything\" for it on this hub.",
    "forced": "%s answers only with its summary, because its hub key is not limited to Loopster's read command. "
              "Run `loopster hub allow` there again.",
}


def hub_read_refusal(host, needs):
    return {"error": HUB_READ_REFUSALS[needs] % host, "needs": needs, "host": host}


def request_needs(method, path, data):
    """[(permission, platform, host)] a request needs (FEATURES § 13.6), [] for none, or None when a value of a
    multiplexed route maps to no permission (the route answers it with 400). DATA: the POST body, or the GET
    query as {name: first value}."""
    rule = ROUTE_PERMS.get("%s %s" % (method, path))
    if rule in (None, "none", "outside"):
        return []
    P = perms_mod()
    pid = _pid(data.get("p"))
    if rule == "any":
        return [("any", None, None)]
    if path in REMOTE_MARK_ROUTES and _remote_h(data) is not None:  # HUB-REMOTE § 3.2: the hub's own mark
        host = data.get("h")
        return [("hub.view", _ANY, host), (rule, _ANY, host)] if isinstance(host, str) and host else []
    if not rule.startswith("by "):
        scope = P.by_id()[rule]["scope"]
        return [(rule, pid if scope == "platform" else None, None)]
    if path == "/api/action":
        perm = P.ACTION_PERM.get(data.get("action")) if isinstance(data.get("action"), str) else None
        return None if perm is None else [(perm, pid, None)]
    if path == "/api/control":
        op, key = data.get("op"), data.get("key")
        perm = P.for_control(op, key) if isinstance(op, str) else None
        return None if perm is None else [(perm, pid, None)]
    if path == "/api/policy":
        ch = data.get("set")
        if not isinstance(ch, dict) or not ch or any(k not in P.POLICY_PERM for k in ch):
            return None
        return [(P.POLICY_PERM[k], None, None) for k in sorted(ch)]
    if path == "/api/draft/submit":
        target = data.get("target")
        if target == "running":  # note and/or append-step: `need` per request in submit_running
            return []
        perm = P.for_draft_submit(target) if isinstance(target, str) else None
        return None if perm is None else [(perm, pid, None)]
    if path == "/api/cloud":
        perm = P.CLOUD_PERM.get(data.get("action")) if isinstance(data.get("action"), str) else None
        return None if perm is None else [(perm, None, None)]
    if path == "/api/chat":
        try:
            kind = chat_mod().parse_target(data.get("target"))[0]
        except Exception:
            return None
        perm = P.CHAT_PERM.get(kind)
        return None if perm is None else [(perm, pid, None)]
    if path == "/api/hub/get":  # HUB-REMOTE § 2.2: hub.view for the machine, then the route's own permission
        host, rp = data.get("h"), data.get("path")
        route = urlsplit(rp).path if isinstance(rp, str) else None
        if route in hub_mod().SESSION_READS and isinstance(host, str):  # HUB-REMOTE § 2.1: as the Sessions page
            return [("hub.view", _ANY, host), ("sessions.view", _ANY, host)]
        row = hub_mod().REMOTE_READS.get(route)
        if row is None or not isinstance(host, str):
            return None
        return [("hub.view", _ANY, host)] + ([(row[1], _ANY, host)] if row[1] else [])
    if path == "/api/hub/live-follow":  # HUB-REMOTE § 2.3: a remote Live screen
        host = data.get("h")
        return [("hub.view", _ANY, host), ("view.live", _ANY, host)] if isinstance(host, str) and host else None
    if path == "/api/hub/machines":  # HUB-REMOTE § 1.8: level moves the hub's cap for one host
        op, name = data.get("op"), data.get("name")
        if op in HUB_MACHINE_OPS:
            return [("hub.machines", None, None)]
        return [("hub.levels", None, name)] if op == "level" and isinstance(name, str) else None
    if path == "/api/hub/action":
        verb, host, args = data.get("verb"), data.get("h"), data.get("args")
        args = args if isinstance(args, dict) else {}
        hub_perm = P.HUB_VERB_PERM.get(verb) if isinstance(verb, str) else None
        if hub_perm is None or not isinstance(host, str):
            return None
        out = [(hub_perm, _ANY, host)]
        # the remote runs args.op for `control`, and decides note/append-step for a draft on `running` itself
        # (its submit_running ignores a `request` field): map from what the remote runs (S055)
        if verb == "policy-set":  # one permission per key, as POST /api/policy (HUB-REMOTE § 3.2)
            ch = args.get("set")
            if not isinstance(ch, dict) or not ch:
                return None
            if set(ch) & P.HUB_POLICY_NEVER:  # the route refuses them in plain words (403), on both sides
                return out
            own = [P.hub_own_perm(verb, key=k) for k in sorted(ch)]
            return None if None in own else out + [(o, _ANY, host) for o in own]
        own = P.hub_own_perm(verb, key=args.get("key"), target=args.get("target"), op=args.get("op"),
                             action=args.get("action"))
        if own is None and verb not in P._HUB_READ:
            if verb == "draft-submit" and args.get("target") == "running":
                own = "request.note"
                out.append((own, _ANY, host))
                out.append(("request.append-step", _ANY, host))
                return out
            return None
        if own is not None:
            out.append((own, _ANY, host))
        return out
    return None


CHAT_LOG_N = 50  # chat log entries GET /api/chat answers (FEATURES § 12.8)
CHANNEL_TICK = 0.25  # seconds between queue checks of a held channel poll
HOOK_PEERS = frozenset({"127.0.0.1", "::1", "::ffff:127.0.0.1"})
ACCOUNT_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}\Z")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def server_bind(self):
        # http.server's version calls socket.getfqdn(host), a reverse DNS lookup that can stall the start
        # for over 30 s (macOS CI runners); the name is not used, the host is always 127.0.0.1
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[0], self.server_address[1]

    def server_close(self):
        stop = getattr(self, "hub_find_stop", None)
        if stop is not None:
            stop.set()
            t = getattr(self, "hub_find_thread", None)
            if t is not None and t is not threading.current_thread():
                t.join(timeout=10)
        hub = getattr(self, "hub", None)
        if hub is not None:
            hub.close()
        reg = getattr(self, "registry", None)
        if reg is not None:
            reg.warnings.close()
        mon = getattr(self, "health", None)
        if mon is not None:
            mon.close()
        super().server_close()


FIND_EVERY = 5  # seconds between two finder rounds; the finder paces its own process reads (15 s, 60 s)


class HealthMonitor:
    """The top bar's health. One thread reads
    this machine's figures and the monitored runners every health.SAMPLE_EVERY s into a 24-hour ring (and its file
    <web state>/health-samples.jsonl); GET /api/health serves the last sample, so a request never reads the machine.
    make_server builds it in memory only (tests call tick); main() starts the thread with the file."""

    def __init__(self, registry, now=None):
        self.registry = registry
        self.started = time.time() if now is None else now
        self.ring = health.Ring()
        self.last = None              # (facts, policy, runners, read_at) of the last sample
        self.reader = None            # tests set it; None = the warnings' machine reader, full (Windows CPU sample)
        self._halt = threading.Event()
        self.thread = None

    def runners(self, plats):
        out = []
        for pid, p in sorted(plats.items(), key=lambda kv: (kv[1].name.lower(), kv[0])):
            try:
                active = bool(p.runner_active())
                st = health.runner_state(p.loop, active=active)
            except Exception:  # noqa: BLE001 — a damaged loop is left out, never fails the sample
                continue
            row = {"id": pid, "name": p.name, "state": "running" if active else "stopped"}
            if st:
                row.update(state="stopped_unexpectedly", cause=st.get("cause"), cause_text=st.get("cause_text"),
                           last_seen=st.get("last_seen"))
            out.append(row)
        return out

    def tick(self, now=None):
        """One sample: read the figures and the runners, keep them as the current answer and in the ring."""
        now = int(time.time()) if now is None else int(now)
        plats = self.registry.monitored()
        read = self.reader or self.registry.warnings.machine_reader
        try:
            facts = read([p.root for p in plats.values()], quick=False)
        except Exception:  # noqa: BLE001 — no figures this time; the runners still count
            facts = None
        runners = self.runners(plats)
        self.last = (facts, health._policy(), runners, now)
        self.ring.add(health.sample(facts, runners, now))
        self.capacity(plats)

    @staticmethod
    def capacity(plats):
        """Each project's lines about how many steps fit now. This computer's figures are read once, and only when
        a project runs steps side by side; a project whose own Loopster is older than 4.13 has no lines."""
        from pathlib import Path
        from engine import init_wizard
        figs = None
        for p in plats.values():
            lines = ()
            try:
                setting = kit_controls().get_value(p.loop, "LOOPSTER_PARALLEL") if init_wizard.takes_auto(Path(p.loop)) else "1"
                if capacity.side_by_side(setting):
                    figs = figs or capacity.figures(p.root)
                    active = p.runner_active()
                    running = len(p.shared_status(active).get("running") or []) if active else 0
                    lines = tuple(capacity.view_lines(capacity.show(p.root, figs=figs, running=running, setting=setting)))
            except Exception:  # noqa: BLE001 — these lines never fail the sample
                pass
            p.capacity_lines = lines

    def _run(self):
        while not self._halt.is_set():
            try:
                self.tick()
            except Exception as e:  # noqa: BLE001 — the thread never dies
                sys.stderr.write("loopster web: health sample: %s\n" % type(e).__name__)
            self._halt.wait(health.SAMPLE_EVERY)

    def start(self, path):
        """Load the kept samples of PATH and sample every health.SAMPLE_EVERY s in a daemon thread."""
        self.ring = health.Ring(path)
        self.ring.load(time.time())
        self.thread = threading.Thread(target=self._run, name="loopster-health", daemon=True)
        self.thread.start()

    def close(self):
        self._halt.set()

    def answer(self, history=False, now=None):
        facts, policy, runners, read_at = self.last or (None, {}, [], None)
        return health.health_answer(facts, policy, runners, read_at, self.started,
                                    time.time() if now is None else now, self.ring.items() if history else None)


def make_server(port=DEFAULT_PORT, roots=None, token=None, token_path=None, read_only=False, clock=time.monotonic,
                hosts=None, ssh=None, tokens_path=None, find=False, machines=None, find_every=FIND_EVERY):
    """The server bound to 127.0.0.1:<port> (0 = a free port). `roots` fixes the platform list (tests).
    POST routes exist only with a `token` and not `read_only`; `token_path` is the file a rotation rewrites.
    `hosts` (a hosts.conf path) turns on the GET-only hub routes; `ssh` replaces the ssh binary (tests);
    `tokens_path` is the scoped-token store (default <kit home>/tokens.json, FEATURES § 13.2).
    `find` (hub mode only; `--hub` sets it) starts the machine finder (HUB-REMOTE § 1.6) in its own thread every
    `find_every` seconds over `machines` (default <kit home>/hub-machines.json); without it no process is read."""
    httpd = Server((HOST, port), Handler)
    httpd.auth = None if read_only or not token else Auth(token, token_path, clock,
                                                          store=tokens_mod().Store(tokens_path))
    httpd.registry = Registry(roots)
    httpd.registry.warnings.server = httpd
    httpd.registry.warnings.background = True  # warnings in one worker thread, never in a request (4.11 S006)
    httpd.registry.refresh(force=True)
    httpd.hub = Hub(httpd.registry)
    httpd.health = HealthMonitor(httpd.registry)  # top-bar health; main() starts its thread
    httpd.hook_events = hookevents_mod().EventStore()  # live session events in memory (FEATURES § 12.3); the ring file too
    httpd.channel_polls, httpd.channel_lock = set(), threading.Lock()  # open channel polls (FEATURES § 12.9)
    httpd.hub_poller, httpd.hub_error = None, None
    httpd.hub_finder, httpd.hub_found, httpd.hub_find_error = None, None, None
    httpd.hub_find_lock = threading.Lock()
    if hosts is not None:  # a bad file still serves "this machine" and says why the hosts are missing
        hub = hub_mod()
        try:
            found = hub.read_hosts(hosts or hub.default_hosts_file())
        except hub.HostsError as e:
            found, httpd.hub_error = [], str(e)
        httpd.hub_poller = hub.Poller(found, ssh=ssh)
        httpd.hub_actions = hub.ActionGate()
        if find:
            start_finder(httpd, found, machines, find_every)
    return httpd


def start_finder(httpd, hosts, machines=None, every=FIND_EVERY):
    """The machine finder of a hub (HUB-REMOTE § 1.6): `hubfind.Finder` over the remembered-machines file, its
    probes sharing the poller's slots, run by one daemon thread. `hub_find_lock` guards the finder and its store
    (the page's Check now, Not now and Remove take it too); `hub_found` is the last `view()`."""
    hf, hub = hubfind_mod(), hub_mod()
    store = hf.Machines(machines, taken=[h["name"] for h in hosts])
    httpd.hub_finder = hf.Finder(store, hosts=hosts, key=os.path.expanduser(hub.KEY_PATH),
                                 slots=httpd.hub_poller.slots)
    httpd.hub_found = httpd.hub_finder.view()
    httpd.hub_find_stop = threading.Event()

    def run():
        while not httpd.hub_find_stop.is_set():
            hub_find_round(httpd)
            httpd.hub_find_stop.wait(every)

    httpd.hub_find_thread = threading.Thread(target=run, name="loopster-hub-finder", daemon=True)
    httpd.hub_find_thread.start()


def hub_find_round(httpd, now=None):
    """One finder round, then the allowed machines into the poller; an error never stops the thread."""
    hf, hub = hubfind_mod(), hub_mod()
    try:
        with httpd.hub_find_lock:
            finder = httpd.hub_finder
            httpd.hub_found = finder.tick(now)
            taken = finder._taken(finder.now)  # hosts.conf wins: a remembered machine that is now a hosts.conf host
            allowed = []
            for e in finder.store.machines:
                r = hf.machine_resolved(e)
                if e["state"] == "allowed" and r["identity"] not in taken:
                    allowed.append(hub.found_host(e, r))
        httpd.hub_poller.set_found(allowed)
    except Exception as e:  # noqa: BLE001  (the finder must keep running; the page shows the last view)
        httpd.hub_find_error = "%s: %s" % (type(e).__name__, e)


def hubfind_mod():
    return _engine("hubfind")


def hub_mod():
    return _engine("hub")


def hookevents_mod():
    return _engine("hookevents")


def accounts_mod():
    return _engine("accounts")


def sessions_mod():
    return _engine("sessions")


def channels_mod():
    return _engine("channels")


def chat_mod():
    return _engine("chat")


def activity_mod():
    return _engine("activity")


def step_report_mod():
    return _engine("step_report")


def cloud_mod():
    return _engine("cloud")


def _cloud_root(plats, sid):
    for e in cloud_mod().list_sessions():
        if e["id"] == sid and e.get("platform") in plats:
            return plats[e["platform"]].root
    return None


def cloud_view(registry):
    """{sessions, projects, statement, status_text, error}: the cloud registry (§ 12.5) with checked links."""
    cl = cloud_mod()
    plats = registry.refresh()
    try:
        rows, error = cl.list_sessions(), None
    except cl.CloudError as e:
        rows, error = [], str(e)
    for r in rows:
        p = plats.get(r["platform"]) if r.get("platform") else None
        r["project"] = p.name if p is not None else None
    return {"sessions": rows, "error": error, "statement": cl.STATEMENT, "status_text": cl.STATUS_TEXT,
            "projects": sorted(({"id": pid, "name": p.name} for pid, p in plats.items()),
                               key=lambda x: (x["name"], x["id"]))}


def accounts_view():
    """{accounts, errors, configured}: accounts.conf (a refused file: the default account and the reason)."""
    acc = accounts_mod()
    kit = acc.kit_home()
    try:
        r = acc.read()
        accs, errors, configured = r["accounts"], list(r["errors"]), r["exists"]
    except acc.AccountsError as e:
        accs, _ = acc.parse("")
        errors, configured = [str(e)], True
    ev = hookevents_mod()
    rows = []
    for a in accs:
        claude = a.get("agent", "claude") == "claude"
        try:
            hooks = claude and ev.read_secret(a["label"]) is not None
        except Exception:
            hooks = False
        if hasattr(acc, "row_of"):   # FEATURES § 20.3: agent, provider, key_env (a NAME), set_up; plan usage Claude-only
            row = acc.row_of(a, kit)
        else:
            row = {"label": a["label"], "config_dir": acc.tilde(a["config_dir"]), "note": a["note"],
                   "default": a["default"], "plan_usage": acc.plan_usage(a["label"], kit)}
        row["hooks"] = hooks
        rows.append(row)
    return {"accounts": rows, "errors": errors, "configured": configured}


def sessions_view(registry, account=None, all_=False, events=None):
    """sessions.collect over the registry's platform roots, `last_event` joined from EVENTS (§ 12.3)."""
    acc = accounts_mod()
    roots = [p.root for p in registry.monitored().values()]
    try:
        data = sessions_mod().collect(account, all_, roots=roots)
    except acc.AccountsError as e:
        raise NotFound(str(e))
    for a in data["accounts"]:
        for s in a["sessions"]:
            if events is not None:
                s["last_event"] = events.last(a["label"], s["session_id"]) if s.get("session_id") else None
    return data


# ---- the dump (FEATURES § 10.3): what a hub reads over SSH; writes nothing -------------------------------
# ---- overview (FEATURES § 19.2; 4.8 S008) ----------------------------------------------------------------------
def overview_mod():
    return _engine("overview")


def overview_tz(t):
    return config.tz_offset(t, warn=False)


class OverviewCache:
    """Per project: the hourly aggregate (engine/overview.py, its file in $LOOPSTER_WEB_STATE/overview/) and the
    status.py figures of its cards, rebuilt only when the project's tree version changed."""

    def __init__(self):
        self.lock = threading.Lock()
        self.aggs = {}    # pid -> Aggregate
        self.status = {}  # pid -> (tree version, collect() dict, finishes)

    def path(self, pid):
        return os.path.join(state_dir(), "overview", pid + ".json")

    def aggregate(self, plat):
        with self.lock:
            a = self.aggs.get(plat.id)
            if a is None or a.loop != plat.loop:
                a = self.aggs[plat.id] = overview_mod().Aggregate(plat.loop, self.path(plat.id))
            a.refresh()
            return a

    def figures(self, plat, active):
        ver = plat.tree_version(active)
        c = self.status.get(plat.id)
        if c and c[0] == ver:
            return c[1], c[2]
        try:
            st = plat.status(active, programs=False) or {}
        except Exception:  # noqa: BLE001 — a broken loop never fails the overview
            st = {}
        fin = overview_mod().finishes_of(plat.loop)
        self.status[plat.id] = (ver, st, fin)
        return st, fin

    def forget(self, pid):
        with self.lock:
            self.aggs.pop(pid, None)
            self.status.pop(pid, None)
        try:
            os.unlink(self.path(pid))
        except OSError:
            pass


def overview_local(registry, f):
    """[(card, Source, status, finishes, loop dir)] of the monitored local projects (f: server and project
    filters) and the count of unmonitored ones. An unmonitored project is never opened."""
    plats = registry.refresh()
    mon = registry.monitored()
    out = []
    if f["server"] not in ("all", "local"):
        return out, len(plats) - len(mon)
    ov = overview_mod()
    locks = _proc_lock_keys()
    for p in sorted(mon.values(), key=lambda p: p.name):
        if f["project"] not in ("all", p.id):
            continue
        row = p.summary(locks)
        st, fin = registry.overview.figures(p, row["runner_active"])
        src = registry.overview.aggregate(p)
        out.append((ov.card(p.id, p.name, "local", row, st, src, f), src, st, fin, p.loop))
    return out, len(plats) - len(mon)


def overview_accounts():
    """[{label, agent, provider, note, server, plan}] of this machine's accounts.conf (names only)."""
    try:
        view = accounts_view()
    except Exception:  # noqa: BLE001
        return []
    return [{"label": a.get("label"), "agent": a.get("agent", "claude"), "provider": a.get("provider", "claude"),
             "note": a.get("note") or "", "server": "local", "plan": a.get("plan_usage")} for a in view["accounts"]]


def overview_answer(registry, poller, f, now=None):
    ov = overview_mod()
    now = int(time.time()) if now is None else int(now)
    local, unmon = overview_local(registry, f)
    sources = [("local", c["id"], c["name"], src) for c, src, _st, _fin, _d in local]
    cards = [c for c, *_x in local]
    accounts = overview_accounts() if f["server"] in ("all", "local") else []
    pinfo = ov.people_info([d for *_x, d in local], state_dir(), f["since"], f["until"],
                           project_only=f["project"] != "all") if local else {}
    warnings = getattr(registry, "warnings", None)
    servers = [{"name": "local", "label": "This machine", "local": True, "reachable": True, "error": None,
                "version": dump_kit_version(), "loops": overview_loops(c for c in cards), "age": 0,
                "machine": warnings.machine_view() if warnings is not None else None}]   # 4.11 S015: cached only
    for card in (poller.cards() if poller is not None else []):
        block = card.get("overview") if isinstance(card.get("overview"), dict) else None
        servers.append({"name": card.get("name"), "label": card.get("name"), "local": False,
                        "reachable": bool(card.get("ok")), "error": card.get("error"), "version": card.get("kit_version"),
                        "loops": overview_loops(card.get("platforms") or []), "statistics": block is not None,
                        "age": (now - int(card["updated"])) if isinstance(card.get("updated"), (int, float)) else None})
        if f["server"] not in ("all", card.get("name")):
            continue
        if block is None:  # a kit older than 4.8: cards from the summary rows, no statistics
            for r in card.get("platforms") or []:
                if r.get("monitored") is False or f["project"] not in ("all", r.get("id")):
                    continue
                cards.append(ov.card(r.get("id"), r.get("name"), card.get("name"), r, None, None, f))
            continue
        rows = {r.get("id"): r for r in card.get("platforms") or [] if isinstance(r, dict)}
        for pr in block.get("projects") or []:
            if f["project"] not in ("all", pr.get("id")):
                continue
            src = ov.frozen(pr)
            sources.append((card.get("name"), pr.get("id"), pr.get("name"), src))
            c = dict({k: pr.get(k) for k in ("id", "name", "state", "steps_done", "steps_total", "current",
                                              "pace", "finish")}, server=card.get("name"))
            # the block's `facts` are per-step rows (§ 19.2 Steps/Retry); the state facts the page paints from
            # come from the summary row of the same project
            row = rows.get(pr.get("id")) or {}
            c["facts"] = {k: row.get(k) for k in ov.FACT_KEYS if k in row}
            c.update(ov.card_sums(src, f))
            cards.append(c)
        for a in block.get("accounts") or []:
            accounts.append(dict(a, server=card.get("name")))
        for p in block.get("people") or []:
            if isinstance(p, dict) and isinstance(p.get("actor"), str):
                i = pinfo.setdefault(p["actor"], {"programs": {"count": 0, "slugs": []}, "controls": {}})
                pg = p.get("programs") if isinstance(p.get("programs"), dict) else {}
                i["programs"]["count"] += pg.get("count") if isinstance(pg.get("count"), int) else 0
                for k, n in (p.get("controls") or {}).items():
                    if isinstance(n, int):
                        i["controls"][k] = i["controls"].get(k, 0) + n
    plan = ov.plan_samples(state_dir(), [a for a in accounts if a.get("server") == "local"], now, f["since"])

    def pace(buckets, unit):
        return ov.pace_series([(c["name"], st, fin) for c, _s, st, fin, _d in local], buckets, unit, overview_tz, f)
    return ov.answer(sources, cards, servers, accounts, pinfo, f, now, config.display_tz(warn=False), overview_tz,
                     plan=plan, pace=pace, unmonitored=unmon)


def overview_loops(rows):
    """{running, paused, stopped, idle} of project cards or summary rows (the § 6c.2 B state)."""
    ov = overview_mod()
    out = {"running": 0, "paused": 0, "stopped": 0, "idle": 0}
    for r in rows:
        st = r.get("state") if isinstance(r.get("state"), dict) else ov.project_state(r)
        k = (st or {}).get("state")
        out["running" if k in ("running", "stopping") else k if k in ("paused", "stopped") else "idle"] += 1
    return out


def overview_dump(registry):
    """The summary dump's `overview` block (§ 19.2): this machine's cards, buckets, accounts and people."""
    ov = overview_mod()
    f = ov.parse_query({}, int(time.time()))
    f.update(since=None)
    local, _n = overview_local(registry, f)
    ppl = [{"actor": a, **i} for a, i in ov.people_info([d for *_x, d in local], state_dir(), None, None).items()]
    return ov.dump_block([(c, src) for c, src, *_x in local], overview_accounts(), ppl, time.time())


DUMP_CMD_RE = re.compile(r"(?:^|\s)--dump(?=\s|\Z)(.*)\Z", re.S)
# HUB-REMOTE.md § 2.1: a scope is ids and key=value pairs of [A-Za-z0-9._:/-], one space apart, at most 300 characters
DUMP_ARGS_RE = re.compile(r"(?: +[A-Za-z0-9._:/-]+(?:=[A-Za-z0-9._:/-]*)?)* *\Z")
DUMP_SCOPE_MAX = 300
DUMP_ROUTE_RE = re.compile(r"^/api/[A-Za-z0-9_/-]{1,80}\Z")
DUMP_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,30}=[A-Za-z0-9._:/-]{0,200}\Z")
DUMP_VIEW_KINDS = ("get", "sessions", "follow")  # need the machine's `view` level (or more)
REMOTE_API = 2  # 4.12: the scopes of HUB-REMOTE.md § 2.1 (absent in an older dump = 1)
READS_LOG_EVERY = 600  # remote-reads.log: one line per scope kind and client every 10 minutes (§ 6.4)


def _dump_follow_ok(a):
    return all(ID_RE.match(x) and x not in (".", "..") for x in a.split("/")) and a.count("/") == 1


def dump_parse(text):
    """(kind, value) of a scope text (the words after `--dump`): ("summary", None), ("platform", id), ("get",
    [route, k=v…]), ("sessions", [] or ["all"]), ("follow", [id, program/step…]); ("bad", None) otherwise."""
    if len(text.strip(" ")) > DUMP_SCOPE_MAX or not DUMP_ARGS_RE.match(text):
        return "bad", None
    a = text.split()
    if not a or a == ["summary"]:
        return "summary", None
    kind, rest = a[0], a[1:]
    if kind == "platform" and len(rest) == 1 and ID_RE.match(rest[0]):
        return "platform", rest[0]
    if kind == "get" and rest and DUMP_ROUTE_RE.match(rest[0]) and ".." not in rest[0] \
            and all(DUMP_KEY_RE.match(x) for x in rest[1:]):
        return "get", rest
    if kind == "sessions" and rest in ([], ["all"]):
        return "sessions", rest
    if kind == "follow" and rest and ID_RE.match(rest[0]) and all(_dump_follow_ok(x) for x in rest[1:]):
        return "follow", rest
    return "bad", None


def dump_scope(args, env=None):
    """The scope of a dump (`dump_parse`): the arguments, else SSH_ORIGINAL_COMMAND (a forced command
    `server.py --dump`). A command without `--dump` (a stray login) is the summary, as before 4.12."""
    if args:
        return dump_parse(" " + " ".join(args))
    m = DUMP_CMD_RE.search((env if env is not None else os.environ).get("SSH_ORIGINAL_COMMAND") or "")
    if not m:
        return "summary", None
    return dump_parse(m.group(1))


def dump_kit_version():
    """VERSION of the kit this file belongs to (<kit home>/VERSION, or the source tree's)."""
    kit = os.path.dirname(WEB)
    for path in (os.path.join(kit, "VERSION"), os.path.join(os.path.dirname(kit), "VERSION")):
        try:
            with open(path, encoding="utf-8") as f:
                return f.read(40).strip() or None
        except OSError:
            continue
    return None


def dump_head(env=None):
    """The dump's head; `forced` is false when SSH_ORIGINAL_COMMAND is unset: OpenSSH sets it only under a forced
    command, so the key logged in without its limits (HUB-REMOTE.md § 6.1)."""
    env = os.environ if env is None else env
    return {"dump": 1, "remote_api": REMOTE_API, "kit_version": dump_kit_version(), "host_label": socket.gethostname()[:64],
            "generated": int(time.time()), "tz": config.display_tz(warn=False), "remote_control": remote_cap(),
            "forced": "SSH_ORIGINAL_COMMAND" in env, "os": "windows" if os_compat.IS_WINDOWS else "posix"}


def dump_row(plat, locks, registry=None):
    """An /api/platforms row plus the hub card figures (runner, done/total, running ids, wait, pace, finish); an
    unmonitored project (OWNER-UX § 6c.2 D) is only {id, name, monitored: false}."""
    if registry is not None and not registry.is_monitored(plat.id):
        return platform_row(registry, plat)
    row = dict(plat.summary(locks), monitored=True, live_view=plat.live_view())
    row.update({"runner": row["runner_active"], "done": row["steps_done"], "total": row["steps_total"],
                "running": [row["step"]] if row.get("step") else [], "wait": None, "pace": None, "finish": None})
    try:
        snap = plat.snapshot()
    except Exception:
        return row
    run = [r.get("id") for r in snap.get("running") or [] if isinstance(r, dict) and r.get("id")]
    row.update({"running": run or row["running"], "wait": snap.get("wait"), "pace": snap.get("pace"),
                "finish": snap.get("eta_busy")})
    pr = snap.get("problems") or {}
    if pr.get("counts") and not pr.get("unsupported"):  # FEATURES § 14.10: red + amber, and red alone
        row.update(problems=pr["counts"]["red"] + pr["counts"]["amber"], problems_red=pr["counts"]["red"])
    return row


def dump_summary(registry, env=None):
    plats = registry.refresh()
    locks = _proc_lock_keys()
    out = dict(dump_head(env), platforms=[dump_row(p, locks, registry) for p in sorted(plats.values(), key=lambda p: p.name)])
    out.update(dump_accounts(registry))
    try:  # FEATURES § 19.2: the hub's overview block (a failure never breaks the dump)
        out["overview"] = overview_dump(registry)
    except Exception:  # noqa: BLE001
        pass
    return out


DUMP_ACCOUNT_KEYS = ("label", "note", "default", "plan_usage")
DUMP_GROUP_KEYS = ("label", "error", "age", "truncated")
DUMP_SESSION_KEYS = ("id", "session_id", "name", "kind", "state", "status", "waiting_for", "alive", "started", "cwd",
                     "account", "platform", "worker", "role", "step", "actions")


def dump_accounts(registry):
    """The dump's `accounts` and `sessions` (FEATURES § 12.2): no pid, root, config_dir or event buffer.
    `sessions` is null without an accounts.conf (§ 12: no claude child for these features by default)."""
    try:
        view = accounts_view()
    except Exception:
        return {}
    out = {"accounts": [{k: a[k] for k in DUMP_ACCOUNT_KEYS} for a in view["accounts"]], "sessions": None}
    if view["configured"]:
        try:
            data = sessions_view(registry)
        except Exception:
            return out
        out["sessions"] = [dict({k: g[k] for k in DUMP_GROUP_KEYS if k in g},
                                sessions=[{k: s[k] for k in DUMP_SESSION_KEYS if k in s} for s in g["sessions"]])
                           for g in data["accounts"]]
    return out


SESSIONS_DUMP_MAX = 512 * 1024  # HUB-REMOTE § 2.1: the `sessions` answer's cap
DUMP_ACCOUNT_ROW_DROP = ("config_dir",)  # what /api/accounts shows locally but never leaves the machine
DUMP_CLOUD_KEYS = ("id", "account", "platform", "title", "created", "added", "last_sent", "last_result", "link",
                   "project")


def dump_hooks_state(label):
    """How this machine's hooks report live events for account LABEL (HUB-REMOTE § 2.1): `file` (command hooks
    write the event file), `web` (http hooks post to `loopster web`) or `off`."""
    try:
        he = hookevents_mod()
        mode = he.account_mode(label)
        if mode == "web" and he.read_secret(label) is None:
            return "off"
        return mode
    except Exception:
        return "off"


def dump_sessions(all_, roots):
    """(answer, exit code) of `--dump sessions [all]` (HUB-REMOTE.md § 2.1): {accounts, sessions, cloud} as the local
    /api/accounts, /api/sessions[?all=1] and /api/cloud answer, without pid, root or config_dir, with each account's
    hook state; at most SESSIONS_DUMP_MAX bytes (the longest session lists are cut first, `truncated`), else
    {"error": "cap"}. `sessions` runs `claude agents` only when an accounts.conf exists (§ 12), else null."""
    reg = Registry(roots)
    acc = accounts_view()
    acc["accounts"] = [dict({k: v for k, v in a.items() if k not in DUMP_ACCOUNT_ROW_DROP},
                            hooks=dump_hooks_state(a["label"])) for a in acc["accounts"]]
    sess = None
    if acc["configured"]:
        try:
            data = sessions_view(reg, None, all_)
            sess = {"errors": data.get("errors") or [],
                    "accounts": [dict({k: g[k] for k in DUMP_GROUP_KEYS if k in g},
                                      sessions=[{k: x[k] for k in DUMP_SESSION_KEYS if k in x}
                                                for x in g["sessions"]]) for g in data["accounts"]]}
        except Exception as e:  # noqa: BLE001 - one broken account file must not end the read
            sess = {"errors": [str(e)[:300]], "accounts": []}
    cl = cloud_view(reg)
    cl["sessions"] = [{k: r[k] for k in DUMP_CLOUD_KEYS if k in r} for r in cl["sessions"]]
    obj = {"dump": 1, "remote_api": REMOTE_API, "scope": "sessions", "all": bool(all_), "accounts": acc,
           "sessions": sess, "cloud": cl}
    while len(json.dumps(obj, separators=(",", ":")).encode()) + 1 > SESSIONS_DUMP_MAX:
        groups = (sess or {}).get("accounts") or []
        big = max(groups, key=lambda g: len(g["sessions"]), default=None)
        if big is None or not big["sessions"]:
            return dump_refusal("cap", scope="sessions", cap=SESSIONS_DUMP_MAX), 2
        big["sessions"] = big["sessions"][:len(big["sessions"]) // 2]
        big["truncated"] = True
    return obj, 0


# HUB-REMOTE.md § 2.1: the `platform` bundle's extras at `view`, each answered as its local GET route
DUMP_EXTRAS = (("controls", "/api/controls"), ("schedule", "/api/schedule"), ("problems", "/api/problems"),
               ("gates", "/api/gates"), ("step_reports", "/api/step-reports"), ("policy", "/api/policy"))


def dump_platform(plat, reg=None, extras=False):
    """Today's bundle (snapshot, tree, log); with `extras` (the machine at `view`) also DUMP_EXTRAS, each as its
    local route answers it (no monitoring check: the bundle never read the monitoring list); an extra that does not
    answer 200 as an object, or is over its REMOTE_READS cap, is left out."""
    out = {"snapshot": plat.snapshot(), "tree": json.loads(plat.tree()[2].decode("utf-8")), "log": plat.log(200)}
    if not extras:
        return out
    H = hub_mod()
    h = RemoteHandler(reg, "hub:read:platform")
    for key, route in DUMP_EXTRAS:
        status, body = h.run_get(route, {"p": [plat.id]}, monitored=False)
        if status != 200 or len(body) > H.REMOTE_READS[route][2]:
            continue
        try:
            v = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            continue
        if isinstance(v, dict):
            out[key] = v
    return out


def user_refused(user):
    """None when this process runs under the account `user` names (the forced commands of `loopster hub allow` end
    with `--user <account>`, HUB-REMOTE.md § 1.7), else the plain refusal. Windows names compare without case."""
    import getpass
    try:
        me = getpass.getuser()
    except Exception:  # noqa: BLE001  no account name at all: refuse
        me = ""
    same = (me.lower() == user.lower()) if os.name == "nt" else (me == user)
    if me and same:
        return None
    return "this key belongs to another account on this machine; it cannot be used here"


def dump_client(env):
    """The client address of an SSH call (first word of SSH_CONNECTION), None when run locally."""
    return (env.get("SSH_CONNECTION") or "").split(" ")[0][:64] or None


def log_remote_read(kind, platform, env):
    """Append a `view` read to remote-reads.log (HUB-REMOTE.md § 6.4): time, client, scope kind, platform; never the
    query text; at most one line per scope kind and client every 10 minutes (read back from the file's tail)."""
    path = os.path.join(state_dir(), "remote-reads.log")
    now, client = int(time.time()), dump_client(env)
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 65536))
            tail = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        tail = []
    for line in reversed(tail):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if not isinstance(r, dict) or not isinstance(r.get("t"), int):
            continue
        if r["t"] <= now - READS_LOG_EVERY:
            break
        if r.get("kind") == kind and r.get("client") == client:
            return
    hub_mod().audit_action(path, {"t": now, "client": client, "kind": kind, "platform": platform})


def dump_refusal(error, **extra):
    return dict({"dump": 1, "remote_api": REMOTE_API, "error": error}, **extra)


def dump_get(val, roots, env):
    """(answer, exit code) of `--dump get <route> [k=v…]` (HUB-REMOTE.md § 2.1, § 2.2): one route of
    hub.REMOTE_READS, run by RemoteHandler exactly as the local GET route (its checks, `live_gate`, the monitoring
    list); {"error": "route"} for any other route, {"error": "level"} below the route's level, {"error": "cap"} for an
    answer over the route's cap. The route's own refusals keep their status (exit 2 unless 200)."""
    H = hub_mod()
    route, q = val[0], {}
    for kv in val[1:]:
        k, _eq, v = kv.partition("=")
        q.setdefault(k, []).append(v)
    row = H.REMOTE_READS.get(route)
    if row is None or route not in ROUTES:
        return dump_refusal("route", route=route), 2
    if H.LEVELS.get(remote_cap(), 0) < H.LEVELS[row[0]]:
        return dump_refusal("level", needs=row[0]), 2
    pid = q.get("p", [None])
    log_remote_read("get", pid[0] if len(pid) == 1 and pid[0] and ID_RE.match(pid[0]) else None, env)
    status, body = RemoteHandler(Registry(roots), "hub:read:get").run_get(route, q)
    if len(body) > row[2]:
        return dump_refusal("cap", route=route, cap=row[2]), 2
    try:
        answer = json.loads(body.decode("utf-8")) if body else None
    except (UnicodeDecodeError, ValueError):
        status, answer = 500, {"error": "internal error"}
    return dict({"dump": 1, "remote_api": REMOTE_API, "scope": "get", "route": route, "status": status},
                answer=answer), 0 if status == 200 else 2


FOLLOW_EVERY = 2         # HUB-REMOTE.md § 2.3: seconds between two frames of `--dump follow`
FOLLOW_SECS = 30 * 60    # ... the stream ends after 30 minutes (the hub starts a new one)
FOLLOW_FRAME_MAX = 512 * 1024  # bytes of one frame line, newline included
FOLLOW_PANE_KEYS = ("program", "step", "attempt", "running", "events", "next", "more", "total", "partial",
                    "running_call")
FOLLOW_STICKY = ("attempts", "summary", "job")  # sent only when changed since the pane's previous frame


def _stdin_watch(stdin):
    """An Event set when STDIN closes (the hub ends the stream); whatever it sends is read and ignored."""
    ev = threading.Event()
    if stdin is None:
        return ev
    src = getattr(stdin, "buffer", stdin)
    read = getattr(src, "read1", None) or src.read

    def drain():
        try:
            while read(4096):
                pass
        except (OSError, ValueError):
            pass
        ev.set()
    threading.Thread(target=drain, name="dump-follow-stdin", daemon=True).start()
    return ev


def follow_cut(frame, cap):
    """FRAME shrunk to CAP bytes (its JSON line with the newline): the oldest events of the pane with the most event
    bytes go first, that pane marked `cut: true`; when no event is left and it is still too big, every pane goes and
    the frame says `cut: true`. True as second value in that last case."""
    sep = (",", ":")
    while True:
        over = len(json.dumps(frame, separators=sep)) + 1 - cap
        if over <= 0:
            return frame, False
        panes = [p for p in frame["panes"].values() if p.get("events")]
        if not panes:
            frame["panes"], frame["cut"] = {}, True
            return frame, True
        p = max(panes, key=lambda x: len(json.dumps(x["events"], separators=sep)))
        if not p.get("cut"):
            p["cut"] = True
            over += 11
        evs, n = p["events"], 0
        while n < len(evs) and over > 0:
            over -= len(json.dumps(evs[n], separators=sep)) + 1
            n += 1
        del evs[:max(n, 1)]


def dump_follow(val, roots, out, stdin=None, wait=None, every=FOLLOW_EVERY, secs=FOLLOW_SECS,
                frame_max=FOLLOW_FRAME_MAX):
    """`--dump follow <id> [<program>/<step>…]` (HUB-REMOTE.md § 2.3): print one frame line every EVERY seconds,
    `{dump, remote_api, scope: "follow", seq, t, follow, panes}`: `follow` is the /api/live-follow answer, `panes`
    `{"<program>/<step>/a<n>": …}` the running attempts and the pinned steps' latest attempts with their events new
    since the pane's previous frame (engine/activity.py live, masked, from the pane's `next`); `attempts`,
    `summary`, `job` only when changed since then. A running attempt that ended is sent once more (its end); a
    finished one only until it is sent in full. A frame is at most FRAME_MAX bytes (`follow_cut`). Ends (exit 0)
    when stdin closes, stdout breaks or after SECS. Before any frame: (refusal, 2) for a bad pin, an unknown or
    unmonitored platform, or a Live screen that is off (LOOPSTER_LIVE_VIEW, as `live_gate`); else (None, 0). Those
    gates and the machine's level are read again before every later frame: one turned off ends the stream with its
    refusal line (exit 2)."""
    act = activity_mod()
    pins = []
    for pin in val[1:]:
        prog, _s, step = pin.partition("/")
        if not act.NAME_RE.match(prog) or not act.STEP_RE.match(step):
            return dump_refusal("scope"), 2
        pins.append((prog, step))
    reg = Registry(roots)
    try:
        plat = reg.get(val[0])
    except MonitoringOff:
        return dump_refusal("monitoring", monitored=False), 2
    except NotFound:
        return dump_refusal("unknown platform"), 2
    if not plat.live_view():
        return dump_refusal("live_view"), 2
    secrets = RemoteHandler(reg, "hub:read:follow").work_secrets()
    wait = wait or _stdin_watch(stdin).wait
    start, seq, panes_st = time.time(), 0, {}
    levels = hub_mod().LEVELS
    while True:
        seq += 1
        if seq > 1:  # the gates again before every later frame, as each local request checks them (§ 3.1)
            if levels.get(remote_cap(), 0) < levels["view"]:
                return dump_refusal("level", needs="view"), 2
            if not reg.is_monitored(plat.id):
                return dump_refusal("monitoring", monitored=False), 2
            if not plat.live_view():
                return dump_refusal("live_view"), 2
        fol = dict(act.follow(plat.loop, plat.runner_active()), project=plat.id)
        run = {"%s/%s/a%d" % (r["program"], r["step"], r["attempt"]): (r["program"], r["step"], r["attempt"])
               for r in fol.get("running") or ()}
        want = dict(run)
        for prog, step in pins:
            try:
                atts = act.attempts(plat.loop, prog, step)
            except (ValueError, OSError):
                atts = []
            if atts:
                want.setdefault("%s/%s/a%d" % (prog, step, atts[-1]["attempt"]), (prog, step, atts[-1]["attempt"]))
        for k, st in panes_st.items():
            if st["open"]:
                want.setdefault(k, st["at"])  # it ran in the previous frame: once more, for its end
        panes = {}
        for k, at in want.items():
            st = panes_st.setdefault(k, {"at": at, "next": 0, "sent": {}, "open": False, "done": False})
            if st["done"] and k not in run:
                continue
            try:
                a = act.live(plat.loop, at[0], at[1], at[2], st["next"], act.LIMIT_MAX, secrets)
            except (ValueError, OSError):
                continue
            pane = {x: a.get(x) for x in FOLLOW_PANE_KEYS}
            for x in FOLLOW_STICKY:
                j = json.dumps(a.get(x), sort_keys=True)
                if st["sent"].get(x) != j:
                    pane[x], st["sent"][x] = a.get(x), j
            st.update(next=a["next"], open=bool(a["running"]), done=not a["running"] and not a["more"])
            panes[k] = pane
        frame = {"dump": 1, "remote_api": REMOTE_API, "scope": "follow", "seq": seq, "t": int(time.time()),
                 "follow": fol, "panes": panes}
        frame, emptied = follow_cut(frame, frame_max)
        if emptied:
            for st in panes_st.values():
                st["sent"] = {}  # the next frame sends them again
        try:
            out.write(json.dumps(frame, separators=(",", ":")) + "\n")
            out.flush()
        except (OSError, ValueError):
            return None, 0
        if wait(every) or time.time() - start >= secs:
            return None, 0


def dump(args, roots=None, out=None, env=None, stdin=None, **follow):
    """Print one dump JSON object (exit 0; 2 = a refusal or an unknown platform, the object says why), or for
    `follow` a stream of frames (`dump_follow`; FOLLOW keyword arguments go to it, stdin defaults to sys.stdin).
    Scopes of HUB-REMOTE.md § 2.1: a bad scope gets {"error": "scope"}, a `view` scope below the machine's `view`
    level {"error": "level", "needs": "view"}."""
    os.environ["GIT_OPTIONAL_LOCKS"] = "0"
    sys.dont_write_bytecode = True
    env = os.environ if env is None else env
    out = out or sys.stdout
    scope, val = dump_scope(args, env)
    code = 0
    if scope == "bad":
        obj, code = dump_refusal("scope"), 2
    elif scope in DUMP_VIEW_KINDS and hub_mod().LEVELS.get(remote_cap(), 0) < hub_mod().LEVELS["view"]:
        obj, code = dump_refusal("level", needs="view"), 2
    elif scope == "get":
        obj, code = dump_get(val, roots, env)
    elif scope == "follow":
        log_remote_read(scope, val[0], env)
        obj, code = dump_follow(val, roots, out, sys.stdin if stdin is None else stdin, **follow)
        if obj is None:
            return code
    elif scope == "sessions":
        log_remote_read(scope, None, env)
        obj, code = dump_sessions(val == ["all"], roots)
    else:
        reg = Registry(roots)
        obj = dump_summary(reg, env)
        if scope == "platform":
            extras = hub_mod().LEVELS.get(remote_cap(), 0) >= hub_mod().LEVELS["view"]
            try:
                obj.update(dump_platform(reg.get(val), reg, extras))
                if extras:
                    log_remote_read("platform", val, env)
            except NotFound:
                obj["error"], code = "unknown platform", 2
    out.write(json.dumps(obj, separators=(",", ":")) + "\n")
    out.flush()
    return code


# ---- remote control (FEATURES § 12.7) ---------------------------------------------------------------------
REMOTE_KEYS = frozenset(("remote_action", "rid", "verb", "platform", "args", "confirm", "actor"))
REMOTE_RID_RE = re.compile(r"^[0-9a-f]{16}\Z")
REMOTE_ACTOR_RE = re.compile(r"^hub:[A-Za-z0-9._-]{1,40}:[A-Za-z0-9._-]{1,16}\Z")
REMOTE_CMD_RE = re.compile(r"(?:^|\s)--remote-action\s*\Z")
CONFIRM_MAX = 200
# verbs answered by a route other than POST /api/action (the rest are /api/action actions of the same name)
REMOTE_POST = {"control": ("api_control", None), "whatif": ("api_whatif", None),
               "draft-save": ("api_draft_post", "save"), "draft-delete": ("api_draft_post", "delete"),
               "draft-check": ("api_draft_check", None), "draft-submit": ("api_draft_submit", None)}
REMOTE_GET = {"controls-show": ("api_controls", ()), "schedule-show": ("api_schedule", ()), "drafts": ("api_drafts", ()), "draft-get": ("api_draft", ("d",)),
              "draft-base": ("api_draft_base", ("base",)), "templates": ("api_templates", ()),
              "template": ("api_template", ("name",)), "undo-plan": ("api_undo_plan", ("step",))}
REMOTE_READ = frozenset(REMOTE_GET) | {"whatif", "draft-check"}
# the hub checks these argument shapes before sending (the remote checks everything again)
HUB_ARG_RES = {"step": CTL_STEP_RE, "entry": CTL_ENTRY_RE, "key": CTL_KEY_RE, "rung": CTL_RUNG_RE,
               "until": CTL_UNTIL_RE, "hours": CTL_HOURS_RE}


def remote_cap():
    """This machine's cap on remote control: policy key remote_control (off unless set, also when unreadable)."""
    try:
        pol, err, _ = kit_controls().read_policy()
    except Exception:  # an old or broken kit: off
        return "off"
    v = None if err else pol.get("remote_control")
    return v if v in hub_mod().CONTROL_VALUES else "off"


def hub_label():
    """This hub's name in an actor (`hub:<label>:<token id>`): the host name, cut to the actor's shape."""
    return re.sub(r"[^A-Za-z0-9._-]", "-", socket.gethostname())[:40] or "hub"


NO_HUB_PROBLEMS = ("A hub can retry, resolve or skip a blocked step right away, but cannot schedule it: "
                   "schedule it on the machine itself.")
# HUB-REMOTE § 3.2: the arguments each problem, gate and scheduler verb takes (the local /api/action's)
PROBLEM_VERB_KEYS = {"retry-now": ("step",), "resolve": ("step", "reason"), "skip": ("step", "reason"),
                     "gate-answer": ("step", "answers", "other", "amend"), "scheduler-start": ()}
CHAT_ARGS = ("target", "text")


def chat_args(args, windows=False):
    """{kind, n} of a `chat-send`'s args (HUB-REMOTE § 3.2), checked by the machine's own chat rules
    (`chat.parse_target`, `chat.check_text`): on the hub before sending, with the Windows `claude.cmd` rule when
    the machine runs Windows (WINDOWS); on the machine again before `chat.send`, which checks its real claude.
    BadRequest with the field at fault; never the text in an answer."""
    extra = set(args) - set(CHAT_ARGS)
    if extra:
        raise field_error("unknown field %s" % str(sorted(extra)[0])[:40], "args")
    cm = chat_mod()
    try:
        kind, _ = cm.parse_target(args.get("target"))
    except cm.ChatError as e:
        raise field_error(str(e), "target")
    text = args.get("text")
    try:
        cm.check_text(text, kind, "claude.cmd" if windows else None)
    except cm.ChatError as e:
        raise field_error(str(e), "text")
    return {"kind": kind, "n": len(text)}


CLOUD_ARGS = {"action": None, "task": "TASK_MAX", "message": "MSG_MAX", "title": "TITLE_MAX", "ref": 300,
              "id": 300, "account": 64, "confirm": None}


def cloud_args(args, windows=False):
    """{"cloud": action} of a `cloud` verb's args (HUB-REMOTE § 3.2), checked by the cloud module's own rules
    (`cloud.check_task`, `cloud.check_message`): on the hub before sending, with the Windows `claude.cmd` rule
    when the machine runs Windows (`new` puts the task on claude's command line); on the machine again before
    `api_cloud_post`, which checks its real claude. BadRequest with the field at fault; never the text."""
    extra = set(args) - set(CLOUD_ARGS)
    if extra:
        raise field_error("unknown field %s" % str(sorted(extra)[0])[:40], "args")
    cl = cloud_mod()
    action = args.get("action")
    if action not in ("new", "add", "send", "remove"):
        raise field_error("action must be new, add, send or remove", "action")
    for k, cap in CLOUD_ARGS.items():
        if cap is None or args.get(k) is None:
            continue
        limit = getattr(cl, cap) if isinstance(cap, str) else cap
        if not isinstance(args[k], str) or len(args[k]) > limit:
            raise field_error("%s must be text of at most %d characters" % (k, limit), k)
    if "confirm" in args and not isinstance(args["confirm"], bool):
        raise field_error("confirm must be true or false", "confirm")
    try:
        if action == "new":
            if args.get("confirm") is not True:
                raise field_error("confirm the create: " + cl.STATEMENT, "confirm")
            try:
                cl.check_task(args.get("task") or "", "claude.cmd" if windows else None)
            except cl.CloudError as e:
                raise field_error(str(e), "task")
        elif action == "send":
            cl.check_message(args.get("message") or "")
    except cl.CloudError as e:
        raise field_error(str(e), "message")
    return {"cloud": action}


POLICY_NEVER_MSG = ("%s can be changed only on the machine itself, not from a hub: run `loopster policy set %s "
                    "<value>` there")


def policy_args(args):
    """{"keys": [...]} of a `policy-set` verb's args (HUB-REMOTE § 3.2): known policy keys only, and never
    remote_control or channel (403, on the hub and on the machine); the values are checked by controls.py."""
    extra = set(args) - {"set"}
    if extra:
        raise field_error("unknown field %s" % str(sorted(extra)[0])[:40], "args")
    ch = args.get("set")
    if not isinstance(ch, dict) or not ch:
        raise field_error("set must be a non-empty object", "set")
    C = kit_controls()
    for k in sorted(ch):
        if k not in C.POLICY_KEYS:
            raise field_error("unknown policy key %s" % str(k)[:40], "set")
    for k in sorted(ch):
        if k in perms_mod().HUB_POLICY_NEVER:
            raise ChildFailed(403, POLICY_NEVER_MSG % (k, k), "set")
    return {"keys": sorted(ch)}


def problem_args(verb, args, confirm):
    """The checked audit fields ({step} or {}) of a blocked-step, stage-gate or scheduler verb (HUB-REMOTE § 3.2),
    with the local /api/action's own shapes: its arguments only, the step id, the typed confirm of `skip` (none
    for the others), reasons and answers by size. Run by the hub before sending and by the machine again."""
    extra = set(args) - set(PROBLEM_VERB_KEYS[verb])
    if extra:
        raise field_error("unknown field %s" % str(sorted(extra)[0])[:40], "args")
    step = None
    if verb != "scheduler-start" and (verb != "retry-now" or args.get("step") not in (None, "")):
        step = ctl_match(args.get("step"), CTL_STEP_RE, "step")
    if verb == "skip":
        if confirm != step:
            raise field_error("type the step id to confirm", "confirm")
    elif confirm is not None:
        raise field_error("bad confirm", "confirm")
    if args.get("reason") not in (None, ""):
        ctl_text(args.get("reason"), "reason", 200)
    if verb == "gate-answer":
        answers, other = args.get("answers"), args.get("other") or []
        if not isinstance(answers, dict) or not answers or len(answers) > 20:
            raise field_error("answers must be an object {Q1: option number or text}", "answers")
        for qid, val in answers.items():
            if not (isinstance(qid, str) and GATE_QID_RE.match(qid)):
                raise field_error("bad question id", "answers")
            if isinstance(val, bool) or not isinstance(val, (str, int)):
                raise field_error("an answer is an option number or text", "answers")
            ctl_text(str(val), "answers", 300)
        if not isinstance(other, list) or len(other) > 20 or \
                not all(isinstance(q, str) and GATE_QID_RE.match(q) for q in other):
            raise field_error("other must be a list of question ids", "other")
        if not isinstance(args.get("amend", False), bool):
            raise field_error("amend must be true or false", "amend")
    return {"step": step} if step else {}


def remote_args(verb, args, windows=False):
    """The checked audit fields of a verb with its own argument check (chat-send, cloud, policy-set), else None."""
    H = hub_mod()
    if verb == H.CHAT_SEND_VERB:
        return {"chat": chat_args(args, windows)}
    if verb == "cloud":
        return cloud_args(args, windows)
    if verb == "policy-set":
        return policy_args(args)
    return None


def hub_precheck(args, confirm, verb=None, windows=False):
    """The hub's own check before anything is sent (FEATURES § 12.7): the local routes' regexes for the
    argument names they share; free text only by size. BadRequest on a bad shape. `draft-submit`'s target is
    the editor's (queue, running, queued:<file>), not a step or phase id."""
    if verb == "schedule-add" and args.get("kind") in PROBLEM_ACTIONS:
        raise field_error(NO_HUB_PROBLEMS, "kind")
    if verb in PROBLEM_VERB_KEYS:
        problem_args(verb, args, confirm)
        return
    if remote_args(verb, args, windows) is not None:
        if confirm is not None:
            raise field_error("bad confirm", "confirm")
        return
    for k, rx in HUB_ARG_RES.items():
        if k in args:
            v = args[k]
            if isinstance(v, bool) or not isinstance(v, (str, int, float)) or not rx.match(str(v)):
                raise field_error("bad " + k, k)
    if verb == "draft-submit":
        if "target" in args and not (isinstance(args["target"], str) and DRAFT_TARGET_RE.match(args["target"])):
            raise field_error("bad target", "target")
    elif "target" in args and not (isinstance(args["target"], str) and (CTL_STEP_RE.match(args["target"]) or
                                                                       CTL_PHASE_RE.match(args["target"]))):
        raise field_error("bad target", "target")
    if "program" in args and args["program"] != "current":
        ctl_match(args["program"], CTL_SLUG_RE, "program")
    if "id" in args and not (isinstance(args["id"], str) and (CTL_REQ_ID_RE.match(args["id"]) or
                                                             SCHED_RULE_RE.match(args["id"]))):
        raise field_error("bad id", "id")
    if "kind" in args and args["kind"] not in SCHED_KINDS:
        raise field_error("bad kind", "kind")
    if isinstance(args.get("args"), list):
        for v in args["args"]:
            if not (isinstance(v, str) and (SCHED_TIME_RE.match(v) or CTL_STEP_RE.match(v) or SCHED_PLAT_RE.match(v))):
                raise field_error("bad schedule argument", "args")
    if confirm is not None and not (isinstance(confirm, str) and len(confirm) <= CONFIRM_MAX and
                                    (CTL_STEP_RE.match(confirm) or CTL_ENTRY_RE.match(confirm))):
        raise field_error("bad confirm", "confirm")


class _RemoteAuth:
    """The auth a remote request runs under: its actor only (the hub checked the token)."""

    def __init__(self, actor):
        self._actor = actor

    def actor(self):
        return self._actor

    def locked(self):
        return False


class RemoteHandler(Handler):
    """A Handler without a socket: `--remote-action` calls the same route methods as the local POST and GET
    routes (same argument checks, confirm rules and children); `send` keeps the answer instead of writing it."""

    chat_src = "hub"

    def __init__(self, registry, actor):  # noqa: the socket handler's __init__ would serve a request
        import http.client
        import types
        self.server = types.SimpleNamespace(registry=registry, auth=_RemoteAuth(actor), server_address=(HOST, 0),
                                            hub_poller=None, hub_error=None, hook_events=None)
        self.headers = http.client.HTTPMessage()  # no If-None-Match, no gzip
        self.command, self.path, self.answer = "POST", "/", None

    def need(self, perm, platform=None, host=None):  # the hub checked the token and its permissions
        return

    def send(self, code, body=b"", ctype="application/json; charset=utf-8", headers=(), api=True):
        self.answer = (code, body)

    def optional_principal(self):  # a remote read never unlocks a no-token route's locked parts
        return None

    def run_get(self, route, q, monitored=True):
        """(status, body) of one local GET route for `--dump get`, with do_GET's monitoring check (unless
        `monitored` is false: the `platform` bundle) and error answers (never a trace or a path)."""
        self.command, self.path, self.answer = "GET", route, None
        try:
            if monitored and route not in MONITOR_FREE:
                self.check_monitored(one(q, "p"))
            ROUTES[route](self, q)
        except Forbidden as e:
            self.deny(403, str(e), permission=e.perm)
        except BadRequest as e:
            self.error(400, str(e))
        except MonitoringOff as e:
            self.send(409, json.dumps({"error": str(e), "monitored": False}).encode())
        except Conflict as e:
            self.error(409, str(e))
        except NotFound as e:
            self.error(404, str(e))
        except ChildFailed as e:
            self.error(e.code, str(e))
        except Exception:  # never a trace or a path
            self.error(500, "internal error")
        return self.answer if self.answer is not None else (500, json.dumps({"error": "no answer"}).encode())

    def dispatch(self, verb, pid, args, confirm):
        if verb in REMOTE_GET:
            name, keys = REMOTE_GET[verb]
            q = {"p": [pid]}
            for k in keys:
                if isinstance(args.get(k), str):
                    q[k] = [args[k]]
            return getattr(self, name)(q)
        if verb in REMOTE_POST:
            name, op = REMOTE_POST[verb]
            data = dict(args, p=pid)
            if op:
                data["op"] = op
            return getattr(self, name)(data)
        if verb == hub_mod().CHAT_SEND_VERB:  # the local POST /api/chat, after the same checks the hub made
            chat_args(args)
            return self.api_chat_post({"p": pid, "target": args["target"], "text": args["text"]})
        if verb == "cloud":  # the local POST /api/cloud; `new` and `add` work on the request's project
            cloud_args(args)
            return self.api_cloud_post(dict(args, project=pid))
        if verb == "policy-set":  # the local POST /api/policy, never remote_control or channel
            policy_args(args)
            return self.api_policy_post({"set": args["set"]})
        if verb in PROBLEM_VERB_KEYS:  # the local POST /api/action, after the same checks the hub made
            problem_args(verb, args, confirm)
        data = {"p": pid, "action": verb, "args": args}
        if confirm is not None:
            data["confirm"] = confirm
        return self.api_action(data)


def _remote_fail(status, msg, field=None):
    return status, {"ok": False, "status": status, "error": msg, "field": field}


def _remote_run(raw, env, roots, row):
    """(status, answer) of one request; `row` collects the validated audit fields."""
    H = hub_mod()
    cmd = env.get("SSH_ORIGINAL_COMMAND")
    if cmd and not REMOTE_CMD_RE.search(cmd):
        return _remote_fail(400, "this key runs only --remote-action")
    if len(raw) > H.REQUEST_MAX:
        return _remote_fail(413, "request larger than %d KB" % (H.REQUEST_MAX // 1024))
    try:
        req = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return _remote_fail(400, "request is not valid JSON")
    if not isinstance(req, dict):
        return _remote_fail(400, "request must be a JSON object")
    extra = set(req) - REMOTE_KEYS
    if extra:
        return _remote_fail(400, "unknown key %s" % str(sorted(extra)[0])[:40])
    if req.get("remote_action") != 1 or not isinstance(req.get("rid"), str) or not REMOTE_RID_RE.match(req["rid"]):
        return _remote_fail(400, "not a remote action request (version 1)")
    actor = req.get("actor")
    if not isinstance(actor, str) or not REMOTE_ACTOR_RE.match(actor):
        return _remote_fail(400, "bad actor", "actor")
    row.update(actor=actor, rid=req["rid"])
    verb = req.get("verb")
    if not isinstance(verb, str) or H.verb_level(verb) is None:
        return _remote_fail(400, "unknown verb", "verb")
    row["verb"] = verb
    pid = req.get("platform")
    if not isinstance(pid, str) or not ID_RE.match(pid):
        return _remote_fail(400, "bad platform", "platform")
    row["platform"] = pid
    args = req.get("args")
    args = {} if args is None else args
    if not isinstance(args, dict):
        return _remote_fail(400, "args must be an object", "args")
    confirm = req.get("confirm")
    if confirm is not None and (not isinstance(confirm, str) or len(confirm) > CONFIRM_MAX):
        return _remote_fail(400, "bad confirm", "confirm")
    if verb == "schedule-add" and args.get("kind") in PROBLEM_ACTIONS:
        return _remote_fail(403, NO_HUB_PROBLEMS, "kind")
    try:  # the audit line: chat target kind and length, cloud action, policy keys; never a text (§ 6.4)
        row.update(problem_args(verb, args, confirm) if verb in PROBLEM_VERB_KEYS else remote_args(verb, args) or {})
    except (BadRequest, ChildFailed):
        pass
    cap = remote_cap()
    if not H.verb_allowed(verb, cap):
        return _remote_fail(403, "remote control is off on this machine" if cap == "off" else
                            "this machine lets a hub only look, not change anything (remote_control = view)"
                            if cap == "view" else
                            "this machine allows a hub only runner actions (remote_control = %s)" % cap)
    registry = Registry(roots)
    handler = RemoteHandler(registry, actor)
    try:
        plat = registry.get(pid)
        try:
            with open(os.path.join(plat.loop, "controls.py"), encoding="utf-8") as f:
                if '"web", "cli", "hub"' in f.read():
                    plat.ctl_source = "hub"
        except OSError:
            pass
        handler.dispatch(verb, pid, args, confirm)
    except BadRequest as e:
        return _remote_fail(400, str(e), getattr(e, "field", None))
    except NotFound as e:
        return _remote_fail(404, str(e))
    except Conflict as e:
        return _remote_fail(409, str(e))
    except ChildFailed as e:
        return _remote_fail(e.code, str(e), e.field)
    except Exception:  # never a trace or a path
        return _remote_fail(500, "internal error")
    if handler.answer is None:
        return _remote_fail(500, "no answer")
    code, body = handler.answer
    try:
        obj = json.loads(body.decode("utf-8")) if body else None
    except (UnicodeDecodeError, ValueError):
        obj = None
    if 200 <= code < 300:
        return code, {"ok": True, "status": code, "result": obj}
    obj = obj if isinstance(obj, dict) else {}
    return _remote_fail(code, str(obj.get("error") or "refused"), obj.get("field"))


def remote_action(roots=None, stdin=None, out=None, env=None):
    """`server.py --remote-action` (the alias script on a remote before 4.9; FEATURES § 12.7), the forced command of the
    hub's control key: one JSON request from stdin (at most 300 KB; nothing from it reaches a command line), checked
    against this machine's own cap and by the same code as its POST routes; prints one JSON answer, appends
    remote-actions.log. Exit 0
    whenever an answer was printed."""
    sys.dont_write_bytecode = True
    env = os.environ if env is None else env
    H = hub_mod()
    stdin = stdin if stdin is not None else sys.stdin.buffer
    out = out or sys.stdout
    try:
        raw = stdin.read(H.REQUEST_MAX + 1)
    except OSError:
        raw = b""
    row = {"t": int(time.time()), "client": (env.get("SSH_CONNECTION") or "").split(" ")[0][:64] or None,
           "actor": None, "verb": None, "platform": None}
    status, ans = _remote_run(raw, env, roots, row)
    text = json.dumps(ans, separators=(",", ":"))
    limit = H.READ_ANSWER_MAX if row["verb"] in REMOTE_READ else H.ANSWER_MAX
    if len(text.encode("utf-8")) > limit:
        ans = {"ok": ans["ok"], "status": status, "result": {"ok": ans["ok"], "result": "done", "cut": True}} \
            if ans["ok"] else {"ok": False, "status": status, "error": str(ans.get("error"))[:400]}
        text = json.dumps(ans, separators=(",", ":"))
    row["status"] = status
    H.audit_action(os.path.join(state_dir(), "remote-actions.log"), row)
    out.write(text + "\n")
    out.flush()
    return 0


SESSION = "loopster-web"
# names: old — a server started before Loopster 4.9 (tmux session, pid file): --stop, --status and --token find it
# until 5.0 (aliases.WEB)
OLD_SESSION, OLD_PID_FILE = "loop-web", "loop-web.pid"  # names: old
PID_FILE, LOG_FILE = "loopster-web.pid", "loopster-web.log"
START_WAIT = 20.0
# Windows --start: a child outside the console's process group, without a console window (WINDOWS § 5.8)
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000
# the tmux server's environment is not the caller's: these are handed to the detached server explicitly
PASS_ENV = ("HOME", "PATH", "LOOPSTER_WEB_STATE", "LOOPSTER_WEB_ROOTS", "LOOPSTER_PLAN_USAGE", "LOOPSTER_HOME",
            "CLAUDE_CONFIG_DIR", "LOOPSTER_CONFIG", "LOOPSTER_TZ", "LOOPSTER_SSH_HINT", "LOOPSTER_POLICY", "LOOPSTER_PRESETS")


def state_dir():
    return os.path.abspath(os.environ.get("LOOPSTER_WEB_STATE") or os.path.join(str(config.kit_home()), "web", "state"))


def _state_file(name):
    return os.path.join(state_dir(), name)


def _tmux(*args):
    try:
        return subprocess.run(("tmux",) + args, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(args, 127, "", str(e))


def _live_sessions():
    """The web's tmux sessions that exist: SESSION, and OLD_SESSION of a server started before 4.9."""
    if os_compat.IS_WINDOWS:
        return []
    return [s for s in (SESSION, OLD_SESSION) if _tmux("has-session", "-t", "=" + s).returncode == 0]


def session_exists():
    return bool(_live_sessions())


def _our_sessions():
    """The web's tmux sessions started from this state folder (`--start` runs them with `-c <state folder>`), so
    --stop never ends a server that another state folder owns."""
    if not session_exists():
        return []
    ours = []
    for name in _live_sessions():
        r = _tmux("display-message", "-p", "-t", "=" + name, "#{session_path}")
        if r.returncode == 0 and os.path.realpath(r.stdout.strip() or "/nonexistent") == os.path.realpath(state_dir()):
            ours.append(name)
    return ours


def session_is_ours():
    return bool(_our_sessions())


def _pid_file():
    """The pid file in the state folder: PID_FILE, else the OLD_PID_FILE of a server started before 4.9."""
    new, old = _state_file(PID_FILE), _state_file(OLD_PID_FILE)
    return old if not os.path.exists(new) and os.path.exists(old) else new


def _remove_alive():
    """The web marker (HEALTH.md § 2): gone after an asked-for stop, so nothing reports it."""
    try:
        os.remove(_state_file(health.WEB_ALIVE))
    except OSError:
        pass


def _kit_version():
    try:
        with open(os.path.join(str(config.kit_home()), "VERSION"), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def write_alive(pid, port, folder):
    """The detached server's marker in FOLDER (its pid file's), written once the port is bound (HEALTH.md § 2)."""
    created = os_compat._win_process_created(pid) if os_compat.IS_WINDOWS else None
    path = os.path.join(folder, health.WEB_ALIVE)
    os_compat.write_text(path + ".tmp", health.web_marker_text(pid, port, created, _kit_version()))
    os_compat.replace(path + ".tmp", path)


def web_stop_state():
    """The stale web marker (health.web_state with this module's server check), else None."""
    return health.web_state(state_dir(), is_server=_is_server)


def notify_web_stop(detail, roots):
    """Send stopped_unexpectedly once through the first watched project (page order) whose notifications are on
    and include the event (HEALTH.md § 3); with none, no message."""
    try:
        notify = _engine("notify")
        plats = Registry(roots).monitored()
        for p in sorted(plats.values(), key=lambda p: p.name):
            n = notify.Notifier(p.loop)
            if n.on() and "stopped_unexpectedly" in n.events():
                n.emit("stopped_unexpectedly", detail=detail)
                return True
    except Exception as e:  # noqa: BLE001  a notification never blocks the start
        print("loopster web: could not send the notification: %s" % e, file=sys.stderr)
    return False


def _report_last_stop(roots):
    """--start: an old marker whose server is gone becomes loopster-web.last-stop, one line and one event."""
    st = web_stop_state()
    if not st:
        return
    now = int(time.time())
    try:
        os_compat.write_text(_state_file(health.WEB_LAST_STOP), json.dumps(
            {"last_seen": st["last_seen"], "cause": st["cause"], "started_again": now}) + "\n")
    except OSError:
        pass
    print(health.web_start_line(st))
    if not st["notified"]:
        health.mark_notified(st["path"], now)
        notify_web_stop(health.web_event_detail(st), roots)
    _remove_alive()


def _remove_pid_files():
    for name in (PID_FILE, OLD_PID_FILE):
        try:
            os.remove(_state_file(name))
        except OSError:
            pass


SERVER_CMD = re.compile(r"web[/\\]server\.py|loop_web\.py")  # names: old (loop_web.py)


def _is_server(pid, created=None):
    """Whether `pid` is a live web server (`web/server.py`, or the alias script of a server started before 4.9; a
    recycled pid is not: Windows compares the creation time)."""
    if os_compat.IS_WINDOWS:
        return os_compat.pid_alive(pid, created=created)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            return bool(SERVER_CMD.search(f.read().decode("utf-8", "replace")))
    except OSError:  # no /proc
        return bool(SERVER_CMD.search(_run(["ps", "-p", str(pid), "-o", "command="])))


def server_state():
    """(pid, port) of the running server recorded in the state folder, else None."""
    try:
        with open(_pid_file(), encoding="utf-8") as f:
            vals = [int(x) for x in f.read().split()]
        pid, port = vals[:2]
    except (OSError, ValueError):
        return None
    created = vals[2] if len(vals) > 2 else None
    return (pid, port) if pid > 1 and _is_server(pid, created) else None


def pid_line(pid, port):
    """The pid file line: `<pid> <port>`, on Windows plus the creation time (FILETIME ticks)."""
    created = os_compat._win_process_created(pid) if os_compat.IS_WINDOWS else None
    return "%d %d\n" % (pid, port) if created is None else "%d %d %d\n" % (pid, port, created)


def urls(port, token=None):
    frag = "#token=%s" % token if token else ""
    return ("loopster web: http://%s:%d/%s\nfrom another machine: ssh -L %d:%s:%d %s"
            % (HOST, port, frag, port, HOST, port, config.get("LOOPSTER_SSH_HINT", warn=False)))


def boot_token(read_only, detached):
    """(token, file) for the serving process: none when read-only; the detached server reads the file --start
    wrote (a new one if it is missing); a foreground server keeps its own token in memory only."""
    if read_only:
        return None, None
    if detached:
        path = _state_file("token")
        token = read_token(path)
        if not token:
            token = new_token()
            write_token(path, token)
        return token, path
    return new_token(), None


def serve_banner(port, token, detached):
    """The line the serving process prints: never the token when it goes to the detached server's log."""
    if detached or not token:
        return "loopster web: http://%s:%d/" % (HOST, port)
    return "loopster web: http://%s:%d/#token=%s" % (HOST, port, token)


def _remove_token():
    try:
        os.remove(_state_file("token"))
    except OSError:
        pass


def port_free(port):
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # as the server: TIME_WAIT is not "held"
        try:
            s.bind((HOST, port))
        except OSError:
            return False
    return True


def start(port, roots, read_only=False, hosts=None):
    running = server_state()
    if running:
        print("loopster web: already running (pid %d)\n%s"
              % (running[0], urls(running[1], read_token(_state_file("token")))))
        return 0
    if session_exists():
        print("loopster web: tmux session %s already exists (started with another state folder?); "
              "end it with --stop" % SESSION, file=sys.stderr)
        return 1
    if not 0 < port < 65536 or not port_free(port):
        print("loopster web: port %d is already in use by another process (or invalid); choose one with --port"
              % port, file=sys.stderr)
        return 1
    os.makedirs(state_dir(), mode=0o700, exist_ok=True)
    if not os_compat.IS_WINDOWS:
        os.chmod(state_dir(), 0o700)
    _report_last_stop(roots)
    pid_file, log = _state_file(PID_FILE), _state_file(LOG_FILE)
    _remove_pid_files()
    token = None
    if read_only:
        _remove_token()
    else:  # a fresh token on every start, handed over through the 0600 file only
        token = new_token()
        write_token(_state_file("token"), token)
    cmd = [sys.executable, "-B", os.path.abspath(__file__), "--port", str(port),
           "--pid-file", pid_file, "--log", log] + (["--read-only"] if read_only else [])
    for r in roots or ():
        cmd += ["--root", os.path.abspath(r)]
    if hosts is not None:
        cmd += ["--hub"] + ([os.path.abspath(os.path.expanduser(hosts))] if hosts else [])
    if os_compat.IS_WINDOWS:  # no tmux: a detached child inherits this environment (WINDOWS § 5.8)
        try:
            child = subprocess.Popen(cmd, cwd=state_dir(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, close_fds=True,
                                     creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW)
        except OSError as e:
            print("loopster web: could not start the server: %s" % e, file=sys.stderr)
            _remove_token()
            return 1
        alive, where = (lambda: child.poll() is None), "detached"
    else:
        cmd = ["env"] + ["%s=%s" % (k, os.environ[k]) for k in PASS_ENV if k in os.environ] + cmd
        # several arguments: tmux executes them directly, without a shell
        done = _tmux("new-session", "-d", "-s", SESSION, "-c", state_dir(), *cmd)
        if done.returncode != 0:
            print("loopster web: could not start tmux: %s" % done.stderr.strip(), file=sys.stderr)
            _remove_token()
            return 1
        alive, where = session_exists, "tmux session " + SESSION
    until = time.time() + START_WAIT
    while time.time() < until:
        running = server_state()
        if running:
            print("loopster web: started (pid %d, %s, log %s%s)\n%s"
                  % (running[0], where, log, ", read-only" if read_only else "", urls(running[1], token)))
            return 0
        if not alive():
            break
        time.sleep(0.1)
    print("loopster web: the server did not start; see %s" % log, file=sys.stderr)
    _remove_token()
    return 1


def running_ids():
    """(pid, created) from the pid file, for re-checks while stopping."""
    try:
        with open(_pid_file(), encoding="utf-8") as f:
            vals = [int(x) for x in f.read().split()]
        return vals[0], (vals[2] if len(vals) > 2 else None)
    except (OSError, ValueError, IndexError):
        return 0, None


def stop():
    running = server_state()
    ours = _our_sessions()
    had_session = bool(ours)
    for name in ours:
        _tmux("kill-session", "-t", "=" + name)
    if not had_session and not running and session_exists():
        print("loopster web: tmux session %s belongs to another state folder; not stopped" % _live_sessions()[0],
              file=sys.stderr)
        return 1
    if running:
        try:
            os.kill(running[0], signal.SIGTERM)
        except OSError:
            pass
        until = time.time() + 5
        while _is_server(*running_ids()) and time.time() < until:
            time.sleep(0.1)
        if _is_server(*running_ids()):
            print("loopster web: pid %d did not stop" % running[0], file=sys.stderr)
            return 1
    _remove_pid_files()
    _remove_alive()
    _remove_token()
    print("loopster web: stopped" if running or had_session else "loopster web: was not running")
    return 0


def status():
    running = server_state()
    if running:
        print("loopster web: running (pid %d)\n%s" % (running[0], urls(running[1])))
        return 0
    if session_exists():
        print("loopster web: running in tmux session %s, not started from %s" % (_live_sessions()[0], state_dir()))
        return 0
    st = web_stop_state()
    print(health.web_status_line(st) if st else "loopster web: stopped")
    return 3


def _cmdline(pid):
    """The argument list of process `pid` ([] when it cannot be read: Windows, no /proc and no ps)."""
    try:
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            return [a.decode("utf-8", "replace") for a in f.read().split(b"\0") if a]
    except OSError:
        pass
    if os_compat.IS_WINDOWS:
        return []
    try:
        return shlex.split(_run(["ps", "-p", str(pid), "-o", "command="]))
    except ValueError:
        return []


def restart_renamed():
    """setup (RENAME.md § 6.2 item 7): a server started before 4.9 from this state folder (OLD_PID_FILE, tmux
    session OLD_SESSION) is stopped and started again as `loopster-web` with the same port, roots, hub and read-only
    choice (a new token, as with every restart). Nothing to do: exit 0."""
    if os.path.exists(_state_file(PID_FILE)) or not os.path.exists(_state_file(OLD_PID_FILE)):
        return 0
    running = server_state()
    if not running:
        _remove_pid_files()
        return 0
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--root", action="append")
    ap.add_argument("--read-only", action="store_true")
    ap.add_argument("--hub", nargs="?", const="")
    args = _cmdline(running[0])
    a, _ = ap.parse_known_args(args)
    read_only = a.read_only if args else not os.path.exists(_state_file("token"))
    if stop() != 0:
        return 1
    return start(running[1], a.root, read_only, a.hub)


def print_token():
    running = server_state()
    if not running:
        print("loopster web: stopped")
        return 3
    token = read_token(_state_file("token"))
    if not token:
        print("loopster web: running read-only (no token)")
        return 1
    print(urls(running[1], token))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Loopster web dashboard (127.0.0.1 only; writes need the token).")
    ap.add_argument("--port", type=int, default=default_port())
    ap.add_argument("--root", action="append", help="platform repository root (repeatable; default: discovery)")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--start", action="store_true", help="run detached (tmux session %s; Windows: a detached process)" % SESSION)
    mode.add_argument("--stop", action="store_true", help="end the detached server")
    mode.add_argument("--status", action="store_true", help="say whether it runs (exit 3 = stopped)")
    mode.add_argument("--token", action="store_true", help="print the URL with the write token again")
    mode.add_argument("--restart-renamed", action="store_true", help=argparse.SUPPRESS)  # setup, until 5.0
    ap.add_argument("--read-only", action="store_true", help="no write route at all, no token")
    ap.add_argument("--pid-file", help=argparse.SUPPRESS)  # set by --start for the detached server
    ap.add_argument("--log", help=argparse.SUPPRESS)
    ap.add_argument("--hub", nargs="?", const="", metavar="HOSTS_CONF",
                    help="also show other machines' projects read-only over SSH (default <kit home>/hosts.conf)")
    ap.add_argument("--dump", nargs="*", metavar="SCOPE",
                    help="print one JSON dump and exit: summary (default) or platform <id>; read by a hub over SSH")
    ap.add_argument("--remote-action", action="store_true",
                    help="run one hub control request read from stdin and exit (the control key's forced command)")
    ap.add_argument("--user", metavar="ACCOUNT",
                    help="with --dump or --remote-action: refuse to run under any other account than this one")
    a = ap.parse_args(argv)
    if a.user is not None and (a.remote_action or a.dump is not None):
        refused = user_refused(a.user)
        if refused:
            obj = _remote_fail(403, refused)[1] if a.remote_action else {"error": refused}
            sys.stdout.write(json.dumps(obj, separators=(",", ":")) + "\n")
            sys.stdout.flush()
            return 2
    if a.remote_action:
        return remote_action(a.root)
    if a.dump is not None:
        return dump(a.dump, a.root)
    if a.start:
        return start(a.port, a.root, a.read_only, a.hub)
    if a.stop:
        return stop()
    if a.status:
        return status()
    if a.token:
        return print_token()
    if a.restart_renamed:
        return restart_renamed()
    if a.log:
        fd = os.open(a.log, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os_compat.O_BINARY, 0o600)
        os.dup2(fd, 1)
        os.dup2(fd, 2)
        os.close(fd)
    detached = bool(a.pid_file)
    token, token_path = boot_token(a.read_only, detached)
    httpd = make_server(a.port, a.root, token=token, token_path=token_path, read_only=a.read_only, hosts=a.hub,
                        find=a.hub is not None)
    if a.pid_file:  # written once the port is bound: --start waits for it
        tmp = a.pid_file + ".tmp"
        os_compat.write_text(tmp, pid_line(os.getpid(), httpd.server_address[1]))
        os_compat.replace(tmp, a.pid_file)
        write_alive(os.getpid(), httpd.server_address[1], os.path.dirname(os.path.abspath(a.pid_file)))
    print(serve_banner(httpd.server_address[1], token, detached or bool(a.log)), flush=True)
    httpd.health.start(_state_file(health.SAMPLES_FILE))  # the top bar's 24 hours
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    # a clean end only (Ctrl-C): no SIGTERM handler, since a shutdown sends TERM too (HEALTH.md § 2)
    if a.pid_file:
        try:
            os.remove(os.path.join(os.path.dirname(os.path.abspath(a.pid_file)), health.WEB_ALIVE))
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
