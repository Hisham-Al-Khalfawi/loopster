"""Overview data (FEATURES § 19.2): the cached hourly aggregates behind `/api/overview` and the hub dump's
`overview` block.

- Aggregate(loop_dir, cache_path=None): one project's hourly buckets keyed by (hour, provider, model, effort,
  account, actor) with the § 19.2 row sums, plus the per-step facts for Steps and Retry rate. `refresh()` reads
  only what changed: an appended metrics file from its last offset, a new archive file whole; a shorter or
  vanished file rebuilds everything. Kept in memory and in CACHE_PATH (mode 0600, atomic) keyed by each
  metrics file's size and mtime.
- parse_query(q, now, tz) -> filters (ValueError naming the bad parameter).
- answer(projects, servers, accounts, people_info, filters, now, tz) -> the § 19.2 object. `projects` are
  Source objects (an Aggregate, or a Frozen from a remote dump) with their card.
- card(pid, name, server, row, st, sel): one project card from the /api/platforms row and `status.py`'s
  collect() dict (the same progress, pace and finish `status.py --json` prints).
- dump_block(...) / frozen(...): the hub dump's `overview` block and its reader.
- plan_samples(state_dir, accounts, now): the plan-usage samples (one per account per 10 min, 90 days).

Counts, names and labels only: never a prompt, transcript, command line, key or path."""
import json
import os
import re
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, os.path.dirname(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import attempts  # noqa: E402
import people  # noqa: E402
import prices  # noqa: E402
import metrics as lm  # noqa: E402

VERSION = 1
CACHE_VERSION = 1
HOUR = 3600
DAY = 86400
RANGES = {"24h": DAY, "7d": 7 * DAY, "30d": 30 * DAY, "90d": 90 * DAY, "all": None}
DEFAULT_RANGE = "7d"
NOT_COUNTED = people.NOT_COUNTED
DONE = ("done", "done_orphan")
SUM_KEYS = ("attempts", "counted", "finished", "steps", "retried_steps", "secs", "tokens", "tokens_missing",
            "cost_usd", "cost_priced", "cost_attempts")
BREAKDOWNS = ("project", "provider", "model", "account", "person")
SERIES_MAX = 8
BUCKETS_MAX = 2200
DUMP_DAYS = 90
PLAN_EVERY = 600
PLAN_KEEP = 90 * DAY
PARAMS = ("range", "from", "to", "server", "provider", "project")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\Z")
NAME_RE = re.compile(r"^[A-Za-z0-9._:@-]{1,120}\Z")
LOCAL = "local"
OTHER = "Other"


# ---- row sums ---------------------------------------------------------------------------------------------
def new_sums():
    s = dict.fromkeys(SUM_KEYS, 0)
    s["cost_usd"] = None
    s["rw"] = None
    return s


def add_sums(a, b):
    """Add sums B into A (A changed and returned); a None cost stays None only when both are."""
    for k in SUM_KEYS:
        if k == "cost_usd":
            if b.get(k) is not None:
                a[k] = (a[k] or 0.0) + b[k]
        else:
            a[k] += _int(b.get(k))
    if b.get("rw"):
        a["rw"] = lm.rw_merge([a["rw"], b["rw"]]) if a.get("rw") else lm.rw_merge([b["rw"]])
    return a


def final_sums(s):
    out = {k: s[k] for k in SUM_KEYS}
    if out["cost_usd"] is not None:
        out["cost_usd"] = round(out["cost_usd"], 6)
    out["rw"] = lm.rw_merge([s["rw"]] if s.get("rw") else [])
    return out


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else (int(v) if isinstance(v, float) and v == v else 0)


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _str(v, default=""):
    return v if isinstance(v, str) else default


# ---- one project's aggregate ------------------------------------------------------------------------------
class Source:
    """What a query reads: buckets {(hour, provider, model, effort, account, actor): sums}, facts [(t, key5, n)]
    (one per finished step: its finishing attempt's key without the hour, and the step's counted attempts),
    model_ids {(provider, model, effort): set}."""

    def __init__(self):
        self.buckets = {}
        self.facts = []
        self.model_ids = {}


class Aggregate(Source):
    def __init__(self, loop_dir, cache_path=None, agent_conf=None, tbl=None):
        super().__init__()
        self.loop = loop_dir
        self.cache_path = cache_path
        self.agent_conf = agent_conf
        self.tbl = tbl
        self.files = {}   # path -> [size, mtime_ns, offset]
        self.counted = {}  # "program\tstep" -> counted attempts so far
        self.reads = 0    # metrics files opened (tests)
        self.loaded = False

    # cache file
    def _load_cache(self):
        self.loaded = True
        if not self.cache_path:
            return
        try:
            with open(self.cache_path, encoding="utf-8") as f:
                d = json.load(f)
            if d.get("v") != CACHE_VERSION:
                return
            self.files = {p: list(v) for p, v in d["files"].items()}
            self.buckets = {tuple(b[0]): b[1] for b in d["buckets"]}
            self.facts = [(f[0], tuple(f[1]), f[2]) for f in d["facts"]]
            self.model_ids = {tuple(k[0]): set(k[1]) for k in d["model_ids"]}
            self.counted = dict(d["counted"])
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            self._reset()

    def _save_cache(self):
        if not self.cache_path:
            return
        d = {"v": CACHE_VERSION, "files": self.files, "buckets": [[list(k), v] for k, v in self.buckets.items()],
             "facts": [[t, list(k), n] for t, k, n in self.facts],
             "model_ids": [[list(k), sorted(v)] for k, v in self.model_ids.items()], "counted": self.counted}
        try:
            write_private(self.cache_path, json.dumps(d, separators=(",", ":")))
        except OSError:
            pass

    def _reset(self):
        self.files, self.buckets, self.facts, self.model_ids, self.counted = {}, {}, [], {}, {}

    def refresh(self):
        """Read what changed since the last call; True when the aggregate changed."""
        if not self.loaded:
            self._load_cache()
        paths = lm.history_files(self.loop)
        stats = {}
        for p in paths:
            try:
                st = os.stat(p)
            except OSError:
                continue
            stats[p] = (st.st_size, st.st_mtime_ns)
        rebuild = any(p not in stats or stats[p][0] < v[2] for p, v in self.files.items())
        if rebuild:
            self._reset()
        todo = [p for p in paths if p in stats and (p not in self.files or self.files[p][:2] != list(stats[p]))]
        if not todo:
            return rebuild
        progs = people.programs(self.loop)
        if self.tbl is None:
            try:
                self.tbl = prices.table(agent_conf=self.agent_conf)
            except Exception:  # noqa: BLE001 — a broken prices.conf: cost_of reads its own table per line
                self.tbl = None
        for p in todo:
            off = self.files.get(p, [0, 0, 0])[2]
            self._read(p, off, stats[p], progs)
        self._save_cache()
        return True

    def _read(self, path, off, stat, progs):
        try:
            with open(path, "rb") as f:
                self.reads += 1
                f.seek(off)
                data = f.read()
        except OSError:
            return
        end = data.rfind(b"\n") + 1
        for line in data[:end].decode("utf-8", "replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict):
                self.add(rec, progs)
        self.files[path] = [stat[0], stat[1], off + end]

    def add(self, rec, progs=None):
        kind = rec.get("kind")
        if kind and kind not in lm.SPEND_KINDS:
            return
        ended = _num(rec.get("ended")) or _num(rec.get("started"))
        if ended is None:
            return
        r = attempts.normalise(rec, self.agent_conf)
        actor = rec.get("actor")
        if not people.valid_actor(actor) or actor == attempts.UNKNOWN_ACTOR:
            actor = (progs or {}).get(rec.get("program")) or attempts.UNKNOWN_ACTOR
        k5 = (_str(r["provider"], "?"), _str(r["model"], "?"), r["effort"] if isinstance(r["effort"], str) else None,
              _str(r["account"], "default"), actor)
        key = (int(ended) // HOUR * HOUR,) + k5
        s = self.buckets.setdefault(key, new_sums())
        tok = _num(rec.get("tokens_total"))
        c = prices.cost_of(rec, self.tbl, self.agent_conf)["usd"]
        if c is not None:
            s["cost_usd"] = (s["cost_usd"] or 0.0) + c
            s["cost_priced"] += 1
        s["cost_attempts"] += 1
        s["tokens"] += int(tok or 0)
        if kind:
            return
        s["attempts"] += 1
        if tok is None:
            s["tokens_missing"] += 1
        s["secs"] += int(_num(rec.get("secs")) or 0)
        lvl = lm.rw_level([rec])
        s["rw"] = lm.rw_merge([s["rw"], lvl]) if s.get("rw") else lm.rw_merge([lvl])
        mid = r.get("model_id")
        if isinstance(mid, str) and mid:
            self.model_ids.setdefault(k5[:3], set()).add(mid)
        sk = "%s\t%s" % (rec.get("program"), rec.get("step"))
        out = rec.get("outcome")
        if out not in NOT_COUNTED:
            s["counted"] += 1
            self.counted[sk] = self.counted.get(sk, 0) + 1
        if out in DONE:
            s["finished"] += 1
            self.facts.append((int(ended), k5, self.counted.get(sk, 0)))


def write_private(path, text):
    """Atomic write, mode 0600 (the directory made 0700)."""
    d = os.path.dirname(path)
    os.makedirs(d, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".ov.", dir=d)
    try:
        os.chmod(tmp, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ---- filters ----------------------------------------------------------------------------------------------
def _date(v, tz, name):
    if not DATE_RE.match(v):
        raise ValueError(name)
    try:
        t = time.strptime(v, "%Y-%m-%d")
    except ValueError:
        raise ValueError(name)
    import calendar
    utc = calendar.timegm(t)
    return utc - tz(utc)


def parse_query(q, now, tz=lambda t: 0):
    """{range, since, until, bucket, server, provider, project} from query Q ({key: [values]} or {key: value});
    ValueError(<parameter>) for a bad or repeated value. TZ(t) = seconds east of UTC of the display zone."""
    def one(k):
        v = q.get(k)
        if isinstance(v, list):
            if len(v) > 1:
                raise ValueError(k)
            v = v[0] if v else None
        if v is not None and (not isinstance(v, str) or len(v) > 120):
            raise ValueError(k)
        return v
    for k in q:
        if k not in PARAMS:
            raise ValueError(k)
    rng = one("range") or DEFAULT_RANGE
    if rng not in RANGES:
        raise ValueError("range")
    f, t = one("from"), one("to")
    if f or t:
        since = _date(f, tz, "from") if f else None
        until = _date(t, tz, "to") + DAY if t else now
        if since is not None and since >= until:
            raise ValueError("from")
        rng = "custom"
    else:
        since = None if RANGES[rng] is None else now - RANGES[rng]
        until = now
    out = {"range": rng, "since": since, "until": until}
    for k in ("server", "provider", "project"):
        v = one(k) or "all"
        if v != "all" and not NAME_RE.match(v):
            raise ValueError(k)
        out[k] = v
    return out


def bucket_unit(since, until):
    return "hour" if since is not None and until - since <= 2 * DAY else "day"


def bucket_of(t, unit, tz):
    if unit == "hour":
        return t // HOUR * HOUR
    o = tz(t)
    return (t + o) // DAY * DAY - o


# ---- selecting and summing --------------------------------------------------------------------------------
def selected(src, since, until, provider):
    """(key, sums) of SRC's buckets in [since, until) for PROVIDER ('all' = every one)."""
    lo = None if since is None else since // HOUR * HOUR
    for k, s in src.buckets.items():
        if (lo is None or k[0] >= lo) and k[0] < until and (provider == "all" or k[1] == provider):
            yield k, s


def selected_facts(src, since, until, provider):
    for t, k5, n in src.facts:
        if (since is None or t >= since) and t < until and (provider == "all" or k5[0] == provider):
            yield t, k5, n


def _row_key(by, k5, proj):
    prov, model, effort, account, actor = k5
    if by == "project":
        return proj
    if by == "provider":
        return prov
    if by == "model":
        return (prov, model, effort)
    if by == "account":
        return (proj[0], account)  # (server, label)
    return actor


def tables(sources, f):
    """{models, providers, accounts, people: {key: sums}} over SOURCES [(server, pid, name, Source)]."""
    out = {b: {} for b in ("model", "provider", "account", "person", "project")}
    for server, pid, name, src in sources:
        proj = (server, pid)
        for k, s in selected(src, f["since"], f["until"], f["provider"]):
            for b in out:
                add_sums(out[b].setdefault(_row_key(b, k[1:], proj), new_sums()), s)
        for _t, k5, n in selected_facts(src, f["since"], f["until"], f["provider"]):
            for b in out:
                r = out[b].setdefault(_row_key(b, k5, proj), new_sums())
                r["steps"] += 1
                r["retried_steps"] += 1 if n > 1 else 0
    return out


def _series_label(by, key, names):
    if by == "project":
        return names.get(key, key[1])
    if by == "model":
        return " · ".join(x for x in key if x)
    if by == "account":
        return key[1] if key[0] == LOCAL else "%s@%s" % (key[1], key[0])
    return key


def series(sources, f, tz, names):
    """The § 19.2 `series` without pace and plan: buckets and, per breakdown, at most SERIES_MAX keys (by tokens)
    plus "Other"."""
    unit = bucket_unit(f["since"], f["until"])
    first = f["since"]
    if first is None:
        hours = [k[0] for _s, _p, _n, src in sources for k, _x in selected(src, None, f["until"], f["provider"])]
        first = min(hours) if hours else f["until"] - DAY
    start, end = bucket_of(first, unit, tz), bucket_of(f["until"] - 1, unit, tz)
    buckets, t = [], start
    while t <= end:
        buckets.append(t)
        t = bucket_of(t + (HOUR if unit == "hour" else DAY + 7200), unit, tz)
    buckets = buckets[-BUCKETS_MAX:]
    index = {b: i for i, b in enumerate(buckets)}
    raw = {b: {} for b in BREAKDOWNS}

    def cell(by, key):
        return raw[by].setdefault(key, {"tokens": [0] * len(buckets), "cost": [None] * len(buckets),
                                        "steps": [0] * len(buckets), "_total": 0})

    for server, pid, _name, src in sources:
        proj = (server, pid)
        for k, s in selected(src, f["since"], f["until"], f["provider"]):
            i = index.get(bucket_of(k[0], unit, tz))
            if i is None:
                continue
            for by in BREAKDOWNS:
                c = cell(by, _row_key(by, k[1:], proj))
                c["tokens"][i] += _int(s.get("tokens"))
                c["_total"] += _int(s.get("tokens"))
                if s.get("cost_usd") is not None:
                    c["cost"][i] = round((c["cost"][i] or 0.0) + s["cost_usd"], 6)
        for t, k5, _n in selected_facts(src, f["since"], f["until"], f["provider"]):
            i = index.get(bucket_of(t, unit, tz))
            if i is not None:
                for by in BREAKDOWNS:
                    cell(by, _row_key(by, k5, proj))["steps"][i] += 1
    out = {"buckets": buckets, "by": {}}
    for by in BREAKDOWNS:
        keys = sorted(raw[by], key=lambda k: (-raw[by][k]["_total"], str(k)))
        res = {}
        for j, k in enumerate(keys):
            c = raw[by][k]
            label = str(_series_label(by, k, names)) if j < SERIES_MAX else OTHER
            if label in res:  # "Other", or two keys with one label
                o = res[label]
                for i in range(len(buckets)):
                    o["tokens"][i] += c["tokens"][i]
                    o["steps"][i] += c["steps"][i]
                    if c["cost"][i] is not None:
                        o["cost"][i] = round((o["cost"][i] or 0.0) + c["cost"][i], 6)
            else:
                res[label] = {"tokens": list(c["tokens"]), "cost": list(c["cost"]), "steps": list(c["steps"])}
        out["by"][by] = res
    return out, unit


# ---- project cards ----------------------------------------------------------------------------------------
RED_WAITS = {"usage": "waiting out a usage limit", "env": "environment fault back-off", "budget": "budget reached",
             "guard": "waiting at the plan-usage guard", "blocked": "waiting on blocked steps",
             "gate": "waiting for your answers at a stage gate"}
FACT_KEYS = ("id", "name", "runner_active", "step", "steps_done", "steps_total", "stop_flag", "hold", "stop_after",
             "stop_pending", "wait", "problems", "problems_red", "kit_version")


def project_state(p):
    """brand.js projectState (§ 6c.2 B, first match wins) -> {state, reason} or {state: "none"}. The page paints
    from `facts` with brand.js itself; this is the same rule for readers without the page."""
    name = str(p.get("name") or p.get("id") or "a project")
    try:
        pend = max(int(p.get("steps_total") or 0) - int(p.get("steps_done") or 0), 0)
    except (TypeError, ValueError):
        pend = 0
    alive = bool(p.get("runner_active"))
    w = p.get("wait")
    kind = str(w.get("kind") or "") if alive and isinstance(w, dict) else ""
    if alive and pend and kind in RED_WAITS:
        return {"state": "stopped", "reason": "%s stopped (%s)" % (name, RED_WAITS[kind])}
    if alive and not pend and kind == "usage":
        return {"state": "stopped", "reason": "%s stopped (%s)" % (name, RED_WAITS["usage"])}
    held = bool(p.get("hold") or kind == "hold")
    sp = p.get("stop_pending") if isinstance(p.get("stop_pending"), dict) else None
    sp = sp if sp and sp.get("kind") == "upgrade" else None
    step = p.get("step") or "its step"
    if alive and not held and (p.get("stop_flag") or p.get("stop_after") or sp):
        why = ("stop flag: stops after " + step if p.get("stop_flag") else "stops after its program"
               if p.get("stop_after") else "kit upgrade after " + ("its program" if sp["at"] == "program" else step))
        return {"state": "stopping", "reason": "%s running but set to stop (%s)" % (name, why)}
    user = ("stop flag" if p.get("stop_flag") else "owner hold" if held
            else "stopped after its program" if not alive and p.get("stop_after") else "")
    if pend and not alive and not user:
        return {"state": "stopped", "reason": "%s stopped (runner not running with %d step%s pending: crashed or killed?)"
                % (name, pend, "" if pend == 1 else "s")}
    if pend and user:
        return {"state": "paused", "reason": "%s paused by the user (%s)%s" % (
            name, user, ", stopping after " + step if alive and p.get("stop_flag") else "")}
    if alive:
        return {"state": "running", "reason": name + " running" + (" " + p["step"] if p.get("step") else "")}
    return {"state": "none", "reason": ""}


def card_sums(src, f):
    """tokens, cost {usd, priced, attempts, local} and providers of SRC in the range (cards: every provider)."""
    tok, usd, priced, n, provs, local = 0, None, 0, 0, set(), True
    for k, s in selected(src, f["since"], f["until"], "all"):
        tok += _int(s.get("tokens"))
        if s.get("cost_usd") is not None:
            usd = (usd or 0.0) + s["cost_usd"]
        priced += _int(s.get("cost_priced"))
        n += _int(s.get("cost_attempts"))
        provs.add(k[1])
        local = local and k[1] == "local"
    return {"tokens": tok, "cost": {"usd": round(usd, 6) if usd is not None else None, "priced": priced,
                                    "attempts": n, "local": bool(n) and local},
            "providers": sorted(provs)}


def card(pid, name, server, row, st, src, f):
    """One project card: ROW = the /api/platforms (or dump) row, ST = status.py collect() (None = from ROW)."""
    st = st or {}
    facts = {k: row.get(k) for k in FACT_KEYS if k in row}
    cur = st.get("current") if st else None
    if cur:
        cur = {"id": cur.get("id"), "text": str(cur.get("full_title") or cur.get("title") or "")[:80]}
    elif row.get("step"):
        cur = {"id": row["step"], "text": ""}
    out = {"id": pid, "name": name, "server": server, "state": project_state(dict(facts, name=name)), "facts": facts,
           "steps_done": st.get("steps_done", row.get("steps_done", row.get("done"))),
           "steps_total": st.get("steps_total", row.get("steps_total", row.get("total"))),
           "current": cur, "pace": st.get("pace", row.get("pace")) if st else row.get("pace"),
           "finish": st.get("eta_busy") if st else row.get("finish")}
    if src is not None:
        out.update(card_sums(src, f))
    else:
        out.update(tokens=None, cost={"usd": None, "priced": 0, "attempts": 0, "local": False}, providers=[])
    return out


def pace_series(entries, buckets, unit, tz, f):
    """{project name: [expected ÷ actual per bucket of the steps finished in it, None without one]} from each
    entry's done steps (status.py collect() rows: est_secs, secs) and finish times (the source's facts are
    per attempt; the step's finish = its last finished attempt)."""
    out = {}
    index = {b: i for i, b in enumerate(buckets)}
    for name, st, finishes in entries:
        est, act = [0] * len(buckets), [0] * len(buckets)
        for s in (st or {}).get("done_steps") or []:
            t = finishes.get((st.get("program"), s.get("id")))
            if t is None or not s.get("secs") or not s.get("est_secs"):
                continue
            if (f["since"] is not None and t < f["since"]) or t >= f["until"]:
                continue
            i = index.get(bucket_of(t, unit, tz))
            if i is not None:
                est[i] += s["est_secs"]
                act[i] += s["secs"]
        if any(act):
            out[name] = [round(e / a, 4) if a else None for e, a in zip(est, act)]
    return out


def finishes_of(loop_dir):
    """{(program, step): finish time} of the finished attempts in LOOPSTER_DIR's metrics (the pace series)."""
    out = {}
    for r in lm.load_records(lm.history_files(loop_dir)):
        if isinstance(r, dict) and r.get("outcome") in DONE and _num(r.get("ended")):
            out[(r.get("program"), r.get("step"))] = int(r["ended"])
    return out


# ---- answer -----------------------------------------------------------------------------------------------
def _row(sums):
    return final_sums(sums)


def answer(sources, cards, servers, accounts, people_info, f, now, zone, tz, plan=None, pace=None, unmonitored=0,
           names=None):
    """The § 19.2 object. SOURCES [(server, pid, name, Source)] already filtered by server and project; CARDS the
    project cards; ACCOUNTS [{label, agent, provider, note, server, plan}]; PEOPLE_INFO {actor: {programs,
    controls}}."""
    ser, unit = series(sources, f, tz, names or {(s, p): n for s, p, n, _x in sources})
    ser["pace"] = pace(ser["buckets"], unit) if pace else {}
    ser["plan"] = plan or {}
    r = rows(sources, accounts, people_info, f)
    return {"version": VERSION, "generated": int(now), "zone": zone,
            "range": {"from": f["since"] if f["since"] is not None else (ser["buckets"][0] if ser["buckets"] else None),
                      "to": f["until"], "bucket": unit, "name": f["range"]},
            "filters": {k: f[k] for k in ("server", "provider", "project")},
            "projects": cards, "unmonitored": int(unmonitored), "servers": servers,
            "accounts": r["accounts"], "models": r["models"], "providers": r["providers"], "people": r["people"],
            "series": ser}


def rows(sources, accounts, people_info, f):
    """The § 19.2 table rows {models, providers, accounts, people} (sorted by tokens) over SOURCES; also the
    project page's snapshot rows (§ 19.3)."""
    t = tables(sources, f)
    models = []
    for (prov, model, effort), s in t["model"].items():
        ids = set()
        for _s, _p, _n, src in sources:
            ids |= src.model_ids.get((prov, model, effort), set())
        models.append(dict({"provider": prov, "model": model, "effort": effort, "model_ids": sorted(ids)}, **_row(s)))
    providers = [dict({"provider": p, "name": attempts.provider_name(p)}, **_row(s)) for p, s in t["provider"].items()]
    acc_rows, seen = [], set()
    proj_names = {}
    for server, pid, name, src in sources:
        for k, _s in selected(src, f["since"], f["until"], f["provider"]):
            proj_names.setdefault((server, k[4]), set()).add(name)
    for a in accounts:
        key = (a.get("server") or LOCAL, a.get("label"))
        if f["provider"] != "all" and a.get("provider") != f["provider"] and key not in t["account"]:
            continue
        seen.add(key)
        acc_rows.append(dict({k: a.get(k) for k in ("label", "agent", "provider", "note", "server", "plan")},
                             **_row(t["account"].get(key, new_sums())), projects=sorted(proj_names.get(key, ()))))
    for key, s in t["account"].items():
        if key not in seen:
            acc_rows.append(dict({"label": key[1], "agent": None, "provider": None, "note": "", "server": key[0],
                                  "plan": None}, **_row(s), projects=sorted(proj_names.get(key, ()))))
    ppl = []
    actors = set(t["person"]) | set(people_info or {})
    for a in actors:
        info = (people_info or {}).get(a) or {}
        if a not in t["person"] and not info.get("controls") and f["provider"] != "all":
            continue
        ppl.append(dict({"actor": a, "name": people.display_name(a), "kind": people.kind_of(a),
                         "programs": info.get("programs") or {"count": 0, "slugs": []},
                         "controls": info.get("controls") or {}}, **_row(t["person"].get(a, new_sums()))))
    by_tok = (lambda r: (-r["tokens"], str(r.get("provider") or r.get("label") or r.get("actor") or "")))
    return {"accounts": sorted(acc_rows, key=by_tok), "models": sorted(models, key=by_tok),
            "providers": sorted(providers, key=by_tok), "people": sorted(ppl, key=by_tok)}


def people_info(loop_dirs, state_dir, since, until, project_only=False):
    """{actor: {programs {count, slugs}, controls {kind: n}}} (people.programs / people.controls; PROJECT_ONLY:
    a project's own view, see people.controls)."""
    out = {}
    for d in loop_dirs:
        for slug, qb in people.programs(d).items():
            p = out.setdefault(qb or attempts.UNKNOWN_ACTOR, {"programs": {"count": 0, "slugs": []}, "controls": {}})
            if slug not in p["programs"]["slugs"]:
                p["programs"]["slugs"].append(slug)
                p["programs"]["count"] += 1
    for a, k in people.controls(loop_dirs, state_dir, since, until, project_only):
        c = out.setdefault(a, {"programs": {"count": 0, "slugs": []}, "controls": {}})["controls"]
        c[k] = c.get(k, 0) + 1
    return out


# ---- plan-usage samples -----------------------------------------------------------------------------------
def _pct(plan, k):
    w = (plan or {}).get(k)
    v = w.get("used_percentage") if isinstance(w, dict) else None
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def plan_samples(state_dir, accounts, now, since=None):
    """Append one sample per account with plan usage (at most every PLAN_EVERY s), drop samples older than 90
    days, and return {label: [{t, five_hour, seven_day}]} since SINCE."""
    path = os.path.join(state_dir, "overview", "plan-usage.jsonl")
    rows = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict) and isinstance(r.get("t"), (int, float)) and isinstance(r.get("account"), str):
                    rows.append(r)
    except OSError:
        pass
    last = {}
    for r in rows:
        last[r["account"]] = max(last.get(r["account"], 0), r["t"])
    new = []
    for a in accounts:
        fh, sd = _pct(a.get("plan"), "five_hour"), _pct(a.get("plan"), "seven_day")
        if (fh is None and sd is None) or a.get("server", LOCAL) != LOCAL:
            continue
        if now - last.get(a["label"], 0) >= PLAN_EVERY:
            new.append({"t": int(now), "account": a["label"], "five_hour": fh, "seven_day": sd})
    keep = [r for r in rows if r["t"] >= now - PLAN_KEEP]
    if new or len(keep) != len(rows):
        try:
            write_private(path, "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in keep + new))
        except OSError:
            pass
    out = {}
    for r in keep + new:
        if since is None or r["t"] >= since:
            out.setdefault(r["account"], []).append({"t": r["t"], "five_hour": r.get("five_hour"),
                                                     "seven_day": r.get("seven_day")})
    return out


# ---- the hub dump's overview block ------------------------------------------------------------------------
DUMP_CARD_KEYS = ("id", "name", "state", "facts", "steps_done", "steps_total", "current", "pace", "finish")


def dump_block(entries, accounts, ppl, now):
    """{projects: [card + buckets + facts + model_ids], accounts, people} for a hub. ENTRIES [(card, Source)];
    buckets of the last DUMP_DAYS days, older ones summed per key into the hour just before that window."""
    cut = (int(now) - DUMP_DAYS * DAY) // HOUR * HOUR
    projects = []
    for c, src in entries:
        old, rows = {}, []
        for k, s in src.buckets.items():
            if k[0] >= cut:
                rows.append([k[0]] + list(k[1:]) + [final_sums(s)])
            else:
                add_sums(old.setdefault(k[1:], new_sums()), s)
        rows += [[cut - HOUR] + list(k) + [final_sums(s)] for k, s in old.items()]
        facts = [[max(t, cut - HOUR)] + list(k5) + [n] for t, k5, n in src.facts]
        mids = [list(k) + [sorted(v)] for k, v in src.model_ids.items()]
        projects.append(dict({k: c.get(k) for k in DUMP_CARD_KEYS}, buckets=rows, facts=facts, model_ids=mids))
    return {"v": VERSION, "projects": projects,
            "accounts": [{k: a.get(k) for k in ("label", "agent", "provider", "note", "plan")} for a in accounts],
            "people": [{"actor": p["actor"], "programs": p.get("programs"), "controls": p.get("controls")}
                       for p in ppl]}


def frozen(proj):
    """A Source from one dump project (hub.check_overview already checked its shape)."""
    src = Source()
    for b in proj.get("buckets") or []:
        try:
            s = new_sums()
            add_sums(s, b[6] if isinstance(b[6], dict) else {})
            key = (int(b[0]), str(b[1]), str(b[2]), b[3] if isinstance(b[3], str) else None, str(b[4]), str(b[5]))
            add_sums(src.buckets.setdefault(key, new_sums()), s)
        except (IndexError, TypeError, ValueError):
            continue
    for x in proj.get("facts") or []:
        try:
            src.facts.append((int(x[0]), (str(x[1]), str(x[2]), x[3] if isinstance(x[3], str) else None,
                                          str(x[4]), str(x[5])), int(x[6])))
        except (IndexError, TypeError, ValueError):
            continue
    for m in proj.get("model_ids") or []:
        try:
            src.model_ids.setdefault((str(m[0]), str(m[1]), m[2] if isinstance(m[2], str) else None),
                                     set()).update(str(i) for i in m[3])
        except (IndexError, TypeError):
            continue
    return src
