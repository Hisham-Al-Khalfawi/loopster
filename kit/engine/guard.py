#!/usr/bin/env python3
"""In-session repeat guard (FEATURES § 18.2): a worker hook on PostToolUse and PostToolUseFailure that notices a
worker going round in circles inside one attempt and tells it once to stop and think.

Triggers (rule-based, R = LOOPSTER_GUARD_REPEATS): `repeat` (the same command failed with the same normalized error
line R times with no file change in between), `flip` (the same file edited back and forth R times), `errors`
(2 × R failed calls in a row; failed read-only calls are not counted). A fired pattern nudges while
LOOPSTER_GUARD_NUDGES are left, then marks the attempt looping; with LOOPSTER_GUARD_STOP=on a stop note follows and the
session ends 8 tool calls later (or at once when the pattern fires again) through {"continue": false}.

The state (LOOPSTER_GUARD_STATE, one attempt) holds counters and 12-hex signatures only, never command lines, tool
output or file contents. Not a safety feature: any problem → exit 0 with no output.

    python3 -B loopster/engine/guard.py hook                       (hook input on stdin; env as below)
    python3 -B loopster/engine/guard.py summary --state <file> [--json] [--since <epoch>]   (metrics fields, when it fired)
    python3 -B loopster/engine/guard.py line --state <file> --step <id> looping|ended   (the runner's log line)
    python3 -B loopster/engine/guard.py prompt --state <file> --metrics <file> --program <slug> --step <id>

Env of `hook` (set by the runner): LOOPSTER_GUARD_STATE, LOOPSTER_GUARD_REPEATS (3), LOOPSTER_GUARD_NUDGES (1),
LOOPSTER_GUARD_STOP (off), LOOPSTER_STEP_ID.
"""
import hashlib
import json
import os
import sys
import time

STOP_AFTER = 8          # tool calls between the stop note and the end
KEYS_MAX = 50           # repeat keys and edited files kept
PAIRS_MAX = 30          # edit pairs (and Write contents) kept per file
TAIL_MAX = 2 * 1024 * 1024   # transcript bytes read at most per call (fallback without PostToolUseFailure)
EDIT_TOOLS = ("edit", "write", "multiedit", "notebookedit")
FAIL_EVENT = "PostToolUseFailure"


def sig(text):
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()[:12]


def _int(name, default, lo, hi):
    try:
        v = int(os.environ.get(name, "") or default)
    except ValueError:
        v = default
    return min(max(v, lo), hi)


def settings():
    return {"R": _int("LOOPSTER_GUARD_REPEATS", 3, 2, 20), "nudges": _int("LOOPSTER_GUARD_NUDGES", 1, 0, 5),
            "stop": (os.environ.get("LOOPSTER_GUARD_STOP") or "off").strip().lower() == "on",
            "step": os.environ.get("LOOPSTER_STEP_ID") or ""}


def empty(step=""):
    return {"v": 1, "step": step, "calls": 0, "failed_run": 0, "repeat": {}, "edits": {}, "nudges": 0,
            "trigger": None, "what": None, "n": 0, "looping": False, "stop": None, "stop_at": None,
            "changes": 0, "fe": 0, "offset": 0}


def load(path, step=""):
    try:
        with open(path, encoding="utf-8") as f:
            st = json.load(f)
        if isinstance(st, dict) and st.get("v") == 1:
            base = empty(st.get("step") or step)
            base.update(st)
            return base
    except (OSError, ValueError):
        pass
    return empty(step)


def save(path, st):
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, separators=(",", ":"), sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


class _Lock:
    """Best-effort lock around the state (parallel tool calls run their hooks at the same time)."""

    def __init__(self, path):
        self.f = None
        try:
            self.f = open(path + ".lock", "a+b")
        except OSError:
            return
        deadline = time.time() + 0.15
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    self.f.seek(0)
                    msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except (OSError, ImportError):
                if time.time() > deadline:
                    return
                time.sleep(0.01)

    def close(self):
        if self.f:
            try:
                self.f.close()          # closing releases the lock on both systems
            except OSError:
                pass


# ---------------------------------------------------------------------------------------------- one tool call

def _helpers():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import pitfalls   # noqa: E402  (normalize, error_line, command_shape, _mask)
    import readwork   # noqa: E402  (is_read_call, § 17.2)
    return pitfalls, readwork


def _shell(name):
    return {"bash": "bash", "powershell": "powershell"}.get(str(name or "").lower())


def _relpath(path, cwd):
    p = str(path or "")
    if not p:
        return None
    try:
        full = os.path.abspath(os.path.join(cwd or os.getcwd(), p))
        rel = os.path.relpath(full, os.path.abspath(cwd or os.getcwd()))
    except ValueError:                                   # another drive on Windows
        return "<outside>/" + sig(p)
    if rel == ".." or rel.startswith(".." + os.sep):
        return "<outside>/" + sig(full)
    return rel.replace(os.sep, "/")


def _cap(d, maxn):
    while len(d) > maxn:
        d.pop(next(iter(d)))


def _edit_pairs(name, inp):
    """[(old sig, new sig)] of a successful edit, or ('write', content sig) for a Write."""
    if name == "write":
        return [("write", sig(inp.get("content") or ""))]
    if name == "multiedit":
        return [(sig(e.get("old_string") or ""), sig(e.get("new_string") or ""))
                for e in (inp.get("edits") or []) if isinstance(e, dict)]
    if name == "notebookedit":
        return [("write", sig("%s|%s|%s" % (inp.get("cell_id") or "", inp.get("edit_mode") or "",
                                             inp.get("new_source") or "")))]
    return [(sig(inp.get("old_string") or ""), sig(inp.get("new_string") or ""))]


class Guard:
    def __init__(self, st, conf, cwd=""):
        self.st, self.conf, self.cwd = st, conf, cwd
        self.out = None                                  # (kind, text): note | stop

    # -- the three triggers --------------------------------------------------------------------------
    def failure(self, name, inp, error):
        st, key = self.st, str(name or "").lower()
        pitfalls, readwork = _helpers()
        read_only = readwork.is_read_call(name, inp)
        if not read_only:
            st["failed_run"] += 1
        shell = _shell(name)
        if shell:
            cmd = " ".join(str(inp.get("command") or "").split())
            norm = pitfalls.normalize(pitfalls.error_line(error)) if cmd else None
            if norm is not None:
                k = "%s:%s" % (sig(cmd), sig(norm))
                e = st["repeat"].pop(k, None) or {"n": 0}
                e["n"] = e["n"] + 1 if e.get("c") == st["changes"] else 1
                e["c"] = st["changes"]
                shape = pitfalls.command_shape(cmd, shell)
                e["shape"] = shape[0] if shape else key
                st["repeat"][k] = e
                _cap(st["repeat"], KEYS_MAX)
                if e["n"] >= self.conf["R"]:
                    masked = pitfalls._mask(cmd)
                    masked = masked if len(masked) <= 80 else masked[:77] + "..."
                    self.fire("repeat", e["shape"], e["n"], "the command `%s` failed the same way" % masked)
                    return
        if not read_only and st["failed_run"] >= 2 * self.conf["R"]:
            n = st["failed_run"]
            self.fire("errors", "%d failed calls" % n, n, "%d tool calls in a row failed" % n)

    def success(self, name, inp):
        st, key = self.st, str(name or "").lower()
        st["failed_run"] = 0
        if key in EDIT_TOOLS:
            st["changes"] += 1
            path = inp.get("file_path") or inp.get("notebook_path")
            rel = _relpath(path, self.cwd)
            if rel is None:
                return
            f = st["edits"].pop(rel, None) or {"pairs": [], "back": 0}
            hit = False
            for a, b in _edit_pairs(key, inp):
                if a == "write":
                    hit = hit or ("write>" + b) in f["pairs"]
                    f["pairs"].append("write>" + b)
                else:
                    if (b + ">" + a) in f["pairs"] or (a + ">" + b) in f["pairs"]:
                        hit = True
                    f["pairs"].append(a + ">" + b)
            f["pairs"] = f["pairs"][-PAIRS_MAX:]
            if hit:
                f["back"] += 1
            st["edits"][rel] = f
            _cap(st["edits"], KEYS_MAX)
            if hit and f["back"] >= self.conf["R"]:
                self.fire("flip", rel, f["back"], "you edited `%s` back and forth" % (path or rel))
            return
        if _shell(name):
            _, readwork = _helpers()
            if not readwork.is_read_call(name, inp):
                st["changes"] += 1

    # -- nudge, looping, stop ------------------------------------------------------------------------
    def fire(self, trigger, what, n, note_what):
        st, conf = self.st, self.conf
        if st["trigger"] is None:
            st["trigger"], st["what"] = trigger, what
        st["n"] = n
        if st["looping"]:
            if st["stop"] == "note":
                self.end()
            return
        if st["nudges"] < conf["nudges"]:
            st["nudges"] += 1
            self.out = ("note", "REPEAT GUARD: you are repeating yourself: %s (%d times). Stop. Re-read the last error "
                        "and what you changed. Try a different approach, or, if the step cannot be done this way, "
                        "record INCOMPLETE (loopster/PROMPT.md \"Handoff without finishing\") and exit." % (note_what, n))
            return
        st["looping"] = True
        if conf["stop"]:
            step = conf["step"] or "<step id>"
            st["stop"], st["stop_at"] = "note", st["calls"] + STOP_AFTER
            self.out = ("note", "REPEAT GUARD STOP: you are still repeating yourself: %s. Do not try again. Record "
                        "INCOMPLETE now (`- Why: repeat guard: %s`), commit only loopster/PROGRESS.md (`chore(loopster): handoff "
                        "%s`), print `STEP_INCOMPLETE %s` on its own line and exit. The session ends after %d more "
                        "tool calls." % (note_what, st["trigger"], step, step, STOP_AFTER))

    def end(self):
        self.st["stop"] = "ended"
        self.out = ("stop", "repeat guard: %s" % self.st["trigger"])


# ---------------------------------------------------------------------------------------------- transcript fallback

def _missed_failures(st, transcript, current_id):
    """Failed calls since the last hook call, read from the transcript (Claude Code without PostToolUseFailure)."""
    out = []
    try:
        size = os.path.getsize(transcript)
        start = st.get("offset") or 0
        if size < start:
            start = 0
        start = max(start, size - TAIL_MAX)
        with open(transcript, "rb") as f:
            f.seek(start)
            data = f.read(size - start)
    except (OSError, TypeError):
        return out
    end = data.rfind(b"\n")
    if end < 0:
        return out
    st["offset"] = start + end + 1
    uses = {}
    for raw in data[:end].split(b"\n"):
        if b'"tool_use"' not in raw and b'"is_error":true' not in raw:
            continue
        try:
            rec = json.loads(raw)
        except ValueError:
            continue
        content = (rec.get("message") or {}).get("content") if isinstance(rec, dict) else None
        if not isinstance(content, list):
            continue
        for b in content:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                uses[b.get("id")] = (b.get("name"), b.get("input") if isinstance(b.get("input"), dict) else {})
            elif b.get("type") == "tool_result" and b.get("is_error") and b.get("tool_use_id") != current_id:
                name, inp = uses.get(b.get("tool_use_id"), ("", {}))
                out.append((name, inp, b.get("content")))
    return out


# ---------------------------------------------------------------------------------------------- entry points

def run_hook(data, state_path, conf):
    """One hook call: updates the state file; returns the JSON object to print, or None."""
    if not isinstance(data, dict):
        return None
    event = data.get("hook_event_name") or "PostToolUse"
    name = data.get("tool_name") or ""
    inp = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    lock = _Lock(state_path)
    try:
        st = load(state_path, conf["step"])
        g = Guard(st, conf, data.get("cwd") or "")
        st["calls"] += 1
        if st["stop"] == "ended" or (st["stop"] == "note" and st["stop_at"] is not None and st["calls"] >= st["stop_at"]):
            g.end()
        else:
            if event == FAIL_EVENT:
                st["fe"] = 1
                if not data.get("is_interrupt"):
                    g.failure(name, inp, data.get("error") or "")
            else:
                if not st["fe"] and data.get("transcript_path"):
                    for n2, i2, c2 in _missed_failures(st, data["transcript_path"], data.get("tool_use_id")):
                        if g.out is None or g.out[0] != "stop":
                            g.failure(n2, i2, c2)
                if g.out is None or g.out[0] != "stop":
                    keep = g.out
                    g.success(name, inp)
                    g.out = g.out or keep
        save(state_path, st)
    finally:
        lock.close()
    if g.out is None:
        return None
    if g.out[0] == "stop":
        return {"continue": False, "stopReason": g.out[1]}
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": g.out[1]}}


def hook():
    try:
        path = os.environ.get("LOOPSTER_GUARD_STATE") or ""
        if not path:
            return 0
        data = json.loads(sys.stdin.read() or "null")
        res = run_hook(data, path, settings())
        if res is not None:
            sys.stdout.write(json.dumps(res) + "\n")
    except Exception:                                    # noqa: BLE001 — never break a worker
        pass
    return 0


def summary(st):
    """The metrics fields of § 18.3, only when the guard fired."""
    if not st or not st.get("trigger"):
        return {}
    out = {"guard_nudges": int(st.get("nudges") or 0), "guard_trigger": st["trigger"]}
    if st.get("looping"):
        out["guard_looping"] = 1
    if st.get("stop") in ("note", "ended"):
        out["guard_stop"] = st["stop"]
    return out


def log_line(st, step, kind):
    if kind == "ended":
        return "repeat guard: %s ending the attempt (%s)" % (step, st.get("trigger") or "?")
    k = int(st.get("nudges") or 0)
    return "repeat guard: %s repeating (%s: %s, %d times; %d redirect%s)" % (
        step, st.get("trigger") or "?", st.get("what") or "?", int(st.get("n") or 0), k, "" if k == 1 else "s")


def prompt_line(state_path, metrics_path, program, step):
    """The retry's prompt line when the newest attempt of the step was looping; '' otherwise."""
    last = None
    try:
        with open(metrics_path, encoding="utf-8") as f:
            for raw in f:
                try:
                    r = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(r, dict) and r.get("step") == step and r.get("program") == program \
                        and r.get("kind", "attempt") == "attempt":
                    last = r
    except OSError:
        return ""
    if not last or str(last.get("guard_looping") or "") not in ("1", "True", "true"):
        return ""
    trig = last.get("guard_trigger") or "repeat"
    st = load(state_path) if state_path and os.path.exists(state_path) else {}
    on = ""
    if st.get("step") == step and st.get("looping") and st.get("what"):
        on = " on %s" % st["what"]
    return ("The previous attempt of this step was repeating (repeat guard: %s%s): do not repeat it; read its PROGRESS "
            "entry and take a different approach." % (trig, on))


def main(argv):
    if not argv or argv[0] == "hook":
        return hook()
    import argparse
    ap = argparse.ArgumentParser(prog="guard.py")
    ap.add_argument("cmd", choices=("summary", "line", "prompt"))
    ap.add_argument("kind", nargs="?", default="looping")
    ap.add_argument("--state", default="")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--step", default="")
    ap.add_argument("--metrics", default="")
    ap.add_argument("--program", default="")
    ap.add_argument("--since", type=float, default=0, help="summary: nothing when the state is older (another attempt's)")
    a = ap.parse_args(argv)
    st = load(a.state) if a.state and os.path.exists(a.state) else {}
    if st and a.since and os.path.getmtime(a.state) < a.since:
        st = {}
    if a.cmd == "summary":
        s = summary(st)
        if a.json:
            print(json.dumps(s))
        else:
            for k, v in s.items():
                print("%s=%s" % (k, v))
        return 0
    if a.cmd == "line":
        if st:
            print(log_line(st, a.step or st.get("step") or "?", a.kind))
        return 0
    line = prompt_line(a.state, a.metrics, a.program, a.step)
    if line:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
