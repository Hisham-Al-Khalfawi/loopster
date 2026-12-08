#!/usr/bin/env python3
"""Learned pitfalls (FEATURES § 18.1): mine failed tool calls of the loop's attempts, pair each failure with the fix
that later worked, confirm a pair after 3 attempts, drop it on a contradiction, and keep the confirmed ones in the
`## Learned pitfalls {#k-pitfalls}` area of loopster/knowledge/facts.md (through knowledge.learned_put/learned_remove).

Rule-based: no model, no network, no project command. Reads loopster/metrics.jsonl (and the archived programs'), the
PROGRESS files and the attempt transcripts; stores only counts, signatures and short normalized patterns in
loopster/.state/pitfalls.json (never transcript text).

    python3 -B loopster/engine/pitfalls.py apply [--dry-run] [--json] [--repo <dir>]
    python3 -B loopster/engine/pitfalls.py apply --runner --program <slug> --step <id> --queue <file> [--repo <dir>]
    python3 -B loopster/engine/pitfalls.py list [--json] | candidates [--all] [--json]
    python3 -B loopster/engine/pitfalls.py prompt --tasks loopster/TASKS.md --step <id>   (the proposer's review line)
    python3 -B loopster/engine/pitfalls.py drop <anchor|key> [--by owner|review] [--reason <text>]
    python3 -B loopster/engine/pitfalls.py propose --failure <text> --fix <text> --evidence <id>[,<id>…] [--json]

Exit codes (§ 0.2): 0 ok, 2 usage, 3 unknown anchor or key, 4 internal error.
"""
import argparse
import datetime
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common     # noqa: E402
import knowledge  # noqa: E402
import gates      # noqa: E402  (append_queue: the owner-queue file, de-duplicated)
import readwork   # noqa: E402

LIMIT = 20                 # pitfalls written at most
CONFIRM = 3                # confirmations from distinct attempts
LOOKAHEAD = 5              # in-attempt pairing: the next 5 tool calls
BUDGET_SECS = 2.0          # transcript reading per apply call
NORM_MAX = 100
ERROR_READ = 300
SEEN_IDS_MAX = 50
FIX_EXTRA = 3
SHELLS = {"bash": "bash", "powershell": "powershell"}
UNFINISHED_STATUS = ("INCOMPLETE", "FAILED", "ENV_FAULT")
NOT_UNFINISHED = ("done", "continue", "waiting")
ERROR_RE = re.compile(r"not found|no such file|permission denied|error|failed|fatal|cannot|unable|traceback|exception"
                      r"|refused|timed out", re.I)
EXIT_RE = re.compile(r"^\s*Exit code -?\d+\s*$")
QUOTED_RE = re.compile(r"\"[^\"\n]*\"|'[^'\n]*'|`[^`\n]*`")
PATH_RE = re.compile(r"\S*[/\\]\S*")
HEX_RE = re.compile(r"\b(?=[0-9a-fA-F]*[0-9])[0-9a-fA-F]{7,}\b")
ID_RE = re.compile(r"\bS[0-9][0-9A-Za-z]*\b")
NUM_RE = re.compile(r"\d+(?:\.\d+)*")
TRAIL = ":;,.)]'\""
ENTRY_RE = re.compile(r"^### (\S+) — ([A-Z_]+) — (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) UTC")
WHY_RE = re.compile(r"^- (Error|Fault|Why): (.*)$")
EVID_RE = re.compile(r"^([a-z0-9][a-z0-9-]*) (S[0-9][0-9a-z]*)/(\d+)$")
LEARNED_PARSE = re.compile(r"^Learned: (\d{4}-\d{2}-\d{2}) · confirmations (\d+) · evidence (.+)$")
WHEN_PARSE = re.compile(r'^- When: `(.+?)` fails with "(.*)"\.$')
FIX_PARSE = re.compile(r"^- Do instead: `(.+)`\.$")


# ---------------------------------------------------------------------------------------------- normalizing

def _mask(text):
    try:
        import problems
        return problems._mask(text, dict(os.environ))
    except Exception:                                    # noqa: BLE001 — masking falls back to the shared shapes
        return problems_free_mask(text)


def problems_free_mask(text):
    return re.sub(r"\b(sk-[A-Za-z0-9_-]{6,}|[A-Za-z0-9]{40,})", "***", text)


def _path_word(m):
    w = m.group(0)
    tail = len(w) - len(w.rstrip(TRAIL))
    return "<path>" + (w[len(w) - tail:] if tail else "")


def normalize(text):
    """§ 18.1 Normalizing; None when the result still looks secret or personal (it is never stored)."""
    t = _mask(str(text or ""))
    t = QUOTED_RE.sub("<str>", t)
    t = PATH_RE.sub(_path_word, t)
    t = HEX_RE.sub("<hex>", t)
    t = ID_RE.sub("<id>", t)
    t = NUM_RE.sub("<n>", t)
    t = " ".join(t.split())[:NORM_MAX].rstrip()
    if knowledge.brief.secret_findings(t) or knowledge.HOME_RE.search(t) or knowledge.EMAIL_RE.search(t):
        return None
    return t


def signature(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _result_text(content):
    if isinstance(content, list):
        return "\n".join(str(b.get("text") or "") for b in content if isinstance(b, dict))
    return str(content or "")


def error_line(content):
    """The error line of a failed tool call's result (raw; at most 300 characters)."""
    lines = [ln for ln in _result_text(content).split("\n")]
    while lines and not lines[0].strip():
        lines.pop(0)
    if lines and EXIT_RE.match(lines[0]):
        lines.pop(0)
    nonblank = [ln.strip() for ln in lines if ln.strip()]
    if not nonblank:
        return ""
    hit = next((ln for ln in nonblank if ERROR_RE.search(ln)), None)
    if hit is not None and hit.lower().startswith("traceback"):
        hit = nonblank[-1]
    return (hit if hit is not None else nonblank[-1])[:ERROR_READ]


# ---------------------------------------------------------------------------------------------- command shapes

def _simple_commands(cmd, shell):
    """The simple commands of a command line (word lists), split as § 17.2; plain split when it cannot be read."""
    try:
        outer, _ = readwork._scan(cmd, shell)
        toks = readwork._tokens(outer)
    except Exception:                                    # noqa: BLE001 — unreadable: one plain command
        return [cmd.split()]
    out, cur, i = [], [], 0
    while i < len(toks):
        t = toks[i]
        if readwork._is_op(t):
            if all(ch in readwork.SEP_CHARS for ch in t):
                if cur:
                    out.append(cur)
                cur = []
            elif t in readwork.REDIRECT_OPS:
                i += 1                                   # skip the redirection target
            i += 1
            continue
        cur.append(t)
        i += 1
    if cur:
        out.append(cur)
    return out


def _base(word):
    return word.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]


def _neutral(words):
    w = words[0]
    return w in ("cd", "true", ":", "Set-Location") or (readwork.ASSIGN.match(w) and len(words) == 1)


def command_shape(cmd, shell="bash"):
    """(shape, tail words) of a command line (§ 18.1 Command shape); None when it holds only neutral commands."""
    for words in _simple_commands(str(cmd or ""), shell):
        words = list(words)
        while len(words) > 1 and readwork.ASSIGN.match(words[0]):
            words.pop(0)
        if not words or _neutral(words):
            continue
        head = _base(words[0])
        rest = words[1:]
        if head in ("python3", "python", "py"):
            j = 0
            while j < len(rest) and rest[j].startswith("-") and rest[j] != "-m":
                j += 1
            if j + 1 < len(rest) and rest[j] == "-m":
                return f"{head} -m {rest[j + 1]}", rest[:j] + rest[j + 2:]
        if rest and not rest[0].startswith("-") and not re.search(r"[/\\.]", rest[0]):
            return f"{head} {rest[0]}", rest[1:]
        return head, rest
    return None


def _words(cmd, shell):
    """Signatures of a command line's words and their basenames (raw words are never kept)."""
    out = set()
    for words in _simple_commands(str(cmd or ""), shell):
        for w in words:
            out.add(signature(w))
            out.add(signature(_base(w)))
    return out


def _first_arg(tail):
    return next((w for w in tail if not w.startswith("-")), None)


# ---------------------------------------------------------------------------------------------- sources

def _jsonl(path):
    return readwork._jsonl(path)


def attempts(root):
    """The attempt lines of the active and archived programs' metrics, oldest first, each with its evidence id."""
    files = [Path(root) / "loopster" / "metrics.jsonl"] + sorted(Path(p) for p in glob.glob(
        os.path.join(glob.escape(str(Path(root) / "loopster" / "archive")), "*", "metrics.jsonl")))
    seen, rows = set(), []
    for f in files:
        for o in _jsonl(f):
            if o.get("kind") == "verify" or not o.get("step") or not o.get("started"):
                continue
            mark = f"{o.get('session_id') or '-'}@{o.get('started')}"
            if mark in seen:
                continue
            seen.add(mark)
            rows.append(dict(o, _mark=mark))
    rows.sort(key=lambda o: (int(o.get("started") or 0)))
    count = {}
    for o in rows:
        k = (o.get("program") or "-", o["step"])
        count[k] = count.get(k, 0) + 1
        o["_eid"] = f"{k[0]} {k[1]}/{count[k]}"
    return rows


def progress_entries(root):
    """[{step, status, when, err}] of the PROGRESS files (active and archived): err = the normalized first
    Error/Fault/Why line."""
    files = [Path(root) / "loopster" / "PROGRESS.md"] + sorted(Path(p) for p in glob.glob(
        os.path.join(glob.escape(str(Path(root) / "loopster" / "archive")), "*", "PROGRESS.md")))
    out = []
    for f in files:
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        cur = None
        for ln in text.split("\n"):
            m = ENTRY_RE.match(ln)
            if m:
                when = datetime.datetime.strptime(m.group(3), "%Y-%m-%d %H:%M").replace(
                    tzinfo=datetime.timezone.utc).timestamp()
                cur = {"step": m.group(1), "status": m.group(2), "when": when, "err": None}
                out.append(cur)
                continue
            if cur is not None and cur["err"] is None:
                w = WHY_RE.match(ln)
                if w:
                    cur["err"] = normalize(w.group(2)) or ""
            if ln.startswith("## ") or ln.startswith("---"):
                cur = None
    return out


def entry_for(entries, att):
    s, e = int(att.get("started") or 0), int(att.get("ended") or att.get("started") or 0)
    for x in entries:
        if x["step"] == att["step"] and s - 120 <= x["when"] <= e + 300:
            return x
    return None


def calls_of(path, started, ended):
    """The tool calls of an attempt's transcript turns (§ 17.1 window), in order: {tool, failed, cmd, shell, err}."""
    lo, hi = started - 1, ended + 1
    calls, by_id = [], {}
    for o in _jsonl(path):
        when = readwork.parse_ts(o.get("timestamp"))
        if when is not None and not (lo <= when <= hi):
            continue
        msg = o.get("message")
        if o.get("isSidechain") or not isinstance(msg, dict):
            continue
        for b in readwork._blocks(msg):
            if o.get("type") == "assistant" and b.get("type") == "tool_use":
                name = str(b.get("name") or "")
                inp = b.get("input") if isinstance(b.get("input"), dict) else {}
                c = {"tool": name, "failed": False, "shell": SHELLS.get(name.lower()),
                     "cmd": inp.get("command") if SHELLS.get(name.lower()) else None, "err": None}
                calls.append(c)
                by_id[b.get("id")] = c
            elif o.get("type") == "user" and b.get("type") == "tool_result":
                c = by_id.get(b.get("tool_use_id"))
                if c is not None and b.get("is_error"):
                    c["failed"] = True
                    c["err"] = error_line(b.get("content"))
    return calls


# ---------------------------------------------------------------------------------------------- state

def state_path(root):
    return Path(root) / "loopster" / ".state" / "pitfalls.json"


def _empty_state():
    return {"version": 1, "mined": [], "candidates": {}, "pending": {}}


def load_state(root):
    p = state_path(root)
    try:
        st = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(st, dict) and st.get("version") == 1:
            st.setdefault("mined", [])
            st.setdefault("candidates", {})
            st.setdefault("pending", {})
            return st
    except (OSError, ValueError):
        pass
    st = _empty_state()
    _rebuild(root, st)
    return st


def save_state(root, st):
    p = state_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(st, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def _rebuild(root, st):
    """A lost state: the written pitfalls come back from their facts.md entries (keyed by the anchor's 8 digits)."""
    k = knowledge.load(root)
    area = k.find(knowledge.PITFALL_AREA, "facts.md") if k else None
    if area is None:
        return
    f = k.files["facts.md"]
    for e in area.entries:
        if not (e.anchor or "").startswith("k-pit-"):
            continue
        body = f.lines[e.start + 1:e.end]
        lm = next((LEARNED_PARSE.match(x) for x in body if LEARNED_PARSE.match(x)), None)
        wm = next((WHEN_PARSE.match(x) for x in body if WHEN_PARSE.match(x)), None)
        fm = next((FIX_PARSE.match(x) for x in body if FIX_PARSE.match(x)), None)
        ev = _parse_evidence(lm.group(3)) if lm else []
        st["candidates"][e.anchor[6:]] = {
            "shape": wm.group(1) if wm else "", "error": wm.group(2) if wm else "", "fix": fm.group(1) if fm else "",
            "fix_shape": (command_shape(fm.group(1)) or ("",))[0] if fm else "", "tail": None, "state": "written",
            "evidence": ev, "contradicted": [], "seen": len(ev), "seen_ids": list(ev), "first": None, "last": None,
            "anchor": e.anchor, "written_at": 0, "rebuilt": True, "proposed": False,
            "dropped_by": None, "dropped_reason": None}


def _parse_evidence(text):
    out, prog = [], None
    for part in re.split(r"[,;]\s*", text.strip()):
        part = part.strip()
        if not part or part.startswith("+"):
            continue
        bits = part.split(" ")
        if len(bits) == 2:
            prog, sid = bits
        elif prog:
            sid = bits[0]
        else:
            continue
        out.append(f"{prog} {sid}")
    return out


def _get(st, key):
    c = st["candidates"]
    if key not in c and key[:8] in c and c[key[:8]].get("rebuilt"):
        c[key] = c.pop(key[:8])
        c[key].pop("rebuilt", None)
    return c.get(key)


def _new(st, key, shape, err, tail, now):
    c = st["candidates"][key] = {
        "shape": shape, "error": err, "tail": tail, "fix": None, "fix_shape": None, "state": "candidate",
        "evidence": [], "contradicted": [], "seen": 0, "seen_ids": [], "first": now, "last": now, "anchor": None,
        "dropped_by": None, "dropped_reason": None, "proposed": False}
    return c


# ---------------------------------------------------------------------------------------------- mining

class Miner:
    def __init__(self, st, now):
        self.st, self.now, self.events = st, now, []

    def failure(self, call):
        sh = command_shape(call["cmd"], call["shell"])
        err = normalize(error_line(call["err"] or "")) if sh else None
        if not sh or not err:
            return None
        shape, tail = sh
        ntail = normalize(" ".join(tail)) or ""
        return {"key": signature(shape + "\n" + err), "shape": shape, "error": err, "tail": ntail,
                "word": signature(_base(shape.split(" ")[-1] if shape.startswith(("python3 -m", "python -m", "py -m"))
                                        else shape.split(" ")[0])),
                "arg": signature(_first_arg(tail)) if _first_arg(tail) else None,
                "words": sorted(_words(call["cmd"], call["shell"]))}

    def fix_for(self, fail, call):
        """The fix text when CALL (succeeded) is related to the failure; None otherwise."""
        if call["failed"] or not call["shell"] or not call["cmd"]:
            return None
        words = _words(call["cmd"], call["shell"])
        if fail["word"] not in words and not (fail["arg"] and fail["arg"] in words):
            return None
        sh = command_shape(call["cmd"], call["shell"])
        if not sh:
            return None
        extra, had = [], set(fail["words"])
        for w in sh[1]:
            if signature(w) not in had and len(extra) < FIX_EXTRA:
                n = normalize(w)
                if n:
                    extra.append(n)
        if sh[0] == fail["shape"] and not extra:
            return None                                  # the same command again: a retry, not a fix
        return " ".join([sh[0]] + extra), sh[0]

    def seen(self, fail, eid, when):
        c = _get(self.st, fail["key"]) or _new(self.st, fail["key"], fail["shape"], fail["error"], fail["tail"], when)
        if c.get("tail") is None:
            c["tail"] = fail["tail"]
        c["seen"] = int(c.get("seen") or 0) + 1
        c["last"] = when
        if eid and eid not in c["seen_ids"]:
            c["seen_ids"] = (c["seen_ids"] + [eid])[-SEEN_IDS_MAX:]
        return c

    def confirm(self, fail, fix, eid, when):
        c = self.seen(fail, eid, when) if fail.get("_counted") is None else _get(self.st, fail["key"])
        text, fshape = fix
        if c["fix"] is None:
            c["fix"], c["fix_shape"] = text, fshape
        elif c["fix"] != text:
            return
        if c["state"] == "dropped" and when <= float(c.get("dropped_at") or 0):
            return
        if eid not in c["evidence"]:
            c["evidence"].append(eid)
        if c["state"] in ("candidate", "dropped") and len(c["evidence"]) >= CONFIRM:
            c["state"] = "confirmed"
            c["confirmed_at"] = self.now

    def contradict(self, c, eid, when):
        if eid in c["contradicted"]:
            return
        if c["state"] == "written":
            # `when` is whole seconds; an attempt that started in the second of the write came after it
            if when < int(float(c.get("written_at") or 0)):
                return
            c["contradicted"].append(eid)
            self.drop(c, "loop", f"contradicted by {eid}", at=when)
        elif c["state"] in ("candidate", "confirmed"):
            c["contradicted"].append(eid)
            c["evidence"] = []
            c["state"] = "candidate"

    def drop(self, c, by, reason, at=None):
        """Drop C; it comes back only after 3 confirmations from attempts that started after AT (default now)."""
        was_written = c["state"] == "written"
        c.update(state="dropped", dropped_by=by, dropped_reason=reason, evidence=[],
                 dropped_at=self.now if at is None else at)
        if was_written:
            self.events.append(("dropped", c))

    def check_success(self, call, eid, when):
        sh = command_shape(call["cmd"], call["shell"])
        if not sh:
            return
        ntail = normalize(" ".join(sh[1])) or ""
        for c in list(self.st["candidates"].values()):
            if c.get("fix") and c["shape"] == sh[0] and c.get("tail") == ntail:
                self.contradict(c, eid, when)

    def check_fix_failed(self, fail, eid, when):
        for c in list(self.st["candidates"].values()):
            if c.get("fix") and c.get("fix_shape") == fail["shape"] and c["error"] == fail["error"]:
                self.contradict(c, eid, when)

    def attempt(self, att, calls, entry):
        eid, when = att["_eid"], float(att.get("started") or 0)
        pkey = f"{att.get('program') or '-'} {att['step']}"
        pend = self.st["pending"].get(pkey)
        outcome = str(att.get("outcome") or "").lower()
        fails = []
        for i, call in enumerate(calls):
            if not call["shell"] or not call["cmd"]:
                continue
            if not call["failed"]:
                self.check_success(call, eid, when)
                if pend and outcome == "done":
                    fx = self.fix_for(pend, call)
                    if fx:
                        self.confirm(dict(pend, _counted=True), fx, pend["eid"], pend["when"])
                        self.st["pending"].pop(pkey, None)
                        pend = None
                continue
            fail = self.failure(call)
            if not fail:
                continue
            self.check_fix_failed(fail, eid, when)
            self.seen(fail, eid, when)
            fail["_counted"] = True
            fails.append(fail)
            for later in calls[i + 1:i + 1 + LOOKAHEAD]:
                fx = self.fix_for(fail, later) if later["shell"] else None
                if fx:
                    self.confirm(fail, fx, eid, when)
                    fail["fixed"] = True
                    break
        if outcome == "done":
            self.st["pending"].pop(pkey, None)
        elif outcome not in NOT_UNFINISHED and fails:
            end = None
            if entry and entry.get("err"):
                end = next((f for f in fails if f["error"] == entry["err"]), None)
            end = end or fails[-1]
            if not end.get("fixed"):
                self.st["pending"][pkey] = {k: v for k, v in end.items()
                                            if k in ("key", "shape", "error", "tail", "word", "arg", "words")}
                self.st["pending"][pkey].update(eid=eid, when=when)

    def no_transcript(self, att, entry):
        if not entry or not entry.get("err") or entry["status"] not in UNFINISHED_STATUS:
            return
        for c in self.st["candidates"].values():
            if c["error"] == entry["err"]:
                c["seen"] = int(c.get("seen") or 0) + 1
                c["last"] = float(att.get("started") or 0)
                return


def mine(root, st, now, cfg=None, budget=BUDGET_SECS):
    """Mine the attempts not yet in `mined`; -> (miner, mined, left)."""
    m = Miner(st, now)
    done = set(st["mined"])
    todo = [a for a in attempts(root) if a["_mark"] not in done]
    if not todo:
        return m, 0, 0
    entries = progress_entries(root)
    t0, n = time.monotonic(), 0
    for att in todo:
        if n and time.monotonic() - t0 > budget:
            break
        path = readwork.find_transcript(att.get("session_id"), cfg)
        entry = entry_for(entries, att)
        if path:
            m.attempt(att, calls_of(path, int(att["started"]), int(att.get("ended") or att["started"])), entry)
        else:
            m.no_transcript(att, entry)
        st["mined"].append(att["_mark"])
        n += 1
    return m, n, len(todo) - n


# ---------------------------------------------------------------------------------------------- text forms

def title(c):
    if c["error"].endswith("not found"):
        return f"`{c['shape']}` not found → `{c['fix']}`"
    return f"`{c['shape']}`: {c['error'][:40]} → `{c['fix']}`"


def anchor_of(key):
    return "k-pit-" + key[:8]


def evidence_text(ids):
    shown, groups = ids[:6], []
    for eid in shown:
        m = EVID_RE.match(eid)
        prog, sid = (m.group(1), f"{m.group(2)}/{m.group(3)}") if m else ("-", eid)
        if groups and groups[-1][0] == prog:
            groups[-1][1].append(sid)
        else:
            groups.append((prog, [sid]))
    text = "; ".join(f"{p} " + ", ".join(s) for p, s in groups)
    return text + (f" +{len(ids) - 6} more" if len(ids) > 6 else "")


def entry_lines(c, now):
    day = datetime.datetime.fromtimestamp(now, datetime.timezone.utc).strftime("%Y-%m-%d")
    return [f"Learned: {day} · confirmations {len(c['evidence'])} · evidence {evidence_text(c['evidence'])}", "",
            f"- When: `{c['shape']}` fails with \"{c['error']}\".", f"- Do instead: `{c['fix']}`."]


def _writable(root):
    return os.environ.get("LOOPSTER_KNOWLEDGE", "1") != "0" and (knowledge.knowledge_dir(root) / "facts.md").is_file()


# ---------------------------------------------------------------------------------------------- commands

class Slow(Exception):
    """apply ran past its deadline before writing anything (the runner's 5-second rule, § 18.1 "The runner")."""


def apply(root, dry_run=False, now=None, cfg=None, budget=BUDGET_SECS, deadline=None):
    root = Path(root)
    now = float(now if now is not None else time.time())
    st = load_state(root)
    m, n, left = mine(root, st, now, cfg, budget)
    if deadline is not None and time.time() > deadline:
        raise Slow("over 5 s")
    out = {"learned": [], "dropped": [], "files": [], "mined": n, "left": left}
    writable = _writable(root)
    wrote = False
    for kind, c in m.events:
        if kind == "dropped" and c.get("anchor"):
            if writable and not dry_run:
                knowledge.learned_remove(root, c["anchor"])
                wrote = True
            out["dropped"].append({"anchor": c["anchor"], "title": title(c), "reason": c["dropped_reason"],
                                   "by": c["dropped_by"]})
    written = sum(1 for c in st["candidates"].values() if c["state"] == "written")
    for key, c in sorted(st["candidates"].items(), key=lambda kv: (kv[1].get("confirmed_at") or 0, kv[0])):
        if c["state"] != "confirmed":
            continue
        if writable:
            if written >= LIMIT:
                continue
            c["anchor"] = anchor_of(key)
            if not dry_run:
                knowledge.learned_put(root, c["anchor"], title(c), entry_lines(c, now))
                wrote = True
            c.update(state="written", written_at=now, reported=True)
            written += 1
            out["learned"].append({"anchor": c["anchor"], "title": title(c), "evidence": list(c["evidence"])})
        elif not c.get("reported"):
            c["anchor"], c["reported"] = anchor_of(key), True
            out["learned"].append({"anchor": c["anchor"], "title": title(c), "evidence": list(c["evidence"]),
                                   "kept": True})
    if wrote:
        out["files"] = ["loopster/knowledge/facts.md"]
    if not dry_run:
        save_state(root, st)
    return out


RUNNER_SECS = 5.0
FACTS = "loopster/knowledge/facts.md"


def facts_dirty(root):
    """True when facts.md has an uncommitted change (someone else's: the runner commits its own at once)."""
    try:
        p = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--", FACTS], capture_output=True,
                           text=True, timeout=20, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False
    return p.returncode == 0 and bool(p.stdout.strip())


def runner_lines(root, program, step, queue, now=None, cfg=None, deadline=None):
    """The runner's call after every attempt that ends (§ 18.1 "The runner"), shared by runner.sh and
    runner.ps1. Returns rows the runner relays: ("log", line), ("event", name, detail), ("file", path to
    commit), ("msg", commit message). Appends the owner-queue line of each learned pitfall itself."""
    root = Path(root)
    dirty = facts_dirty(root)
    out = apply(root, dry_run=dirty, now=now, cfg=cfg, deadline=deadline)
    if dirty:
        if [x for x in out["learned"] if not x.get("kept")] or out["dropped"]:
            return [("log", "pitfalls: facts.md has uncommitted changes; not written")]
        return []
    rows, files, msg = [], list(out["files"]), None
    day = gates._date(time.time() if now is None else now)
    for x in out["learned"]:
        tail = " (kept in loopster/.state: this project has no knowledge files)" if x.get("kept") else ""
        rows.append(("log", f"pitfall learned: {x['anchor']} — {x['title']} "
                            f"({len(x['evidence'])} confirmations: {', '.join(x['evidence'])}){tail}"))
        rows.append(("event", "pitfall_learned", x["title"]))
        line = (f"- {day} · pitfall learned: {x['title']} · {program} {step} · owner: keep it, or drop it with "
                f"loopster pitfalls drop {x['anchor']} · meanwhile: workers follow it")
        if gates.append_queue(str(root / queue), line) and queue not in files:
            files.append(queue)
        msg = msg or f"chore(loopster): pitfall learned {x['anchor']} [{step}]"
    for x in out["dropped"]:
        why = x["reason"] if x.get("by") == "loop" else f"dropped by {x.get('by')}"
        rows.append(("log", f"pitfall dropped: {x['anchor']} — {x['title']} ({why})"))
        rows.append(("event", "pitfall_dropped", x["title"]))
        msg = msg or f"chore(loopster): pitfall dropped {x['anchor']} [{step}]"
    if files:
        rows += [("file", f) for f in files] + [("msg", msg)]
    return rows


PROPOSE_LINE = ("Learned pitfalls: if this program's failed attempts show a repeated mistake that "
                "`loopster pitfalls candidates --all` does not pair with a fix, propose it with "
                "`loopster pitfalls propose --failure … --fix … --evidence …` (at most 3).")


def prompt_line(tasks_text, step_id):
    """The proposer's prompt line (LOOPSTER_PITFALLS_PROPOSE=1, § 18.1) for a review step, else ''. A review step is
    what testlevel.kind calls one (the same rule kit/PROMPT.md uses: "may insert follow-up steps" or "review")."""
    import testlevel
    for st in common.parse_tasks(tasks_text or ""):
        if st.id == step_id:
            return PROPOSE_LINE if testlevel.kind(st) == "review" else ""
    return ""


def list_rows(st):
    rows = []
    for key, c in sorted(st["candidates"].items(), key=lambda kv: kv[1].get("written_at") or 0):
        if c["state"] not in ("written", "confirmed"):
            continue
        status = "written" if c["state"] == "written" else f"confirmed, not written: limit {LIMIT}"
        when = c.get("written_at") or c.get("confirmed_at")
        rows.append({"anchor": c.get("anchor") or anchor_of(key), "key": key, "title": title(c), "status": status,
                     "confirmations": len(c["evidence"]), "evidence": list(c["evidence"]),
                     "date": (datetime.datetime.fromtimestamp(when, datetime.timezone.utc).strftime("%Y-%m-%d")
                              if when else None)})
    return rows


def candidate_rows(st, all_=False):
    rows = []
    for key, c in sorted(st["candidates"].items()):
        if c["state"] == "candidate" and c.get("fix"):
            pass
        elif not all_ or c["state"] in ("written", "confirmed"):
            continue
        rows.append({"key": key, "shape": c["shape"], "error": c["error"], "fix": c.get("fix"),
                     "state": c["state"] if c.get("fix") else "seen", "confirmations": len(c["evidence"]),
                     "seen": c.get("seen", 0), "last": c.get("last"), "proposed": bool(c.get("proposed")),
                     "dropped_reason": c.get("dropped_reason")})
    return rows


def _find(st, ref):
    for key, c in st["candidates"].items():
        if ref == key or (c.get("anchor") and ref == c["anchor"]) or (ref.startswith("k-pit-") and key.startswith(ref[6:])):
            return key, c
    return None, None


def drop(root, ref, by="owner", reason=None, now=None):
    root = Path(root)
    st = load_state(root)
    key, c = _find(st, ref)
    if c is None:
        raise KeyError(ref)
    m = Miner(st, float(now if now is not None else time.time()))
    anchor = c.get("anchor")
    was_written = c["state"] == "written"
    m.drop(c, by, normalize(reason or by) or by)
    if was_written and anchor and _writable(root):
        knowledge.learned_remove(root, anchor)
    save_state(root, st)
    return {"anchor": anchor or anchor_of(key), "title": title(c) if c.get("fix") else c["shape"], "by": by,
            "reason": c["dropped_reason"], "files": ["loopster/knowledge/facts.md"] if was_written and _writable(root) else []}


def propose(root, failure, fix, evidence, now=None):
    root = Path(root)
    now = float(now if now is not None else time.time())
    cmd, sep, err = failure.partition(" fails with ")
    if not sep:
        cmd, sep, err = failure.partition(": ")
    sh = command_shape(cmd.strip().strip("`"))
    nerr = normalize(err.strip().strip('"')) if sep else None
    fsh = command_shape(fix.strip().strip("`"))
    if not sh or not nerr or not fsh:
        raise ValueError("--failure '<command>: <error line>' and --fix '<command>' must both be readable")
    st = load_state(root)
    key = signature(sh[0] + "\n" + nerr)
    c = _get(st, key) or _new(st, key, sh[0], nerr, normalize(" ".join(sh[1])) or "", now)
    if c.get("fix") is None:
        extra = [x for x in (normalize(w) for w in fsh[1][:FIX_EXTRA]) if x]
        c["fix"], c["fix_shape"] = " ".join([fsh[0]] + extra), fsh[0]
    c["proposed"] = True
    for eid in evidence:
        if eid in c["seen_ids"] and eid not in c["evidence"]:
            c["evidence"].append(eid)
    if c["state"] == "candidate" and len(c["evidence"]) >= CONFIRM:
        c.update(state="confirmed", confirmed_at=now)
    save_state(root, st)
    return {"key": key, "shape": c["shape"], "error": c["error"], "fix": c["fix"], "state": c["state"],
            "proposed": True, "evidence": list(c["evidence"])}


# ---------------------------------------------------------------------------------------------- CLI

class _Usage(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise _Usage(message)


def _print(rows, as_json, line):
    if as_json:
        print(json.dumps(rows, indent=1))
    else:
        for r in rows:
            print(line(r))


def main(argv=None):
    common.utf8_stdio()
    p = _Parser(prog="pitfalls.py", description="Learned pitfalls (FEATURES § 18.1).")
    sub = p.add_subparsers(dest="cmd")
    ap = sub.add_parser("apply", help="mine new attempts, write and remove pitfalls")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--runner", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--program", help=argparse.SUPPRESS)
    ap.add_argument("--step", help=argparse.SUPPRESS)
    ap.add_argument("--queue", help=argparse.SUPPRESS)
    li = sub.add_parser("list", help="the pitfalls, written and confirmed-waiting")
    ca = sub.add_parser("candidates", help="unconfirmed candidates (--all: dropped ones and failures without a fix)")
    ca.add_argument("--all", action="store_true")
    dr = sub.add_parser("drop", help="drop a pitfall or candidate")
    dr.add_argument("ref")
    dr.add_argument("--by", choices=("owner", "review"), default="owner")
    dr.add_argument("--reason")
    pp = sub.add_parser("prompt", help="the proposer's prompt line for a review step (empty otherwise)")
    pp.add_argument("--tasks", required=True)
    pp.add_argument("--step", required=True)
    pr = sub.add_parser("propose", help="the proposer's entry point")
    pr.add_argument("--failure", required=True)
    pr.add_argument("--fix", required=True)
    pr.add_argument("--evidence", required=True)
    for x in (ap, li, ca, dr, pr, pp):
        x.add_argument("--repo", default=".")
        x.add_argument("--json", action="store_true")
        x.add_argument("--config-dir", help=argparse.SUPPRESS)
    try:
        a = p.parse_args(argv)
        if a.cmd is None:
            raise _Usage("subcommand: apply | list | candidates | drop | propose")
        if a.cmd == "prompt":
            try:
                with open(a.tasks, encoding="utf-8", errors="replace") as f:
                    line = prompt_line(f.read(), a.step)
            except OSError:
                line = ""
            if line:
                print(line)
            return common.OK
        root = Path(a.repo)
        if a.cmd == "apply" and a.runner:
            if not (a.program and a.step and a.queue):
                raise _Usage("apply --runner needs --program, --step and --queue")
            try:
                rows = runner_lines(root, a.program, a.step, a.queue, cfg=a.config_dir,
                                    deadline=time.time() + RUNNER_SECS)
            except Slow:
                print("log\tpitfalls: over 5 s; skipped")
                return common.OK
            for r in rows:
                print("\t".join(r))
            return common.OK
        if a.cmd == "apply":
            out = apply(root, dry_run=a.dry_run, cfg=a.config_dir)
            if a.json:
                print(json.dumps(out))
            else:
                for x in out["learned"]:
                    print(f"learned {x['anchor']} {x['title']}")
                for x in out["dropped"]:
                    print(f"dropped {x['anchor']} {x['title']} ({x['reason']})")
            return common.OK
        if a.cmd == "list":
            _print(list_rows(load_state(root)), a.json, lambda r: (
                f"{r['anchor']}  {r['title']}  ({r['status']}; {r['confirmations']} confirmations: "
                f"{', '.join(r['evidence'])}; {r['date'] or '-'})"))
            return common.OK
        if a.cmd == "candidates":
            _print(candidate_rows(load_state(root), a.all), a.json, lambda r: (
                f"{r['key']}  `{r['shape']}` fails with \"{r['error']}\" → "
                f"{('`' + r['fix'] + '`') if r['fix'] else '(no fix seen)'}  [{r['state']}; "
                f"{r['confirmations']} confirmations; seen {r['seen']}]"))
            return common.OK
        if a.cmd == "drop":
            try:
                out = drop(root, a.ref, a.by, a.reason)
            except KeyError:
                sys.stderr.write(f"pitfalls.py: unknown anchor or key: {a.ref}\n")
                return common.REFUSED
            print(json.dumps(out) if a.json else f"dropped {out['anchor']} {out['title']} ({out['by']})")
            return common.OK
        if a.cmd == "propose":
            ids = [x.strip() for x in a.evidence.split(",") if x.strip()]
            try:
                out = propose(root, a.failure, a.fix, ids)
            except ValueError as e:
                raise _Usage(str(e))
            print(json.dumps(out) if a.json else f"proposed {out['key']} ({len(out['evidence'])} confirmations)")
            return common.OK
    except _Usage as e:
        sys.stderr.write(f"pitfalls.py: {e}\n")
        return common.USAGE
    except Exception as e:   # noqa: BLE001 — § 0.2: a crash is exit 4, never a traceback
        sys.stderr.write(f"pitfalls.py: internal error: {e}\n")
        return common.INTERNAL
    return common.OK


if __name__ == "__main__":
    sys.exit(main())
