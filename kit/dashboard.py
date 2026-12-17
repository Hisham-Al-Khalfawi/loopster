#!/usr/bin/env python3
"""Live full-screen monitor of a repository's Loopster (kit 3.3; tokens panel 3.4; pending steps 3.5).

Purpose: one still screen, redrawn every second, that shows where Loopster is: the current
program and step with running clocks, expected times and completion, and, for a build of
several programs (same slug prefix, e.g. fp3-), the build's working time, wall time since it
began, time left and completion; then tokens, and the running program's pending steps with
their model, effort, expected time and expected tokens (as many as the terminal has room for).
It only reads; it never changes Loopster.

Run it in a terminal, outside Claude:
  python3 loopster/dashboard.py                      (inside a repository with the kit installed)
  python3 <kit home>/dashboard.py --repo <path to repo>
Options: --tz Z (zone of shown times: local, a zone name, +3, +05:30 or hours; default the
machine's LOOPSTER_TZ, else the system zone),
--prefix P (build prefix; default the one loopster/status.py reports), --data-every 5 (seconds
between reads), --once (print one frame and exit; --pending prints the pending-steps view),
--theme dark|light|auto (auto = today's colours; light for white backgrounds), --color, NO_COLOR=1.
Keys: p switches between the dashboard and the full pending-steps view (j/k or the arrows scroll a line, space/b or PgDn/PgUp a page, g to the top); ? shows the help (keys, version,
author); q or Ctrl-C quits.

Reads `python3 loopster/status.py --json` (kit 3.2 or newer) and `loopster/metrics.jsonl`.
"""
import argparse
import glob
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import textwrap
import threading
import time

sys.dont_write_bytecode = True  # importing the repository's metrics.py must not leave loopster/__pycache__ behind

# One colour per figure (256-colour palette), so each of the 11 figures is easy to find.
C = {
    "program": 67,       # 1 program name and number (steel blue)
    "prog_clock": 179,   # 2 program time counter (muted gold)
    "prog_exp": 139,     # 3 program expected time (mauve)
    "prog_pct": 71,      # 4 program completion (sage green)
    "step": 175,         # 5 step name and number (dusty pink)
    "step_clock": 173,   # 6 step time counter (clay orange)
    "step_exp": 73,      # 7 step expected time (muted teal)
    "work": 109,         # 8 build working time (grey cyan)
    "finish": 132,       # 9 build time to finish (plum)
    "since": 145,        # 10 build wall time since start (grey lavender)
    "build_pct": 107,    # 11 build completion (olive)
    "tok_total": 110,    # tokens spent in total (soft violet)
    "tok_week": 180,     # tokens this week (tan)
    "tok_left": 108,     # plan limits left (moss)
    "tok_exp": 146,      # expected tokens (lilac)
    "tok_eff": 174,      # efficiency (rose clay)
    "tok_rate": 66,      # burn rate (slate teal)
    "tok_mix": 103,      # token mix (grey olive)
    "pend_model": 144,   # pending steps: model (khaki grey)
    "pend_effort": 181,  # pending steps: effort (misty rose)
}
USE_COLOR = not os.environ.get("NO_COLOR")
STEP_PAINT = None  # termcolor.Painter for the step lines (OWNER-UX § 6l Terminal), set by main(); None = plain lines
HEAD, OK, BAD, WARN = 250, 71, 131, 137  # headings, runner running, runner stopped / errors, waits
# --theme (OWNER-UX § 5): dark and auto keep today's colours; light swaps every screen colour for a darker one
# that reads on a white background (headings dark grey instead of light grey).
DARK_C, DARK_BASE = dict(C), (HEAD, OK, BAD, WARN)
LIGHT_BASE = (236, 28, 124, 130)
LIGHT_C = {"program": 25, "prog_clock": 136, "prog_exp": 96, "prog_pct": 28, "step": 132, "step_clock": 130,
           "step_exp": 30, "work": 31, "finish": 90, "since": 60, "build_pct": 58, "tok_total": 61,
           "tok_week": 94, "tok_left": 64, "tok_exp": 97, "tok_eff": 131, "tok_rate": 23, "tok_mix": 58,
           "pend_model": 94, "pend_effort": 125}
THEME = "dark"


def set_theme(theme):
    """Colours of the whole screen for THEME: light, else dark (auto = today's colours)."""
    global HEAD, OK, BAD, WARN, THEME
    THEME = "light" if theme == "light" else "dark"
    HEAD, OK, BAD, WARN = LIGHT_BASE if THEME == "light" else DARK_BASE
    C.clear()
    C.update(LIGHT_C if THEME == "light" else DARK_C)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config  # noqa: E402  (installed beside this file)

TZ_SPEC = None  # display zone: --tz when given, else the machine's LOOPSTER_TZ (config)

# Terminal layer (WINDOWS.md § 5.7): key input, ANSI output and size. termios/tty/select are POSIX only
# and msvcrt Windows only, so they are imported where used. Tests override IS_WINDOWS, _msvcrt, _kernel32.
IS_WINDOWS = os.name == "nt"
# Windows console special keys arrive as "\x00" or "\xe0" plus a code; map them to the ANSI sequences POSIX sends.
WIN_KEYS = {"H": "\x1b[A", "P": "\x1b[B", "I": "\x1b[5~", "Q": "\x1b[6~"}
ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004



# FEATURES § 2.5: the runner-verification result per attempt (same marks as metrics.verify_marks).
VERIFY_MARKS = {"pass": "✓", "unchecked": "?", "fail": "✗", "error": "!"}


def work_secs(r):
    """status.py work_secs: a limit/env-fault record with no tokens is a failed launch during a wait, not work."""
    secs = r.get("secs") or 0
    if r.get("outcome") in ("limit", "limit_fable", "env_fault") and not r.get("tokens_total"):
        return 0
    return secs


def verify_marks(rows):
    out = []
    for r in rows:
        v = "fail" if r.get("outcome") == "verify_failed" else r.get("verify")
        if v in VERIFY_MARKS:
            out.append(VERIFY_MARKS[v])
    return "".join(out)

def _msvcrt():
    import msvcrt
    return msvcrt


def _kernel32():
    try:
        import ctypes
        return ctypes.windll.kernel32
    except (ImportError, AttributeError, OSError):
        return None


class PosixKeys:
    """cbreak mode on a tty fd; read() returns the bytes typed (one key or escape sequence) or None."""

    def __init__(self, fd):
        import termios
        import tty
        self.fd, self._termios = fd, termios
        self.old = termios.tcgetattr(fd)
        tty.setcbreak(fd)

    def read(self, timeout):
        import select
        ready, _, _ = select.select([self.fd], [], [], timeout)
        if not ready:
            return None
        return os.read(self.fd, 32).decode("utf-8", "replace")

    def restore(self):
        self._termios.tcsetattr(self.fd, self._termios.TCSADRAIN, self.old)


class WindowsKeys:
    """Console keys through msvcrt (no line buffering, no echo); polls kbhit until the timeout."""

    def __init__(self, msvcrt):
        self.m = msvcrt

    def read(self, timeout):
        end = time.time() + timeout
        while not self.m.kbhit():
            left = end - time.time()
            if left <= 0:
                return None
            time.sleep(min(0.02, left))
        ch = self.m.getwch()
        if ch == "\x03":  # getwch reads Ctrl+C as a key
            raise KeyboardInterrupt
        if ch in ("\x00", "\xe0"):
            return WIN_KEYS.get(self.m.getwch(), "")
        return ch

    def restore(self):
        pass


def open_keys(stdin):
    """Key reader for an interactive stdin, else None (piped input: the screen only redraws)."""
    try:
        if not stdin.isatty():
            return None
    except (AttributeError, ValueError):
        return None
    if IS_WINDOWS:
        return WindowsKeys(_msvcrt())
    return PosixKeys(stdin.fileno())


def enable_ansi():
    """True when the console takes ANSI escapes. Windows Terminal has them on; conhost needs
    ENABLE_VIRTUAL_TERMINAL_PROCESSING set on the output handle."""
    if not IS_WINDOWS:
        return True
    k = _kernel32()
    if k is None:
        return False
    import ctypes
    handle = k.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
    mode = ctypes.c_uint32()
    if not k.GetConsoleMode(handle, ctypes.byref(mode)):
        return False
    if mode.value & ENABLE_VIRTUAL_TERMINAL_PROCESSING:
        return True
    return bool(k.SetConsoleMode(handle, mode.value | ENABLE_VIRTUAL_TERMINAL_PROCESSING))


def term_size():
    """(columns, lines): COLUMNS/LINES, else the terminal, else 110 x 40."""
    return shutil.get_terminal_size((110, 40))


def paint(text, color, bold=False):
    """Wraps text in a 256-colour ANSI code unless colour is off."""
    if not USE_COLOR:
        return text
    return "\x1b[%s38;5;%dm%s\x1b[0m" % ("1;" if bold else "", color, text)


def dim(text):
    return "\x1b[2m%s\x1b[0m" % text if USE_COLOR else text


def termcolor():
    """engine/termcolor.py beside this file (kit 4.9), else None (plain step lines without marks)."""
    try:
        eng = os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine")
        if eng not in sys.path:
            sys.path.append(eng)
        import termcolor as tc  # noqa: E402
        return tc
    except ImportError:
        return None


def tree_mods():
    """(nesting, worktime, stepstate) from engine/ beside this file (kit 4.9), else None (flat lists)."""
    if termcolor() is None:   # puts engine/ on sys.path
        return None
    try:
        import nesting
        import worktime
        import stepstate
        return nesting, worktime, stepstate
    except ImportError:
        return None


def tree_view(st, now, keys=None):
    """OWNER-UX §§ 6h, 6i: {"par", "kids", "totals", "rollup", "live"} from status.py's `tree`, the running
    attempts counted up to NOW (this screen redraws every second, so parents tick); None when nothing nests.
    keys: {id: state key} of the steps the caller lists (for the parents' roll-up colour and mark)."""
    t, mods = (st or {}).get("tree"), tree_mods()
    if not t or not t.get("ids") or mods is None:
        return None
    nesting, worktime, stepstate = mods
    par = nesting.parents(t["ids"])
    kids = nesting.children(par)
    if not kids:
        return None
    keys = dict(keys or {})
    below = stepstate.tree_rollup(keys, par)
    run = t.get("running") or {}
    return {"par": par, "kids": kids, "totals": worktime.live_totals(t, now), "nesting": nesting,
            "rollup": {p: stepstate.rollup(([keys[p]] if p in keys else []) + [below[p]]) for p in below},
            "live": {p for p in kids for r in run if p in nesting.path(r, par)}}


def parent_text(tv, sid):
    """'  · work 0:16:00 (3 sub-steps, live)' on a parent's line, '' on any other."""
    if not tv or sid not in tv["kids"]:
        return ""
    n = len(tv["kids"][sid])
    return "  · work %s (%d sub-step%s%s)" % (clock(tv["totals"].get(sid, 0)), n, "" if n == 1 else "s",
                                             ", live" if sid in tv["live"] else "")


def step_line(text, key, now=None, badge=""):
    """A step line (OWNER-UX § 6l Terminal): TEXT and its state mark, the whole line in the state colour; running
    and retry lines alternate between full and dimmed colour each second (this screen redraws every second).
    BADGE (`pbadge`, already in TEXT) takes its provider colour, then the state colour resumes (FEATURES § 23.3)."""
    tc = termcolor()
    if tc is None:
        return text
    text += " " + tc.mark(key)
    if STEP_PAINT is None or not USE_COLOR:
        return text
    dim = tc.blink_dim(key, time.time() if now is None else now)
    line = STEP_PAINT.line(text, key, dim=dim)
    return STEP_PAINT.badge(line, badge, key, dim) if badge and hasattr(STEP_PAINT, "badge") else line


def pbadge(st, x):
    """' [openai +1]' after step X's id when the project shows provider badges (FEATURES § 23.5), else ''."""
    tc = termcolor()
    if tc is None or not hasattr(tc, "badge_text"):
        return ""
    return tc.badge_text(x, (st or {}).get("show_provider_badges"))


def running_key(c, st=None):
    """run / retry of a running step; halt while the runner is held on it (a wait)."""
    tc = termcolor()
    if (st or {}).get("wait"):
        return "halt"
    return tc.running_key((c or {}).get("attempt")) if tc is not None else "run"


def clock(secs):
    """Running counter: '1d 02:43:12' or '02:43:12'."""
    secs = max(0, int(secs))
    d, rem = divmod(secs, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    return ("%dd %02d:%02d:%02d" % (d, h, m, s)) if d else ("%02d:%02d:%02d" % (h, m, s))


def dhms(secs):
    """Long form with every unit: '1d 02h 43m 12s'."""
    secs = max(0, int(secs))
    d, rem = divmod(secs, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    return "%dd %02dh %02dm %02ds" % (d, h, m, s)


def span(secs):
    """Estimate: '44h 22m', or '31d 15h 31m' past two days."""
    secs = max(0, int(secs))
    d, rem = divmod(secs, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if d >= 2:
        return "%dd %02dh %02dm" % (d, h, m)
    if d * 24 + h == 0:
        return "%dm" % m
    return "%dh %02dm" % (d * 24 + h, m)


def bar(frac, width, color):
    frac = min(1.0, max(0.0, frac))
    full = int(round(frac * width))
    return paint("█" * full, color, bold=False) + dim("░" * (width - full))


def at(ts, seconds=False):
    """Timestamp in the display zone (the machine's LOOPSTER_TZ or --tz)."""
    fmt = "%Y-%m-%d %H:%M:%S " if seconds else "%Y-%m-%d %H:%M "
    off = config.tz_offset(ts, value=TZ_SPEC)
    return time.strftime(fmt, time.gmtime(ts + off)) + config.label_of(off)


def wait_text(st):
    """The runner line's wait: reason and until (display zone) from status.py's `controls.wait` (kit 3.7:
    hold, window, guard, budget, slot, usage, env), else the wait text as lib.sh current_wait words it."""
    w = st.get("wait")
    if not w:
        return None
    cw = (st.get("controls") or {}).get("wait") or {}
    reason = cw.get("reason") or w.rsplit(" until ", 1)[0]
    u = st.get("waiting_until")
    has_u = isinstance(u, (int, float)) and not isinstance(u, bool) and u > 0
    if cw.get("kind") == "gate":                     # OWNER-UX § 6.5: a stage gate's questions
        m = re.search(r"\bS[0-9][0-9a-z]*\b", reason or "")
        return "Waiting for your answers (stage gate %s)%s" % (m.group(0) if m else "?",
                                                              ", default at %s" % at(u) if has_u else "")
    if has_u:
        return "waiting until %s (%s)" % (at(u), reason)
    return "waiting: %s" % w


def sched_text(st):
    """The next scheduled control (kit 4.1, FEATURES § 12.6) from status.py's `controls.next_scheduled`, its time in
    the display zone; None while no rule is pending."""
    ns = (st.get("controls") or {}).get("next_scheduled")
    if not isinstance(ns, dict) or not ns.get("text"):
        return None
    text = ns["text"]
    if isinstance(ns.get("at"), int) and ns.get("args"):
        text = text.replace(ns["args"], at(ns["at"]).strip(), 1)
    return "next scheduled: " + text


def title_of(slug, prefix):
    """'fp3-t01-feature-cleanup' -> 'T01 · Feature cleanup'; other slugs -> words."""
    rest = slug[len(prefix):] if prefix and slug.startswith(prefix) else slug
    code, _, words = rest.partition("-")
    if code[:1] in "tm" and code[1:2].isdigit():
        return "%s · %s" % (code.upper(), words.replace("-", " ").capitalize())
    return slug.replace("-", " ").capitalize()


def tok(n):
    """Token count: 682k, 578.5M, 6.39B."""
    n = float(n or 0)
    if n >= 1e9:
        return "%.2fB" % (n / 1e9)
    if n >= 1e6:
        return "%.1fM" % (n / 1e6)
    if n >= 1e3:
        return "%.0fk" % (n / 1e3)
    return "%d" % n


PLAN_FILE = config.get("LOOPSTER_PLAN_USAGE")


def read_plan_usage():
    """Plan usage limits as last seen by Claude Code (written by the Loopster status-line hook), or None.

    Format: {"updated": <epoch>, "five_hour": {"used_percentage": n, "resets_at": <epoch>},
             "seven_day": {...}}. Plans state limits as percentages and reset times, not tokens.
    """
    try:
        with open(PLAN_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


USAGE_STALE_S = 30 * 60
USAGE_ROOM = 70   # columns the dashboard's usage rows may use after the label (render() passes the screen's room)
USAGE_HINT = ("Plan usage is not available: set Claude Code's status line to "
              "\"python3 ~/.claude/loopster/statusline.py\" (claude.ai Pro, Max or Ultra plans; "
              "figures appear after a session's first reply).")
USAGE_STALE_NOTE = ("No Claude Code session has refreshed the status line for over 30 minutes, "
                    "so these figures may be out of date.")
USAGE_LABELS = {"five_hour": ("Current session", None), "seven_day": ("Weekly limits", "All models"),
                "spend_limit": ("Spend limit", None)}
USAGE_PERIODS = {"daily": "today", "weekly": "this week", "monthly": "this month"}


def usage_view(rec, now=None):
    """The Usage rows (OWNER-UX § 1) from a plan-usage record, for the web card and the terminal views.

    Returns {"available", "updated", "age", "stale", "stale_note", "hint", "rows": [{"key", "label", "sub",
    "used_percentage", "resets_at", "expired", ...extra fields}]}. Rows: five_hour, seven_day, spend_limit,
    then any other window by name. A window whose reset has passed is `expired` and loses its percentage.
    Records written before 4.5 (no `rate_limits`) use their top-level five_hour/seven_day."""
    now = time.time() if now is None else now
    rec = rec if isinstance(rec, dict) else {}
    windows = rec.get("rate_limits")
    if not isinstance(windows, dict):
        windows = {k: rec[k] for k in ("five_hour", "seven_day") if isinstance(rec.get(k), dict)}
    order = [k for k in USAGE_LABELS if k in windows] + sorted(k for k in windows if k not in USAGE_LABELS)
    rows = []
    for key in order:
        w = windows[key]
        if not isinstance(w, dict):
            continue
        label, sub = USAGE_LABELS.get(key) or (str(key).replace("_", " ").capitalize(), None)
        resets = w.get("resets_at") if isinstance(w.get("resets_at"), (int, float)) else None
        expired = resets is not None and resets <= now
        pct = w.get("used_percentage") if isinstance(w.get("used_percentage"), (int, float)) else None
        if key == "spend_limit" and isinstance(w.get("used_usd"), (int, float)) \
                and isinstance(w.get("limit_usd"), (int, float)):
            sub = "$%.2f of $%.2f%s" % (w["used_usd"], w["limit_usd"],
                                         " " + USAGE_PERIODS[w.get("period")] if w.get("period") in USAGE_PERIODS
                                         else "")
        row = {k: v for k, v in w.items() if k not in ("used_percentage", "resets_at")}
        row.update(key=key, label=label, sub=sub, used_percentage=None if expired else pct, resets_at=resets,
                   expired=expired)
        rows.append(row)
    updated = rec.get("updated") if isinstance(rec.get("updated"), (int, float)) else None
    age = max(0, int(now - updated)) if updated is not None else None
    stale = bool(rows) and age is not None and age > USAGE_STALE_S
    return {"available": bool(rows), "updated": updated, "age": age, "stale": stale,
            "stale_note": USAGE_STALE_NOTE if stale else None, "hint": None if rows else USAGE_HINT, "rows": rows}


def ago_text(secs):
    """'2 hr 14 min', '3 min', 'less than a minute' (the usage block's words, OWNER-UX § 1)."""
    m = max(0, int(secs or 0)) // 60
    if m < 1:
        return "less than a minute"
    d, h, m = m // 1440, m % 1440 // 60, m % 60
    parts = (["%d day%s" % (d, "" if d == 1 else "s")] if d else []) + (["%d hr" % h] if h else []) \
        + (["%d min" % m] if m and not d else [])
    return " ".join(parts)


def usage_lines(view, now=None, when=None, width=20):
    """The usage block as text lines (OWNER-UX § 1, terminal form of the web card; status.py table and --steps,
    dashboard.py): heading, one row per window ('Current session · Resets in 2 hr 14 min · <bar> 37% used'),
    'Last updated 3 min ago', the stale note; not available: one line saying how to enable it, never zeros.
    VIEW: usage_view(); WHEN(epoch) formats a time (default config.fmt_when in the display zone)."""
    now = time.time() if now is None else now
    when = when or (lambda ts: config.fmt_when(ts, now, value=TZ_SPEC))
    view = view or {}
    if not view.get("available"):
        return [view.get("hint") or USAGE_HINT]
    out = ["Plan usage limits"]
    for r in view.get("rows") or []:
        name = r["label"] + (" · " + r["sub"] if r.get("sub") else "")
        res = r.get("resets_at")
        if r.get("expired"):
            out.append("  %s · Reset at %s; no newer figure yet" % (name, when(res)))
            continue
        if res is None:
            reset = ""
        elif r.get("key") == "five_hour":
            reset = " · Resets in " + ago_text(res - now)
        else:
            reset = " · Resets " + when(res)
        pct = r.get("used_percentage")
        if pct is None:
            out.append("  %s%s · no figure yet" % (name, reset))
            continue
        full = int(round(min(100.0, max(0.0, float(pct))) / 100.0 * width))
        out.append("  %s%s · %s %.0f%% used" % (name, reset, "█" * full + "░" * (width - full), float(pct)))
    if view.get("age") is not None:
        out.append("  Last updated %s ago" % ago_text(view["age"]))
    if view.get("stale_note"):
        out.append("  " + view["stale_note"])
    return out


RUNG_EFFORTS = ("low", "medium", "high", "xhigh", "max", "ultra", "minimal")  # engine/common.py LABEL_EFFORTS


def rung_text(rung, fallback=False):
    """A rung as shown (FEATURES § 6.7; twin of engine/common.py rung_label, kept here so the dashboard runs on any
    loop): 'opus-high' -> 'opus · high'; 'codex:gpt-6.2-sol-high' -> 'codex: gpt-6.2-sol · high'; a limit
    fallback attempt ends ' · fallback'."""
    rung = str(rung or "")
    agent, sep, rest = rung.partition(":")
    if not sep:
        text = rung.replace("-", " · ")
    else:
        model, dash, effort = rest.rpartition("-")
        text = "%s: %s" % (agent, "%s · %s" % (model, effort) if dash and model and effort in RUNG_EFFORTS else rest)
    return text + (" · fallback" if fallback else "")


def is_fallback(kv):
    """A running attempt (status.py `fallback`, or `.state/current` fallback=1) or metrics row (fallback: true)."""
    return kv.get("fallback") in (True, 1, "1", "true")


def running_lines(st, now, lab, room=80):
    """Parallel mode (FEATURES § 5.7): one line per running step after the first, each with its worker, rung
    and own clock against its expected time. [] when at most one step runs (the serial frame is unchanged)."""
    run = st.get("running") or []
    if len(run) < 2:
        return []
    out = [lab("   Running at once") + dim("%d steps, one per worker" % len(run))]
    for c in run:
        el = max(0, now - (c.get("started") or now))
        est = c.get("est_secs") or 0
        pb = pbadge(st, c)
        name = "%s%s · %s" % (c.get("id", "?"), pb, c.get("name") or c.get("title") or "")
        out.append(lab("   " + (c.get("worker") or "?")) + step_line(
            name[:max(10, room - 30)] + "  " + clock(el) + "  of ~%s · %s · attempt %s" % (
                span(est), rung_text(c.get("rung"), is_fallback(c)), c.get("attempt", "1")), running_key(c), now, pb))
    return out


FINISHED_ROWS = 3  # finished steps the STEP section lists, newest first


def finished_lines(st, now, lab, room=80):
    """OWNER-UX § 2: the last finished steps, each with its finish time in the display zone and clock (today
    14:32, other days Mon 14:32, other years the date; no time when the log has no `step done:` line)."""
    rows = (st.get("done_steps") or [])[-FINISHED_ROWS:][::-1]
    keys = {x.get("id"): "halt" if x.get("outcome") == "deferred" else "done" for x in rows}
    tc = termcolor()
    every = {x.get("id"): (tc.remaining_key(x) if tc is not None else "todo") for x in st.get("remaining_list") or []}
    every.update({x.get("id"): "halt" if x.get("outcome") == "deferred" else "done" for x in st.get("done_steps") or []})
    if (st.get("current") or {}).get("id"):
        every[st["current"]["id"]] = running_key(st["current"], st)
    tv = tree_view(st, now, every)
    by_id = {x.get("id"): x for x in rows}
    order = tv["nesting"].tree_order(list(by_id), tv["par"]) if tv else [(i, 0) for i in by_id]
    out = []
    for i, (sid, dep) in enumerate(order):   # OWNER-UX § 6h: a sub-step listed with its parent sits under it
        x = by_id[sid]
        when = config.fmt_when(x["finished"], now, value=TZ_SPEC) if x.get("finished") else ""
        pb = pbadge(st, x)
        text = "  " * dep + ("%s%s · %s" % (x.get("id", "?"), pb, x.get("name") or ""))[:max(10, room - 16 - 2 * dep)] + (
            "  " + when if when else "") + parent_text(tv, sid)
        out.append(lab("   Finished" if i == 0 else "") + step_line(
            text, (tv["rollup"].get(sid) if tv else None) or keys[sid], now, pb))
    return out


def token_lines(st, rows, all_rows, plan, now, lab, vrows=(), all_vrows=(), room=None):
    """The TOKENS section: spend, plan limits, expected need, efficiency, rate and mix. `vrows`/`all_vrows`:
    the verifier-session records (kind: verify, FEATURES § 2.5) beside `rows`/`all_rows` (attempts): counted in
    spend, cost, week, burn rate and the model mix, never in the expected need, efficiency or median step."""
    out = [paint("TOKENS  (Loopster sessions; input + output + cache writes + cache reads)", HEAD)]
    b = st.get("build") or {}
    cur = st.get("current") or {}
    live = sum((c.get("tokens_so_far") or 0) for c in (st.get("running") or [cur]))
    spend, all_spend = list(rows) + list(vrows), list(all_rows) + list(all_vrows)
    spent = sum((r.get("tokens_total") or 0) for r in spend) + live
    cost = sum(cost_of(r) for r in spend)
    out.append(lab("12 Spent in total") + paint(tok(spent), C["tok_total"])
               + dim("   cost $%.2f   %d sessions" % (cost, len(spend))))

    # Week window: the plan's weekly reset when known, else the last 7 days.
    week = (plan or {}).get("seven_day") or {}
    if week.get("resets_at"):
        w_start, w_label = week["resets_at"] - 7 * 86400, "plan week since " + at(week["resets_at"] - 7 * 86400)
    else:
        w_start, w_label = now - 7 * 86400, "last 7 days (plan week start unknown)"
    in_week = [r for r in all_spend if (r.get("ended") or 0) >= w_start]
    w_tok = sum((r.get("tokens_total") or 0) for r in in_week) + live
    w_cost = sum(cost_of(r) for r in in_week)
    out.append(lab("13 Spent this week") + paint(tok(w_tok), C["tok_week"]) + dim("   cost $%.2f   %s" % (w_cost, w_label)))

    # Plan usage limits (OWNER-UX § 1): the claude.ai-style block, percentages and reset times only.
    # Each row fits one screen row (ROOM columns after the label), so the frame never scrolls (S006).
    room = max(20, room or USAGE_ROOM)
    ulines = usage_lines(usage_view(plan, now), now, width=10)
    if len(ulines) == 1:   # not available: how to enable it (wrapped, the command kept whole), never zeros
        cmd = re.search(r'"[^"]*"', ulines[0])   # the status-line command stays on one row
        hint = ulines[0].replace(cmd.group(0), cmd.group(0).replace(" ", "\0")) if cmd else ulines[0]
        for i, u in enumerate(textwrap.wrap(hint, room, break_long_words=False, break_on_hyphens=False)):
            out.append(lab("14 Plan usage limits" if i == 0 else "") + dim(u.replace("\0", " ")))
    else:
        out.append(lab("14 Plan usage limits") + dim("as Claude Code last saw them"))
        for u in ulines[1:]:
            u = u.strip()
            if len(u) > room:   # the bar goes first, then the middle is cut: the percentage stays
                u = re.sub(" [█░]+ ", " ", u)
                pct = re.search(r" · [\d.]+% used$", u) if len(u) > room else None
                tail = pct.group(0) if pct else ""
                u = u if len(u) <= room else u[:room - 1 - len(tail)] + "…" + tail
            out.append(lab("") + (paint(u, C["tok_left"], bold=False) if "% used" in u else dim(u)))

    # Expected need for the whole build.
    last = {}
    for r in rows:
        if r.get("outcome") == "done":
            last[(r.get("program"), r.get("step"))] = r
    done_exp = sum((r.get("est_tokens") or 0) for r in last.values())
    exp_left = b.get("expected_tokens_left") or 0
    proj_left = b.get("projected_tokens_left")
    out.append(lab("16 Expected tokens (build)") + paint(tok(done_exp + exp_left), C["tok_exp"])
               + dim("   left: ") + paint(tok(exp_left), C["tok_exp"], bold=False)
               + (dim("   at measured ratio: ") + paint(tok(proj_left), C["tok_exp"], bold=False) if proj_left is not None else ""))

    # Efficiency: spent on finished steps over what their estimates expected.
    per_step = {}
    for r in rows:
        k = (r.get("program"), r.get("step"))
        per_step[k] = per_step.get(k, 0) + (r.get("tokens_total") or 0)
    done_spent = sum(per_step[k] for k in last)
    ratio = (done_spent / done_exp) if done_exp else 0
    if ratio:
        verdict = "%.0f%% %s expected" % (abs(ratio - 1) * 100, "over" if ratio > 1 else "under")
        out.append(lab("17 Efficiency (spent ÷ expected)") + paint("%.2f" % ratio, C["tok_eff"])
                   + dim("   %s on %d finished steps" % (verdict, len(last))))
    else:
        out.append(lab("17 Efficiency (spent ÷ expected)") + dim("– no finished steps yet"))

    # Rate and per-step figures.
    h1 = sum((r.get("tokens_total") or 0) for r in all_spend if (r.get("ended") or 0) >= now - 3600) + live
    d1 = [r for r in all_spend if (r.get("ended") or 0) >= now - 86400]
    d1_tok = sum((r.get("tokens_total") or 0) for r in d1)
    sizes = sorted(per_step[k] for k in last)
    med = sizes[len(sizes) // 2] if sizes else 0
    out.append(lab("18 Burn rate") + paint(tok(h1) + "/h", C["tok_rate"]) + dim("   last hour   ")
               + paint(tok(d1_tok / 24.0) + "/h", C["tok_rate"], bold=False) + dim("   24-hour average   ")
               + paint(tok(med), C["tok_rate"], bold=False) + dim(" median per step"))
    if w_tok and week.get("used_percentage"):
        est_cap = w_tok / (float(week["used_percentage"]) / 100.0)
        out.append(lab("   weekly limit, estimated") + paint("≈ " + tok(est_cap), C["tok_left"], bold=False)
                   + dim("   from Loopster spend ÷ % used (other Claude use counts too)"))

    # Mix: what the tokens are, and which models spent them.
    parts = {"cache_read": 0, "cache_write": 0, "input": 0, "output": 0}
    models = {}
    for r in rows:
        t = r.get("tokens") or {}
        for k in parts:
            parts[k] += t.get(k) or 0
        for name, m in (r.get("per_model") or {}).items():
            fam = next((f for f in ("fable", "opus", "sonnet", "haiku") if f in name), name)
            models[fam] = models.get(fam, 0) + (m.get("total") or 0)
    for r in vrows:  # a verifier record has no per-model split: its rung's model takes its tokens
        fam = str(r.get("rung") or "?").split("-", 1)[0]
        models[fam] = models.get(fam, 0) + (r.get("tokens_total") or 0)
    tot = sum(parts.values()) or 1
    mt = sum(models.values()) or 1
    out.append(lab("19 Token mix") + paint("cache reads %.0f%%" % (100.0 * parts["cache_read"] / tot), C["tok_mix"])
               + dim("   cache writes %.1f%%   input %.2f%%   output %.2f%%" % (
                   100.0 * parts["cache_write"] / tot, 100.0 * parts["input"] / tot, 100.0 * parts["output"] / tot)))
    out.append(lab("   by model") + paint("   ".join("%s %.0f%%" % (k, 100.0 * v / mt) for k, v in sorted(models.items(), key=lambda kv: -kv[1])), C["tok_mix"], bold=False))
    prov = providers_text(spend)
    if prov:
        out.append(lab("   Providers") + paint(prov, C["tok_mix"], bold=False))
    if cur:
        est = cur.get("est_tokens") or 0
        out.append(lab("20 Current step tokens") + paint(tok(live), C["tok_total"])
                   + (dim("   of %s expected (%.0f%%)" % (tok(est), 100.0 * live / est)) if est else ""))
    return out


# TASKS.md headings that are not step sections (same set as loopster/status.py).
HEADER_SECTIONS = {"context loading", "project rules", "step format", "owner decisions", "decisions",
                   "conventions", "adopted concepts"}
_LM = {}


_PRICES = []


def cost_of(r):
    """The cost of one metrics line by the kit's engine/prices.py (FEATURES § 20.2, the one cost definition; 0 when
    unknown), else the recorded cost_usd (an older kit)."""
    if not _PRICES:
        _PRICES.append(None)
        try:
            eng = os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine")
            if eng not in sys.path:
                sys.path.append(eng)
            import prices  # noqa: E402
            _PRICES[0] = prices
        except Exception:
            pass
    if _PRICES[0] is not None:
        try:
            return _PRICES[0].cost_of(r)["usd"] or 0.0
        except Exception:
            pass
    v = r.get("cost_usd")
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0


def providers_text(recs, most=3):
    """FEATURES § 19.4: 'claude 12.4M · $31.20 | openai 1.1M · $2.05 | local 0.8M · local', the providers by tokens
    (attempts.normalise, prices.cost_of), at most MOST of them, then '+<n>'. '' without engine/attempts.py."""
    cost_of({})  # loads engine/prices.py once and puts engine/ on sys.path
    try:
        import attempts  # noqa: E402
    except Exception:
        return ""
    groups = {}
    for r in recs:
        try:
            pid = attempts.normalise(r).get("provider") or "?"
        except Exception:
            pid = "?"
        g = groups.setdefault(pid, [0, None])
        g[0] += r.get("tokens_total") or 0
        c = None
        if _PRICES and _PRICES[0] is not None:
            try:
                c = _PRICES[0].cost_of(r)["usd"]
            except Exception:
                c = None
        if c is not None:
            g[1] = (g[1] or 0.0) + c
    order = sorted(groups.items(), key=lambda kv: (-kv[1][0], kv[0]))
    parts = []
    for pid, (t, c) in order[:most]:
        money = ("$%.2f" % c) if c is not None else ("local" if pid == "local" else "n/a")
        parts.append("%s %s · %s" % (pid, tok(t), money))
    if len(order) > most:
        parts.append("+%d" % (len(order) - most))
    return " | ".join(parts)


def repo_metrics_module(loop):
    """The repository's own loopster/metrics.py (imported once), or None."""
    if loop not in _LM:
        _LM[loop] = None
        path = os.path.join(loop, "metrics.py")
        try:
            spec = importlib.util.spec_from_file_location("loop_metrics_%d" % len(_LM), path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _LM[loop] = mod
        except Exception:
            pass
    return _LM[loop]


def pending_steps(repo, st):
    """The running program's pending steps after the current one, in run order.

    Each: id, rung, est_secs, est_tokens, name, section. status.py 3.5+ gives all of them in
    `remaining_list`; an older status.py lacks est_tokens and section, so those come from
    loopster/TASKS.md (step tag and ## heading) and the repository's own metrics estimate,
    the same figures status.py uses.
    """
    items = [dict(x) for x in (st.get("remaining_list") or [])]
    if all("est_tokens" in x and "section" in x for x in items):
        return items
    loop = os.path.join(repo, "loopster")
    tags, sections, section = {}, {}, ""
    try:
        with open(os.path.join(loop, "TASKS.md"), encoding="utf-8") as f:
            for line in f:
                h = re.match(r"^##\s+(.*)$", line)
                if h and h.group(1).strip().lower() not in HEADER_SECTIONS:
                    section = h.group(1).strip()
                    continue
                m = re.match(r"^- \[( |x|~)\] \*\*(S[0-9a-z]+)\*\*\s*(.*)$", line)
                if m:
                    tags[m.group(2)], sections[m.group(2)] = m.group(3), section
    except OSError:
        pass
    lm = repo_metrics_module(loop)
    cal = None
    for x in items:
        x.setdefault("section", sections.get(x.get("id"), ""))
        if "est_tokens" not in x:
            x["est_tokens"] = None
            if lm is not None:
                try:
                    cal = cal if cal is not None else lm.calibration(loop)
                    x["est_tokens"] = lm.estimate(loop, x.get("rung"), lm.parse_tag(tags.get(x.get("id"), "")), cal)[1]
                except Exception:
                    pass
    return items


def pending_lines(items, width, room, lab, skip=0, more="p: the full list", tree=None, now=None, current=None,
                  badges=False):
    """21: the pending steps, one row each (model, effort, expected time, expected tokens, name).

    room: rows the list may use, section headings and the "more" lines included (None = no limit).
    skip: steps scrolled past at the top (the pending view).
    badges: status.py's `show_provider_badges` (FEATURES § 23.5): a step with an attempt (a retry waiting) shows
    its provider badge at the start of its STEP column, so the columns stay aligned.
    tree: status.py's `tree` (kit 4.9): sub-steps sit under their parents, two spaces a level, and a parent's
    row ends with its work time (own + sub-steps, the running attempt counted up to NOW). current: the running
    step (its state key joins the parents' roll-up).
    """
    tc0 = termcolor()
    keys = {x.get("id"): (tc0.remaining_key(x) if tc0 is not None else "todo") for x in items}
    if current and current.get("id"):
        keys[current["id"]] = running_key(current)
    tv = tree_view({"tree": tree}, now if now is not None else time.time(), keys) if tree else None
    depth = {}
    if tv:
        by_id = {x.get("id"): x for x in items}
        order = tv["nesting"].tree_order(list(by_id), tv["par"])
        items = [by_id[i] for i, _ in order]
        depth = dict(order)
    out = ["", paint("PENDING STEPS  (running program, after the current step, in run order)", HEAD)]
    if not items:
        out.append(lab("21 Pending steps") + dim("none: the current step is the program's last"))
        return out
    t_secs = sum((x.get("est_secs") or 0) for x in items)
    known = [x.get("est_tokens") for x in items if x.get("est_tokens")]
    out.append(lab("21 Pending steps") + paint("%d steps" % len(items), C["step"])
               + dim("   expected ") + paint(span(t_secs), C["step_exp"])
               + dim("   tokens ") + paint(tok(sum(known)) if known else "–", C["tok_exp"])
               + dim("   estimates from the step tags"))
    name_w = max(10, width - 47)
    out.append(dim("  %-7s %-7s %-7s %9s %8s  %s" % ("ID", "MODEL", "EFFORT", "EXPECTED", "TOKENS", "STEP")))
    body, last_sec, shown = [], None, 0
    if skip:
        body.append(dim("  … %d earlier steps above (k or ↑ scrolls up, g to the top)" % skip))
    for i, x in enumerate(items):
        if i < skip:
            continue
        sec = x.get("section") or ""
        need = 1 + (1 if sec and sec != last_sec else 0) + (1 if i < len(items) - 1 else 0)
        if room is not None and len(body) + need > room:
            break
        if sec and sec != last_sec:
            body.append(dim(("  ── " + sec)[:width]))
            last_sec = sec
        model, _, effort = (x.get("rung") or "?").partition("-")
        t = x.get("est_tokens")
        tc = termcolor()
        key = tc.remaining_key(x) if tc is not None else "todo"
        key = (tv["rollup"].get(x.get("id")) if tv else None) or key
        dep = depth.get(x.get("id"), 0)
        extra = parent_text(tv, x.get("id"))
        pb = pbadge({"show_provider_badges": badges}, x)
        name_room = name_w - (len(key) + 3 if tc is not None else 0) - 2 * dep - len(extra) - len(pb)
        body.append("  " + step_line("  " * dep + "%-7s %-7s %-7s %9s %8s  " % (
            x.get("id", "?"), model, effort or "–", span(x.get("est_secs") or 0), tok(t) if t else "–")
            + (pb[1:] + " " if pb else "")
            + (short_labels(x) + " " if x.get("labels") else "")
            + (x.get("name") or "")[:max(10, name_room - len(short_labels(x)) - 1) if x.get("labels") else max(10, name_room)]
            + extra, key, None, pb))
        shown += 1
    rest = items[skip + shown:]
    if rest:
        r_tok = [x.get("est_tokens") for x in rest if x.get("est_tokens")]
        body.append(dim("  … and %d more   expected %s   tokens %s   (%s)" % (
            len(rest), span(sum((x.get("est_secs") or 0) for x in rest)), tok(sum(r_tok)) if r_tok else "–", more)))
    return out + body


def short_labels(x):
    """§ 14.7: the pending list's step labels, short (`[blocked, parked]`, `[held up]`, `[deferred]` …)."""
    labs = []
    for lab in x.get("labels") or []:
        lab = "held up" if lab.startswith("held up") else lab
        if lab not in labs:
            labs.append(lab)
    return "[%s]" % ", ".join(labs) if labs else ""


def problems_line(st, width):
    """§ 14.7: one line under the header while a red or amber problem exists, else None."""
    ps = [p for p in (st.get("problems") or []) if p.get("severity") in ("red", "amber")]
    if not ps:
        return None
    parts = []
    for p in ps:
        if p.get("step"):
            parts.append("%s %s" % (p["step"], (p.get("label") or p.get("kind") or "").lower())
                         + (" (%s)" % p["reason"] if p.get("reason") else ""))
        else:
            parts.append((p.get("label") or p.get("kind") or "").lower()
                         + (" until %s" % at(p["next_check"]) if p.get("next_check") else ""))
    head = "Problems: %d — " % len(ps)
    width = max(30, min(width, 160))
    text = head + parts[0]
    for i in range(1, len(parts)):
        cand = text + " · " + parts[i]
        tail = " +%d more" % (len(parts) - i - 1) if i < len(parts) - 1 else ""
        if len(cand) + len(tail) > width:
            text += " +%d more" % (len(parts) - i)
            break
        text = cand
    if len(text) > width:
        text = text[:width - 1] + "…"
    return paint(text, BAD if any(p.get("severity") == "red" for p in ps) else WARN)


def warnings_line(st, width):
    """§ 6k.2: one line under the problems line while the project, the account or the machine has a warning
    (`status.py --json` `warnings`, already ordered): amber when any is `warn`, muted when only `info`; else None."""
    ws = [w for w in (st.get("warnings") or []) if isinstance(w, dict)]
    if not ws:
        return None
    text = "Warnings: %d — %s" % (len(ws), ws[0].get("reason") or ws[0].get("label") or "")
    if len(ws) > 1:
        text += "; +%d more" % (len(ws) - 1)
    width = max(30, min(width, 160))
    if len(text) > width:
        text = text[:width - 1] + "…"
    return paint(text, WARN) if any(w.get("severity") == "warn" for w in ws) else dim(text)


class Data:
    """Latest snapshot of Loopster, refreshed by a background thread so the clock never stutters."""

    def __init__(self, repo, prefix):
        self.repo, self.prefix = repo, prefix  # None: the build prefix loopster/status.py reports
        self.name = os.path.basename(os.path.abspath(repo)).upper()
        self.build_prefix = prefix or ""
        self.status, self.metrics, self.error, self.read_at = None, [], None, 0.0
        self.all_metrics, self.plan, self.pending = [], None, []
        self.verify_metrics, self.all_verify_metrics = [], []
        self.problems_text = None   # `loopster problems` text while the loop has a problem (key e)
        self.lock = threading.Lock()

    def refresh(self):
        try:
            out = subprocess.run(
                [sys.executable, "-I", os.path.join(self.repo, "loopster", "status.py"), "--json"],
                cwd=self.repo, capture_output=True, text=True, timeout=60, check=True,
            ).stdout
            status = json.loads(out)
            prefix = self.prefix
            if prefix is None:
                prefix = (status.get("build") or {}).get("prefix") or status.get("program") or ""
            rows, all_rows, vrows, all_vrows, seen = [], [], [], [], set()
            loop = os.path.join(self.repo, "loopster")
            # A finished program's metrics move to loopster/archive/<dir>/metrics.jsonl: read both.
            files = [os.path.join(loop, "metrics.jsonl")] + sorted(glob.glob(os.path.join(loop, "archive", "*", "metrics.jsonl")))
            for path in files:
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
                        if not isinstance(r, dict) or (r.get("kind") and r.get("kind") != "verify"):
                            continue
                        # a kind: verify record is the verifier session, not an attempt (FEATURES § 2.5,
                        # § 11.2 rule 1): kept apart, counted only in token and cost totals and the model mix
                        kind = r.get("kind")
                        key = (kind, r.get("session_id"), r.get("step"), r.get("started"), r.get("ended") if kind else None)
                        if key in seen:
                            continue
                        seen.add(key)
                        (all_vrows if kind else all_rows).append(r)
                        if prefix and str(r.get("program", "")).startswith(prefix):
                            (vrows if kind else rows).append(r)
            pending = pending_steps(self.repo, status)
            ptext = None
            pscript = os.path.join(loop, "engine", "problems.py")
            if status.get("problems") and os.path.isfile(pscript):
                try:
                    ptext = subprocess.run([sys.executable, "-B", pscript, "--loop-dir", loop], cwd=self.repo,
                                           capture_output=True, text=True, timeout=30).stdout or None
                except (OSError, subprocess.SubprocessError):
                    ptext = None
            with self.lock:
                self.problems_text = ptext
                self.status, self.metrics, self.error, self.read_at = status, rows, None, time.time()
                self.pending = pending
                self.build_prefix = prefix
                self.all_metrics = all_rows
                self.verify_metrics, self.all_verify_metrics = vrows, all_vrows
                self.plan = read_plan_usage()
        except Exception as e:  # keep showing the last good snapshot
            with self.lock:
                self.error = "%s: %s" % (type(e).__name__, str(e)[:120])

    def snapshot(self):
        with self.lock:
            return self.status, self.metrics, self.error, self.read_at


def footer(lines, now, read_at, err, width, keys):
    lines.append(dim("─" * min(width, 100)))
    foot = "data read %ds ago · counters tick every second · %s · q or Ctrl-C quits" % (now - read_at, keys)
    if err:
        foot = paint("last read failed: " + err, BAD) + dim("  · showing older data")
    lines.append(dim(foot) if not err else foot)
    return lines


def loopster_version():
    """Version of the Loopster code running this file: VERSION or KIT_VERSION beside it (<kit home>, a
    platform's loopster/), else the source tree's VERSION one folder up. None when no file says."""
    here = os.path.dirname(os.path.abspath(__file__))
    for path in (os.path.join(here, "VERSION"), os.path.join(here, "KIT_VERSION"),
                 os.path.join(os.path.dirname(here), "VERSION")):
        try:
            with open(path, encoding="utf-8") as f:
                v = f.read(40).strip()
            if v:
                return v
        except OSError:
            continue
    return None


LOOPSTER_VERSION = loopster_version()
AUTHOR = "Hisham Al-Khalfawi"  # the author credit (OWNER-UX § 6c)
LOGO_LINE = "}=(o)={ LOOPSTER"  # compact one-line text logo (plain ASCII, never coloured by state)
LOGO = ("   /===\\     _    ___   ___  ___  ___ _____ ___ ___",
        "  / (o) \\   | |  / _ \\ / _ \\| _ \\/ __|_   _| __| _ \\",
        " |   |   |  | |_| (_) | (_) |  _/\\__ \\ | | | _||   /",
        "  \\  v  /   |____\\___/ \\___/|_|  |___/ |_| |___|_|_\\",
        "   \\===/")
# The `?` view (OWNER-UX § 6b): one help record per key, `what` (the one-line hint) and `effect`.
HELP_KEYS = (
    dict(keys="p", what="switch between the dashboard and the full list of pending steps",
         effect="the list shows every pending step with its model, effort, expected time and tokens; p again goes back"),
    dict(keys="e", what="show the problems (when there are any)",
         effect="the same list as `loopster problems`, with the command that clears each one; e again goes back"),
    dict(keys="j k  ↑ ↓", what="scroll a line (pending steps, problems)",
         effect="moves the list one line down (j, ↓) or up (k, ↑); the main screen does not scroll"),
    dict(keys="space b  PgDn PgUp", what="scroll a page",
         effect="moves the list one screen down (space, PgDn) or up (b, PgUp)"),
    dict(keys="g", what="back to the top", effect="the list starts again at its first line"),
    dict(keys="?", what="show or hide this help", effect="? again goes back to the screen you came from"),
    dict(keys="q  Ctrl-C", what="quit", effect="the screen closes and the terminal is as before; Loopster keeps running"))


def help_lines(width=None):
    """The `?` help view: the text logo, version and author credit, every key with its one-line hint, colours."""
    def fit(s):
        return s if width is None or len(s) <= width else s[:max(10, width) - 1] + "…"
    out = [paint(l, HEAD) for l in LOGO]
    out.append("")
    out.append(fit("Loopster" + (" v%s" % LOOPSTER_VERSION if LOOPSTER_VERSION else "") + " · by " + AUTHOR))
    out.append(dim(fit("Live monitor of a repository's Loopster. Keys:")))
    out.extend(fit("  %-20s %s" % (r["keys"], r["what"])) for r in HELP_KEYS)
    out.append("")
    out.append(dim(fit("Colours: --theme dark|light|auto (now %s), --color auto|always|never; NO_COLOR=1 turns them off."
                       % THEME)))
    return out


def render(data, now, width, height=None, view="main", skip=0):
    """One frame. height: terminal rows (the pending list fills what is left), None = list every step.

    view "pending": header, runner state and the whole pending list from step `skip` on.
    """
    st, rows, err, read_at = data.snapshot()
    lines = []
    hdr = "%s  ·  %s DASHBOARD" % (LOGO_LINE, data.name)
    ver = dim("  v%s" % LOOPSTER_VERSION) if LOOPSTER_VERSION else ""  # next to the title
    lines.append(paint(hdr, HEAD) + ver + "   " + dim(at(now, seconds=True)))
    if st is None:
        lines.append("")
        lines.append(err and paint("Cannot read Loopster: " + err, BAD) or dim("Reading Loopster…"))
        return lines
    pline = problems_line(st, width)
    if pline:
        lines.append(pline)
    if st.get("gates_line"):                         # OWNER-UX § 6.5: open stage gates
        g = st["gates_line"]
        lines.append(paint(g if len(g) <= width else g[:max(10, width) - 1] + "…", WARN))
    wline = warnings_line(st, width)
    if wline:
        lines.append(wline)

    b = st.get("build") or {}
    slug = st.get("program") or "?"
    cur = st.get("current")
    progs = b.get("programs") or []
    total_progs = b.get("programs_total") or len(progs) or 1
    done_progs = b.get("programs_done") or 0
    number = done_progs + (0 if st.get("archived") else 1)

    # Runner state line.
    if st.get("runner_active"):
        state = paint("runner running", OK)
    else:
        state = paint("runner stopped", BAD)
    extras = []
    if st.get("stop_flag"):   # a stopped runner has no step to stop after (2026-12-12)
        extras.append(paint("stop flag set: " + ("stops after this step" if st.get("runner_active")
                                                 else "loopster/start.sh clears it"), BAD))
    wt = wait_text(st)
    if wt:
        extras.append(paint(wt, WARN))
    if st.get("deferred_count"):
        extras.append(paint("%d deferred" % st["deferred_count"], WARN))
    stx = sched_text(st)
    if stx:
        extras.append(paint(stx, WARN))
    lines.append(state + ("   " + "   ".join(extras) if extras else ""))
    for text in st.get("capacity_lines") or []:      # 4.13 (CAPACITY.md § 7.3): how many steps fit now, heavy jobs
        lines.append(dim(text if len(text) <= width else text[:max(10, width) - 1] + "…"))
    lines.append(dim("─" * min(width, 100)))

    lab = lambda s: dim("  %-36s" % s)
    if view == "help":
        lines.extend(help_lines(width))
        return footer(lines, now, read_at, err, width, "? back")
    if view == "problems":
        text = (data.problems_text or "No problems.").rstrip("\n").split("\n")
        room = len(text) if height is None else max(4, height - 1 - len(lines) - 2 - 2)
        lines.append(paint("PROBLEMS  (loopster problems)", HEAD))
        if skip:
            lines.append(dim("  … %d lines above (k or ↑ scrolls up, g to the top)" % skip))
        lines.extend(text[skip:skip + room])
        if len(text) > skip + room:
            lines.append(dim("  … %d more lines (j, ↓ or space scrolls down)" % (len(text) - skip - room)))
        return footer(lines, now, read_at, err, width, "e back · j/k ↑/↓ space/b scroll")
    if view == "pending":
        cur = st.get("current") or {}
        lines.append(lab("   Program") + paint(title_of(st.get("program") or "?", data.build_prefix), C["program"])
                     + (dim("   running ") + paint(cur.get("id", "?"), C["step"]) if cur else ""))
        room = None if height is None else max(4, height - 1 - len(lines) - 4 - 2)
        lines.extend(pending_lines(data.pending, width, room, lab, skip, "j, ↓ or space scrolls down",
                                   tree=st.get("tree"), now=now, current=st.get("current"),
                                   badges=st.get("show_provider_badges")))
        return footer(lines, now, read_at, err, width, "p back · j/k ↑/↓ space/b scroll")
    room = max(20, width - 40)

    # Program (the user's "phase").
    prog_rows = [r for r in rows if r.get("program") == slug]
    prog_start = min([r["started"] for r in prog_rows if r.get("started")] + ([cur["started"]] if cur and cur.get("started") else []) or [now])
    rem_list = st.get("remaining_list") or []
    prog_expected = (st.get("done_expected_secs_all") or 0) + ((cur or {}).get("est_secs") or 0) + sum((r.get("est_secs") or 0) for r in rem_list)
    pace = st.get("pace") or 0
    sd, stot = st.get("steps_done") or 0, st.get("steps_total") or 1
    lines.append(paint("PROGRAM", HEAD))
    br = st.get("brief")   # § 15.5: `brief on|off|stale` on the program line; nothing without a brief
    br_text = ("   brief " + br["state"]) if isinstance(br, dict) and br.get("state") else ""
    ptitle = ("#%d of %d  " % (number, total_progs) + title_of(slug, data.build_prefix))[:max(room - len(br_text), 10)]
    lines.append(lab("1  Program") + paint(ptitle, C["program"])
                 + ((paint(br_text, WARN) if br["state"] == "stale" else dim(br_text)) if br_text else ""))
    live_work = sum(now - c["started"] for c in (st.get("running") or ([cur] if cur else [])) if c.get("started"))
    prog_work = sum(work_secs(r) for r in prog_rows) + live_work
    known = bool(prog_rows or (cur and cur.get("started")))  # no metrics yet: no start time to count from
    if not known:
        lines.append(lab("2  Program time (wall clock)") + dim("– (no step metrics yet)"))
    else:
        lines.append(lab("2  Program time (wall clock)") + paint(clock(now - prog_start), C["prog_clock"]) + dim("   started " + at(prog_start)))
    lines.append(lab("   of which working on steps") + paint(clock(prog_work), C["prog_clock"]) + dim("   the rest is stops and gaps between steps"))
    at_pace = (dim("   at current pace ≈ ") + paint(span(prog_expected / pace), C["prog_exp"], bold=False)) if pace else ""
    lines.append(lab("3  Program expected time") + paint(span(prog_expected), C["prog_exp"]) + at_pace)
    lines.append(lab("4  Program completion") + bar(sd / stot, 30, C["prog_pct"]) + " " + paint("%d / %d steps  %.1f%%" % (sd, stot, 100.0 * sd / stot), C["prog_pct"]))
    lines.append("")

    # Step.
    lines.append(paint("STEP", HEAD))
    if cur:
        cpb = pbadge(st, cur)
        name = "%s%s · %s" % (cur.get("id", "?"), cpb, cur.get("name") or cur.get("title") or "")
        rung = rung_text(cur.get("rung"), is_fallback(cur))
        earlier = sum(work_secs(r) for r in prog_rows if r.get("step") == cur.get("id"))
        step_secs = earlier + (now - (cur.get("started") or now))
        est = cur.get("est_secs") or 0
        lines.append(lab("5  Step") + step_line(name[:max(10, room - 8)], running_key(cur, st), now, cpb))
        marks = verify_marks(r for r in prog_rows if r.get("step") == cur.get("id"))
        skip_ahead = ""
        if "skip_ahead" in cur:   # § 14.7: an attempt picked past blocked steps
            skip_ahead = " · skip ahead" + (" (%s blocked)" % ", ".join(cur["skip_ahead"]) if cur["skip_ahead"] else "")
        lines.append(lab("") + dim("%s · attempt %s%s" % (rung, cur.get("attempt", "1"), skip_ahead)
                                   + ("   verify so far: " + marks if marks else "")))
        over = est and step_secs > est
        lines.append(lab("6  Step time") + paint(clock(step_secs), C["step_clock"]) + (dim("   over expected") if over else ""))
        lines.append(lab("7  Step expected time") + paint(span(est), C["step_exp"]) + "  " + bar(step_secs / est if est else 0, 20, C["step_exp"]))
        tv = tree_view(st, now)
        if tv and (tv["par"].get(cur.get("id")) or cur.get("id") in tv["kids"]):   # OWNER-UX §§ 6h, 6i: live parents
            for pid in [p for p in tv["nesting"].path(cur.get("id"), tv["par"]) if p in tv["kids"]][::-1]:
                lines.append(lab("   Parent" if pid != cur.get("id") else "   Sub-steps") + paint(pid, C["step"])
                             + dim(parent_text(tv, pid)))
        lines.extend(running_lines(st, now, lab, room))
    else:
        nxt = rem_list[0] if rem_list else None
        nxt_text = " — next %s · %s" % (nxt.get("id"), nxt.get("name", "")) if nxt else ""
        queued = b.get("programs_queued") or 0
        if st.get("runner_active"):
            step_text = "between steps" + nxt_text
        elif nxt:   # a stopped runner is not between steps (2026-12-12): say what runs when Loopster starts again
            step_text = "runner stopped" + nxt_text
        elif queued:
            step_text = "runner stopped — %d program%s queued" % (queued, "" if queued == 1 else "s")
        else:
            step_text = "nothing left to run"
        lines.append(lab("5  Step") + dim(step_text[:room]))
        last = prog_rows[-1] if prog_rows else None
        marks = verify_marks([last]) if last else ""
        if marks:
            lines.append(lab("") + dim("last attempt %s: verify %s" % (last.get("step", "?"), marks)))
        if last and (last.get("agent") not in (None, "", "claude") or is_fallback(last)):  # § 6.7: a non-Claude or fallback attempt (4.8: agent=claude written too)
            lines.append(lab("") + dim(("last attempt %s on %s · %s" % (
                last.get("step", "?"), rung_text(last.get("rung"), is_fallback(last)),
                last.get("outcome") or "?"))[:room]))
        lines.append(lab("6  Step time") + dim("–"))
        lines.append(lab("7  Step expected time") + (paint(span(nxt.get("est_secs") or 0), C["step_exp"]) if nxt else dim("–")))
    lines.extend(finished_lines(st, now, lab, room))
    lines.append("")

    # Whole build.
    build_start = min([r["started"] for r in rows if r.get("started")] or [prog_start])
    work = sum(work_secs(r) for r in rows) + live_work
    exp_left = b.get("expected_secs_left") or 0
    proj_left = b.get("projected_secs_left")
    proj_finish = b.get("projected_finish")
    lines.append(paint(("%s BUILD  (%d programs)" % (data.name, total_progs)) if total_progs > 1 else "TOTALS  (one program, no build)", HEAD))
    lines.append(lab("8  Working time (all programs)") + paint(clock(work), C["work"]) + dim("   time spent in step sessions"))
    lines.append(lab("9  Time to finish (expected)") + paint(span(exp_left), C["finish"]) + dim("   expected from step estimates"))
    if proj_left is not None:
        countdown = (proj_finish - now) if proj_finish else proj_left
        lines.append(lab("   at current pace") + paint(span(proj_left), C["finish"], bold=False)
                     + dim("   finish ≈ ") + paint(at(proj_finish) if proj_finish else "?", C["finish"], bold=False)
                     + dim("   in ") + paint(clock(countdown), C["finish"], bold=False))
    if rows or (cur and cur.get("started")):
        lines.append(lab("10 Time since the build began") + paint(dhms(now - build_start), C["since"]) + dim("   wall clock, began " + at(build_start)))
    else:
        lines.append(lab("10 Time since the build began") + dim("– (no step metrics yet)"))
    lines.append(lab("11 Build completion (programs)") + bar(done_progs / total_progs, 30, C["build_pct"]) + " "
                 + paint("%d / %d programs  %.1f%%" % (done_progs, total_progs, 100.0 * done_progs / total_progs), C["build_pct"]))
    bsd, bst = b.get("steps_done") or 0, b.get("steps_total") or 1
    lines.append(lab("") + dim("steps written so far: %d / %d  (%.1f%%); expand steps add more" % (bsd, bst, 100.0 * bsd / bst)))
    lines.append("")
    lines.extend(token_lines(st, rows, data.all_metrics, data.plan, now, lab,
                             data.verify_metrics, data.all_verify_metrics, room=room))
    # Pending steps fill the rows left; the frame stays one row short of the screen so it never scrolls.
    room = None if height is None else max(4, height - 1 - len(lines) - 4 - 2)
    lines.extend(pending_lines(data.pending, width, room, lab, tree=st.get("tree"), now=now, current=st.get("current"),
                               badges=st.get("show_provider_badges")))
    return footer(lines, now, read_at, err, width, "p lists every pending step"
                  + (" · e problems" if data.problems_text else "") + " · ? help")


def main():
    global TZ_SPEC
    here = os.path.dirname(os.path.abspath(__file__))
    if os.name == "nt" and not sys.stdout.isatty() and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # a pipe (--once): UTF-8, as os_compat.utf8_stdio
    ap = argparse.ArgumentParser(description="Loopster: live monitor of a repository's Loopster. Press ? in "
                                 "the live screen for the keys. By %s." % AUTHOR)
    ap.add_argument("--version", action="version",
                    version="Loopster %s · by %s" % (LOOPSTER_VERSION or "(version unknown)", AUTHOR))
    ap.add_argument("--repo", default=None, help="repository with loopster/ (default: this loopster/'s repository, else the current git repository)")
    ap.add_argument("--prefix", default=None, help="build prefix (default: the one loopster/status.py reports)")
    ap.add_argument("--data-every", type=float, default=5.0, help="seconds between reads of loopster/status.py")
    ap.add_argument("--once", action="store_true", help="print one frame and exit")
    ap.add_argument("--pending", action="store_true", help="start in (with --once: print) the pending-steps view")
    ap.add_argument("--color", "--colour", dest="color", choices=("auto", "always", "never"), default="auto",
                    help="colour: auto (only on a terminal; NO_COLOR turns it off, FORCE_COLOR on), always or never")
    ap.add_argument("--theme", choices=("auto", "dark", "light"), default="auto",
                    help="screen colours: dark or auto (today's colours), light (darker colours for white backgrounds)")
    ap.add_argument("--tz", default=None, help="zone of shown times: local, a zone name, +3, +05:30 or hours (default: the machine's LOOPSTER_TZ, else the system zone)")
    a = ap.parse_args()
    if a.repo is None:
        if os.path.basename(here) == "loopster" and os.path.isfile(os.path.join(here, "status.py")):
            a.repo = os.path.dirname(here)
        else:
            top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
            a.repo = top.stdout.strip() if top.returncode == 0 else os.getcwd()
    TZ_SPEC = a.tz
    global USE_COLOR, STEP_PAINT
    set_theme(a.theme)
    tc = termcolor()
    if tc is not None:
        STEP_PAINT = tc.painter(sys.stdout, a.color, a.theme)
        USE_COLOR = STEP_PAINT.on
    elif a.color != "auto":
        USE_COLOR = a.color == "always"
    if not os.path.isfile(os.path.join(a.repo, "loopster", "status.py")):
        sys.exit("No loopster/status.py under %s (use --repo)." % a.repo)

    data = Data(a.repo, a.prefix)
    data.refresh()
    if a.once:
        width = term_size().columns
        print("\n".join(render(data, time.time(), width, view="pending" if a.pending else "main")))
        return

    stop = threading.Event()

    def reader():
        while not stop.wait(a.data_every):
            data.refresh()

    threading.Thread(target=reader, daemon=True).start()

    out = sys.stdout
    enable_ansi()
    keys = open_keys(sys.stdin)

    def restore(*_):
        stop.set()
        if keys is not None:
            keys.restore()
        try:
            out.write("\x1b[?25h\x1b[?1049l")
            out.flush()
        except OSError:  # output closed (e.g. piped into head): silence the exit-time flush
            os.dup2(os.open(os.devnull, os.O_WRONLY), out.fileno())

    def on_signal(*_):
        restore()
        sys.exit(0)

    signal.signal(signal.SIGTERM, on_signal)  # Windows: never delivered, harmless
    out.write("\x1b[?1049h\x1b[?25l")  # alternate screen, hide cursor: a still screen
    view, skip = ("pending" if a.pending else "main"), 0
    try:
        while True:
            now = time.time()
            size = term_size()
            n = len(data.pending) if view != "problems" else len((data.problems_text or "").split("\n"))
            skip = min(skip, max(0, n - 1))
            frame = render(data, now, size.columns, size.lines, view, skip)
            out.write("\x1b[H" + "".join(line + "\x1b[K\n" for line in frame) + "\x1b[J")
            out.flush()
            wait = 1.0 - (time.time() % 1.0)  # tick on the second
            if keys is not None:
                key = keys.read(wait)
                if key is None:
                    continue
                if key.lower() == "q":
                    break
                if key == "?":
                    view, skip = ("main" if view == "help" else "help"), 0
                elif key.lower() == "p":
                    view, skip = ("main" if view == "pending" else "pending"), 0
                elif key.lower() == "e":
                    view, skip = ("main" if view == "problems" else "problems"), 0
                elif view in ("pending", "problems"):
                    page = max(1, size.lines - 12)
                    step = {"j": 1, "\x1b[B": 1, "k": -1, "\x1b[A": -1, " ": page, "\x1b[6~": page,
                            "b": -page, "\x1b[5~": -page}.get(key)
                    if step:
                        skip = max(0, min(max(0, n - 1), skip + step))
                    elif key == "g":
                        skip = 0
            else:
                time.sleep(wait)
    except (KeyboardInterrupt, BrokenPipeError):
        pass
    finally:
        restore()


if __name__ == "__main__":
    main()
