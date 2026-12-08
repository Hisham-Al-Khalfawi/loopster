#!/usr/bin/env python3
"""Step work view data (OWNER-UX § 6f, kit 4.5): each attempt's worker stream kept, normalised and masked.

Both runners call `keep` once an attempt ends: the raw stream-json output (the runner's `claude-loop-iter.*`
temp file) is kept as `loopster/.state/activity/<program>/<step>-a<n>.jsonl.gz` (local, gitignored), capped at
LOOPSTER_ACTIVITY_MAX_MB of stream (the head is kept, then a `loop_truncated` line, then the final `result` line;
one huge line has its long strings cut), with a small summary beside it (`<step>-a<n>.json`). A resumed or
re-run session of the same attempt number is appended after a `loop_segment` line. Streams older than
LOOPSTER_ACTIVITY_KEEP_DAYS are removed (never the running program's); their summary stays, with `removed`.
`archive` writes the program's summaries into its archive directory (`activity.json`); the raw files stay local.

`events` normalises a stream into events (time, kind, tool, target, one-line summary, status, tokens so far) with
credentials masked (`mask`): key, token and password patterns, `Authorization` headers, URL credentials,
private keys, and the exact strings the caller passes (the web token). The running attempt is read from the
`out=` file named in `loopster/.state/current` or `loopster/.state/workers/w<n>`, only when it is a runner temp file.
`diffs` gives a step's commits as per-file patches, masked and capped. Used by `server.py` (token-only routes
`/api/activity`, `/api/diff`) and later by the CLI. Python standard library only.

CLI (`python3 -B loopster/engine/activity.py <verb> …`, exit 0 = done, 2 = bad arguments):
  keep    --loop D --raw F --program P --step S --attempt N [--max-mb 20] [--keep-days 30] [--rung R]
  prune   --loop D [--keep-days 30] [--active P]
  archive --loop D --program P --dest DIR      (prints 1 when activity.json was written, else 0)
  events  --loop D --program P --step S [--attempt N] [--since I] [--limit L]   (JSON)
"""
import argparse
import datetime
import gzip
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

DEFAULT_MAX_MB = 20
DEFAULT_KEEP_DAYS = 30
LINE_MAX = 256 * 1024          # a longer stream line has its long strings cut before it is kept
STR_MAX = 16 * 1024            # ... to this many characters each
TEXT_CAP = 20000               # characters of text or output in one event
SUMMARY_CAP = 160              # characters of the one-line summary and of a target
LIMIT_DEFAULT, LIMIT_MAX = 500, 2000
DIFF_CAP = 512 * 1024          # bytes of patch text in one /api/diff answer
DIFF_FILE_CAP = 64 * 1024      # bytes of patch text per file
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")
STEP_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]{0,39}$")
SHA_RE = re.compile(r"^[0-9a-f]{7,40}$")
RAW_PREFIX = "claude-loop-iter."
KINDS = ("start", "message", "thinking", "tool_call", "tool_result", "todo", "error", "end", "segment", "truncated",
         "partial")
JOB_TAIL_LINES = 200           # lines of a detached job's log the Live screen gets (OWNER-UX § 6f.2)
JOB_TAIL_BYTES = 32 * 1024     # ... read from at most this many bytes at the end of the log
JOB_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_JOB_CALL_RE = re.compile(r"(?:^|[\s;&|(/])loopster/(?:detach|waitpid)\.(?:sh|ps1)['\"]?\s+['\"]?([^\s;&|)'\"]+)")
EDIT_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")

# ---------------------------------------------------------------------------------------------- masking
MASK = "***"
_SECRET_NAME = re.compile(r"(?i)token|passw|secret|api-?key|auth|credential")
_SECRET_RES = [
    # private key blocks
    (re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)", re.S),
     lambda m: "-----BEGIN PRIVATE KEY-----" + MASK + "-----END PRIVATE KEY-----"),
    # Authorization / token headers: keep the name (and the scheme), mask the value
    (re.compile(r"(?i)\b((?:proxy-)?authorization\s*[:=]\s*[\"']?)(?:(bearer|basic|token|digest)\s+)?([^\s\"',;]+)"),
     lambda m: m.group(1) + (m.group(2) + " " if m.group(2) else "") + MASK),
    (re.compile(r"(?i)\b(x-([a-z0-9-]{1,60})\s*:\s*[\"']?)([^\s\"',;]+)"),
     lambda m: m.group(1) + MASK if _SECRET_NAME.search(m.group(2)) else m.group(0)),
    # URL credentials: scheme://user:password@host
    (re.compile(r"(?i)\b([a-z][a-z0-9+.-]{0,30}://[^/\s:@\"']{1,200}:)([^/\s@\"']{1,300})(@)"),
     lambda m: m.group(1) + MASK + m.group(3)),
    # well-known key shapes
    (re.compile(r"\bsk-ant-[A-Za-z0-9_-]{8,}"), lambda m: MASK),
    (re.compile(r"\bsk-(?:proj-|live_|test_)?[A-Za-z0-9_-]{20,}"), lambda m: MASK),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}"), lambda m: MASK),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"), lambda m: MASK),
    (re.compile(r"\bglpat-[A-Za-z0-9_-]{16,}"), lambda m: MASK),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), lambda m: MASK),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), lambda m: MASK),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"), lambda m: MASK),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), lambda m: MASK),
    (re.compile(r"\bnpm_[A-Za-z0-9]{30,}"), lambda m: MASK),
    # name = value / name: value / --name value for secret-looking names
    (re.compile(r"(?i)((?:api[_-]?key|apikey|access[_-]?key|secret[_-]?key|client[_-]?secret|secret|passwd|"
                r"password|passphrase|token|auth[_-]?key|private[_-]?key|credentials?)"
                r"[\"']?\s*(?:=|:|\s+(?=[\"']))\s*[\"']?)([^\s\"'&,;)}\]]{3,})"),
     lambda m: m.group(1) + MASK),
    (re.compile(r"(?i)(--([a-z0-9][a-z0-9-]{0,40})(?:=|\s+)[\"']?)([^\s\"']{3,})"),
     lambda m: m.group(1) + MASK if _SECRET_NAME.search(m.group(2)) else m.group(0)),
]


def mask(text, secrets=()):
    """TEXT with credentials replaced by ***: the exact SECRETS first (at least 6 characters), then the patterns."""
    if not isinstance(text, str) or not text:
        return text
    for s in secrets or ():
        if isinstance(s, str) and len(s) >= 6 and s in text:
            text = text.replace(s, MASK)
    for rx, fn in _SECRET_RES:
        text = rx.sub(fn, text)
    return text


def mask_obj(obj, secrets=()):
    """OBJ (JSON-like) with every string masked; keys stay."""
    if isinstance(obj, str):
        return mask(obj, secrets)
    if isinstance(obj, list):
        return [mask_obj(x, secrets) for x in obj]
    if isinstance(obj, dict):
        return {k: mask_obj(v, secrets) for k, v in obj.items()}
    return obj


# ---------------------------------------------------------------------------------------------- paths
def act_dir(loop_dir):
    return Path(loop_dir) / ".state" / "activity"


def _check(program, step, attempt=None):
    if not isinstance(program, str) or not NAME_RE.match(program):
        raise ValueError("bad program")
    if not isinstance(step, str) or not STEP_RE.match(step):
        raise ValueError("bad step")
    if attempt is not None and (not isinstance(attempt, int) or not 1 <= attempt <= 9999):
        raise ValueError("bad attempt")


def stream_path(loop_dir, program, step, attempt):
    _check(program, step, attempt)
    return act_dir(loop_dir) / program / ("%s-a%d.jsonl.gz" % (step, attempt))


def summary_path(loop_dir, program, step, attempt):
    _check(program, step, attempt)
    return act_dir(loop_dir) / program / ("%s-a%d.json" % (step, attempt))


def _atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp%d" % os.getpid())
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            obj = json.load(f)
        return obj if isinstance(obj, dict) else None
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------------------------------------- keep
def _cut_strings(obj):
    if isinstance(obj, str):
        return obj if len(obj) <= STR_MAX else obj[:STR_MAX] + "… [%d characters cut]" % (len(obj) - STR_MAX)
    if isinstance(obj, list):
        return [_cut_strings(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _cut_strings(v) for k, v in obj.items()}
    return obj


def _shrink(line):
    """A stream line of at most about LINE_MAX bytes: long strings cut; an unreadable long line becomes a stub."""
    if len(line) <= LINE_MAX:
        return line
    try:
        obj = json.loads(line)
    except ValueError:
        return json.dumps({"type": "loop_dropped", "bytes": len(line)}).encode() + b"\n"
    return json.dumps(_cut_strings(obj), ensure_ascii=False).encode("utf-8") + b"\n"


def _old_lines(path):
    try:
        with gzip.open(path, "rb") as f:
            return f.read().splitlines(keepends=True)
    except (OSError, EOFError, ValueError):
        return []


def keep(loop_dir, raw, program, step, attempt, max_mb=DEFAULT_MAX_MB, keep_days=DEFAULT_KEEP_DAYS, rung="",
         now=None):
    """Keep the attempt's stream RAW (see the module text); returns the summary written beside it."""
    now = time.time() if now is None else now
    attempt = int(attempt)
    dest = stream_path(loop_dir, program, step, attempt)
    cap = max(1, int(max_mb)) * 1024 * 1024
    with open(raw, "rb") as f:
        new = f.read().splitlines(keepends=True)
    prior = _old_lines(dest) if dest.exists() else []
    lines = list(prior)
    if prior:
        lines.append(json.dumps({"type": "loop_segment", "kept_at": int(now)}).encode() + b"\n")
    lines += [ln if ln.endswith(b"\n") else ln + b"\n" for ln in new if ln.strip()]
    out, size, dropped, dropped_bytes, last_result = [], 0, 0, 0, None
    for ln in lines:
        ln = _shrink(ln)
        if b'"type":"result"' in ln.replace(b" ", b""):
            last_result = ln
        if dropped or size + len(ln) > cap:  # the head is kept; from the first line over the cap on, nothing
            dropped += 1
            dropped_bytes += len(ln)
            continue
        out.append(ln)
        size += len(ln)
    if dropped:
        out.append(json.dumps({"type": "loop_truncated", "dropped_lines": dropped, "dropped_bytes": dropped_bytes,
                               "cap_mb": int(max_mb)}).encode() + b"\n")
        if last_result is not None and last_result not in out:
            out.append(last_result)
    body = b"".join(out)
    _atomic_write(dest, gzip.compress(body, compresslevel=6))
    evs = normalise(body.decode("utf-8", "replace").splitlines())
    summ = summarise(evs)
    summ.update({"program": program, "step": step, "attempt": attempt, "rung": rung or "", "kept_at": int(now),
                 "raw_bytes": sum(len(x) for x in new), "kept_bytes": len(body), "truncated": bool(dropped),
                 "segments": 1 + sum(1 for e in evs if e["kind"] == "segment")})
    _atomic_write(summary_path(loop_dir, program, step, attempt),
                  json.dumps(summ, ensure_ascii=False, sort_keys=True).encode("utf-8"))
    prune(loop_dir, keep_days, active=program, now=now)
    return summ


def prune(loop_dir, keep_days=DEFAULT_KEEP_DAYS, active=None, now=None):
    """Remove kept streams older than KEEP_DAYS (by file time), never those of the program ACTIVE; each removed
    stream's summary stays with `removed` (epoch). Returns the number of streams removed."""
    now = time.time() if now is None else now
    root = act_dir(loop_dir)
    if not root.is_dir() or int(keep_days) <= 0:
        return 0
    limit, n = now - int(keep_days) * 86400, 0
    for prog in sorted(root.iterdir()):
        if not prog.is_dir() or prog.name == active:
            continue
        for f in sorted(prog.glob("*.jsonl.gz")):
            try:
                if f.stat().st_mtime >= limit:
                    continue
                f.unlink()
            except OSError:
                continue
            n += 1
            sp = f.with_name(f.name[:-len(".jsonl.gz")] + ".json")
            s = _read_json(sp)
            if s is not None:
                s["removed"] = int(now)
                _atomic_write(sp, json.dumps(s, ensure_ascii=False, sort_keys=True).encode("utf-8"))
    return n


def summaries(loop_dir, program):
    """Every kept summary of PROGRAM, in step file order then attempt order."""
    if not isinstance(program, str) or not NAME_RE.match(program):
        raise ValueError("bad program")
    d = act_dir(loop_dir) / program
    rows = []
    for f in sorted(d.glob("*-a*.json")) if d.is_dir() else ():
        s = _read_json(f)
        if s is not None and isinstance(s.get("attempt"), int):
            rows.append(s)
    rows.sort(key=lambda s: (str(s.get("step")), s.get("attempt")))
    return rows


ARCHIVE_FIELDS = ("step", "attempt", "rung", "kept_at", "started", "ended", "secs", "tokens", "events", "tools",
                  "errors", "files", "truncated", "segments", "outcome", "final", "removed")


def archive(loop_dir, program, dest):
    """Write DEST/activity.json, the small per-attempt summaries of PROGRAM (the raw streams stay local).
    True when written (the program had kept attempts)."""
    rows = [{k: s[k] for k in ARCHIVE_FIELDS if k in s} for s in summaries(loop_dir, program)]
    if not rows:
        return False
    for r in rows:
        r["final"] = mask((r.get("final") or "")[:400])
        r["files"] = [mask(x) for x in (r.get("files") or [])[:50]]
    body = {"program": program, "attempts": rows}
    _atomic_write(Path(dest) / "activity.json",
                  (json.dumps(body, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode("utf-8"))
    return True


# ---------------------------------------------------------------------------------------------- normalise
def _epoch(v):
    if not isinstance(v, str) or not v:
        return None
    try:
        return datetime.datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _one_line(text, n=SUMMARY_CAP):
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[:n - 1] + "…"


def _cap(text, n=TEXT_CAP):
    text = str(text or "")
    return (text, 0) if len(text) <= n else (text[:n], len(text) - n)


def _result_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for c in content:
            if isinstance(c, dict) and c.get("type") == "text":
                parts.append(str(c.get("text") or ""))
            elif isinstance(c, dict) and c.get("type") == "image":
                parts.append("[image]")
        return "\n".join(parts)
    return ""


def _target(name, inp):
    """(target, detail) of a tool call: file path, command and its description, pattern, URL …"""
    if not isinstance(inp, dict):
        return "", ""
    if name == "Bash" or name == "PowerShell":
        return str(inp.get("command") or ""), str(inp.get("description") or "")
    for k in ("file_path", "notebook_path", "path"):
        if isinstance(inp.get(k), str) and name in EDIT_TOOLS + ("Read",):
            return inp[k], ""
    if name in ("Grep", "Glob"):
        return str(inp.get("pattern") or ""), str(inp.get("path") or inp.get("glob") or "")
    if name == "WebFetch":
        return str(inp.get("url") or ""), str(inp.get("prompt") or "")
    if name == "WebSearch":
        return str(inp.get("query") or ""), ""
    if name in ("Task", "Agent"):
        return str(inp.get("description") or ""), str(inp.get("subagent_type") or "")
    if name == "Skill":
        return str(inp.get("skill") or ""), str(inp.get("args") or "")
    for v in inp.values():
        if isinstance(v, str) and v:
            return v, ""
    return "", ""


def _todo_summary(todos):
    todos = todos if isinstance(todos, list) else []
    st = [str(t.get("status") or "") for t in todos if isinstance(t, dict)]
    return "%d to-dos: %d done, %d in progress" % (len(st), st.count("completed"), st.count("in_progress"))


_EXIT_RE = re.compile(r"^\s*(?:<error>)?\s*Exit code (\d+)")
_ERRLINE_RE = re.compile(r"(?i)\b(error|failed|fatal|denied|exception|traceback|limit)\b")


def normalise(lines, secrets=()):
    """[event] of the stream LINES (stream-json; other lines kept as message or error). Every string masked.
    Partial-message lines (`stream_event`, LOOPSTER_LIVE_PARTIAL=on) build no events of their own: text that has not
    yet arrived as a whole assistant message ends the list as one provisional `partial` event (its unfinished last
    word held back, so a credential is never shown half-typed and unmasked). A tool call without a result and
    without a later `end` gets `running: true` and `started` (its start time) (OWNER-UX § 6f.2)."""
    evs, calls, usage, t_last = [], {}, {}, None
    partial, done_ids = None, set()

    def tokens():
        return sum(usage.values())

    def add(kind, t, **kw):
        ev = {"i": len(evs), "t": t, "kind": kind, "tool": "", "target": "", "summary": "", "status": "",
              "tokens": tokens()}
        ev.update(kw)
        evs.append(mask_obj(ev, secrets))

    for raw in lines:
        raw = raw.strip() if isinstance(raw, str) else raw.decode("utf-8", "replace").strip()
        if not raw:
            continue
        try:
            o = json.loads(raw)
        except ValueError:
            o = None
        if not isinstance(o, dict):
            raw = mask(raw, secrets)  # before any cut: a secret cut in half would no longer match
            kind = "error" if _ERRLINE_RE.search(raw) else "message"
            text, cut = _cap(raw)
            add(kind, t_last, summary=_one_line(raw), text=text, cut=cut, raw=True)
            continue
        o = mask_obj(o, secrets)  # every string masked before summaries and cuts are made from it
        t = _epoch(o.get("timestamp")) or _epoch(o.get("written_at")) or t_last
        t_last = t
        typ = o.get("type")
        if typ == "stream_event":
            ev = o.get("event") if isinstance(o.get("event"), dict) else {}
            if ev.get("type") == "message_start":
                partial = {"text": "", "t": t, "sub": bool(o.get("parent_tool_use_id"))}
            elif ev.get("type") == "content_block_delta" and isinstance(ev.get("delta"), dict) \
                    and ev["delta"].get("type") == "text_delta":
                if partial is None:
                    partial = {"text": "", "t": t, "sub": bool(o.get("parent_tool_use_id"))}
                if len(partial["text"]) < TEXT_CAP * 2:
                    partial["text"] += str(ev["delta"].get("text") or "")
            continue
        if typ in ("assistant", "result"):
            partial = None   # the whole message (or the session's end) replaces what arrived word by word
        if typ == "system" and o.get("subtype") == "init":
            add("start", t, summary="session started on %s" % (o.get("model") or "?"), model=o.get("model") or "",
                session=o.get("session_id") or "")
        elif typ == "assistant":
            msg = o.get("message") if isinstance(o.get("message"), dict) else {}
            u = msg.get("usage")
            if isinstance(u, dict):
                usage[msg.get("id") or "line-%d" % len(evs)] = sum(
                    int(u.get(k) or 0) for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens",
                                                 "cache_read_input_tokens"))
            sub = bool(o.get("parent_tool_use_id"))
            for c in msg.get("content") or []:
                if not isinstance(c, dict):
                    continue
                ct = c.get("type")
                if ct == "text" and str(c.get("text") or "").strip():
                    text, cut = _cap(c.get("text"))
                    add("message", t, summary=_one_line(c.get("text")), text=text, cut=cut, sub=sub)
                elif ct in ("thinking", "redacted_thinking"):
                    secs = o.get("thinking_duration_ms")
                    secs = round(secs / 1000.0, 1) if isinstance(secs, (int, float)) else None
                    text, cut = _cap(c.get("thinking") or "")
                    add("thinking", t, summary="thinking" + (" (%s s)" % secs if secs is not None else ""),
                        secs=secs, text=text, cut=cut, sub=sub)
                elif ct == "tool_use":
                    name, inp = str(c.get("name") or "?"), c.get("input")
                    target, detail = _target(name, inp)
                    calls[c.get("id")] = (name, target)
                    shown = json.dumps(inp, ensure_ascii=False) if inp is not None else ""
                    shown, cut = _cap(shown)
                    if name == "TodoWrite":
                        todos = inp.get("todos") if isinstance(inp, dict) else []
                        add("todo", t, tool=name, summary=_todo_summary(todos), id=c.get("id") or "", sub=sub,
                            todos=[{"content": _one_line(x.get("content"), 300), "status": str(x.get("status") or "")}
                                   for x in (todos or []) if isinstance(x, dict)][:100])
                    else:
                        line = "%s(%s)" % (name, _one_line(target, SUMMARY_CAP - len(name) - 2))
                        add("tool_call", t, tool=name, target=_one_line(target, 2000), detail=_one_line(detail, 400),
                            summary=line, id=c.get("id") or "", input=shown, cut=cut, sub=sub)
        elif typ == "user":
            msg = o.get("message") if isinstance(o.get("message"), dict) else {}
            content = msg.get("content")
            for c in content if isinstance(content, list) else []:
                if not isinstance(c, dict) or c.get("type") != "tool_result":
                    continue
                name, target = calls.get(c.get("tool_use_id"), ("?", ""))
                done_ids.add(c.get("tool_use_id"))
                text = _result_text(c.get("content"))
                m = _EXIT_RE.match(text)
                status = "exit %s" % m.group(1) if m else ("error" if c.get("is_error") else "ok")
                first = next((ln for ln in text.splitlines()[1 if m else 0:] if ln.strip()), "")
                shown, cut = _cap(text)
                add("tool_result", t, tool=name, target=_one_line(target, 2000), status=status,
                    summary="%s %s%s" % (name, status, (": " + _one_line(first, 120)) if first else ""),
                    id=c.get("tool_use_id") or "", text=shown, cut=cut, lines=text.count("\n") + 1 if text else 0,
                    sub=bool(o.get("parent_tool_use_id")))
        elif typ == "result":
            err = bool(o.get("is_error")) or (o.get("subtype") not in (None, "success"))
            text, cut = _cap(o.get("result") or "")
            add("end", t, status="error" if err else "ok", text=text, cut=cut,
                summary=_one_line(o.get("result") or o.get("subtype") or ""), subtype=o.get("subtype") or "",
                secs=round((o.get("duration_ms") or 0) / 1000.0, 1), turns=o.get("num_turns"))
        elif typ == "loop_segment":
            add("segment", _epoch(o.get("written_at")) or (o.get("kept_at") or t_last),
                summary="session resumed or run again")
        elif typ == "loop_truncated":
            add("truncated", t_last, summary="%d stream lines (%d bytes) not kept: over the %s MB cap" % (
                o.get("dropped_lines") or 0, o.get("dropped_bytes") or 0, o.get("cap_mb")))
        elif typ == "loop_dropped":
            add("truncated", t_last, summary="one stream line of %d bytes not kept" % (o.get("bytes") or 0))
        elif typ == "system" and o.get("subtype") in ("api_error", "error"):
            add("error", t, summary=_one_line(o.get("error") or o.get("message") or "error"))
    ended = False
    for e in reversed(evs):
        if e["kind"] == "end":
            ended = True
        elif e["kind"] == "tool_call" and not ended and e.get("id") and e["id"] not in done_ids:
            e["running"], e["started"] = True, e["t"]
    if partial is not None:
        text = mask(partial["text"], secrets)
        text = re.sub(r"\S+\Z", "", text).rstrip()  # the word still being written is held back
        if text.strip():
            shown, cut = _cap(text)
            add("partial", partial["t"] if partial["t"] is not None else t_last, summary=_one_line(text), text=shown,
                cut=cut, sub=partial["sub"])
    return evs


def call_spans(evs):
    """[{i, tool, target, detail, t0, t1, secs, status, text, sub}]: each tool call of EVS (one session) paired with its
    result by id; t1/secs stay None while the call runs or when the session ended before its result (S009a)."""
    out, by_id = [], {}
    for e in evs:
        if e.get("kind") == "tool_call":
            s = {"i": e.get("i"), "tool": e.get("tool") or "", "target": e.get("target") or "",
                 "detail": e.get("detail") or "", "t0": e.get("t"), "t1": None, "secs": None, "status": "",
                 "text": "", "sub": bool(e.get("sub"))}
            out.append(s)
            if e.get("id"):
                by_id[e["id"]] = s
        elif e.get("kind") == "tool_result":
            s = by_id.pop(e.get("id"), None)
            if s is not None:
                s.update(t1=e.get("t"), status=e.get("status") or "", text=e.get("text") or "")
                if isinstance(s["t0"], (int, float)) and isinstance(s["t1"], (int, float)):
                    s["secs"] = max(0.0, s["t1"] - s["t0"])
    return out


def summarise(evs):
    """The small per-attempt summary of normalised events (kept beside the stream and copied to the archive)."""
    ts = [e["t"] for e in evs if isinstance(e.get("t"), (int, float))]
    tools, files = {}, []
    for e in evs:
        if e["kind"] == "tool_call":
            tools[e["tool"]] = tools.get(e["tool"], 0) + 1
            if e["tool"] in EDIT_TOOLS and e["target"] and e["target"] not in files:
                files.append(e["target"])
    end = next((e for e in reversed(evs) if e["kind"] == "end"), None)
    return {"events": len(evs), "tools": tools, "files": files[:200],
            "errors": sum(1 for e in evs if e["kind"] == "error" or (e["kind"] == "tool_result" and e["status"] != "ok")),
            "tokens": evs[-1]["tokens"] if evs else 0,
            "started": int(min(ts)) if ts else None, "ended": int(max(ts)) if ts else None,
            "secs": int(max(ts) - min(ts)) if ts else None,
            "outcome": (end["status"] if end else "no result"), "final": (end["summary"] if end else "")}


# ---------------------------------------------------------------------------------------------- reading
def _kv(path):
    out = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                k, sep, v = line.rstrip("\n").partition("=")
                if sep and k not in out:
                    out[k] = v
    except OSError:
        pass
    return out


def _runner_file(path):
    """PATH when it is a runner temp stream (`claude-loop-iter.*`, a regular file), else None."""
    if not path:
        return None
    try:
        real = os.path.realpath(path)
    except (OSError, ValueError):
        return None
    if not os.path.basename(path).startswith(RAW_PREFIX) or not os.path.basename(real).startswith(RAW_PREFIX):
        return None
    base = os.path.basename(real)[len(RAW_PREFIX):]
    if not base or not re.match(r"^[A-Za-z0-9_-]+$", base) or not os.path.isfile(real):
        return None
    return real


def running(loop_dir):
    """[{program, step, attempt, rung, started, out}] of the running attempts (current and parallel workers)."""
    st = Path(loop_dir) / ".state"
    files = [st / "current"] + sorted((st / "workers").glob("w*")) if (st / "workers").is_dir() else [st / "current"]
    rows, seen = [], set()
    for f in files:
        if f.name.endswith((".rc", ".kill", ".turn", ".t")) or not f.is_file():
            continue
        kv = _kv(f)
        out = _runner_file(kv.get("out"))
        try:
            att = int(kv.get("attempt") or 0)
        except ValueError:
            att = 0
        key = (kv.get("program"), kv.get("step"), att)
        if out and att > 0 and key not in seen:
            seen.add(key)
            rows.append({"program": kv.get("program") or "", "step": kv.get("step") or "", "attempt": att,
                         "rung": kv.get("rung") or "", "started": kv.get("started") or "", "out": out})
    return rows


def attempts(loop_dir, program, step):
    """[{attempt, kept, running, bytes, rung, truncated, removed}] of a step, oldest first."""
    _check(program, step)
    d = act_dir(loop_dir) / program
    rows = {}
    rx = re.compile(r"^%s-a(\d+)\.(json|jsonl\.gz)$" % re.escape(step))
    for f in d.iterdir() if d.is_dir() else ():
        m = rx.match(f.name)
        if not m:
            continue
        n = int(m.group(1))
        r = rows.setdefault(n, {"attempt": n, "kept": False, "running": False, "bytes": 0, "rung": "",
                                "truncated": False, "removed": None})
        if m.group(2) == "jsonl.gz":
            r["kept"] = True
        else:
            s = _read_json(f) or {}
            r.update({"bytes": s.get("kept_bytes") or 0, "rung": s.get("rung") or "",
                      "truncated": bool(s.get("truncated")), "removed": s.get("removed")})
    for run in running(loop_dir):
        if run["program"] == program and run["step"] == step:
            r = rows.setdefault(run["attempt"], {"attempt": run["attempt"], "kept": False, "bytes": 0,
                                                 "truncated": False, "removed": None})
            r.update({"running": True, "rung": run["rung"]})
    return [rows[k] for k in sorted(rows)]


def read_lines(loop_dir, program, step, attempt):
    """(lines, running) of one attempt: the live runner file while it runs (the kept stream before it, when the
    attempt is a resumed one), else the kept stream; ([], False) when there is none."""
    _check(program, step, attempt)
    lines = []
    p = stream_path(loop_dir, program, step, attempt)
    if p.exists():
        lines = [x.decode("utf-8", "replace") for x in _old_lines(p)]
    for run in running(loop_dir):
        if run["program"] == program and run["step"] == step and run["attempt"] == attempt:
            try:
                with open(run["out"], "rb") as f:
                    live = f.read(DEFAULT_MAX_MB * 1024 * 1024 * 2).decode("utf-8", "replace").splitlines()
            except OSError:
                live = []
            if lines:
                lines.append(json.dumps({"type": "loop_segment"}))
            return lines + live, True
    return lines, False


def events(loop_dir, program, step, attempt=None, since=0, limit=LIMIT_DEFAULT, secrets=()):
    """The Work view answer for one attempt (default: the running one, else the latest): its events from index
    SINCE (at most LIMIT), `next` for the following poll, `more` when LIMIT cut it, the attempts list."""
    _check(program, step)
    atts = attempts(loop_dir, program, step)
    if attempt is None:
        run = [a for a in atts if a.get("running")]
        attempt = run[-1]["attempt"] if run else (atts[-1]["attempt"] if atts else None)
    out = {"program": program, "step": step, "attempts": atts, "attempt": attempt, "running": False,
           "events": [], "next": 0, "more": False, "summary": None}
    if attempt is None:
        return out
    lines, live = read_lines(loop_dir, program, step, int(attempt))
    evs = normalise(lines, secrets)
    since = max(0, int(since or 0))
    limit = max(1, min(int(limit or LIMIT_DEFAULT), LIMIT_MAX))
    part = evs[since:since + limit]
    out.update({"running": live, "events": part, "next": since + len(part), "more": since + len(part) < len(evs),
                "total": len(evs)})
    if not live:
        s = _read_json(summary_path(loop_dir, program, step, int(attempt)))
        out["summary"] = mask_obj(s, secrets) if s else None
    else:
        out["summary"] = summarise(evs)
    return out


# ---------------------------------------------------------------------------------------------- live screen
def _unmark(evs):
    """Drop the running marks of a session that is no longer live (it was killed before a call's result)."""
    for e in evs:
        e.pop("running", None)
        e.pop("started", None)
    return evs


def job_name(command):
    """The job name of the last `loopster/detach.sh <name>` or `loopster/waitpid.sh <name>` (.ps1 too) in COMMAND, else
    None."""
    names = _JOB_CALL_RE.findall(str(command or ""))
    name = names[-1] if names else None
    return name if name and JOB_NAME_RE.match(name) and ".." not in name else None


def job_tail(loop_dir, name, secrets=(), lines=JOB_TAIL_LINES, cap=JOB_TAIL_BYTES):
    """{name, text, cut, bytes, mtime} of the end of `loopster/<NAME>.log`, only when detach.sh wrote it: the name is a
    plain job name, `loopster/<NAME>.pid` exists, neither file is a link and the log lies in LOOPSTER_DIR itself. The text
    is the last LINES lines of at most CAP bytes, masked. None otherwise."""
    if not isinstance(name, str) or not JOB_NAME_RE.match(name) or ".." in name:
        return None
    try:
        root = os.path.realpath(str(loop_dir))
        log, pid = os.path.join(root, name + ".log"), os.path.join(root, name + ".pid")
        if os.path.islink(log) or os.path.islink(pid) or not os.path.isfile(log) or not os.path.isfile(pid):
            return None
        if os.path.dirname(os.path.realpath(log)) != root:
            return None
        st = os.stat(log)
        with open(log, "rb") as f:
            f.seek(max(0, st.st_size - cap))
            raw = f.read(cap)
    except OSError:
        return None
    text = raw.decode("utf-8", "replace")
    cut = st.st_size > cap
    if cut and "\n" in text:
        text = text.split("\n", 1)[1]  # the first line read is a part of a line
    rows = text.splitlines()
    if len(rows) > lines:
        rows, cut = rows[-lines:], True
    return {"name": name, "text": mask("\n".join(rows), secrets), "cut": cut, "bytes": st.st_size,
            "mtime": int(st.st_mtime)}


def _load(loop_dir, program, step, attempt, secrets=()):
    """(events, live) of one attempt, running marks dropped when it is not live."""
    lines, live = read_lines(loop_dir, program, step, int(attempt))
    evs = normalise(lines, secrets)
    return (evs if live else _unmark(evs)), live


def live(loop_dir, program, step, attempt=None, since=0, limit=LIMIT_DEFAULT, secrets=()):
    """The Live screen answer for one attempt (OWNER-UX § 6f.2): `events` (default: the running attempt) plus
    `partial` (the last event is provisional: `next` points at it, so the next poll gets it again or the message
    that replaced it), `running_call` ({i, tool, target, started} of the call still running, else None) and `job`
    (job_tail of the detached job that running Bash call started or waits on, else None)."""
    _check(program, step)
    atts = attempts(loop_dir, program, step)
    if attempt is None:
        run = [a for a in atts if a.get("running")]
        attempt = run[-1]["attempt"] if run else (atts[-1]["attempt"] if atts else None)
    out = {"program": program, "step": step, "attempts": atts, "attempt": attempt, "running": False, "events": [],
           "next": 0, "more": False, "total": 0, "partial": False, "running_call": None, "job": None, "summary": None}
    if attempt is None:
        return out
    evs, is_live = _load(loop_dir, program, step, attempt, secrets)
    since = max(0, int(since or 0))
    limit = max(1, min(int(limit or LIMIT_DEFAULT), LIMIT_MAX))
    part = evs[since:since + limit]
    nxt, more = since + len(part), since + len(part) < len(evs)
    partial = bool(part) and not more and part[-1]["kind"] == "partial"
    if partial:
        nxt = part[-1]["i"]
    out.update({"running": is_live, "events": part, "next": nxt, "more": more, "total": len(evs), "partial": partial})
    if is_live:
        call = next((e for e in reversed(evs) if e["kind"] == "tool_call" and e.get("running")), None)
        if call is not None:
            out["running_call"] = {"i": call["i"], "tool": call["tool"], "target": call["target"],
                                   "started": call.get("started")}
            if call["tool"] in ("Bash", "PowerShell"):
                out["job"] = job_tail(loop_dir, job_name(call["target"]), secrets)
        out["summary"] = summarise(evs)
    else:
        s = _read_json(summary_path(loop_dir, program, step, int(attempt)))
        out["summary"] = mask_obj(s, secrets) if s else None
    return out


def _model_of(rung):
    """The model part of a rung (`opus-high` → `opus`, `qwen:coder-high` → `qwen:coder`)."""
    rung = str(rung or "")
    return rung.rsplit("-", 1)[0] if "-" in rung else rung


def history(loop_dir, program, step, start=0, limit=LIMIT_DEFAULT, secrets=(), ends=None):
    """A step's whole session history (OWNER-UX § 6f.2), every attempt in order, paged from the start: `events`
    carry `a` (attempt) and `g` (index over the whole history, `from=` of the next page is `next`); `attempts`
    rows give rung, model, outcome, why it ended (ENDS: {attempt: {outcome, why}}, the step report's), kept /
    removed (the retention date; its summary stays), and the slice of the history it holds (`first`, `count`)."""
    _check(program, step)
    ends = ends or {}
    rows, allev = [], []
    for a in attempts(loop_dir, program, step):
        n = a["attempt"]
        evs, is_live = _load(loop_dir, program, step, n, secrets)
        s = _read_json(summary_path(loop_dir, program, step, n))
        summ = summarise(evs) if is_live else (mask_obj(s, secrets) if s else None)
        model = next((e.get("model") for e in evs if e["kind"] == "start" and e.get("model")), "") or \
            _model_of(a.get("rung"))
        end = ends.get(n) or ends.get(str(n)) or {}
        rows.append({"attempt": n, "rung": a.get("rung") or "", "model": model, "running": is_live,
                     "kept": bool(a.get("kept")), "removed": a.get("removed"), "truncated": bool(a.get("truncated")),
                     "outcome": mask(str(end.get("outcome") or ("running" if is_live else (summ or {}).get("outcome")
                                                                   or ""))),
                     "why": mask(str(end.get("why") or "")), "first": len(allev), "count": len(evs), "summary": summ})
        for e in evs:
            e = dict(e, a=n, g=len(allev))
            allev.append(e)
    start = max(0, int(start or 0))
    limit = max(1, min(int(limit or LIMIT_DEFAULT), LIMIT_MAX))
    part = allev[start:start + limit]
    nxt, more = start + len(part), start + len(part) < len(allev)
    partial = bool(part) and not more and part[-1]["kind"] == "partial"
    if partial:
        nxt = part[-1]["g"]
    return {"program": program, "step": step, "attempts": rows, "events": part, "next": nxt, "more": more,
            "total": len(allev), "partial": partial}


_NEXT_STEP_RE = re.compile(r"^- \[ \] \*\*([A-Za-z][A-Za-z0-9]{0,39})\*\*", re.M)
_PROGRAM_RE = re.compile(r"^<!-- program: ([A-Za-z0-9._-]{1,200}) -->", re.M)


def follow(loop_dir, alive, now=None):
    """What the Live screen's follow mode shows now (OWNER-UX § 6f.2): `state` running (the running attempts,
    parallel ones too), waiting (the runner's `.state/wait`: kind, until, reason, since — usage limit, environment
    fault, owner hold, run window …), between (the next step starts next), boundary (the program is finished, the
    next queued program starts next), done (nothing left) or stopped (no runner). Also `program`, `next` (the first
    unchecked step) and `next_program`. Never a file path."""
    now = time.time() if now is None else now
    loop_dir = Path(loop_dir)
    tasks = ""
    try:
        tasks = (loop_dir / "TASKS.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        pass
    m, nx = _PROGRAM_RE.search(tasks), _NEXT_STEP_RE.search(tasks)
    qdir = loop_dir / "queue"
    queued = sorted(f.name[:-3] for f in qdir.glob("*.md")) if qdir.is_dir() else []
    run = [{k: r[k] for k in ("program", "step", "attempt", "rung", "started")} for r in running(loop_dir)] \
        if alive else []
    wait = None
    w = _kv(loop_dir / ".state" / "wait") if alive else {}
    if w.get("kind"):
        def num(k):
            v = str(w.get(k) or "").strip()
            return int(v) if v.isdigit() else None
        wait = {"kind": _one_line(w.get("kind"), 20), "until": num("until") or None,
                "reason": mask(_one_line(w.get("reason") or "", 200)), "since": num("since")}
    out = {"program": m.group(1) if m else None, "next": nx.group(1) if nx else None,
           "next_program": None if nx else (queued[0] if queued else None), "running": run, "wait": wait,
           "alive": bool(alive), "now": int(now)}
    if run:
        out["state"] = "running"
    elif not alive:
        out["state"] = "stopped"
    elif wait:
        out["state"] = "waiting"
    elif out["next"]:
        out["state"] = "between"
    else:
        out["state"] = "boundary" if out["next_program"] else "done"
    return out


# ---------------------------------------------------------------------------------------------- diffs
def _git(repo, *args):
    try:
        r = subprocess.run(["git", "-C", str(repo)] + list(args), capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None


_DIFF_HDR = re.compile(r"^diff --git a/(.*?) b/(.*)$")


def diffs(repo, commits, secrets=(), cap=DIFF_CAP, file_cap=DIFF_FILE_CAP):
    """{commits: [{sha, subject, time, files: [{path, status, add, del, patch, cut}]}], cut} of COMMITS
    ([{sha, subject, time}]), each file's patch masked and cut at FILE_CAP bytes, the whole at CAP."""
    out, used, cut_all = [], 0, False
    for c in commits:
        sha = str(c.get("sha") or "")
        if not SHA_RE.match(sha):
            continue
        text = _git(repo, "show", "--no-color", "--no-ext-diff", "--format=", "--patch", "-M", sha, "--")
        files = []
        cur = None
        for line in (text or "").splitlines():
            m = _DIFF_HDR.match(line)
            if m:
                cur = {"path": m.group(2), "status": "modified", "add": 0, "del": 0, "lines": []}
                files.append(cur)
                continue
            if cur is None:
                continue
            if line.startswith("new file mode"):
                cur["status"] = "added"
            elif line.startswith("deleted file mode"):
                cur["status"] = "deleted"
            elif line.startswith("rename from"):
                cur["status"] = "renamed"
            elif line.startswith("Binary files"):
                cur["status"] += " (binary)"
            elif line.startswith("+") and not line.startswith("+++"):
                cur["add"] += 1
            elif line.startswith("-") and not line.startswith("---"):
                cur["del"] += 1
            cur["lines"].append(line)
        rows = []
        for f in files:
            patch = mask("\n".join(f.pop("lines")), secrets)
            raw = patch.encode("utf-8")
            room = max(0, min(file_cap, cap - used))
            f["cut"] = len(raw) > room
            if f["cut"]:
                cut_all = cut_all or room < file_cap
                patch = raw[:room].decode("utf-8", "ignore")
            used += len(patch.encode("utf-8"))
            f["patch"] = patch
            f["path"] = mask(f["path"], secrets)
            rows.append(f)
        out.append({"sha": sha, "subject": mask(str(c.get("subject") or ""), secrets), "time": c.get("time"),
                    "files": rows})
    return {"commits": out, "cut": cut_all}


# ---------------------------------------------------------------------------------------------- CLI
def main(argv=None):
    ap = argparse.ArgumentParser(prog="activity.py", description="Step work view data (OWNER-UX § 6f)")
    sub = ap.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("keep")
    p.add_argument("--loop", required=True)
    p.add_argument("--raw", required=True)
    p.add_argument("--program", required=True)
    p.add_argument("--step", required=True)
    p.add_argument("--attempt", type=int, required=True)
    p.add_argument("--max-mb", type=int, default=DEFAULT_MAX_MB)
    p.add_argument("--keep-days", type=int, default=DEFAULT_KEEP_DAYS)
    p.add_argument("--rung", default="")
    p = sub.add_parser("prune")
    p.add_argument("--loop", required=True)
    p.add_argument("--keep-days", type=int, default=DEFAULT_KEEP_DAYS)
    p.add_argument("--active", default=None)
    p = sub.add_parser("archive")
    p.add_argument("--loop", required=True)
    p.add_argument("--program", required=True)
    p.add_argument("--dest", required=True)
    p = sub.add_parser("events")
    p.add_argument("--loop", required=True)
    p.add_argument("--program", required=True)
    p.add_argument("--step", required=True)
    p.add_argument("--attempt", type=int, default=None)
    p.add_argument("--since", type=int, default=0)
    p.add_argument("--limit", type=int, default=LIMIT_DEFAULT)
    a = ap.parse_args(argv)
    try:
        if a.verb == "keep":
            if not os.path.isfile(a.raw):
                return 0
            keep(a.loop, a.raw, a.program, a.step, a.attempt, a.max_mb, a.keep_days, a.rung)
        elif a.verb == "prune":
            print(prune(a.loop, a.keep_days, a.active))
        elif a.verb == "archive":
            print("1" if archive(a.loop, a.program, a.dest) else "0")
        elif a.verb == "events":
            print(json.dumps(events(a.loop, a.program, a.step, a.attempt, a.since, a.limit), ensure_ascii=False))
    except ValueError as e:
        print("activity.py: %s" % e, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
