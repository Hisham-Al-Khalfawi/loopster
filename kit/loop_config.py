#!/usr/bin/env python3
"""Machine config of the loop kit (kit 4.0, GENERALIZE § 2). Standard library only.

The file is <kit home>/config.env (LOOP_CONFIG=<path> points elsewhere; an empty LOOP_CONFIG or /dev/null
means no file). One KEY=value per line, '#' comment lines, blank lines ignored, optional quotes around the
whole value removed; no escapes, no expansion: the file is PARSED, never sourced or run. CRLF is accepted.
A line that does not parse, or an unknown key, gives one warning on stderr and is ignored.

Machine keys (display, web, paths), lowest first: built-in default < config.env < environment < flag.
Runner keys (the controls catalogue) get config.env as a layer just above the kit default (controls.py).

API: kit_home(), config_path(), load(path=None, warn=True), get(key, default=None, flag=None),
tz_spec(value=None), tz_offset(ts=None), tz_label(ts=None), display_tz(ts=None), web_roots().
The bash twin is `loop_kit_home` / `loop_config_get` in lib.sh (same grammar).
"""
import os
import re
import sys
import time
from pathlib import Path

KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
# GENERALIZE § 2.3. A value of None is computed at run time (see _builtin).
MACHINE_KEYS = {
    "LOOP_TZ": "local",
    "LOOP_WEB_PORT": "8765",
    "LOOP_SSH_HINT": None,
    "LOOP_WEB_ROOTS": "~/projects",
    "LOOP_PLAN_USAGE": None,
    "LOOP_POLICY": None,
    "LOOP_PRESETS": None,
    "LOOP_CLAUDE_BIN": "claude",
    "LOOP_E2E_NODE_PATH": "",
    "LOOP_PERF_ROOT": "",
}
MAX_OFFSET_MIN = 14 * 60

_cache = {}        # path -> (mtime_ns, size, values, warnings, warned)
_said = set()      # warnings already printed by this process


def clear_cache():
    _cache.clear()
    _said.clear()


def _warn(msg):
    if msg not in _said:
        _said.add(msg)
        print(f"loop config: {msg}", file=sys.stderr)


def kit_home():
    """LOOP_KIT_HOME, else ${CLAUDE_CONFIG_DIR:-$HOME/.claude}/loop-kit."""
    if os.environ.get("LOOP_KIT_HOME"):
        return Path(os.path.expanduser(os.environ["LOOP_KIT_HOME"]))
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return Path(os.path.expanduser(base)) / "loop-kit"


def config_path():
    """Path of the machine config file, or None when LOOP_CONFIG is set to an empty value."""
    if "LOOP_CONFIG" in os.environ:
        p = os.environ["LOOP_CONFIG"]
        return Path(os.path.expanduser(p)) if p else None
    return kit_home() / "config.env"


def _known_keys():
    keys = set(MACHINE_KEYS)
    try:
        import controls  # the runner keys; lazy, so controls.py may import this module
        keys.update(controls.CATALOGUE)
        keys.update(getattr(controls, "RETIRED", ()))    # read once by controls.migrate_warn_usage, no warning
    except Exception:
        return None     # no catalogue here: every well-formed key is accepted
    return keys


def parse(text):
    """(values, warnings) of a config text."""
    values, warnings, known = {}, [], None
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not sep or not KEY_RE.match(key):
            warnings.append(f"line {n} ignored (not KEY=value): {line[:80]}")
            continue
        if known is None:
            known = _known_keys() or False
        if known and key not in known:
            warnings.append(f"line {n} ignored: unknown key {key}")
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key] = value
    return values, warnings


def load(path=None, warn=True):
    """{key: raw value} of the config file (cached per mtime); {} when there is none."""
    p = Path(path) if path is not None else config_path()
    if p is None:
        return {}
    try:
        st = os.stat(p)
    except OSError:
        return {}
    hit = _cache.get(str(p))
    if not hit or hit[0] != st.st_mtime_ns or hit[1] != st.st_size:
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            return {}
        values, warnings = parse(text)
        hit = [st.st_mtime_ns, st.st_size, values, warnings, False]
        _cache[str(p)] = hit
    if warn and not hit[4]:
        hit[4] = True
        for w in hit[3]:
            _warn(f"{p}: {w}")
    return dict(hit[2])


def _builtin(key):
    d = MACHINE_KEYS.get(key)
    if d is not None:
        return d
    home = kit_home()
    if key == "LOOP_SSH_HINT":
        import getpass
        import socket
        try:
            user = getpass.getuser()
        except Exception:
            user = "user"
        return f"{user}@{socket.gethostname()}"
    if key == "LOOP_PLAN_USAGE":
        return str(home / "plan-usage.json")
    if key == "LOOP_POLICY":
        return str(home / "policy.json")
    if key == "LOOP_PRESETS":
        return str(home / "web" / "presets.json")
    return None


def _expand(v):
    if isinstance(v, str) and (v == "~" or v.startswith("~/") or v.startswith("~" + os.sep)):
        return _native(os.path.expanduser(v))
    return v


def _native(p):
    """'~/x' expands to '<home>/x'; on Windows give it native separators ('<home>\\x')."""
    return p.replace("/", os.sep) if os.sep != "/" else p


def raw_get(key, default=None, flag=None, warn=True):
    """Like get(), without '~' expansion."""
    if flag is not None:
        return flag
    if os.environ.get(key):
        return os.environ[key]
    values = load(warn=warn)
    if key in values:
        return values[key]
    return default if default is not None else _builtin(key)


def get(key, default=None, flag=None, warn=True):
    """Value of KEY: FLAG (when not None) > environment (non-empty) > config file > DEFAULT > built-in."""
    return _expand(raw_get(key, default, flag, warn))


_NUM_RE = re.compile(r"^[+-]?\d{1,2}(\.\d+)?$")
_HM_RE = re.compile(r"^([+-])(\d{1,2}):(\d{2})$")


def tz_spec(value=None, warn=True):
    """("local", None) | ("fixed", minutes east of UTC) | ("zone", IANA name). VALUE defaults to LOOP_TZ."""
    v = (raw_get("LOOP_TZ", warn=warn) if value is None else value).strip()
    if v in ("", "local"):
        return ("local", None)
    minutes = None
    if _NUM_RE.match(v):
        minutes = round(float(v) * 60)
    else:
        m = _HM_RE.match(v)
        if m and int(m.group(3)) < 60:
            minutes = (int(m.group(2)) * 60 + int(m.group(3))) * (-1 if m.group(1) == "-" else 1)
    if minutes is not None:
        if abs(minutes) <= MAX_OFFSET_MIN:
            return ("fixed", minutes)
    elif _zone(v) is not None:
        return ("zone", v)
    if warn:
        _warn(f"LOOP_TZ={v!r} is not local, a zone name or an offset; using the system zone")
    return ("local", None)


def _zone(name):
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:   # no zoneinfo module or data (e.g. Windows without tzdata), or a bad name
        return None


def tz_offset(ts=None, warn=True, value=None):
    """Seconds east of UTC of the display zone at TS (DST-aware for local and zone names).
    VALUE (e.g. a --tz flag) replaces LOOP_TZ when given."""
    ts = time.time() if ts is None else ts
    mode, arg = tz_spec(value, warn=warn)
    if mode == "fixed":
        return arg * 60
    if mode == "zone":
        import datetime as dt
        off = dt.datetime.fromtimestamp(ts, _zone(arg)).utcoffset()
        return int(off.total_seconds())
    return time.localtime(ts).tm_gmtoff


def label_of(offset_seconds):
    """'GMT+3', 'GMT+5:30', 'GMT−9:30' (minus sign U+2212), the text form of charts.js tzLabel."""
    m = int(offset_seconds) // 60 if offset_seconds >= 0 else -(-int(offset_seconds) // 60)
    a = abs(m)
    return "GMT" + ("−" if m < 0 else "+") + str(a // 60) + (f":{a % 60:02d}" if a % 60 else "")


def tz_label(ts=None, warn=True, value=None):
    return label_of(tz_offset(ts, warn, value))


def display_tz(ts=None, warn=True):
    """{mode: local|fixed|zone, offset_min, label} for the web page (GENERALIZE § 2.5)."""
    off = tz_offset(ts, warn)
    return {"mode": tz_spec(warn=False)[0], "offset_min": off // 60, "label": label_of(off)}


def web_roots():
    """Folders scanned for platforms: LOOP_WEB_ROOTS split on os.pathsep, '~' expanded, empties dropped."""
    raw = raw_get("LOOP_WEB_ROOTS") or ""
    return [_native(os.path.expanduser(p)) if p.startswith("~") else p for p in raw.split(os.pathsep) if p]


if __name__ == "__main__":
    # loop_config.py [KEY...]: print the effective value of each key (all machine keys when none given)
    for k in sys.argv[1:] or sorted(MACHINE_KEYS):
        print(f"{k}={get(k) or ''}")
