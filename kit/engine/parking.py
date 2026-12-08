"""Parking: a blocked step's own files on branch loopster/parked/<id> (FEATURES § 14.3; S008).

When the runner sets a step aside (blocked), `park` commits exactly the step's attempt files to branch
loopster/parked/<id> without moving HEAD, checks the commit, and only then puts those paths back to HEAD, so the next
step starts on a clean tree. `unpark` brings them back at the start of the step's next attempt (after the runner takes
the step's new baseline, before it writes the resume note). No worker is alive while either runs; both runners call
this module, which holds all the logic.

Which files: the resume note's attempt files (dirty now and not in the step's baseline, loopster/.state/baseline.dirty),
minus every path under loopster/, the owner-queue file, the baseline's paths (foreign or owner files, also when their
content changed during the step) and submodules or nested repositories (left in place, listed under `skipped`). A
staged rename is parked as a deletion plus a new file. Ignored files are never touched.

    parking.py park   --step <id> [--kind <k>] [--reason <text>] [--baseline loopster/.state/baseline.dirty]
                      [--owner-queue loopster/OWNER_QUEUE.md]
                      prints "parked <n> loopster/parked/<id> <sha> <base>" | "nothing" | "failed: <reason>" (exit 1;
                      nothing was removed: fail closed)
    parking.py unpark --step <id> [--tasks loopster/TASKS.md] [--program <slug>] [--date YYYY-MM-DD]
                      prints "restored <n>" | "none" (no branch) | "already" (restored by an earlier attempt) |
                      "kept" (a conflict kept it for the owner) | "conflict: <files>" (exit 1; nothing written, the
                      branch kept; with --tasks the runner's note goes under the step, JSON `note` and `owner_queue`)
    parking.py drop   --step <id>     after the step's `step done:`: "removed" (a restored branch), "kept" (never
                                      restored: the owner's to compare) or "none"
    parking.py list                   "<branch> <sha> <base> <files> <restored|conflict|parked>" per parked branch
  every command: [--repo .] [--state-dir loopster/.state] [--json] [--now <epoch>]; relative paths are taken from --repo.

The branch's state is kept in loopster/.state/parked/<id> ("restored <sha>" or "conflict <sha>"). Without it a branch
counts as never restored: it is restored when its step starts, and a new park renames it to loopster/parked/<id>-<epoch>
instead of replacing it, so parked work survives a lost state directory. Exit codes as every engine module
(common.py): 0 ok, 1 park failed or unpark conflict, 2 usage error, 4 internal error."""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

ID_RE = re.compile(r"^S[0-9a-z]+\Z")
PREFIX = "loopster/parked/"
OLD_PREFIX = "loop/parked/"  # names: old — branches parked before Loopster 4.9 are read until 5.0
REASON_MAX = 200
CHUNK = 200                                 # paths per git command line (Windows command-line limit)
TEXT_MODES = ("100644", "100755")
SUBJECT_ID_RE = re.compile(r"\[(S[0-9a-z]+)\]\s*$")


class ParkError(Exception):
    """Parking or restoring cannot go on; nothing was removed or written."""


def _check_id(step):
    if not isinstance(step, str) or not ID_RE.match(step):
        raise ValueError(f"not a step id: {step!r}")


def _now(now):
    return int(time.time()) if now is None else int(now)


def one_line(text, limit=REASON_MAX):
    return " ".join(str(text or "").split())[:limit]


def _dec(b):
    return b.decode("utf-8", "surrogateescape")


# ---------------------------------------------------------------------------------------------- git

def _git(repo, *args, env=None, data=None, check=True):
    """Run git in REPO with literal pathspecs; stdout as bytes. ParkError when it fails and CHECK."""
    e = dict(os.environ)
    e.pop("GIT_INDEX_FILE", None)
    e["GIT_LITERAL_PATHSPECS"] = "1"
    if env:
        e.update(env)
    p = subprocess.run(["git", "-C", repo] + list(args), input=data, capture_output=True, env=e,
                       stdin=None if data is not None else subprocess.DEVNULL)
    if check and p.returncode != 0:
        err = _dec(p.stderr).strip().splitlines()
        raise ParkError(f"git {args[0]}: {err[-1] if err else 'exit ' + str(p.returncode)}")
    return p


def _out(repo, *args, **kw):
    return _dec(_git(repo, *args, **kw).stdout)


def _chunks(paths):
    for i in range(0, len(paths), CHUNK):
        yield paths[i:i + CHUNK]


def rev(repo, name):
    """The object id NAME resolves to, or None."""
    p = _git(repo, "rev-parse", "--verify", "--quiet", name + "^{commit}", check=False)
    return _dec(p.stdout).strip() or None if p.returncode == 0 else None


def tree_entries(repo, commit, paths):
    """{path: (mode, type, oid)} of PATHS in COMMIT (paths it lacks are missing)."""
    res = {}
    for part in _chunks(sorted(set(paths))):
        for rec in _git(repo, "ls-tree", "-r", "-z", commit, "--", *part).stdout.split(b"\0"):
            if not rec:
                continue
            meta, path = rec.split(b"\t", 1)
            mode, typ, oid = _dec(meta).split()
            res[_dec(path)] = (mode, typ, oid)
    return res


def index_modes(repo, paths):
    """{path: mode} of PATHS in the repository's index."""
    res = {}
    for part in _chunks(sorted(set(paths))):
        for rec in _git(repo, "ls-files", "-s", "-z", "--", *part).stdout.split(b"\0"):
            if rec:
                meta, path = rec.split(b"\t", 1)
                res[_dec(path)] = _dec(meta).split()[0]
    return res


def status_entries(repo, paths=()):
    """`git status` as [(XY, path, original path of a rename or None)], every untracked file listed. Paths that hold
    a newline are skipped, as the runner's dirty_list does."""
    args = ["status", "--porcelain=v1", "-z", "--untracked-files=all"]
    if paths:
        args += ["--"] + list(paths)
    fields, res, i = _git(repo, *args).stdout.split(b"\0"), [], 0
    while i < len(fields):
        f = fields[i]
        i += 1
        if len(f) < 4:
            continue
        xy, path, orig = _dec(f[:2]), _dec(f[3:]), None
        if "R" in xy or "C" in xy:
            orig = _dec(fields[i]) if i < len(fields) else None
            i += 1
        if "\n" in path or (orig and "\n" in orig):
            continue
        res.append((xy, path, orig if "R" in xy else None))
    return res


def _abs(repo, rel):
    return os.path.join(repo, *rel.split("/"))


def _hash_worktree(repo, paths):
    """{path: blob id} of the files as `git add` would store them (filters applied; a symlink's target)."""
    res, plain = {}, []
    for p in paths:
        full = _abs(repo, p)
        if os.path.islink(full):
            target = os.fsencode(os.readlink(full))
            res[p] = _out(repo, "hash-object", "-t", "blob", "--no-filters", "--stdin", data=target).strip()
        else:
            plain.append(p)
    for part in _chunks(plain):
        out = _out(repo, "hash-object", "--stdin-paths", data="\n".join(part).encode("utf-8", "surrogateescape"))
        for p, oid in zip(part, out.split()):
            res[p] = oid
    return res


def _identity_env(repo):
    """Author and committer for commit-tree when the repository has none configured."""
    if _git(repo, "var", "GIT_COMMITTER_IDENT", check=False).returncode == 0:
        return {}
    return {"GIT_AUTHOR_NAME": "Loop runner", "GIT_AUTHOR_EMAIL": "loop-runner@localhost",
            "GIT_COMMITTER_NAME": "Loop runner", "GIT_COMMITTER_EMAIL": "loop-runner@localhost"}


# ---------------------------------------------------------------------------------------------- state

def _state_file(state_dir, step):
    return os.path.join(state_dir, "parked", step)


def read_state(state_dir, step):
    """("restored" | "conflict", sha) recorded for STEP's branch, or (None, None)."""
    try:
        with open(_state_file(state_dir, step), encoding="utf-8") as f:
            word, sha = f.read().split()[:2]
        return (word, sha) if word in ("restored", "conflict") else (None, None)
    except (OSError, ValueError):
        return None, None


def _write_state(state_dir, step, word, sha):
    path = _state_file(state_dir, step)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8", newline="\n") as f:
        f.write(f"{word} {sha}\n")
    os.replace(path + ".tmp", path)


def _clear_state(state_dir, step):
    try:
        os.remove(_state_file(state_dir, step))
    except OSError:
        pass


# ---------------------------------------------------------------------------------------------- park

def read_baseline(path):
    """(program, step, set of paths) of the runner's baseline file; ParkError when it cannot be read."""
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            lines = f.read().split("\n")
    except OSError as e:
        raise ParkError(f"no baseline for the step ({e.strerror or e})")
    m = re.match(r"^# program=(\S*) step=(\S+)", lines[0] if lines else "")
    if not m:
        raise ParkError("the baseline file has no '# program=… step=…' line")
    paths = set()
    for line in lines[1:]:
        if line and not line.startswith("#") and " " in line:
            rest = line.split(" ", 1)[1]
            if len(rest) > 3:
                paths.add(rest[3:])
    return m.group(1), m.group(2), paths


def _loop_path(path, owner_queue):
    return path == "loopster" or path.startswith("loopster/") or (owner_queue and path == owner_queue)


def _rel(repo, path):
    """PATH (absolute, or relative to REPO) as a repository path with forward slashes."""
    if not path:
        return ""
    full = path if os.path.isabs(path) else _abs(repo, path)
    return os.path.relpath(full, repo).replace(os.sep, "/")


def attempt_paths(repo, baseline_paths, owner_queue=""):
    """(paths to park, skipped [{path, why}]): the step's attempt files as § 14.3 lists them."""
    files, skipped, seen = [], [], set()

    def add(p):
        if p not in seen:
            seen.add(p)
            files.append(p)

    for xy, path, orig in status_entries(repo):
        if _loop_path(path, owner_queue) or path in baseline_paths:
            continue
        if path.endswith("/"):
            skipped.append({"path": path, "why": "nested repository"})
            continue
        add(path)
        if orig and not _loop_path(orig, owner_queue) and orig not in baseline_paths:
            add(orig)                                          # a staged rename: the old path is a deletion
    return files, skipped


def _remove_empty_dirs(repo, paths):
    """Remove the directories of PATHS that are empty now, deepest first, never the repository root."""
    dirs = set()
    for p in paths:
        parts = p.split("/")[:-1]
        for n in range(len(parts), 0, -1):
            dirs.add("/".join(parts[:n]))
    for d in sorted(dirs, key=lambda x: -x.count("/")):
        try:
            os.rmdir(_abs(repo, d))
        except OSError:
            pass


def park(repo, step, kind="worker", reason="", baseline=None, owner_queue="", state_dir=None, now=None):
    """§ 14.3 parking of STEP. Returns {ok, status parked|nothing|failed, step, ref, sha, base, files, deleted,
    skipped, renamed, reason}. Fails closed: when anything goes wrong before the commit is verified, nothing is
    removed from the tree."""
    _check_id(step)
    repo = os.path.abspath(repo)
    state_dir = _abs_dir(repo, state_dir)
    baseline = _abs_dir(repo, baseline or "loopster/.state/baseline.dirty")
    owner_queue = _rel(repo, owner_queue)
    res = {"ok": False, "status": "failed", "step": step, "ref": PREFIX + step, "sha": "", "base": "", "files": [],
           "deleted": [], "skipped": [], "renamed": None, "reason": ""}
    try:
        head = rev(repo, "HEAD")
        if not head:
            raise ParkError("the repository has no HEAD commit")
        res["base"] = head
        _, bstep, bpaths = read_baseline(baseline)
        # a diagnose step <id>dx works on <id>'s baseline (the runner's baseline_ensure) and parks under its own id
        if bstep != step and not (step.endswith("dx") and bstep == step[:-2]):
            raise ParkError(f"the baseline belongs to step {bstep}, not {step}")
        files, skipped = attempt_paths(repo, bpaths, owner_queue)
        if files:
            in_head = tree_entries(repo, head, files)
            in_index = index_modes(repo, files)
            keep = []
            for p in files:
                if in_head.get(p, ("",))[0] == "160000" or in_index.get(p) == "160000":
                    skipped.append({"path": p, "why": "submodule"})
                elif not os.path.lexists(_abs(repo, p)) and p not in in_head:
                    skipped.append({"path": p, "why": "staged, then deleted: nothing on disk to park"})
                else:
                    keep.append(p)
            files = sorted(keep)
        res["skipped"] = skipped
        if not files:
            res.update(ok=True, status="nothing")
            return res
        deleted = [p for p in files if not os.path.lexists(_abs(repo, p))]
        tmp = tempfile.mkdtemp(prefix="loop-park.")
        try:
            env = {"GIT_INDEX_FILE": os.path.join(tmp, "index")}
            _git(repo, "read-tree", head, env=env)
            for part in _chunks(files):
                _git(repo, "add", "--all", "--", *part, env=env)
            tree = _out(repo, "write-tree", env=env).strip()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        msg = (f"chore(loopster): park {step}\n\nBlocked: {one_line(kind, 40)}: {one_line(reason)}\nBase: {head}\n"
               f"Files: {', '.join(files)}\n")
        sha = _out(repo, "commit-tree", tree, "-p", head, "-F", "-", data=msg.encode("utf-8", "surrogateescape"),
                   env=_identity_env(repo)).strip()
        # verify: every parked file's blob equals the file in the tree; every parked deletion is absent
        committed = tree_entries(repo, sha, files)
        present = [p for p in files if p not in deleted]
        hashes = _hash_worktree(repo, present)
        for p in present:
            if committed.get(p, ("", "", ""))[2] != hashes.get(p):
                raise ParkError(f"the parked commit does not hold {p} as it is in the tree")
        for p in deleted:
            if p in committed:
                raise ParkError(f"the parked commit still holds the deleted {p}")
        # an existing branch: replaced when it was restored earlier, else kept under a new name
        old = rev(repo, "refs/heads/" + PREFIX + step)
        if old:
            word, wsha = read_state(state_dir, step)
            if not (word == "restored" and wsha == old):
                new = f"{PREFIX}{step}-{_now(now)}"
                n = 1
                while rev(repo, "refs/heads/" + new):
                    n += 1
                    new = f"{PREFIX}{step}-{_now(now)}-{n}"
                _git(repo, "branch", "-m", PREFIX + step, new)
                res["renamed"] = new
        _git(repo, "update-ref", "-m", f"park {step}", "refs/heads/" + PREFIX + step, sha)
        _clear_state(state_dir, step)
        res.update(sha=sha, files=files, deleted=deleted)
    except ParkError as e:
        res["reason"] = str(e)
        return res
    # clean: exactly the parked paths back to HEAD (the work is safe on the branch from here on)
    try:
        tracked = [p for p in files if p in in_head]
        new = [p for p in files if p not in in_head]
        for part in _chunks(tracked):
            _git(repo, "checkout", head, "--", *part)
        staged_new = [p for p in new if p in in_index]
        for part in _chunks(staged_new):
            _git(repo, "rm", "--cached", "-q", "--ignore-unmatch", "--", *part)
        for p in new:
            full = _abs(repo, p)
            if os.path.lexists(full):
                os.remove(full)
        _remove_empty_dirs(repo, new + deleted)
    except (ParkError, OSError) as e:
        res["reason"] = f"parked on {PREFIX}{step}, but cleaning the tree failed: {e}"
        return res
    res.update(ok=True, status="parked")
    return res


def _abs_dir(repo, path):
    path = path or "loopster/.state"
    return path if os.path.isabs(path) else _abs(repo, path.replace("\\", "/"))


# ---------------------------------------------------------------------------------------------- unpark

def _blob(repo, commit, path, entry):
    """The content of PATH in COMMIT as it goes on disk (smudge and eol filters; a symlink's target)."""
    if entry[0] == "120000":
        return _git(repo, "cat-file", "blob", entry[2]).stdout
    return _git(repo, "cat-file", "--filters", f"{commit}:{path}").stdout


def _merge3(repo, path, commits, entries):
    """Clean three-way merge of PATH (HEAD, base, parked), text only; the merged bytes or None."""
    if any(e is None or e[0] not in TEXT_MODES for e in entries):
        return None
    datas = [_blob(repo, c, path, e) for c, e in zip(commits, entries)]
    if any(b"\0" in d[:8000] for d in datas):
        return None
    tmp = tempfile.mkdtemp(prefix="loop-unpark.")
    try:
        names = []
        for name, d in zip(("ours", "base", "theirs"), datas):
            names.append(os.path.join(tmp, name))
            with open(names[-1], "wb") as f:
                f.write(d)
        p = _git(repo, "merge-file", "-p", *names, check=False)
        return p.stdout if p.returncode == 0 else None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _changed_by(repo, base, head, paths):
    """Step ids (from `[<id>]` at the end of commit subjects) of the commits since BASE that changed PATHS."""
    ids = []
    for s in _out(repo, "log", "--format=%s", f"{base}..{head}", "--", *paths).splitlines():
        m = SUBJECT_ID_RE.search(s)
        if m and m.group(1) not in ids:
            ids.append(m.group(1))
    return ids


def _write_file(repo, path, data, mode):
    full = _abs(repo, path)
    if os.path.lexists(full):
        os.remove(full)                                         # never write through a symlink
    os.makedirs(os.path.dirname(full) or repo, exist_ok=True)
    if mode == "120000":
        try:
            os.symlink(os.fsdecode(data), full)
            return
        except (OSError, NotImplementedError):
            pass                                                # as git with core.symlinks=false
    with open(full, "wb") as f:
        f.write(data)
    if mode == "100755" and not common.is_windows():
        st = os.stat(full).st_mode
        os.chmod(full, st | ((st & 0o444) >> 2))


def parked_ref(repo, step):
    """The branch that holds STEP's parked work: loopster/parked/<id>, else an OLD_PREFIX branch that a
    migration has not renamed yet; loopster/parked/<id> when neither exists."""
    if not rev(repo, "refs/heads/" + PREFIX + step) and rev(repo, "refs/heads/" + OLD_PREFIX + step):
        return OLD_PREFIX + step
    return PREFIX + step


def unpark(repo, step, tasks="", program="", date="", state_dir=None, now=None):
    """§ 14.3 restore of STEP's parked work. Returns {ok, status restored|none|already|kept|conflict, step, ref, sha,
    base, files, merged, conflicts, note, owner_queue}; on a conflict nothing is written (all or nothing)."""
    _check_id(step)
    repo = os.path.abspath(repo)
    state_dir = _abs_dir(repo, state_dir)
    ref = parked_ref(repo, step)
    res = {"ok": True, "status": "none", "step": step, "ref": ref, "sha": "", "base": "", "files": [], "merged": [],
           "conflicts": [], "note": "", "owner_queue": "", "changed": []}
    sha = rev(repo, "refs/heads/" + ref)
    if not sha:
        return res
    res["sha"] = sha
    word, wsha = read_state(state_dir, step)
    if wsha == sha and word in ("restored", "conflict"):
        res["status"] = "already" if word == "restored" else "kept"
        return res
    base = rev(repo, sha + "^1")
    head = rev(repo, "HEAD")
    if not base or not head:
        raise ParkError(f"{ref} has no parent commit" if not base else "the repository has no HEAD commit")
    res["base"] = base
    changes = []
    for rec in _out(repo, "diff", "--name-only", "--no-renames", "-z", base, sha).split("\0"):
        if rec:
            changes.append(rec)
    t_base, t_head, t_park = (tree_entries(repo, c, changes) for c in (base, head, sha))
    dirty = {p for _, p, _ in status_entries(repo, changes)} if changes else set()
    plan, conflicts = [], []
    for p in changes:
        full = _abs(repo, p)
        h, b, k = t_head.get(p), t_base.get(p), t_park.get(p)
        if p in dirty or (h is None and os.path.lexists(full)) or _blocked_parent(repo, p):
            conflicts.append(p)
        elif h == k:
            continue                                            # HEAD holds the parked version already
        elif h == b:
            if k is None:
                plan.append((p, None, None))
            elif k[0] in TEXT_MODES or k[0] == "120000":
                plan.append((p, _blob(repo, sha, p, k), k[0]))
            else:
                conflicts.append(p)
        else:
            merged = _merge3(repo, p, (head, base, sha), (h, b, k))
            if merged is None:
                conflicts.append(p)
            else:
                plan.append((p, merged, k[0] if h[0] == b[0] else h[0]))
                res["merged"].append(p)
    if conflicts:
        dates = date or time.strftime("%Y-%m-%d", time.gmtime(_now(now)))
        by = _changed_by(repo, base, head, conflicts)
        if dirty & set(conflicts):
            by.append("uncommitted changes")
        note = (f"  - Note from runner ({dates}): parked work conflicts with {', '.join(conflicts)} (changed since by "
                f"{', '.join(by) or 'unknown'}); it is kept on branch {ref} (git diff {base[:12]} {ref}); this "
                f"attempt starts clean")
        res.update(ok=False, status="conflict", conflicts=conflicts, merged=[], note=note,
                   owner_queue=(f"- {dates} · parked work of {step} not restored · {program} {step} · owner: compare "
                                f"branch {ref} with the step's result, then delete it (git branch -D {ref}) · "
                                f"meanwhile: the step ran from a clean tree"))
        if tasks:
            res["files"] = _note_under_step(repo, tasks, step, note)
        _write_state(state_dir, step, "conflict", sha)
        return res
    for p, data, mode in plan:
        if data is None:
            full = _abs(repo, p)
            if os.path.lexists(full):
                os.remove(full)
        else:
            _write_file(repo, p, data, mode)
    _remove_empty_dirs(repo, [p for p, data, _ in plan if data is None])
    _write_state(state_dir, step, "restored", sha)
    res.update(status="restored", files=[p for p, _, _ in plan])
    return res


def _blocked_parent(repo, path):
    """True when a parent of PATH exists on disk as something other than a directory."""
    parts = path.split("/")[:-1]
    for n in range(1, len(parts) + 1):
        full = _abs(repo, "/".join(parts[:n]))
        if os.path.lexists(full) and not os.path.isdir(full):
            return True
    return False


def _note_under_step(repo, tasks, step, note):
    """Add NOTE at the end of STEP's block in TASKS (worktrees.add_note); the repository paths changed."""
    import worktrees
    path = tasks if os.path.isabs(tasks) else _abs(repo, tasks)
    try:
        with open(path, encoding="utf-8", newline="") as f:
            old = f.read()
        new = worktrees.add_note(old, step, note)
    except (OSError, worktrees.HandoffError):
        return []
    if new == old.replace("\r\n", "\n"):
        return []
    with open(path + ".tmp", "w", encoding="utf-8", newline="") as f:
        f.write(new)
    os.replace(path + ".tmp", path)
    return [_rel(repo, path)]


# ---------------------------------------------------------------------------------------------- drop, list

def drop(repo, step, state_dir=None):
    """After STEP's `step done:`: remove its branch when it was restored; keep one that never was."""
    _check_id(step)
    repo = os.path.abspath(repo)
    state_dir = _abs_dir(repo, state_dir)
    ref = parked_ref(repo, step)
    sha = rev(repo, "refs/heads/" + ref)
    res = {"ok": True, "status": "none", "step": step, "ref": ref, "sha": sha or ""}
    if not sha:
        _clear_state(state_dir, step)
        return res
    word, wsha = read_state(state_dir, step)
    if word == "restored" and wsha == sha:
        _git(repo, "update-ref", "-d", "refs/heads/" + ref, sha)
        _clear_state(state_dir, step)
        res["status"] = "removed"
    else:
        res["status"] = "kept"
    return res


def parked(repo, state_dir=None):
    """Every loopster/parked/* branch (and OLD_PREFIX ones): [{branch, step, sha, base, files, state}]."""
    repo = os.path.abspath(repo)
    state_dir = _abs_dir(repo, state_dir)
    out = []
    for line in _out(repo, "for-each-ref", "--format=%(refname:short) %(objectname)",
                     "refs/heads/" + PREFIX, "refs/heads/" + OLD_PREFIX).splitlines():
        name, sha = line.split()
        step = name[len(PREFIX if name.startswith(PREFIX) else OLD_PREFIX):]
        base = rev(repo, sha + "^1") or ""
        files = [f for f in _out(repo, "diff", "--name-only", "--no-renames", "-z", base, sha).split("\0") if f] \
            if base else []
        word, wsha = read_state(state_dir, step) if ID_RE.match(step) else (None, None)
        out.append({"branch": name, "step": step, "sha": sha, "base": base, "files": files,
                    "state": word if wsha == sha and word else "parked"})
    return out


# ---------------------------------------------------------------------------------------------- CLI

class _Usage(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise _Usage(message)


def run(a):
    if a.cmd in ("park", "unpark", "drop"):
        if not ID_RE.match(a.step or ""):
            raise _Usage(f"--step: not a step id: {a.step!r}")
    if a.cmd == "park":
        r = park(a.repo, a.step, kind=a.kind, reason=a.reason, baseline=a.baseline, owner_queue=a.owner_queue,
                 state_dir=a.state_dir, now=a.now)
        if r["status"] == "parked":
            text = f"parked {len(r['files'])} {r['ref']} {r['sha']} {r['base']}"
        else:
            text = r["status"] if r["ok"] else f"failed: {r['reason']}"
        common.emit(r, a.json, text)
        return common.OK if r["ok"] else common.FAILED
    if a.cmd == "unpark":
        try:
            r = unpark(a.repo, a.step, tasks=a.tasks, program=a.program, date=a.date, state_dir=a.state_dir, now=a.now)
        except ParkError as e:
            r = {"ok": False, "status": "failed", "step": a.step, "reason": str(e)}
        if r["status"] == "restored":
            text = f"restored {len(r['files'])}"
        elif r["status"] == "conflict":
            text = "conflict: " + " ".join(r["conflicts"])
        else:
            text = r["status"] if r["ok"] else f"failed: {r['reason']}"
        common.emit(r, a.json, text)
        return common.OK if r["ok"] else common.FAILED
    if a.cmd == "drop":
        r = drop(a.repo, a.step, state_dir=a.state_dir)
        common.emit(r, a.json, r["status"])
        return common.OK
    rows = parked(a.repo, state_dir=a.state_dir)
    text = "\n".join(f"{r['branch']} {r['sha'][:12]} {r['base'][:12]} {len(r['files'])} {r['state']}" for r in rows)
    common.emit({"parked": rows}, a.json, text)
    return common.OK


def main(argv=None):
    common.utf8_stdio()
    p = _Parser(prog="parking.py", description="Park a blocked step's own files on loopster/parked/<id> (FEATURES § 14.3).")
    sub = p.add_subparsers(dest="cmd")

    def cmd(name, help_):
        c = sub.add_parser(name, help=help_)
        c.add_argument("--repo", default=".")
        c.add_argument("--state-dir", default="loopster/.state")
        c.add_argument("--json", action="store_true")
        c.add_argument("--now", type=int, default=None, help=argparse.SUPPRESS)
        return c

    c = cmd("park", "commit the step's attempt files to loopster/parked/<id>, then clean them from the tree")
    c.add_argument("--step", required=True)
    c.add_argument("--kind", default="worker")
    c.add_argument("--reason", default="")
    c.add_argument("--baseline", default="loopster/.state/baseline.dirty")
    c.add_argument("--owner-queue", default="loopster/OWNER_QUEUE.md")
    c = cmd("unpark", "restore the step's parked files (all or nothing)")
    c.add_argument("--step", required=True)
    c.add_argument("--tasks", default="", help="add the conflict note under the step in this TASKS file")
    c.add_argument("--program", default="")
    c.add_argument("--date", default="")
    c = cmd("drop", "remove a restored branch after the step is done")
    c.add_argument("--step", required=True)
    cmd("list", "parked branches")
    try:
        a = p.parse_args(argv)
        if a.cmd is None:
            raise _Usage("subcommand: park | unpark | drop | list")
        return run(a)
    except _Usage as e:
        sys.stderr.write(f"parking.py: {e}\n")
        return common.USAGE
    except Exception as e:   # noqa: BLE001 — § 0.2: a crash is exit 4, never a traceback the runner must parse
        sys.stderr.write(f"parking.py: internal error: {e}\n")
        return common.INTERNAL


if __name__ == "__main__":
    sys.exit(main())
