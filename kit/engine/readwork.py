#!/usr/bin/env python3
"""Reading and working time of a worker attempt (FEATURES § 17.1-17.3; kit 4.2).

Every turn (one assistant API response: the transcript lines of type `assistant` with one `message.id`) is
reading when every tool it calls is read-only, else working; its tokens are its usage (subagents on the calling
turn) and its time runs from the end of the turn before it (the prompt line for the first) to its last tool
result. Only counts leave this module: transcript text, tool inputs and commands are read in memory and dropped.

  readwork.py fields SESSION_ID [--config-dir DIR] [--since EPOCH --until EPOCH]   the nine fields as JSON
  readwork.py raw RAW_STREAM [--config-dir DIR]                                    the same from a stream-json run
  readwork.py command [--powershell] CMD                                           "read" or "work"

Standard library only; never raises to its callers (attempt_fields/from_raw give rw_source "none" on failure).
"""
import datetime
import glob
import json
import os
import re
import shlex
import sys

sys.dont_write_bytecode = True

FIELDS = ("read_secs", "work_secs", "read_tokens", "work_tokens", "read_turns", "work_turns",
          "orient_secs", "orient_tokens", "rw_source")

READ_TOOLS = {"read", "grep", "glob", "toolsearch", "websearch", "webfetch", "ls", "notebookread"}
READ_AGENTS = {"explore", "web-fetch"}
SHELL_TOOLS = {"bash": "bash", "powershell": "powershell"}

# § 17.2 read-only command list (bash)
BASH_PLAIN = {"cat", "head", "tail", "grep", "egrep", "fgrep", "ls", "wc", "echo", "printf", "pwd", "date",
              "cut", "tr", "nl", "stat", "file", "which", "diff", "cmp", "jq"}
GIT_READ = {"log", "show", "diff", "status", "blame", "ls-files", "grep", "rev-parse", "cat-file"}
FIND_BAD = {"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprint0", "-fprintf", "-fls"}
PS_PLAIN = {"get-content", "gc", "cat", "type", "select-string", "sls", "get-childitem", "gci", "ls", "dir",
            "get-item", "test-path", "measure-object", "select-object", "sort-object", "format-table",
            "format-list", "write-output", "echo", "get-date", "resolve-path"}

PUNCT = "();<>|&\n"
SEP_CHARS = set(";|&()\n")
REDIRECT_OPS = {">", ">>", ">|", ">&", "&>", "&>>", "<", "<<", "<<<", "<&", "<>"}
ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_ADDR = r"(?:\d+(?:~\d+)?|\$|/(?:[^/\\]|\\.)*/I?)"
AWK_NAMES = {"awk", "gawk", "mawk", "nawk"}
SED_PRINT = re.compile(r"^(?:%s(?:,%s)?)?\s*!?\s*p$" % (_ADDR, _ADDR))


class _Unreadable(Exception):
    pass


# ---- command rules -----------------------------------------------------------------------------------------
def _match_close(s, i):
    """index of the ')' closing the '(' just before position i (quotes and nesting respected), else -1"""
    depth, q = 1, None
    while i < len(s):
        c = s[i]
        if q == "'":
            if c == "'":
                q = None
        elif c == "\\":
            i += 1
        elif q == '"':
            if c == '"':
                q = None
            elif s.startswith("$(", i):
                j = _match_close(s, i + 2)
                if j < 0:
                    return -1
                i = j
        elif c in "'\"":
            q = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def _body_substitutions(body, shell):
    """substitutions inside an unquoted here-document body (quotes are literal there)"""
    out, i = [], 0
    while i < len(body):
        if body[i] == "\\":
            i += 2
            continue
        if body.startswith("$(", i):
            j = _match_close(body, i + 2)
            if j < 0:
                raise _Unreadable()
            out.append(body[i + 2:j])
            i = j + 1
            continue
        if shell == "bash" and body[i] == "`":
            j = body.find("`", i + 1)
            if j < 0:
                raise _Unreadable()
            out.append(body[i + 1:j])
            i = j + 1
            continue
        i += 1
    return out


def _scan(cmd, shell):
    """-> (outer command, inner commands): substitutions replaced by `_`, here-document bodies removed"""
    out, inner, pending = [], [], []
    i, n, q = 0, len(cmd), None
    while i < n:
        c = cmd[i]
        if q == "'":
            out.append(c)
            if c == "'":
                q = None
            i += 1
            continue
        if c == "\\" and shell == "bash":
            out.append(cmd[i:i + 2])
            i += 2
            continue
        if cmd.startswith("$(", i) or (q is None and cmd[i:i + 2] in ("<(", ">(")):
            j = _match_close(cmd, i + 2)
            if j < 0:
                raise _Unreadable()
            inner.append(cmd[i + 2:j])
            out.append("_" if q else " _ ")
            i = j + 1
            continue
        if c == "`" and shell == "bash":
            j = cmd.find("`", i + 1)
            if j < 0:
                raise _Unreadable()
            inner.append(cmd[i + 1:j])
            out.append("_")
            i = j + 1
            continue
        if q == '"':
            if c == '"':
                q = None
            out.append(c)
            i += 1
            continue
        if c in "'\"":
            q = c
            out.append(c)
            i += 1
            continue
        if cmd.startswith("<<<", i):                 # a here-string: one word, judged as input
            out.append("<<<")
            i += 3
            continue
        if shell == "bash" and cmd.startswith("<<", i):
            m = re.compile(r"<<(-?)[ \t]*(?:'([^']*)'|\"([^\"]*)\"|\\?([A-Za-z0-9_.-]+))").match(cmd, i)
            if not m:
                raise _Unreadable()
            delim = m.group(2) if m.group(2) is not None else (
                m.group(3) if m.group(3) is not None else m.group(4))
            quoted = m.group(4) is None or cmd[m.start(4) - 1] == "\\"
            pending.append((delim, quoted, m.group(1) == "-"))
            out.append(" < _ ")
            i = m.end()
            continue
        if c == "\n" and pending:
            out.append("\n")
            i += 1
            for delim, quoted, strip in pending:
                body = []
                while True:
                    if i >= n:
                        raise _Unreadable()          # no closing delimiter: not a here-document we can read
                    j = cmd.find("\n", i)
                    j = n if j < 0 else j
                    line = cmd[i:j]
                    i = j + 1
                    if (line.lstrip("\t") if strip else line) == delim:
                        break
                    body.append(line)
                if not quoted:
                    inner.extend(_body_substitutions("\n".join(body), shell))
            pending = []
            continue
        out.append(c)
        i += 1
    if q or pending:
        raise _Unreadable()
    return "".join(out), inner


def _tokens(outer):
    lx = shlex.shlex(outer, posix=True, punctuation_chars=PUNCT)
    lx.whitespace = " \t\r"
    lx.commenters = ""
    lx.whitespace_split = True
    try:
        return list(lx)
    except ValueError:
        raise _Unreadable()


def _is_op(tok):
    return tok != "" and all(ch in PUNCT for ch in tok)


def _simple_commands(toks, shell):
    """split at separators; drop redirections (judging their targets) -> list of word lists"""
    cmds, cur, i = [], [], 0
    while i < len(toks):
        t = toks[i]
        if _is_op(t):
            if all(ch in SEP_CHARS for ch in t):
                if cur:
                    cmds.append(cur)
                cur = []
                i += 1
                continue
            if t not in REDIRECT_OPS or i + 1 >= len(toks) or _is_op(toks[i + 1]):
                raise _Unreadable()
            target = toks[i + 1]
            if ">" in t:
                null = "$null" if shell == "powershell" else "/dev/null"
                fd_copy = t in (">&", "<&") and (target.isdigit() or target == "-")
                if not (fd_copy or target.lower() == null):
                    return None                      # output to a file: working
            i += 2
            continue
        cur.append(t)
        i += 1
    if cur:
        cmds.append(cur)
    return cmds


def _is_status_py(words):
    if not words:
        return False
    exe = words[0].replace("\\", "/").rsplit("/", 1)[-1].lower()
    rest = words[1:]
    if exe.endswith(".exe"):
        exe = exe[:-4]
    if not re.match(r"^(python3?(\.\d+)?|py)$", exe):
        return False
    while rest and rest[0].startswith("-"):
        if rest[0] not in ("-B", "-I", "-E", "-s", "-S", "-u", "-3"):
            return False
        rest = rest[1:]
    return bool(rest) and rest[0].replace("\\", "/").endswith("loopster/status.py") and (
        rest[0].replace("\\", "/") == "loopster/status.py" or rest[0].replace("\\", "/").endswith("/loopster/status.py"))


def _git_read(args):
    while args and args[0] in ("-C", "--no-pager"):
        args = args[2:] if args[0] == "-C" else args[1:]
    if not args or args[0] not in GIT_READ:
        return False
    sub, rest = args[0], args[1:]
    for a in rest:
        if a == "--output" or a.startswith("--output="):
            return False
        if sub == "grep" and (a.startswith("-O") or a.startswith("--open-files-in-pager")):
            return False
    return True


def _sed_read(args):
    n_flag, scripts, files, i = False, [], [], 0
    while i < len(args):
        a = args[i]
        if a in ("--quiet", "--silent"):
            n_flag = True
        elif a.startswith("--expression"):
            if "=" in a:
                scripts.append(a.split("=", 1)[1])
            elif i + 1 < len(args):
                i += 1
                scripts.append(args[i])
            else:
                return False
        elif a.startswith("--"):
            if a not in ("--regexp-extended", "--separate", "--unbuffered", "--null-data", "--posix"):
                return False
        elif a.startswith("-") and len(a) > 1:
            for k, ch in enumerate(a[1:]):
                if ch == "n":
                    n_flag = True
                elif ch == "e":
                    tail = a[k + 2:]
                    if tail:
                        scripts.append(tail)
                    elif i + 1 < len(args):
                        i += 1
                        scripts.append(args[i])
                    else:
                        return False
                    break
                elif ch not in "Ersuz":
                    return False                     # -i (in place), -f (script file) and unknown flags
        else:
            files.append(a)
        i += 1
    if not scripts:
        if not files:
            return False
        scripts = [files.pop(0)]
    if not n_flag:
        return False
    for s in scripts:
        for part in re.split(r"[;\n]", s):
            part = part.strip()
            if part and not SED_PRINT.match(part):
                return False
    return True


def _writes_opt(args, bad, takes_arg, long_bad):
    """True when an option that writes or runs something is given: a short cluster holding `bad` before an
    option that takes an argument, or a long option that is (an abbreviation of) one of `long_bad`"""
    for a in args:
        if a == "--":
            break
        if a.startswith("--"):
            opt = a[2:].split("=", 1)[0]
            if opt and any(full.startswith(opt) for full in long_bad):
                return True
        elif a.startswith("-") and len(a) > 1:
            for ch in a[1:]:
                if ch == bad:
                    return True
                if ch in takes_arg:
                    break
    return False


def _awk_read(args):
    """print-only awk (§ 17.2): options -F and -v only, a program without output redirection, pipes,
    system() or @-directives"""
    i = 0
    while i < len(args) and args[i].startswith("-") and len(args[i]) > 1:
        a = args[i]
        if a == "--":
            i += 1
            break
        if a in ("-F", "-v"):
            i += 2
            continue
        if a[:2] in ("-F", "-v"):
            i += 1
            continue
        return False                                 # -f, -i inplace, -p/-o profile, -W, --source, …
    if i >= len(args):
        return False
    prog = args[i].replace(">=", "").replace("||", "")
    return not (">" in prog or "|" in prog or "system" in prog or "@" in prog)


def _word_is_read(words, shell):
    while words and ASSIGN.match(words[0]) and shell == "bash":
        words = words[1:]
    if not words:
        return True                                  # a bare assignment
    w0 = words[0]
    name = w0.replace("\\", "/").rsplit("/", 1)[-1] if shell == "bash" else w0.lower()
    args = words[1:]
    if name in ("cd", "true", ":") and len(args) <= 1:
        return True
    if args and (args[-1] == "--help" or (shell == "powershell" and args[-1] == "-?")) and \
            not any(a.startswith("-") for a in args[:-1]):
        return True                                  # `cmd [sub …] --help`; `bash -c … --help` runs code
    if _is_status_py(words):
        return True
    if name == "git":
        return _git_read(args)
    if shell == "powershell":
        return name in PS_PLAIN
    if name in BASH_PLAIN and name not in ("date", "file"):
        return True
    if name == "rg":
        return not any(a == "--pre" or a.startswith("--pre=") or a == "--pre-glob" for a in args)
    if name == "find":
        return not any(a in FIND_BAD for a in args)
    if name == "sort":                               # -o / --output (any abbreviation) writes, --compress-program runs
        return not _writes_opt(args, "o", "ktST", ("output", "compress-program"))
    if name == "date":                               # -s / --set sets the clock
        return not _writes_opt(args, "s", "dfrI", ("set",))
    if name == "file":                               # -C / --compile writes a .mgc file
        return not _writes_opt(args, "C", "eFfmP", ("compile",))
    if name in AWK_NAMES:
        return _awk_read(args)
    if name == "sed":
        return _sed_read(args)
    return False


def is_read_command(cmd, shell="bash"):
    """True when every simple command of a shell command only reads (§ 17.2); unreadable = working"""
    try:
        return _is_read(cmd if isinstance(cmd, str) else "", shell, 0)
    except (_Unreadable, RecursionError):
        return False


def _is_read(cmd, shell, depth):
    if depth > 8:
        raise _Unreadable()
    outer, inner = _scan(cmd, shell)
    if not all(_is_read(c, shell, depth + 1) for c in inner):
        return False
    cmds = _simple_commands(_tokens(outer), shell)
    if not cmds:
        return False if depth == 0 else cmds is not None
    return all(_word_is_read(c, shell) for c in cmds)


def is_read_call(name, inp):
    """one tool call -> True when it is read-only (§ 17.2 rule 3)"""
    inp = inp if isinstance(inp, dict) else {}
    key = str(name or "").lower()
    if key in READ_TOOLS:
        return True
    if key in ("agent", "task"):
        return str(inp.get("subagent_type") or "").lower() in READ_AGENTS
    if key in SHELL_TOOLS:
        return is_read_command(inp.get("command"), SHELL_TOOLS[key])
    return False


# ---- transcripts -------------------------------------------------------------------------------------------
def config_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")


def find_transcript(session_id, cfg=None):
    if not session_id or not re.match(r"^[A-Za-z0-9_.-]+$", str(session_id)):
        return None
    hits = glob.glob(os.path.join(glob.escape(cfg or config_dir()), "projects", "*", str(session_id) + ".jsonl"))
    if not hits:
        return None
    return max(hits, key=lambda p: (os.path.getsize(p), p))


def parse_ts(s):
    if not isinstance(s, str) or not s:
        return None
    try:
        return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _usage_total(u):
    if not isinstance(u, dict):
        return 0
    return sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_creation_input_tokens",
                                             "cache_read_input_tokens", "output_tokens"))


def _jsonl(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    yield obj
    except OSError:
        return


def _blocks(msg):
    c = msg.get("content") if isinstance(msg, dict) else None
    return [b for b in c if isinstance(b, dict)] if isinstance(c, list) else []


def _file_tokens(path, ids=None):
    """-> (total tokens of a subagent transcript, its first timestamp, its message ids)"""
    by_id, first = {}, None
    for o in _jsonl(path):
        if first is None:
            first = parse_ts(o.get("timestamp"))
        msg = o.get("message")
        if o.get("type") != "assistant" or not isinstance(msg, dict) or msg.get("model") == "<synthetic>":
            continue
        by_id[msg.get("id") or id(o)] = _usage_total(msg.get("usage"))
    return sum(by_id.values()), first, set(by_id)


def _empty(source="none"):
    f = dict.fromkeys(FIELDS)
    f["rw_source"] = source
    return f


def _sum(turns, timed):
    """turns: [{read, tokens, secs}] in order -> the nine fields"""
    f = _empty("transcript" if timed else "stream")
    rs = ws = os_ = 0.0
    rt = wt = ot = 0
    nr = nw = 0
    orienting = True
    for t in turns:
        if t["read"]:
            nr += 1
            rt += t["tokens"]
            rs += t["secs"] or 0
            if orienting:
                ot += t["tokens"]
                os_ += t["secs"] or 0
        else:
            orienting = False
            nw += 1
            wt += t["tokens"]
            ws += t["secs"] or 0
    f.update(read_tokens=rt, work_tokens=wt, read_turns=nr, work_turns=nw, orient_tokens=ot)
    if timed:
        f.update(read_secs=int(round(rs)), work_secs=int(round(ws)), orient_secs=int(round(os_)))
    return f


def _transcript_fields(path, ids=None, window=None):
    turns, order, results, prompts, tool_agent = {}, [], {}, [], {}
    side_tokens = 0
    for idx, o in enumerate(_jsonl(path)):
        typ, msg, when = o.get("type"), o.get("message"), parse_ts(o.get("timestamp"))
        if typ == "assistant" and isinstance(msg, dict):
            if msg.get("model") == "<synthetic>":
                continue
            if o.get("isSidechain"):
                side_tokens += _usage_total(msg.get("usage"))  # an old-style inline subagent: working
                continue
            mid = msg.get("id") or "line-%d" % idx
            t = turns.get(mid)
            if t is None:
                t = turns[mid] = {"idx": idx, "first": when, "last": when, "usage": None, "calls": {}}
                order.append(mid)
            if when is not None:
                t["last"] = when if t["last"] is None else max(t["last"], when)
                if t["first"] is None:
                    t["first"] = when
            if isinstance(msg.get("usage"), dict):
                t["usage"] = msg["usage"]
            for b in _blocks(msg):
                if b.get("type") == "tool_use":
                    t["calls"][b.get("id") or "c%d" % len(t["calls"])] = is_read_call(b.get("name"), b.get("input"))
        elif typ == "user" and isinstance(msg, dict):
            tr = [b for b in _blocks(msg) if b.get("type") == "tool_result"]
            if tr:
                for b in tr:
                    tid = b.get("tool_use_id")
                    if when is not None:
                        results[tid] = max(results.get(tid, when), when)
                    ur = o.get("toolUseResult")
                    if isinstance(ur, dict) and ur.get("agentId"):
                        tool_agent[str(ur["agentId"])] = tid
            elif not o.get("isSidechain"):
                prompts.append((idx, when))
    sel = [m for m in order if (ids is None or m in ids) and (
        window is None or (turns[m]["first"] is not None and window[0] <= turns[m]["first"] <= window[1]))]
    # subagents: tokens on the calling turn (meta.json toolUseId, else the result's agentId); unmatched = working
    call_turn = {tid: m for m in sel for tid in turns[m]["calls"]}
    extra = dict.fromkeys(sel, 0)
    sub_dir = os.path.join(os.path.splitext(path)[0], "subagents")
    for sp in sorted(glob.glob(os.path.join(glob.escape(sub_dir), "agent-*.jsonl"))):
        agent = os.path.basename(sp)[len("agent-"):-len(".jsonl")]
        tool = None
        try:
            with open(sp[:-len(".jsonl")] + ".meta.json", encoding="utf-8") as f:
                tool = (json.load(f) or {}).get("toolUseId")
        except (OSError, ValueError, AttributeError):
            tool = None
        tool = tool or tool_agent.get(agent)
        tok, first, mids = _file_tokens(sp)
        if tool in call_turn:
            extra[call_turn[tool]] += tok
        elif tool is None or tool not in {t for m in turns for t in turns[m]["calls"]}:
            belongs = (ids is None and window is None) or (ids is not None and mids & ids) or (
                window is not None and first is not None and window[0] <= first <= window[1])
            if belongs:
                side_tokens += tok
    if not sel:
        return None
    first_idx = turns[sel[0]]["idx"]
    start = None
    for pidx, pwhen in prompts:
        if pidx < first_idx and pwhen is not None:
            start = pwhen
    stamps = [turns[m][k] for m in sel for k in ("first", "last") if turns[m][k] is not None]
    stamps += [results[t] for m in sel for t in turns[m]["calls"] if t in results]
    last_line = max(stamps) if stamps else None
    if start is None:
        start = turns[sel[0]]["first"]
    out, prev = [], start
    for m in sel:
        t = turns[m]
        if t["calls"]:
            ends = [results.get(tid) for tid in t["calls"]]
            end = last_line if any(e is None for e in ends) else max(ends)
        else:
            end = t["last"]
        if end is None or prev is None:
            secs = 0.0
        else:
            end = max(end, prev)
            secs = end - prev
        prev = end if end is not None else prev
        read = bool(t["calls"]) and all(t["calls"].values())
        out.append({"read": read, "tokens": _usage_total(t["usage"]) + extra.get(m, 0), "secs": secs})
    f = _sum(out, timed=True)
    f["work_tokens"] += side_tokens
    return f


def attempt_fields(session_id, config_dir=None, ids=None, window=None):
    """the nine fields from the session transcript; ids = the attempt's message ids (new attempts), window =
    (started, ended) epoch seconds (past attempts); neither = every turn. rw_source "none" without a transcript."""
    try:
        path = find_transcript(session_id, config_dir)
        if not path:
            return _empty()
        f = _transcript_fields(path, set(ids) if ids is not None else None, window)
        return f if f is not None else _empty()
    except Exception:  # noqa: BLE001  (§ 17.3: a failure never fails extract)
        return _empty()


def _stream_events(raw):
    for line in (raw or "").splitlines():
        s = line.strip()
        if not (s.startswith("{") and s.endswith("}")):
            continue
        try:
            o = json.loads(s)
        except ValueError:
            continue
        if isinstance(o, dict):
            yield o


def from_raw(raw, config_dir=None):
    """the nine fields for a new attempt from its raw stream-json output: the transcript turns whose message
    ids the stream holds; without a transcript the stream's own turns (no times); else rw_source "none"."""
    try:
        sid, main, subs, order = None, {}, {}, []
        for o in _stream_events(raw):
            if o.get("type") == "result" and o.get("session_id"):
                sid = o["session_id"]
            elif o.get("type") == "system" and o.get("subtype") == "init" and o.get("session_id") and not sid:
                sid = o["session_id"]
            msg = o.get("message")
            if o.get("type") != "assistant" or not isinstance(msg, dict) or msg.get("model") == "<synthetic>":
                continue
            mid = msg.get("id") or "ev-%d" % (len(main) + len(subs))
            if o.get("parent_tool_use_id"):
                s = subs.setdefault(mid, {"parent": o["parent_tool_use_id"], "usage": None})
                if isinstance(msg.get("usage"), dict):
                    s["usage"] = msg["usage"]
                continue
            t = main.get(mid)
            if t is None:
                t = main[mid] = {"usage": None, "calls": {}}
                order.append(mid)
            if isinstance(msg.get("usage"), dict):
                t["usage"] = msg["usage"]
            for b in _blocks(msg):
                if b.get("type") == "tool_use":
                    t["calls"][b.get("id") or "c%d" % len(t["calls"])] = is_read_call(b.get("name"), b.get("input"))
        if sid and find_transcript(sid, config_dir):
            ids = (set(main) | set(subs)) or None
            f = attempt_fields(sid, config_dir, ids=ids)
            if f["rw_source"] != "none":
                return f
        if not main:
            return _empty()
        call_turn = {tid: m for m in order for tid in main[m]["calls"]}
        extra, side = dict.fromkeys(order, 0), 0
        for s in subs.values():
            if s["parent"] in call_turn:
                extra[call_turn[s["parent"]]] += _usage_total(s["usage"])
            else:
                side += _usage_total(s["usage"])
        turns = [{"read": bool(main[m]["calls"]) and all(main[m]["calls"].values()),
                  "tokens": _usage_total(main[m]["usage"]) + extra[m], "secs": None} for m in order]
        f = _sum(turns, timed=False)
        f["work_tokens"] += side
        return f
    except Exception:  # noqa: BLE001
        return _empty()


def main(argv):
    args = argv[1:]
    cfg = None
    if "--config-dir" in args:
        k = args.index("--config-dir")
        cfg = args[k + 1] if k + 1 < len(args) else None
        del args[k:k + 2]
    if len(args) >= 2 and args[0] == "command":
        ps = "--powershell" in args
        rest = [a for a in args[1:] if a != "--powershell"]
        print("read" if is_read_command(" ".join(rest), "powershell" if ps else "bash") else "work")
        return 0
    if len(args) == 2 and args[0] == "raw":
        try:
            with open(args[1], encoding="utf-8", errors="replace") as f:
                raw = f.read()
        except OSError:
            raw = ""
        print(json.dumps(from_raw(raw, cfg)))
        return 0
    if len(args) >= 2 and args[0] == "fields":
        window = None
        if "--since" in args and "--until" in args:
            window = (float(args[args.index("--since") + 1]), float(args[args.index("--until") + 1]))
        print(json.dumps(attempt_fields(args[1], cfg, window=window)))
        return 0
    print(__doc__.strip(), file=sys.stderr)
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv))
