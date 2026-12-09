"""Notifications (FEATURES § 7, kit 4.1 S014): ntfy, Telegram, e-mail, desktop and a generic webhook.

Off by default (LOOPSTER_NOTIFY=off: the runner never calls this module). The runner starts
`notify.py emit --event <e> --program <p> [--step <id>] [--detail <line>] [--until <epoch>]` in the background
and never waits for it. An emit appends the event to `loopster/.state/notify/outbox.jsonl`, takes a non-blocking
per-platform lock (a second emitter leaves its event in the outbox and exits) and sends what the rate allows;
the rest is held for one digest. A failed message is retried at the next emit (3 tries, then dropped with a line
in `notify.log`). `loopster.log` gets only `notify: <channel> failing (<reason>)`, at most once per hour per channel.

Secrets live in one machine-wide file `<kit home>/notify.env` (KEY=value, parsed, never sourced; 0600 in a 0700
folder; icacls on Windows), written by `notify.py setup <channel>` (getpass) or by hand. They never reach the
outbox, a log, a child's argv or the `status` answer; any secret value found in a message text is masked.

CLI: emit | flush | test --channel <c> | status | setup <channel>. Exit codes as common (0 ok, 1 failed, 2 usage).
Python 3 standard library only."""
import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import secrets as _random
import smtplib
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _p in (str(HERE), str(HERE.parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import common  # noqa: E402

CHANNELS = ("ntfy", "telegram", "email", "desktop", "webhook")
EVENTS = ("step_done", "program_done", "all_done", "stuck", "deferred", "owner_queue", "verify_failed",
          "usage_wait", "env_fault", "runner_stopped", "merge_conflict", "limit_fallback",
          "blocked", "skip_ahead", "unblocked", "waiting_blocked", "gate_open", "gate_default", "owner_action",
          "signin_expiring", "pitfall_learned", "pitfall_dropped", "looping", "stopped_unexpectedly")
EVENT_NAMES = {"step_done": "step done", "program_done": "program done", "all_done": "all done",
               "stuck": "stuck", "deferred": "deferred", "owner_queue": "owner queue",
               "verify_failed": "verify failed", "usage_wait": "usage wait", "env_fault": "environment fault",
               "runner_stopped": "runner stopped", "merge_conflict": "merge conflict",
               "limit_fallback": "limit fallback", "blocked": "blocked", "skip_ahead": "skipped ahead",
               "unblocked": "unblocked", "waiting_blocked": "waiting on blocked",
               "gate_open": "stage gate open", "gate_default": "stage gate default taken",
               "owner_action": "owner action needed", "signin_expiring": "sign-in expiring",
               "pitfall_learned": "pitfall learned", "pitfall_dropped": "pitfall dropped",
               "looping": "step repeating (repeat guard)", "stopped_unexpectedly": "stopped unexpectedly",
               "test": "test"}
# pitfall_learned / pitfall_dropped (FEATURES § 18.3, 4.7 S016): the runner's miner wrote or removed a learned pitfall;
# not urgent and not in the default event list
# looping (FEATURES § 18.2/18.3, 4.7 S017): the loop guard found an attempt looping or ended it; not urgent, on by default
# gate_open (OWNER-UX § 6.5, 4.7 S002): the owner's answers are wanted before the default time, so it is urgent
# owner_action (OWNER-UX § 6d.1, 4.7 S005): a step set aside until the owner acts (installs, signs in, decides)
# signin_expiring (OWNER-UX § 6d.3, 4.7 S007): the Claude Code sign-in ends within 3 days (engine/signin.py)
# stopped_unexpectedly (4.11, HEALTH.md § 3): a runner or the web dashboard stopped without being asked; sent once
URGENT = {"stuck", "deferred", "env_fault", "runner_stopped", "blocked", "waiting_blocked", "gate_open", "owner_action",
          "signin_expiring", "stopped_unexpectedly"}
# FEATURES § 14.5/14.10 (kit 4.2): step title cut to 60 characters, the detail keeps only the step ids, the kind and
# the held-up count (a "<word>: <text>" part such as a fault or probe text is dropped, "held up:"/"blocked:" stay).
PROBLEM_EVENTS = {"blocked", "skip_ahead", "unblocked", "waiting_blocked"}
_PROBLEM_PART_RE = re.compile(r"^(?:held up|blocked): |^[^:]*$")
DEFAULTS = {"LOOPSTER_NOTIFY": "off", "LOOPSTER_NOTIFY_CHANNELS": "",
            "LOOPSTER_NOTIFY_EVENTS": "program_done all_done stuck deferred owner_queue env_fault runner_stopped "
                                  "blocked waiting_blocked gate_open gate_default owner_action signin_expiring looping "
                                  "stopped_unexpectedly",
            "LOOPSTER_NOTIFY_DETAIL": "ids", "LOOPSTER_NOTIFY_RATE": "6", "LOOPSTER_NOTIFY_DIGEST": "1h",
            "LOOPSTER_NOTIFY_QUIET": "", "LOOPSTER_NOTIFY_LABEL": ""}
# notify.env keys per channel; the first list = required to count as configured.
CHANNEL_KEYS = {
    "ntfy": (["NOTIFY_NTFY_URL"], ["NOTIFY_NTFY_TOKEN"]),
    "telegram": (["NOTIFY_TELEGRAM_TOKEN", "NOTIFY_TELEGRAM_CHAT"], ["NOTIFY_TELEGRAM_API"]),
    "email": (["NOTIFY_SMTP_HOST", "NOTIFY_SMTP_FROM", "NOTIFY_SMTP_TO"],
              ["NOTIFY_SMTP_PORT", "NOTIFY_SMTP_USER", "NOTIFY_SMTP_PASSWORD"]),
    "desktop": (["NOTIFY_DESKTOP"], []),
    "webhook": (["NOTIFY_WEBHOOK_URL"], ["NOTIFY_WEBHOOK_SECRET"]),
}
SECRET_KEYS = {"NOTIFY_NTFY_TOKEN", "NOTIFY_TELEGRAM_TOKEN", "NOTIFY_SMTP_PASSWORD", "NOTIFY_WEBHOOK_SECRET",
               "NOTIFY_NTFY_URL",   # an ntfy.sh topic name is the only secret on the public server
               "NOTIFY_WEBHOOK_URL"}  # chat webhooks (Slack, Discord …) carry their secret in the URL path
NOTIFY_KEY_RE = re.compile(r"^NOTIFY_[A-Z0-9_]+$")
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
HTTP_TIMEOUT = 10
MAX_TRIES = 3
DEDUP_SECS = 600
FAIL_LOG_GAP = 3600
LOCK_STALE = 120
TELEGRAM_API = "https://api.telegram.org"
NTFY_SERVER = "https://ntfy.sh"
_DUR_RE = re.compile(r"^\s*(\d+)\s*([smhd]?)\s*$")
_QUIET_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*$")

WIN_TOAST = r"""$t = $env:LOOPSTER_NOTIFY_TITLE; $b = $env:LOOPSTER_NOTIFY_BODY
if (Get-Module -ListAvailable -Name BurntToast) { Import-Module BurntToast; New-BurntToastNotification -Text $t, $b; exit 0 }
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$n = $x.GetElementsByTagName('text')
[void]$n.Item(0).AppendChild($x.CreateTextNode($t)); [void]$n.Item(1).AppendChild($x.CreateTextNode($b))
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($x))
"""


class NotifyError(Exception):
    """A delivery failed; the message is a short reason without secrets or URLs."""


# ---------------------------------------------------------------------------------------------- secrets

def kit_home():
    try:
        import config
        return Path(config.kit_home())
    except ImportError:
        if os.environ.get("LOOPSTER_HOME"):
            return Path(os.path.expanduser(os.environ["LOOPSTER_HOME"]))
        return Path(os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude")) / "loopster"


def env_path(home=None):
    return Path(home or kit_home()) / "notify.env"


def parse_env(text):
    """{NOTIFY_* key: value} of a notify.env text; parsed, never sourced. Other lines are ignored."""
    out = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, sep, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not sep or not NOTIFY_KEY_RE.match(key):
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        out[key] = value
    return out


def read_secrets(path=None):
    p = Path(path) if path else env_path()
    try:
        return parse_env(p.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return {}


def restrict_acl(path, run=subprocess.run):
    """Windows: only the current user may read or write PATH (inheritance removed, one grant)."""
    user = os.environ.get("USERNAME") or os.environ.get("USER") or ""
    try:
        r = run(["icacls", str(path), "/inheritance:r", "/grant:r", "%s:(R,W)" % user],
                capture_output=True, text=True, errors="replace", timeout=20, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def write_secrets(values, path=None, run=subprocess.run):
    """Merge VALUES into notify.env (0600 in a 0700 folder; icacls on Windows). Empty value = remove the key."""
    p = Path(path) if path else env_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    cur = read_secrets(p)
    for k, v in values.items():
        if not NOTIFY_KEY_RE.match(k) or "\n" in v or "\r" in v:
            raise ValueError("bad notify.env entry %s" % k)
        if v:
            cur[k] = v
        else:
            cur.pop(k, None)
    text = "# Loopster notifications (FEATURES § 7.5). Secret: keep this file private.\n"
    text += "".join("%s=%s\n" % (k, cur[k]) for k in sorted(cur))
    tmp = p.with_name(p.name + ".tmp%d" % os.getpid())
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        if common.is_windows():
            restrict_acl(tmp, run)
        else:
            os.chmod(tmp, 0o600)
        os.replace(tmp, p)
    finally:
        if tmp.exists():
            tmp.unlink()
    if not common.is_windows():
        try:
            os.chmod(p.parent, 0o700)
        except OSError:
            pass
    return p


def mode_problem(path=None):
    """A warning when notify.env is readable by others (POSIX mode wider than 0600); None when fine or absent."""
    p = Path(path) if path else env_path()
    if common.is_windows() or not p.exists():
        return None
    mode = p.stat().st_mode & 0o777
    if mode & 0o077:
        return "%s has mode %03o; run: chmod 600 %s" % (p.name, mode, p.name)
    return None


def configured(secrets):
    """{channel: 'configured' | 'not configured'} (no values: the web page gets only this)."""
    out = {}
    for ch, (need, _opt) in CHANNEL_KEYS.items():
        ok = all(secrets.get(k) for k in need)
        if ch == "desktop":
            ok = secrets.get("NOTIFY_DESKTOP", "").lower() in ("1", "on", "yes", "true")
        out[ch] = "configured" if ok else "not configured"
    return out


def mask(text, secrets):
    """TEXT with every secret value (4+ characters) replaced by ***."""
    for k, v in secrets.items():
        if v and len(v) >= 4 and (k in SECRET_KEYS or k.endswith(("_TOKEN", "_PASSWORD", "_SECRET"))):
            text = text.replace(v, "***")
    return text


# ---------------------------------------------------------------------------------------------- settings

def duration_secs(text, default=3600):
    m = _DUR_RE.match(str(text or ""))
    if not m:
        return default
    return int(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]


def settings(loop_dir, environ=None):
    """The LOOPSTER_NOTIFY* values: through the controls catalogue for keys it knows (models.conf, overlay, env),
    else the environment, else the defaults."""
    env = os.environ if environ is None else environ
    out = dict(DEFAULTS)
    known = {}
    try:
        import controls
        if any(k in controls.CATALOGUE for k in DEFAULTS):
            eff = controls.effective(loop_dir, environ)
            known = {k: eff[k][0] for k in DEFAULTS if k in eff}
    except Exception:
        known = {}
    for k in DEFAULTS:
        if k in known:
            out[k] = known[k]
        elif env.get(k) is not None:
            out[k] = env[k]
    return out


def tz_offset(now, value=None):
    try:
        import config
        return config.tz_offset(now, warn=False, value=value)
    except Exception:
        return 0


def in_quiet(window, now, offset):
    """True when NOW (epoch) lies in WINDOW 'HH:MM-HH:MM' at OFFSET seconds east of UTC."""
    m = _QUIET_RE.match(window or "")
    if not m:
        return False
    a = int(m.group(1)) * 60 + int(m.group(2))
    b = int(m.group(3)) * 60 + int(m.group(4))
    if a == b:
        return False
    cur = int((now + offset) // 60) % 1440
    return a <= cur < b if a < b else (cur >= a or cur < b)


def clock(ts, offset):
    return time.strftime("%H:%M", time.gmtime(ts + offset))


# ---------------------------------------------------------------------------------------------- message text

_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]+")


def one_line(text, limit=300):
    return _CTRL_RE.sub(" ", str(text or "")).strip()[:limit]


def task_counts(loop_dir, step_id=None):
    """(done, total, title of STEP_ID or '') from loopster/TASKS.md; (None, None, '') when unreadable."""
    try:
        text = (Path(loop_dir) / "TASKS.md").read_text(encoding="utf-8", errors="replace")
        steps = common.parse_tasks(text)
    except Exception:
        return None, None, ""
    done = sum(1 for s in steps if s.mark == "x")
    title = ""
    if step_id:
        s = common.find_step(steps, step_id)
        if s is not None:
            line = s.line
            m = common.TAG_RE.search(line)
            rest = line[m.end():] if m else re.sub(r"^\s*- \[.\]\s*\*\*[^*]+\*\*", "", line)
            title = one_line(rest, 100)
    return done, len(steps), title


def format_message(ev, label, detail="ids", offset=0):
    """(title, body) of one event record (FEATURES § 7.6)."""
    name = EVENT_NAMES.get(ev.get("event"), ev.get("event", ""))
    title = "[%s] %s" % (label, name)
    parts = [ev.get("program") or ""]
    if ev.get("step"):
        parts.append(ev["step"])
    body = "%s: %s" % (title, " ".join(p for p in parts if p))
    if ev.get("done") is not None and ev.get("total") is not None:
        body += " · %s/%s steps" % (ev["done"], ev["total"])
    if ev.get("until"):
        body += " · until %s" % clock(ev["until"], offset)
    if detail == "full":
        problem = ev.get("event") in PROBLEM_EVENTS
        if ev.get("title"):
            body += "\n" + (ev["title"][:60] if problem else ev["title"])
        text = ev.get("detail") or ""
        if problem:
            text = "; ".join(p for p in text.split("; ") if p.strip() and _PROBLEM_PART_RE.match(p.strip()))
        if text:
            body += "\n" + text
    return title, body


def format_digest(items, label, offset=0):
    """(title, body) of one digest over held event records, oldest first."""
    evs = sorted((i["ev"] for i in items), key=lambda e: e.get("ts", 0))
    groups, order = {}, []
    for e in evs:
        k = e.get("event")
        if k not in groups:
            groups[k] = []
            order.append(k)
        groups[k].append(e)
    parts = []
    for k in order:
        g = groups[k]
        name = EVENT_NAMES.get(k, k)
        steps = [e["step"] for e in g if e.get("step")]
        text = ("%d × %s" % (len(g), name)) if len(g) > 1 else name
        if steps:
            text += " (%s)" % (steps[0] if len(steps) == 1 or steps[0] == steps[-1] else steps[0] + "–" + steps[-1])
        if g[-1].get("until"):
            text += " until %s" % clock(g[-1]["until"], offset)
        parts.append(text)
    title = "[%s] %d events" % (label, len(evs))
    since = clock(evs[0].get("ts", 0), offset) if evs else ""
    return title, "%s since %s: %s" % (title, since, ", ".join(parts))


# ---------------------------------------------------------------------------------------------- transports

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def check_url(url):
    """Refuse anything but https:// (http:// only to localhost)."""
    u = urllib.parse.urlsplit(url)
    if u.scheme == "https" and u.hostname:
        return
    if u.scheme == "http" and (u.hostname or "") in LOCAL_HOSTS:
        return
    raise NotifyError("refused: https required")


def http_post(url, data, headers):
    """POST DATA (bytes) to URL; no redirects, 10 s timeout, certificate checks. Returns the status code."""
    check_url(url)
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    opener = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    try:
        with opener.open(req, timeout=HTTP_TIMEOUT) as r:
            return r.status
    except urllib.error.HTTPError as e:
        e.close()
        raise NotifyError("HTTP %d" % e.code) from None
    except urllib.error.URLError as e:
        reason = e.reason if isinstance(e.reason, str) else type(e.reason).__name__
        raise NotifyError(one_line(reason, 60)) from None
    except (OSError, ValueError) as e:
        raise NotifyError(type(e).__name__) from None


def send_ntfy(s, ev, title, body, post=http_post):
    target = s["NOTIFY_NTFY_URL"]
    url = target if "://" in target else NTFY_SERVER + "/" + target.lstrip("/")
    headers = {"Title": title.encode("utf-8").decode("latin-1", "replace"), "Tags": ev.get("event", ""),
               "Priority": "high" if ev.get("event") in URGENT else "default",
               "Content-Type": "text/plain; charset=utf-8"}
    if s.get("NOTIFY_NTFY_TOKEN"):
        headers["Authorization"] = "Bearer " + s["NOTIFY_NTFY_TOKEN"]
    post(url, body.encode("utf-8"), headers)


def send_telegram(s, ev, title, body, post=http_post):
    api = (s.get("NOTIFY_TELEGRAM_API") or TELEGRAM_API).rstrip("/")
    url = "%s/bot%s/sendMessage" % (api, s["NOTIFY_TELEGRAM_TOKEN"])
    data = json.dumps({"chat_id": s["NOTIFY_TELEGRAM_CHAT"], "text": body,
                       "disable_web_page_preview": True}).encode("utf-8")
    post(url, data, {"Content-Type": "application/json"})


def send_webhook(s, ev, title, body, post=http_post, version=""):
    data = json.dumps({"event": ev.get("event"), "platform": ev.get("label"), "program": ev.get("program"),
                       "step": ev.get("step"), "text": body, "ts": ev.get("ts"), "kit_version": version},
                      sort_keys=True).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if s.get("NOTIFY_WEBHOOK_SECRET"):
        sig = hmac.new(s["NOTIFY_WEBHOOK_SECRET"].encode("utf-8"), data, hashlib.sha256).hexdigest()
        headers["X-Loop-Signature"] = "sha256=" + sig
    post(s["NOTIFY_WEBHOOK_URL"], data, headers)


def send_email(s, ev, title, body, smtp=None, smtp_ssl=None):
    host = s["NOTIFY_SMTP_HOST"]
    port = int(s.get("NOTIFY_SMTP_PORT") or 587)
    smtp = smtp or smtplib.SMTP
    smtp_ssl = smtp_ssl or smtplib.SMTP_SSL
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = title, s["NOTIFY_SMTP_FROM"], s["NOTIFY_SMTP_TO"]
    msg.set_content(body)
    ctx = ssl.create_default_context()
    try:
        if port == 465:
            conn = smtp_ssl(host, port, timeout=HTTP_TIMEOUT, context=ctx)
        else:
            conn = smtp(host, port, timeout=HTTP_TIMEOUT)
        try:
            if port != 465:
                conn.ehlo()
                if conn.has_extn("starttls"):
                    conn.starttls(context=ctx)
                    conn.ehlo()
                elif host not in LOCAL_HOSTS:
                    raise NotifyError("refused: server offers no STARTTLS")
            if s.get("NOTIFY_SMTP_USER"):
                conn.login(s["NOTIFY_SMTP_USER"], s.get("NOTIFY_SMTP_PASSWORD", ""))
            conn.send_message(msg)
        finally:
            try:
                conn.quit()
            except Exception:
                pass
    except NotifyError:
        raise
    except smtplib.SMTPResponseException as e:
        raise NotifyError("SMTP %d" % e.smtp_code) from None
    except (OSError, smtplib.SMTPException, ValueError) as e:
        raise NotifyError(type(e).__name__) from None


def desktop_command(title, body, plat=None):
    """(argv, extra environment) of the desktop notification; the text is never inside a script."""
    plat = plat or common.platform()
    if plat == "windows":
        enc = base64.b64encode(WIN_TOAST.encode("utf-16-le")).decode("ascii")
        return (["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", enc],
                {"LOOPSTER_NOTIFY_TITLE": title, "LOOPSTER_NOTIFY_BODY": body})
    if plat == "darwin":
        return (["osascript", "-e", "on run argv", "-e",
                 "display notification (item 2 of argv) with title (item 1 of argv)", "-e", "end run",
                 title, body], {})
    return (["notify-send", title, body], {})


def send_desktop(s, ev, title, body, run=subprocess.run, plat=None):
    argv, extra = desktop_command(title, body, plat)
    env = dict(os.environ)
    env.update(extra)
    try:
        r = run(argv, env=env, capture_output=True, timeout=20, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise NotifyError("%s not found" % argv[0]) from None
    except (OSError, subprocess.SubprocessError) as e:
        raise NotifyError(type(e).__name__) from None
    if r.returncode != 0:
        raise NotifyError("%s exit %d" % (argv[0], r.returncode))


# ---------------------------------------------------------------------------------------------- notifier

class Notifier:
    """One platform's notification state (loopster/.state/notify/). Every outside effect is injectable for tests."""

    def __init__(self, loop_dir, settings=None, secrets=None, now=None, post=None, smtp=None, smtp_ssl=None,
                 run=None, plat=None, offset=None):
        self.loop = Path(loop_dir)
        self.dir = self.loop / ".state" / "notify"
        self.cfg = settings if settings is not None else globals()["settings"](self.loop)
        self.secrets = secrets if secrets is not None else read_secrets()
        self.clock = now or time.time
        self.post = post or http_post
        self.smtp, self.smtp_ssl = smtp, smtp_ssl
        self.run = run or subprocess.run
        self.plat = plat
        self._offset = offset

    # -- settings
    def on(self):
        return str(self.cfg.get("LOOPSTER_NOTIFY", "off")).lower() == "on"

    def label(self):
        return one_line(self.cfg.get("LOOPSTER_NOTIFY_LABEL") or self.loop.resolve().parent.name, 40)

    def offset(self, now):
        return self._offset if self._offset is not None else tz_offset(now)

    def events(self):
        return set(str(self.cfg.get("LOOPSTER_NOTIFY_EVENTS", "")).split())

    def channels(self):
        conf = configured(self.secrets)
        want = str(self.cfg.get("LOOPSTER_NOTIFY_CHANNELS", "")).split()
        return [c for c in CHANNELS if conf[c] == "configured" and (not want or c in want)]

    def rate(self):
        try:
            return max(1, min(60, int(self.cfg.get("LOOPSTER_NOTIFY_RATE", 6))))
        except (TypeError, ValueError):
            return 6

    # -- files
    def _path(self, name):
        return self.dir / name

    def _read_jsonl(self, name):
        out = []
        try:
            with open(self._path(name), encoding="utf-8") as f:
                for line in f:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        continue
        except OSError:
            pass
        return out

    def _write_jsonl(self, name, items):
        p = self._path(name)
        if not items:
            if p.exists():
                p.unlink()
            return
        tmp = p.with_name(p.name + ".tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.writelines(json.dumps(i, sort_keys=True) + "\n" for i in items)
        os.replace(tmp, p)

    def _append(self, name, obj):
        self.dir.mkdir(parents=True, exist_ok=True)
        with open(self._path(name), "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(obj, sort_keys=True) + "\n")

    def _state(self):
        try:
            data = json.loads(self._path("rate.json").read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for k in ("sent", "digest", "seen", "failing"):
                    data.setdefault(k, {})
                return data
        except (OSError, ValueError):
            pass
        return {"sent": {}, "digest": {}, "seen": {}, "failing": {}}

    def _save_state(self, st):
        p = self._path("rate.json")
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(st, sort_keys=True), encoding="utf-8")
        os.replace(tmp, p)

    def _log(self, text):
        self._append_text("notify.log", text)

    def _append_text(self, name, text, base=None):
        p = (base or self.dir) / name
        p.parent.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(self.clock()))
        with open(p, "a", encoding="utf-8", newline="\n") as f:
            f.write("[%s] %s\n" % (stamp, mask(one_line(text, 300), self.secrets)))

    # -- lock (non-blocking; a stale lock older than LOCK_STALE is taken over)
    def _lock(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        p = self._path("lock")
        for _ in range(2):
            try:
                fd = os.open(str(p), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                os.write(fd, ("%d %d\n" % (os.getpid(), int(time.time()))).encode())
                os.close(fd)
                return True
            except FileExistsError:
                try:
                    if time.time() - p.stat().st_mtime > LOCK_STALE:
                        p.unlink()
                        continue
                except OSError:
                    continue
                return False
        return False

    def _unlock(self):
        try:
            self._path("lock").unlink()
        except OSError:
            pass

    # -- public
    def emit(self, event, program="", step="", detail="", until=None):
        """Record EVENT in the outbox, then deliver what the rate allows. Returns the number of messages sent
        by this call (0 when another emitter holds the lock or notifications are off)."""
        if not self.on():
            return 0
        if event not in EVENTS:
            raise ValueError("unknown event %r" % event)
        now = self.clock()
        done, total, title = task_counts(self.loop, step)
        ev = {"event": event, "program": one_line(program, 80), "step": one_line(step, 20), "ts": int(now),
              "done": done, "total": total, "label": self.label()}
        if until:
            ev["until"] = int(until)
        if self.cfg.get("LOOPSTER_NOTIFY_DETAIL") == "full":
            ev["title"] = mask(title, self.secrets)
            ev["detail"] = mask(one_line(detail), self.secrets)
        self._append("outbox.jsonl", ev)
        return self.flush()

    def flush(self):
        """Deliver the outbox, retries and digests under the lock. Returns the number of messages sent."""
        if not self.on() or not self._lock():
            return 0
        sent, processed = 0, False
        try:
            while True:
                src = self._path("outbox.jsonl")
                if not src.exists():
                    break
                work = self._path("outbox.work")
                os.replace(src, work)
                items = []
                with open(work, encoding="utf-8") as f:
                    for line in f:
                        try:
                            items.append(json.loads(line))
                        except ValueError:
                            continue
                sent += self._process(items)
                processed = True
                work.unlink()
                if not src.exists():
                    break
            if not processed:
                sent += self._process([])
        finally:
            self._unlock()
        return sent

    def _process(self, items):
        now = self.clock()
        st = self._state()
        st["seen"] = {k: v for k, v in st["seen"].items() if now - v < DEDUP_SECS}
        wanted, chans = self.events(), self.channels()
        pending = self._read_jsonl("retry.jsonl")
        for it in items:
            if "channel" in it:          # a delivery written back for a retry by an older version
                pending.append(it)
                continue
            if it.get("event") not in wanted:
                continue
            key = "%s|%s" % (it.get("event"), it.get("step") or "")
            if key in st["seen"]:
                continue
            st["seen"][key] = it.get("ts", now)
            pending += [{"channel": c, "ev": it, "tries": 0} for c in chans]
        held = self._read_jsonl("held.jsonl")
        quiet = in_quiet(self.cfg.get("LOOPSTER_NOTIFY_QUIET", ""), now, self.offset(now))
        retry, sent = [], 0
        for d in pending:
            if d["channel"] not in chans:
                continue
            if quiet or not self._rate_ok(st, d["channel"], now):
                held.append({"channel": d["channel"], "ev": d["ev"]})
                continue
            title, body = format_message(d["ev"], d["ev"].get("label") or self.label(),
                                         self.cfg.get("LOOPSTER_NOTIFY_DETAIL", "ids"), self.offset(now))
            if self._deliver(st, d["channel"], d["ev"], title, body, now):
                sent += 1
            else:
                d["tries"] = d.get("tries", 0) + 1
                if d["tries"] >= MAX_TRIES:
                    self._log("%s: dropped %s %s after %d tries" % (d["channel"], d["ev"].get("event"),
                                                                     d["ev"].get("step") or "", d["tries"]))
                else:
                    retry.append(d)
        if not quiet:
            sent += self._digests(st, held, chans, now)
        held = [h for h in held if h["channel"] in chans]
        self.dir.mkdir(parents=True, exist_ok=True)
        self._write_jsonl("retry.jsonl", retry)
        self._write_jsonl("held.jsonl", held)
        self._save_state(st)
        return sent

    def _digests(self, st, held, chans, now):
        gap = duration_secs(self.cfg.get("LOOPSTER_NOTIFY_DIGEST", "1h"))
        sent = 0
        for c in chans:
            mine = [h for h in held if h["channel"] == c]
            if not mine or now - st["digest"].get(c, 0) < gap or not self._rate_ok(st, c, now):
                continue
            title, body = format_digest(mine, self.label(), self.offset(now))
            ev = dict(mine[-1]["ev"], event="digest")
            if self._deliver(st, c, ev, title, body, now):
                st["digest"][c] = now
                held[:] = [h for h in held if h["channel"] != c]
                sent += 1
        return sent

    def _rate_ok(self, st, ch, now):
        st["sent"][ch] = [t for t in st["sent"].get(ch, []) if now - t < 3600]
        return len(st["sent"][ch]) < self.rate()

    def _deliver(self, st, ch, ev, title, body, now):
        title, body = mask(title, self.secrets), mask(body, self.secrets)
        try:
            self.send(ch, ev, title, body)
        except NotifyError as e:
            reason = mask(str(e), self.secrets)
            self._log("%s: failed (%s)" % (ch, reason))
            if now - st["failing"].get(ch, 0) >= FAIL_LOG_GAP:
                st["failing"][ch] = now
                self._append_text("loopster.log", "notify: %s failing (%s)" % (ch, reason), base=self.loop)
            return False
        st["sent"].setdefault(ch, []).append(now)
        st["failing"].pop(ch, None)
        return True

    def send(self, ch, ev, title, body):
        s = self.secrets
        if ch == "ntfy":
            send_ntfy(s, ev, title, body, post=self.post)
        elif ch == "telegram":
            send_telegram(s, ev, title, body, post=self.post)
        elif ch == "webhook":
            send_webhook(s, ev, title, body, post=self.post, version=kit_version(self.loop))
        elif ch == "email":
            send_email(s, ev, title, body, smtp=self.smtp, smtp_ssl=self.smtp_ssl)
        elif ch == "desktop":
            send_desktop(s, ev, title, body, run=self.run, plat=self.plat)
        else:
            raise NotifyError("unknown channel")

    def test(self, channel):
        """Send one test message on CHANNEL now (no rate, no outbox). Raises NotifyError."""
        if channel not in CHANNELS:
            raise NotifyError("unknown channel")
        if configured(self.secrets)[channel] != "configured":
            raise NotifyError("not configured")
        ev = {"event": "test", "program": "", "step": "", "ts": int(self.clock()), "label": self.label()}
        try:
            self.send(channel, ev, "[%s] test" % self.label(), "[%s] test: notifications work" % self.label())
        except NotifyError as e:   # printed by the CLI and shown by the page's "Send test" (S024)
            raise NotifyError(mask(str(e), self.secrets)) from None


def kit_version(loop_dir):
    for p in (Path(loop_dir) / "KIT_VERSION", HERE.parent.parent / "VERSION"):
        try:
            return p.read_text(encoding="utf-8").strip()[:40]
        except OSError:
            continue
    return ""


def status(loop_dir=None, path=None):
    """{channels: {c: configured|not configured}, file: present|absent, mode_problem, on, events} — no values."""
    secrets = read_secrets(path)
    p = Path(path) if path else env_path()
    out = {"channels": configured(secrets), "file": "present" if p.exists() else "absent",
           "mode_problem": mode_problem(p)}
    if loop_dir:
        cfg = settings(loop_dir)
        out["on"] = str(cfg["LOOPSTER_NOTIFY"]).lower() == "on"
        out["events"] = cfg["LOOPSTER_NOTIFY_EVENTS"].split()
    return out


# ---------------------------------------------------------------------------------------------- setup

SETUP_FIELDS = {
    "ntfy": [("NOTIFY_NTFY_URL", "ntfy topic or URL", False), ("NOTIFY_NTFY_TOKEN", "access token (optional)", True)],
    "telegram": [("NOTIFY_TELEGRAM_TOKEN", "bot token", True), ("NOTIFY_TELEGRAM_CHAT", "chat id", False)],
    "email": [("NOTIFY_SMTP_HOST", "SMTP host", False), ("NOTIFY_SMTP_PORT", "port (587 STARTTLS, 465 TLS)", False),
              ("NOTIFY_SMTP_USER", "user", False), ("NOTIFY_SMTP_PASSWORD", "password", True),
              ("NOTIFY_SMTP_FROM", "from address", False), ("NOTIFY_SMTP_TO", "to address", False)],
    "desktop": [],
    "webhook": [("NOTIFY_WEBHOOK_URL", "webhook URL (https)", False),
                ("NOTIFY_WEBHOOK_SECRET", "HMAC secret (optional)", True)],
}


def setup(channel, ask=input, ask_secret=None, path=None, out=sys.stdout):
    """Ask for CHANNEL's values (secrets through getpass, never argv) and merge them into notify.env."""
    import getpass
    ask_secret = ask_secret or getpass.getpass
    if channel not in SETUP_FIELDS:
        raise ValueError("unknown channel %r (one of %s)" % (channel, ", ".join(CHANNELS)))
    values = {}
    if channel == "desktop":
        values["NOTIFY_DESKTOP"] = "1"
    for key, prompt, secret in SETUP_FIELDS[channel]:
        default = ""
        if key == "NOTIFY_NTFY_URL":
            default = "loopster-" + "".join(_random.choice("abcdefghijklmnopqrstuvwxyz0123456789") for _ in range(16))
            prompt += " [Enter = new random topic]"
        elif key == "NOTIFY_SMTP_PORT":
            default = "587"
        v = (ask_secret(prompt + ": ") if secret else ask(prompt + ": ")).strip()
        values[key] = v or default
    if channel == "ntfy" and "://" not in values["NOTIFY_NTFY_URL"]:
        print("ntfy topic: %s on %s (subscribe to it in the ntfy app)" % (values["NOTIFY_NTFY_URL"], NTFY_SERVER),
              file=out)
    p = write_secrets(values, path)
    print("saved %s channel in %s" % (channel, p), file=out)
    return p


# ---------------------------------------------------------------------------------------------- CLI

def _loop_dir(arg):
    if arg:
        return Path(arg)
    here = HERE.parent
    return here if (here / "TASKS.md").exists() or here.name == "loopster" else Path.cwd() / "loopster"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="notify.py", description="Loopster notifications (FEATURES § 7)")
    ap.add_argument("--loop", help="the platform's loop folder (default: the one this file is installed in)")
    sub = ap.add_subparsers(dest="cmd")
    e = sub.add_parser("emit")
    e.add_argument("--event", required=True, choices=EVENTS)
    e.add_argument("--program", default="")
    e.add_argument("--step", default="")
    e.add_argument("--detail", default="")
    e.add_argument("--until", type=int, default=None, help="end of a wait (epoch seconds)")
    sub.add_parser("flush")
    t = sub.add_parser("test")
    t.add_argument("--channel", required=True, choices=CHANNELS)
    s = sub.add_parser("status")
    s.add_argument("--json", action="store_true")
    su = sub.add_parser("setup")
    su.add_argument("channel", choices=CHANNELS)
    a = ap.parse_args(argv)
    common.utf8_stdio()
    if not a.cmd:
        ap.print_help()
        return common.USAGE
    loop = _loop_dir(a.loop)
    try:
        if a.cmd == "emit":
            Notifier(loop).emit(a.event, a.program, a.step, a.detail, a.until)
        elif a.cmd == "flush":
            Notifier(loop).flush()
        elif a.cmd == "test":
            Notifier(loop, settings=dict(settings(loop), LOOPSTER_NOTIFY="on")).test(a.channel)
            print("sent a test message on %s" % a.channel)
        elif a.cmd == "status":
            st = status(loop if (loop / "TASKS.md").exists() else None)
            common.emit(st, a.json, "\n".join("%s: %s" % kv for kv in st["channels"].items())
                        + ("\nwarning: " + st["mode_problem"] if st["mode_problem"] else ""))
        elif a.cmd == "setup":
            setup(a.channel)
    except NotifyError as err:
        print("notify: %s" % err, file=sys.stderr)
        return common.FAILED
    except (ValueError, OSError) as err:
        print("notify: %s" % one_line(err, 200), file=sys.stderr)
        return common.FAILED
    return common.OK


if __name__ == "__main__":
    sys.exit(main())
