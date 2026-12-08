#!/usr/bin/env python3
"""Claude accounts (FEATURES § 12.1) and their plan usage (§ 12.4).

An account is one Claude Code configuration directory (`CLAUDE_CONFIG_DIR`). The user lists the extra ones in
`<kit home>/accounts.conf` (owner-only, parsed never sourced); the kit never searches for them or reads a login.

    [default]                      # written once by the first `accounts add`
    config_dir = ~/.claude
    [work]
    config_dir = ~/.claude-work    # this account's CLAUDE_CONFIG_DIR
    note       = Team plan         # optional, at most 80 characters

A bad entry is reported with its line number and skipped; the file is refused as a whole when other users can
write it (Windows: when its ACL grants anyone but the user and SYSTEM). The default account always exists:
the `[default]` entry, else `$CLAUDE_CONFIG_DIR`, else `~/.claude`.

API: read(path, env) -> {accounts, errors, exists}; load(); env_for(label); label_for(config_dir);
plan_usage(label). CLI (also `loopster accounts`):
  accounts.py list [--json]
  accounts.py add <label> [<config dir>] [--agent <a>] [--key-env <NAME>] [--note <text>]
  accounts.py remove <label>
  accounts.py test [<label>]
  accounts.py launch-env --agent <a> --choice "<LOOPSTER_ACCOUNTS>"   (runners, FEATURES § 20.3)

Every agent (§ 20.3): `agent =` (default claude) and `key_env =` (the NAME of the variable holding the account's
API key; the value is never read, stored or printed here). config_dir goes into the adapter's `config_env`.
"""
import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))  # kit folder: config, os_compat

LABEL_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}\Z")
KEYS = ("agent", "config_dir", "key_env", "note")
AGENT_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}\Z")
KEY_ENV_RE = re.compile(r"^[A-Z_][A-Z0-9_]{0,63}\Z")   # the NAME of a variable; its value is never read here
CLAUDE = "claude"
MAX_ACCOUNTS = 10            # besides default
NOTE_MAX = 80
DEFAULT = "default"
STALE = 6 * 3600             # a plan-usage record older than this is shown with its age
HOOK_PATH = "/api/hooks/event"
# the 3.7 controls FORBIDDEN characters; a backslash is a path separator on Windows
FORBIDDEN = re.compile(r'[\n\r\x00"`$]' if os.name == "nt" else r'[\n\r\x00"`$\\]')
HEADER = ("# Loopster accounts (FEATURES § 12.1): label -> CLAUDE_CONFIG_DIR. Parsed, never sourced.\n"
          "# Edit with `loopster accounts add|remove`, or by hand (keys: agent, config_dir, key_env, note).\n")


class AccountsError(Exception):
    pass


# --- paths ------------------------------------------------------------------------------------------------
def kit_home():
    import config  # noqa: E402
    return Path(config.kit_home())


def conf_path():
    return kit_home() / "accounts.conf"


def _home(env):
    env = os.environ if env is None else env
    return env.get("HOME") or env.get("USERPROFILE") or os.path.expanduser("~")


def expand(path, env=None):
    """~ and ~/… with the HOME of ENV (the reading process by default)."""
    path = str(path)
    if path == "~" or path.startswith("~/") or path.startswith("~\\"):
        return _home(env) + path[1:]
    return path


def tilde(path, env=None):
    """PATH written with ~ for the home folder."""
    home = _home(env).rstrip("/\\")
    p = str(path)
    if home and (p == home or p.startswith(home + os.sep) or p.startswith(home + "/")):
        return "~" + p[len(home):]
    return p


def default_dir(env=None):
    env = os.environ if env is None else env
    return os.path.normpath(expand(env.get("CLAUDE_CONFIG_DIR") or "~/.claude", env))


def _real(p):
    return os.path.normcase(os.path.realpath(p))


# --- parsing and validation ---------------------------------------------------------------------------------
def check_dir(value, env=None):
    """The expanded absolute directory, or AccountsError saying what is wrong."""
    if not value:
        raise AccountsError("config_dir is empty")
    if FORBIDDEN.search(value) or any(ord(c) < 32 for c in value):
        raise AccountsError("config_dir holds a character that is not allowed (quote, backquote, $, control)")
    p = expand(value, env)
    if not os.path.isabs(p):
        raise AccountsError("config_dir must be absolute or start with ~/")
    if ".." in re.split(r"[\\/]", p):
        raise AccountsError("config_dir may not contain ..")
    p = os.path.normpath(p)
    if not os.path.isdir(p):
        raise AccountsError("config_dir %s is not an existing directory" % p)
    if hasattr(os, "getuid") and os.stat(p).st_uid != os.getuid():
        raise AccountsError("config_dir %s is not owned by you" % p)
    return p


def _sections(text):
    """[(label, line, {key: (value, line)}, [errors])] in file order."""
    out, cur = [], None
    for n, raw in enumerate(text.splitlines(), 1):
        line = re.sub(r"(^|\s)#.*$", "", raw).strip()
        if not line:
            continue
        m = re.match(r"^\[(.*)\]\Z", line)
        if m:
            cur = (m.group(1).strip(), n, {}, [])
            out.append(cur)
            continue
        m = re.match(r"^([A-Za-z_]+)\s*=\s*(.*)\Z", line)
        if not m or cur is None:
            out.append((None, n, {}, ["accounts.conf line %d: expected [label] or key = value" % n]))
            continue
        key, value = m.group(1), m.group(2).strip()
        if key not in KEYS:
            cur[3].append("accounts.conf line %d: unknown key %r (keys: %s)" % (n, key, ", ".join(KEYS)))
        elif key in cur[2]:
            cur[3].append("accounts.conf line %d: %s appears twice in [%s]" % (n, key, cur[0]))
        else:
            cur[2][key] = (value, n)
    return out


def agent_facts(agent, agent_conf=None):
    """{config_env, key_vars, provider} of AGENT (FEATURES § 20.3) from its adapter; None for an agent that is
    neither built in nor in agents.conf. Reads agents.conf (names only), never a key or a login."""
    if agent == CLAUDE and not agent_conf:
        return {"config_env": "CLAUDE_CONFIG_DIR", "key_vars": ["ANTHROPIC_API_KEY"], "provider": "claude"}
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    import agents
    import attempts
    try:
        conf = agents.load_conf() if agent_conf is None else agent_conf
        ad = agents.get(agent, conf)
    except Exception:
        return None
    return {"config_env": ad.config_env, "key_vars": list(ad.key_vars),
            "provider": attempts.provider_of(agent, conf), "key_env": getattr(ad, "key_env", "") or "",
            "placeholder_key": getattr(ad, "placeholder_key", "") or ""}


def parse(text, env=None, agent_conf=None):
    """(accounts, errors) from accounts.conf TEXT. accounts: default first, then the file's order. Each account:
    label, agent, provider, config_dir (None when it has none), key_env (a NAME or ""), note, default."""
    errors, listed, default = [], [], None
    seen, facts = set(), {}
    for label, n, keys, errs in _sections(text):
        if label is None:
            errors += errs
            continue
        where = "accounts.conf line %d" % n
        if not LABEL_RE.match(label):
            errors.append("%s: bad label %r (a-z, 0-9, _ and -, at most 32, starting with a letter or digit)"
                          % (where, label))
            continue
        if label in seen:
            errors.append("%s: account %r appears twice" % (where, label))
            continue
        seen.add(label)
        if errs:
            errors += errs
            continue
        agent, aline = keys.get("agent", (CLAUDE, n))
        value, vline = keys.get("config_dir", ("", n))
        key_env, kline = keys.get("key_env", ("", n))
        note = keys.get("note", ("", n))[0]
        try:
            if not AGENT_RE.match(agent):
                vline = aline
                raise AccountsError("bad agent %r" % agent)
            if label == DEFAULT and agent != CLAUDE:
                vline = aline
                raise AccountsError("[default] is Claude's default account (agent = claude)")
            if agent not in facts:
                facts[agent] = agent_facts(agent, agent_conf)
            fa = facts[agent]
            if fa is None:
                vline = aline
                raise AccountsError("agent %r is not built in or defined in agents.conf" % agent)
            if key_env:
                if not KEY_ENV_RE.match(key_env):
                    vline = kline
                    raise AccountsError("key_env must be a variable NAME like DEEPSEEK_API_KEY_2 (A-Z, 0-9, _)")
                if not fa["key_vars"]:
                    vline = kline
                    raise AccountsError("agent %s takes no API key variable (no key_env)" % agent)
            if "config_dir" in keys:
                if not fa["config_env"]:
                    raise AccountsError("agent %s has no folder variable: use key_env only" % agent)
                cdir = check_dir(value, env)
            elif agent == CLAUDE:
                raise AccountsError("no config_dir = line")
            elif not key_env:
                raise AccountsError("an account of %s needs config_dir or key_env" % agent)
            else:
                cdir = None
            if len(note) > NOTE_MAX or any(ord(c) < 32 for c in note):
                vline = keys["note"][1]
                raise AccountsError("note: at most %d characters, no control characters" % NOTE_MAX)
        except AccountsError as e:
            errors.append("accounts.conf line %d: %s" % (vline, e))
            continue
        acc = {"label": label, "agent": agent, "provider": fa["provider"], "config_dir": cdir, "key_env": key_env,
               "note": note, "default": label == DEFAULT, "line": vline}
        if label == DEFAULT:
            default = acc
        else:
            listed.append(acc)
    if default is None:
        default = {"label": DEFAULT, "agent": CLAUDE, "provider": "claude", "config_dir": default_dir(env),
                   "key_env": "", "note": "", "default": True, "line": 0}
    accounts, dirs, per_agent = [default], {_real(default["config_dir"]): DEFAULT}, {}
    for acc in listed:
        where = "accounts.conf line %d" % acc["line"]
        r = _real(acc["config_dir"]) if acc["config_dir"] else None
        if r is not None and r in dirs:
            errors.append("%s: [%s] uses the same directory as [%s]" % (where, acc["label"], dirs[r]))
            continue
        if per_agent.get(acc["agent"], 0) >= MAX_ACCOUNTS:
            errors.append("%s: at most %d accounts of %s besides its default" % (where, MAX_ACCOUNTS, acc["agent"]))
            continue
        per_agent[acc["agent"]] = per_agent.get(acc["agent"], 0) + 1
        if r is not None:
            dirs[r] = acc["label"]
        accounts.append(acc)
    for acc in accounts:
        acc.pop("line", None)
    return accounts, errors


def acl_ok(path, user=None, run=subprocess.run):
    """Windows: True unless `icacls` shows a grant to someone other than USER and SYSTEM."""
    user = (user or os.environ.get("USERNAME") or "").lower()
    try:
        r = run(["icacls", str(path)], capture_output=True, text=True, errors="replace", timeout=20,
                stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return True                    # cannot check: the profile's own ACL still applies
    if r.returncode != 0:
        return True
    text = r.stdout.replace(str(path), "", 1)
    for raw in text.splitlines():
        m = re.match(r"^\s*(.+?):((?:\([^)]*\))+)\s*$", raw)
        if not m:
            continue
        who = m.group(1).strip()
        name = who.split("\\")[-1].lower()
        if who.upper() in ("NT AUTHORITY\\SYSTEM", "SYSTEM") or (user and name == user):
            continue
        return False
    return True


def read(path=None, env=None):
    """{accounts, errors, exists} of accounts.conf; AccountsError when the file is refused or unreadable."""
    path = Path(path) if path else conf_path()
    try:
        st = path.stat()
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        accs, errs = parse("", env)
        return {"accounts": accs, "errors": errs, "exists": False}
    except (OSError, UnicodeDecodeError) as e:
        raise AccountsError("cannot read %s: %s" % (path, e))
    if os.name == "nt":
        if not acl_ok(path):
            raise AccountsError("%s can be read or written by other users: run `loopster accounts add` to rewrite "
                                "it, or `icacls \"%s\" /inheritance:r /grant:r %%USERNAME%%:(R,W)`" % (path, path))
    elif st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise AccountsError("%s is writable by other users: chmod 600 it" % path)
    accs, errs = parse(text, env)
    return {"accounts": accs, "errors": errs, "exists": True}


def load(path=None, env=None):
    return read(path, env)["accounts"]


def find(label, accounts):
    for a in accounts:
        if a["label"] == label:
            return a
    raise AccountsError("no account %r (see loopster accounts list)" % label)


def env_for(label, accounts=None, env=None):
    """A copy of ENV with this account's CLAUDE_CONFIG_DIR; the default account: ENV unchanged."""
    env = dict(os.environ if env is None else env)
    acc = find(label, load(env=env) if accounts is None else accounts)
    if not acc["default"]:
        env["CLAUDE_CONFIG_DIR"] = acc["config_dir"]
    return env


def claude_accounts(accounts):
    """The Claude accounts of ACCOUNTS (sessions, hooks and plan usage stay Claude-only, § 12)."""
    return [a for a in accounts if a.get("agent", CLAUDE) == CLAUDE]


def parse_choice(value):
    """LOOPSTER_ACCOUNTS (`<agent>=<label> …`) -> {agent: label}; AccountsError on bad syntax or a repeated agent."""
    out = {}
    for item in (value or "").split():
        agent, sep, label = item.partition("=")
        if not sep or not AGENT_RE.match(agent) or not LABEL_RE.match(label):
            raise AccountsError("%r: <agent>=<label> expected, e.g. claude=work codex=codex-team" % item)
        if agent in out:
            raise AccountsError("agent %s named twice" % agent)
        out[agent] = label
    return out


def check_choice(value, accounts=None):
    """controls.py set: every label of LOOPSTER_ACCOUNTS exists and belongs to the agent it is named for."""
    accounts = load() if accounts is None else accounts
    for agent, label in parse_choice(value).items():
        acc = find(label, accounts)
        if acc.get("agent", CLAUDE) != agent:
            raise AccountsError("account %s belongs to agent %s, not %s" % (label, acc.get("agent", CLAUDE), agent))


def launch_env(agent, choice="", accounts=None, env=None, agent_conf=None):
    """What an attempt of AGENT needs from its account (FEATURES § 20.3): {account, env, env_from}.
    CHOICE is LOOPSTER_ACCOUNTS. No account named for AGENT: the agent's default, i.e. today's environment unchanged
    ({account: default, env: {}, env_from: {}}). env = {config variable: folder}; env_from = {the agent's key
    variable: the account's key_env NAME}: the runner copies the value in the child's environment, so a key
    never passes through this function, a file, argv or JSON. An agents.conf section with its own `key_env`
    (type qwen, § 20.5) gives that name for every account of it; an account's key_env wins. AccountsError (fail
    closed) when the label is not in accounts.conf, belongs to another agent, or is not set up, or when the
    section's key variable is not set."""
    label = parse_choice(choice).get(agent)
    if not label or label == DEFAULT:
        out = {"account": DEFAULT, "env": {}, "env_from": {}}
        if agent != CLAUDE or agent_conf:
            _section_key(agent, agent_conf, out, env)
        return out
    accounts = load(env=env) if accounts is None else accounts
    try:
        acc = find(label, accounts)
    except AccountsError:
        raise AccountsError("account %s not in accounts.conf" % label)
    if acc.get("agent", CLAUDE) != agent:
        raise AccountsError("account %s belongs to agent %s, not %s" % (label, acc.get("agent", CLAUDE), agent))
    fa = agent_facts(agent, agent_conf) or {"config_env": "", "key_vars": []}
    out = {"account": label, "env": {}, "env_from": {}}
    if not acc.get("key_env"):
        _section_key(agent, agent_conf, out, env, fa)
    if acc["config_dir"]:
        if not fa["config_env"]:
            raise AccountsError("agent %s has no folder variable for account %s" % (agent, label))
        out["env"][fa["config_env"]] = acc["config_dir"]
    if acc.get("key_env"):
        e = os.environ if env is None else env
        if not e.get(acc["key_env"]):          # only "is it set": the value is not kept or returned
            raise AccountsError("account %s: variable %s is not set" % (label, acc["key_env"]))
        for dst in fa["key_vars"]:
            out["env_from"][dst] = acc["key_env"]
    return out


def _section_key(agent, agent_conf, out, env=None, fa=None):
    """The agents.conf section's own key_env (§ 20.5) into OUT's env_from: names only; AccountsError when the
    variable is not set or empty (the value is only tested, never kept). A local server's section without one:
    its placeholder key (not a secret) into OUT's env, which both runners apply before env_from."""
    fa = fa if fa is not None else agent_facts(agent, agent_conf)
    name = (fa or {}).get("key_env") or ""
    if not name:
        if (fa or {}).get("placeholder_key"):
            for dst in fa["key_vars"]:
                out["env"][dst] = fa["placeholder_key"]
        return
    e = os.environ if env is None else env
    if not e.get(name):
        raise AccountsError("agent %s: variable %s is not set" % (agent, name))
    for dst in fa["key_vars"]:
        out["env_from"][dst] = name


def set_up(acc, env=None):
    """True when the account's folder exists or its key variable is set and non-empty (§ 20.3); nothing else."""
    e = os.environ if env is None else env
    if acc.get("config_dir") and os.path.isdir(acc["config_dir"]):
        return True
    return bool(acc.get("key_env") and e.get(acc["key_env"]))


def label_for(config_dir, accounts=None):
    """The label whose directory resolves to CONFIG_DIR; default when unset; None for an unlisted one."""
    accounts = load() if accounts is None else accounts
    if not config_dir:
        return DEFAULT
    r = _real(expand(config_dir))
    for a in accounts:
        if a.get("agent", CLAUDE) == CLAUDE and a["config_dir"] and _real(a["config_dir"]) == r:
            return a["label"]
    return None


# --- plan usage ---------------------------------------------------------------------------------------------
def usage_dir(kit=None):
    return Path(kit or kit_home()) / "plan-usage"


def plan_usage(label, kit=None, now=None):
    """The account's plan-usage record without windows whose reset has passed, plus `age` (s); None if none."""
    now = time.time() if now is None else now
    paths = [usage_dir(kit) / (label + ".json")]
    if label == DEFAULT:
        try:
            import config  # noqa: E402
            paths.append(Path(config.get("LOOPSTER_PLAN_USAGE", warn=False)))
        except Exception:
            pass
    for p in paths:
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(rec, dict):
            continue
        out = {}
        for k in ("five_hour", "seven_day"):
            w = rec.get(k)
            if isinstance(w, dict) and w.get("used_percentage") is not None:
                if isinstance(w.get("resets_at"), (int, float)) and w["resets_at"] <= now:
                    continue
                out[k] = {"used_percentage": w["used_percentage"], "resets_at": w.get("resets_at")}
        if not out:
            return None
        upd = rec.get("updated") if isinstance(rec.get("updated"), (int, float)) else None
        out["updated"] = upd
        out["age"] = int(now - upd) if upd else None
        return out
    return None


# --- writing ------------------------------------------------------------------------------------------------
def restrict_acl(path, run=subprocess.run):
    user = os.environ.get("USERNAME") or ""
    try:
        run(["icacls", str(path), "/inheritance:r", "/grant:r", "%s:(R,W)" % user], capture_output=True,
            text=True, errors="replace", timeout=20, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        pass


def write_conf(path, text):
    """Atomic owner-only write (0600; Windows: ACL owner only)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".accounts.")
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        try:
            import os_compat  # noqa: E402
            os_compat.replace(tmp, str(path))
        except ImportError:
            os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    if os.name == "nt":
        restrict_acl(path)


def _remove_section(text, label):
    out, skip = [], False
    for raw in text.splitlines(keepends=True):
        m = re.match(r"^\s*\[(.*)\]\s*(#.*)?$", raw)
        if m:
            skip = m.group(1).strip() == label
        if not skip:
            out.append(raw)
    return "".join(out)


def statusline_entry(kit):
    cmd = "python3 %s" % tilde(str(Path(kit) / "statusline.py")).replace("\\", "/")
    return json.dumps({"statusLine": {"type": "command", "command": cmd, "refreshInterval": 60}})


def settings_facts(config_dir):
    """(status line set, hooks set) read from <config dir>/settings.json; never written."""
    try:
        s = json.loads((Path(config_dir) / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False, False
    if not isinstance(s, dict):
        return False, False
    sl = s.get("statusLine")
    has_sl = isinstance(sl, dict) and "statusline.py" in str(sl.get("command") or "")
    has_hooks = HOOK_PATH in json.dumps(s.get("hooks") or {})
    return has_sl, has_hooks


# --- CLI ----------------------------------------------------------------------------------------------------
def _when(ts):
    try:
        import config  # noqa: E402
        off = config.tz_offset(ts, warn=False)
    except Exception:
        off = -time.timezone
    return time.strftime("%a %H:%M", time.gmtime(ts + off))


def _age(s):
    if s is None:
        return "age unknown"
    if s < 3600:
        return "%dm ago" % (s // 60)
    if s < 86400:
        return "%dh ago" % (s // 3600)
    return "%dd ago" % (s // 86400)


def usage_text(pu):
    if not pu:
        return "plan usage: not available"
    parts = []
    for k, name in (("five_hour", "5h"), ("seven_day", "week")):
        w = pu.get(k)
        if w:
            t = "%s %.0f%%" % (name, float(w["used_percentage"]))
            if w.get("resets_at"):
                t += " (resets %s)" % _when(w["resets_at"])
            parts.append(t)
    age = pu.get("age")
    return "plan usage: %s · %s%s" % (" · ".join(parts), _age(age), " (old)" if age and age > STALE else "")


def row_of(a, kit, env=None):
    """One account as the list, `--json` and `/api/accounts` show it: names only, never a key or a login.
    plan_usage is Claude-only (§ 12.4, § 20.3): None for other agents (shown as "n/a")."""
    claude = a.get("agent", CLAUDE) == CLAUDE
    return {"label": a["label"], "agent": a.get("agent", CLAUDE), "provider": a.get("provider", "claude"),
            "provider_name": _provider_title(a.get("provider", "claude")),
            "config_dir": tilde(a["config_dir"]) if a["config_dir"] else None, "key_env": a.get("key_env", ""),
            "note": a["note"], "default": a["default"], "set_up": set_up(a, env),
            "plan_usage": plan_usage(a["label"], kit) if claude else None, "plan_usage_supported": claude}


def _rows(kit):
    r = read()
    return [row_of(a, kit) for a in r["accounts"]], r["errors"]


def cmd_list(args):
    kit = kit_home()
    rows, errors = _rows(kit)
    if args.json:
        print(json.dumps({"accounts": rows, "errors": errors}, indent=1))
        return 0
    order = []
    for row in rows:
        if row["provider"] not in order:
            order.append(row["provider"])
    for prov in order:
        print("%s:" % _provider_title(prov))
        for row in (r for r in rows if r["provider"] == prov):
            where = " · ".join(x for x in (row["config_dir"] or "", "key in $" + row["key_env"] if row["key_env"]
                                           else "") if x)
            head = "  %s%s  [%s]  %s" % (row["label"], " (default)" if row["default"] else "", row["agent"], where)
            print(head + ("  — " + row["note"] if row["note"] else ""))
            print("    %s · %s" % ("set up" if row["set_up"] else "not set up",
                                   usage_text(row["plan_usage"]) if row["plan_usage_supported"]
                                   else "plan usage: n/a"))
    for e in errors:
        print("error: " + e, file=sys.stderr)
    return 0


def _provider_title(pid):
    try:
        if str(HERE) not in sys.path:
            sys.path.insert(0, str(HERE))
        import attempts
        return attempts.provider_name(pid)
    except Exception:  # noqa: BLE001 — no attempts module: the id
        return pid


def cmd_add(args):
    path = conf_path()
    if not LABEL_RE.match(args.label) or args.label == DEFAULT:
        raise AccountsError("bad label %r (a-z, 0-9, _ and -, at most 32; not %r)" % (args.label, DEFAULT))
    r = read(path)
    if any(a["label"] == args.label for a in r["accounts"]):
        raise AccountsError("account %r already exists (remove it first)" % args.label)
    agent = args.agent or CLAUDE
    key_env = args.key_env or ""
    if not AGENT_RE.match(agent):
        raise AccountsError("bad agent %r" % agent)
    if key_env and not KEY_ENV_RE.match(key_env):
        raise AccountsError("--key-env takes a variable NAME like DEEPSEEK_API_KEY_2 (A-Z, 0-9, _), never a key")
    if not args.config_dir and not key_env:
        raise AccountsError("give a config dir, --key-env <NAME>, or both")
    cdir = check_dir(args.config_dir) if args.config_dir else None
    note = args.note or ""
    if "\n" in note or "\r" in note or "#" in note:
        raise AccountsError("note: one line, without #")
    text = path.read_text(encoding="utf-8") if r["exists"] else (
        HEADER + "\n[default]\nconfig_dir = %s\n" % tilde(default_dir()))
    if not text.endswith("\n"):
        text += "\n"
    start = text.count("\n") + 2
    text += "\n[%s]\n" % args.label + ("agent = %s\n" % agent if agent != CLAUDE else "")
    text += ("config_dir = %s\n" % tilde(cdir) if cdir else "") + ("key_env = %s\n" % key_env if key_env else "")
    text += "note = %s\n" % note if note else ""
    accs, errs = parse(text)
    if not any(a["label"] == args.label for a in accs):
        mine = [e for e in errs if int(re.search(r"line (\d+)", e).group(1)) >= start] or errs
        raise AccountsError(mine[0] if mine else "the entry was not accepted")
    write_conf(path, text)
    print("added account %s (%s): %s" % (args.label, agent, " · ".join(
        x for x in (tilde(cdir) if cdir else "", "key in $" + key_env if key_env else "") if x)))
    if agent != CLAUDE:
        return 0
    sl, _ = settings_facts(cdir)
    if sl:
        print("Its settings.json already runs this kit's status line.")
    else:
        print("For its plan usage, add this entry to %s:" % tilde(str(Path(cdir) / "settings.json")))
        print("  " + statusline_entry(kit_home()))
    return 0


def cmd_remove(args):
    if args.label == DEFAULT:
        raise AccountsError("the default account cannot be removed")
    path = conf_path()
    r = read(path)
    if not r["exists"] or not re.search(r"(?m)^\s*\[%s\]" % re.escape(args.label), path.read_text(encoding="utf-8")):
        raise AccountsError("no account %r in %s" % (args.label, path))
    write_conf(path, _remove_section(path.read_text(encoding="utf-8"), args.label))
    if LABEL_RE.match(args.label):
        try:
            (usage_dir() / (args.label + ".json")).unlink()
        except OSError:
            pass
    print("removed account %s (its directory is untouched)" % args.label)
    return 0


def claude_bin(env):
    name = env.get("LOOPSTER_CLAUDE_BIN") or "claude"
    return shutil.which(name, path=env.get("PATH")) or (name if os.path.isabs(name) else None)


def _child(argv, env):
    try:
        p = subprocess.run(argv, env=env, cwd=str(kit_home()) if kit_home().is_dir() else None,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=10)
    except subprocess.TimeoutExpired:
        return None, "timed out"
    except OSError as e:
        return None, "cannot run claude: %s" % e.strerror
    if p.returncode != 0:
        first = (p.stderr.strip().splitlines() or [""])[0][:200]
        return None, "exit %d: %s" % (p.returncode, first)
    return p.stdout[:1024 * 1024], None


def cmd_test(args):
    r = read()
    claude = claude_accounts(r["accounts"])      # `test` runs claude: Claude accounts only
    accs = [find(args.label, claude)] if args.label else claude
    kit = kit_home()
    bad = 0
    for a in accs:
        env = env_for(a["label"], r["accounts"])
        print("%s  %s" % (a["label"], tilde(a["config_dir"])))
        exe = claude_bin(env)
        if not exe:
            print("  error: claude not found")
            bad += 1
            continue
        out, err = _child([exe, "--version"], env)
        print("  Claude Code: %s" % (out.strip().splitlines()[0] if out and out.strip() else "error: %s" % err))
        bad += err is not None
        out, err = _child([exe, "agents", "--json"], env)
        if err is None:
            try:
                n = len(json.loads(out))
                print("  sessions: %d session%s" % (n, "" if n == 1 else "s"))
            except (ValueError, TypeError):
                err = "not JSON"
        if err is not None:
            print("  sessions: error: %s" % err)
            bad += 1
        pu = plan_usage(a["label"], kit)
        print("  plan usage: %s" % ("recorded " + _age(pu.get("age")) if pu else "not recorded"))
        sl, hooks = settings_facts(a["config_dir"])
        print("  status line: %s · hooks: %s" % ("yes" if sl else "no", "yes" if hooks else "no"))
        if not sl:
            print("  add to its settings.json: " + statusline_entry(kit))
    for e in r["errors"]:
        print("error: " + e, file=sys.stderr)
    return 1 if bad else 0


def cmd_launch_env(args):
    """Runner helper: the attempt's account. Text: `account=<label>`, then `env <K> <V>` and `env_from <DST> <SRC>`
    lines (names, folders; never a key value). Exit 1 + `error=<reason>` (fail closed: an environment fault)."""
    try:
        r = launch_env(args.agent, args.choice)
    except AccountsError as e:
        print("error=%s" % str(e).replace("\n", " "))
        return 1
    if args.json:
        print(json.dumps(r))
        return 0
    print("account=%s" % r["account"])
    for k, v in r["env"].items():
        print("env %s %s" % (k, v))
    for k, v in r["env_from"].items():
        print("env_from %s %s" % (k, v))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="loopster accounts", description="Accounts of every agent (FEATURES § 20.3) the "
                                 "kit shows: list, add, remove, test. File: <kit home>/accounts.conf.")
    sub = ap.add_subparsers(dest="cmd", metavar="list|add|remove|test|launch-env")
    p = sub.add_parser("list", help="the accounts and their plan usage")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("add", help="add an account (prints the statusLine entry for its settings.json)")
    p.add_argument("label")
    p.add_argument("config_dir", nargs="?", default="")
    p.add_argument("--note", default="")
    p.add_argument("--agent", default=CLAUDE, help="the agent this account is for (default claude)")
    p.add_argument("--key-env", default="", help="the NAME of the variable that holds this account's API key")
    p = sub.add_parser("remove", help="remove an account entry (never its directory)")
    p.add_argument("label")
    p = sub.add_parser("test", help="run claude --version and claude agents --json for each account")
    p.add_argument("label", nargs="?")
    p = sub.add_parser("launch-env", help="(runners) the account of one attempt of AGENT under LOOPSTER_ACCOUNTS")
    p.add_argument("--agent", required=True)
    p.add_argument("--choice", default="", help="the LOOPSTER_ACCOUNTS value")
    p.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if not args.cmd:
        args = ap.parse_args(["list"] + list(argv or sys.argv[1:]))
    try:
        return {"list": cmd_list, "add": cmd_add, "remove": cmd_remove, "test": cmd_test,
                "launch-env": cmd_launch_env}[args.cmd](args)
    except AccountsError as e:
        print("accounts: " + str(e), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
