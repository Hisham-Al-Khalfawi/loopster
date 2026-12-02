#!/usr/bin/env python3
"""Claude Code status line that also records the plan's usage limits for loop/dashboard.py (kit 3.3).

Purpose: Claude Code hands its status-line command a JSON object on stdin. On Pro/Max plans it
carries `rate_limits.five_hour` and `rate_limits.seven_day` (`used_percentage`, `resets_at`),
the only documented source of plan usage. This script saves them to
<kit home>/plan-usage.json (or $LOOP_PLAN_USAGE) for the dashboard, and prints a short
line for the status bar: "5h 23% · week 41% (resets Tue 14:00)". Plans state limits as
percentages and reset times, never as tokens.

Settings (user scope, ~/.claude/settings.json):
  "statusLine": {"type": "command", "command": "python3 ~/.claude/loop-kit/statusline.py", "refreshInterval": 60}
Times are in the machine's display zone (LOOP_TZ, default the system zone). Never fails the status bar: on any
error it prints what it can.
"""
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import loop_config
except Exception:  # never fail the status bar
    loop_config = None
try:
    import loop_os  # Windows-safe replace (retries a target held open) and UTF-8 pipes
except Exception:
    loop_os = None


def _replace(src, dst):
    if loop_os is not None:
        loop_os.replace(src, dst)
    else:
        os.replace(src, dst)


def _out():
    if loop_config is not None:
        try:
            return loop_config.get("LOOP_PLAN_USAGE", warn=False)
        except Exception:
            pass
    return os.environ.get("LOOP_PLAN_USAGE") or os.path.join(
        os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude"), "loop-kit", "plan-usage.json")


def _offset(ts):
    if loop_config is not None:
        try:
            return loop_config.tz_offset(ts, warn=False)
        except Exception:
            pass
    return -time.timezone


OUT = _out()


def main():
    if loop_os is not None:
        loop_os.utf8_stdio()
    try:
        data = json.load(sys.stdin)
    except ValueError:
        data = {}
    limits = data.get("rate_limits") or {}
    windows = {k: limits[k] for k in ("five_hour", "seven_day") if isinstance(limits.get(k), dict)}
    if windows:
        record = dict(windows, updated=int(time.time()))
        try:
            d = os.path.dirname(OUT)
            os.makedirs(d, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=d, prefix=".plan-usage.")
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                json.dump(record, f)
            _replace(tmp, OUT)  # atomic: the dashboard never reads half a file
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
