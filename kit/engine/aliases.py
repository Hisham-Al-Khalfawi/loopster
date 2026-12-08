#!/usr/bin/env python3
"""Every old name (before Loopster) that still works until Loopster 5.0, in one place (RENAME.md § 5).

names: old-file — this table names the old names on purpose; 5.0 deletes this file, its twins and the lines marked
`names: old`.

Twins with the same entries, for code that cannot import Python: `kit/aliases.sh` (bash), `kit/win/aliases.ps1`
(PowerShell) and `kit/web/aliases.js` (STORAGE only); `kit/web/tests/test_aliases.py` checks that they match. Later rename steps add their entries here.

`notice(old, new)` prints, once per day per old name, on stderr:
    Loopster: "<old>" is now "<new>"; the old name works until Loopster 5.0.
The date of the last notice per old name is kept in `<kit home>/alias-notices.json`; when that file cannot be
written (a sandboxed worker, no kit home yet) the notice prints at most once per process.
"""
import datetime
import glob
import json
import os
import re
import sys
from pathlib import Path

# old command -> new command (the launchers in kit/bin/)
COMMANDS = {
    "loop-kit": "loopster",
    "loop-kit.ps1": "loopster.ps1",
    "loop-kit.cmd": "loopster.cmd",
}

# old folder name -> new folder name (the kit home under the Claude config folder; setup leaves a link)
PATHS = {
    "loop-kit": "loopster",
}

# old kit file -> new kit file (RENAME.md § 3; installed in the per-repository folder)
FILES = {
    "run_loop.sh": "runner.sh",
    "run_loop.ps1": "runner.ps1",
    "loop_guard.sh": "guard.sh",
    "loop_guard.ps1": "guard.ps1",
    "loop_metrics.py": "metrics.py",
    "loop_config.py": "config.py",
    "loop_os.py": "os_compat.py",
    "loop.log": "loopster.log",
}
# the web server (in the kit home's web/ folder; `web/loop_web.py` stays as an alias script until 5.0), its state files
# and its tmux session / HTTP `Server:` header (RENAME.md §§ 2, 3, 8)
WEB = {
    "web/loop_web.py": "web/server.py",
    "loop-web.pid": "loopster-web.pid",
    "loop-web.log": "loopster-web.log",
    "loop-web": "loopster-web",
}
# old per-repository folder -> new one (the migration leaves a `loop` link to `loopster` until 5.0)
FOLDERS = {"loop": "loopster"}
# Settings and environment variables (RENAME.md § 4): the rule LOOP_<NAME> -> LOOPSTER_<NAME>; SETTINGS lists the
# exceptions to the rule. `setting_new` / `setting_old` apply both.
SETTING_OLD_PREFIX, SETTING_NEW_PREFIX = "LOOP_", "LOOPSTER_"
SETTINGS = {"LOOP_KIT_HOME": "LOOPSTER_HOME"}
# Worker markers (printed by a worker, read by the runner, which accepts both spellings)
MARKERS = {"LOOP_ENV_FAULT": "LOOPSTER_ENV_FAULT", "LOOP_STUCK": "LOOPSTER_STUCK", "LOOP_BLOCKED": "LOOPSTER_BLOCKED"}
# skills (RENAME.md § 8): old name -> new name. The old names stay as redirect skills (`skills/loop-program/`,
# `skills/loop-status/`) until 5.0; setup installs `skills/<name>/` machine-wide as `loopster-<name>`.
SKILLS = {
    "loop-program": "loopster-program",
    "loop-status": "loopster-status",
    "loopster:loop-program": "loopster:program",
    "loopster:loop-status": "loopster:status",
}
# owner phrases the skills still answer until 5.0 (RENAME.md § 1)
PHRASES = {
    "loop web": "loopster web",
    "loop status": "loopster status",
    "watch the loop": "watch Loopster",
    "stop loop updates": "stop Loopster updates",
    "loop dashboard": "loopster dashboard",
    "loop controls": "loopster controls",
    "loop questions": "loopster questions",
    "/loop-status": "/loopster-status",
}
# the CLAUDE.md block markers setup replaces (old block -> new block, RENAME.md § 2)
BLOCK_MARKERS = {"<!-- loop-kit:begin -->": "<!-- loopster:begin -->", "<!-- loop-kit:end -->": "<!-- loopster:end -->"}
# browser storage keys (localStorage; the token in sessionStorage): a key ending in "." is a prefix. The web page
# moves them once on first load; twin: `kit/web/aliases.js` (RENAME.md § 8)
STORAGE = {
    "loopweb.": "loopster.",
    "loop.warnings.seen": "loopster.warnings.seen",
    "loopWebAlerts": "loopster.alerts",
    "loopWebAlertFired": "loopster.alertfired",
    "loopWebToken": "loopster.token",
}
# runner tmux sessions, commit scopes, crontab tags and Task Scheduler entries (RENAME.md § 8)
TAGS = {
    "loop-<name>-<hash>": "loopster-<name>-<hash>",
    "chore(loop)": "chore(loopster)",
    "# loop-kit <hash> <path>": "# loopster <hash> <path>",
    "# loop-kit scheduler": "# loopster scheduler",
    "\\loop-kit\\<runner name>": "\\loopster\\<runner name>",
    "\\loop-kit\\loop-sched": "\\loopster\\scheduler",
}
# git branch prefixes: parked steps and parallel worktrees (read both until 5.0)
BRANCHES = {
    "loop/parked/": "loopster/parked/",
    "loop/": "loopster/",
}
SLUG_PREFIXES = ("loopster-", "loop-")



def platform_folder(root, ps1=None):
    """The installed folder of a platform (RENAME.md § 5: a 4.x `loop/` is read until it migrates): "loopster" when
    `<root>/loopster/` holds runner.sh (runner.ps1 too when `ps1`, default on Windows), else "loop" when `<root>/loop/`
    holds run_loop.sh / runner.sh (or their .ps1 twins), else None. A migrated platform (`loopster/` plus the `loop`
    link) is "loopster"."""
    ps1 = (os.name == "nt") if ps1 is None else ps1
    exts = (".sh", ".ps1") if ps1 else (".sh",)
    for old, new in FOLDERS.items():
        if any(os.path.isfile(os.path.join(root, new, "runner" + e)) for e in exts):
            return new
        if any(os.path.isfile(os.path.join(root, old, n + e)) for n in ("run_loop", "runner") for e in exts):
            return old
    return None


def scan_roots(bases, ps1=None):
    """Platform roots one or two levels under each of BASES (the LOOPSTER_WEB_ROOTS scan), real paths, sorted: a
    `loopster/` platform and a 4.x `loop/` one (`platform_folder`); a migrated one (`loopster/` plus the link) once."""
    ps1 = (os.name == "nt") if ps1 is None else ps1
    found = set()
    for base in bases:
        for pat in ("*", os.path.join("*", "*")):
            for root in glob.glob(os.path.join(base, pat)):
                if os.path.isdir(root) and platform_folder(root, ps1=ps1):
                    found.add(os.path.realpath(root))
    return sorted(found)


def log_name(folder):
    """The runner log's file name in a platform folder: loopster.log in `loopster/`, loop.log in a 4.x `loop/`."""
    return FILES["loop.log"] if os.path.basename(os.path.normpath(folder)) == FOLDERS["loop"] else "loop.log"


def log_path(loop_dir):
    """The runner log of a platform folder (`<repo>/loopster` or a 4.x `<repo>/loop`)."""
    return os.path.join(loop_dir, log_name(loop_dir))


ENV_COPIED = {}   # new name -> old name, for each os.environ variable env_compat copied (`controls.py show`)
NOTICE = 'Loopster: "{old}" is now "{new}"; the old name works until Loopster 5.0.'
NOTICES_FILE = "alias-notices.json"
_printed = set()


def setting_new(old):
    """The new name of an old setting or environment variable; None when OLD is not an old name."""
    if old in SETTINGS:
        return SETTINGS[old]
    if old.startswith(SETTING_OLD_PREFIX) and len(old) > len(SETTING_OLD_PREFIX):
        return SETTING_NEW_PREFIX + old[len(SETTING_OLD_PREFIX):]
    return None


def setting_old(new):
    """The old name of a new setting (LOOPSTER_<NAME> -> LOOP_<NAME>); None when NEW has none."""
    for old, n in SETTINGS.items():
        if n == new:
            return old
    if new.startswith(SETTING_NEW_PREFIX) and len(new) > len(SETTING_NEW_PREFIX):
        return SETTING_OLD_PREFIX + new[len(SETTING_NEW_PREFIX):]
    return None


def map_keys(values, keys=None, warn=None):
    """Rename old keys in VALUES ({key: value}, e.g. a parsed config file) to the new names; a new key that is
    also present wins and its old twin is dropped without a notice. KEYS (optional) limits the result to known
    new names. Returns (new dict, {new: old} for the values that came from an old key). WARN(old, new) is called
    once for every old key that was used."""
    out, came = {}, {}
    for k, v in values.items():
        if setting_new(k) is None:
            out[k] = v
    for k, v in values.items():
        new = setting_new(k)
        if new is None or new in out or (keys is not None and new not in keys):
            continue
        out[new] = v
        came[new] = k
        if warn:
            warn(k, new)
    if keys is not None:
        out = {k: v for k, v in out.items() if k in keys}
    return out, came


def env_compat(environ=None, home=None, stream=None, quiet=False):
    """Copy every old LOOP_* environment variable to its new LOOPSTER_* name when the new one is not set (new
    wins; the old one is then ignored without a notice), with the once-per-day notice. Returns {new: old} copied."""
    environ = os.environ if environ is None else environ
    came = {}
    for k in sorted(environ):
        new = setting_new(k)
        if new is None or new in environ:
            continue
        environ[new] = environ[k]
        came[new] = k
        if environ is os.environ:
            ENV_COPIED[new] = k
        if not quiet:
            notice(k, new, home=home, stream=stream)
    return came


def claude_home():
    return Path(os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude"))


def kit_home():
    """LOOPSTER_HOME, else LOOP_KIT_HOME, else <claude home>/loopster; an old <claude home>/loop-kit is used only while
    setup has not moved it yet (no loopster folder)."""
    for key in ("LOOPSTER_HOME", "LOOP_KIT_HOME"):  # names: old
        if os.environ.get(key):
            return Path(os.path.expanduser(os.environ[key]))
    base = claude_home()
    new, old = base / PATHS["loop-kit"], base / "loop-kit"  # names: old
    if not new.exists() and old.is_dir():
        return old
    return new


def notice(old, new, home=None, stream=None, today=None):
    """Print the rename notice for `old` once per day (per process when the state file cannot be written).
    Returns True when it printed."""
    stream = stream or sys.stderr
    today = today or datetime.date.today().isoformat()
    path = Path(home or kit_home()) / NOTICES_FILE
    seen = {}
    try:
        seen = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(seen, dict):
            seen = {}
    except (OSError, ValueError):
        pass
    if seen.get(old) == today or old in _printed:
        return False
    _printed.add(old)
    print(NOTICE.format(old=old, new=new), file=stream)
    seen[old] = today
    try:
        if path.parent.is_dir():
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(json.dumps(seen, indent=1, sort_keys=True) + "\n", encoding="utf-8")
            os.replace(tmp, path)
    except OSError:
        pass
    return True


def claude_md_old_names(text):
    """Lines of a CLAUDE.md that name an old skill or phrase OUTSIDE the Loopster block (old or new markers): setup never
    edits them, it reports them. Returns [(line number, [old names], [new names], the line with the new names)]."""
    out, inside = [], False
    begins = set(BLOCK_MARKERS) | set(BLOCK_MARKERS.values())
    for n, line in enumerate(text.splitlines(), 1):
        t = line.strip()
        if t in begins:
            inside = t.endswith("begin -->")
            continue
        if inside:
            continue
        olds, fixed = [], line
        for old in sorted(list(SKILLS) + [p for p in PHRASES if p.startswith("/")], key=len, reverse=True):
            pat = re.compile(r"(?<![\w:/-])" + re.escape(old) + r"(?![\w-])")
            if pat.search(fixed):
                olds.append(old)
                new = SKILLS.get(old) or PHRASES[old]
                fixed = pat.sub(new, fixed)
        if olds:
            out.append((n, olds, [SKILLS.get(o) or PHRASES[o] for o in olds], fixed))
    return out


def claude_md_report(path, program="setup"):
    """Owner-queue lines for `claude_md_old_names` of one file (none when the file is missing or clean)."""
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return []
    day = datetime.date.today().isoformat()
    return ["- %s · %s line %d names the old %s · %s · owner: replace that line with: %s · meanwhile: the old names "
            "still work until Loopster 5.0" % (day, path, n, ", ".join('"%s"' % o for o in olds), program, fixed.strip())
            for n, olds, _new, fixed in claude_md_old_names(text)]


if __name__ == "__main__":       # `aliases.py notice <old> <new>...`: for launchers that cannot import this module
    if len(sys.argv) >= 3 and sys.argv[1] == "claude-md":   # `aliases.py claude-md <file>...`: setup's report
        for f in sys.argv[2:]:
            for ln in claude_md_report(f):
                print(ln)
        sys.exit(0)
    if len(sys.argv) >= 4 and sys.argv[1] == "notice" and len(sys.argv) % 2 == 0:
        for i in range(2, len(sys.argv), 2):
            notice(sys.argv[i], sys.argv[i + 1])
        sys.exit(0)
    print("usage: aliases.py notice <old> <new> [<old> <new>...]", file=sys.stderr)
    sys.exit(2)
