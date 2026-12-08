#!/usr/bin/env python3
"""Step prerequisites outside the plan: the `needs:` tag word (OWNER-UX § 6d.2, 4.7 S006).

`needs:` names what a step needs from the machine or the owner, never another step (that is `after:`):

    {rung:opus-high est:12m tok:3M after:S004 needs:bwrap,socat,gh:repo,host:api.github.com}

Items, comma-separated (a bare word is a command):
  <command> | cmd:<command>   a program on PATH (`bwrap`, `socat`, `jq`); the fix names its package
  pkg:<package>               an OS package (the fix is the per-OS install command)
  gh | gh:<scope>             `gh` signed in (`gh auth status`), with that token scope
  docker | podman             a container engine that answers (`docker` accepts podman too)
  signin | claude             Claude Code signed in (never calls a model)
  host:<name>[:<port>]        a network host reachable (TCP, port 443 by default)
  env:<NAME>                  an environment variable set (its value is never printed)
  file:<path>                 a file the owner provides (relative to the repository root)
An unknown kind (`foo:bar`) is a plan-checker warning; the checks skip it (it never blocks a step).

CLI (exit 0 = every need met, 1 = something missing, 2 = usage):
  needs.py list --tasks loopster/TASKS.md [--step <id>] [--json]   the needs of each open step
  needs.py check (--step <id> --tasks loopster/TASKS.md | --needs <a,b>) [--repo <dir>] [--json]
  needs.py unmet --step <id> --tasks loopster/TASKS.md [--repo <dir>]
      prints nothing when met (or the step has no needs), else one line `unmet <what>` (the runner's pre-start
      check: an unmet step is blocked with kind `needs` before any session, the `check` command as its probe).
"""
import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _p in (str(HERE), str(HERE.parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import common  # noqa: E402

KINDS = ("cmd", "pkg", "gh", "docker", "podman", "signin", "host", "env", "file")
BARE_KINDS = {"gh": "gh", "docker": "docker", "podman": "podman", "signin": "signin", "claude": "signin"}
NEEDS_RE = re.compile(r"(?:^|\s)needs:(\S+)")
NAME_RE = re.compile(r"^[A-Za-z0-9_.+@/-]+$")

# command → package where the names differ (per-OS install commands use the package)
PACKAGE_OF = {"bwrap": "bubblewrap", "rg": "ripgrep", "pwsh": "powershell", "convert": "imagemagick",
              "pdftotext": "poppler-utils", "python3": "python3", "node": "nodejs", "npm": "npm"}
WINGET_ID = {"gh": "GitHub.cli", "git": "Git.Git", "jq": "jqlang.jq", "node": "OpenJS.NodeJS",
             "nodejs": "OpenJS.NodeJS", "python3": "Python.Python.3.12", "docker": "Docker.DockerDesktop",
             "powershell": "Microsoft.PowerShell", "ripgrep": "BurntSushi.ripgrep.MSVC"}
LINUX_ONLY = {"bubblewrap"}


def parse(value):
    """`needs:` value → [{"kind", "arg", "text"}]; a bare word is a command, `gh`/`docker`/`signin` their kinds."""
    out = []
    for raw in (value or "").split(","):
        raw = raw.strip()
        if not raw:
            continue
        kind, sep, arg = raw.partition(":")
        if not sep:
            kind, arg = (BARE_KINDS[raw], "") if raw in BARE_KINDS else ("cmd", raw)
        elif kind == "claude":
            kind = "signin"
        out.append({"kind": kind, "arg": arg, "text": raw})
    return out


def of_line(line):
    """The `needs:` items of a step line's first `{…}` tag ([] without)."""
    m = common.TAG_RE.search(line or "")
    if not m:
        return []
    n = NEEDS_RE.search(m.group(0)[1:-1])
    return parse(n.group(1)) if n else []


def problems(items):
    """Plan-checker messages for items of an unknown kind or with a bad argument."""
    bad = []
    for it in items:
        k, a = it["kind"], it["arg"]
        if k not in KINDS:
            bad.append(f"needs: unknown kind {it['text']!r} (known: command, {', '.join(x + ':' for x in KINDS if x != 'cmd')})")
        elif k in ("cmd", "pkg", "env", "file", "host") and not a:
            bad.append(f"needs: {k}: without a name")
        elif k in ("cmd", "pkg", "env") and not NAME_RE.match(a):
            bad.append(f"needs: {it['text']!r} is not a name")
    return bad


def install_command(pkg, os_name):
    """The install command for PKG on OS_NAME (linux, macos, windows)."""
    if os_name == "macos":
        return None if pkg in LINUX_ONLY else f"brew install {pkg}"
    if os_name == "windows":
        return None if pkg in LINUX_ONLY else (f"winget install --id {WINGET_ID[pkg]}" if pkg in WINGET_ID
                                               else f"winget install {pkg}")
    return f"sudo apt-get install -y {pkg}  (Fedora: sudo dnf install -y {pkg}; Arch: sudo pacman -S {pkg})"


class Machine:
    """Outside calls, replaceable in tests."""

    def __init__(self, os_name=None, environ=None, repo=None):
        self.os = os_name or {"darwin": "macos"}.get(common.platform(), common.platform())
        self.environ = dict(os.environ if environ is None else environ)
        self.which = shutil.which
        self.repo = Path(repo or ".")
        self.run = _run
        self.connect = _connect
        self.signed_in = None        # callable () -> (bool, how); None = doctor's check

    def is_signed_in(self):
        if self.signed_in:
            return self.signed_in()
        try:
            import doctor             # machine kit; a repository's loopster/engine has no doctor.py
        except ImportError:
            e = self.environ
            if e.get("ANTHROPIC_API_KEY") or e.get("CLAUDE_CODE_OAUTH_TOKEN"):
                return True, "API key / OAuth token in the environment"
            cfg = Path(os.path.expanduser(e.get("CLAUDE_CONFIG_DIR") or "~/.claude"))
            ok = (cfg / ".credentials.json").is_file() or (self.os == "macos" and bool(self.which("security")))
            return ok, (str(cfg / ".credentials.json") if ok else "no credentials found")
        env = doctor.Env(os_name=self.os, environ=self.environ)
        env.which, env.run = self.which, self.run
        claude = self.which(self.environ.get("LOOPSTER_CLAUDE_BIN") or "claude")
        if not claude:
            return False, "claude not found"
        return doctor.Doctor(env).signed_in(claude)


def _run(argv, timeout=20):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        return 127, str(e)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _connect(host, port, timeout=5):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _pkg_installed(m, pkg):
    if m.which(pkg) or m.which({v: k for k, v in PACKAGE_OF.items()}.get(pkg, pkg)):
        return True
    for argv in (["dpkg-query", "-W", "-f=${Status}", pkg], ["rpm", "-q", pkg], ["brew", "list", "--versions", pkg],
                 ["pacman", "-Q", pkg]):
        if m.which(argv[0]):
            rc, out = m.run(argv)
            if rc == 0 and (argv[0] != "dpkg-query" or "install ok installed" in out):
                return True
    return False


def check_item(it, m):
    """{need, ok, detail, fix}; ok None = unknown kind (skipped, never blocks)."""
    k, a, t = it["kind"], it["arg"], it["text"]
    r = {"need": t, "ok": False, "detail": "", "fix": None}
    if k == "cmd":
        p = m.which(a)
        r["ok"], r["detail"] = bool(p), (f"{a} found" if p else f"{a} not found on PATH")
        r["fix"] = None if p else (install_command(PACKAGE_OF.get(a, a), m.os) or f"{a} is not available on {m.os}")
    elif k == "pkg":
        ok = _pkg_installed(m, a)
        r["ok"], r["detail"] = ok, (f"package {a} installed" if ok else f"package {a} not installed")
        r["fix"] = None if ok else (install_command(a, m.os) or f"{a} is not available on {m.os}")
    elif k == "gh":
        if not m.which("gh"):
            r["detail"], r["fix"] = "gh not found", install_command("gh", m.os)
        else:
            rc, out = m.run(["gh", "auth", "status"])
            if rc != 0:
                r["detail"], r["fix"] = "gh is not signed in", "gh auth login"
            elif a and not re.search(r"['\"]" + re.escape(a) + r"['\"]", out):
                r["detail"], r["fix"] = f"gh token has no scope {a}", f"gh auth refresh -s {a}"
            else:
                r["ok"], r["detail"] = True, "gh signed in" + (f" with scope {a}" if a else "")
    elif k in ("docker", "podman"):
        engines = ("docker", "podman") if k == "docker" else ("podman",)
        for e in engines:
            if m.which(e) and m.run([e, "info"])[0] == 0:
                r["ok"], r["detail"] = True, f"{e} answers"
                break
        else:
            found = [e for e in engines if m.which(e)]
            r["detail"] = f"{found[0]} does not answer (is its service running?)" if found else f"{' or '.join(engines)} not found"
            r["fix"] = ("start the container engine (Linux: sudo systemctl start docker)" if found
                        else install_command("podman" if m.os == "linux" else "docker", m.os))
    elif k == "signin":
        ok, how = m.is_signed_in()
        r["ok"], r["detail"] = ok, f"Claude Code {'signed in' if ok else 'not signed in'} ({how})"
        r["fix"] = None if ok else "run `claude`, then /login (unattended machines: claude setup-token)"
    elif k == "host":
        host, _, port = a.rpartition(":") if re.search(r":\d+$", a) else (a, "", "443")
        ok = bool(host) and m.connect(host, int(port))
        r["ok"], r["detail"] = ok, f"{host}:{port} {'reachable' if ok else 'not reachable'}"
        r["fix"] = None if ok else f"check the network, a proxy or a firewall for {host}:{port}"
    elif k == "env":
        ok = bool(m.environ.get(a))
        r["ok"], r["detail"] = ok, f"{a} {'is set' if ok else 'is not set'}"
        r["fix"] = None if ok else f"set {a} in Loopster's environment (loopster/models.conf or the machine's config.env)"
    elif k == "file":
        p = Path(a) if os.path.isabs(a) else m.repo / a
        ok = p.exists()
        r["ok"], r["detail"] = ok, f"{a} {'exists' if ok else 'is missing'}"
        r["fix"] = None if ok else f"provide {a}"
    else:
        r["ok"], r["detail"] = None, f"unknown kind {t!r}: not checked"
    return r


def check(items, m):
    return [check_item(it, m) for it in items]


def unmet(results):
    return [r for r in results if r["ok"] is False]


def summary(results):
    """`bwrap (install: sudo apt-get install -y bubblewrap …), gh:repo (gh auth refresh -s repo)`."""
    return "; ".join(f"{r['need']}: {r['detail']}" + (f" — fix: {r['fix']}" if r["fix"] else "") for r in unmet(results))


def step_needs(tasks_text, sid=None):
    """[(step id, items)] for open steps with needs (only SID when given)."""
    out = []
    for s in common.parse_tasks(tasks_text):
        if s.mark != " " or (sid and s.id != sid):
            continue
        items = of_line(s.line)
        if items:
            out.append((s.id, items))
    return out


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def main(argv=None):
    common.utf8_stdio()
    ap = argparse.ArgumentParser(prog="needs.py", description="Step prerequisites (`needs:`, OWNER-UX § 6d.2).")
    sub = ap.add_subparsers(dest="cmd")
    for name in ("list", "check", "unmet"):
        p = sub.add_parser(name)
        p.add_argument("--tasks")
        p.add_argument("--step")
        p.add_argument("--repo", default=".")
        p.add_argument("--json", action="store_true")
        if name == "check":
            p.add_argument("--needs")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    if not a.cmd:
        ap.print_usage(sys.stderr)
        return 2
    if a.cmd == "check" and a.needs is not None:
        items = parse(a.needs)
    else:
        if not a.tasks or (a.cmd != "list" and not a.step):
            sys.stderr.write(f"needs.py {a.cmd}: needs --tasks" + (" and --step" if a.cmd != "list" else "") + "\n")
            return 2
        try:
            text = _read(a.tasks)
        except OSError as e:
            sys.stderr.write(f"needs.py: cannot read {a.tasks}: {e.strerror}\n")
            return 2
        if a.cmd == "list":
            rows = [{"step": s, "needs": [i["text"] for i in it]} for s, it in step_needs(text, a.step)]
            common.emit(rows, a.json, "\n".join(f"{r['step']}: {', '.join(r['needs'])}" for r in rows))
            return 0
        found = step_needs(text, a.step)
        items = found[0][1] if found else []
    res = check(items, Machine(repo=a.repo))
    if a.cmd == "unmet":
        if unmet(res):
            print("unmet " + summary(res).replace("\n", " "))
        return 1 if unmet(res) else 0
    lines = [f"{'ok' if r['ok'] else ('skip' if r['ok'] is None else 'FAIL'):<4}  need {r['need']}: {r['detail']}"
             + (f"\n      fix: {r['fix']}" if r["fix"] else "") for r in res]
    common.emit(res, a.json, "\n".join(lines) if lines else "needs: nothing to check")
    return 1 if unmet(res) else 0


if __name__ == "__main__":
    sys.exit(main())
