#!/usr/bin/env python3
"""Machine config of Loopster (kit 4.0, GENERALIZE § 2). Standard library only.

The file is <kit home>/config.env (LOOPSTER_CONFIG=<path> points elsewhere; an empty LOOPSTER_CONFIG or /dev/null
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


def _alias_env():
    """RENAME.md § 5: an old LOOP_* environment variable keeps working until 5.0 (copied to its LOOPSTER_* name
    when that is not set, with the once-per-day notice). engine/aliases.py sits beside this file's folder."""
    mod = sys.modules.get("aliases")
    if mod is None:
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine", "aliases.py")
        if not os.path.isfile(p):
            return
        import importlib.util
        spec = importlib.util.spec_from_file_location("aliases", p)
        mod = importlib.util.module_from_spec(spec)
        sys.modules["aliases"] = mod
        try:
            spec.loader.exec_module(mod)
        except Exception:  # noqa: BLE001  (a broken alias table never stops the kit)
            sys.modules.pop("aliases", None)
            return
    try:
        mod.env_compat()
    except Exception:  # noqa: BLE001
        pass


_alias_env()

KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
# GENERALIZE § 2.3. A value of None is computed at run time (see _builtin).
MACHINE_KEYS = {
    "LOOPSTER_TZ": "local",
    "LOOPSTER_WEB_PORT": "8765",
    "LOOPSTER_SSH_HINT": None,
    "LOOPSTER_WEB_ROOTS": "~/projects",
    "LOOPSTER_PLAN_USAGE": None,
    "LOOPSTER_POLICY": None,
    "LOOPSTER_PRESETS": None,
    "LOOPSTER_CLAUDE_BIN": "claude",
    "LOOPSTER_E2E_NODE_PATH": "",
    "LOOPSTER_PERF_ROOT": "",
    "LOOPSTER_STATUS_COLORS": "",   # OWNER-UX § 6l Terminal: done:#2da44e,run:#008080,retry:#e3b300,halt:#C13067
    "LOOPSTER_CLOCK": "24",         # OWNER-UX § 2: terminal times on a 24-hour (24) or 12-hour (12) clock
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
        print(f"Loopster config: {msg}", file=sys.stderr)


def kit_home():
    """LOOPSTER_HOME (or its old name), else ${CLAUDE_CONFIG_DIR:-$HOME/.claude}/loopster; the old folder
    <claude home>/loop-kit only while setup has not moved it (RENAME.md § 2; engine/aliases.py kit_home)."""  # names: old
    for key in ("LOOPSTER_HOME", "LOOP_KIT_HOME"):  # names: old
        if os.environ.get(key):
            return Path(os.path.expanduser(os.environ[key]))
    base = Path(os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")))
    if not (base / "loopster").exists() and (base / "loop-kit").is_dir():  # names: old
        return base / "loop-kit"  # names: old
    return base / "loopster"


def config_path():
    """Path of the machine config file, or None when LOOPSTER_CONFIG is set to an empty value."""
    if "LOOPSTER_CONFIG" in os.environ:
        p = os.environ["LOOPSTER_CONFIG"]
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


class Values(dict):
    """Parsed config values; `old` maps each key whose value came from an old LOOP_* key to that old key."""
    old = None


def _setting_new(key):
    """The new name of an old LOOP_* key (RENAME.md § 4), else None."""
    mod = sys.modules.get("aliases")
    return mod.setting_new(key) if mod is not None else None


def parse(text):
    """(values, warnings) of a config text. An old LOOP_* key is read as its LOOPSTER_* name (new wins when the
    text has both); `values.old` names the keys that came from an old key."""
    values, warnings, known, from_old = Values(), [], None, {}
    values.old = {}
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
        old_key, key = (key, _setting_new(key)) if _setting_new(key) else (None, key)
        if known and key not in known:
            warnings.append(f"line {n} ignored: unknown key {old_key or key}")
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if old_key:
            from_old[key] = (old_key, value)
        else:
            values[key] = value
    for key, (old_key, value) in from_old.items():
        if key not in values:        # the new key wins when both are set
            values[key] = value
            values.old[key] = old_key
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
        mod = sys.modules.get("aliases")
        for key, old_key in (hit[2].old or {}).items():
            if mod is not None:
                mod.notice(old_key, key)
    out = Values(hit[2])
    out.old = dict(hit[2].old or {})
    return out


def _builtin(key):
    d = MACHINE_KEYS.get(key)
    if d is not None:
        return d
    home = kit_home()
    if key == "LOOPSTER_SSH_HINT":
        import getpass
        import socket
        try:
            user = getpass.getuser()
        except Exception:
            user = "user"
        return f"{user}@{socket.gethostname()}"
    if key == "LOOPSTER_PLAN_USAGE":
        return str(home / "plan-usage.json")
    if key == "LOOPSTER_POLICY":
        return str(home / "policy.json")
    if key == "LOOPSTER_PRESETS":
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
    """("local", None) | ("fixed", minutes east of UTC) | ("zone", IANA name). VALUE defaults to LOOPSTER_TZ."""
    v = (raw_get("LOOPSTER_TZ", warn=warn) if value is None else value).strip()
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
        _warn(f"LOOPSTER_TZ={v!r} is not local, a zone name or an offset; using the system zone")
    return ("local", None)


def _zone(name):
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:   # no zoneinfo module or data (e.g. Windows without tzdata), or a bad name
        return None


def tz_offset(ts=None, warn=True, value=None):
    """Seconds east of UTC of the display zone at TS (DST-aware for local and zone names).
    VALUE (e.g. a --tz flag) replaces LOOPSTER_TZ when given."""
    ts = time.time() if ts is None else ts
    mode, arg = tz_spec(value, warn=warn)
    if mode == "fixed":
        return arg * 60
    if mode == "zone":
        import datetime as dt
        off = dt.datetime.fromtimestamp(ts, _zone(arg)).utcoffset()
        return int(off.total_seconds())
    return time.localtime(ts).tm_gmtoff


def clock_hours(value=None, warn=True):
    """12 or 24: the clock of shown times (VALUE, e.g. a --clock flag, else LOOPSTER_CLOCK; default 24)."""
    v = (raw_get("LOOPSTER_CLOCK", warn=warn) if value is None else str(value)).strip().lower().rstrip("h ")
    return 12 if v == "12" else 24


def fmt_when(ts, now=None, value=None, clock=None):
    """OWNER-UX § 2, the Python twin of the page's time format: TS (epoch s) in the display zone (VALUE, else
    LOOPSTER_TZ) on the CLOCK (12 or 24, else LOOPSTER_CLOCK): today '14:32', another day this year
    'Mon 14:32', another year '2026-11-30 14:32'; 12 h: '2:32 pm'. None or '' gives ''."""
    if ts is None or ts == "":
        return ""
    now = time.time() if now is None else now
    hours = clock if clock in (12, 24) else clock_hours(clock)
    t = time.gmtime(ts + tz_offset(ts, value=value))
    n = time.gmtime(now + tz_offset(now, value=value))
    if hours == 12:
        hm = "%d:%02d %s" % ((t.tm_hour % 12) or 12, t.tm_min, "am" if t.tm_hour < 12 else "pm")
    else:
        hm = "%02d:%02d" % (t.tm_hour, t.tm_min)
    if t[:3] == n[:3]:
        return hm
    if t.tm_year == n.tm_year:
        return time.strftime("%a ", t) + hm
    return time.strftime("%Y-%m-%d ", t) + hm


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
    """Folders scanned for platforms: LOOPSTER_WEB_ROOTS split on os.pathsep, '~' expanded, empties dropped."""
    raw = raw_get("LOOPSTER_WEB_ROOTS") or ""
    return [_native(os.path.expanduser(p)) if p.startswith("~") else p for p in raw.split(os.pathsep) if p]


if __name__ == "__main__":
    # config.py [KEY...]: print the effective value of each key (all machine keys when none given)
    for k in sys.argv[1:] or sorted(MACHINE_KEYS):
        print(f"{k}={get(k) or ''}")
