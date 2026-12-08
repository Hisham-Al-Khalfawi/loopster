#!/usr/bin/env python3
"""Claude Code status line that also records the plan's usage limits for loopster/dashboard.py (kit 3.3).

Purpose: Claude Code hands its status-line command a JSON object on stdin. On Pro/Max plans it
carries `rate_limits.five_hour` and `rate_limits.seven_day` (`used_percentage`, `resets_at`), and behind a
spend-limit gateway `spend_limit`: the only documented source of plan usage. This script saves the two classic
windows at the top level and every window it receives under `rate_limits` (numbers and strings of at most
40 characters only), plus `updated`, to
<kit home>/plan-usage.json (or $LOOPSTER_PLAN_USAGE) for the dashboard (with an accounts.conf, also or only
<kit home>/plan-usage/<account>.json, FEATURES § 12.4), and prints a short
line for the status bar: "5h 23% · week 41% (resets Tue 14:00)". Plans state limits as
percentages and reset times, never as tokens.

Settings (user scope, ~/.claude/settings.json):
  "statusLine": {"type": "command", "command": "python3 ~/.claude/loopster/statusline.py", "refreshInterval": 60}
Times are in the machine's display zone (LOOPSTER_TZ, default the system zone). Never fails the status bar: on any
error it prints what it can.
"""
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import config
except Exception:  # never fail the status bar
    config = None
try:
    import os_compat  # Windows-safe replace (retries a target held open) and UTF-8 pipes
except Exception:
    os_compat = None


def _replace(src, dst):
    if os_compat is not None:
        os_compat.replace(src, dst)
    else:
        os.replace(src, dst)


def _out():
    if config is not None:
        try:
            return config.get("LOOPSTER_PLAN_USAGE", warn=False)
        except Exception:
            pass
    return os.environ.get("LOOPSTER_PLAN_USAGE") or os.path.join(
        os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude"), "loopster", "plan-usage.json")


def _offset(ts):
    if config is not None:
        try:
            return config.tz_offset(ts, warn=False)
        except Exception:
            pass
    return -time.timezone


OUT = _out()


def _kit_home():
    """LOOPSTER_HOME (or its old name), else this script's folder (the installed kit home): inside another account's session
    CLAUDE_CONFIG_DIR points elsewhere, so the kit home is not derived from it."""
    return os.path.expanduser(os.environ.get("LOOPSTER_HOME") or os.environ.get("LOOPSTER_HOME") or "") or os.path.dirname(os.path.abspath(__file__))


def _targets():
    """(write plan-usage.json, per-account label or None) per FEATURES § 12.4: no accounts.conf → 4.0
    behaviour; the default account → both; a listed account → only plan-usage/<label>.json; an unlisted
    directory → nothing."""
    conf = os.path.join(_kit_home(), "accounts.conf")
    if not os.path.isfile(conf):
        return True, None
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine"))
        import accounts
        label = accounts.label_for(os.environ.get("CLAUDE_CONFIG_DIR"), accounts.load(conf))
    except Exception:  # a refused or broken file: 4.0 behaviour, never fail the status bar
        return True, None
    if label is None:
        return False, None
    return label == "default", label


def _save(record, OUT):
    try:
        d = os.path.dirname(OUT)
        os.makedirs(d, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=d, prefix=".plan-usage.")
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(record, f)
        _replace(tmp, OUT)  # atomic: the dashboard never reads half a file
    except OSError:
        pass


def _clean(window):
    """One rate-limit window with only numbers and short strings (at most 40 characters); other values dropped."""
    out = {}
    for k, v in window.items():
        if not isinstance(k, str) or isinstance(v, bool):
            continue
        if isinstance(v, (int, float)) or (isinstance(v, str) and len(v) <= 40):
            out[k] = v
    return out


def main():
    if os_compat is not None:
        os_compat.utf8_stdio()
    try:
        data = json.load(sys.stdin)
    except ValueError:
        data = {}
    limits = data.get("rate_limits") or {}
    if not isinstance(limits, dict):
        limits = {}
    every = {k: _clean(w) for k, w in limits.items() if isinstance(k, str) and isinstance(w, dict)}
    every = {k: w for k, w in every.items() if w}
    windows = {k: every[k] for k in ("five_hour", "seven_day") if k in every}
    if every:
        # top-level five_hour/seven_day stay for older readers (usage guard, accounts view); rate_limits holds
        # every window received (OWNER-UX § 1: spend_limit and any unknown one too)
        record = dict(windows, rate_limits=every, updated=int(time.time()))
        legacy, label = _targets()
        if legacy:
            _save(record, OUT)
        if label:
            try:
                d = os.path.join(_kit_home(), "plan-usage")
                os.makedirs(d, mode=0o700, exist_ok=True)
                _save(dict(record, account=label), os.path.join(d, label + ".json"))
            except OSError:
                pass
    parts = []
    for key, label in (("five_hour", "5h"), ("seven_day", "week")):
        w = windows.get(key) or {}
        if w.get("used_percentage") is not None:
            txt = "%s %.0f%%" % (label, float(w["used_percentage"]))
            if key == "seven_day" and w.get("resets_at"):
                txt += time.strftime(" (resets %a %H:%M)", time.gmtime(w["resets_at"] + _offset(w["resets_at"])))
            parts.append(txt)
    model = ((data.get("model") or {}).get("display_name")) or ""
    line = " · ".join(([model] if model else []) + (parts or ["plan usage: n/a"]))
    print(line)


if __name__ == "__main__":
    main()
