"""Connection check and fault scope (FEATURES § 14.2; S006).

A lost connection never blocks a step: the runner checks the network itself before a step-scope wait counts on the
block clock. Hosts: the Claude API host (host of ANTHROPIC_BASE_URL, else api.anthropic.com; `--api-url` for a rung
on another agent) and the git remote host (upstream remote of the checked-out branch, else origin; none for a local
path or file://). Checks per host: DNS (getaddrinfo, 3 s), then a TCP connect (5 s) with a TLS handshake on 443;
with HTTPS_PROXY set, a CONNECT through the proxy (a 200 counts as reachable). No HTTP request, no credential, at
most 15 s in total. Down = any check fails (the first failure ends the run).

`classify` tells a worker's last 5 lines of output that ended on a Claude CLI network or overload error (the same
pattern as the runners' ENV_FAULT_RE). `scope` reads the `- Fault scope: machine|step` line of a step's last
ENV_FAULT entry (PROGRESS.md or a parallel handoff file); missing = step, another value = step plus one log line.

    python3 -B loopster/engine/connectivity.py check    [--json] [--repo DIR] [--api-url URL] [--host H:P ...]
                                                    [--no-remote] [--cache FILE] [--max-age 60]
    python3 -B loopster/engine/connectivity.py classify --text-file FILE
    python3 -B loopster/engine/connectivity.py scope    --progress FILE --step ID
    python3 -B loopster/engine/connectivity.py kind     --progress FILE --step ID   `owner <what>` | `transient` (4.7)

`check` exits 0 whether the connection is up or down (stdout says which). Exit codes as every engine module
(common.py): 0 ok, 2 usage error, 4 internal error. Tests inject a fake resolver and connector."""
import argparse
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

DEFAULT_API = ("api.anthropic.com", 443)
DNS_TIMEOUT = 3.0
CONNECT_TIMEOUT = 5.0
BUDGET = 15.0
ERROR_MAX = 160

# Same text as ENV_FAULT_RE in kit/lib.sh and kit/win/runner.ps1 (test_connectivity compares them).
CLI_ERROR_PATTERN = ("API Error|ECONNREFUSED|ENOTFOUND|ETIMEDOUT|ECONNRESET|EAI_AGAIN|fetch failed|socket hang up|"
                     "[Oo]verloaded|(HTTP|status|API Error:?) ?5[0-9][0-9]")
CLI_ERROR_RE = re.compile(CLI_ERROR_PATTERN)

SCOPES = ("machine", "step")
ENTRY_RE = re.compile(r"^### (S[0-9a-z]+) [—-] ([A-Z_]+) [—-] ")
ENTRY_END_RE = re.compile(r"^(### |---)")
SCOPE_RE = re.compile(r"^- Fault scope:\s*(.*?)\s*$", re.I)
# OWNER-UX § 6d.1 (4.7 S005): `- Kind: owner — <what the owner must do>` | `- Kind: transient`; `- Owner action: <what>`
KIND_RE = re.compile(r"^- Kind:\s*([A-Za-z_`*]+)\s*(.*?)\s*$", re.I)
ACTION_RE = re.compile(r"^- Owner action:\s*(.*?)\s*$", re.I)
FAULT_KINDS = ("owner", "transient")
SCP_RE = re.compile(r"^(?:[^@/\s]+@)?([^:/\s]+):(?!//)")


# ---------- hosts ----------

def _split(url, default_ports):
    try:
        u = urlsplit(url)
        port = u.port
    except ValueError:
        return None
    if not u.hostname:
        return None
    return u.hostname, port or default_ports.get(u.scheme.lower(), 443)


def api_target(env=None, api_url=""):
    env = os.environ if env is None else env
    url = (api_url or env.get("ANTHROPIC_BASE_URL") or "").strip()
    return (_split(url, {"http": 80, "https": 443}) if url else None) or DEFAULT_API


def remote_target(url):
    """(host, port) of a git remote URL; None for a local path, file:// or nothing."""
    url = (url or "").strip()
    if not url or url.lower().startswith("file:"):
        return None
    if "://" in url:
        return _split(url, {"ssh": 22, "git+ssh": 22, "ssh+git": 22, "https": 443, "http": 80, "git": 9418})
    m = SCP_RE.match(url)
    if m and not url.startswith(("/", ".")) and not re.match(r"^[A-Za-z]:[\\/]", url):
        return m.group(1), 22
    return None


def _git(repo, *args):
    try:
        r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def git_remote_url(repo):
    """URL of the checked-out branch's upstream remote, else origin; "" when there is none."""
    branch = _git(repo, "symbolic-ref", "--quiet", "--short", "HEAD")
    remote = _git(repo, "config", f"branch.{branch}.remote") if branch else ""
    if not remote or remote == ".":
        remote = "origin"
    return _git(repo, "remote", "get-url", remote)


def targets(repo=".", env=None, api_url="", extra=(), remote=True):
    out = [api_target(env, api_url)]
    out += [t for t in extra if t]
    if remote:
        t = remote_target(git_remote_url(repo))
        if t:
            out.append(t)
    seen, uniq = set(), []
    for t in out:
        if t not in seen:
            seen.add(t)
            uniq.append(t)
    return uniq


# ---------- the real network (never used by tests) ----------

def default_resolver(host, port, timeout):
    box = {}

    def run():
        try:
            box["r"] = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except Exception as e:   # noqa: BLE001 — reported as the check's error
            box["e"] = e
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        raise TimeoutError("timed out")
    if "e" in box:
        raise box["e"]


def connect_ok(reply):
    first = (reply or b"").split(b"\r\n", 1)[0].split()
    return len(first) >= 2 and first[0].startswith(b"HTTP/") and first[1] == b"200"


def default_connector(host, port, timeout, tls, proxy):
    if proxy:
        with socket.create_connection(proxy, timeout=timeout) as s:
            s.sendall(f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode("ascii"))
            reply = s.recv(1024)
            if not connect_ok(reply):
                raise OSError("proxy: " + (reply.split(b"\r\n", 1)[0].decode("latin-1") or "no reply"))
        return
    with socket.create_connection((host, port), timeout=timeout) as s:
        if tls:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False          # reachability only: no data is sent, so the certificate
            ctx.verify_mode = ssl.CERT_NONE     # does not matter (a TLS-intercepting proxy still counts as up)
            with ctx.wrap_socket(s, server_hostname=host):
                pass


def proxy_of(env):
    url = (env.get("HTTPS_PROXY") or env.get("https_proxy") or "").strip()
    return _split(url if "://" in url else "http://" + url, {"http": 80, "https": 443}) if url else None


# ---------- the check ----------

def _err(e):
    text = str(e) or type(e).__name__
    if isinstance(e, (socket.timeout, TimeoutError)) and "timed out" not in text:
        text = "timed out"
    return " ".join(text.split())[:ERROR_MAX]


def check(hosts, resolver=None, connector=None, env=None, clock=time.monotonic):
    """{"ok", "kind": "" | "connection", "checks": [{host, check, ok, ms, error}]}; stops at the first failure."""
    resolver = resolver or default_resolver
    connector = connector or default_connector
    env = os.environ if env is None else env
    proxy = proxy_of(env)
    start = clock()
    checks = []

    def run(host, name, fn, limit):
        left = BUDGET - (clock() - start)
        if left <= 0:
            checks.append({"host": host, "check": name, "ok": False, "ms": 0,
                           "error": f"check budget ({BUDGET:g} s) used up"})
            return False
        t0 = clock()
        try:
            fn(min(limit, left))
            checks.append({"host": host, "check": name, "ok": True, "ms": int((clock() - t0) * 1000), "error": ""})
            return True
        except Exception as e:   # noqa: BLE001 — every failure is a "down" with its text
            checks.append({"host": host, "check": name, "ok": False, "ms": int((clock() - t0) * 1000),
                           "error": _err(e)})
            return False

    for host, port in hosts:
        if proxy and port == 443:
            ok = (run(proxy[0], "dns", lambda t: resolver(proxy[0], proxy[1], t), DNS_TIMEOUT)
                  and run(host, "proxy", lambda t: connector(host, port, t, True, proxy), CONNECT_TIMEOUT))
        else:
            tls = port == 443
            ok = (run(host, "dns", lambda t: resolver(host, port, t), DNS_TIMEOUT)
                  and run(host, "tls" if tls else "tcp", lambda t: connector(host, port, t, tls, None),
                          CONNECT_TIMEOUT))
        if not ok:
            return {"ok": False, "kind": "connection", "checks": checks}
    return {"ok": True, "kind": "", "checks": checks}


def summary(result):
    """'<host> <check>: <error>' of the first failing check, '' when the connection is up."""
    for c in result.get("checks", []):
        if not c.get("ok"):
            return f"{c['host']} {c['check']}: {c['error']}"
    return ""


def cached(run, path, max_age=60, now=None):
    """The result in `path` when it is younger than max_age seconds, else run() and store it."""
    now = time.time() if now is None else now
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and 0 <= now - float(data.get("at", -1e18)) < max_age:
            return data["result"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    result = run()
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"at": now, "result": result}, f)
        os.replace(tmp, path)
    except OSError:
        pass
    return result


# ---------- classify and scope ----------

def classify(text):
    """'connection' when one of the last 5 lines holds a Claude CLI network/overload error, else ''."""
    return "connection" if any(CLI_ERROR_RE.search(line) for line in common.last_lines(text or "", 5)) else ""


def fault_scope(text, step):
    """(scope, warning) from the step's last ENV_FAULT entry; warning is the log line for an unknown value."""
    value, inside = None, False
    found = False
    for line in (text or "").splitlines():
        line = line.rstrip("\r")
        m = ENTRY_RE.match(line)
        if m:
            inside = m.group(1) == step and m.group(2) == "ENV_FAULT"
            if inside:
                found, value = True, None
            continue
        if ENTRY_END_RE.match(line):
            inside = False
            continue
        if inside:
            s = SCOPE_RE.match(line)
            if s and value is None:
                value = s.group(1).strip("`* ").lower()
    if not found or not value:
        return "step", ""
    if value in SCOPES:
        return value, ""
    return "step", f'fault scope: unknown value "{value}" for {step}; using step'


def _last_entry(text, step):
    """The lines of STEP's last ENV_FAULT entry (None when it has none)."""
    lines, inside = None, False
    for line in (text or "").splitlines():
        line = line.rstrip("\r")
        m = ENTRY_RE.match(line)
        if m:
            inside = m.group(1) == step and m.group(2) == "ENV_FAULT"
            if inside:
                lines = []
            continue
        if ENTRY_END_RE.match(line):
            inside = False
            continue
        if inside:
            lines.append(line)
    return lines


def fault_kind(text, step):
    """(kind, what, warning) from the step's last ENV_FAULT entry (OWNER-UX § 6d.1): kind `owner` (an action only
    the owner can take: a package that needs sudo, a credential, a sign-in, a licence, hardware, a decision) or
    `transient` (retried with back-off as before). A missing line, a missing entry or `Fault scope: machine` means
    transient (a fault of the whole machine sets no step aside); an unknown value means transient with WARNING (the
    runner's log line). WHAT = the text after the kind or the `- Owner action:` line, one line."""
    lines = _last_entry(text, step)
    if not lines:
        return "transient", "", ""
    value, what, action = None, "", ""
    for line in lines:
        k = KIND_RE.match(line)
        if k and value is None:
            value, what = k.group(1).strip("`* ").lower(), (k.group(2) or "").strip()
            if what.startswith("(") and what.endswith(")"):
                what = what[1:-1]
            what = what.lstrip("—–-:( ").strip()
        a = ACTION_RE.match(line)
        if a and not action:
            action = a.group(1).strip()
    if value is None:
        return "transient", "", ""
    if value not in FAULT_KINDS:
        return "transient", "", f'fault kind: unknown value "{value}" for {step}; using transient'
    if value == "transient" or fault_scope(text, step)[0] == "machine":
        return "transient", "", ""
    what = " ".join((what or action or f"see the ENV_FAULT entry of {step} in loopster/PROGRESS.md").split())
    return "owner", what[:180], ""


# ---------- CLI ----------

class _Usage(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise _Usage(message)


def _hostport(value):
    host, _, port = value.rpartition(":")
    if not host or not port.isdigit() or not 0 < int(port) < 65536:
        raise _Usage(f"--host wants HOST:PORT, got {value!r}")
    return host.strip("[]"), int(port)


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def cmd_check(a):
    hosts = targets(a.repo, api_url=a.api_url, extra=[_hostport(h) for h in a.host], remote=not a.no_remote)

    def run():
        return check(hosts, resolver=default_resolver, connector=default_connector)
    result = cached(run, a.cache, a.max_age) if a.cache else run()
    if a.json:
        print(json.dumps(result))
    else:
        print("ok" if result["ok"] else "down " + summary(result))
    return common.OK


def cmd_classify(a):
    print(classify(_read(a.text_file)))
    return common.OK


def cmd_scope(a):
    scope, warning = fault_scope(_read(a.progress), a.step)
    if warning:
        sys.stderr.write(warning + "\n")
    print(scope)
    return common.OK


def cmd_kind(a):
    kind, what, warning = fault_kind(_read(a.progress), a.step)
    if warning:
        sys.stderr.write(warning + "\n")
    print(f"{kind} {what}".rstrip())
    return common.OK


def main(argv=None):
    common.utf8_stdio()
    p = _Parser(prog="connectivity.py", description="Connection check and fault scope (FEATURES § 14.2).")
    sub = p.add_subparsers(dest="cmd")
    c = sub.add_parser("check", help="DNS + TCP/TLS reachability of the Claude API host and the git remote host")
    c.add_argument("--json", action="store_true")
    c.add_argument("--repo", default=".")
    c.add_argument("--api-url", default="", help="API base URL of the rung's agent (default: ANTHROPIC_BASE_URL)")
    c.add_argument("--host", action="append", default=[], help="another HOST:PORT to check")
    c.add_argument("--no-remote", action="store_true", help="skip the git remote host")
    c.add_argument("--cache", default="", help="result cache file (e.g. loopster/.state/connection.json)")
    c.add_argument("--max-age", type=float, default=60.0)
    k = sub.add_parser("classify", help="'connection' when the worker output ended on a CLI network error")
    k.add_argument("--text-file", required=True)
    s = sub.add_parser("scope", help="machine | step of the step's last ENV_FAULT entry")
    s.add_argument("--progress", required=True)
    s.add_argument("--step", required=True)
    o = sub.add_parser("kind", help="owner <what> | transient of the step's last ENV_FAULT entry (OWNER-UX § 6d.1)")
    o.add_argument("--progress", required=True)
    o.add_argument("--step", required=True)
    try:
        a = p.parse_args(argv)
        if a.cmd not in ("check", "classify", "scope", "kind"):
            raise _Usage("subcommand: check | classify | scope | kind")
        return {"check": cmd_check, "classify": cmd_classify, "scope": cmd_scope, "kind": cmd_kind}[a.cmd](a)
    except _Usage as e:
        sys.stderr.write(f"connectivity.py: {e}\n")
        return common.USAGE
    except Exception as e:   # noqa: BLE001 — § 0.2: a crash is exit 4, never a traceback the runner must parse
        sys.stderr.write(f"connectivity.py: internal error: {e}\n")
        return common.INTERNAL


if __name__ == "__main__":
    sys.exit(main())
