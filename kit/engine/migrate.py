#!/usr/bin/env python3
"""Move a 4.x platform's folder `loop/` to `loopster/` (RENAME.md § 6.1). names: old

Called by install.sh and install.ps1 (and so by the upgrade helper at a program boundary), which first refuse
while the platform's runner is active and afterwards copy the new kit files, commit and re-enable autostart:

    migrate.py needed --repo R   exit 0 when R needs (or has not finished) a migration, 1 when not
    migrate.py pre --repo R      check the tree, move the folder, drop the old-named kit files, rename the log,
                                 rewrite the kit lines of .gitignore/.gitattributes, the setting keys and the
                                 parked branches; stage the move (the install's commit records it)
    migrate.py post --repo R     make the `loop` link (symlink; Windows junction) and mark the migration done
    migrate.py status --repo R   print the progress file

Every part is idempotent; progress is kept in `<folder>/.state/migration.json` (in the old folder until the move),
so an interrupted migration resumes where it stopped and a second install finds nothing to do. Never edited: the
text of RULES, TASKS, PROGRESS, OWNER_QUEUE, archive, queue, briefs and knowledge files (paths only).
Exit codes: 0 ok, 1 not needed (`needed`), 5 the tree has changes the move would carry (owner-queue line),
6 the old folder cannot be emptied (leftovers named), 64 usage."""
import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aliases  # noqa: E402

OLD, NEW = "loop", "loopster"  # names: old
STATE = "migration.json"
# Kit-written lines of .gitignore and .gitattributes (RENAME.md § 3): exact old line -> new line.
GITIGNORE = {"# --- autonomous loop runtime files ---": "# --- Loopster runtime files ---"}
for _x in ("*.log", "*.pid", ".lock", ".lock.d/", ".pushguard", "queue/", "metrics.jsonl", ".state/",
           "__pycache__/", ".worktrees/"):
    GITIGNORE["/%s/%s" % (OLD, _x)] = "/%s/%s" % (NEW, _x)
GITATTRIBUTES = {"# loop-kit: loop files are LF on every OS": "# loopster: Loopster files are LF on every OS",  # names: old
                 "%s/** text eol=lf" % OLD: "%s/** text eol=lf" % NEW}
LINK_LINE = "/" + OLD
# Files of the old folder a stopped runner may leave changed: the loop's own, moved with their content.
OWN_FILES = ("TASKS.md", "PROGRESS.md", "OWNER_QUEUE.md")
OWN_DIRS = ("archive/",)
# Entries an old folder may still hold in a clone that pulled the migration commit (runtime files only).
RUNTIME = {".state", "queue", "metrics.jsonl", ".lock", ".lock.d", ".pushguard", "__pycache__", ".worktrees",
           "readwork.jsonl"}
SETTING_KEY = re.compile(r"^(\s*(?:export\s+)?)(LOOP_[A-Za-z0-9_]+)(\s*=)")
ANY_KEY = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")


def git(repo, *args, check=False):
    r = subprocess.run(["git", "-C", str(repo)] + list(args), capture_output=True, text=True,
                       stdin=subprocess.DEVNULL)
    if check and r.returncode != 0:
        raise RuntimeError("git %s: %s" % (" ".join(args), (r.stderr or r.stdout).strip()))
    return r


def is_link(p):
    """True for a symlink or a Windows junction (os.path.islink misses junctions before Python 3.12)."""
    p = str(p)
    if os.path.islink(p) or getattr(os.path, "isjunction", lambda _p: False)(p):
        return True
    try:
        attrs = getattr(os.lstat(p), "st_file_attributes", 0)
    except OSError:
        return False
    return bool(attrs & 0x400)  # FILE_ATTRIBUTE_REPARSE_POINT


def state_path(repo):
    repo = Path(repo)
    new = repo / NEW / ".state" / STATE
    old = repo / OLD / ".state" / STATE
    if new.exists() or is_link(repo / OLD) or not (repo / OLD).is_dir():
        return new
    return old


def read_state(repo):
    try:
        data = json.loads(state_path(repo).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(repo, data):
    p = state_path(repo)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(str(tmp), str(p))


def mark(repo, data, part):
    if part not in data.setdefault("done", []):
        data["done"].append(part)
    write_state(repo, data)


def leftovers_only(old):
    """True when the old folder holds runtime files only (a clone that pulled the migration commit)."""
    try:
        names = os.listdir(str(old))
    except OSError:
        return False
    return all(n in RUNTIME or n.endswith((".log", ".pid")) for n in names)


def needed(repo):
    """Why REPO needs a migration (a short reason), or '' when it does not."""
    repo = Path(repo)
    old, new = repo / OLD, repo / NEW
    st = read_state(repo)
    if st and not st.get("finished"):
        return "an earlier migration did not finish"
    if is_link(old) or not old.is_dir():
        return ""
    if (old / "KIT_VERSION").is_file():
        return "4.x platform (%s/KIT_VERSION)" % OLD
    for runner in ("run_loop.sh", "run_loop.ps1"):  # names: old (a 4.x kit installed without KIT_VERSION)
        if (old / runner).is_file():
            return "4.x platform (%s/%s)" % (OLD, runner)
    if (new / "runner.sh").is_file() and leftovers_only(old) and not git(repo, "ls-files", "--", OLD).stdout.strip():
        return "runtime files left in %s/ after the move" % OLD
    return ""


def owner_queue(repo, line, stage=False):
    """Append LINE to the platform's owner queue unless it is there (Loopster's own file); STAGE: add it to the
    index, so the move commit carries it."""
    folder = Path(repo) / NEW if (Path(repo) / NEW / "TASKS.md").exists() else Path(repo) / OLD
    q = folder / "OWNER_QUEUE.md"
    try:
        cur = q.read_text(encoding="utf-8") if q.exists() else "# Owner queue\n\n"
        if line in cur.splitlines():
            return
        q.write_text(cur + ("" if cur.endswith("\n") else "\n") + line + "\n", encoding="utf-8")
    except OSError:
        return
    if stage:
        git(repo, "add", "--", str(q.relative_to(Path(repo))))


def today():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")


def dirty_moved(repo):
    """Changed tracked files under the old folder that are not the loop's own files."""
    out = git(repo, "status", "--porcelain=v1", "--untracked-files=no", "--", OLD + "/").stdout
    bad = []
    for ln in out.splitlines():
        path = ln[3:].split(" -> ")[-1].strip('"')
        rel = path[len(OLD) + 1:] if path.startswith(OLD + "/") else path
        if rel in OWN_FILES or rel.startswith(OWN_DIRS):
            continue
        bad.append(path)
    return bad


def move(repo, out):
    repo = Path(repo)
    old, new = repo / OLD, repo / NEW
    head = [p for p in git(repo, "ls-tree", "-r", "--name-only", "HEAD", "--", OLD + "/").stdout.splitlines() if p]
    if old.is_dir() and not is_link(old):
        if not new.exists():
            if git(repo, "ls-files", "--", OLD).stdout.strip():
                git(repo, "mv", OLD, NEW, check=True)
            else:
                os.rename(str(old), str(new))
            out.append("moved %s/ to %s/" % (OLD, NEW))
        else:
            merge(old, new, out)
            if any(old.iterdir()):
                return sorted(p.name for p in old.iterdir())
            old.rmdir()
    # Stage the move whatever happened before (an interrupted git mv leaves the index behind).
    gone = [p for p in head if not (repo / p).exists() or is_link(old)]
    if gone:
        git(repo, "rm", "-r", "-q", "--cached", "--ignore-unmatch", "--", OLD, check=True)
    now = [NEW + p[len(OLD):] for p in head if (repo / (NEW + p[len(OLD):])).is_file()]
    for i in range(0, len(now), 200):
        git(repo, "add", "-f", "--", *now[i:i + 200], check=True)
    wt = new / ".worktrees"
    if wt.is_dir():
        dirs = [str(d) for d in sorted(wt.iterdir()) if d.is_dir()]
        if dirs:
            git(repo, "worktree", "repair", *dirs)
    return []


def merge(src, dst, out):
    """Move every entry of SRC that DST lacks into DST (directories merged); conflicts stay in SRC."""
    for e in sorted(src.iterdir()):
        t = dst / e.name
        if e.is_dir() and not is_link(e) and t.is_dir():
            merge(e, t, out)
            try:
                e.rmdir()
            except OSError:
                pass
        elif not t.exists() and not is_link(t):
            shutil.move(str(e), str(t))
            out.append("moved %s to %s" % (e, t))


def kit_files(repo, out):
    new = Path(repo) / NEW
    for old_name, new_name in aliases.FILES.items():
        p = new / old_name
        if not p.exists():
            continue
        if old_name.endswith(".log"):
            dest = new / new_name
            if dest.exists():
                dest.write_bytes(p.read_bytes() + dest.read_bytes())
                p.unlink()
            else:
                os.replace(str(p), str(dest))
            out.append("renamed %s/%s to %s" % (NEW, old_name, new_name))
            continue
        rel = "%s/%s" % (NEW, old_name)
        if git(repo, "ls-files", "--", rel).stdout.strip():
            git(repo, "rm", "-q", "-f", "--", rel, check=True)
        else:
            p.unlink()
        out.append("removed old kit file %s" % rel)


def rewrite_lines(path, table, add=None):
    """Rewrite exactly the lines of TABLE in PATH (a line whose new form is already there is dropped), append ADD
    when missing. Returns (changed, other lines that name the old folder)."""
    try:
        raw = path.read_bytes().decode("utf-8")
    except OSError:
        return False, []
    nl = "\r\n" if "\r\n" in raw else "\n"
    lines = raw.splitlines()
    present = set(lines)
    res, others, changed = [], [], False
    for ln in lines:
        s = ln.strip()
        if s in table:
            changed = True
            if table[s] in present:
                continue
            res.append(table[s])
            present.add(table[s])
            continue
        if s != add and not s.startswith("#") and re.search(r"(^|[/\s!])%s(/|$)" % OLD, s):
            others.append(s)
        res.append(ln)
    if add and add not in present:
        res.append(add)
        changed = True
    if changed:
        path.write_bytes((nl.join(res) + nl).encode("utf-8"))
    return changed, others


def ignores(repo, out):
    repo = Path(repo)
    for name, table, add in ((".gitignore", GITIGNORE, LINK_LINE), (".gitattributes", GITATTRIBUTES, None)):
        p = repo / name
        if not p.exists():
            continue
        changed, others = rewrite_lines(p, table, add)
        if changed:
            git(repo, "add", "--", name)
            out.append("rewrote the Loopster lines of %s" % name)
        for s in others:
            new = re.sub(r"(^|[/\s!])%s(/|$)" % OLD, lambda m: m.group(1) + NEW + m.group(2), s)
            owner_queue(repo, '- %s · %s line "%s" names %s/ · migration · owner: replace it with "%s" · meanwhile: '
                        'the %s link keeps the path working until Loopster 5.0' % (today(), name, s, OLD, new, OLD), stage=True)
            out.append("%s: line %r names %s/ (owner queue)" % (name, s, OLD))


def setting_keys(path):
    """Rename old LOOP_ keys of a KEY=value file (key only; a key whose new name is set too is left)."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return False
    lines = text.splitlines(True)
    keys = {m.group(1) for m in (ANY_KEY.match(ln) for ln in lines) if m}
    changed = False
    for i, ln in enumerate(lines):
        m = SETTING_KEY.match(ln)
        new = aliases.setting_new(m.group(2)) if m else None
        if not new or new in keys:
            continue
        lines[i] = m.group(1) + new + ln[m.end(2):]
        changed = True
    if changed:
        path.write_text("".join(lines), encoding="utf-8")
    return changed


def settings(repo, out):
    new = Path(repo) / NEW
    for rel in ("models.conf", ".state/start-env"):
        if setting_keys(new / rel):
            out.append("renamed old setting keys in %s/%s" % (NEW, rel))
    ov = new / ".state" / "controls.json"
    try:
        data = json.loads(ov.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    vals = data.get("values") if isinstance(data, dict) else None
    if isinstance(vals, dict) and any(aliases.setting_new(k) for k in vals):
        data["values"], _came = aliases.map_keys(vals)
        ov.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        out.append("renamed old setting keys in %s/.state/controls.json" % NEW)


def branches(repo, out):
    pre_old, pre_new = OLD + "/parked/", NEW + "/parked/"
    refs = git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads/" + pre_old).stdout.split()
    for b in refs:
        nb = pre_new + b[len(pre_old):]
        if git(repo, "rev-parse", "--verify", "-q", "refs/heads/" + nb).returncode == 0:
            continue
        git(repo, "branch", "-m", b, nb, check=True)
        out.append("renamed branch %s to %s" % (b, nb))


def make_link(repo):
    repo = Path(repo)
    old, new = repo / OLD, repo / NEW
    if is_link(old) or old.exists() or not new.is_dir():
        return False
    if os.name == "nt":
        try:
            import _winapi
            _winapi.CreateJunction(str(new), str(old))
        except (ImportError, AttributeError, OSError):
            subprocess.run(["cmd", "/c", "mklink", "/J", str(old), str(new)], capture_output=True,
                           stdin=subprocess.DEVNULL, check=True)
    else:
        os.symlink(NEW, str(old))
    return True


def pre(repo):
    repo = Path(repo)
    out = []
    st = read_state(repo)
    if not st:
        kv = repo / OLD / "KIT_VERSION"
        st = {"version": 1, "from": kv.read_text(encoding="utf-8").strip() if kv.is_file() else "",
              "started": int(time.time()), "done": [], "finished": 0}
    if "move" not in st.get("done", []):
        if (repo / OLD).is_dir() and not is_link(repo / OLD):
            bad = dirty_moved(repo)
            if bad:
                msg = "Loopster: commit or revert the changes in %s first, then run install again." % ", ".join(bad)
                owner_queue(repo, "- %s · %s changed · migration %s/ -> %s/ · owner: commit or revert them, then run "
                            "install again · meanwhile: the platform keeps %s/" % (today(), ", ".join(bad), OLD, NEW, OLD))
                print(msg, file=sys.stderr)
                return 5
            write_state(repo, st)  # in the old folder: it moves with it
        left = move(repo, out)
        if left:
            print("Loopster: %s/ still holds %s (also in %s/); move or delete them, then run install again."
                  % (OLD, ", ".join(left), NEW), file=sys.stderr)
            return 6
        mark(repo, st, "move")
    for part, fn in (("files", kit_files), ("ignores", ignores), ("settings", settings), ("branches", branches)):
        if part not in st["done"]:
            fn(repo, out)
            mark(repo, st, part)
    for line in out:
        print("migration: " + line)
    return 0


def post(repo):
    repo = Path(repo)
    st = read_state(repo)
    if make_link(repo):
        print("migration: %s is now a link to %s/ (until Loopster 5.0)" % (OLD, NEW))
    if st and not st.get("finished"):
        st["finished"] = int(time.time())
        mark(repo, st, "link")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="migrate.py", description="Move a 4.x platform's folder to loopster/.")
    ap.add_argument("cmd", choices=("needed", "pre", "post", "status"))
    ap.add_argument("--repo", required=True)
    a = ap.parse_args(argv)
    repo = Path(a.repo)
    if a.cmd == "needed":
        why = needed(repo)
        if why:
            print(why)
        return 0 if why else 1
    if a.cmd == "status":
        print(json.dumps(read_state(repo), indent=1, sort_keys=True))
        return 0
    return pre(repo) if a.cmd == "pre" else post(repo)


if __name__ == "__main__":
    sys.exit(main())
