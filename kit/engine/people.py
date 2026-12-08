"""People (FEATURES § 20.4): whoever queued or started a program, or sent a control.

- queued_by(path) -> the `Queued-by:` actor of a TASKS or queued program file (header only), or None.
- kind_of(actor), display_name(actor): `os`, `web`, `admin`, `unknown`; "<label> (web token)", "admin (web)",
  "Unknown (before 4.8)".
- people(loop_dirs, since=None, until=None, state_dir=None) -> one row per actor: actor, name, kind,
  programs {count, slugs}, controls {kind: count}, and the § 19.2 row sums of the attempts of their programs.

An attempt counts for its line's `actor`; a line without one (before 4.8) counts for its program's `Queued-by:`
person, else `unknown`. Controls count for their own actor: `loopster/.state/controls.log` (and `.1`) of each loop, and
the web server's `monitor.log` and `hub-actions.log` in STATE_DIR. Only actor strings are read and returned.

CLI: python3 -B people.py [--loop DIR …] [--state DIR] [--since EPOCH] [--until EPOCH] [--json]"""
import argparse
import calendar
import hashlib
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, os.path.dirname(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import attempts  # noqa: E402
import prices  # noqa: E402
import metrics  # noqa: E402

ACTOR_RE = re.compile(r"^[A-Za-z0-9_.:@-]{1,64}\Z")  # controls.py NAME_RE (the audit actor format)
QUEUED_RE = re.compile(r"^Queued-by:[ \t]*(\S+)[ \t]*$")
PROGRAM_RE = re.compile(r"^<!-- program: ([a-z0-9][a-z0-9-]*) -->$")
HEADER_LINES = 40
UNKNOWN = attempts.UNKNOWN_ACTOR
# § 19.2 "counted": attempts that ended for a reason of their own, not a limit, a kill or a pause
NOT_COUNTED = ("limit", "limit_fable", "owner_kill", "env_fault", "blocked", "interrupted", "continue", "waiting")
SPEND_KINDS = getattr(metrics, "SPEND_KINDS", ("verify",))


def valid_actor(a):
    return isinstance(a, str) and bool(ACTOR_RE.match(a))


def kind_of(actor):
    if not actor or actor == UNKNOWN:
        return "unknown"
    if actor.startswith("web:admin:"):
        return "admin"
    if actor.startswith("web:"):
        return "web"
    return "os"


def display_name(actor):
    k = kind_of(actor)
    if k == "unknown":
        return "Unknown (before 4.8)"
    if k == "admin":
        return "admin (web)"
    if k == "web":
        return "%s (web token)" % actor.split(":", 2)[-1]
    return actor


def _head(path):
    """(slug, queued_by) of a program file: its header lines only (before the first `## ` heading)."""
    slug = qb = None
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for i, line in enumerate(f):
                if i >= HEADER_LINES or line.startswith("## "):
                    break
                line = line.rstrip("\r\n")
                m = PROGRAM_RE.match(line) if i == 0 else None
                if m:
                    slug = m.group(1)
                    continue
                m = QUEUED_RE.match(line)
                if m and qb is None:
                    qb = m.group(1) if valid_actor(m.group(1)) else ""
    except OSError:
        pass
    return slug, (qb or None)


def queued_by(path):
    return _head(path)[1]


def program_files(loop_dir):
    """TASKS.md, the queued programs and the archived TASKS files of LOOPSTER_DIR."""
    out = [os.path.join(loop_dir, "TASKS.md")]
    for sub, name in (("queue", None), ("archive", "TASKS.md")):
        d = os.path.join(loop_dir, sub)
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            p = os.path.join(d, n, name) if name else os.path.join(d, n)
            if (name or n.endswith(".md")) and os.path.isfile(p):
                out.append(p)
    return out


def programs(loop_dir):
    """{slug: actor or None} of every program LOOPSTER_DIR knows (the first file naming a slug wins)."""
    out = {}
    for p in program_files(loop_dir):
        slug, qb = _head(p)
        if slug and slug not in out:
            out[slug] = qb
    return out


def _in(t, since, until):
    if t is None:
        return since is None and until is None
    return (since is None or t >= since) and (until is None or t < until)


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _audit_time(s):
    try:
        return calendar.timegm(time.strptime(s, "%Y-%m-%dT%H:%M:%SZ"))
    except (ValueError, TypeError):
        return None


def controls(loop_dirs, state_dir=None, since=None, until=None, project_only=False):
    """[(actor, kind)] of every control in the window: controls.log lines (kind = their `kind`), monitor.log lines
    (`monitor`) and hub-actions.log lines (`hub`). PROJECT_ONLY (a project's own view): the monitor switches of
    LOOPSTER_DIRS' projects only and no hub actions (they act on other machines' projects); else machine-wide."""
    out = []
    pids = {platform_id(d) for d in loop_dirs} if project_only else None

    def jsonl(path, kind=None):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(r, dict) and valid_actor(r.get("actor")) and _in(_num(r.get("t")), since, until):
                        k = kind or r.get("kind")
                        out.append((r["actor"], k if isinstance(k, str) and k else "other"))
        except OSError:
            pass

    for d in loop_dirs:
        for n in ("controls.log.1", "controls.log"):
            jsonl(os.path.join(d, ".state", n))
    if state_dir:
        try:
            with open(os.path.join(state_dir, "monitor.log"), encoding="utf-8", errors="replace") as f:
                for line in f:
                    parts = line.split()
                    if len(parts) >= 2 and valid_actor(parts[1]) and _in(_audit_time(parts[0]), since, until) \
                            and (pids is None or (len(parts) >= 3 and parts[2] in pids)):
                        out.append((parts[1], "monitor"))
        except OSError:
            pass
        if pids is None:
            jsonl(os.path.join(state_dir, "hub-actions.log"), "hub")
    return out


def _new_row(actor):
    return {"actor": actor, "name": display_name(actor), "kind": kind_of(actor), "programs": {"count": 0, "slugs": []},
            "controls": {}, "attempts": 0, "counted": 0, "finished": 0, "steps": 0, "retried_steps": 0, "secs": 0,
            "tokens": 0, "tokens_missing": 0, "cost_usd": None, "cost_priced": 0, "cost_attempts": 0, "_recs": [],
            "_steps": {}}


DONE = ("done", "done_orphan")  # FEATURES § 19.2: an attempt that finished its step (overview.DONE)


def _finished(r):
    return r.get("outcome") in DONE or r.get("end") == "ticked"


def platform_id(loop_dir):
    """The web's id of the project whose loop is LOOPSTER_DIR (web_server.platform_id: <basename>-<sha1(root)[:6]>)."""
    root = os.path.realpath(os.path.dirname(os.path.abspath(loop_dir).rstrip(os.sep)))
    return "%s-%s" % (os.path.basename(root) or "root", hashlib.sha1(root.encode()).hexdigest()[:6])


def people(loop_dirs, since=None, until=None, state_dir=None, tbl=None, project_only=False):
    """One row per actor (see the module doc), most attempts first, then by name. steps = steps finished by an
    attempt of the row, retried_steps = those finished after more than one counted attempt (FEATURES § 19.2)."""
    rows, counted = {}, {}

    def row(a):
        if a not in rows:
            rows[a] = _new_row(a)
        return rows[a]

    for d in loop_dirs:
        progs = programs(d)
        for slug, qb in progs.items():
            p = row(qb or UNKNOWN)["programs"]
            if slug not in p["slugs"]:
                p["slugs"].append(slug)
                p["count"] += 1
        for rec in metrics.load_records(metrics.history_files(d), kinds=True):
            if not isinstance(rec, dict) or not _in(_num(rec.get("ended")), since, until):
                continue
            kind = rec.get("kind")
            if kind and kind not in SPEND_KINDS:
                continue
            a = rec.get("actor")
            if not valid_actor(a) or a == UNKNOWN:
                a = progs.get(rec.get("program")) or UNKNOWN
            r = row(a)
            tok = _num(rec.get("tokens_total"))
            c = prices.cost_of(rec, tbl)["usd"]
            if c is not None:
                r["cost_usd"] = (r["cost_usd"] or 0.0) + c
                r["cost_priced"] += 1
            r["tokens"] += tok or 0
            r["cost_attempts"] += 1
            if kind:
                continue
            r["attempts"] += 1
            r["_recs"].append(rec)
            if tok is None:
                r["tokens_missing"] += 1
            r["secs"] += _num(rec.get("secs")) or 0
            key = (d, rec.get("program"), rec.get("step"))
            if rec.get("outcome") not in NOT_COUNTED:
                r["counted"] += 1
                counted[key] = counted.get(key, 0) + 1
            if _finished(rec):
                r["finished"] += 1
                r["_steps"][key] = counted.get(key, 0)  # § 19.2: a step finished by the row, its counted attempts
    for a, k in controls(loop_dirs, state_dir, since, until, project_only):
        c = row(a)["controls"]
        c[k] = c.get(k, 0) + 1
    out = []
    for r in rows.values():
        r["steps"] = len(r["_steps"])
        r["retried_steps"] = sum(1 for n in r["_steps"].values() if n > 1)
        r["rw"] = metrics.rw_level(r.pop("_recs"))
        del r["_steps"]
        if r["cost_usd"] is not None:
            r["cost_usd"] = round(r["cost_usd"], 6)
        out.append(r)
    out.sort(key=lambda r: (-r["attempts"], r["name"].lower()))
    return out


def _table(rows):
    head = ("Person", "Kind", "Programs", "Attempts", "Steps", "Retried", "Time", "Tokens", "Cost", "Controls")
    lines = []
    for r in rows:
        cost = "n/a" if r["cost_usd"] is None else "$%.2f%s" % (
            r["cost_usd"], "*" if r["cost_priced"] < r["cost_attempts"] else "")
        lines.append((r["name"], r["kind"], str(r["programs"]["count"]), str(r["attempts"]), str(r["steps"]),
                      str(r["retried_steps"]), "%dm" % round(r["secs"] / 60), str(r["tokens"]), cost,
                      str(sum(r["controls"].values()))))
    w = [max(len(x[i]) for x in [head] + lines) for i in range(len(head))]
    return "\n".join("  ".join(c.ljust(w[i]) for i, c in enumerate(x)).rstrip() for x in [head] + lines)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="people.py", description="People: who queued programs and sent controls.")
    ap.add_argument("--loop", action="append", help="a Loopster directory (repeatable; default: the one of this file)")
    ap.add_argument("--state", help="the web server's state directory (monitor.log, hub-actions.log)")
    ap.add_argument("--since", type=float)
    ap.add_argument("--until", type=float)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    loops = a.loop or [os.path.dirname(HERE)]
    rows = people(loops, since=a.since, until=a.until, state_dir=a.state or os.environ.get("LOOPSTER_WEB_STATE"))
    if a.json:
        print(json.dumps({"people": rows}, sort_keys=True))
    else:
        print(_table(rows) if rows else "no people yet")
    return 0


if __name__ == "__main__":
    sys.exit(main())
