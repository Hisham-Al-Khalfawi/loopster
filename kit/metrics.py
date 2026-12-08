#!/usr/bin/env python3
"""Loopster metrics helper (standard library only). Used by runner.sh, lib.sh and status.py.

  metrics.py extract RAW TXT INFO       worker output -> plain text (TXT) + key=value facts (INFO)
  metrics.py live RAW                   tokens so far of a running (or killed) attempt: "<tokens> <models|->"
  metrics.py estimate LOOPDIR RUNG [TAG] expected "<secs> <tokens> <source>" for one step
  metrics.py record LOOPDIR INFO k=v...  append one attempt record to LOOPDIR/metrics.jsonl (`end` = why the
                                             attempt ended, from outcome= and entry_status=; escalate_to= kept)
  metrics.py archive LOOPDIR PROGRAM DEST  move PROGRAM's records into DEST/metrics.jsonl
  metrics.py trial-check LOOPDIR [MODE]  "stop <why>" when the rung trial crosses its safety threshold
                                             (MODE: alternate | all; default LOOPSTER_RUNG_TRIAL from env < models.conf)
  metrics.py guard LOOPDIR PROGRAM [KEY=VALUE...]  budget guards before an attempt (kit 3.7, CONTROLS
                                             § 2.2 #4-6): "ok", or "wait <budget|guard> <until|0> <KEY> <reason>";
                                             "warn <stale|nodata> <text>" lines first (plan-usage data)
  metrics.py rw-backfill [--loop-dir DIR] [--json]  reading and working time of past attempts into the
                                             sidecar DIR/readwork.jsonl (FEATURES § 17.3; default DIR: loop)

Tokens are all tokens a session processed: input + output + cache writes + cache reads, summed over every
model it used (subagents included). cost_usd is the CLI's list-price figure: a fair common unit for how
much of a plan's allowance different models use, not a bill.

The worker runs with `--output-format stream-json --verbose` (one JSON event per line: system, assistant,
user, stream_event, ..., then one result event at the end). `extract` keeps the final result event's text
plus the lines that are not JSON (stderr), so markers and limit checks read what `--output-format json`
gave; the plain json form (a single result line) extracts to the same text and info. A run without a
result event (killed worker, safety cap) gets the live sum of its assistant events instead
(tokens_source=live in its record; result-based records get tokens_source=result).
"""
import json
import os
import re
import statistics
import sys
import time

sys.dont_write_bytecode = True  # importing os_compat must not leave loopster/__pycache__ behind
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import os_compat  # noqa: E402  (OS seams, WINDOWS § 5)

LADDER = ["haiku-low", "sonnet-medium", "sonnet-high", "sonnet-xhigh", "opus-medium", "opus-high", "opus-xhigh", "fable-high"]

# Uncalibrated starting points (minutes, tokens) until a rung has CALIBRATE_MIN finished samples.
DEFAULTS = {
    "haiku-low": (4, 600_000),
    "sonnet-medium": (6, 1_500_000),
    "sonnet-high": (8, 2_000_000),
    "sonnet-xhigh": (10, 2_500_000),
    "opus-medium": (7, 2_000_000),
    "opus-high": (10, 3_000_000),
    "opus-xhigh": (13, 4_000_000),
    "fable-high": (13, 4_000_000),
}
DEFAULT_OTHER = (8, 2_000_000)
CALIBRATE_MIN = 5


# ---- small parsers ----------------------------------------------------------------------------------
def _plan_usage_default():
    """LOOPSTER_PLAN_USAGE or <kit home>/plan-usage.json, through config when it is installed beside this file."""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    try:
        import config
        return config.get("LOOPSTER_PLAN_USAGE", warn=False)
    except ImportError:
        return os.environ.get("LOOPSTER_PLAN_USAGE") or os.path.join(
            os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude"), "loopster", "plan-usage.json")


def parse_duration(s):
    """'12m' / '1h' / '1h30m' / '90s' / '600' -> seconds (int) or None."""
    if not s:
        return None
    s = str(s).strip().lower()
    if re.fullmatch(r"\d+", s):
        return int(s)
    total, found = 0, False
    for num, unit in re.findall(r"(\d+(?:\.\d+)?)\s*([hms])", s):
        found = True
        total += float(num) * {"h": 3600, "m": 60, "s": 1}[unit]
    return int(total) if found else None


def parse_tokens(s):
    """'3M' / '800k' / '1500000' / '1.5m' -> int or None."""
    if not s:
        return None
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([kKmM]?)", str(s).strip())
    if not m:
        return None
    return int(float(m.group(1)) * {"": 1, "k": 1_000, "m": 1_000_000}[m.group(2).lower()])


def parse_tag(text):
    """Find '{rung:opus-high est:12m tok:3M}' or '{tier:t4 est:12m tok:3M}' (FEATURES § 21.1) in a step line ->
    dict (keys rung or tier, est, tok)."""
    out = {}
    for block in re.findall(r"\{([^{}]*)\}", text or ""):
        pairs = dict(re.findall(r"\b(rung|tier|est|tok)\s*:\s*([A-Za-z0-9._:/@+\-]+)", block))   # rung may be <agent>:… (§ 6.4)
        if pairs:
            out.update(pairs)
            break
    return out


def rung_parts(rung):
    model, _, effort = (rung or "").partition("-")
    return model, effort


# ---- worker output ------------------------------------------------------------------------------------
def _usage_from_result(obj):
    mu = obj.get("modelUsage") or {}
    per_model = {}
    tot = {"input": 0, "output": 0, "cache_write": 0, "cache_read": 0, "thinking": 0}
    if mu:
        for model, u in mu.items():
            row = {
                "input": int(u.get("inputTokens") or 0),
                "output": int(u.get("outputTokens") or 0),
                "cache_write": int(u.get("cacheCreationInputTokens") or 0),
                "cache_read": int(u.get("cacheReadInputTokens") or 0),
                "thinking": int(u.get("thinkingTokens") or 0),
                "cost_usd": float(u.get("costUSD") or 0.0),
            }
            row["total"] = row["input"] + row["output"] + row["cache_write"] + row["cache_read"]
            per_model[model] = row
            for k in tot:
                tot[k] += row[k]
    else:
        u = obj.get("usage") or {}
        tot = {
            "input": int(u.get("input_tokens") or 0),
            "output": int(u.get("output_tokens") or 0),
            "cache_write": int(u.get("cache_creation_input_tokens") or 0),
            "cache_read": int(u.get("cache_read_input_tokens") or 0),
            "thinking": int(((u.get("output_tokens_details") or {}).get("thinking_tokens")) or 0),
        }
    tot["total"] = tot["input"] + tot["output"] + tot["cache_write"] + tot["cache_read"]
    return tot, per_model


def _json_line(line):
    """A whole-line JSON object -> dict, else None (stderr text, partial lines of a killed worker)."""
    s = line.strip()
    if not (s.startswith("{") and s.endswith("}")):
        return None
    try:
        obj = json.loads(s)
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


def _read_raw(raw_path):
    try:
        with open(raw_path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _base_context(u):
    """The context a session starts with: input + cache creation + cache read of its first assistant event."""
    return (int(u.get("input_tokens") or 0) + int(u.get("cache_creation_input_tokens") or 0)
            + int(u.get("cache_read_input_tokens") or 0))


def live_usage(raw_path, raw=None):
    """Tokens so far over every assistant event of a stream-json output (subagents included): one count
    per message.id, the last usage seen for that id wins (a message is streamed as several events).
    -> {"totals": {...}, "per_model": {model: {...}}, "models": [first-seen order], "messages": n}"""
    raw = _read_raw(raw_path) if raw is None else raw
    by_id, order, base = {}, [], None
    for line in raw.splitlines():
        obj = _json_line(line)
        if not obj or obj.get("type") != "assistant":
            continue
        msg = obj.get("message") or {}
        if not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict):
            continue
        if base is None:
            base = _base_context(msg["usage"])
        mid = msg.get("id") or "line-%d" % len(order)
        if mid not in by_id:
            order.append(mid)
        by_id[mid] = (msg.get("model") or "?", msg["usage"])
    keys = ("input", "output", "cache_write", "cache_read", "thinking")
    tot = dict.fromkeys(keys, 0)
    per_model, models = {}, []
    for mid in order:
        model, u = by_id[mid]
        row = {
            "input": int(u.get("input_tokens") or 0),
            "output": int(u.get("output_tokens") or 0),
            "cache_write": int(u.get("cache_creation_input_tokens") or 0),
            "cache_read": int(u.get("cache_read_input_tokens") or 0),
            "thinking": 0,
        }
        pm = per_model.setdefault(model, dict.fromkeys(keys, 0))
        for k in keys:
            pm[k] += row[k]
            tot[k] += row[k]
        if model not in models and model != "<synthetic>":
            models.append(model)
    for row in list(per_model.values()) + [tot]:
        row["total"] = row["input"] + row["output"] + row["cache_write"] + row["cache_read"]
    return {"totals": tot, "per_model": per_model, "models": models, "messages": len(order), "base_context": base}


def cmd_live(raw_path):
    u = live_usage(raw_path)
    print("%d %s" % (u["totals"]["total"], ",".join(u["models"]) or "-"))
    return 0


RW_FIELDS = ("read_secs", "work_secs", "read_tokens", "work_tokens", "read_turns", "work_turns",
             "orient_secs", "orient_tokens", "rw_source")


RW_SIDECAR = "readwork.jsonl"  # past attempts of this platform (FEATURES § 17.3), in its own loopster/ only
RW_WINDOW_SLACK = 1  # seconds around (started, ended): both are whole seconds, transcript times are not


def _rw_none():
    none = dict.fromkeys(RW_FIELDS)
    none["rw_source"] = "none"
    return none


def _readwork_module():
    """engine/readwork.py beside this file (the kit source has it in kit/engine/, the installed loop in
    loopster/engine/)"""
    eng = os.path.join(_HERE, "engine")
    if eng not in sys.path:
        sys.path.insert(1, eng)
    import readwork  # noqa: E402
    return readwork


def _readwork_fields(raw):
    """reading and working time of this run (FEATURES § 17.3); a missing module or any failure gives
    rw_source "none" and never fails extract"""
    none = _rw_none()
    try:
        f = _readwork_module().from_raw(raw)
        return {k: f.get(k) for k in RW_FIELDS} if isinstance(f, dict) else none
    except Exception:  # noqa: BLE001
        return none


def cmd_extract(raw_path, txt_path, info_path):
    raw = _read_raw(raw_path)
    text_parts, result_obj, result_at = [], None, None
    for line in raw.splitlines():
        obj = _json_line(line)
        if obj is None:
            text_parts.append(line)          # stderr and anything else that is not a JSON event
            continue
        if obj.get("type") == "result":      # the last result event wins
            result_obj, result_at = obj, len(text_parts)
        # every other JSON line is a stream event (system, assistant, user, stream_event, ...): skipped
    if result_obj is not None:
        res = result_obj.get("result")
        if isinstance(res, str) and res:
            text_parts.insert(result_at, res)
    with open(txt_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(text_parts).rstrip("\n") + "\n")
    info = {"json": "0"}
    lu = live_usage(raw_path, raw)
    if lu["base_context"] is not None:
        info["base_context"] = str(lu["base_context"])
    if result_obj is not None:
        tot, per_model = _usage_from_result(result_obj)
        info.update({
            "json": "1",
            "session_id": result_obj.get("session_id") or "",
            "is_error": "1" if result_obj.get("is_error") else "0",
            "num_turns": str(result_obj.get("num_turns") or 0),
            "tokens_total": str(tot["total"]),
            "cost_usd": "%.6f" % float(result_obj.get("total_cost_usd") or 0.0),
            "usage_json": json.dumps({"totals": tot, "per_model": per_model}, separators=(",", ":")),
        })
    else:
        if lu["messages"]:
            info.update({
                "live_tokens_total": str(lu["totals"]["total"]),
                "live_usage_json": json.dumps({"totals": lu["totals"], "per_model": lu["per_model"]},
                                              separators=(",", ":")),
            })
    info["rw_json"] = json.dumps(_readwork_fields(raw), separators=(",", ":"))
    with open(info_path, "w", encoding="utf-8", newline="\n") as f:
        for k, v in info.items():
            f.write("%s=%s\n" % (k, str(v).replace("\n", " ")))
    return 0


def read_info(path):
    info = {}
    try:
        for line in open(path, encoding="utf-8"):
            k, _, v = line.rstrip("\n").partition("=")
            if k:
                info[k] = v
    except OSError:
        pass
    return info


# ---- reading and working time of past attempts (FEATURES § 17.3) --------------------------------------
def rw_key(r):
    """"<session id>@<started>" of an attempt record or sidecar row (a resumed session holds several
    attempts); None without both"""
    sid, started = r.get("session_id"), r.get("started")
    if not sid or isinstance(started, bool):
        return None
    try:
        return "%s@%d" % (sid, int(float(started)))
    except (TypeError, ValueError):
        return None


def rw_of(r):
    """the nine fields of a metrics line or row that carries them (rw_source set), else None"""
    if isinstance(r, dict) and r.get("rw_source"):
        return {k: r.get(k) for k in RW_FIELDS}
    return None


def rw_compute(r, config_dir=None):
    """the nine fields of a past attempt record from its session transcript over its time window (§ 17.1);
    never raises: rw_source "none" without a transcript or on any failure"""
    try:
        started, ended = float(r.get("started")), float(r.get("ended"))
        f = _readwork_module().attempt_fields(r.get("session_id"), config_dir,
                                              window=(started - RW_WINDOW_SLACK, ended + RW_WINDOW_SLACK))
        return {k: f.get(k) for k in RW_FIELDS} if isinstance(f, dict) else _rw_none()
    except Exception:  # noqa: BLE001
        return _rw_none()


def rw_candidates(records):
    """attempt records the reading/working time can be computed for: an attempt (no `kind`) with a session
    id, a start and an end"""
    return [r for r in records if isinstance(r, dict) and not r.get("kind") and rw_key(r)
            and isinstance(r.get("ended"), (int, float)) and not isinstance(r.get("ended"), bool)]


def load_sidecar(loop_dir):
    """{key: nine fields} of DIR/readwork.jsonl (read only; a broken line is skipped)"""
    rows = {}
    for r in load_records([os.path.join(loop_dir, RW_SIDECAR)], kinds=True):
        k, f = rw_key(r) if isinstance(r, dict) else None, rw_of(r)
        if k and f:
            rows[k] = f
    return rows


RW_SUMS = ("read_secs", "work_secs", "read_tokens", "work_tokens", "orient_secs", "orient_tokens",
           "read_turns", "work_turns")
RW_COUNTS = ("attempts", "rw_attempts", "rw_timed", "rw_pending")


def _rw_int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def rw_ratios(lvl):
    """LVL with read_pct_time and read_pct_tokens (fractions from its sums, None when the divisor is 0 or
    missing) and rw_source (transcript: every attempt has times; none: no attempt has data; else partial)"""
    for name, a, b in (("read_pct_time", "read_secs", "work_secs"), ("read_pct_tokens", "read_tokens", "work_tokens")):
        x, y = lvl.get(a), lvl.get(b)
        lvl[name] = (x / (x + y)) if x is not None and y is not None and x + y > 0 else None
    n = lvl.get("attempts") or 0
    lvl["rw_source"] = None if not n else "transcript" if lvl.get("rw_timed") == n else \
        "none" if not lvl.get("rw_attempts") else "partial"
    return lvl


def rw_level(records, rw_map=None, pending=False):
    """§ 17.4 level fields of attempt RECORDS (one step, or any list): the six sums and two turn counts (None
    when no attempt has the value), attempts, rw_attempts (source transcript or stream), rw_timed (source
    transcript), rw_pending (PENDING: a computable attempt RW_MAP does not hold yet) and the ratios. An
    attempt's fields: its metrics line, else RW_MAP[rw_key] (the sidecar, the web's cache)."""
    lvl = dict.fromkeys(RW_SUMS)
    lvl.update(dict.fromkeys(RW_COUNTS, 0))
    for r in records:
        if not isinstance(r, dict) or r.get("kind"):
            continue
        lvl["attempts"] += 1
        f = rw_of(r)
        if f is None and rw_map is not None:
            k = rw_key(r)
            f = rw_map.get(k) if k else None
            if f is None and pending and rw_candidates([r]):
                lvl["rw_pending"] += 1
        src = (f or {}).get("rw_source")
        if src not in ("transcript", "stream"):
            continue
        lvl["rw_attempts"] += 1
        lvl["rw_timed"] += 1 if src == "transcript" else 0
        for k in RW_SUMS:
            v = _rw_int(f.get(k))
            if v is not None:
                lvl[k] = (lvl[k] or 0) + v
    return rw_ratios(lvl)


def rw_merge(levels):
    """one level from several (a topic from its steps, a program from its topics, …): sums and counts added,
    ratios from the sums, never averaged"""
    lvl = dict.fromkeys(RW_SUMS)
    lvl.update(dict.fromkeys(RW_COUNTS, 0))
    for x in levels:
        if not isinstance(x, dict):
            continue
        for k in RW_SUMS:
            v = _rw_int(x.get(k))
            if v is not None:
                lvl[k] = (lvl[k] or 0) + v
        for k in RW_COUNTS:
            lvl[k] += _rw_int(x.get(k)) or 0
    return rw_ratios(lvl)


def rw_backfill(loop_dir, config_dir=None):
    """append a sidecar row for every attempt of DIR/metrics.jsonl and DIR/archive/*/metrics.jsonl that has no
    fields in its metrics line and no sidecar row yet; never rewrites a metrics file. -> counts"""
    known = load_sidecar(loop_dir)
    counts = {"filled": 0, "no_transcript": 0, "already_known": 0}
    new = []
    for r in rw_candidates(load_records(history_files(loop_dir))):
        k = rw_key(r)
        if rw_of(r) or k in known:
            counts["already_known"] += 1
            continue
        f = rw_compute(r, config_dir)
        known[k] = f
        counts["no_transcript" if f.get("rw_source") == "none" else "filled"] += 1
        row = {"v": 1, "session_id": r.get("session_id"), "started": int(float(r.get("started"))),
               "program": r.get("program"), "step": r.get("step")}
        row.update(f)
        new.append(json.dumps(row, separators=(",", ":")) + "\n")
    if new:
        with open(os.path.join(loop_dir, RW_SIDECAR), "a", encoding="utf-8", newline="\n") as fh:
            fh.writelines(new)
    return counts


def cmd_rw_backfill(args):
    loop_dir, as_json, it = "loopster", False, iter(args)
    for a in it:
        if a == "--json":
            as_json = True
        elif a == "--loop-dir":
            loop_dir = next(it, None)
            if not loop_dir:
                print("rw-backfill: --loop-dir needs a directory", file=sys.stderr)
                return 64
        else:
            print("rw-backfill: unknown argument %s" % a, file=sys.stderr)
            return 64
    if not os.path.isdir(loop_dir):
        print("rw-backfill: no Loopster directory %s" % loop_dir, file=sys.stderr)
        return 66
    c = rw_backfill(loop_dir)
    if as_json:
        print(json.dumps(c, sort_keys=True))
    else:
        print("filled %d, no transcript %d, already known %d" % (c["filled"], c["no_transcript"], c["already_known"]))
    return 0


# ---- history and estimates ------------------------------------------------------------------------------
def history_files(loop_dir):
    files = [os.path.join(loop_dir, "metrics.jsonl")]
    arch = os.path.join(loop_dir, "archive")
    if os.path.isdir(arch):
        for d in sorted(os.listdir(arch)):
            p = os.path.join(arch, d, "metrics.jsonl")
            if os.path.isfile(p):
                files.append(p)
    return files


def load_records(paths, kinds=False):
    """Attempt records of the metrics files. Records with a `kind` (the verifier session, FEATURES § 11.2 rule 1)
    are not attempts and are skipped unless KINDS (then every record is returned)."""
    recs = []
    for p in paths:
        try:
            with open(p, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            r = json.loads(line)
                        except ValueError:
                            continue
                        if kinds or not (isinstance(r, dict) and r.get("kind")):
                            recs.append(r)
        except OSError:
            pass
    return recs


SPEND_KINDS = ("verify",)  # non-attempt records whose tokens and cost count in the totals (FEATURES § 2.5)


def load_spend(paths):
    """Records that count in token and cost totals and the model mix: every attempt plus the `kind: verify`
    records (the verifier session, FEATURES § 2.5). Never use them for attempt counts, pace or calibration."""
    return [r for r in load_records(paths, kinds=True)
            if isinstance(r, dict) and (not r.get("kind") or r.get("kind") in SPEND_KINDS)]


def calibration_key(rec):
    """FEATURES § 21.5: calibration is keyed by provider · model · effort (attempts.normalise), so a Codex row never
    borrows Claude's numbers; Claude's keys are its rungs' (opus-high -> claude · opus · high)."""
    try:
        attempts, _ = _attempts_module()
        n = attempts.normalise(rec)
        return (n.get("provider") or "", n.get("model") or "", n.get("effort") or "")
    except ImportError:   # an older install without engine/: the rung alone
        return ("", str(rec.get("rung") or ""), "")


def calibration(loop_dir, records=None):
    """rung -> (secs, tokens, source) from finished attempts in history, else defaults. Samples are grouped by
    calibration_key (provider · model · effort, § 21.5) and returned under each rung of that key."""
    recs = records if records is not None else load_records(history_files(loop_dir))
    by_key, rung_key = {}, {}
    for r in recs:
        if r.get("outcome") == "done" and r.get("rung"):
            k = rung_key.get(r["rung"])
            if k is None:
                k = rung_key[r["rung"]] = calibration_key(r)
            by_key.setdefault(k, []).append(r)
    cal = {}
    for rung in set(LADDER) | set(rung_key):
        k = rung_key.get(rung)
        rows = by_key.get(k, []) if k is not None else []
        dmin, dtok = DEFAULTS.get(rung, DEFAULT_OTHER)
        secs, tok, src = dmin * 60, dtok, "default"
        if len(rows) >= CALIBRATE_MIN:
            secs = int(statistics.median([r.get("secs") or 0 for r in rows]))
            toks = [r.get("tokens_total") for r in rows if isinstance(r.get("tokens_total"), int) and r.get("tokens_total") > 0]
            if len(toks) >= CALIBRATE_MIN:
                tok = int(statistics.median(toks))
            src = "calibrated(%d)" % len(rows)
        cal[rung] = (secs, tok, src)
    return cal


def _pos_int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0


def _p75(vals):
    return statistics.quantiles(vals, n=4, method="inclusive")[2] if len(vals) > 1 else vals[0]


def calibration_table(records, ladder=None):
    """Measured size of finished steps per rung (status.py --calibration). A unit is one done row plus the
    continue rows of the same program, step and attempt (minutes, tokens and turns summed); rows with any
    other outcome are ignored. Rows in ladder order, rungs off the ladder after it alphabetically. Rows are
    grouped by provider · model · effort (calibration_key, § 21.5; for Claude one row per rung as before) and
    carry provider, model, effort and tier."""
    order = list(ladder or LADDER)
    conts = {}
    for r in records:
        if r.get("outcome") == "continue":
            conts.setdefault((r.get("program"), r.get("step"), r.get("attempt")), []).append(r)
    by, first, info, keys = {}, {}, {}, {}
    for r in records:
        if r.get("outcome") != "done" or not r.get("rung"):
            continue
        rows = [r] + conts.get((r.get("program"), r.get("step"), r.get("attempt")), [])
        secs = sum(_pos_int(x.get("secs")) for x in rows)
        tok = sum(_pos_int(x.get("tokens_total")) for x in rows)
        turns = sum(_pos_int(x.get("num_turns")) or _pos_int(x.get("turns")) for x in rows)
        costs = [cost_usd(x) for x in rows]
        cost = None if any(c is None for c in costs) else sum(costs)   # § 21.5: a step priced in full, else unknown
        key = keys.get(r["rung"])
        if key is None:
            key = keys[r["rung"]] = calibration_key(r)
        rung = first.setdefault(key, r["rung"])
        by.setdefault(rung, []).append((secs / 60.0, tok, turns, cost))
        info.setdefault(rung, (key, r))
    rungs = [k for k in order if k in by] + sorted(k for k in by if k not in order)
    out = []
    for k in rungs:
        units = by[k]
        (prov, model, effort), rec = info[k]
        tier = None
        try:
            _attempts_module()
            import tiers  # noqa: E402  (engine/ is on the path now)
            tier = tiers.tier_of_record(rec)
        except ImportError:
            pass
        mins = [u[0] for u in units]
        toks = [u[1] for u in units if u[1] > 0]
        turns = [u[2] for u in units if u[2] > 0]
        costs = [u[3] for u in units if u[3] is not None]
        out.append({
            "rung": k, "provider": prov or None, "model": model or None, "effort": effort or None, "tier": tier,
            "done": len(units),
            "minutes_median": statistics.median(mins), "minutes_p75": _p75(mins),
            "tokens_median": int(round(statistics.median(toks))) if toks else None,
            "tokens_p75": int(round(_p75(toks))) if toks else None,
            "turns_median": int(round(statistics.median(turns))) if turns else None,
            "turns_p75": int(round(_p75(turns))) if turns else None,
            # § 21.5 Cost per finished step: the median list-price equivalent of the steps priced in full (None = n/a)
            "cost_median": round(statistics.median(costs), 4) if costs else None,
            "few_data": len(units) < CALIBRATE_MIN,
        })
    return out


# ---- quality (kit 3.1, docs/lean-workers.md § Quality) ---------------------------------------------
DONE_OUTCOMES = ("done", "done_orphan")
RETRY_OUTCOMES = ("no_progress", "handoff", "killed", "blocked", "verify_failed")
VERIFY_MARKS = {"pass": "✓", "unchecked": "?", "fail": "✗", "error": "!"}


def verify_marks(rows):
    """FEATURES § 2.5: the runner-verification result of each attempt in ROWS, in order, as marks (✓ pass,
    ? unchecked, ✗ fail, ! error); "" when no attempt was verified (LOOPSTER_VERIFY off, 3.x records)."""
    out = []
    for r in rows:
        v = "fail" if r.get("outcome") == "verify_failed" else r.get("verify")
        if v in VERIFY_MARKS:
            out.append(VERIFY_MARKS[v])
    return "".join(out)


DEFECT_RE = re.compile(r"^- Defect: ((?i:critical|important)) in (S[0-9A-Za-z]+|unknown) (?:—|-) (.+)$")
REVIEW_RE = re.compile(r"(^|[^A-Za-z])[Rr]eview")
STEP_LINE_RE = re.compile(r"^- \[[ x~]\] \*\*(S[0-9A-Za-z]+)\*\*\s*(.*)$")
PROGRAM_RE = re.compile(r"^<!-- program: ([a-z0-9-]+) -->$")


def _lines(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().splitlines()
    except OSError:
        return []


def program_dirs(loop_dir):
    """The active program's directory (the loop dir) and every archived program's, oldest first."""
    dirs = []
    arch = os.path.join(loop_dir, "archive")
    if os.path.isdir(arch):
        dirs += [os.path.join(arch, d) for d in sorted(os.listdir(arch)) if os.path.isdir(os.path.join(arch, d))]
    return dirs + [loop_dir]


def parse_defects(progress_path):
    """[(severity, step id or "unknown", text)] from the `- Defect:` lines of one PROGRESS.md."""
    out = []
    for line in _lines(progress_path):
        m = DEFECT_RE.match(line.rstrip())
        if m:
            out.append((m.group(1).lower(), m.group(2), m.group(3)))
    return out


def _step_head(text):
    """A step's name for the review test: text after its [refs] / {tag}, up to the first ": " or ". "."""
    body = re.sub(r"^\s*(?:(?:\[[^\]]*\]|\{[^{}]*\})\s*)+", "", text)
    return re.split(r":\s|\.\s", body, maxsplit=1)[0]


def review_followups(tasks_lines):
    """Steps whose id is a review step's id plus one letter (S003 -> S003a). A review step is one whose name
    (not its whole text: design steps often mention reviews) matches REVIEW_RE."""
    steps = [m.groups() for m in (STEP_LINE_RE.match(l) for l in tasks_lines) if m]
    reviews = {sid for sid, text in steps if REVIEW_RE.search(_step_head(text))}
    return sum(1 for sid, _ in steps if len(sid) > 1 and sid[-1].isalpha() and sid[-1].islower() and sid[:-1] in reviews)


def quality_table(loop_dir, ladder=None):
    """Quality per rung that finished steps (status.py Quality table, --json key `quality`), over the active
    and archived programs. A finished step belongs to the rung of its done row; a defect counts against the
    step it names in the same program; defects in unknown or unfinished steps go to `defects_unattributed`."""
    order = list(ladder or LADDER)
    by = {}
    unattributed = followups = 0
    for d in program_dirs(loop_dir):
        tasks = _lines(os.path.join(d, "TASKS.md"))
        program = next((m.group(1) for m in (PROGRAM_RE.match(l) for l in tasks) if m), None)
        followups += review_followups(tasks)
        rows = [r for r in load_records([os.path.join(d, "metrics.jsonl")])
                if program is None or r.get("program") == program]
        done = {}
        for r in rows:
            if r.get("outcome") in DONE_OUTCOMES and r.get("rung"):
                done[r.get("step")] = r["rung"]
        for step, rung in done.items():
            g = by.setdefault(rung, {"done": 0, "retries": 0, "critical": 0, "important": 0})
            g["done"] += 1
            g["retries"] += sum(1 for r in rows if r.get("step") == step and r.get("outcome") in RETRY_OUTCOMES)
        for sev, step, _ in parse_defects(os.path.join(d, "PROGRESS.md")):
            if step in done:
                by[done[step]][sev] += 1
            else:
                unattributed += 1
    rungs = [k for k in order if k in by] + sorted(k for k in by if k not in order)
    out = []
    for k in rungs:
        g = by[k]
        n = g["done"]
        out.append({"rung": k, "done": n, "retries": g["retries"], "retry_rate": round(g["retries"] * 100.0 / n, 1),
                    "critical": g["critical"], "important": g["important"],
                    "critical_per_10": round(g["critical"] * 10.0 / n, 1),
                    "important_per_10": round(g["important"] * 10.0 / n, 1)})
    return {"rows": out, "defects_unattributed": unattributed, "followups_by_reviews": followups}


TRIAL_ARMS = ["shifted", "control", "pinned", "off"]


def _trial_steps(loop_dir):
    """[(arm, retries, defects, tokens, cost)] per finished step over the active and archived programs. A step
    belongs to the arm of its done row (no trial_arm = off); tokens and cost sum all the step's rows; a defect
    counts against the step it names in the same program."""
    out = []
    for d in program_dirs(loop_dir):
        tasks = _lines(os.path.join(d, "TASKS.md"))
        program = next((m.group(1) for m in (PROGRAM_RE.match(l) for l in tasks) if m), None)
        rows = [r for r in load_records([os.path.join(d, "metrics.jsonl")])
                if program is None or r.get("program") == program]
        done = {}
        for r in rows:
            if r.get("outcome") in DONE_OUTCOMES:
                done[r.get("step")] = r.get("trial_arm") or "off"
        defects = {}
        for _, step, _ in parse_defects(os.path.join(d, "PROGRESS.md")):
            defects[step] = defects.get(step, 0) + 1
        for step, arm in done.items():
            mine = [r for r in rows if r.get("step") == step]
            out.append((arm, sum(1 for r in mine if r.get("outcome") in RETRY_OUTCOMES), defects.get(step, 0),
                        sum(r["tokens_total"] for r in mine if isinstance(r.get("tokens_total"), (int, float))),
                        sum(c for c in map(cost_usd, mine) if c is not None)))
    return out


def trial_table(loop_dir):
    """The rung trial per arm that has finished steps (status.py Trial table, --json key `trial`)."""
    by = {}
    for arm, retries, defects, tok, cost in _trial_steps(loop_dir):
        by.setdefault(arm, []).append((retries, defects, tok, cost))
    rows = []
    for arm in [a for a in TRIAL_ARMS if a in by] + sorted(a for a in by if a not in TRIAL_ARMS):
        g = by[arm]
        n = len(g)
        retries, defects = sum(x[0] for x in g), sum(x[1] for x in g)
        rows.append({"arm": arm, "done": n, "retries": retries, "retry_rate": round(retries * 100.0 / n, 1),
                     "defects": defects, "defects_per_10": round(defects * 10.0 / n, 1),
                     "median_tokens": int(statistics.median([x[2] for x in g])),
                     "median_cost": round(statistics.median([x[3] for x in g]), 4)})
    return {"rows": rows}


TRIAL_MIN_DONE = 20


def _trial_mode(loop_dir):
    mode = os.environ.get("LOOPSTER_RUNG_TRIAL", "")
    for line in _lines(os.path.join(loop_dir, "models.conf")):
        m = re.match(r"^\s*LOOPSTER_RUNG_TRIAL=[\"']?([a-z]*)", line)
        if m:
            mode = m.group(1)
    return mode or "alternate"


def trial_check(loop_dir, mode=None):
    """The safety stop (docs/lean-workers.md § Rung trial): the reason to stop the trial, or None. Control = the
    `control` arm; with mode `all` (no control arm) the `off` arm (steps before the trial). Fires when both arms
    have >= 20 done steps, the shifted rate per step is more than 50% over the control rate, and the shifted arm
    has at least 2 more defects than the control rate predicts for its size."""
    mode = mode or _trial_mode(loop_dir)
    ctrl = "off" if mode == "all" else "control"
    sn = sd = cn = cd = 0
    for arm, _, defects, _, _ in _trial_steps(loop_dir):
        if arm == "shifted":
            sn, sd = sn + 1, sd + defects
        elif arm == ctrl:
            cn, cd = cn + 1, cd + defects
    if sn < TRIAL_MIN_DONE or cn < TRIAL_MIN_DONE:
        return None
    # integers only: sd/sn > 1.5 * cd/cn  and  sd - (cd/cn) * sn >= 2
    if 2 * sd * cn > 3 * cd * sn and sd * cn - cd * sn >= 2 * cn:
        return "shifted %.1f/10 vs control %.1f/10 over %d/%d steps" % (sd * 10.0 / sn, cd * 10.0 / cn, sn, cn)
    return None


def cmd_trial_check(loop_dir, mode=None):
    why = trial_check(loop_dir, mode)
    if why:
        print("stop " + why)
    return 0


# ---- budget guards (kit 3.7, CONTROLS § 2.2 checks 4-6) ------------------------------------------------
GUARD_KEYS = ("LOOPSTER_PROGRAM_TOKEN_BUDGET", "LOOPSTER_PROGRAM_COST_BUDGET", "LOOPSTER_DAY_TOKEN_CAP", "LOOPSTER_DAY_COST_CAP",
              "LOOPSTER_GUARD_WEEKLY", "LOOPSTER_GUARD_5H", "LOOPSTER_GUARD_MAX_AGE")
DAY = 86400


def parse_count(s):
    """'200M' / '800k' / '1G' / '1500000' / '1.5m' -> int, or 0 when empty or unreadable (= off)."""
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([kKmMgG]?)", str(s or "").strip())
    if not m:
        return 0
    return int(float(m.group(1)) * {"": 1, "k": 10 ** 3, "m": 10 ** 6, "g": 10 ** 9}[m.group(2).lower()])


def _num(s):
    try:
        v = float(str(s or "0").strip().rstrip("%"))
    except ValueError:
        return 0.0
    return v if v > 0 else 0.0


def fmt_tokens(n):
    for div, unit in ((10 ** 9, "G"), (10 ** 6, "M"), (10 ** 3, "k")):
        if n >= div:
            return ("%.1f" % (n / div)).rstrip("0").rstrip(".") + unit
    return str(int(n))


def _tok(r):
    v = r.get("tokens_total")
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0


def _cost(r):
    v = cost_usd(r)
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else 0.0


def _day_until(recs, now, cap, val):
    """The time the rolling 24-hour sum drops below CAP again: when enough of the oldest records have left."""
    total = sum(val(r) for r in recs)
    for r in sorted(recs, key=lambda r: r["ended"]):
        total -= val(r)
        if total < cap:
            return r["ended"] + DAY
    return now + DAY


def guard_check(loop_dir, program, vals, now=None, usage_path=None):
    """(warnings, None | (kind, until, key, reason)): the first tripped guard in the order program token budget,
    program cost budget, 24-hour token cap, 24-hour cost cap, weekly plan guard, 5-hour plan guard."""
    now = int(time.time()) if now is None else int(now)
    warns = []
    p_tok, p_cost = parse_count(vals.get("LOOPSTER_PROGRAM_TOKEN_BUDGET")), _num(vals.get("LOOPSTER_PROGRAM_COST_BUDGET"))
    d_tok, d_cost = parse_count(vals.get("LOOPSTER_DAY_TOKEN_CAP")), _num(vals.get("LOOPSTER_DAY_COST_CAP"))
    if p_tok or p_cost:
        mine = [r for r in load_records([os.path.join(loop_dir, "metrics.jsonl")]) if r.get("program") == program]
        used = sum(_tok(r) for r in mine)
        if p_tok and used >= p_tok:
            return warns, ("budget", 0, "LOOPSTER_PROGRAM_TOKEN_BUDGET", "program token budget %s reached (%s used by %s)"
                           % (fmt_tokens(p_tok), fmt_tokens(used), program))
        spent = sum(_cost(r) for r in mine)
        if p_cost and spent >= p_cost:
            return warns, ("budget", 0, "LOOPSTER_PROGRAM_COST_BUDGET", "program cost budget $%.2f reached ($%.2f used by %s)"
                           % (p_cost, spent, program))
    if d_tok or d_cost:
        day = []
        for r in load_records(history_files(loop_dir)):
            e = r.get("ended")
            if isinstance(e, int) and not isinstance(e, bool) and now - DAY < e <= now:
                day.append(r)
        for cap, val, key, what in ((d_tok, _tok, "LOOPSTER_DAY_TOKEN_CAP", "tokens"), (d_cost, _cost, "LOOPSTER_DAY_COST_CAP", "cost")):
            used = sum(val(r) for r in day)
            if cap and used >= cap:
                shown = (fmt_tokens(cap), fmt_tokens(used)) if what == "tokens" else ("$%.2f" % cap, "$%.2f" % used)
                return warns, ("budget", _day_until(day, now, cap, val), key,
                               "24-hour %s cap %s reached (%s in the last 24 h)" % (what, shown[0], shown[1]))
    weekly, five = _num(vals.get("LOOPSTER_GUARD_WEEKLY")), _num(vals.get("LOOPSTER_GUARD_5H"))
    if weekly or five:
        path = usage_path or _plan_usage_default()
        max_age = parse_duration(vals.get("LOOPSTER_GUARD_MAX_AGE") or "30m") or 1800
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            updated = int(data.get("updated"))
        except (OSError, ValueError, TypeError, AttributeError):
            data = None
        if data is None:
            warns.append("nodata plan-usage guard ignored: no plan-usage data (%s)" % path)
        elif now - updated > max_age:
            warns.append("stale plan-usage guard ignored: plan-usage data is %d min old (LOOPSTER_GUARD_MAX_AGE %s)"
                         % ((now - updated) // 60, vals.get("LOOPSTER_GUARD_MAX_AGE") or "30m"))
        else:
            for limit, field, key, label in ((weekly, "seven_day", "LOOPSTER_GUARD_WEEKLY", "weekly"),
                                             (five, "five_hour", "LOOPSTER_GUARD_5H", "5-hour")):
                w = data.get(field)
                if not limit or not isinstance(w, dict):
                    continue
                try:
                    pct = float(w.get("used_percentage"))
                except (TypeError, ValueError):
                    continue
                if pct >= limit:
                    try:
                        until = int(w.get("resets_at") or 0)
                    except (TypeError, ValueError):
                        until = 0
                    return warns, ("guard", until if until > now else 0, key,
                                   "%s plan usage %g%% >= %g%% (%s)" % (label, pct, limit, key))
    return warns, None


def cmd_guard(loop_dir, program, pairs):
    vals, now, usage = {}, None, None
    for p in pairs:
        k, _, v = p.partition("=")
        if k in GUARD_KEYS:
            vals[k] = v
        elif k == "now" and v.isdigit():
            now = int(v)
        elif k == "usage" and v:
            usage = v
    warns, hit = guard_check(loop_dir, program, vals, now, usage)
    for w in warns:
        print("warn " + w)
    print("ok" if hit is None else "wait %s %d %s %s" % hit)
    return 0


def estimate(loop_dir, rung, tag=None, cal=None):
    cal = cal or calibration(loop_dir)
    secs, tok, src = cal.get(rung, (DEFAULT_OTHER[0] * 60, DEFAULT_OTHER[1], "default"))
    tag = tag or {}
    t_secs, t_tok = parse_duration(tag.get("est")), parse_tokens(tag.get("tok"))
    if t_secs:
        secs = t_secs
    if t_tok:
        tok = t_tok
    if t_secs or t_tok:
        src = "tag" if (t_secs and t_tok) else src + "+tag"
    return secs, tok, src


def cmd_estimate(loop_dir, rung, tagtext=""):
    secs, tok, src = estimate(loop_dir, rung, parse_tag(tagtext) if tagtext else None)
    print("%d %d %s" % (secs, tok, src))
    return 0


# ---- record / archive -----------------------------------------------------------------------------------
INT_KEYS = {"attempt", "rc", "secs", "est_secs", "est_tokens", "started", "ended", "wait_secs", "turns", "base_context", "continues",
            "verify_checks", "verify_secs", "tokens_total", "parallel", "merge_secs",
            "guard_nudges", "guard_looping"}   # loop guard (FEATURES § 18.3): only on attempts where it fired
BOOL_KEYS = {"worktree", "fallback"}   # parallel steps (FEATURES § 5.7), limit fallback (§ 6.7): "1"/"0" -> true/false
# Every other field stays a string, e.g. `brief` (on | stale | off, FEATURES § 15.3), which only attempts of a
# program with a brief carry (a program without one has no such field).


# Why an attempt ended (kit 4.5, OWNER-UX § 6f.1): the runner's outcome -> the record's `end`. A handoff (the
# worker committed without ticking) is refined by the status of its PROGRESS entry (runner pair entry_status=).
END_OF = {"done": "ticked", "done_orphan": "ticked", "handoff": "handoff", "no_progress": "no-progress",
          "limit": "limit", "limit_fable": "fable-limit", "env_fault": "env-fault", "killed": "safety-cap",
          "owner_kill": "owner-kill", "merge_conflict": "merge-conflict", "waiting": "waiting",
          "continue": "continue", "verify_failed": "verify-failed", "interrupted": "interrupted",
          "blocked": "blocked", "fallback_failed": "fallback-failed"}
END_OF_ENTRY = {"INCOMPLETE": "incomplete", "FAILED": "failed", "STUCK": "stuck"}


def end_of(outcome, entry_status=""):
    """The `end` value of an attempt record: why it ended (ticked, handoff, incomplete, failed, no-progress, limit,
    fable-limit, env-fault, safety-cap, owner-kill, merge-conflict, …)."""
    outcome = str(outcome or "")
    if outcome == "handoff":
        return END_OF_ENTRY.get(str(entry_status or "").strip().upper(), "handoff")
    return END_OF.get(outcome, outcome.replace("_", "-")) or None


def _attempts_module():
    """engine/attempts.py and engine/agents beside this file (kit/engine/ in the source, loopster/engine/ installed)"""
    eng = os.path.join(_HERE, "engine")
    if eng not in sys.path:
        sys.path.insert(1, eng)
    import attempts  # noqa: E402
    import agents  # noqa: E402
    return attempts, agents


def _prices_module():
    """engine/prices.py beside this file (FEATURES § 20.2: the one cost definition), or None (an older install)."""
    try:
        _attempts_module()
        import prices  # noqa: E402
        return prices
    except Exception:  # noqa: BLE001
        return None


def cost_usd(r):
    """The cost of one metrics line, engine/prices.cost_of (§ 20.2 rules 1-5): a float, or None when unknown.
    Without engine/prices.py: the recorded cost_usd, as before 4.8."""
    p = _prices_module()
    if p is not None:
        return p.cost_of(r)["usd"]
    v = (r or {}).get("cost_usd")
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def cost_sum(recs):
    """engine/prices.sum_costs: {usd, priced, total, partial, text, tooltip} ('*' / "n of m attempts priced")."""
    p = _prices_module()
    if p is not None:
        return p.sum_costs(list(recs))
    cs = [cost_usd(r) for r in recs]
    known = [c for c in cs if c is not None]
    return {"usd": sum(known) if known else None, "priced": len(known), "total": len(cs),
            "partial": bool(known) and len(known) < len(cs), "text": "", "tooltip": ""}


def attempt_identity(rec, info):
    """Fill the seven § 20.1 fields of a new metrics line in place: agent, provider, model and effort from the rung
    (engine/attempts.identity, the machine agents.conf for custom agents' efforts and providers), model_id = the
    per_model id with the most tokens, account and actor as the runner passed them (default / unknown)."""
    try:
        attempts, agents = _attempts_module()
    except Exception:  # noqa: BLE001  (an incomplete install: the line is still written, without the fields)
        return
    try:
        conf = agents.load_conf()
    except Exception:  # noqa: BLE001  (a broken agents.conf never stops a metrics line)
        conf = {}
    ident = attempts.identity(rec.get("rung") or "", conf)
    agent = rec.get("agent") or info.get("agent") or ident["agent"]
    rec["agent"] = agent
    rec["provider"] = ident["provider"] if agent == ident["agent"] else attempts.provider_of(agent, conf)
    rec["model"] = ident["model"] or rec.get("model") or ""
    rec["model_id"] = attempts.model_id_of(rec.get("per_model")) or rec["model"]
    rec["effort"] = ident["effort"]
    rec["account"] = rec.get("account") or attempts.DEFAULT_ACCOUNT
    rec["actor"] = rec.get("actor") or attempts.UNKNOWN_ACTOR


def cmd_record(loop_dir, info_path, pairs):
    rec = {}
    for p in pairs:
        k, _, v = p.partition("=")
        if not k:
            continue
        if k in INT_KEYS:
            try:
                v = int(v)
            except ValueError:
                v = None
        elif k in BOOL_KEYS:
            v = v in ("1", "true", "yes")
        rec[k] = v
    entry_status = rec.pop("entry_status", "")
    if not rec.get("kind") and rec.get("outcome") and not rec.get("end"):
        rec["end"] = end_of(rec["outcome"], entry_status)
    if not rec.get("escalate_to"):
        rec.pop("escalate_to", None)
    if rec.get("kind"):  # a non-attempt record (kind=verify: the verifier session, FEATURES § 2.5): fields as given
        for k in ("cost_usd", "secs"):
            try:
                rec[k] = float(rec[k]) if rec.get(k) not in (None, "") else None
            except ValueError:
                rec[k] = None
        attempt_identity(rec, {})
        rec.setdefault("ended", int(time.time()))
        with open(os.path.join(loop_dir, "metrics.jsonl"), "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(rec, separators=(",", ":"), ensure_ascii=False) + "\n")
        return 0
    info = read_info(info_path) if info_path and info_path != "-" else {}
    if info.get("json") == "1":
        rec["session_id"] = info.get("session_id") or None
        rec["num_turns"] = int(info.get("num_turns") or 0)
        rec["tokens_total"] = int(info.get("tokens_total") or 0)
        rec["tokens_source"] = "result"
        rec["cost_usd"] = float(info.get("cost_usd") or 0.0)
        try:
            u = json.loads(info.get("usage_json") or "{}")
            rec["tokens"] = u.get("totals")
            rec["per_model"] = u.get("per_model")
        except ValueError:
            pass
    elif info.get("live_tokens_total"):
        # no result event (killed worker, safety cap, limit mid-step): the tokens streamed so far
        rec["tokens_total"] = int(info.get("live_tokens_total") or 0)
        rec["tokens_source"] = "live"
        rec["cost_usd"] = None
        try:
            u = json.loads(info.get("live_usage_json") or "{}")
            rec["tokens"] = u.get("totals")
            rec["per_model"] = u.get("per_model")
        except ValueError:
            pass
    else:
        rec["tokens_total"] = None
        rec["cost_usd"] = None
    if info.get("base_context", "").isdigit():
        rec["base_context"] = int(info["base_context"])
    if info.get("rw_json"):  # reading and working time (FEATURES § 17.3): the nine fields from extract
        try:
            rw = json.loads(info["rw_json"])
            if isinstance(rw, dict):
                rec.update({k: rw.get(k) for k in RW_FIELDS})
        except ValueError:
            pass
    # the attempt record (FEATURES § 20.1): agent (Claude too, from 4.8), provider, model, model_id, effort, account,
    # actor; other agents (§ 6.7): cost_source absent = reported, fallback only when true
    attempt_identity(rec, info)
    if info.get("cost_source") and info["cost_source"] != "reported":
        rec["cost_source"] = info["cost_source"]
    if re.match(r"^\d{4}-\d{2}-\d{2}$", info.get("price_date") or ""):  # § 20.2: the price entry's date
        rec["price_date"] = info["price_date"]
    if isinstance(rec.get("tokens"), dict) and rec["tokens"].get("reasoning"):
        rec["tokens_reasoning"] = rec["tokens"]["reasoning"]
    if rec.get("fallback") is False:
        del rec["fallback"]
    rec.setdefault("ended", int(time.time()))
    with open(os.path.join(loop_dir, "metrics.jsonl"), "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(rec, separators=(",", ":"), ensure_ascii=False) + "\n")
    return 0


def cmd_archive(loop_dir, program, dest):
    src = os.path.join(loop_dir, "metrics.jsonl")
    if not os.path.isfile(src):
        return 0
    keep, move = [], []
    for line in open(src, encoding="utf-8"):
        if not line.strip():
            continue
        try:
            prog = json.loads(line).get("program")
        except ValueError:
            prog = None
        (move if prog == program else keep).append(line if line.endswith("\n") else line + "\n")
    if move:
        os.makedirs(dest, exist_ok=True)
        with open(os.path.join(dest, "metrics.jsonl"), "a", encoding="utf-8", newline="\n") as f:
            f.writelines(move)
    with open(src + ".tmp", "w", encoding="utf-8", newline="\n") as f:
        f.writelines(keep)
    os_compat.replace(src + ".tmp", src)
    print("1" if move else "0")
    return 0


def main(argv):
    os_compat.utf8_stdio()
    if len(argv) < 2:
        print(__doc__.strip(), file=sys.stderr)
        return 64
    cmd, args = argv[1], argv[2:]
    if cmd == "extract" and len(args) == 3:
        return cmd_extract(*args)
    if cmd == "live" and len(args) == 1:
        return cmd_live(*args)
    if cmd == "estimate" and len(args) in (2, 3):
        return cmd_estimate(*args)
    if cmd == "record" and len(args) >= 2:
        return cmd_record(args[0], args[1], args[2:])
    if cmd == "archive" and len(args) == 3:
        return cmd_archive(*args)
    if cmd == "trial-check" and len(args) in (1, 2):
        return cmd_trial_check(*args)
    if cmd == "rw-backfill":
        return cmd_rw_backfill(args)
    if cmd == "guard" and len(args) >= 2:
        return cmd_guard(args[0], args[1], args[2:])
    print(__doc__.strip(), file=sys.stderr)
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv))
