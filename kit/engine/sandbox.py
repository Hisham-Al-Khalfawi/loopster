#!/usr/bin/env python3
"""Worker sandbox (FEATURES § 1, kit 4.0): what the runner changes in a worker's launch per LOOPSTER_SANDBOX mode,
and whether the mode can run on this machine.

  sandbox.py argv  [--mode M] --loop-dir L [--workdir W] [--repo-root R] [--other P …] [--settings-out F] [--json]
  sandbox.py check [--mode M] --loop-dir L [--json]
  sandbox.py image build [--loop-dir L] [--claude-version V] [--json]
  sandbox.py image check [--loop-dir L] [--json]
  sandbox.py token set [--json]

`argv` prints {mode, ok, reason, drop, add, settings, wrap, env, files[, bin, path_map]} (FEATURES § 1.3): the
runner removes `drop` from the worker argv, appends `add`, prefixes `wrap`, adds `env`, and passes the settings
file. It writes `files` (srt settings, the empty MCP config) and, with --settings-out, merges `settings` into
that file (the lean-worker settings file), so there is still one --settings. `check` runs the § 1.4 checks.
`image build` builds the container worker image from engine/container/ with docker or podman (LOOPSTER_SANDBOX_ENGINE,
tag LOOPSTER_SANDBOX_IMAGE); `image check` = the image exists and `claude --version` runs in it. Without --loop-dir
the values come from the environment and the catalogue defaults. `token set` reads the `claude setup-token`
token (getpass on a terminal, else one line of stdin) into <kit home>/secrets/claude-token (0600, directory 0700);
it is never printed, logged or put in an argv.
Exit codes (common.py): 0 ok, 1 unavailable or a bad value (fail closed), 2 usage, 4 internal error.
With LOOPSTER_SANDBOX=off the runner does not call this module at all (3.x argv byte for byte)."""
import argparse
import fnmatch
import getpass
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402

MODES = ("off", "repo", "strict", "process", "container")
KEYS = ("LOOPSTER_SANDBOX", "LOOPSTER_SANDBOX_NET", "LOOPSTER_SANDBOX_READ", "LOOPSTER_SANDBOX_WRITE", "LOOPSTER_SANDBOX_DENY",
        "LOOPSTER_SANDBOX_IMAGE", "LOOPSTER_SANDBOX_ENGINE", "LOOPSTER_SANDBOX_FIREWALL")
MIN_CLAUDE = (2, 1, 314)          # permissions.blockWritesOutsideWorkingDirectories (FEATURES § 1.1)
SKIP_PERMS = "--dangerously-skip-permissions"
WIN_REASON = ("Claude Code's sandbox does not run on native Windows; use LOOPSTER_SANDBOX=container "
              "or the Linux kit under WSL2")

# Secrets a worker never reads (FEATURES § 1.3), plus the kit's own token, config and secrets under <kit home>.
SECRET_READ = ("~/.ssh", "~/.aws", "~/.gnupg", "~/.config/gh", "~/.netrc", "~/.docker/config.json", "~/.kube")
CREDENTIALS = "~/.claude/.credentials.json"
KIT_SECRETS = ("web", "config.env", "secrets")
# strict: the home folder is unreadable to shell commands except these toolchain paths and the allowed roots
TOOLCHAIN_READ = ("~/.local", "~/.cache", "~/.npm", "~/.nvm", "~/.cargo", "~/.rustup", "~/go", "~/.pyenv",
                  "~/.gitconfig", "~/.config/git")
# process: a confined worker must not plant code that later runs unconfined
PROCESS_DENY_WRITE = ("~/.claude/settings.json", "~/.claude/settings.local.json", "~/.claude/CLAUDE.md",
                      "~/.claude/skills", "~/.claude/agents", "~/.claude/commands", "~/.claude/hooks",
                      "~/.claude/plugins")
# What the unconfined runner runs or reads next (S035a, FEATURES § 1.3): a confined worker must not write it,
# or it could turn the sandbox off, queue owner requests or plant code. Relative to the loop directory.
GUARD_FILES = ("models.conf", ".state/controls.json", "PROMPT.md", "VERIFY_PROMPT.md", "verify.conf")
GUARD_DIRS = (".state/requests", "engine", "__pycache__")
GUARD_GLOBS = ("*.sh", "*.py", "*.ps1")
GIT_GUARD = ((".git/hooks", True), (".git/config", False))      # (path under the repository, is a directory)
EMPTY_OVERLAY = {"version": 1, "updated": 0, "values": {}, "overrides": {}}   # controls.OVERLAY_VERSION
ANTHROPIC_HOSTS = ("api.anthropic.com", "claude.ai", "platform.claude.com")
BASE_ALLOW = ("Bash", "Read", "Edit", "Write", "NotebookEdit", "Glob", "Grep", "Skill", "ToolSearch", "TodoWrite")


def _norm(p):
    return str(p).replace("\\", "/").rstrip("/") or "/"


def _under(path, root):
    path, root = _norm(path), _norm(root)
    return path == root or path.startswith(root.rstrip("/") + "/")


def _uniq(items):
    out = []
    for x in items:
        if x not in out:
            out.append(x)
    return out


def _rule_path(p):
    """A path as a permission-rule path: `~/…` stays, an absolute path gets the `//` prefix."""
    p = _norm(p)
    return p if p == "~" or p.startswith("~/") else "/" + p if p.startswith("/") else "//" + p


def _read_rules(paths):
    out = []
    for p in paths:
        r = _rule_path(p)
        out += [f"Read({r})", f"Read({r}/**)"]
    return out


def _hosts(net):
    return net.split() if net else []


def merge_settings(base, extra):
    """Deep merge of two settings dicts: dicts merge, lists append without duplicates, scalars from EXTRA."""
    out = dict(base)
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge_settings(out[k], v)
        elif isinstance(v, list) and isinstance(out.get(k), list):
            out[k] = _uniq(list(out[k]) + list(v))
        else:
            out[k] = v
    return out


def _engine(values, which):
    want = values.get("LOOPSTER_SANDBOX_ENGINE") or "auto"
    names = ("docker", "podman") if want == "auto" else (want,)
    for n in names:
        path = which(n)
        if path:
            return n, path
    return None, None


def _listdir(path):
    try:
        return os.listdir(path)
    except OSError:
        return []


def guarded(loop_dir, workdir, repo_root, listdir=_listdir):
    """The loop's machinery a confined worker must not write (S035a), under LOOPSTER_DIR and, for a worktree
    WORKDIR, under the worktree's own loop directory. Returns (paths, rules): PATHS are exact paths (globs
    expanded against the current listing; Claude Code's sandbox ignores globs on Linux and WSL) as
    (path, is_dir) pairs; RULES are Edit/Write permission-rule paths, globs kept so new files are covered."""
    bases = [loop_dir]
    if workdir != repo_root and _under(loop_dir, repo_root):
        bases.append(workdir + loop_dir[len(repo_root):])
    paths, rules = [], []
    for base in bases:
        names = sorted(n for n in listdir(base) if any(fnmatch.fnmatchcase(n, g) for g in GUARD_GLOBS))
        items = [(f"{base}/{n}", False) for n in GUARD_FILES] + [(f"{base}/{n}", True) for n in GUARD_DIRS]
        paths += items + [(f"{base}/{n}", False) for n in names if f"{base}/{n}" not in dict(items)]
        rules += [_rule_path(p) + ("/**" if d else "") for p, d in items]
        rules += [_rule_path(base) + "/" + g for g in GUARD_GLOBS]
    for rel, d in GIT_GUARD:
        paths.append((f"{repo_root}/{rel}", d))
        rules.append(_rule_path(f"{repo_root}/{rel}") + ("/**" if d else ""))
    return paths, rules


def _write_rules(rules):
    return [f"{t}({r})" for r in rules for t in ("Edit", "Write")]


def _result(mode, ok=True, reason=""):
    return {"mode": mode, "ok": ok, "reason": reason, "drop": [], "add": [], "settings": {}, "wrap": [],
            "env": {}, "files": {}}


def build(mode, loop_dir, workdir, values, home=None, kit_home=None, plat=None, which=shutil.which, ids=None,
          repo_root=None, other_platforms=(), listdir=_listdir, exists=os.path.exists, run=None):
    """The launch changes for MODE (FEATURES § 1.3). VALUES = validated catalogue values (KEYS and
    LOOPSTER_WORKER_MCP). Writes nothing (it only lists the loop directory); files to write are in
    result["files"]."""
    plat = plat or common.platform()
    r = _result(mode)
    if mode == "off":
        return r
    if mode not in MODES:
        return _result(mode, False, f"unknown sandbox mode {mode!r}")
    if plat == "windows" and mode != "container":
        return _result(mode, False, WIN_REASON)
    loop_dir, workdir = _norm(loop_dir), _norm(workdir)
    repo_root = _norm(repo_root) if repo_root else _norm(Path(loop_dir).parent.as_posix())
    kit_home = _norm(kit_home) if kit_home else None
    state = loop_dir + "/.state"
    net = values.get("LOOPSTER_SANDBOX_NET") or ""
    hosts = _hosts(net)
    read = (values.get("LOOPSTER_SANDBOX_READ") or "").split()
    write = (values.get("LOOPSTER_SANDBOX_WRITE") or "").split()
    deny = (values.get("LOOPSTER_SANDBOX_DENY") or "").split()
    mcp = (values.get("LOOPSTER_WORKER_MCP") or "").split()
    # write roots beyond the working directory: a worktree needs the main .git and the loop's state
    roots = [repo_root + "/.git"] if workdir != repo_root else []
    if not _under(state, workdir):
        roots.append(state)
    others = [_norm(p) for p in other_platforms
              if not _under(repo_root, p) and not _under(p, repo_root) and not _under(workdir, p)]
    kit_secret = [f"{kit_home}/{n}" for n in KIT_SECRETS] if kit_home else []
    deny_read = _uniq(list(SECRET_READ) + [CREDENTIALS] + kit_secret + deny + others)
    r["env"] = {"LOOPSTER_SANDBOX": mode}
    guard, guard_rules = guarded(loop_dir, workdir, repo_root, listdir)
    guard_paths = [p for p, _ in guard]

    if mode in ("repo", "strict"):
        strict = mode == "strict"
        web = net == "*" or not strict
        fs = {"allowWrite": _uniq(([] if strict else ["/tmp"]) + roots + write),
              "denyWrite": guard_paths,
              "denyRead": deny_read + (["~"] if strict else []),
              "allowRead": _uniq(([workdir] + ([repo_root] if repo_root != workdir else []) + read
                                  + list(TOOLCHAIN_READ)) if strict else read)}
        allow = list(BASE_ALLOW)
        if web:
            allow.append("WebSearch")
            allow += ["WebFetch"] if net == "*" else [f"WebFetch(domain:{h.split(':')[0]})" for h in hosts]
        if not strict:
            allow += [f"mcp__{s}__*" for s in mcp]
        perm_deny = _read_rules([p for p in deny_read if not any(_under(x, p) for x in read)])
        perm_deny += ["Edit(~/.claude/**)"] + _write_rules(guard_rules) + ["Agent"]
        if not web:
            perm_deny += ["WebSearch", "WebFetch"]
        perms = {"allow": _uniq(allow), "deny": _uniq(perm_deny), "blockWritesOutsideWorkingDirectories": True}
        if strict:
            perms["blockReadsOutsideWorkingDirectories"] = True
        r["settings"] = {
            "sandbox": {"enabled": True, "autoAllowBashIfSandboxed": True, "allowUnsandboxedCommands": False,
                        "failIfUnavailable": True, "excludedCommands": [],
                        "network": {"allowedDomains": hosts, "strictAllowlist": True},
                        "filesystem": fs},
            "permissions": perms}
        r["drop"] = [SKIP_PERMS]
        r["add"] = ["--permission-mode", "dontAsk"]
        if strict:
            empty = state + "/sandbox-mcp-empty.json"
            r["add"] += ["--strict-mcp-config", "--mcp-config", empty, "--setting-sources", ""]
            r["files"][empty] = json.dumps({"mcpServers": {}}) + "\n"
        return r

    if mode == "process":
        srt = which("srt") or "srt"
        tmp = "/private/tmp" if plat == "darwin" else "/tmp"
        conf = {"network": {"allowedDomains": _uniq(list(ANTHROPIC_HOSTS) + hosts), "deniedDomains": []},
                "filesystem": {"denyRead": [p for p in deny_read if p != CREDENTIALS],
                               "allowWrite": _uniq([workdir] + roots + ["~/.claude", "~/.claude.json", tmp] + write),
                               "denyWrite": list(PROCESS_DENY_WRITE) + ([kit_home] if kit_home else [])
                                            + guard_paths}}
        path = state + "/srt-settings.json"
        r["files"][path] = json.dumps(conf, indent=2) + "\n"
        r["wrap"] = [srt, "--settings", path]
        r["settings"] = {"sandbox": {"enabled": False},
                         "permissions": {"blockWritesOutsideWorkingDirectories": True}}
        return r

    # container (experimental, FEATURES § 1.3)
    name, eng = _engine(values, which)
    if not eng:
        return _result(mode, False, "container mode needs docker or podman on PATH")
    if plat == "windows":
        target = "/workspace/" + Path(repo_root.replace(":", "")).name
        wd = target + workdir[len(repo_root):] if _under(workdir, repo_root) else target
        user = []
    else:
        target, wd = repo_root, workdir
        if not ids and not hasattr(os, "getuid"):
            user = []  # Windows host (Docker Desktop maps files itself): no --user
        else:
            uid, gid = ids or (os.getuid(), os.getgid())
            user = ["--user", f"{uid}:{gid}"]
    wrap = [eng, "run", "--rm", "-i", "--init"] + user
    wrap += ["--mount", f"type=bind,source={repo_root},target={target}", "-w", wd,
             "--env-file", state + "/container.env"]
    # read-only bind mounts over the machinery; docker refuses a missing source, so the runner-read paths that
    # may not exist yet are created first (an empty overlay, empty directories); other missing ones are skipped
    made = {state + "/controls.json": json.dumps(EMPTY_OVERLAY) + "\n",
            state + "/requests": None, loop_dir + "/__pycache__": None}
    for p, _ in guard:
        if p in made and not exists(p):
            if made[p] is None:
                r["files"][p + "/.keep"] = ""
            else:
                r["files"][p] = made[p]
        elif not exists(p):
            continue
        t = target + p[len(repo_root):] if _under(p, repo_root) else p
        wrap += ["--mount", f"type=bind,source={p},target={t},readonly"]
    if values.get("LOOPSTER_SANDBOX_FIREWALL") == "1":
        # S004a: iptables needs root, so the container starts as root and the image's entrypoint sets up the
        # default-deny firewall, then drops to LOOPSTER_UID:LOOPSTER_GID (setpriv) before running the worker
        if user:
            uid, gid = user[1].split(":")
            wrap[wrap.index(user[1])] = "0:0"
            wrap += ["-e", f"LOOPSTER_UID={uid}", "-e", f"LOOPSTER_GID={gid}"]
        else:                                         # Windows: the image's default user ids (1001)
            wrap[wrap.index("--init") + 1:wrap.index("--init") + 1] = ["--user", "0:0"]
        allow = list(ANTHROPIC_HOSTS) + [h for h in hosts if h not in ANTHROPIC_HOSTS]
        wrap += ["--cap-add", "NET_ADMIN", "-e", "LOOPSTER_SANDBOX_FIREWALL=1",
                 "-e", "LOOPSTER_FIREWALL_ALLOW=" + " ".join(allow)]
    wrap.append(image_name(values, eng, run))
    r["wrap"] = wrap
    r["settings"] = {"sandbox": {"enabled": True, "enableWeakerNestedSandbox": True,
                                 "autoAllowBashIfSandboxed": True, "allowUnsandboxedCommands": False,
                                 "network": {"allowedDomains": hosts, "strictAllowlist": True}}}
    r["bin"] = "claude"
    r["path_map"] = {repo_root: target}
    return r


# ---------------------------------------------------------------------------------------------- check

NEST_REASON = ("bubblewrap cannot nest a user namespace (Ubuntu AppArmor unpriv_bwrap denies capabilities; "
               "needs root: disable bwrap-userns-restrict and set kernel.apparmor_restrict_unprivileged_userns=0)")


def _run(argv):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except (OSError, subprocess.SubprocessError) as e:
        return 127, str(e)


def _first_line(text):
    return (text or "").strip().splitlines()[0][:160] if (text or "").strip() else "no output"


def check(mode, values, plat=None, which=shutil.which, run=_run, claude_config=None, claude_bin=None):
    """FEATURES § 1.4: {mode, ok, reason, checks}. Fails on the first missing requirement."""
    plat = plat or common.platform()
    done = []

    def res(reason=""):
        return {"mode": mode, "ok": not reason, "reason": reason, "checks": done}

    if mode == "off":
        return res()
    if mode not in MODES:
        return res(f"unknown sandbox mode {mode!r}")
    if plat == "windows" and mode != "container":
        return res(WIN_REASON)
    if mode == "container":
        name, eng = _engine(values, which)
        if not eng:
            return res("container mode needs docker or podman on PATH")
        if run([eng, "info"])[0] != 0:
            return res(f"{name} is not running ({name} info failed)")
        done.append(name)
        image = image_name(values, eng, run)
        if run([eng, "image", "inspect", image])[0] != 0:
            return res(f"image {image} not built (run: sandbox.py image build)")
        done.append("image")
        return res()
    claude = which(claude_bin or os.environ.get("LOOPSTER_CLAUDE_BIN") or "claude")
    if not claude:
        return res("claude not found")
    rc, out = run([claude, "--version"])
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", out or "")
    if rc != 0 or not m:
        return res(f"claude --version failed: {_first_line(out)}")
    if tuple(int(x) for x in m.groups()) < MIN_CLAUDE:
        return res(f"Claude Code {'.'.join(m.groups())} is older than 2.1.314 (needed for LOOPSTER_SANDBOX={mode})")
    done.append("claude")
    if plat == "linux":
        bwrap = which("bwrap")
        if not bwrap:
            return res("bubblewrap not installed")
        if not which("socat"):
            return res("socat not installed")
        rc, out = run([bwrap, "--ro-bind", "/", "/", "--dev", "/dev", "true"])
        if rc != 0:
            return res(f"bubblewrap cannot start a sandbox ({_first_line(out)}; on Ubuntu 24.04+ the AppArmor "
                       "user-namespace restriction needs a bwrap profile)")
        done.append("bubblewrap")
        # S028a: Ubuntu's bwrap-userns-restrict profile (unpriv_bwrap) lets the plain probe pass but denies
        # capabilities inside the sandbox, so Claude Code's seccomp helper cannot nest a user namespace.
        unshare, sh = which("unshare"), which("sh")
        if unshare and sh:
            rc, out = run([bwrap, "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--unshare-user",
                           sh, "-c", "unshare -U -r true"])
            if rc != 0:
                return res(NEST_REASON)
            done.append("bubblewrap nested userns")
        else:
            done.append("bubblewrap nested userns skipped (no unshare)")
    elif plat != "darwin":
        return res(f"LOOPSTER_SANDBOX={mode} needs Linux, macOS or WSL2")
    if mode == "process":
        if not which("srt"):
            return res("sandbox runtime srt not installed (npm install -g @anthropic-ai/sandbox-runtime)")
        if not which("rg"):
            return res("ripgrep (rg) not installed")
        done.append("srt")
    else:
        cfg = Path(claude_config or os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
        try:
            user = json.loads((cfg / "settings.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            user = {}
        sb = user.get("sandbox") if isinstance(user, dict) else None
        if isinstance(sb, dict) and sb.get("excludedCommands"):
            return res("excludedCommands set in user settings")
        done.append("user settings")
        # FEATURES § 2.3 (S029): with runner verification on, verify commands run under srt in these modes
        if (values.get("LOOPSTER_VERIFY") or "off") != "off":
            if not which("srt"):
                return res("sandbox runtime srt not installed (LOOPSTER_VERIFY runs verify commands under it; "
                           "npm install -g @anthropic-ai/sandbox-runtime)")
            done.append("srt (verify)")
    return res()


# ---------------------------------------------------------------------------------------------- image, token

DEFAULT_IMAGE = "loopster-worker:4"
OLD_IMAGE = "loop-kit-worker:4"  # names: old (the default before 4.9; used while only it is built, until 5.0)


def image_name(values, eng=None, run=None):
    """LOOPSTER_SANDBOX_IMAGE, else the default image. When the default is not built but an image under the old
    default name is, that one, with the rename notice (RENAME.md § 5). Without ENG and RUN: no lookup."""
    image = values.get("LOOPSTER_SANDBOX_IMAGE") or DEFAULT_IMAGE
    if image != DEFAULT_IMAGE or not eng or run is None:
        return image
    if run([eng, "image", "inspect", DEFAULT_IMAGE])[0] != 0:
        return _old_image(eng, run) or image
    return image


def _old_image(eng, run):
    """OLD_IMAGE (with the rename notice) when an image under the old default name is built, else None."""
    if run([eng, "image", "inspect", OLD_IMAGE])[0] != 0:
        return None
    try:
        import aliases
        aliases.notice(OLD_IMAGE, DEFAULT_IMAGE)
    except Exception:  # noqa: BLE001
        pass
    return OLD_IMAGE
VERSION_RE = re.compile(r"^(latest|stable|\d+\.\d+\.\d+)$")
TOKEN_RE = re.compile(r"^[A-Za-z0-9_.~+/=-]{8,4096}$")
TOKEN_FILE = ("secrets", "claude-token")


def context_dir(kit_home=None):
    """The image build context: engine/container beside this file, else <kit home>/engine/container."""
    for d in (HERE / "container", Path(kit_home or ".") / "engine" / "container"):
        if (d / "Dockerfile").is_file():
            return d
    return None


def image_build(values, version="latest", which=shutil.which, run=None, ctx=None):
    """{ok, reason, engine, image, argv}: `<engine> build -t <image> --build-arg CLAUDE_CODE_VERSION=<v> …`."""
    image = values.get("LOOPSTER_SANDBOX_IMAGE") or DEFAULT_IMAGE
    r = {"ok": False, "reason": "", "engine": None, "image": image, "argv": []}
    if not VERSION_RE.match(version or ""):
        r["reason"] = f"bad Claude Code version {version!r} (latest, stable or X.Y.Z)"
        return r
    name, eng = _engine(values, which)
    if not eng:
        r["reason"] = "container mode needs docker or podman on PATH"
        return r
    r["engine"] = name
    if ctx is None:
        r["reason"] = "Dockerfile not found (kit source: kit/engine/container/)"
        return r
    c = Path(ctx).as_posix()
    r["argv"] = [eng, "build", "-t", image, "--build-arg", f"CLAUDE_CODE_VERSION={version}",
                 "-f", c + "/Dockerfile", c]
    rc = (run or _run_inherit)(r["argv"])
    if rc != 0:
        r["reason"] = f"{name} build failed (exit {rc})"
        return r
    r["ok"] = True
    return r


def _run_inherit(argv):
    """A build streams its output (to stderr, so --json stdout stays one object); no timeout."""
    try:
        return subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=sys.stderr, stderr=sys.stderr).returncode
    except OSError as e:
        print(f"sandbox.py: {e}", file=sys.stderr)
        return 127


def image_check(values, which=shutil.which, run=_run):
    """{ok, reason, engine, image, version, checks}: the image exists and `claude --version` runs in it."""
    image = values.get("LOOPSTER_SANDBOX_IMAGE") or DEFAULT_IMAGE
    r = {"ok": False, "reason": "", "engine": None, "image": image, "version": "", "checks": []}
    name, eng = _engine(values, which)
    if not eng:
        r["reason"] = "container mode needs docker or podman on PATH"
        return r
    r["engine"] = name
    if run([eng, "image", "inspect", image])[0] != 0:
        old = _old_image(eng, run) if image == DEFAULT_IMAGE else None
        if old is None:
            r["reason"] = f"image {image} not built (run: sandbox.py image build)"
            return r
        image = r["image"] = old
    r["checks"].append("image")
    rc, out = run([eng, "run", "--rm", image, "claude", "--version"])
    m = re.search(r"(\d+\.\d+\.\d+)", out or "")
    if rc != 0 or not m:
        r["reason"] = f"claude --version failed in {image}: {_first_line(out)}"
        return r
    r["checks"].append("claude")
    r.update(ok=True, version=m.group(1))
    return r


def token_path(kit_home):
    return Path(kit_home).joinpath(*TOKEN_FILE)


def token_set(kit_home, read=None):
    """Store the long-lived token from `claude setup-token`. {ok, reason, path}; the token is never returned."""
    path = token_path(kit_home)
    r = {"ok": False, "reason": "", "path": path.as_posix()}
    if read is None:
        if sys.stdin is not None and sys.stdin.isatty():
            read = lambda: getpass.getpass("Token from `claude setup-token` (not shown): ")  # noqa: E731
        else:
            read = sys.stdin.readline
    tok = (read() or "").strip("\r\n")
    if not TOKEN_RE.match(tok):
        r["reason"] = "no token read, or it has spaces or characters a token does not have"
        return r
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        os.chmod(path.parent, 0o700)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        if os.name != "nt":
            os.fchmod(fd, 0o600)
        os.write(fd, (tok + "\n").encode("ascii"))
    finally:
        os.close(fd)
    os.replace(tmp, path)
    r["ok"] = True
    return r


def _env_values():
    """Catalogue values from the environment (or the defaults), validated; no loop directory needed."""
    sys.path.insert(0, str(HERE.parent))
    import controls
    return {k: controls.validate_value(k, os.environ.get(k) or controls.CATALOGUE[k]["default"], [])
            for k in KEYS}, controls


# ---------------------------------------------------------------------------------------------- CLI

def _values(loop_dir):
    """Effective, validated catalogue values; a bad value raises ControlError (the caller fails closed)."""
    sys.path.insert(0, str(HERE.parent))
    import controls
    eff = controls.effective(loop_dir)
    ladder = eff["LOOPSTER_LADDER"][0].split()
    keys = KEYS + ("LOOPSTER_WORKER_MCP",) + tuple(k for k in ("LOOPSTER_VERIFY",) if k in eff)   # LOOPSTER_VERIFY: S030
    return {k: controls.validate_value(k, eff[k][0], ladder) for k in keys}, controls


def _write(path, text):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:  # Path.write_text(newline=) needs 3.10
        f.write(text)
    os.replace(tmp, p)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="sandbox.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("argv", "check"):
        p = sub.add_parser(name)
        p.add_argument("--mode", choices=MODES)
        p.add_argument("--loop-dir", required=True)
        p.add_argument("--json", action="store_true")
        if name == "argv":
            p.add_argument("--workdir")
            p.add_argument("--repo-root")
            p.add_argument("--other", action="append", default=[], help="another platform's root (denied)")
            p.add_argument("--settings-out", help="settings file to merge the sandbox settings into")
    img = sub.add_parser("image").add_subparsers(dest="action", required=True)
    for name in ("build", "check"):
        p = img.add_parser(name)
        p.add_argument("--loop-dir")
        p.add_argument("--json", action="store_true")
        if name == "build":
            p.add_argument("--claude-version", default="latest")
    tok = sub.add_parser("token").add_subparsers(dest="action", required=True)
    tok.add_parser("set").add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd in ("image", "token"):
        return _main_image_token(a)
    loop_dir = Path(a.loop_dir).resolve()
    try:
        values, controls = _values(loop_dir)
    except ValueError as e:      # controls.ControlError
        mode = a.mode or "?"
        common.emit(dict(_result(mode, False, str(e))), a.json, text=f"sandbox {mode}: bad value ({e})")
        return common.FAILED
    mode = a.mode or values["LOOPSTER_SANDBOX"]
    if a.cmd == "check":
        r = check(mode, values)
        common.emit(r, a.json, text=f"sandbox {mode}: " + ("ok" if r["ok"] else f"unavailable ({r['reason']})"))
        return common.OK if r["ok"] else common.FAILED
    repo = Path(a.repo_root).resolve() if a.repo_root else loop_dir.parent
    workdir = Path(a.workdir).resolve() if a.workdir else repo
    r = build(mode, loop_dir.as_posix(), workdir.as_posix(), values, home=str(Path.home()),
              kit_home=Path(controls.kit_home()).as_posix(), repo_root=repo.as_posix(), other_platforms=a.other,
              run=_run)
    if r["ok"]:
        for path, text in r["files"].items():
            _write(path, text)
        if a.settings_out and r["settings"]:
            try:
                base = json.loads(Path(a.settings_out).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                base = {}
            _write(a.settings_out, json.dumps(merge_settings(base if isinstance(base, dict) else {},
                                                             r["settings"]), indent=2) + "\n")
    common.emit(r, a.json)
    return common.OK if r["ok"] else common.FAILED


def _main_image_token(a):
    try:
        if a.cmd == "image" and a.loop_dir:
            values, controls = _values(Path(a.loop_dir).resolve())
        else:
            values, controls = _env_values()
    except ValueError as e:      # controls.ControlError
        common.emit({"ok": False, "reason": str(e)}, a.json, text=f"sandbox {a.cmd}: bad value ({e})")
        return common.FAILED
    kh = Path(controls.kit_home())
    if a.cmd == "token":
        r = token_set(kh)
        common.emit(r, a.json, text=f"token saved to {r['path']}" if r["ok"] else f"token not saved: {r['reason']}")
    elif a.action == "build":
        r = image_build(values, a.claude_version, ctx=context_dir(kh))
        common.emit(r, a.json, text=f"image {r['image']}: " + ("built" if r["ok"] else f"not built ({r['reason']})"))
    else:
        r = image_check(values)
        common.emit(r, a.json, text=f"image {r['image']}: " + (f"ok (Claude Code {r['version']})" if r["ok"]
                                                                else f"unavailable ({r['reason']})"))
    return common.OK if r["ok"] else common.FAILED


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001 - FEATURES § 0.2: internal error = exit 4
        print(f"sandbox.py: internal error: {e}", file=sys.stderr)
        sys.exit(common.INTERNAL)
