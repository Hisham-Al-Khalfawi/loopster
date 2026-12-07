#!/usr/bin/env python3
"""Loop status table (kit 3.0). Prints Markdown for the active program of this platform's loop.

  python3 loop/status.py                 active program (or the last archived one when nothing is active)
  python3 loop/status.py --program SLUG  an archived program
  python3 loop/status.py --json          the same numbers as JSON
  python3 loop/status.py --build PREFIX  the build: archived programs whose slug starts with PREFIX (default: the
                                         active slug up to and including its first "-"; '' = none), the active
                                         program and every queued program
  python3 loop/status.py --all-steps      every done step (default: the last 15 rows)
  python3 loop/status.py --steps         the short view: steps finished, the running step, the remaining steps
                                         (first 10; with --all-steps every one)
  python3 loop/status.py --calibration   measured minutes, tokens and turns per finished step by rung (median,
                                         75th percentile) over this loop's whole history; with --json a list
  python3 loop/status.py --report ID     how step ID went (OWNER-UX § 6f.1): verdict, reasons, attempts, waits, where
                                         the time went; with --json the report as JSON
  python3 loop/status.py --loop DIR      read the loop folder DIR instead of this script's own folder (read-only)

From Python: collect(loop_dir, program=None, build_prefix=None, now=None) returns the dict --json prints.

Markdown sections, in order: Build (only with more than one program), Done, Done by provider, Done by
provider · model · effort, Done by account, Done by person, Done steps, Current step, Remaining, Remaining by
model · effort, Quality; then the estimate sources. A step is shown by its
name (its text up to the first ": ", else the first sentence), never cut.

Definitions
- Expected time / tokens of a step: its {est:… tok:…} tag, else the median of finished attempts on its
  planned rung (calibrated after 5 samples), else the kit's default guess for that rung.
- Progress by expected time: done steps counted at their EXPECTED time, divided by the expected time of
  all steps (so unfinished work is measured in the same unit).
- Pace = expected time of done steps / actual time they took (all attempts, waits excluded).
  1.25x means 25% faster than expected.
- Quality (active and archived programs): per rung that finished steps, retry rate = attempts of those steps
  that did not finish them (no_progress, handoff, killed, blocked) / done steps; Critical and Important
  defects (PROGRESS `- Defect:` lines) per 10 done steps, counted against the named step's finishing rung.
- Trial (rung trial, same sources): per arm of the step's done row (shifted, control, pinned, off; rows from
  before the trial count as off): done steps, retry rate, Critical+Important per 10, median tokens and cost
  per step (summed over all the step's attempts).
- Tokens = all tokens processed (input + output + cache writes + cache reads, every model in the session).
  Cost = list-price equivalent: what these tokens cost at the provider's public prices, a common unit for how
  much allowance different models use, not a bill. "n/a" = no price known; "*" = some attempts unpriced.
- By provider / account / person (FEATURES § 19.4): Success % = attempts that finished their step / counted
  attempts; Retry % = finished steps that needed more than one attempt / finished steps. A person is the
  attempt's actor, else the program's Queued-by: line; Controls = their control actions in the audit logs.
"""
import hashlib
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.dont_write_bytecode = True  # never leave loop/__pycache__ behind: workers treat untracked files as a dirty tree
sys.path.insert(0, HERE)
import loop_metrics as lm  # noqa: E402
try:  # the installed loop has loop/engine/ beside this file; a 3.x loop without it keeps the 3.x labels
    from engine.common import rung_label as _rung_label, rung_agent as _rung_agent  # noqa: E402
except ImportError:  # pragma: no cover
    _rung_label = None
    _rung_agent = None
import loop_os  # noqa: E402  (OS seams, WINDOWS § 5)
try:  # kit 4.2: the problems model (§ 14.6); an older loop/engine/ has none and shows no Problems section
    sys.path.insert(1, os.path.join(HERE, "engine"))
    import problems as PR  # noqa: E402
except ImportError:  # pragma: no cover
    PR = None
try:  # kit 4.2: program briefs (§ 15.5); an older loop/engine/ has none and shows no brief line
    import brief as BR  # noqa: E402
except ImportError:  # pragma: no cover
    BR = None
try:  # kit 4.5: warnings (OWNER-UX § 6k.2); an older loop/engine/ has none and shows no Warnings section
    import warns as WN  # noqa: E402
except ImportError:  # pragma: no cover
    WN = None
try:  # kit 4.5: step reports "How it went" (OWNER-UX § 6f.1); an older loop/engine/ has none and shows no column
    import step_report as SRP  # noqa: E402
except ImportError:  # pragma: no cover
    SRP = None
try:  # kit 4.7: tests level per step (OWNER-UX § 6n.1); an older loop/engine/ has none and shows no level
    import testlevel as TL  # noqa: E402
except ImportError:  # pragma: no cover
    TL = None
try:  # kit 4.8: provider-neutral rows (FEATURES § 19.4); an older loop/engine/ has none and shows no such tables
    import overview as OV  # noqa: E402
    import attempts as AT  # noqa: E402
except ImportError:  # pragma: no cover
    OV = AT = None


def problems_of(loop_dir, now):
    """The § 14.6 problems dict of the loop, or None (older engine, unreadable files)."""
    if PR is None:
        return None
    try:
        return PR.build(loop_dir, now=now)
    except Exception:  # noqa: BLE001 — the status table never fails on the problems view
        return None

def brief_of(loop_dir, ctl=None):
    """The § 15.5 brief object of the active program ({"state", "file", "stale", "reason"}), None without a
    brief (no `Brief:` line, older engine). LOOP_BRIEF: owner overlay (and this program's override), then
    models.conf, then the environment, default 1 — the runner's order."""
    if BR is None:
        return None
    ctl = ctl or {}
    val = (ctl.get("overrides") or {}).get("LOOP_BRIEF")
    if val is None:
        val = (ctl.get("overlay") or {}).get("LOOP_BRIEF")
    if val is None:
        val = _conf(loop_dir, "LOOP_BRIEF")
    if val is None:
        val = os.environ.get("LOOP_BRIEF")
    try:
        return BR.program_state(os.path.dirname(os.path.abspath(loop_dir)), enabled=str(val or "1").strip() != "0",
                                tasks_path=os.path.join(loop_dir, "TASKS.md"))
    except Exception:  # noqa: BLE001 — the status table never fails on the brief view
        return None


# ---- warnings (OWNER-UX § 6k.2 CLI; 4.5 S009m) -----------------------------------------------------------
# The same facts as the web server's Warnings.project_facts / account_facts (kit/web/loop_web.py), read only, for
# this project plus the account and machine kinds the terminal can read (A1, A2, A3, A6; A7 has no recorded
# facts yet). Not A4, A5, P2, R4: those belong to the web server and the page. Never called by collect(), so the
# web server's status reads stay as cheap as before.
WARN_KEYS = ("LOOP_WARN_TIME_PCT", "LOOP_WARN_TOKENS_PCT")
WARN_BUDGETS = ("LOOP_PROGRAM_TOKEN_BUDGET", "LOOP_PROGRAM_COST_BUDGET", "LOOP_DAY_TOKEN_CAP", "LOOP_DAY_COST_CAP")


def _w_mtime(path):
    try:
        return int(os.stat(path).st_mtime)
    except OSError:
        return None


def _w_read(path, limit=None):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(limit) if limit else f.read()
    except OSError:
        return None


def _w_git(root, *args):
    try:
        r = subprocess.run(["git", "-C", root] + list(args), capture_output=True, text=True, errors="replace",
                           timeout=5, stdin=subprocess.DEVNULL, env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def _w_kit_home():
    try:
        import loop_config
        return str(loop_config.kit_home())
    except Exception:  # noqa: BLE001
        return os.path.join(os.path.expanduser("~"), ".claude", "loop-kit")


def _w_values(loop_dir, d):
    keys = WARN_KEYS + WARN_BUDGETS + ("LOOP_TZ",)
    vals = {k: v for k in keys for v in [_conf(loop_dir, k)] if v not in (None, "")}
    ov = ((d.get("controls") or {}).get("overlay")) or {}
    vals.update({k: v for k, v in ov.items() if k in keys})
    return vals


def _w_budgets(loop_dir, program, vals, now):
    """P8: the same sums as loop_metrics.guard_check (as the web server's Warnings._budgets)."""
    p_tok, p_cost = lm.parse_count(vals.get("LOOP_PROGRAM_TOKEN_BUDGET")), lm._num(vals.get("LOOP_PROGRAM_COST_BUDGET"))
    d_tok, d_cost = lm.parse_count(vals.get("LOOP_DAY_TOKEN_CAP")), lm._num(vals.get("LOOP_DAY_COST_CAP"))
    out = []
    if (p_tok or p_cost) and program:
        mine = [r for r in lm.load_records([os.path.join(loop_dir, "metrics.jsonl")]) if r.get("program") == program]
        if p_tok:
            out.append({"key": "LOOP_PROGRAM_TOKEN_BUDGET", "used": sum(lm._tok(r) for r in mine), "limit": p_tok})
        if p_cost:
            out.append({"key": "LOOP_PROGRAM_COST_BUDGET", "used": sum(lm._cost(r) for r in mine), "limit": p_cost})
    if d_tok or d_cost:
        day = [r for r in lm.load_records(lm.history_files(loop_dir))
               if isinstance(r.get("ended"), int) and now - lm.DAY < r["ended"] <= now]
        if d_tok:
            out.append({"key": "LOOP_DAY_TOKEN_CAP", "used": sum(lm._tok(r) for r in day), "limit": d_tok})
        if d_cost:
            out.append({"key": "LOOP_DAY_COST_CAP", "used": sum(lm._cost(r) for r in day), "limit": d_cost})
    return out


def _w_owner_queue(loop_dir):
    rel = _conf(loop_dir, "LOOP_OWNER_QUEUE") or ""
    if not rel or "$" in rel:
        rel = "loop/OWNER_QUEUE.md"
    root = os.path.dirname(os.path.abspath(loop_dir))
    text = _w_read(rel if os.path.isabs(rel) else os.path.join(root, rel))
    return [l for l in (text or "").splitlines() if l.startswith("- ")]


def _w_seen(pid):
    """R3: the web server's seen mark for this project ($LOOP_WEB_STATE/owner-queue-seen.json), read only."""
    state = os.environ.get("LOOP_WEB_STATE") or os.path.join(_w_kit_home(), "web", "state")
    try:
        data = json.loads(_w_read(os.path.join(state, "owner-queue-seen.json")) or "")
        mark = (data.get("seen") or {}).get(pid)
        return mark if isinstance(mark, dict) else None
    except (ValueError, AttributeError):
        return None


def _w_engine(name):
    try:
        return __import__(name)
    except ImportError:
        return None


def warning_facts(loop_dir, d, now, quick=False):
    """(P facts, S facts, R facts, account facts) of the loop in LOOP_DIR, `d` its collect() dict. QUICK (--steps)
    skips `git status` (P7) and the knowledge stale check."""
    L = os.path.abspath(loop_dir)
    root = os.path.realpath(os.path.dirname(L))
    sd = os.path.join(L, ".state")
    pid = "%s-%s" % (os.path.basename(root.rstrip("/")) or "root", hashlib.sha1(root.encode()).hexdigest()[:6])
    proj = {"id": pid, "name": os.path.basename(root)}
    vals = _w_values(L, d)
    sets = {k: vals[k] for k in WARN_KEYS if k in vals}
    tz = vals.get("LOOP_TZ") or ""
    archived = bool(d.get("archived"))
    running = [c for c in (d.get("running") or []) if c.get("id")]
    active = bool(d.get("runner_active"))
    qdir = os.path.join(L, "queue")
    queue = None
    if os.path.isdir(qdir):
        queue = [{"slug": n[:-3], "held": False} for n in sorted(os.listdir(qdir)) if n.endswith(".md")]
        hdir = os.path.join(qdir, "held")
        if os.path.isdir(hdir):
            queue += [{"slug": n[:-3], "held": True} for n in sorted(os.listdir(hdir)) if n.endswith(".md")]
    sch = _w_engine("scheduled")
    try:
        rules = [r for r in sch.read(L).get("rules") or [] if r.get("state") == "pending"] if sch else None
    except Exception:  # noqa: BLE001 — no or broken schedule file: no P6
        rules = None
    hold = read_kv(os.path.join(sd, "owner_hold"))
    w = read_kv(os.path.join(sd, "wait")) if active else None
    git_dir = (_w_git(root, "rev-parse", "--absolute-git-dir") or "").strip() or os.path.join(root, ".git")
    dirty = None
    if not quick:
        out = _w_git(root, "status", "--porcelain", "--untracked-files=normal")
        if out is not None:
            dirty = [p for p in (line[3:].split(" -> ")[-1].strip().strip('"') for line in out.splitlines()) if p]
    kit_ver = (_w_read(os.path.join(L, "KIT_VERSION"), 40) or "").strip() or None
    kit_inst = (_w_read(os.path.join(_w_kit_home(), "VERSION"), 40) or "").strip() or None
    base = _w_read(os.path.join(sd, "baseline.dirty")) if running else None
    pf = {"project": proj, "monitored": True, "pending": 0 if archived else d.get("remaining_steps"), "alive": active,
          "step": running[0]["id"] if running else None, "wait": (w or {}).get("kind"),
          "stop_flag": _w_mtime(os.path.join(git_dir, "loop-stop")),
          "hold": dict(hold, t=_w_mtime(os.path.join(sd, "owner_hold"))) if hold is not None else None,
          "stop_after": _w_mtime(os.path.join(sd, "owner_stop_after_program")),
          "last_line_t": _w_mtime(os.path.join(L, "loop.log")), "autostart": d.get("autostart"),
          "kit_version": kit_ver, "kit_installed": kit_inst, "schedule": rules, "running": bool(running),
          "dirty": dirty, "baseline_dirty": [l.strip() for l in base.splitlines() if l.strip()] if base is not None else None,
          "budgets": _w_budgets(L, None if archived else d.get("program"), vals, now), "settings": sets, "tz": tz}
    if queue is not None:
        pf["queue"] = queue
    # the step kinds: tags straight from TASKS.md (a step without `est:`/`tok:` gets no S1/S2)
    steps = {s["id"]: s for s in parse_tasks(os.path.join(L, "TASKS.md"))[1]}
    rows = []
    for c in running:
        tag = (steps.get(c["id"]) or {}).get("tag") or {}
        rows.append({"id": c["id"], "attempt": c.get("attempt"), "started": c.get("started"),
                     "est_secs": lm.parse_duration(tag.get("est")) if tag.get("est") else None,
                     "est_tokens": lm.parse_tokens(tag.get("tok")) if tag.get("tok") else None,
                     "tokens": c.get("tokens_so_far"), "rung": c.get("rung"),
                     "tag_rung": tag.get("rung") or c.get("base_rung"), "fallback": c.get("fallback")})
    done_tok = done_exp = 0
    by_id = {r.get("id"): r for r in d.get("done_steps") or []}
    for s in steps.values():
        tag = s.get("tag") or {}
        row = by_id.get(s["id"]) if s.get("done") and tag.get("tok") else None
        if row and row.get("tokens"):
            done_tok += row["tokens"]
            done_exp += lm.parse_tokens(tag["tok"]) or 0
    lad = ladder(L)
    sf = {"project": proj, "settings": sets, "ladder": lad, "running": rows,
          "done": {"tokens": done_tok, "expected": done_exp} if done_exp and not archived else None}
    # plan and records
    brief = os.path.join(sd, "brief-stale")
    btext = _w_read(brief, 20000)
    know = None
    kn_mod = None if quick else _w_engine("knowledge")
    if kn_mod is not None:
        try:
            kn = kn_mod.load(root)
            if kn is not None:
                stale = kn_mod.stale_rows(root, kn.entries)
                know = {"count": len(stale), "anchors": [r["anchor"] for r in stale]}
        except Exception:  # noqa: BLE001 — unreadable knowledge: no R1 part
            know = None
    lint = []
    pl = _w_engine("plan_lint")
    progs = [("active", os.path.join(L, "TASKS.md"))] if not archived else []
    if os.path.isdir(qdir):
        progs += [(re.sub(r"^\d{8,}-", "", n[:-3]), os.path.join(qdir, n))   # <stamp>-<slug>.md
                  for n in sorted(os.listdir(qdir)) if n.endswith(".md")]
    for name, path in progs if pl else ():
        try:
            res = pl.lint(_w_read(path) or "", ladder=lad)
            codes = [x.get("id") for x in res.get("warnings") or () if str(x.get("id", "")).startswith("W")]
        except Exception:  # noqa: BLE001
            codes = None
        if codes:
            lint.append({"program": (d.get("program") or name) if name == "active" else name, "codes": codes})
    rf = {"project": proj, "brief_stale": {"text": btext, "t": _w_mtime(brief)} if btext is not None else None,
          "knowledge_stale": know, "lint": lint, "owner_queue": {"lines": _w_owner_queue(L), "seen": _w_seen(pid)}}
    # account and machine: A1/A2 (plan usage), A3 (other accounts), A6 (this repository's disk)
    af = {"tz": tz}
    try:
        import loop_config
        path = loop_config.get("LOOP_PLAN_USAGE")
        text = _w_read(path) if path else None
        plan = json.loads(text) if text else None
        af["plan"] = plan if isinstance(plan, dict) else None
    except Exception:  # noqa: BLE001
        pass
    try:
        import controls as C
        af["warn_usage_pct"] = C.warn_usage_pct()
    except Exception:  # noqa: BLE001 — no controls.py beside this file: the default level
        pass
    acc = _w_engine("accounts")
    try:
        r = acc.read()
        af["accounts"] = [{"label": a["label"], "usage": acc.plan_usage(a["label"], acc.kit_home())}
                          for a in r["accounts"] if not a.get("default")]
        af["account_errors"] = [str(e) for e in r["errors"]]
    except Exception:  # noqa: BLE001 — no accounts module or file: no A3
        pass
    try:
        u = shutil.disk_usage(root)
        mn = lm._num(_conf(L, "LOOP_MIN_FREE_MB")) or 2048
        mount = os.path.realpath(root)
        while not os.path.ismount(mount) and os.path.dirname(mount) != mount:
            mount = os.path.dirname(mount)
        af["disks"] = [{"mount": mount, "free_mb": u.free // (1 << 20), "min_free_mb": mn, "projects": [proj["name"]]}]
    except OSError:
        pass
    return pf, sf, rf, af


def warnings_of(loop_dir, d, now=None, quick=False):
    """The ordered § 6k.2 warning records of this project plus the account and machine kinds the terminal reads;
    [] for an archived program view or an older engine. Never raises: the status views never fail on warnings."""
    if WN is None or d is None:
        return []
    now = int(time.time()) if now is None else int(now)
    try:
        pf, sf, rf, af = warning_facts(loop_dir, d, now, quick)
        recs = WN.project_kinds(pf, now) + WN.step_kinds(sf, now) + WN.record_kinds(rf, now) + WN.account_kinds(af, now)
        return WN.order(recs, pf["project"]["id"])
    except Exception:  # noqa: BLE001
        return []


def warnings_section(d, colour=None):
    """The Warnings section (lines and a blank line after), [] when there are none."""
    if WN is None or not d.get("warnings"):
        return []
    if colour is None:
        colour = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    return WN.cli_lines(d["warnings"], colour) + [""]


HEADER_SECTIONS = {"context loading", "project rules", "step format", "owner decisions", "decisions",
                   "conventions", "adopted concepts"}


def num(v):
    """A record's number, or 0 for a missing or damaged value (a bad line never fails the report)."""
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else 0


def to_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


# outcomes that finished the step: "done_orphan" = an attempt the runner did not see end, found done on restart
DONE_OUTCOMES = ("done", "done_orphan")
# § 19.2: outcomes that are not counted in Success % and Retry % (the overview engine's list)
NOT_COUNTED = OV.NOT_COUNTED if OV is not None else ("limit", "limit_fable", "owner_kill", "env_fault", "blocked",
                                                     "interrupted", "continue", "waiting")

# records that are not an attempt at the step: waits for a limit or the environment, the Fable fallback
NOT_ATTEMPTS = ("limit", "limit_fable", "env_fault")


def work_secs(r):
    """Seconds of a metrics record that count as time on its step. A limit or environment-fault record with
    no tokens is a launch that failed at once while the runner waited (2-5 s each, often a hundred or more in
    one long wait): no work happened, so it counts 0. A record with tokens is work (for example an attempt
    the limit cut off mid-step) and counts in full."""
    if r.get("outcome") in NOT_ATTEMPTS and not num(r.get("tokens_total")):
        return 0
    return num(r.get("secs"))

DONE_ROWS = 15  # done steps shown without --all-steps


# ---- formatting -------------------------------------------------------------------------------------
def fdur(s):
    if s is None:
        return "n/a"
    s = int(round(s))
    h, rem = divmod(abs(s), 3600)
    m = rem // 60
    sign = "-" if s < 0 else ""
    if h:
        return "%s%dh %02dm" % (sign, h, m)
    if m:
        return "%s%dm" % (sign, m)
    return "%s%ds" % (sign, abs(s))


def fctx(n):
    """A base-context median: ftok, or – when no fresh session recorded one."""
    return "–" if n is None else ftok(n)


def base_ctx_median(rs):
    """Median base_context over the non-resumed rows (a Fable --resume re-sends the whole history)."""
    vals = [r["base_context"] for r in rs if isinstance(r.get("base_context"), int)
            and not isinstance(r.get("base_context"), bool) and str(r.get("resumed") or "0") != "1"]
    return int(statistics.median(vals)) if vals else None


def ftok(n):
    if n is None:
        return "n/a"
    n = float(n)
    if n >= 1e9:
        return "%.2fB" % (n / 1e9)
    if n >= 1e6:
        return "%.1fM" % (n / 1e6)
    if n >= 1e3:
        return "%.0fk" % (n / 1e3)
    return "%d" % n


def fpct(x, digits=1):
    return "n/a" if x is None else ("%." + str(digits) + "f%%") % (x * 100)


def fcost(c):
    return "n/a" if c is None else "$%.2f" % c


LOGO_LINE = "}=(o)={ LOOPSTER"  # compact text logo, the title of every table (OWNER-UX § 6c; as dashboard.py)


def utc(ts):
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(ts))


# ---- inputs ------------------------------------------------------------------------------------------
def _conf(loop_dir, key):
    try:
        with open(os.path.join(loop_dir, "models.conf"), encoding="utf-8", errors="replace") as f:
            m = re.search(r'^\s*%s="?([^"\n]*)"?' % key, f.read(), re.M)
        return m.group(1).strip() if m else None
    except OSError:
        return None


def tests_reduced(vals):
    """OWNER-UX § 6n (4.7 S008): the amber "tests reduced" line when LOOP_TESTS or LOOP_TESTS_AT_REVIEW (VALS:
    key -> value) is fast or off, else None."""
    lv = (vals.get("LOOP_TESTS") or "smart").strip().lower()
    ar = (vals.get("LOOP_TESTS_AT_REVIEW") or "full").strip().lower()
    if lv in ("fast", "off"):
        return "tests reduced: %s (LOOP_TESTS; review and release steps: %s)" % (lv, ar)
    if ar in ("fast", "off"):
        return "tests reduced: %s at review and release steps (LOOP_TESTS_AT_REVIEW)" % ar
    return None


def tests_values(loop_dir, ctl=None):
    """LOOP_TESTS and LOOP_TESTS_AT_REVIEW in the runner's order: environment < models.conf < overlay."""
    vals = {}
    for k in ("LOOP_TESTS", "LOOP_TESTS_AT_REVIEW"):
        v = (((ctl or {}).get("overlay")) or {}).get(k) or _conf(loop_dir, k) or os.environ.get(k)
        if v:
            vals[k] = v
    return vals


def _overlay_values(loop_dir):
    """The overlay's values (loop/.state/controls.json "values"), {} when missing or broken."""
    try:
        with open(os.path.join(loop_dir, ".state", "controls.json"), encoding="utf-8") as f:
            v = json.load(f).get("values")
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


TESTS_TAG_RE = re.compile(r"\btests\s*:\s*([A-Za-z]+)")


def annotate_tests(loop_dir, program, steps, recs=()):
    """OWNER-UX § 6n.1 (4.7 S008c): each step's effective tests level by the one resolver (engine/testlevel.py):
    st["tests"], st["tests_from"] (its source) and st["tests_default"] (what the settings alone give it: the
    platform default the page's badge compares with). A finished step keeps the level its last attempt ran
    with (the metrics line's `tests`/`tests_from`) when recorded. No resolver (older engine): nothing added."""
    if TL is None:
        return
    vals = dict(tests_values(loop_dir), **{k: v for k, v in _overlay_values(loop_dir).items()
                                          if k in ("LOOP_TESTS", "LOOP_TESTS_AT_REVIEW") and v})
    ov = TL.load_overrides(loop_dir, program) if program else {}
    last = {}
    for r in recs or ():
        if r.get("tests") in TL.LEVELS:
            last[r.get("step")] = (r["tests"], r.get("tests_from") or "")
    for st in steps:
        m = TESTS_TAG_RE.search("".join(re.findall(r"\{[^{}]*\}", st.get("line") or "")[:1]))
        one = SimpleNamespace(id=st["id"], line=st.get("line") or "", section=st.get("section") or "",
                              tag={"tests": m.group(1)} if m else {})
        a, b = vals.get("LOOP_TESTS"), vals.get("LOOP_TESTS_AT_REVIEW")
        st["tests"], st["tests_from"] = TL.resolve(one, a, b, ov, program)
        st["tests_default"] = TL.resolve(SimpleNamespace(id=one.id, line=one.line, section=one.section, tag={}), a, b)[0]
        if st.get("done") and st["id"] in last:
            st["tests"], st["tests_from"] = last[st["id"]]


def ftests(s):
    """"tests changed" for a step dict with a level, "" without one."""
    return ("tests " + s["tests"]) if s.get("tests") else ""


def max_continues(loop_dir):
    """LOOP_MAX_CONTINUES as the runner reads it: environment, then loop/models.conf, else 4."""
    for v in (_conf(loop_dir, "LOOP_MAX_CONTINUES"), os.environ.get("LOOP_MAX_CONTINUES")):
        m = re.match(r"\d+", v or "")
        if m:
            return int(m.group())
    return 4


def continues_of(loop_dir, program, step):
    """The step's CONTINUE handoffs so far: 7th field of loop/.state/attempts (missing = 0)."""
    try:
        with open(os.path.join(loop_dir, ".state", "attempts"), encoding="utf-8", errors="replace") as f:
            for line in f:
                p = line.split()
                if p[:2] == [program, step]:
                    return (to_int(p[6]) or 0) if len(p) > 6 else 0
    except OSError:
        pass
    return 0


def default_rung(loop_dir):
    r = _conf(loop_dir, "LOOP_DEFAULT_RUNG")
    return r if r and re.match(r"^[a-z]+-[a-z]+$", r) else "opus-medium"


def ladder(loop_dir):
    """The platform's LOOP_LADDER (models.conf), else the kit's default ladder."""
    rungs = (_conf(loop_dir, "LOOP_LADDER") or "").split()
    return rungs or list(lm.LADDER)


def step_name(text):
    """A step's name: its text after the tag, up to the first ": " (else the first ". "), never cut with "…".
    The "Files:" / "Verify:" trailers are not part of it; a ": " inside `code` does not end it."""
    body = re.sub(r"^\s*(?:(?:\[[^\]]*\]|\{[^{}]*\})\s*)+", "", text).strip()
    body = re.split(r"\s(?:Files|Verify):\s", body, maxsplit=1)[0]
    for sep in (": ", ". "):
        for m in re.finditer(re.escape(sep), body):
            if body.count("`", 0, m.start()) % 2 == 0:
                return body[:m.start()].strip()
    return body.rstrip(".").strip()


def parse_tasks(path):
    steps, section, program = [], "", None
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return None, []
    for line in lines:
        m = re.match(r"^<!-- program: ([a-z0-9-]+) -->$", line)
        if m:
            program = m.group(1)
            continue
        h = re.match(r"^##\s+(.*)$", line)
        if h and h.group(1).strip().lower() not in HEADER_SECTIONS:
            section = h.group(1).strip()
            continue
        s = re.match(r"^- \[( |x|~)\] \*\*(S[0-9a-z]+)\*\*\s*(.*)$", line)
        if s:
            rest = s.group(3)
            tag = lm.parse_tag(rest)
            title = re.sub(r"\{[^{}]*\}", "", rest)
            title = re.sub(r"^\s*(\[[^\]]*\]\s*)+", "", title).strip()
            full = re.split(r"(?<=[a-z0-9)`])\.\s", title, maxsplit=1)[0]
            title = full[:67].rstrip() + "…" if len(full) > 70 else full
            steps.append({"id": s.group(2), "done": s.group(1) == "x", "deferred": s.group(1) == "~", "title": title,
                          "full_title": full, "name": step_name(rest), "section": section, "tag": tag,
                          "line": line})
    return program, steps


def lib_env(loop_dir):
    """Environment for a lib.sh call on `loop_dir`. The CLI default (this folder) keeps the caller's
    environment as it is; another loop gets LOOP_DIR, and lib.sh derives REPO_ROOT, the lock, the stop
    flag and the owner queue from it (the caller's REPO_ROOT / LOOP_OWNER_QUEUE belong to another repo)."""
    if os.path.realpath(loop_dir) == os.path.realpath(HERE):
        return None
    env = {k: v for k, v in os.environ.items() if k not in ("REPO_ROOT", "LOOP_OWNER_QUEUE")}
    env["LOOP_DIR"] = os.path.abspath(loop_dir)
    return env


def _python_facts():
    """WINDOWS § 5.4: status facts come from loop_os on Windows and where bash is missing, else lib.sh."""
    return loop_os.IS_WINDOWS or shutil.which("bash") is None


def runner_active(loop_dir):
    if _python_facts():
        return loop_os.runner_active(loop_dir, env=lib_env(loop_dir) or os.environ)
    try:
        r = subprocess.run(["bash", "-c", '. "$1/lib.sh"; loop_runner_active', "_", HERE],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, env=lib_env(loop_dir))
        return r.returncode == 0
    except Exception:
        return False


def read_kv(path):
    d = {}
    try:
        for line in open(path, encoding="utf-8"):
            k, _, v = line.rstrip("\n").partition("=")
            d[k] = v
    except OSError:
        return None
    return d


WORKER_FILE_RE = re.compile(r"^w[0-9]+$")


def running_kvs(loop_dir):
    """The running attempts' k=v dicts, oldest first (FEATURES § 5.7): parallel mode writes one
    `.state/workers/w<n>` per running step (plus `worker=`; the runner's `w<n>.rc`, `.kill`, `.turn`, `.ctl`
    files are skipped); without any, `.state/current` alone (serial, 3.x). The caller checks the runner."""
    wdir = os.path.join(loop_dir, ".state", "workers")
    out = []
    try:
        names = sorted(os.listdir(wdir))
    except OSError:
        names = []
    for name in names:
        if WORKER_FILE_RE.match(name):
            kv = read_kv(os.path.join(wdir, name))
            if kv and kv.get("step"):
                kv["worker"] = kv.get("worker") or name
                out.append(((to_int(kv.get("started")) or 0, int(name[1:])), kv))
    if out:
        return [kv for _, kv in sorted(out, key=lambda t: t[0])]
    kv = read_kv(os.path.join(loop_dir, ".state", "current"))
    return [kv] if kv and kv.get("step") else []


def status_facts(loop_dir):
    """lib.sh status_facts (shared with start.sh --status) as a dict of its "key: value" lines."""
    if _python_facts():
        import io
        buf = io.StringIO()
        try:
            loop_os.status_facts(loop_dir, env=lib_env(loop_dir) or os.environ, out=buf)
        except Exception:
            return {}
        return dict(line.split(": ", 1) for line in buf.getvalue().splitlines() if ": " in line)
    try:
        r = subprocess.run(["bash", "-c", '. "$1/lib.sh"; status_facts', "_", HERE],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, env=lib_env(loop_dir))
    except Exception:
        return {}
    return dict(line.split(": ", 1) for line in r.stdout.splitlines() if ": " in line)


def _json_file(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _epoch(v):
    v = to_int(v)
    return v if v and v > 0 else None


def next_scheduled(loop_dir):
    """The next pending scheduled control (kit 4.1, FEATURES § 12.6): {"id", "kind", "args", "at", "text",
    "pending"} from engine/scheduled.py, or None (no rule pending, no schedule file, a loop without the module)."""
    if not os.path.isfile(os.path.join(loop_dir, ".state", "schedule.json")):
        return None
    eng = os.path.join(HERE, "engine")
    if not os.path.isfile(os.path.join(eng, "scheduled.py")):
        return None
    if eng not in sys.path:
        sys.path.insert(0, eng)
    try:
        import scheduled
        return scheduled.next_info(loop_dir)
    except Exception:   # noqa: BLE001 — status never fails on the schedule
        return None


def controls_facts(loop_dir, program=None, waiting=None):
    """Owner controls of kit 3.7 (CONTROLS § 1.5), read from loop/.state without a lock: the
    active wait (`.state/wait`, only while `waiting` says the runner waits), the owner hold, stop after the
    program, the overlay (values and this program's overrides), pending requests and the last audit entry.
    Empty on a loop that never used a control, so the 3.6 figures stay as they were."""
    st = os.path.join(loop_dir, ".state")
    out = {"wait": None, "hold": None, "stop_after_program": None, "overlay": {}, "overlay_count": 0,
           "overlay_error": None, "overrides": {}, "pending": [], "pending_count": 0, "last_change": None,
           "next_scheduled": next_scheduled(loop_dir)}
    w = read_kv(os.path.join(st, "wait")) if waiting else None
    if w and w.get("kind"):
        out["wait"] = {"kind": w.get("kind"), "until": _epoch(w.get("until")), "reason": w.get("reason") or None,
                       "since": _epoch(w.get("since")), "text": waiting}
    h = read_kv(os.path.join(st, "owner_hold"))
    if h is not None:
        u = to_int(h.get("until")) if (h.get("until") or "").isdigit() else None   # runner ignores a bad until
        if u is not None and (u == 0 or u > time.time()):
            reason = (h.get("reason") or "").strip()[:120]
            label = "owner hold" + (" (%s)" % reason if reason else "")
            out["hold"] = {"until": u or None, "reason": reason or None, "by": h.get("by") or None,
                           "text": label + (" until " + utc(u) if u else " until released")}
    sp = read_kv(os.path.join(st, "owner_stop_after_program"))
    if sp is not None:
        out["stop_after_program"] = sp.get("program") or None
    if os.path.exists(os.path.join(st, "controls.json")):
        ov = _json_file(os.path.join(st, "controls.json"))
        if not isinstance(ov, dict) or not isinstance(ov.get("values", {}), dict):
            out["overlay_error"] = "controls.json unreadable or invalid (ignored by the runner)"
        else:
            out["overlay"] = {k: v for k, v in sorted(ov.get("values", {}).items())}
            ovr = ov.get("overrides") if isinstance(ov.get("overrides"), dict) else {}
            mine = ovr.get(program) if program else None
            out["overrides"] = dict(sorted(mine.items())) if isinstance(mine, dict) else {}
    out["overlay_count"] = len(out["overlay"])
    rq = os.path.join(st, "requests")
    for name in sorted(os.listdir(rq)) if os.path.isdir(rq) else []:
        if name.endswith(".json"):
            r = _json_file(os.path.join(rq, name))
            r = r if isinstance(r, dict) else {}
            out["pending"].append({"id": r.get("id") or name[:-5], "action": r.get("action") or "?",
                                   "source": r.get("source"), "created": r.get("created")})
    out["pending_count"] = len(out["pending"])
    try:
        with open(os.path.join(st, "controls.log"), "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 65536))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        lines = []
    for line in reversed(lines):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict) and "kind" in e:
            out["last_change"] = {k: e.get(k) for k in ("t", "src", "actor", "kind", "key", "old", "new", "result")}
            break
    return out


def controls_lines(c):
    """'key: value' lines for start.sh --status and the status table; none for an unused control set."""
    out = []
    if c.get("hold"):
        out.append("hold: %s" % c["hold"]["text"])
    if c.get("next_scheduled"):
        out.append("next scheduled: %s" % c["next_scheduled"]["text"])
    if c.get("stop_after_program"):
        out.append("stop after program: %s" % c["stop_after_program"])
    if c.get("overlay_count"):
        out.append("controls: %d set (%s)" % (c["overlay_count"], ", ".join("%s=%s" % kv for kv in c["overlay"].items())))
    if c.get("overlay_error"):
        out.append("controls: %s" % c["overlay_error"])
    if c.get("overrides"):
        out.append("overrides: %s" % " ".join("%s=%s" % kv for kv in c["overrides"].items()))
    if c.get("pending_count"):
        acts = sorted({p["action"] for p in c["pending"]})
        out.append("requests pending: %d (%s)" % (c["pending_count"], ", ".join(acts)))
    e = c.get("last_change")
    if e:
        val = "" if e.get("kind") in ("unset", "reset", "undo") or e.get("new") is None else "=%s" % e.get("new")
        out.append("last control change: %s · %s %s%s via %s · %s" % (
            utc(to_int(e.get("t")) or 0), e.get("kind"), e.get("key") or "", val, e.get("src") or "?", e.get("result") or "?"))
    return out


# ---- computation ------------------------------------------------------------------------------------
_TIER_MAPS = {}


def tag_tier(tag):
    """The tier (t1…t6) of a `{tier:t4 …}` / `{tier:t5-xhigh …}` tag; None for a rung tag or no tag."""
    m = re.match(r"^(t[1-6])(?:-[a-z]+)?$", str((tag or {}).get("tier") or ""))
    return m.group(1) if m else None


def tier_start(loop_dir, tier):
    """The rung a tier tag starts on (engine/tiers.py and the platform's tiers.conf); None without the engine."""
    try:
        lm._attempts_module()
        import tiers  # noqa: E402  (engine/ is on the path now)
        if loop_dir not in _TIER_MAPS:
            _TIER_MAPS[loop_dir] = tiers.load(loop_dir)
        return _TIER_MAPS[loop_dir].resolve(tier)["start"]
    except Exception:  # noqa: BLE001 - an older or partial install: the default rung
        return None


def ftier(tier, rung_text):
    """'t4 · opus · medium' for a tier-tagged step (§ 21.6), the rung text alone otherwise."""
    return "%s · %s" % (tier, rung_text) if tier else rung_text


def annotate(loop_dir, steps, recs, cal, drung, rw_map=None, rw_pending=False):
    """Adds planned rung, expected secs/tokens and the attempt totals of `recs` (one program) to each step;
    `rw` = its reading and working time (FEATURES § 17.4, lm.rw_level over `rw_map`: the sidecar or the
    web's cache)."""
    by_step = {}
    for r in recs:
        by_step.setdefault(r.get("step"), []).append(r)
    for st in steps:
        st["tier"] = tag_tier(st["tag"])          # FEATURES § 21.6: shown only for a tier-tagged step
        rung = st["tag"].get("rung") or (tier_start(loop_dir, st["tag"].get("tier")) if st["tier"] else None) or drung
        st["rung"] = rung
        rs = by_step.get(st["id"], [])
        first = rs[0] if rs else None
        if first and first.get("est_secs"):
            st["est_secs"], st["est_tokens"], st["est_src"] = first["est_secs"], first.get("est_tokens"), first.get("est_source") or "recorded"
        else:
            st["est_secs"], st["est_tokens"], st["est_src"] = lm.estimate(loop_dir, rung, st["tag"], cal)
        st["attempts"] = len([r for r in rs if r.get("outcome") not in NOT_ATTEMPTS])
        st["secs"] = sum(work_secs(r) for r in rs) if rs else None
        st["blocked_secs"] = sum(to_int(r.get("blocked_secs")) or 0 for r in rs if r.get("returned"))
        toks = [r.get("tokens_total") for r in rs if isinstance(r.get("tokens_total"), int)]
        st["tokens"] = sum(toks) if toks else None
        cs = lm.cost_sum(rs)  # engine/prices.cost_of (FEATURES § 20.2): the one cost definition
        st["cost"] = cs["usd"]
        if cs["partial"]:
            st["cost_priced"] = "%d of %d attempts priced" % (cs["priced"], cs["total"])
        st["tracked"] = bool(rs)
        tries = [r for r in rs if r.get("outcome") not in NOT_ATTEMPTS]
        st["rungs_tried"] = list(dict.fromkeys(r.get("rung") for r in tries if r.get("rung")))
        fin = [r for r in tries if r.get("outcome") in DONE_OUTCOMES]
        st["final_rung"] = (fin or tries)[-1].get("rung") if (fin or tries) else None
        st["base_context_median"] = base_ctx_median(rs)
        st["continues"] = sum(1 for r in rs if r.get("outcome") == "continue")
        st["verify"] = lm.verify_marks(rs)
        # FEATURES § 18.3 (4.7 S018): the loop guard's first trigger over the step's attempts (None: it never fired)
        st["guard"] = next((str(r["guard_trigger"]) for r in rs if r.get("guard_trigger")), None)
        st["rw"] = lm.rw_level(rs, rw_map, rw_pending)


def pace_of(steps):
    """(expected secs, actual secs, expected tokens, actual tokens) of the done steps that have metrics."""
    tracked = [s for s in steps if s["done"] and s["tracked"]]
    tok = [s for s in tracked if s["tokens"] is not None]
    return (sum(s["est_secs"] for s in tracked), sum(s["secs"] or 0 for s in tracked),
            sum((s["est_tokens"] or 0) for s in tok), sum(s["tokens"] for s in tok))


def archive_slug(d, program):
    return program or re.sub(r"^\d{8}-\d{4}-", "", os.path.basename(d))


def build_data(loop_dir, program, steps, archived, arch_dir, remaining, prefix, cal, drung, now, rw_map=None):
    """The whole build: archived programs sharing the prefix, the active program, every queued program."""
    if prefix is None:
        prefix = program.split("-", 1)[0] + "-" if program and "-" in program else ""
    progs = []
    arch = os.path.join(loop_dir, "archive")
    for name in sorted(os.listdir(arch)) if os.path.isdir(arch) else []:
        d = os.path.join(arch, name)
        if not os.path.isdir(d):
            continue
        slug, st = parse_tasks(os.path.join(d, "TASKS.md"))
        slug = archive_slug(d, slug)
        if not (d == arch_dir or (prefix and slug.startswith(prefix))):
            continue
        recs = [r for r in lm.load_records([os.path.join(d, "metrics.jsonl")]) if r.get("program") == slug]
        annotate(loop_dir, st, recs, cal, drung, rw_map)
        progs.append({"slug": slug, "state": "done", "steps": st})
    if not archived:
        progs.append({"slug": program, "state": "active", "steps": steps, "remaining": remaining})
    qdir = os.path.join(loop_dir, "queue")
    for name in sorted(os.listdir(qdir)) if os.path.isdir(qdir) else []:
        if not name.endswith(".md"):
            continue
        slug, st = parse_tasks(os.path.join(qdir, name))
        annotate(loop_dir, st, [], cal, drung)
        progs.append({"slug": slug or re.sub(r"^\d{14}-|\.md$", "", name), "state": "queued", "steps": st})
    secs_left = toks_left = 0
    e_s = a_s = e_t = a_t = 0
    rows = []
    for p in progs:
        st = p["steps"]
        left = [s for s in st if not s["done"] and not s.get("deferred")]
        if p.get("remaining"):
            ls, lt = p["remaining"]["expected_secs"], p["remaining"]["expected_tokens"]
        else:
            ls, lt = sum(s["est_secs"] for s in left), sum((s["est_tokens"] or 0) for s in left)
        secs_left += ls
        toks_left += lt
        a, b, c, e = pace_of(st)
        e_s, a_s, e_t, a_t = e_s + a, a_s + b, e_t + c, a_t + e
        rows.append({"slug": p["slug"], "state": p["state"], "steps_total": len(st),
                     "steps_done": sum(1 for s in st if s["done"]), "steps_deferred": sum(1 for s in st if s.get("deferred")),
                     "steps_left": len(left), "expected_secs_left": ls, "expected_tokens_left": lt,
                     "rw": lm.rw_merge(s.get("rw") for s in st)})
    pace = (e_s / a_s) if a_s else None
    tok_ratio = (a_t / e_t) if e_t else None
    proj = secs_left / pace if pace else secs_left
    count = lambda state: sum(1 for r in rows if r["state"] == state)
    return {
        "prefix": prefix, "programs": rows, "programs_done": count("done"), "programs_active": count("active"),
        "programs_queued": count("queued"), "programs_total": len(rows),
        "steps_done": sum(r["steps_done"] for r in rows), "steps_total": sum(r["steps_total"] for r in rows),
        "steps_deferred": sum(r["steps_deferred"] for r in rows), "steps_left": sum(r["steps_left"] for r in rows),
        "expected_secs_left": secs_left, "expected_tokens_left": toks_left, "pace": pace, "token_ratio": tok_ratio,
        "projected_secs_left": proj, "projected_tokens_left": toks_left * tok_ratio if tok_ratio else toks_left,
        "projected_finish": now + int(round(proj)) if secs_left else None,
        "rw": lm.rw_merge(r["rw"] for r in rows),
        "note": "Totals cover the steps written so far; steps inserted at run time (expansion, review follow-ups) make them grow.",
    }


def compute(program_arg=None, build=None):
    """collect() on this folder's loop (kept for callers of kit 3.5 and older)."""
    return collect(HERE, program_arg, build)


def _agent_conf():
    try:
        _a, agents = lm._attempts_module()
        return agents.load_conf()
    except Exception:  # noqa: BLE001  (a broken agents.conf never stops the status)
        return {}


def who_rows(loop_dir, program, recs, vrecs, now):
    """FEATURES § 19.4: {providers, accounts, people} row objects (§ 19.2 row sums with names) over the
    program's attempts RECS and verifier lines VRECS, grouped and priced by the overview engine
    (attempts.normalise, prices.cost_of), so the CLI and the web give the same figures. Empty lists without
    engine/overview.py (an older loop)."""
    if OV is None:
        return {"providers": [], "accounts": [], "people": [], "model_ids": {}}
    conf = _agent_conf()
    src = OV.Aggregate(loop_dir, None, conf)
    progs = {}
    try:
        progs = OV.people.programs(loop_dir)
    except Exception:  # noqa: BLE001
        pass
    meta = {}  # account -> {agents, providers}
    model_ids = {}  # rung -> set of model ids
    for r in sorted(list(recs) + list(vrecs), key=lambda x: num(x.get("ended")) or num(x.get("started"))):
        src.add(r, progs)
        n = AT.normalise(r, conf)
        m = meta.setdefault(n["account"], {"agents": set(), "providers": set()})
        m["agents"].add(n["agent"])
        m["providers"].add(n["provider"])
        if not r.get("kind") and n.get("model_id"):
            model_ids.setdefault(r.get("rung") or "?", set()).add(n["model_id"])
    state = os.environ.get("LOOP_WEB_STATE") or os.path.join(_w_kit_home(), "web", "state")
    try:
        pinfo = OV.people_info([loop_dir], state, None, None, project_only=True)
    except Exception:  # noqa: BLE001
        pinfo = {}
    f = {"since": None, "until": int(now) + OV.HOUR, "provider": "all"}
    t = OV.rows([(OV.LOCAL, "this", program, src)], [], pinfo, f)
    for a in t["accounts"]:
        m = meta.get(a["label"]) or {"agents": set(), "providers": set()}
        a["agent"] = ", ".join(sorted(m["agents"])) or None
        a["provider"] = ", ".join(sorted(m["providers"])) or None
        a.pop("server", None)
        a.pop("plan", None)
    mine = {a for a, i in pinfo.items() if program in ((i.get("programs") or {}).get("slugs") or ())}
    ppl = [p for p in t["people"] if p["attempts"] or p["cost_attempts"]
           or (p["actor"] in mine and p["actor"] != AT.UNKNOWN_ACTOR)]
    return {"providers": t["providers"], "accounts": t["accounts"], "people": ppl,
            "model_ids": {k: sorted(v) for k, v in model_ids.items()}}


def collect(loop_dir, program=None, build_prefix=None, now=None, runner_active=None, facts=None):
    """Every status figure of the loop in `loop_dir`: the dict `status.py --json` prints (None when there is
    no active or archived program). `program`: an archived program's slug; `build_prefix`: the build's
    program prefix (None = the active program's, "" = no archived program); `now`: the one timestamp every
    time figure uses. `runner_active` (bool) and `facts` (a status_facts dict) let a caller that already
    knows them skip the lib.sh calls."""
    program_arg, build = program, build_prefix
    now = int(time.time()) if now is None else int(now)
    tasks_path = os.path.join(loop_dir, "TASKS.md")
    metrics_paths = [os.path.join(loop_dir, "metrics.jsonl")]
    archived = False
    arch_dir = None
    program, steps = parse_tasks(tasks_path)
    if program_arg or not steps:
        arch = os.path.join(loop_dir, "archive")
        cands = sorted(d for d in (os.listdir(arch) if os.path.isdir(arch) else [])
                       if not program_arg or d.endswith("-" + program_arg))
        if not cands:
            return None
        d = arch_dir = os.path.join(arch, cands[-1])
        program, steps = parse_tasks(os.path.join(d, "TASKS.md"))
        program = program or program_arg or cands[-1]
        metrics_paths = [os.path.join(d, "metrics.jsonl")]
        archived = True
    all_hist = lm.load_records(lm.history_files(loop_dir))
    cal = lm.calibration(loop_dir, all_hist)
    recs = [r for r in lm.load_records(metrics_paths) if r.get("program") == program]
    drung = default_rung(loop_dir)
    order = ladder(loop_dir)
    rw_map = lm.load_sidecar(loop_dir)  # § 17.3: metrics line, then this platform's sidecar (no web cache here)

    annotate(loop_dir, steps, recs, cal, drung, rw_map)
    annotate_tests(loop_dir, None if archived else program, steps, recs)

    done = [s for s in steps if s["done"]]
    left = [s for s in steps if not s["done"] and not s.get("deferred")]  # deferred steps do not run
    tracked = [s for s in done if s["tracked"]]
    tot_est = sum(s["est_secs"] for s in steps) or 0
    done_est = sum(s["est_secs"] for s in done)
    t_est = sum(s["est_secs"] for s in tracked)
    t_act = sum(s["secs"] or 0 for s in tracked)
    tok_done = [s for s in tracked if s["tokens"] is not None]
    t_tok = sum(s["tokens"] for s in tok_done)
    t_tok_est = sum((s["est_tokens"] or 0) for s in tok_done)
    pace = (t_est / t_act) if t_act else None
    tok_ratio = (t_tok / t_tok_est) if t_tok_est else None

    # rung breakdown over every attempt of the program: every ladder rung in ladder order (zero rows
    # included), then any other rung seen in the records; each with the remaining part (unchecked steps
    # planned on that rung: tag or default rung)
    rungs = {k: {"attempts": 0, "done": 0, "secs": 0, "tokens": 0, "cost": 0.0} for k in order}
    for r in recs:
        k = r.get("rung") or "?"
        g = rungs.setdefault(k, {"attempts": 0, "done": 0, "secs": 0, "tokens": 0, "cost": 0.0})
        if r.get("outcome") not in NOT_ATTEMPTS:
            g["attempts"] += 1
        g["done"] += 1 if r.get("outcome") in DONE_OUTCOMES else 0
        g["secs"] += work_secs(r)
        g["tokens"] += num(r.get("tokens_total"))
        c = lm.cost_usd(r)
        g["cost"] += c or 0.0
        g["n_attempts"] = g.get("n_attempts", 0) + 1
        if c is not None:  # FEATURES § 6.7 / § 20.2: an attempt without a known cost shows "—" / "n/a", not $0
            g["priced"] = True
            g["n_priced"] = g.get("n_priced", 0) + 1
    # the verifier sessions (kind: verify, FEATURES § 2.5): tokens and cost in the totals and the per-rung
    # share under their own rung, never in attempts, time, pace or calibration
    vrecs = [r for r in lm.load_spend(metrics_paths) if r.get("kind") and r.get("program") == program]
    for r in vrecs:
        g = rungs.setdefault(r.get("rung") or "?", {"attempts": 0, "done": 0, "secs": 0, "tokens": 0, "cost": 0.0})
        g["tokens"] += num(r.get("tokens_total"))
        g["cost"] += lm.cost_usd(r) or 0.0
        g["priced"] = True
    verify_tokens = sum(num(r.get("tokens_total")) for r in vrecs)
    verify_cost = sum(lm.cost_usd(r) or 0.0 for r in vrecs)
    for k, g in rungs.items():
        g["base_context_median"] = base_ctx_median([r for r in recs if (r.get("rung") or "?") == k])
        g["agent"] = rung_agent(k)
        if g["attempts"] and not g.pop("priced", False):
            g["cost"] = None
        g.pop("priced", None)
        n_att, n_pri = g.pop("n_attempts", 0), g.pop("n_priced", 0)
        if g["cost"] is not None and n_pri < n_att:  # the § 17.4 `*` rule
            g["cost_priced"] = "%d of %d attempts priced" % (n_pri, n_att)
    tok_all = sum(g["tokens"] for g in rungs.values()) or 0
    cost_all = sum(g["cost"] or 0.0 for g in rungs.values()) or 0.0
    for s in left:
        rungs.setdefault(s["rung"], {"attempts": 0, "done": 0, "secs": 0, "tokens": 0, "cost": 0.0, "base_context_median": None,
                                     "agent": rung_agent(s["rung"])})
    left_tok_all = sum((s["est_tokens"] or 0) for s in left)
    who = who_rows(loop_dir, program, recs, vrecs, now)
    conf = _agent_conf() if AT is not None else {}
    counted, fin = {}, {}
    for r in sorted(recs, key=lambda x: num(x.get("ended")) or num(x.get("started"))):
        sk = r.get("step")
        if r.get("outcome") not in NOT_COUNTED:
            counted[sk] = counted.get(sk, 0) + 1
        if r.get("outcome") in DONE_OUTCOMES:
            f = fin.setdefault(r.get("rung") or "?", [0, 0])
            f[0] += 1
            f[1] += 1 if counted.get(sk, 0) > 1 else 0
    for k, g in rungs.items():
        ident = AT.identity(k, conf) if AT is not None else {"provider": rung_agent(k), "model": k, "effort": None}
        g["provider"], g["model"], g["effort"] = ident["provider"], ident["model"], ident["effort"]
        g["model_ids"] = who["model_ids"].get(k, [])
        mine = [r for r in recs if (r.get("rung") or "?") == k]
        g["counted"] = sum(1 for r in mine if r.get("outcome") not in NOT_COUNTED)
        g["finished"] = sum(1 for r in mine if r.get("outcome") in DONE_OUTCOMES)
        g["steps"], g["retried_steps"] = fin.get(k, [0, 0])
        g["success_rate"] = (g["finished"] / g["counted"]) if g["counted"] else None
        g["retry_rate"] = (g["retried_steps"] / g["steps"]) if g["steps"] else None
        g["pct_tokens"] = (g["tokens"] / tok_all) if tok_all else None
        g["pct_cost"] = (g["cost"] / cost_all) if cost_all and g["cost"] is not None else None
        g["rw"] = lm.rw_level([r for r in recs if (r.get("rung") or "?") == k], rw_map)
        mine = [s for s in left if s["rung"] == k]
        etok = sum((s["est_tokens"] or 0) for s in mine)
        g["remaining"] = {"steps": len(mine), "expected_secs": sum(s["est_secs"] or 0 for s in mine),
                          "expected_tokens": etok, "pct_tokens": (etok / left_tok_all) if left_tok_all else 0}

    # one row per finished step (done or deferred) in file order
    def ratio(a, b):
        return (a / b) if a and b else None
    done_steps = [{
        "id": s["id"], "topic": s["section"], "title": s["full_title"], "name": s["name"], "rung": s["final_rung"],
        "tier": s.get("tier"),
        "rungs_tried": s["rungs_tried"], "attempts": s["attempts"], "secs": s["secs"], "est_secs": s["est_secs"],
        "pace": ratio(s["est_secs"], s["secs"]), "tokens": s["tokens"], "est_tokens": s["est_tokens"],
        "token_ratio": ratio(s["tokens"], s["est_tokens"]), "cost": s["cost"],
        "cost_priced": s.get("cost_priced"),
        "base_context_median": s["base_context_median"], "continues": s["continues"],
        "outcome": "done" if s["done"] else "deferred", "blocked_secs": s.get("blocked_secs") or 0,
        "verify": s.get("verify") or "", "rw": s["rw"], "tests": s.get("tests"), "tests_from": s.get("tests_from"),
        "guard": s.get("guard")}
        for s in steps if s["done"] or s.get("deferred")]

    retries = sum(1 for r in recs if r.get("outcome") in lm.RETRY_OUTCOMES)
    continues = sum(1 for r in recs if r.get("outcome") == "continue")
    # an escalation = an attempt run higher on the ladder than its planned rung (the tag; one rung below it
    # for a rung-trial shifted step, so the retry back on the tag counts); waits (limit, env fault) and the
    # Fable fallback's resumed session (resumed=1, counted under Fable fallbacks) are not attempts of their own

    def escalated(r):
        rung, base = r.get("rung"), r.get("base_rung")
        if not rung or not base:
            return False
        if rung not in order or base not in order:
            return rung != base
        planned = order.index(base)
        if r.get("trial_arm") == "shifted":
            planned -= 1
        return order.index(rung) > planned
    escalations = sum(1 for r in recs if escalated(r) and r.get("outcome") not in NOT_ATTEMPTS
                      and str(r.get("resumed") or "0") != "1")
    fable_fb = sum(1 for r in recs if r.get("outcome") == "limit_fable")
    waits = [r for r in recs if r.get("outcome") == "limit"]
    wait_secs = sum(num(r.get("wait_secs")) for r in waits)
    env_faults = sum(1 for r in recs if r.get("outcome") == "env_fault")
    busy_secs = sum(work_secs(r) for r in recs)

    # current attempt
    cur = None
    probe = globals()["runner_active"]  # the module function; the argument of the same name overrides it
    active = False if archived else (bool(runner_active) if runner_active is not None else probe(loop_dir))
    # a leftover .state/current without a runner is an interrupted attempt, not a running step;
    # parallel mode (FEATURES § 5.7): one entry per running worker, `current` = the oldest (as .state/current)
    def attempt(cur_kv):
        sid = cur_kv.get("step")
        st = next((s for s in steps if s["id"] == sid), None)
        started = to_int(cur_kv.get("started"))
        elapsed = now - started if started else None
        est = st["est_secs"] if st else None
        cur = {"id": sid, "title": st["title"] if st else "", "section": st["section"] if st else "",
               "rung": cur_kv.get("rung"), "base_rung": cur_kv.get("base_rung"), "attempt": cur_kv.get("attempt"),
               "tier": cur_kv.get("tier") or (st.get("tier") if st else None),
               "resumed": cur_kv.get("resumed") == "1", "started": started, "elapsed": elapsed, "est_secs": est,
               "est_tokens": st["est_tokens"] if st else None, "est_src": st["est_src"] if st else None,
               "prior_secs": st["secs"] if st else None, "prior_tokens": st["tokens"] if st else None,
               "topic": st["section"] if st else "", "full_title": st["full_title"] if st else "",
               "name": st["name"] if st else "",
               "continues": continues_of(loop_dir, program, sid), "max_continues": max_continues(loop_dir)}
        if cur_kv.get("worker"):
            cur["worker"] = cur_kv["worker"]
        if cur_kv.get("skip_ahead") == "1":   # § 14.7: an attempt picked past blocked steps
            cur["skip_ahead"] = [x for x in (cur_kv.get("blocked") or "").replace(",", " ").split() if x]
        cur["agent"] = cur_kv.get("agent") or rung_agent(cur["rung"])  # FEATURES § 6.7: absent = claude
        cur["fallback"] = cur_kv.get("fallback") in ("1", "true")
        tried = list(st["rungs_tried"]) if st else []
        if cur["rung"] and cur["rung"] not in tried:
            tried.append(cur["rung"])
        cur["rungs_tried"] = tried
        # tokens of the running attempt so far, from its stream-json output (gone or half-written → 0)
        live = lm.live_usage(cur_kv["out"]) if cur_kv.get("out") else None
        cur["tokens_so_far"] = live["totals"]["total"] if live else None
        cur["models_so_far"] = live["models"] if live else []
        cur["pct_expected_tokens"] = (cur["tokens_so_far"] / cur["est_tokens"]) if live and cur["est_tokens"] else None
        # this attempt projected at the program's time pace and token ratio, from its start
        cur["projected_secs"] = (est / pace if pace else est) if est else None
        cur["projected_tokens"] = (cur["est_tokens"] * tok_ratio if tok_ratio else cur["est_tokens"]) if cur["est_tokens"] else None
        cur["projected_end"] = max(started + int(round(cur["projected_secs"])), now) if started and cur["projected_secs"] else None
        cur["projected_rest_secs"] = (cur["projected_end"] - now) if cur["projected_end"] else None
        return cur
    running = [attempt(kv) for kv in (running_kvs(loop_dir) if active else []) if kv.get("program") == program]
    cur = running[0] if running else None
    run_ids = {c["id"] for c in running}
    facts = status_facts(loop_dir) if facts is None else facts
    wait = None if archived or cur else facts.get("waiting")
    ctl = controls_facts(loop_dir, None if archived else program, wait)
    # an epoch (dashboard.at(), app.js): .state/wait's until (kit 3.7: every wait kind writes it), else None
    waiting_until = (ctl["wait"] or {}).get("until") if wait else None
    interrupted = None if archived or "interrupted" not in facts else facts["interrupted"].split()[0]
    deferred_ids = [s["id"] for s in steps if s.get("deferred")]
    pdata = None if archived else problems_of(loop_dir, now)
    labels = PR.step_labels(pdata) if pdata else {}
    first_ready = None
    if pdata and PR.alarming(pdata):   # the step the runner will really run next (§ 14.3): the first ready one
        try:
            g = PR.deps.Graph(open(tasks_path, encoding="utf-8").read())
            ready = g.ready(blocked=PR.blocked_ids(pdata), running=list(run_ids))
            first_ready = ready[0] if ready else None
        except (OSError, ValueError):
            first_ready = None
    queue_m = re.match(r"\d+", facts.get("owner queue", ""))

    # remaining: the steps after the current one in full, plus the current step's rest (expected: its
    # expected time / tokens minus what it used so far; projected: its projection minus the same)
    others = [s for s in left if s["id"] not in run_ids]
    o_est = sum(s["est_secs"] for s in others)
    o_tok = sum((s["est_tokens"] or 0) for s in others)
    rem_est, rem_tok = o_est, o_tok
    rem_proj = o_est / pace if pace else o_est
    rem_tok_proj = o_tok * tok_ratio if tok_ratio else o_tok
    for c in running:
        c_st = next((s for s in left if s["id"] == c["id"]), None)
        if not c_st:
            continue
        so_far = c["tokens_so_far"] or 0
        rem_est += max(c_st["est_secs"] - (c["elapsed"] or 0), 0)
        rem_tok += max((c_st["est_tokens"] or 0) - so_far, 0)
        rem_proj += c["projected_rest_secs"] or 0
        rem_tok_proj += max((c["projected_tokens"] or 0) - so_far, 0)
    tot_tok = sum((s["est_tokens"] or 0) for s in steps)
    remaining = {
        "steps": len(left), "pct_steps": (len(left) / len(steps)) if steps else None,
        "expected_secs": rem_est, "pct_expected_secs": (rem_est / tot_est) if tot_est else None,
        "expected_tokens": rem_tok, "pct_expected_tokens": (rem_tok / tot_tok) if tot_tok else None,
        "projected_secs": rem_proj, "projected_tokens": rem_tok_proj,
        "projected_finish": now + int(round(rem_proj)) if left else None,
        "by_rung": {k: g["remaining"] for k, g in rungs.items()},
    }
    wait_ratio = (wait_secs / busy_secs) if busy_secs else 0.0
    left_rungs = {}
    for s in left:
        left_rungs[s["rung"]] = left_rungs.get(s["rung"], 0) + 1
    nexts = [s for s in left if s["id"] not in run_ids]
    if first_ready:
        nexts = [s for s in nexts if s["id"] == first_ready] + [s for s in nexts if s["id"] != first_ready]
    srcs = sorted({s["est_src"].split("(")[0].split("+")[0] for s in steps if s.get("est_src")})

    out = {
        "program": program, "archived": archived, "runner_active": active, "waiting_until": waiting_until,
        "wait": wait, "controls": ctl, "stop_flag": facts.get("stop flag") == "set", "autostart": facts.get("autostart", "unknown"),
        "tests_reduced": tests_reduced(tests_values(loop_dir, ctl)),
        "deferred_count": len(deferred_ids), "deferred_ids": deferred_ids,
        "owner_queue_lines": int(queue_m.group()) if queue_m else 0, "interrupted": interrupted,
        "generated": now, "steps_total": len(steps), "steps_done": len(done),
        "progress_steps": (len(done) / len(steps)) if steps else None,
        "progress_time": (done_est / tot_est) if tot_est else None,
        "done_actual_secs": t_act if tracked else None, "done_expected_secs": t_est if tracked else None,
        "done_expected_secs_all": done_est, "pace": pace,
        "done_tokens": t_tok if tok_done else None, "done_tokens_expected": t_tok_est if tok_done else None,
        "token_ratio": tok_ratio, "pace_pct": ((pace - 1) * 100) if pace else None,
        "pace_text": pace_text(pace), "tokens_pct": ((tok_ratio - 1) * 100) if tok_ratio else None,
        "tokens_text": token_text(tok_ratio), "done_steps": done_steps, "ladder": order, "done_cost": sum(s["cost"] or 0 for s in tracked) if tracked else None,
        "untracked_done": len(done) - len(tracked), "retries": retries, "continues": continues, "escalations": escalations,
        "fable_fallbacks": fable_fb, "limit_waits": len(waits), "limit_wait_secs": wait_secs,
        "env_faults": env_faults,
        "rungs": rungs, "tokens_all": tok_all, "cost_all": cost_all,
        "providers": who["providers"], "accounts": who["accounts"], "people": who["people"],
        "done_rw": lm.rw_merge(s["rw"] for s in done),
        "verify_sessions": len(vrecs), "verify_tokens": verify_tokens, "verify_cost": verify_cost,
        "current": cur, "running": running, "remaining_steps": len(left), "remaining_expected_secs": max(rem_est, 0),
        "remaining_projected_secs": max(rem_proj, 0), "remaining_expected_tokens": rem_tok,
        "remaining_projected_tokens": rem_tok_proj,
        "eta_busy": remaining["projected_finish"],
        "eta_wall": now + int(max(rem_proj, 0) * (1 + wait_ratio)) if left else None,
        "wait_ratio": wait_ratio, "remaining_by_rung": left_rungs,
        "next_steps": [{"id": s["id"], "rung": s["rung"], "est_secs": s["est_secs"], "title": s["title"],
                        "full_title": s["full_title"], "name": s["name"], "tests": s.get("tests")}
                       for s in nexts][:5],
        "remaining_list": [dict({"id": s["id"], "rung": s["rung"], "est_secs": s["est_secs"], "est_tokens": s["est_tokens"],
                                 "name": s["name"], "section": s["section"], "tests": s.get("tests"),
                                 "tests_from": s.get("tests_from")},
                                **({"labels": labels[s["id"]]} if labels.get(s["id"]) else {}))
                           for s in left if s["id"] not in run_ids],
        "estimate_sources": srcs, "remaining": remaining,
        "build": build_data(loop_dir, program, steps, archived, arch_dir, remaining, build, cal, drung, now, rw_map),
        "quality": lm.quality_table(loop_dir, order),
        "trial": lm.trial_table(loop_dir),
        "problems": PR.public(pdata) if pdata else [],
        "gates_line": PR.gates_line(pdata) if pdata and hasattr(PR, "gates_line") else "",
        "blocked_secs": sum(s.get("blocked_secs") or 0 for s in steps),
        "brief": None if archived else brief_of(loop_dir, ctl),
    }
    if out["problems"]:
        out["problems_tz"] = _conf(loop_dir, "LOOP_TZ") or ""
    return out


# ---- rendering --------------------------------------------------------------------------------------
def pace_text(p):
    if p is None:
        return "n/a (no finished step with metrics yet)"
    d = (p - 1) * 100
    if abs(d) < 0.5:
        return "%.2fx (on expected pace)" % p
    return "%.2fx (%.0f%% %s than expected)" % (p, abs(d), "faster" if d > 0 else "slower")


def token_text(r):
    if r is None:
        return "n/a"
    d = (r - 1) * 100
    if abs(d) < 0.5:
        return "%.0f%% of expected (on expected)" % (r * 100)
    return "%.0f%% of expected (%.0f%% %s expected)" % (r * 100, abs(d), "under" if d < 0 else "over")


def cell(v):
    """A table cell: a "|" in a title or topic must not split the row."""
    return str(v).replace("|", "\\|")


def rung_agent(r):
    """The agent of a full rung ('codex:gpt-6.2' -> 'codex'), 'claude' without a prefix."""
    if _rung_agent:
        return _rung_agent(r)
    a, sep, _ = str(r or "").partition(":")
    return a if sep and a else "claude"


def frung(r):
    """A rung as shown: 'opus-high' -> 'opus · high' (3.x); an agent rung keeps its prefix (FEATURES § 6.7)."""
    if _rung_label and r:
        return _rung_label(r)
    return r.replace("-", " · ") if r else "—"


def frungs(rs):
    return ", ".join(frung(r) for r in rs) or "—"


def fratio(x):
    return "n/a" if x is None else "%.2fx" % x


RW_NOTE = "* some attempts have no transcript; the sum covers the others"


def _rw_star(lvl, timed):
    n = lvl.get("attempts") or 0
    return "*" if n and (lvl.get("rw_timed" if timed else "rw_attempts") or 0) < n else ""


def frw_pair(lvl, a, b, timed, fa=None, fb=None):
    """"3m · 9m" of two § 17.4 level fields ("n/a" when unknown, "*" when some attempts lack them)"""
    fa = fa or (fdur if timed else ftok)
    fb = fb or fa
    if not lvl or lvl.get(a) is None or lvl.get(b) is None:
        return "n/a"
    return "%s · %s%s" % (fa(lvl[a]), fb(lvl[b]), _rw_star(lvl, timed))


def frw_one(lvl, a, timed):
    if not lvl or lvl.get(a) is None:
        return "n/a"
    return "%s%s" % ((fdur if timed else ftok)(lvl[a]), _rw_star(lvl, timed))


def frw_pct(lvl):
    """"25 · 22": the reading share by time · by tokens, in percent"""
    t, k = (lvl or {}).get("read_pct_time"), (lvl or {}).get("read_pct_tokens")
    if t is None and k is None:
        return "n/a"
    f = lambda x: "n/a" if x is None else "%d" % round(100 * x)  # noqa: E731
    return "%s · %s%s" % (f(t), f(k), _rw_star(lvl, False) or _rw_star(lvl, True))


def rw_note(out, rows, cols):
    """the "*" explanation once under a table whose reading/working columns COLS hold a partial sum"""
    if any(str(r[c]).endswith("*") for r in rows for c in cols):
        out.append("")
        out.append(RW_NOTE)


def rw_rows(lvl):
    """the four Done / Build rows of § 17.5"""
    return [["Reading · working time", frw_pair(lvl, "read_secs", "work_secs", True)],
            ["Reading · working tokens", frw_pair(lvl, "read_tokens", "work_tokens", False)],
            ["Read % (time · tokens)", frw_pct(lvl)],
            ["Orientation (time · tokens)", frw_pair(lvl, "orient_secs", "orient_tokens", True, fdur, ftok)]]


def table(out, heads, rows):
    out.append("| %s |" % " | ".join(heads))
    out.append("|" + "---|" * len(heads))
    out.extend("| %s |" % " | ".join(cell(v) for v in r) for r in rows)


def section(out, name):
    out.append("")
    out.append("**%s**" % name)
    out.append("")


def render_build(out, d):
    b = d["build"]
    if b["programs_total"] <= 1:
        return
    section(out, "Build")
    if not b["steps_left"]:
        fin = "done"
    else:
        fin = utc(b["projected_finish"]) if b["projected_finish"] else "n/a"
        fin += " (runner not running)" if not d["runner_active"] else ""
    table(out, ["Build", "Value"], [
        ["Programs: done · active · queued · total", "%d · %d · %d · %d" % (
            b["programs_done"], b["programs_active"], b["programs_queued"], b["programs_total"])],
        ["Steps done", "%d / %d (%s)" % (b["steps_done"], b["steps_total"],
                                         fpct(b["steps_done"] / b["steps_total"] if b["steps_total"] else None))],
        ["Steps left · deferred", "%d · %d" % (b["steps_left"], b["steps_deferred"])],
        ["Expected time left", fdur(b["expected_secs_left"])],
        ["Projected time left at the build's pace", fdur(b["projected_secs_left"])],
        ["Build pace (expected ÷ actual)", pace_text(b["pace"])],
        ["Build tokens vs expected", token_text(b["token_ratio"])],
        ["Expected tokens left", ftok(b["expected_tokens_left"])],
        ["Projected tokens left", ftok(b["projected_tokens_left"])],
        ["Projected finish", fin],
    ] + rw_rows(b.get("rw")))
    rw_note(out, rw_rows(b.get("rw")), [1])
    out.append("")
    prows = [[p["slug"], p["state"], "%d / %d" % (p["steps_done"], p["steps_total"]), p["steps_left"], p["steps_deferred"],
              fdur(p["expected_secs_left"]), ftok(p["expected_tokens_left"]), frw_pct(p.get("rw"))] for p in b["programs"]]
    table(out, ["Program", "State", "Steps done", "Left", "Deferred", "Expected time left", "Expected tokens left",
                "Read %"], prows)
    rw_note(out, prows, [7])
    out.append("")
    scope = "archived programs starting with `%s`, " % b["prefix"] if b["prefix"] else ""
    out.append("Build = %sthe active program and every queued program. %s" % (scope, b["note"]))


def render_done(out, d):
    section(out, "Done")
    rows = [
        ["Steps done", "%d / %d (%s)" % (d["steps_done"], d["steps_total"], fpct(d["progress_steps"]))],
        ["Progress by expected time", "%s (done steps counted at their expected time)" % fpct(d["progress_time"])],
        ["Done steps: actual time", fdur(d["done_actual_secs"])],
        ["Done steps: expected time", fdur(d["done_expected_secs"])],
        ["Pace (expected ÷ actual)", pace_text(d["pace"])],
        ["Done steps: tokens", "%s (cost %s)" % (ftok(d["done_tokens"]), fcost(d["done_cost"]))],
    ] + rw_rows(d.get("done_rw")) + [
        ["Done steps: expected tokens", ftok(d["done_tokens_expected"])],
        ["Tokens vs expected", token_text(d["token_ratio"])],
        ["Retries · escalations · Fable fallbacks", "%d · %d · %d%s" % (d["retries"], d["escalations"], d["fable_fallbacks"],
                                                                         ", %d continues" % d["continues"] if d["continues"] else "")],
        ["Usage-limit waits", "%d (%s)" % (d["limit_waits"], fdur(d["limit_wait_secs"]))],
    ] + ([["Blocked time", fdur(d["blocked_secs"])]] if d.get("blocked_secs") else []) + [
        ["Environment-fault waits", "%d" % d["env_faults"]],
        ["Stop flag", "set" if d["stop_flag"] else "not set"],
        ["Autostart", d["autostart"]],
        ["Deferred steps", "%d%s" % (d["deferred_count"],
                                     " (%s)" % " ".join(d["deferred_ids"]) if d["deferred_ids"] else "")],
    ]
    if d["wait"]:
        rows.append(["Waiting", d["wait"]])
    rows.append(["Owner queue", "%d line(s)" % d["owner_queue_lines"]])
    if d.get("tests_reduced"):
        rows.append(["Tests", "⚠ " + d["tests_reduced"]])   # amber note (§ 6n); a table cell has no colour
    for line in controls_lines(d.get("controls") or {}):
        k, _, v = line.partition(": ")
        rows.append(["Controls" if k == "controls" else k[:1].upper() + k[1:], line if k == "controls" else v])
    if d["interrupted"]:
        rows.append(["Interrupted", "%s (resumes on the next start)" % d["interrupted"]])
    if d["untracked_done"]:
        rows.append(["Done steps without metrics", "%d (finished before kit 2.0 metrics; counted in steps, "
                     "not in time/token ratios)" % d["untracked_done"]])
    table(out, ["Progress", "Value"], rows)
    rw_note(out, rw_rows(d.get("done_rw")), [1])


def frate(a, b):
    return fpct(a / b) if b else "n/a"


def fcost_row(r):
    """A § 19.2 row's cost: "n/a" when no attempt is priced, "*" when only some are."""
    c = r.get("cost_usd")
    if c is None:
        return "n/a"
    return fcost(c) + ("*" if (r.get("cost_priced") or 0) < (r.get("cost_attempts") or 0) else "")


def fread(r):
    return frw_pct(r.get("rw"))


def render_done_by_provider(out, d):
    if not d.get("providers"):
        return
    section(out, "Done by provider")
    rows = [[cell(r.get("name") or r["provider"]), r["attempts"], r["steps"], frate(r["finished"], r["counted"]),
             frate(r["retried_steps"], r["steps"]), fdur(r["secs"]), ftok(r["tokens"]), fcost_row(r), fread(r)]
            for r in d["providers"]]
    table(out, ["Provider", "Attempts", "Steps", "Success %", "Retry %", "Time", "Tokens", "Cost", "Read %"], rows)


def render_done_by_rung(out, d):
    section(out, "Done by provider · model · effort")
    rows = [[g.get("provider") or rung_agent(k), frung(k), g["attempts"], g["done"],
             frate(g.get("finished") or 0, g.get("counted") or 0), frate(g.get("retried_steps") or 0, g.get("steps") or 0),
             fdur(g["secs"]), ftok(g["tokens"]), fpct(g["pct_tokens"]),
             "—" if g["cost"] is None else fcost(g["cost"]) + ("*" if g.get("cost_priced") else ""), fpct(g["pct_cost"]), fctx(g.get("base_context_median")),
             frw_one(g.get("rw"), "read_secs", True), frw_one(g.get("rw"), "work_secs", True), frw_pct(g.get("rw"))]
            for k, g in d["rungs"].items()]
    table(out, ["Provider", "Model · effort", "Attempts", "Steps done", "Success %", "Retry %", "Time", "Tokens", "% tokens",
                "Cost", "% cost", "Base ctx", "Reading", "Working", "Read %"], rows)
    rw_note(out, rows, [12, 13, 14])


def render_done_by_account(out, d):
    if not d.get("accounts"):
        return
    section(out, "Done by account")
    rows = []
    for r in d["accounts"]:
        label = r["label"]
        if r.get("agent") and r["agent"] != "claude":
            label = "%s (%s)" % (label, r["agent"])
        rows.append([cell(label), cell(r.get("provider") or "n/a"), r["attempts"], r["steps"],
                     frate(r["finished"], r["counted"]), frate(r["retried_steps"], r["steps"]), fdur(r["secs"]),
                     ftok(r["tokens"]), fcost_row(r), fread(r)])
    table(out, ["Account", "Provider", "Attempts", "Steps", "Success %", "Retry %", "Time", "Tokens", "Cost", "Read %"],
          rows)


def render_done_by_person(out, d):
    if not d.get("people"):
        return
    section(out, "Done by person")
    rows = [[cell(r["name"]), (r.get("programs") or {}).get("count", 0), r["attempts"], r["steps"], fdur(r["secs"]),
             ftok(r["tokens"]), fcost_row(r), sum((r.get("controls") or {}).values())] for r in d["people"]]
    table(out, ["Person", "Programs", "Attempts", "Steps", "Time", "Tokens", "Cost", "Controls"], rows)


HOW_WIDTH = 60  # the "How it went" cell: verdict and top reason, cut to fit


def how_text(h):
    """The Done steps cell: "late ×2.4 — 33 min running the full self-test …", cut at HOW_WIDTH."""
    if not h:
        return "—"
    t = h["text"] + (" — " + h["top"] if h.get("top") else "")
    return t if len(t) <= HOW_WIDTH else t[:HOW_WIDTH - 1].rstrip() + "…"


def attach_reports(loop_dir, d, ids=None):
    """OWNER-UX § 6f.1 CLI (4.5 S009d): each finished step row (only IDS when given) gets `report` (the whole
    step_report) and `how` (its summary, the table cell). Read only; a report that cannot be built leaves no key."""
    if SRP is None or not d.get("program"):
        return
    rows = [x for x in d.get("done_steps") or [] if ids is None or x["id"] in ids]
    if not rows:
        return
    try:
        arch = SRP.archive_dir(loop_dir, d["program"]) if d.get("archived") else None
        reps = SRP.reports(loop_dir, d["program"], [x["id"] for x in rows], arch=arch)
    except Exception:  # noqa: BLE001  (a broken report never breaks the status table)
        return
    for x in rows:
        r = reps.get(x["id"])
        if r:
            x["report"] = r
            x["how"] = SRP.summary(r)


def report_main(loop_dir, prog, step, as_json):
    """`status.py --report <id>`: the step's whole report as plain text (or JSON). Exit 1 when the step is in
    neither the program's tasks nor its metrics, or the loop has no step_report engine (kit older than 4.5)."""
    if SRP is None:
        print("status.py --report needs kit 4.5 (loop/engine/step_report.py is missing).")
        return 1
    program, steps = parse_tasks(os.path.join(loop_dir, "TASKS.md"))
    arch = None
    if prog and prog != program or not steps:
        arch = SRP.archive_dir(loop_dir, prog) if prog else None
        if arch is None and not prog:
            a = os.path.join(loop_dir, "archive")
            cands = sorted(x for x in (os.listdir(a) if os.path.isdir(a) else [])
                           if os.path.isdir(os.path.join(a, x)))
            arch = os.path.join(a, cands[-1]) if cands else None
        if arch is None:
            print("No program %sin %s." % (prog + " " if prog else "", loop_dir))
            return 1
        program, steps = parse_tasks(os.path.join(str(arch), "TASKS.md"))
        program = program or prog or archive_slug(str(arch), None)
    r = SRP.report(loop_dir, program, step, arch=arch)
    if step not in {s["id"] for s in steps} and not r["attempts"]:
        print("No step %s in program %s." % (step, program))
        return 1
    if as_json:
        print(json.dumps(r, ensure_ascii=False, indent=1, default=str))
    else:
        sys.stdout.write(SRP.render_text(r))
    return 0


def render_done_steps(out, d, all_steps):
    section(out, "Done steps")
    rows = d["done_steps"]
    if not rows:
        out.append("No finished step yet.")
        return
    shown = rows if all_steps else rows[-DONE_ROWS:]
    trows = [[x["id"], x["topic"] or "—", x["name"] or "—", ftier(x.get("tier"), frung(x["rung"])), frungs(x["rungs_tried"]), x["attempts"],
              ftime_blocked(x["secs"], x.get("blocked_secs")), fdur(x["est_secs"]), fratio(x["pace"]), ftok(x["tokens"]),
              frw_pair(x.get("rw"), "read_secs", "work_secs", True), frw_pair(x.get("rw"), "read_tokens", "work_tokens", False),
              frw_pct(x.get("rw")), ftok(x["est_tokens"]),
              fpct(x["token_ratio"], 0), fcost(x["cost"]) + ("*" if x.get("cost_priced") else ""), fctx(x.get("base_context_median")),
              x.get("tests") or "—",
              x["outcome"] + (" " + x["verify"] if x.get("verify") else "")
              + (" guard " + x["guard"] if x.get("guard") else "")] for x in shown]
    hows = any("how" in x for x in shown)
    if hows:
        for r, x in zip(trows, shown):
            r.append(how_text(x.get("how")))
    table(out, ["Step", "Topic", "Title", "Model · effort", "Rungs tried", "Attempts", "Time", "Expected", "Pace",
                "Tokens", "Read · work", "Read · work tok.", "Read %", "Expected tokens", "% of expected", "Cost",
                "Base ctx", "Tests", "Outcome"] + (["How it went"] if hows else []), trows)
    rw_note(out, trows, [10, 11, 12])
    if hows:
        out.append("")
        out.append("How it went: the verdict against the expected time and the top reason; "
                   "`status.py --report <id>` prints the whole report.")
    if len(shown) < len(rows):
        out.append("")
        out.append("Showing the last %d of %d done or deferred steps; --all-steps prints every row." % (len(shown), len(rows)))


def render_running(out, d):
    """Parallel mode (FEATURES § 5.7): "Running steps", one row per worker, each with its own clock."""
    section(out, "Running steps")
    rows = []
    for c in d["running"]:
        rung = frung(c["rung"]) + ("" if c["rung"] == c["base_rung"] else " (planned %s)" % frung(c["base_rung"]))
        rows.append([c.get("worker") or "—", c["id"], c["topic"] or "—", c["name"] or "—", rung, c["attempt"],
                     time.strftime("%H:%M UTC", time.gmtime(c["started"])) if c["started"] else "n/a",
                     fdur(c["elapsed"]), fdur(c["est_secs"]),
                     fpct((c["elapsed"] or 0) / c["est_secs"] if c["est_secs"] else None, 0),
                     ftok(c["tokens_so_far"]), utc(c["projected_end"]) if c["projected_end"] else "n/a"])
    table(out, ["Worker", "Step", "Topic", "Title", "Model · effort", "Attempt", "Started", "Elapsed",
                "Expected time", "% of expected", "Tokens so far", "Projected end"], rows)


def render_current(out, d):
    if len(d.get("running") or []) > 1:
        return render_running(out, d)
    section(out, "Current step")
    c = d["current"]
    if not c:
        out.append("No step is running%s." % (" (waiting: %s)" % d["wait"] if d["wait"] else ""))
        return
    rung = ftier(c.get("tier"), frung(c["rung"]))
    if c["rung"] != c["base_rung"]:
        rung += " (planned %s)" % frung(c["base_rung"])
    rung += ", attempt %s%s" % (c["attempt"], ", resumed" if c["resumed"] else "")
    if "skip_ahead" in c:
        rung += ", skip ahead%s" % (" (%s blocked)" % ", ".join(c["skip_ahead"]) if c["skip_ahead"] else "")
    if c.get("continues"):
        rung += ", continue %s/%s" % (c["continues"], c["max_continues"])
    started = time.strftime("%H:%M UTC", time.gmtime(c["started"])) if c["started"] else "n/a"
    table(out, ["Step", "Topic", "Title", "Model · effort", "Started", "Elapsed", "Expected time", "% of expected",
                "Expected tokens"], [
        [c["id"], c["topic"] or "—", c["name"] or "—", rung, started, fdur(c["elapsed"]), fdur(c["est_secs"]),
         fpct((c["elapsed"] or 0) / c["est_secs"] if c["est_secs"] else None, 0), ftok(c["est_tokens"])]])
    out.append("")
    table(out, ["Tokens so far", "% of expected tokens", "Rungs tried", "Models so far", "Projected time",
                "Projected tokens", "Projected time left", "Projected end"], [
        [ftok(c["tokens_so_far"]), fpct(c["pct_expected_tokens"]), frungs(c["rungs_tried"]),
         ", ".join(c["models_so_far"]) or "—", fdur(c["projected_secs"]), ftok(c["projected_tokens"]),
         fdur(c["projected_rest_secs"]), utc(c["projected_end"]) if c["projected_end"] else "n/a"]])
    if c["prior_secs"]:
        out.append("")
        out.append("Earlier attempts at this step: %s, %s tokens." % (fdur(c["prior_secs"]), ftok(c["prior_tokens"])))


def render_remaining(out, d):
    section(out, "Remaining")
    r = d["remaining"]
    if not r["steps"]:
        fin = "done"
    elif d["archived"]:
        fin = "not scheduled (archived)"
    elif d["eta_wall"] - d["eta_busy"] >= 60:
        fin = "%s without waits; %s with usage-limit waits at the program's rate so far" % (utc(d["eta_busy"]), utc(d["eta_wall"]))
    else:
        fin = utc(d["eta_busy"]) + (" (runner not running)" if not d["runner_active"] else "")
    table(out, ["Steps left", "% of steps", "Expected time", "% of expected time", "Projected time at current pace",
                "Expected tokens", "% of expected tokens", "Projected tokens", "Projected finish"], [
        [r["steps"], fpct(r["pct_steps"]), fdur(r["expected_secs"]), fpct(r["pct_expected_secs"]),
         fdur(r["projected_secs"]), ftok(r["expected_tokens"]), fpct(r["pct_expected_tokens"]),
         ftok(r["projected_tokens"]), fin]])
    if d["next_steps"]:
        out.append("")
        out.append("Next: " + "; ".join("%s (%s, ~%s%s) %s" % (s["id"], frung(s["rung"]), fdur(s["est_secs"]),
                                                            ", " + ftests(s) if s.get("tests") else "", s["name"])
                                         for s in d["next_steps"][:3]))


def render_remaining_by_rung(out, d):
    section(out, "Remaining by model · effort")
    table(out, ["Model · effort", "Steps left", "Expected time", "Expected tokens", "% of remaining tokens"], [
        [frung(k), g["steps"], fdur(g["expected_secs"]), ftok(g["expected_tokens"]), fpct(g["pct_tokens"])]
        for k, g in d["remaining"]["by_rung"].items()])
    if d["current"]:
        out.append("")
        out.append("Per model · effort counts the running steps in full; the Remaining totals count only their rest."
                   if len(d.get("running") or []) > 1 else
                   "Per model · effort counts the current step in full; the Remaining totals count only its rest.")


STEPS_ROWS = 10  # remaining steps listed by --steps without --all-steps


def run_state(d):
    if d["archived"]:
        return "not running (archived program; no active program)"
    if d["wait"]:
        return "waiting: %s" % d["wait"]
    if d["runner_active"]:
        return "running" + (" (stop flag set: stops after this step)" if d.get("stop_flag") else "")
    return "not running" + (" (stop flag set)" if d.get("stop_flag") else "")


def short_name(name, limit=80):
    """A step name for the short view: a long name loses its first top-level " (…" aside, then is cut at limit."""
    if len(name) > 60:
        depth, tick = 0, False
        for i, ch in enumerate(name):
            if ch == "`":
                tick = not tick
            elif not tick and ch == "(" and i and name[i - 1] == " " and depth == 0:
                name = name[:i - 1].rstrip(" ,;:")
                break
    return name if len(name) <= limit else name[:limit - 1].rstrip() + "…"


def problems_section(d, colour=None):
    """The § 14.7 Problems section (lines and a blank line after), [] when no red or amber problem."""
    if PR is None or not d.get("problems"):
        return []
    if colour is None:
        colour = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    lines = PR.section_lines({"problems": d["problems"]}, d.get("problems_tz") or "", d["generated"], colour)
    return lines + [""] if lines else []


def brief_lines(d):
    """The § 15.5 brief line and a blank line after it; [] without a brief (4.1 output byte for byte)."""
    line = BR.state_line(d.get("brief")) if BR is not None and d.get("brief") else ""
    return [line, ""] if line else []


def flabels(s):
    return " [%s]" % ", ".join(s["labels"]) if s.get("labels") else ""


def ftime_blocked(secs, blocked):
    return fdur(secs) + (" (+%s blocked)" % fdur(blocked) if blocked else "")


def render_steps(d, all_steps=False):
    """The short view (--steps): steps finished, the running step, the remaining steps."""
    out = ["**Steps · %s** · %s · runner %s" % (d["program"], utc(d["generated"]), run_state(d)), ""]
    out += problems_section(d)
    if d.get("gates_line"):
        out += [d["gates_line"], ""]
    wl = WN.steps_line(d.get("warnings")) if WN is not None else None
    if wl:
        out += [wl, ""]
    out += brief_lines(d)
    b = d.get("build") or {}
    progs = b.get("programs") or []
    multi = len(progs) > 1
    if multi:
        b_done, b_total = sum(p["steps_done"] for p in progs), sum(p["steps_total"] for p in progs)
        pos = next((i + 1 for i, p in enumerate(progs) if p["slug"] == d["program"]), None)
        out.append("- **Finished:** %d / %d steps of the build (%s, %d programs) · this program%s: %d / %d (%s)" % (
            b_done, b_total, fpct(b_done / b_total if b_total else None, 0), len(progs),
            " (%d of %d)" % (pos, len(progs)) if pos else "", d["steps_done"], d["steps_total"],
            fpct(d["progress_steps"], 0)))
    else:
        out.append("- **Finished:** %d / %d (%s)" % (d["steps_done"], d["steps_total"], fpct(d["progress_steps"], 0)))
    c = d["current"]
    run = d.get("running") or []
    if len(run) > 1:  # parallel mode: every running step, each with its worker and own clock
        out.append("- **Running:** %d steps at once" % len(run))
        for r in run:
            out.append("  - %s: %s%s · %s, attempt %s · %s of ~%s" % (
                r.get("worker") or "?", r["id"], " — " + short_name(r["name"]) if r["name"] else "", frung(r["rung"]),
                r["attempt"], fdur(r["elapsed"]), fdur(r["est_secs"])))
    elif c:
        out.append("- **Running:** %s%s · %s, attempt %s · %s of ~%s" % (
            c["id"], " — " + short_name(c["name"]) if c["name"] else "", frung(c["rung"]), c["attempt"], fdur(c["elapsed"]),
            fdur(c["est_secs"])))
    else:
        out.append("- **Running:** none" + ("; interrupted %s resumes on the next start" % d["interrupted"]
                                            if d.get("interrupted") else ""))
    ns = (d.get("controls") or {}).get("next_scheduled")
    if ns:
        out.append("- **Next scheduled:** %s" % ns["text"])
    rest = d["remaining_list"]
    queued = [p for p in progs if p.get("state") == "queued"]
    later = (", then %d steps in %d queued program(s); a program's expand steps add more when they run" % (
        sum(p["steps_left"] for p in queued), len(queued))) if queued else ""
    out.append("- **Remaining:** %d%s%s" % (len(rest), (" in this program after the running steps" if len(run) > 1 else " in this program after the running step") if c and rest else
                                            (" in this program" if multi else ""), later))
    shown = rest if all_steps else rest[:STEPS_ROWS]
    for s in shown:
        out.append("  - %s%s — %s (%s, ~%s%s)" % (s["id"], flabels(s), short_name(s["name"]) or "—", frung(s["rung"]),
                                                fdur(s["est_secs"]), ", " + ftests(s) if s.get("tests") else ""))
    if len(shown) < len(rest):
        out.append("  - … %d more (--all-steps lists every one)" % (len(rest) - len(shown)))
    if d.get("deferred_ids"):
        out.append("- **Deferred:** %s" % " ".join(d["deferred_ids"]))
    return "\n".join(out)


def render(d, all_steps=False):
    state = "running" if d["runner_active"] else "not running"
    if d["archived"]:
        state = "not running (archived program; no active program)"
    elif d["wait"]:
        state = "waiting: %s" % d["wait"]
    out = ["`%s` **status · %s** · %s · runner %s" % (LOGO_LINE, d["program"], utc(d["generated"]), state)]
    sec = problems_section(d)
    if sec:
        out += [""] + sec[:-1]
    if d.get("gates_line"):
        out += ["", d["gates_line"]]
    sec = warnings_section(d)
    if sec:
        out += [""] + sec[:-1]
    bl = brief_lines(d)
    if bl:
        out += [""] + bl[:-1]
    render_build(out, d)
    render_done(out, d)
    render_done_by_provider(out, d)
    render_done_by_rung(out, d)
    render_done_by_account(out, d)
    render_done_by_person(out, d)
    render_done_steps(out, d, all_steps)
    render_current(out, d)
    render_remaining(out, d)
    render_remaining_by_rung(out, d)
    render_quality(out, d)
    render_trial(out, d)
    out.append("")
    out.append("Expected values from: %s. Tokens = input + output + cache writes + cache reads; Cost = list-price equivalent at the provider's public prices, a common unit across models (n/a = no price known)." % (", ".join(d["estimate_sources"]) or "n/a"))
    return "\n".join(out)


def render_quality(out, d):
    q = d.get("quality") or {}
    section(out, "Quality")
    if q.get("rows"):
        table(out, ["Rung", "Done", "Retry rate", "Critical /10", "Important /10"],
              [[frung(r["rung"]), r["done"], "%.1f%%" % r["retry_rate"], "%.1f" % r["critical_per_10"],
                "%.1f" % r["important_per_10"]] for r in q["rows"]])
    else:
        out.append("no finished steps yet")
    out.append("")
    out.append("defects not attributed: %d (unknown or unfinished steps) · follow-ups inserted by reviews: %d"
               % (q.get("defects_unattributed", 0), q.get("followups_by_reviews", 0)))


def render_trial(out, d):
    t = d.get("trial") or {}
    section(out, "Trial")
    if t.get("rows"):
        table(out, ["Arm", "Done", "Retry rate", "Crit+Imp /10", "Median tokens / step", "Median cost / step"],
              [[r["arm"], r["done"], "%.1f%%" % r["retry_rate"], "%.1f" % r["defects_per_10"], ftok(r["median_tokens"]),
                fcost(r["median_cost"])] for r in t["rows"]])
    else:
        out.append("no finished steps yet")


CALIBRATION_NO_DATA = "no finished steps yet: use the defaults in loop/TASKS.template.md"


CALIBRATION_COST_NOTE = ("Rows are per provider · model · effort; Tier = the tier that lists the rung (loop/tiers.conf). "
                         "Cost = the median list-price equivalent per finished step (n/a when unpriced).")


def render_calibration(rows):
    if not rows:
        return CALIBRATION_NO_DATA
    out = []
    table(out, ["Rung", "Tier", "Done", "Min median", "Min p75", "Tokens median", "Tokens p75", "Turns median",
                "Turns p75", "Cost", "Note"],
          [[frung(r["rung"]), r.get("tier") or "—", r["done"], "%.1f" % r["minutes_median"], "%.1f" % r["minutes_p75"],
            ftok(r["tokens_median"]), ftok(r["tokens_p75"]),
            "n/a" if r["turns_median"] is None else r["turns_median"],
            "n/a" if r["turns_p75"] is None else r["turns_p75"],
            fcost(r.get("cost_median")), "few data" if r["few_data"] else ""] for r in rows])
    out.append("")
    out.append(CALIBRATION_COST_NOTE)
    return "\n".join(out)


def main(argv):
    loop_os.utf8_stdio()
    prog = None
    build = None
    as_json = False
    all_steps = False
    calib = False
    steps_view = False
    facts_view = False
    report_id = None
    loop_dir = HERE
    i = 1
    while i < len(argv):
        if argv[i] == "--loop" and i + 1 < len(argv):
            loop_dir = os.path.abspath(argv[i + 1])
            i += 2
            continue
        if argv[i] == "--program" and i + 1 < len(argv):
            prog = argv[i + 1]
            i += 2
            continue
        if argv[i] == "--report" and i + 1 < len(argv):
            report_id = argv[i + 1]
            i += 2
            continue
        if argv[i] == "--build" and i + 1 < len(argv):
            build = argv[i + 1]
            i += 2
            continue
        if argv[i] == "--json":
            as_json = True
        if argv[i] == "--all-steps":
            all_steps = True
        if argv[i] == "--calibration":
            calib = True
        if argv[i] == "--steps":
            steps_view = True
        if argv[i] == "--facts":
            facts_view = True
        i += 1
    if facts_view:   # start.sh --status: the owner-control lines (none while no control is in use)
        tasks = os.path.join(loop_dir, "TASKS.md")
        prog = parse_tasks(tasks)[0] if os.path.exists(tasks) else None
        for line in controls_lines(controls_facts(loop_dir, prog)):
            print(line)
        return 0
    if report_id:
        return report_main(loop_dir, prog, report_id, as_json)
    if calib:
        rows = lm.calibration_table(lm.load_records(lm.history_files(loop_dir)), ladder(loop_dir))
        print(json.dumps(rows, indent=1) if as_json else render_calibration(rows))
        return 0
    d = collect(loop_dir, prog, build)
    if d is None:
        print("No active or archived loop program found in %s." % loop_dir)
        return 1
    # § 6k.2: warnings only for the CLI views (collect() stays as cheap for the web server); --steps skips git
    d["warnings"] = [] if prog else warnings_of(loop_dir, d, d["generated"], quick=steps_view)
    if as_json:
        attach_reports(loop_dir, d)
    elif not steps_view:
        shown = d["done_steps"] if all_steps else d["done_steps"][-DONE_ROWS:]
        attach_reports(loop_dir, d, {x["id"] for x in shown})
    if as_json:
        print(json.dumps(d, indent=1, default=str))
    else:
        print(render_steps(d, all_steps) if steps_view else render(d, all_steps))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
