#!/usr/bin/env python3
"""Claude Code sign-in expiry warning (OWNER-UX § 6d.3, 4.7 S007).

An unattended machine stops working when its Claude Code sign-in runs out. `claude auth status` (never a model
call) says when it expires, as a date, "expires in N days/hours", or a JSON field such as `expiresAt`; when it
says nothing about expiry the status is `unknown` and nothing is warned. The short-lived access token in the
credentials file is renewed by Claude Code itself and is deliberately not read.

Warn `--warn-days` (3) days ahead: `loopster doctor` shows a warning row, and the runners run `daily` once a day:
owner-queue line, the `signin_expiring` notification event, the log line `sign-in expiring: …` and the red web
banner (problems kind `signin`, from `loopster/.state/signin.json`). The fix it recommends for unattended machines
is `claude setup-token` (a long-lived token).

CLI:
  signin.py check [--claude <bin>] [--now <epoch>] [--warn-days 3] [--json]
      one line `<status> …` (ok | expiring | expired | unknown); exit 1 when expiring or expired, else 0.
  signin.py daily --loop <loop dir> [--claude <bin>] [--now <epoch>] [--warn-days 3] [--program <slug>]
      at most once in 23 hours (state `loopster/.state/signin.json`); prints nothing, or for an expiry not warned
      before two lines: `expiring <YYYY-MM-DD HH:MM UTC> <days left>` and the owner-queue line to append.
      Always exit 0 (a failed check never stops the runner).
"""
import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import time

DAY = 86400
WARN_DAYS = 3
RECHECK = DAY - 3600          # "once a day", with an hour of slack for when the runner is between steps
FIX = "run `claude setup-token` (a long-lived sign-in for unattended machines), or `claude` then /login"
STATE = "signin.json"

_ISO_RE = re.compile(r"expir\w*[^0-9\n]{0,20}?(\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)?"
                     r"(?:Z|[+-]\d{2}:?\d{2}| UTC)?)", re.I)
_REL_RE = re.compile(r"expir\w*\s+in\s+(?:about\s+)?(\d+)\s*(day|hour|hr|minute|min)s?\b", re.I)
_EXPIRED_RE = re.compile(r"\b(?:has|have|is|was)\s+expired\b|\bexpired\b(?!\s+in)", re.I)
_UNIT = {"day": DAY, "hour": 3600, "hr": 3600, "minute": 60, "min": 60}


def _iso(s):
    s = s.strip().replace(" UTC", "Z").replace(" ", "T")
    if len(s) == 10:
        s += "T00:00:00Z"
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        d = dt.datetime.fromisoformat(s)
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return int(d.timestamp())


def _num_epoch(v):
    v = float(v)
    return int(v / 1000) if v > 1e11 else int(v)


def _json_expiry(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if re.search(r"expir", str(k), re.I):
                if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
                    return _num_epoch(v)
                if isinstance(v, str):
                    t = _num_epoch(v) if re.fullmatch(r"\d{9,14}", v) else _iso(v)
                    if t:
                        return t
            r = _json_expiry(v)
            if r:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = _json_expiry(v)
            if r:
                return r
    return None


def parse_expiry(text, now):
    """`claude auth status` output → expiry epoch, `now` when it says expired, None when it says nothing."""
    text = text or ""
    s = text.strip()
    if s.startswith("{"):
        try:
            t = _json_expiry(json.loads(s))
            if t:
                return t
        except ValueError:
            pass
    m = _ISO_RE.search(text)
    if m:
        t = _iso(m.group(1))
        if t:
            return t
    m = _REL_RE.search(text)
    if m:
        return int(now) + int(m.group(1)) * _UNIT[m.group(2).lower()]
    if _EXPIRED_RE.search(text):
        return int(now)
    return None


def assess(expires, now, warn_days=WARN_DAYS):
    """{status, expires, days_left, detail, fix}: expired, expiring (within warn_days), ok or unknown."""
    if not expires:
        return {"status": "unknown", "expires": None, "days_left": None,
                "detail": "Claude Code does not say when its sign-in expires", "fix": None}
    left = expires - int(now)
    days = max(0, left // DAY)
    when = stamp(expires)
    if left <= 0:
        return {"status": "expired", "expires": expires, "days_left": 0,
                "detail": f"Claude Code sign-in expired ({when})", "fix": FIX}
    if left <= warn_days * DAY:
        return {"status": "expiring", "expires": expires, "days_left": days,
                "detail": f"Claude Code sign-in expires {when} (in {_left(left)})", "fix": FIX}
    return {"status": "ok", "expires": expires, "days_left": days,
            "detail": f"Claude Code sign-in valid until {when}", "fix": None}


def _left(secs):
    if secs >= DAY:
        d = secs // DAY
        return f"{d} day{'s' if d != 1 else ''}"
    h = max(1, secs // 3600)
    return f"{h} hour{'s' if h != 1 else ''}"


def stamp(epoch):
    return dt.datetime.fromtimestamp(int(epoch), dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def auth_status(claude):
    """`claude auth status` output (stdout + stderr), '' when it cannot run. Never calls a model."""
    exe = shutil.which(claude) or (claude if os.path.isfile(claude) and (os.access(claude, os.X_OK)
                                                                         or claude.lower().endswith(".py")) else None)
    if not exe:
        return ""
    argv = [sys.executable, exe] if exe.lower().endswith(".py") else [exe]   # a stand-in, as the runners run it
    try:
        p = subprocess.run(argv + ["auth", "status"], capture_output=True, text=True, timeout=20,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return ""
    return (p.stdout or "") + "\n" + (p.stderr or "")


def check(claude="claude", now=None, warn_days=WARN_DAYS):
    now = int(time.time() if now is None else now)
    return assess(parse_expiry(auth_status(claude), now), now, warn_days)


def _state_path(loop_dir):
    return os.path.join(loop_dir, ".state", STATE)


def _load(loop_dir):
    try:
        with open(_state_path(loop_dir), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def state(loop_dir, now=None, warn_days=WARN_DAYS):
    """The last daily check, re-assessed at `now`: None unless the sign-in is expiring or expired (the web banner
    and the problems view read this; they never run `claude`)."""
    d = _load(loop_dir)
    exp = d.get("expires")
    if not isinstance(exp, (int, float)) or d.get("status") not in ("expiring", "expired"):
        return None
    r = assess(int(exp), int(time.time() if now is None else now), warn_days)
    if r["status"] not in ("expiring", "expired"):
        return None
    r["checked"] = d.get("checked")
    return r


def daily(loop_dir, claude="claude", now=None, warn_days=WARN_DAYS, program=""):
    """[] or [the `expiring …` line, the owner-queue line] (see the module doc)."""
    now = int(time.time() if now is None else now)
    old = _load(loop_dir)
    if isinstance(old.get("checked"), (int, float)) and 0 <= now - old["checked"] < RECHECK:
        return []
    r = check(claude, now, warn_days)
    new = {"checked": now, "status": r["status"], "expires": r["expires"], "warned": old.get("warned")}
    out = []
    # warned once until the sign-in is renewed (a check finds it far away again); a relative "expires in 2 days"
    # moves with the clock, so the expiry itself is not compared
    seen = old.get("status") in ("expiring", "expired") and bool(old.get("warned"))
    if r["status"] in ("expiring", "expired") and not seen:
        new["warned"] = r["expires"]
        today = dt.datetime.fromtimestamp(now, dt.timezone.utc).strftime("%Y-%m-%d")
        out = [f"{r['status']} {stamp(r['expires'])} {r['days_left']}",
               f"- {today} · {r['detail']} · {program or 'loopster'} sign-in · owner: {FIX} · "
               f"meanwhile: Loopster keeps running until the sign-in ends"]
    try:
        os.makedirs(os.path.dirname(_state_path(loop_dir)), exist_ok=True)
        tmp = _state_path(loop_dir) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(new, f)
        os.replace(tmp, _state_path(loop_dir))
    except OSError:
        return []          # no state: do not warn every iteration
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="signin.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("check", "daily"):
        p = sub.add_parser(name)
        p.add_argument("--claude", default=os.environ.get("LOOPSTER_CLAUDE_BIN") or "claude")
        p.add_argument("--now", type=int)
        p.add_argument("--warn-days", type=int, default=WARN_DAYS)
        if name == "check":
            p.add_argument("--json", action="store_true")
        else:
            p.add_argument("--loop", required=True)
            p.add_argument("--program", default="")
    a = ap.parse_args(argv)
    if a.cmd == "check":
        r = check(a.claude, a.now, a.warn_days)
        print(json.dumps(r) if a.json else f"{r['status']} {r['detail']}" + (f" — fix: {r['fix']}" if r["fix"] else ""))
        return 1 if r["status"] in ("expiring", "expired") else 0
    try:
        for line in daily(a.loop, a.claude, a.now, a.warn_days, a.program):
            print(line)
    except Exception:  # noqa: BLE001 — the runner's daily check must never fail the runner
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
