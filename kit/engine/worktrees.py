"""Git worktrees of parallel steps and their handoff files (FEATURES § 5.3, § 5.4; S002).

Lifecycle: a parallel step runs in `loopster/.worktrees/<id>` on branch `loopster/<id>`, made from the main HEAD when the
step is dispatched, and removed (worktree and branch) after merge-back. Crash recovery at runner start prunes git's
worktree list, leaves every worktree whose handoff says DONE for merge-back, and removes the rest; a branch with
commits ahead of HEAD is kept as `loopster/stale/<id>-<epoch>`. The folder is ignored through `/loopster/.worktrees/`:
the installers add that line to `.gitignore`, and `create` adds it to git's `info/exclude` when nothing ignores it
yet, so the main tree never shows the folder and no tracked file changes.

Blocked steps (kit 4.2, FEATURES § 14.3): a `par`/`after:` step that is blocked (or whose block clock runs) keeps
its worktree and branch: `recover --keep <ids>` leaves them, and `create --reuse` dispatches the step into its kept
worktree again (the old handoff file is removed first, so it is never read twice).

Handoff: in parallel mode a worker never writes `loopster/TASKS.md` or `loopster/PROGRESS.md`. It writes
`<worktree>/loopster/.state/handoff/<id>.md` (status, marker, then `--- progress`, `--- notes`, `--- owner-queue`,
`--- probe` sections). `record` is how the runner applies one (the single-writer rule of § 0.2 holds: only the
runner calls it, under the loop lock): tick the step (DONE), append the PROGRESS entry, add `Note from <id>` lines
under the named steps, append owner-queue lines not already there. The runner commits the files it names.

    python3 -B loopster/engine/worktrees.py create  --repo . --step S041 [--base <sha>] [--reuse] [--json]
    python3 -B loopster/engine/worktrees.py remove  --repo . --step S041 [--keep-branch] [--json]
    python3 -B loopster/engine/worktrees.py list    --repo . [--json]
    python3 -B loopster/engine/worktrees.py prune   --repo . [--json]
    python3 -B loopster/engine/worktrees.py recover --repo . [--live S040,S041] [--keep S039] [--json]
    python3 -B loopster/engine/worktrees.py handoff --worktree loopster/.worktrees/S041 --step S041 [--json]
    python3 -B loopster/engine/worktrees.py record  --repo . --worktree loopster/.worktrees/S041 --step S041
                                               [--queue loopster/OWNER_QUEUE.md] [--json]
    python3 -B loopster/engine/worktrees.py rebase   --repo . --step S041 [--json]
    python3 -B loopster/engine/worktrees.py ff       --repo . --step S041 [--json]
    python3 -B loopster/engine/worktrees.py conflict --repo . --step S041 --files "a.txt b.txt" [--json]
    python3 -B loopster/engine/worktrees.py discard  --repo . --step S041 [--json]

Merge-back (§ 5.5, S004), run by the runner one step at a time while it holds the loop lock: `rebase` refuses a
branch that changed loopster/TASKS.md or loopster/PROGRESS.md, else rebases the worktree onto the main HEAD and aborts on a
conflict (exit 1 either way, `reason` loop-files | conflict, `files`); the runner verifies in the rebased worktree,
then `ff` fast-forwards the main tree. `conflict` re-queues the step: worktree removed, branch kept as
`loopster/conflict/<id>`, serial mark `loopster/.state/serial/<id>`, `Note from runner` under the step (the runner commits
the files it names). `discard` removes a worktree whose branch is not merged (kept as `loopster/stale/<id>-<epoch>`).

Exit codes as every engine module (common.py): 0 ok, 1 handoff missing or invalid / not rebased / not fast-forwarded, 2 usage error, 3 refused
(worktree or branch already there, step not open), 4 internal error (a git command failed)."""
import argparse
import os
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

ID_RE = re.compile(r"^S[0-9a-z]+\Z")
WORKTREES = os.path.join("loopster", ".worktrees")
IGNORE_LINE = "/loopster/.worktrees/"
BRANCH_PREFIX = "loopster/"
STATUSES = ("DONE", "INCOMPLETE", "CONTINUE", "WAITING", "FAILED", "ENV_FAULT", "STUCK")
MARKERS = ("STEP_DONE", "STEP_INCOMPLETE", "STEP_CONTINUE", "ALL_TASKS_COMPLETE", "LOOPSTER_ENV_FAULT", "LOOPSTER_STUCK",
           "LOOP_ENV_FAULT", "LOOP_STUCK")  # names: old (marker aliases until 5.0)
SECTIONS = ("progress", "notes", "owner-queue", "probe")
NOTE_LINE_RE = re.compile(r"^(S[0-9a-z]+):\s*(\S.*)$")


class WorktreeError(Exception):
    """Refused: the worktree or branch is already there, or the step cannot be recorded."""


class BadId(WorktreeError):
    """Not a step id (usage error)."""


class GitError(Exception):
    """A git command failed (internal error)."""


class HandoffError(Exception):
    """The handoff file is missing or invalid: an attempt without progress."""


# ---------------------------------------------------------------------------------------------- git

def _git(repo, *args, check=True):
    p = subprocess.run(["git", "-C", repo] + list(args), capture_output=True, text=True, encoding="utf-8",
                       errors="replace", stdin=subprocess.DEVNULL)
    if check and p.returncode != 0:
        raise GitError(f"git {' '.join(args[:2])}: {(p.stderr or p.stdout).strip()}")
    return p


def _check_id(sid):
    if not ID_RE.match(sid or ""):
        raise BadId(f"not a step id: {sid!r}")
    return sid


def path(repo, sid):
    return os.path.join(os.path.abspath(repo), WORKTREES, _check_id(sid))


def branch(sid):
    return BRANCH_PREFIX + _check_id(sid)


def handoff_path(worktree, sid):
    return os.path.join(worktree, "loopster", ".state", "handoff", _check_id(sid) + ".md")


def _branch_exists(repo, name):
    return _git(repo, "rev-parse", "--verify", "--quiet", "refs/heads/" + name, check=False).returncode == 0


def _same(a, b):
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def ensure_ignored(repo):
    """Make git ignore loopster/.worktrees/: nothing to do when .gitignore (installers) or info/exclude has it."""
    if _git(repo, "check-ignore", "-q", WORKTREES.replace(os.sep, "/") + "/", check=False).returncode == 0:
        return False
    common_dir = _git(repo, "rev-parse", "--git-common-dir").stdout.strip()
    if not os.path.isabs(common_dir):
        common_dir = os.path.join(os.path.abspath(repo), common_dir)
    excl = os.path.join(common_dir, "info", "exclude")
    os.makedirs(os.path.dirname(excl), exist_ok=True)
    old = ""
    if os.path.exists(excl):
        with open(excl, encoding="utf-8", errors="replace") as f:
            old = f.read()
    if IGNORE_LINE in old.splitlines():
        return False
    with open(excl, "a", encoding="utf-8", newline="\n") as f:
        f.write(("" if not old or old.endswith("\n") else "\n") + IGNORE_LINE + "\n")
    return True


def create(repo, sid, base=None, reuse=False):
    """`git worktree add -b loopster/<id> loopster/.worktrees/<id> <base or HEAD>`. REUSE (a blocked step returns, § 14.3):
    an existing worktree of the step on its branch is returned as it is ("reused": true), its old handoff removed."""
    wt, br = path(repo, sid), branch(sid)
    if reuse and os.path.isdir(wt):
        mine = [w for w in list_worktrees(repo) if w["step"] == sid and not w["prunable"]]
        if mine and mine[0]["branch"] == br:
            try:
                os.remove(handoff_path(wt, sid))
            except FileNotFoundError:
                pass
            return {"step": sid, "worktree": wt, "branch": br, "base": _git(wt, "rev-parse", "HEAD").stdout.strip(),
                    "reused": True}
    if os.path.exists(wt):
        raise WorktreeError(f"worktree already there: {wt}")
    if _branch_exists(repo, br):
        raise WorktreeError(f"branch already there: {br}")
    base = _git(repo, "rev-parse", "--verify", (base or "HEAD") + "^{commit}").stdout.strip()
    ensure_ignored(repo)
    os.makedirs(os.path.dirname(wt), exist_ok=True)
    _git(repo, "worktree", "add", "-q", "-b", br, wt, base)
    return {"step": sid, "worktree": wt, "branch": br, "base": base, "reused": False}


def list_worktrees(repo):
    """The registered worktrees under loopster/.worktrees/, by step id."""
    out = _git(repo, "worktree", "list", "--porcelain").stdout
    root = os.path.join(os.path.abspath(repo), WORKTREES)
    got = []
    for block in out.replace("\r\n", "\n").split("\n\n"):
        fields = dict(line.partition(" ")[::2] for line in block.split("\n") if line)
        p = fields.get("worktree")
        if not p:
            continue
        sid = os.path.basename(p.rstrip("/\\"))
        if ID_RE.match(sid) and _same(os.path.dirname(p.rstrip("/\\")), root):
            ref = fields.get("branch", "")
            got.append({"step": sid, "worktree": path(repo, sid), "head": fields.get("HEAD"),
                        "branch": ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else None,
                        "prunable": "prunable" in fields})
    return sorted(got, key=lambda w: w["step"])


def prune(repo):
    _git(repo, "worktree", "prune")


def ahead(repo, sid, base="HEAD"):
    """Commits on loopster/<id> that BASE lacks (0 when the branch is gone)."""
    br = branch(sid)
    if not _branch_exists(repo, br):
        return 0
    return int(_git(repo, "rev-list", "--count", f"{base}..refs/heads/{br}").stdout.strip() or 0)


def remove(repo, sid, keep_branch=False):
    """Remove the worktree (even with changes in it) and, unless KEEP_BRANCH, the branch loopster/<id>."""
    wt, br = path(repo, sid), branch(sid)
    registered = any(w["step"] == sid for w in list_worktrees(repo))
    if registered:
        if _git(repo, "worktree", "remove", "--force", "--force", wt, check=False).returncode != 0:
            shutil.rmtree(wt, ignore_errors=True)
    elif os.path.exists(wt):
        shutil.rmtree(wt, ignore_errors=True)
    prune(repo)
    deleted = False
    if not keep_branch and _branch_exists(repo, br):
        _git(repo, "branch", "-D", br)
        deleted = True
    return {"step": sid, "worktree": wt, "removed": registered or not os.path.exists(wt), "branch_deleted": deleted}


def _loop_branches(repo):
    out = _git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads/" + BRANCH_PREFIX).stdout.split()
    return [b[len(BRANCH_PREFIX):] for b in out if ID_RE.match(b[len(BRANCH_PREFIX):])]


def recover(repo, live=(), now=None, keep=()):
    """Crash recovery at runner start (§ 5.3). Every loopster/.worktrees/<id> or loopster/<id> branch with no live worker:
    DONE handoff -> left for merge-back (action merge); otherwise removed, its branch kept as
    loopster/stale/<id>-<epoch> when it holds commits ahead of HEAD (action stale), else deleted (action removed).
    KEEP (§ 14.3): ids of blocked steps (or steps whose block clock runs); their worktree and branch stay (kept)."""
    prune(repo)
    root = os.path.join(os.path.abspath(repo), WORKTREES)
    ids = {w["step"] for w in list_worktrees(repo)} | set(_loop_branches(repo))
    if os.path.isdir(root):
        ids |= {d for d in os.listdir(root) if ID_RE.match(d) and os.path.isdir(os.path.join(root, d))}
    got = []
    for sid in sorted(ids - set(live or ())):
        wt = path(repo, sid)
        if sid in set(keep or ()):
            got.append({"step": sid, "action": "kept", "branch": branch(sid) if _branch_exists(repo, branch(sid))
                        else None, "worktree": wt})
            continue
        if os.path.isdir(wt):
            try:
                if read_handoff(wt, sid)["status"] == "DONE":
                    got.append({"step": sid, "action": "merge", "branch": branch(sid), "worktree": wt})
                    continue
            except HandoffError:
                pass
        got.append(discard(repo, sid, now))
    return got


def discard(repo, sid, now=None):
    """Remove the worktree; its branch is kept as loopster/stale/<id>-<epoch> when it holds commits ahead of HEAD
    (action stale), else deleted (action removed). Also for a DONE branch that is not merged (verify failed)."""
    n = ahead(repo, sid)
    remove(repo, sid, keep_branch=True)
    kept = None
    if _branch_exists(repo, branch(sid)):
        if n > 0:
            kept = f"{BRANCH_PREFIX}stale/{sid}-{int(now if now is not None else time.time())}"
            _git(repo, "branch", "-m", branch(sid), kept)
        else:
            _git(repo, "branch", "-D", branch(sid))
    return {"step": sid, "action": "stale" if kept else "removed", "branch": kept, "worktree": path(repo, sid)}


# ---------------------------------------------------------------------------------------------- merge-back

LOOPSTER_FILES = ("loopster/TASKS.md", "loopster/PROGRESS.md")


def rebase(repo, sid):
    """§ 5.5 steps 1-2, in the worktree: refuse a branch that changed loopster/TASKS.md or loopster/PROGRESS.md (reason
    loop-files), else rebase it onto the main HEAD; a conflict aborts the rebase (reason conflict, the unmerged
    files). Returns {step, ok, files, reason}. The caller (the runner) holds the loop lock: one merge at a time."""
    wt, ref = path(repo, sid), "refs/heads/" + branch(sid)
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    base = _git(repo, "merge-base", head, ref).stdout.strip()
    touched = [f for f in _git(repo, "diff", "--name-only", base, ref, "--", *LOOPSTER_FILES).stdout.split("\n") if f]
    if touched:
        return {"step": sid, "ok": False, "files": touched, "reason": "loop-files"}
    r = _git(wt, "rebase", "-q", head, check=False)
    if r.returncode != 0:
        files = [f for f in _git(wt, "diff", "--name-only", "--diff-filter=U", check=False).stdout.split("\n") if f]
        _git(wt, "rebase", "--abort", check=False)
        if not files:
            files = ["(rebase refused: " + ((r.stderr or r.stdout).strip().splitlines() or ["?"])[-1][:120] + ")"]
        return {"step": sid, "ok": False, "files": files, "reason": "conflict"}
    return {"step": sid, "ok": True, "files": [], "reason": ""}


def fast_forward(repo, sid):
    """§ 5.5 step 5: `git merge --ff-only loopster/<id>` in the main tree. Returns {step, ok, sha, reason}."""
    r = _git(repo, "merge", "-q", "--ff-only", branch(sid), check=False)
    reason = "" if r.returncode == 0 else ((r.stderr or r.stdout).strip().splitlines() or ["refused"])[-1][:200]
    return {"step": sid, "ok": r.returncode == 0, "sha": _git(repo, "rev-parse", "HEAD").stdout.strip(),
            "reason": reason}


def add_note(tasks, sid, line):
    """TASKS text with LINE added at the end of step SID's block (unchanged when the block already holds it)."""
    tasks = tasks.replace("\r\n", "\n")
    me = common.find_step(common.parse_tasks(tasks), sid)
    if me is None:
        raise HandoffError(f"step {sid} is not in TASKS.md")
    if line in me.block:
        return tasks
    lines = tasks.split("\n")
    end = me.line_no - 1 + len(me.block)
    lines[end:end] = [line]
    return "\n".join(lines)


def conflict(repo, sid, files):
    """§ 5.5 step 4 after an aborted rebase: remove the worktree, keep the branch as loopster/conflict/<id> (replacing an
    older one), mark the step serial (loopster/.state/serial/<id>, a barrier from now on) and add the runner's note
    under it in loopster/TASKS.md. Returns {step, branch, serial, note, files (changed, for the runner's commit)}."""
    repo = os.path.abspath(repo)
    remove(repo, sid, keep_branch=True)
    kept = None
    if _branch_exists(repo, branch(sid)):
        kept = f"{BRANCH_PREFIX}conflict/{sid}"
        _git(repo, "branch", "-M", branch(sid), kept)
    serial = os.path.join(repo, "loopster", ".state", "serial", sid)
    os.makedirs(os.path.dirname(serial), exist_ok=True)
    open(serial, "a", encoding="utf-8").close()
    where = f" (earlier work on branch {kept})" if kept else ""
    note = (f"  - Note from runner: merge conflict with {' '.join(files) or 'unknown files'}; re-run alone on the "
            f"main tree{where}")
    tp = os.path.join(repo, "loopster", "TASKS.md")
    old = _read(tp)
    new = add_note(old, sid, note)
    changed = []
    if new != old.replace("\r\n", "\n"):
        _write(tp, new)
        changed.append("loopster/TASKS.md")
    return {"step": sid, "branch": kept, "serial": serial, "note": note.strip(), "files": changed}


# ---------------------------------------------------------------------------------------------- handoff

def parse_handoff(text, sid):
    """The handoff TEXT of step SID as {step, status, marker, progress, notes [(id, text)], owner_queue, probe}.
    Raises HandoffError when it is invalid (§ 5.4)."""
    _check_id(sid)
    head, sections, cur = [], {}, None
    for line in common._lines(text):
        m = re.match(r"^--- (\S+)\s*$", line)
        if m:
            cur = m.group(1)
            if cur not in SECTIONS:
                raise HandoffError(f"unknown section: --- {cur}")
            if cur in sections:
                raise HandoffError(f"section twice: --- {cur}")
            sections[cur] = []
        elif cur is None:
            head.append(line)
        else:
            sections[cur].append(line.rstrip())
    fields = {}
    for line in head:
        line = re.sub(r"\s+#.*$", "", line).strip()
        if line:
            k, sep, v = line.partition(":")
            if not sep:
                raise HandoffError(f"not a 'key: value' line: {line!r}")
            fields[k.strip()] = v.strip()
    status = fields.get("status")
    if status not in STATUSES:
        raise HandoffError(f"unknown status: {status!r}")
    marker = fields.get("marker", "")
    if marker:
        words = marker.split()
        if words[0] not in MARKERS or any(ID_RE.match(w) and w != sid for w in words[1:]):
            raise HandoffError(f"marker does not fit step {sid}: {marker!r}")
    progress = "\n".join(sections.get("progress", [])).strip("\n")
    if not progress:
        raise HandoffError("no --- progress section")
    first = progress.split("\n", 1)[0]
    if not re.match(r"^### " + re.escape(sid) + " — " + re.escape(status) + r" — \S", first):
        raise HandoffError(f"PROGRESS heading must start '### {sid} — {status} — ': {first!r}")
    notes = []
    for line in sections.get("notes", []):
        if line.strip():
            m = NOTE_LINE_RE.match(line.strip())
            if not m:
                raise HandoffError(f"note line must be '<step id>: <text>': {line!r}")
            notes.append((m.group(1), m.group(2).strip()))
    queue = [x for x in sections.get("owner-queue", []) if x.strip()]
    probe = "\n".join(sections.get("probe", [])).strip() or None
    return {"step": sid, "status": status, "marker": marker or None, "progress": progress, "notes": notes,
            "owner_queue": queue, "probe": probe}


def read_handoff(worktree, sid):
    p = handoff_path(worktree, sid)
    try:
        with open(p, encoding="utf-8") as f:
            return parse_handoff(f.read(), sid)
    except OSError as e:
        raise HandoffError(f"cannot read {p}: {e.strerror or e}")
    except UnicodeDecodeError:
        raise HandoffError(f"not UTF-8: {p}")


def apply_handoff(tasks, progress, queue, h):
    """New (TASKS, PROGRESS, owner queue) texts with handoff H applied. Raises HandoffError when a DONE step is not
    open or a note names a step that is not in TASKS."""
    sid = h["step"]
    tasks = tasks.replace("\r\n", "\n")
    steps = common.parse_tasks(tasks)
    me = common.find_step(steps, sid)
    if me is None:
        raise HandoffError(f"step {sid} is not in TASKS.md")
    lines = tasks.split("\n")
    if h["status"] == "DONE":
        if me.mark != " ":
            raise HandoffError(f"step {sid} is not open")
        lines[me.line_no - 1] = lines[me.line_no - 1].replace("- [ ]", "- [x]", 1)
    by_target = {}
    for target, text in h["notes"]:
        if common.find_step(steps, target) is None:
            raise HandoffError(f"note for a step that is not in TASKS.md: {target}")
        by_target.setdefault(target, []).append(f"  - Note from {sid}: {text}")
    for s in sorted((s for s in steps if s.id in by_target), key=lambda s: -s.line_no):
        end = s.line_no - 1 + len(s.block)
        lines[end:end] = by_target[s.id]
    tasks = "\n".join(lines)
    progress = progress.replace("\r\n", "\n")
    progress = (progress.rstrip("\n") + "\n\n" if progress.strip() else "") + h["progress"].rstrip("\n") + "\n"
    queue = queue.replace("\r\n", "\n")
    have = {x.strip() for x in queue.split("\n")}
    for line in h["owner_queue"]:
        if line.strip() not in have:
            queue = (queue if not queue or queue.endswith("\n") else queue + "\n") + line + "\n"
            have.add(line.strip())
    return tasks, progress, queue


def _read(p):
    if not os.path.exists(p):
        return ""
    with open(p, encoding="utf-8") as f:
        return f.read()


def _write(p, text):
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, p)


def record(repo, worktree, sid, queue_file=None):
    """Apply the worktree's handoff to the main tree's loop files; returns {step, status, files (changed)}."""
    h = read_handoff(worktree, sid)
    repo = os.path.abspath(repo)
    rel = {"tasks": os.path.join("loopster", "TASKS.md"), "progress": os.path.join("loopster", "PROGRESS.md"),
           "queue": queue_file or os.path.join("loopster", "OWNER_QUEUE.md")}
    full = {k: (v if os.path.isabs(v) else os.path.join(repo, v)) for k, v in rel.items()}
    old = {k: _read(p) for k, p in full.items()}
    new = dict(zip(("tasks", "progress", "queue"), apply_handoff(old["tasks"], old["progress"], old["queue"], h)))
    changed = []
    for k in ("tasks", "progress", "queue"):
        if new[k] != old[k]:
            _write(full[k], new[k])
            changed.append(os.path.relpath(full[k], repo).replace(os.sep, "/"))
    return {"step": sid, "status": h["status"], "marker": h["marker"], "probe": h["probe"], "files": changed}


# ---------------------------------------------------------------------------------------------- CLI

class _Usage(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise _Usage(message)


def _ids(value, opt="--live"):
    ids = [x.strip() for x in (value or "").split(",") if x.strip()]
    bad = [x for x in ids if not ID_RE.match(x)]
    if bad:
        raise _Usage(opt + ": not a step id: " + ", ".join(bad))
    return ids


def _run(a):
    if getattr(a, "step", None) is not None and not ID_RE.match(a.step):
        raise _Usage(f"--step: not a step id: {a.step!r}")
    if a.cmd == "create":
        obj = create(a.repo, a.step, a.base, reuse=a.reuse)
        return common.OK, obj, obj["worktree"]
    if a.cmd == "remove":
        obj = remove(a.repo, a.step, keep_branch=a.keep_branch)
        return common.OK, obj, "removed " + obj["worktree"]
    if a.cmd == "list":
        obj = {"worktrees": list_worktrees(a.repo)}
        return common.OK, obj, "\n".join(f"{w['step']} {w['worktree']}" for w in obj["worktrees"])
    if a.cmd == "prune":
        prune(a.repo)
        return common.OK, {"ok": True}, "pruned"
    if a.cmd == "recover":
        obj = {"recovered": recover(a.repo, live=_ids(a.live), now=a.now, keep=_ids(a.keep, "--keep"))}
        return common.OK, obj, "\n".join(f"{r['step']} {r['action']} {r['branch'] or ''}" for r in obj["recovered"])
    if a.cmd == "handoff":
        try:
            h = read_handoff(a.worktree, a.step)
        except HandoffError as e:
            return common.FAILED, {"ok": False, "step": a.step, "error": str(e)}, f"invalid: {e}"
        obj = dict(h, ok=True, notes=[list(n) for n in h["notes"]])
        return common.OK, obj, f"{a.step} {h['status']}"
    if a.cmd == "record":
        try:
            obj = dict(record(a.repo, a.worktree, a.step, a.queue), ok=True)
        except HandoffError as e:
            return common.FAILED, {"ok": False, "step": a.step, "error": str(e)}, f"invalid: {e}"
        return common.OK, obj, f"{a.step} {obj['status']}: " + " ".join(obj["files"])
    if a.cmd == "discard":
        obj = discard(a.repo, a.step, now=a.now)
        return common.OK, obj, f"{a.step} {obj['action']} {obj['branch'] or ''}"
    if a.cmd == "rebase":
        obj = rebase(a.repo, a.step)
        return (common.OK if obj["ok"] else common.FAILED), obj, f"{a.step} {obj['reason'] or 'rebased'} " + \
            " ".join(obj["files"])
    if a.cmd == "ff":
        obj = fast_forward(a.repo, a.step)
        return (common.OK if obj["ok"] else common.FAILED), obj, f"{a.step} {obj['sha'][:12]} {obj['reason']}"
    if a.cmd == "conflict":
        try:
            obj = conflict(a.repo, a.step, a.files.split())
        except HandoffError as e:
            raise WorktreeError(str(e))
        return common.OK, obj, f"{a.step} {obj['branch'] or ''}: " + " ".join(obj["files"])
    raise _Usage("subcommand: create | remove | list | prune | recover | handoff | record | discard | rebase | ff | "
                 "conflict")


def main(argv=None):
    p = _Parser(prog="worktrees.py", description="Worktrees and handoffs of parallel steps (FEATURES § 5.3–5.4).")
    sub = p.add_subparsers(dest="cmd")
    for name in ("create", "remove", "list", "prune", "recover", "handoff", "record", "discard", "rebase", "ff",
                 "conflict"):
        s = sub.add_parser(name)
        if name != "handoff":
            s.add_argument("--repo", default=".")
        if name in ("create", "remove", "handoff", "record", "discard", "rebase", "ff", "conflict"):
            s.add_argument("--step", required=True)
        if name in ("handoff", "record"):
            s.add_argument("--worktree", required=True)
        s.add_argument("--json", action="store_true")
    sub.choices["create"].add_argument("--base", default=None)
    sub.choices["create"].add_argument("--reuse", action="store_true", help="a kept worktree of the step is used as it is")
    sub.choices["remove"].add_argument("--keep-branch", action="store_true")
    sub.choices["recover"].add_argument("--live", default="", help="comma-separated ids of steps still running")
    sub.choices["recover"].add_argument("--keep", default="", help="comma-separated ids whose worktree stays (blocked)")
    sub.choices["recover"].add_argument("--now", type=int, default=None, help=argparse.SUPPRESS)
    sub.choices["discard"].add_argument("--now", type=int, default=None, help=argparse.SUPPRESS)
    sub.choices["conflict"].add_argument("--files", default="", help="the conflicting files, space-separated")
    sub.choices["record"].add_argument("--queue", default=None, help="owner-queue file (default loopster/OWNER_QUEUE.md)")
    try:
        a = p.parse_args(argv)
        code, obj, text = _run(a)
        common.emit(obj, a.json, text)
        return code
    except (_Usage, BadId) as e:
        sys.stderr.write(f"worktrees.py: {e}\n")
        return common.USAGE
    except WorktreeError as e:
        sys.stderr.write(f"worktrees.py: refused: {e}\n")
        return common.REFUSED
    except Exception as e:   # noqa: BLE001 — § 0.2: a crash is exit 4, never a traceback the runner must parse
        sys.stderr.write(f"worktrees.py: internal error: {e}\n")
        return common.INTERNAL


if __name__ == "__main__":
    sys.exit(main())
