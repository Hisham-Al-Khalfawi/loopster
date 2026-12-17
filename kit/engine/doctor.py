#!/usr/bin/env python3
"""`loopster doctor`: check this machine for what Loopster needs (FEATURES § 8.2).

One line per check, `ok`, `warn` or `FAIL`, and for every `warn`/`FAIL` a `fix:` line for the current OS.
Exit 0 when there is no `FAIL`, 1 otherwise. `--json` prints the same as a list of
{check, status, detail, fix}.

Usage: doctor.py [--json] [--repo <path> …] [--os linux|macos|windows] [--needs <a,b,…>]

--needs runs only the checks of those step prerequisites (the `needs:` tag word, OWNER-UX § 6d.2; engine/needs.py):
one line `need <item>` each, with the per-OS install or fix command; the `loopster-program` skill runs it before handing
a program off. Relative `file:` items are read from the first --repo (else the current folder).

Platforms checked: each `--repo`, the current folder's git top level, and the Loopster folders under
LOOPSTER_WEB_ROOTS. The signed-in check never calls a model: it asks `claude auth status` only when
`claude --help` lists an `auth` command, else it looks for the credentials file, the macOS keychain item,
ANTHROPIC_API_KEY / CLAUDE_CODE_OAUTH_TOKEN or the kit's container token.

Every outside call goes through `Env` (which, run, bind, disk, environ, …) so tests fake the machine.
"""
import argparse
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _p in (str(HERE), str(HERE.parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import aliases  # noqa: E402
import common  # noqa: E402
import signin  # noqa: E402

OK, WARN, FAIL = "ok", "warn", "FAIL"
MIN_GIT = (2, 25)
MIN_PY = (3, 9)
MIN_PWSH = (7, 2)
MIN_CLAUDE = (2, 1, 314)          # same floor as engine/sandbox.py (FEATURES § 1.1)
DEFAULT_PORT = 8765
DEFAULT_MIN_FREE_MB = 2048
CRON_RE = re.compile(r"#\s*(?:loopster|loop-kit) ([0-9a-f]{6}) (/.*?)\s*$")  # names: old (4.x tag until 5.0)
VERSION_RE = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")


def ver(text):
    """First x.y[.z] in TEXT as a tuple of ints, or None."""
    m = VERSION_RE.search(text or "")
    return tuple(int(g) for g in m.groups() if g is not None) if m else None


def vstr(v):
    return ".".join(str(x) for x in v)


def _run(argv, timeout=20, env=None):
    """(returncode, stdout+stderr); (127, reason) when the program cannot start or times out."""
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                           env=env)
    except (OSError, subprocess.SubprocessError) as e:
        return 127, str(e)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _bind(port):
    """True when 127.0.0.1:PORT is free."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def _kit_server(port):
    """True when the process on PORT answers like the kit's own web server."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/platforms", timeout=3) as r:
            return r.headers.get("Server", "").startswith(("loopster-web", "loop-web"))  # names: old (a 4.8 server)
    except Exception:  # noqa: BLE001 — anything else on the port is "not ours"
        return False


def _notify(loop_dir, detail):
    """Send stopped_unexpectedly through the project at loop_dir when its notifications are on and include the
    event. True when it was handed to the notifier."""
    import notify
    n = notify.Notifier(str(loop_dir))
    if n.on() and "stopped_unexpectedly" in n.events():
        n.emit("stopped_unexpectedly", detail=detail)
        return True
    return False


def _capacity():
    import capacity
    return capacity.show()


def _disk_free_mb(path):
    try:
        return shutil.disk_usage(path).free // (1024 * 1024)
    except OSError:
        return None


class Env:
    """The machine as doctor sees it. Tests replace any attribute."""

    def __init__(self, os_name=None, environ=None, kit=None):
        self.os = os_name or {"darwin": "macos"}.get(common.platform(), common.platform())
        self.environ = dict(os.environ if environ is None else environ)
        self.which = shutil.which
        self.run = _run
        self.now = time.time
        self.bind = _bind
        self.kit_server = _kit_server
        self.disk_free_mb = _disk_free_mb
        self.py_version = tuple(sys.version_info[:3])
        self.py_exe = sys.executable or ""
        self.kit = Path(kit) if kit else HERE.parent
        self.platforms = []          # repo roots
        self.crontab = None          # text; None = read it with `crontab -l`
        import os_compat
        self.pid_alive = os_compat.pid_alive
        self.runner_active = lambda loop_dir: os_compat.runner_active(loop_dir, env=self.environ)
        import health
        # health (HEALTH.md § 3): the stale runner / web markers, the machine figures, the machine policy, the
        # one-time stopped_unexpectedly event; tests replace them
        self.runner_state = lambda loop_dir: health.runner_state(str(loop_dir), active=self.runner_active(loop_dir))
        self.web_state = lambda state_dir: health.web_state(str(state_dir))
        self.machine_facts = lambda paths, kit_home: health.machine_facts(paths, kit_home)
        self.policy = health._policy
        self.capacity = _capacity
        self.notify = _notify

    def kit_home(self):
        e = self.environ
        if e.get("LOOPSTER_HOME"):
            return Path(os.path.expanduser(e["LOOPSTER_HOME"]))
        return Path(os.path.expanduser(e.get("CLAUDE_CONFIG_DIR") or "~/.claude")) / "loopster"

    def config_path(self):
        p = self.environ.get("LOOPSTER_CONFIG")
        if p is not None:
            return Path(os.path.expanduser(p)) if p and p != "/dev/null" else None
        return self.kit_home() / "config.env"

    def config(self):
        """(values, problems) of config.env; parsed, never sourced."""
        path = self.config_path()
        vals, bad = {}, []
        if path is None or not path.is_file():
            return vals, bad
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as e:
            return vals, [f"{path}: {e}"]
        for n, raw in enumerate(text.splitlines(), 1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            k, sep, v = line.partition("=")
            if not sep or not re.match(r"^[A-Z][A-Z0-9_]*$", k.strip()):
                bad.append(f"{path.name} line {n}: expected KEY=VALUE")
                continue
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
                v = v[1:-1]
            vals[k.strip()] = v
        return vals, bad

    def setting(self, key, default=None):
        """Machine key: environment > config.env > default."""
        if self.environ.get(key):
            return self.environ[key]
        return self.config()[0].get(key) or default


class Doctor:
    def __init__(self, env):
        self.env = env
        self.results = []

    def add(self, check, status, detail, fix=None):
        """FIX: a string, or {os: line} (the current OS's line is kept)."""
        if isinstance(fix, dict):
            fix = fix.get(self.env.os) or fix.get("any")
        self.results.append({"check": check, "status": status, "detail": detail,
                             "fix": fix if status != OK else None})

    # --- tools ------------------------------------------------------------------------------------------
    def tool_version(self, exe, *args):
        rc, out = self.env.run([exe] + list(args or ["--version"]))
        return ver(out) if rc == 0 else None

    def check_shell(self):
        e = self.env
        if e.os == "windows":
            pwsh = e.which("pwsh")
            v = self.tool_version(pwsh, "-NoProfile", "-Command", "$PSVersionTable.PSVersion.ToString()") \
                if pwsh else None
            if not v or v < MIN_PWSH:
                self.add("shell", FAIL, f"PowerShell {vstr(v) if v else 'not found'} (need ≥ {vstr(MIN_PWSH)})",
                         "winget install Microsoft.PowerShell")
            else:
                self.add("shell", OK, f"PowerShell {vstr(v)}")
            bash = e.which("bash")
            if not bash or "system32" in bash.lower():
                self.add("git bash", FAIL, "Git for Windows bash.exe not found (WSL's bash does not count)",
                         "winget install Git.Git")
            else:
                self.add("git bash", OK, bash)
            return
        bash = e.which("bash")
        if not bash:
            self.add("shell", FAIL, "bash not found",
                     {"linux": "sudo apt install bash", "macos": "brew install bash"})
        else:
            v = self.tool_version(bash)
            self.add("shell", OK, f"{e.os}, bash {vstr(v) if v else '(version unknown)'}")

    def check_git(self):
        git = self.env.which("git")
        v = self.tool_version(git) if git else None
        fix = {"linux": "sudo apt install git", "macos": "brew install git", "windows": "winget install Git.Git"}
        if not git:
            self.add("git", FAIL, "git not found", fix)
        elif not v or v < MIN_GIT:
            self.add("git", FAIL, f"git {vstr(v) if v else '?'} is older than {vstr(MIN_GIT)} (worktrees)", fix)
        else:
            self.add("git", OK, f"git {vstr(v)}")

    def check_python(self):
        e = self.env
        fix = {"linux": "sudo apt install python3", "macos": "brew install python",
               "windows": "winget install Python.Python.3.12"}
        if e.os == "windows" and "windowsapps" in e.py_exe.lower():
            self.add("python", FAIL, f"{e.py_exe} is the Microsoft Store stub, not a real interpreter", fix)
        elif e.py_version < MIN_PY:
            self.add("python", FAIL, f"Python {vstr(e.py_version)} is older than {vstr(MIN_PY)}", fix)
        else:
            self.add("python", OK, f"Python {vstr(e.py_version)}")

    def check_node(self):
        node = self.env.which("node")
        v = self.tool_version(node) if node else None
        if not node:
            self.add("node", WARN, "Node not found (optional: only the web tests need it)",
                     {"linux": "sudo apt install nodejs", "macos": "brew install node",
                      "windows": "winget install OpenJS.NodeJS.LTS"})
        else:
            self.add("node", OK, f"Node {vstr(v) if v else '(version unknown)'}")

    def check_runner_tools(self):
        e = self.env
        if e.os == "windows":
            return
        fix = {"linux": "sudo apt install tmux util-linux coreutils", "macos": "brew install tmux coreutils flock"}
        for tool in ("tmux", "flock", "timeout"):
            found = e.which(tool) or (tool == "timeout" and e.os == "macos" and e.which("gtimeout"))
            if found:
                self.add(tool, OK, found)
            else:
                self.add(tool, FAIL, f"{tool} not found (the runner needs it)", fix)

    # --- Claude Code --------------------------------------------------------------------------------------
    def signed_in(self, claude):
        """(True/False, how) without spending tokens."""
        e = self.env
        rc, helptext = e.run([claude, "--help"])
        if rc == 0 and re.search(r"^\s+auth\b", helptext, re.M):
            rc, out = e.run([claude, "auth", "status"])
            self.auth_text = out
            low = out.lower()
            if rc == 0 and "not logged in" not in low and "not signed in" not in low:
                return True, "claude auth status"
            if rc != 0 and ("not logged in" in low or "not signed in" in low):
                return False, "claude auth status"
        if e.environ.get("ANTHROPIC_API_KEY") or e.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
            return True, "API key / OAuth token in the environment"
        cfg = Path(os.path.expanduser(e.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude"))
        if (cfg / ".credentials.json").is_file():
            return True, str(cfg / ".credentials.json")
        if (e.kit_home() / "secrets" / "claude-token").is_file():
            return True, "the kit's container token"
        if e.os == "macos" and e.which("security"):
            rc, _ = e.run(["security", "find-generic-password", "-s", "Claude Code-credentials"])
            if rc == 0:
                return True, "macOS keychain"
        return False, "no credentials found"

    def check_claude(self):
        e = self.env
        claude = e.which(e.environ.get("LOOPSTER_CLAUDE_BIN") or "claude")
        install = "npm install -g @anthropic-ai/claude-code"
        if not claude:
            self.add("claude code", FAIL, "claude not found", install)
            return
        v = self.tool_version(claude)
        if not v:
            self.add("claude code", WARN, f"{claude}: version unknown", install)
        elif v < MIN_CLAUDE:
            self.add("claude code", FAIL, f"Claude Code {vstr(v)} is older than {vstr(MIN_CLAUDE)}",
                     "claude update")
        else:
            self.add("claude code", OK, f"Claude Code {vstr(v)}")
        self.auth_text = ""
        ok, how = self.signed_in(claude)
        # OWNER-UX § 6d.3 (4.7 S007): warn 3 days before the sign-in expires (when `claude auth status` says when)
        exp = signin.assess(signin.parse_expiry(self.auth_text, int(e.now())), int(e.now())) if ok else None
        if exp and exp["status"] in ("expiring", "expired"):
            self.add("claude sign-in", WARN, exp["detail"], signin.FIX)
        elif exp and exp["status"] == "ok":
            self.add("claude sign-in", OK, f"signed in ({how}); {exp['detail'][len('Claude Code sign-in '):]}")
        elif ok:
            self.add("claude sign-in", OK, f"signed in ({how})")
        else:
            self.add("claude sign-in", FAIL, f"not signed in ({how})", "run `claude`, then /login")

    # --- platforms -----------------------------------------------------------------------------------------
    def platform_values(self, root):
        """({key: value} effective for ROOT's loop, [errors]) through the kit's controls.py."""
        try:
            import controls
            eff, errors = controls.effective(str(platform_dir(root)), with_errors=True)
            return {k: v[0] for k, v in eff.items()}, list(errors)
        except Exception as ex:  # noqa: BLE001 — a broken platform is a finding, not a crash
            return {}, [f"controls: {ex}"]

    def check_platforms(self):
        e = self.env
        kit_v = None
        for p in (e.kit / "VERSION", e.kit.parent / "VERSION"):
            if p.is_file():
                kit_v = p.read_text(encoding="utf-8").strip()
                break
        roots = []
        for r in e.platforms:
            r = str(Path(r).resolve())
            if r not in roots and platform_dir(r).is_dir():
                roots.append(r)
        if not roots:
            self.add("platforms", OK, "no platform found (pass --repo <path> to check one)")
        min_free = None
        tier_roots = []
        for root in roots:
            name = Path(root).name
            lv_path = platform_dir(root) / "KIT_VERSION"
            lv = lv_path.read_text(encoding="utf-8").strip() if lv_path.is_file() else None
            if kit_v and lv and ver(lv) and ver(kit_v) and ver(lv) < ver(kit_v):
                self.add(f"platform {name}", WARN, f"Loopster {lv} is older than the kit {kit_v}",
                         f"loopster update, or install.sh {root}")
            else:
                self.add(f"platform {name}", OK, f"{root}: Loopster {lv or 'unknown'}")
            vals, errors = self.platform_values(root)
            if errors:
                self.add(f"config {name}", FAIL, "; ".join(errors[:3]),
                         f"fix the key in {root}/loopster/models.conf or the overlay (loopster controls show)")
            else:
                self.add(f"config {name}", OK, "models.conf and overlay valid")
            tier_roots.append((root, name, vals))
            self.check_adopt(root, name, vals)
            self.check_sandbox(root, name, vals)
            self.check_disk(root, name, vals)
            min_free = vals.get("LOOPSTER_MIN_FREE_MB", min_free)
            if e.os == "windows":
                self.check_win_paths(root, name)
        self.check_agents()
        for root, name, vals in tier_roots:
            self.check_tiers(root, name, vals)
        self.check_autostart()

    def check_tiers(self, root, name, vals):
        """FEATURES § 21.3–21.4 (S024): a tier of the platform's loopster/tiers.conf whose candidates are all missing
        (no candidate's agent installed: the `agent <name>` rows of check_agents, `claude code` for Claude);
        `pinned` with LOOPSTER_LIMIT_FALLBACK set (the fallback is ignored); a LOOPSTER_LADDER that mixes agents."""
        if (vals.get("LOOPSTER_VENDOR_POLICY") or "") == "pinned" and (vals.get("LOOPSTER_LIMIT_FALLBACK") or "").strip():
            self.add(f"vendor policy {name}", WARN, "LOOPSTER_VENDOR_POLICY=pinned ignores LOOPSTER_LIMIT_FALLBACK "
                     "(a usage limit is waited out)", "unset LOOPSTER_LIMIT_FALLBACK, or choose another LOOPSTER_VENDOR_POLICY")
        others = []
        for r in str(vals.get("LOOPSTER_LADDER") or "").split():
            a = r.split(":", 1)[0] if ":" in r else "claude"
            if a != "claude" and a not in others:
                others.append(a)
        if others:
            self.add(f"ladder {name}", WARN, f"LOOPSTER_LADDER mixes agents ({', '.join(others)})",
                     "move those agents into loopster/tiers.conf (loopster controls tiers set <tier> …) and keep "
                     "LOOPSTER_LADDER for Claude")
        f = platform_dir(root) / "tiers.conf"
        if not f.is_file():
            return
        status = {r["check"]: r["status"] for r in self.results}
        ok = lambda a: status.get("claude code" if a == "claude" else f"agent {a}") == OK  # noqa: E731
        missing = []
        try:
            text = f.read_text(encoding="utf-8")
        except OSError as ex:
            self.add(f"tiers {name}", WARN, f"cannot read tiers.conf: {ex}")
            return
        for line in text.splitlines():
            line = re.sub(r"#.*$", "", line)
            m = re.match(r"^\s*(t[1-6])\s*=(.*)$", line)
            if not m:
                continue
            agents_ = [i.split(":", 1)[0] if ":" in i else "claude" for i in m.group(2).split()]
            if agents_ and not any(ok(a) for a in agents_):
                missing.append(f"{m.group(1)} ({', '.join(dict.fromkeys(agents_))})")
        if missing:
            self.add(f"tiers {name}", WARN, "no installed candidate for " + "; ".join(missing),
                     "install one of those agents, or loopster controls tiers set <tier> <candidates> "
                     "(or reset <tier>)")
        else:
            self.add(f"tiers {name}", OK, "every tier in tiers.conf has an installed candidate")

    def check_adopt(self, root, name, vals):
        """FEATURES § 22.7: what adoption does at ROOT's next program start, from the platform's own adopt.py."""
        check = f"adopt {name}"
        script = platform_dir(root) / "engine" / "adopt.py"
        if not script.is_file():
            self.add(check, OK, "kit older than 4.10 (no adoption)")
            return
        if (vals.get("LOOPSTER_ADOPT") or "on") == "off":
            self.add(check, OK, "off (LOOPSTER_ADOPT=off)")
            return
        rc, out = self.env.run([sys.executable or "python3", "-B", str(script), "plan", "--json",
                                "--repo", str(root)], timeout=60)
        try:
            r = json.loads((out or "").strip().splitlines()[-1]) if rc == 0 else None
        except (ValueError, IndexError):
            r = None
        if not isinstance(r, dict) or "knowledge" not in r or "brief" not in r:
            reason = (out or "").strip().splitlines()[-1][:200] if (out or "").strip() else f"exit {rc}"
            self.add(check, WARN, f"adopt.py failed ({reason})", f"loopster update, or install.sh {root}")
            return
        if r.get("adopt") == "off":
            self.add(check, OK, "off (LOOPSTER_ADOPT=off)")
            return
        k, b = r["knowledge"], r["brief"]
        missing = ", ".join(k.get("missing") or [])
        if k.get("reason") == "ran-before":
            self.add(check, WARN, f"knowledge files still missing after knowledge-files ran (missing: {missing})",
                     "python3 -B loopster/engine/adopt.py knowledge-program --out <file>, "
                     "then loopster/new_program.sh knowledge-files <file>")
            return
        parts = []
        if k.get("needed"):
            parts.append(f"knowledge-files first (missing: {missing})")
        if b.get("needed"):
            parts.append(f"S000b for {r.get('program')} ({b.get('open_steps')} open steps)")
        self.add(check, OK, ("next program start: " + "; ".join(parts)) if parts else "nothing to adopt")

    def check_sandbox(self, root, name, vals):
        mode = vals.get("LOOPSTER_SANDBOX") or "off"
        if mode == "off":
            return
        script = self.env.kit / "engine" / "sandbox.py"
        rc, out = self.env.run([sys.executable or "python3", "-B", str(script), "check", "--json",
                                "--loop-dir", str(platform_dir(root))], timeout=60)
        try:
            r = json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            r = {"ok": rc == 0, "reason": out.strip()[:200]}
        if r.get("ok"):
            self.add(f"sandbox {name}", OK, f"mode {mode}")
        else:
            self.add(f"sandbox {name}", FAIL, f"mode {mode}: {r.get('reason') or 'unavailable'}",
                     "install what the reason names, or set LOOPSTER_SANDBOX=off (loopster sandbox check)")

    def check_disk(self, root, name, vals):
        try:
            need = int(vals.get("LOOPSTER_MIN_FREE_MB") or DEFAULT_MIN_FREE_MB)
        except ValueError:
            need = DEFAULT_MIN_FREE_MB
        free = self.env.disk_free_mb(root)
        if free is None:
            self.add(f"disk {name}", WARN, "free space unknown", "check the volume")
        elif free < need:
            self.add(f"disk {name}", FAIL, f"{free} MB free, need {need} MB (LOOPSTER_MIN_FREE_MB)",
                     "free disk space, or lower LOOPSTER_MIN_FREE_MB")
        else:
            self.add(f"disk {name}", OK, f"{free} MB free")

    def check_win_paths(self, root, name):
        rc, out = self.env.run(["git", "config", "--global", "core.longpaths"])
        if out.strip().lower() != "true":
            self.add("long paths", WARN, "git core.longpaths is off", "git config --global core.longpaths true")
        else:
            self.add("long paths", OK, "git core.longpaths true")
        if len(root) > 200:
            self.add(f"path {name}", WARN, f"repository path is {len(root)} characters (worktrees need ≤ 200)",
                     "move the repository to a shorter path")

    def check_agents(self):
        """Each agents.conf agent: `<bin> --version` through cli.py check; a type qwen section also its base_url and
        whether its key_env variable is set (the name and set / not set only, FEATURES § 20.5). The built-in qwen
        agent without a section is checked when LOOPSTER_LIMIT_FALLBACK names it."""
        e = self.env
        conf = e.kit_home() / "agents.conf"
        fb = re.findall(r"(?:^|\s)qwen:", self.env.setting("LOOPSTER_LIMIT_FALLBACK", "") or "")
        tiered = self.tier_agents()
        if not conf.is_file() and not fb and not tiered:
            return
        import agents
        secs = {}
        if conf.is_file():
            try:
                secs = agents.parse_conf(conf.read_text(encoding="utf-8"))
            except Exception as ex:  # noqa: BLE001
                self.add("agents.conf", FAIL, str(ex), f"fix {conf}")
                return
            self.add("agents.conf", OK, f"{len(secs)} agent(s)")
        names = list(secs) + (["qwen"] if fb and "qwen" not in secs else [])
        names += [n for n in tiered if n not in names]
        for n, sec in secs.items():
            if sec.get("type") == "qwen":
                self.check_qwen_section(n, sec, conf)
        cli = e.kit / "engine" / "agents" / "cli.py"
        for n in names:
            rc, out = e.run([sys.executable or "python3", "-B", str(cli), "check", "--agent", n], timeout=30)
            try:
                r = json.loads(out.strip().splitlines()[-1])
            except (ValueError, IndexError):
                r = {}
            if rc == 0:
                self.add(f"agent {n}", OK, r.get("version") or "installed")
            else:
                self.add(f"agent {n}", WARN, r.get("reason") or "not installed or not signed in",
                         f"install and sign in to the {n} CLI, or remove [{n}] from {conf}")

    def tier_agents(self):
        """Agents other than claude that a platform's loopster/tiers.conf names (FEATURES § 21.6: the planner reads the
        installed agents from `doctor --json`), in first-seen order; [] when no platform has a tiers.conf."""
        out = []
        for root in self.env.platforms:
            f = platform_dir(root) / "tiers.conf"
            if not f.is_file():
                continue
            try:
                text = f.read_text(encoding="utf-8")
            except OSError:
                continue
            for line in text.splitlines():
                line = re.sub(r"#.*$", "", line)
                if "=" not in line:
                    continue
                for item in line.split("=", 1)[1].split():
                    n = item.split(":", 1)[0] if ":" in item else "claude"
                    if n != "claude" and re.match(r"^[a-z][a-z0-9_-]{0,31}$", n) and n not in out:
                        out.append(n)
        return out

    def check_qwen_section(self, n, sec, conf):
        from agents import qwen
        try:
            url = qwen.check_base_url(sec.get("base_url", ""))
        except ValueError as ex:
            self.add(f"agent {n} base_url", FAIL, str(ex), f"fix base_url in [{n}] of {conf}")
        else:
            self.add(f"agent {n} base_url", OK, url or "none (Qwen Code's own sign-in or settings)")
        name = (sec.get("key_env") or "").strip()
        if not name:
            return
        if not qwen.NAME_RE.match(name):
            self.add(f"agent {n} key", FAIL, "key_env is not a variable name",
                     f"key_env = the NAME of the variable that holds the key, in [{n}] of {conf}")
        elif self.env.environ.get(name):
            self.add(f"agent {n} key", OK, f"{name} set")
        else:
            self.add(f"agent {n} key", WARN, f"{name} not set",
                     f"set {name} in the environment the runner starts from")

    def check_autostart(self):
        e = self.env
        if e.os == "windows":
            return
        text = e.crontab
        if text is None:
            if not e.which("crontab"):
                return
            rc, text = e.run(["crontab", "-l"])
            if rc != 0:
                return
        for line in text.splitlines():
            m = CRON_RE.search(line)
            if m and not Path(m.group(2)).is_dir():
                self.add("autostart", WARN, f"autostart entry points to missing folder {m.group(2)}",
                         "crontab -e and delete the line (or loopster/autostart.sh disable in the moved repo)")

    # --- machine files -------------------------------------------------------------------------------------
    def check_config(self):
        vals, bad = self.env.config()
        path = self.env.config_path()
        if bad:
            self.add("config.env", FAIL, "; ".join(bad[:3]), f"edit {path}")
        elif path and path.is_file():
            self.add("config.env", OK, str(path))

    def check_port(self):
        raw = self.env.setting("LOOPSTER_WEB_PORT", str(DEFAULT_PORT))
        try:
            port = int(raw)
        except ValueError:
            self.add("web port", FAIL, f"LOOPSTER_WEB_PORT={raw!r} is not a number", "set LOOPSTER_WEB_PORT in config.env")
            return
        if self.env.bind(port):
            self.add("web port", OK, f"{port} free")
        elif self.env.kit_server(port):
            self.add("web port", OK, f"{port} held by the kit's own web server")
        else:
            self.add("web port", WARN, f"{port} is used by another program",
                     "set LOOPSTER_WEB_PORT to a free port in config.env")

    def check_secret_files(self):
        e = self.env
        home = e.kit_home()
        web_state = Path(os.path.expanduser(e.setting("LOOPSTER_WEB_STATE") or str(home / "web" / "state")))
        for p in (home / "notify.env", home / "hosts.conf", web_state / "token"):
            if not p.is_file():
                continue
            if e.os == "windows":
                continue  # ACLs: written by the kit with icacls; no portable read here
            mode = stat.S_IMODE(p.stat().st_mode)
            if mode & 0o077:
                self.add(f"secret {p.name}", FAIL, f"{p} has mode {mode:o} (others can read it)", f"chmod 600 {p}")
            else:
                self.add(f"secret {p.name}", OK, f"{p} mode {mode:o}")

    # --- T3 machine files (FEATURES § 12.11): read only; paths and modes printed, never contents ------
    def _roots(self):
        roots = []
        for r in self.env.platforms:
            r = str(Path(r).resolve())
            if r not in roots and platform_dir(r).is_dir():
                roots.append(r)
        return roots

    def check_t3(self):
        e = self.env
        home = e.kit_home()
        web_state = Path(os.path.expanduser(e.setting("LOOPSTER_WEB_STATE") or str(home / "web" / "state")))
        roots = self._roots()
        # accounts.conf: parsed with the kit's own reader, each CLAUDE_CONFIG_DIR must exist
        conf = home / "accounts.conf"
        if conf.is_file():
            try:
                import accounts
                r = accounts.read(conf, env=e.environ)
                errs = r["errors"]
            except Exception as ex:  # noqa: BLE001 — AccountsError or a broken file: a finding
                errs = [str(ex)]
            if errs:
                self.add("t3 accounts.conf", WARN, "; ".join(errs[:3]),
                         f"edit {conf} (loopster accounts list shows the accounts; each config_dir must exist)")
            else:
                self.add("t3 accounts.conf", OK, f"{len(r['accounts']) - 1} extra account(s)")
                # each extra account (§ 20.3): folder or key variable set; names only, never a value
                for a in r["accounts"][1:]:
                    agent = a.get("agent") or "claude"
                    if accounts.set_up(a, env=e.environ):
                        self.add(f"t3 account {a['label']}", OK, f"{agent}: set up")
                    elif a.get("key_env"):
                        self.add(f"t3 account {a['label']}", WARN, f"{agent}: variable {a['key_env']} is not set",
                                 f"set {a['key_env']} in the runner's environment")
                    else:
                        self.add(f"t3 account {a['label']}", WARN, f"{agent}: no folder and no key variable",
                                 f"loopster accounts add {a['label']} <dir> --agent {agent}")
        else:
            self.add("t3 accounts.conf", OK, "absent (accounts not used)")
        # tokens.json (FEATURES § 13.2): parsed with the kit's own reader; never a hash or a secret printed
        tok = home / "tokens.json"
        if tok.is_file():
            try:
                import tokens
                items = tokens.parse(tok.read_bytes())
                active = sum(1 for it in items if tokens.state(it, time.time()) == "active")
                self.add("t3 tokens.json", OK, f"{active} active scoped token(s)")
            except Exception as ex:  # noqa: BLE001 — CorruptError or an unreadable file: a finding
                self.add("t3 tokens.json", WARN, f"{tok}: {ex}; every scoped token is refused",
                         "loopster token revoke-all (moves the file aside and starts an empty store)")
        else:
            self.add("t3 tokens.json", OK, "absent (no scoped tokens)")
        # owner-only modes: 0600 files, 0700 folders
        if e.os == "windows":
            self.add("t3 modes", OK, "mode test skipped on Windows (the kit sets owner-only ACLs with icacls)")
        else:
            paths = [home / "accounts.conf", home / "cloud-sessions.json", home / "scheduler", home / "tokens.json",
                     home / "tokens.lock", web_state / "tokens.log"]
            hooks = web_state / "hooks"
            if hooks.is_dir():
                paths += sorted(hooks.glob("*.secret"))
            chan = web_state / "channels"
            paths.append(chan)
            if chan.is_dir():
                paths += sorted(chan.iterdir())
            sched = home / "scheduler"
            if sched.is_dir():
                paths += sorted(x for x in sched.iterdir() if x.is_file())
            for root in roots:
                state = platform_dir(root) / ".state"
                paths += [state / "schedule.json", state / "chat.jsonl"]
            bad = 0
            for p in paths:
                try:
                    st = p.lstat()
                except OSError:
                    continue
                if stat.S_ISLNK(st.st_mode):
                    continue
                folder = stat.S_ISDIR(st.st_mode)
                mode = stat.S_IMODE(st.st_mode)
                if mode & 0o077:
                    bad += 1
                    self.add(f"t3 mode {p.name}", WARN, f"{p} has mode {mode:o} (others can read it)",
                             f"chmod {'700' if folder else '600'} {p}")
            if not bad:
                self.add("t3 modes", OK, "owner-only (or absent: feature not used)")
        # machine scheduler: a pid file that names a dead process is stale
        pidf = home / "scheduler" / "pid"
        running = False
        if pidf.is_file():
            try:
                pid = int(re.search(r"[0-9]+", pidf.read_text(encoding="utf-8")).group(0))
            except (OSError, AttributeError, ValueError):
                pid = None
            running = pid is not None and e.pid_alive(pid)
            if running:
                self.add("t3 scheduler", OK, f"running (pid {pid})")
            else:
                self.add("t3 scheduler", WARN, f"{pidf} names no live process (stale)",
                         "loopster scheduler stop (clears it), then loopster scheduler start if rules wait")
        else:
            self.add("t3 scheduler", OK, "not running")
        # a stopped platform's pending start rule needs the machine scheduler
        import scheduled
        for root in roots:
            name = Path(root).name
            sj = platform_dir(root) / ".state" / "schedule.json"
            if not sj.is_file():
                continue
            try:
                rules = scheduled.read(platform_dir(root))["rules"]
            except Exception as ex:  # noqa: BLE001
                self.add(f"t3 schedule {name}", WARN, str(ex), f"loopster schedule list --project {root}")
                continue
            pend = [r for r in rules if r.get("state") == "pending" and r.get("kind") in scheduled.START_KINDS]
            if pend and not running and not e.runner_active(platform_dir(root)):
                self.add(f"t3 schedule {name}", WARN,
                         f"{len(pend)} pending start rule(s) on a stopped platform, and the machine scheduler is "
                         "not running", "loopster scheduler start")
            else:
                self.add(f"t3 schedule {name}", OK, f"{len(pend)} pending start rule(s)")

    def check_desktop(self):
        e = self.env
        vals = {}
        for k in ("LOOPSTER_NOTIFY", "LOOPSTER_NOTIFY_CHANNELS"):
            vals[k] = e.environ.get(k) or e.config()[0].get(k, "")
        if vals["LOOPSTER_NOTIFY"] != "on" or "desktop" not in vals["LOOPSTER_NOTIFY_CHANNELS"].replace(",", " ").split():
            return
        if e.os == "linux" and not (e.environ.get("DBUS_SESSION_BUS_ADDRESS") and e.which("notify-send")):
            self.add("desktop notifications", WARN, "no session bus or notify-send",
                     "use another channel (ntfy, telegram, email, webhook)")
        else:
            self.add("desktop notifications", OK, "desktop session found")

    # --- health (HEALTH.md § 3, § 6): unexpected stops and machine load ------------------------------------
    def _send_once(self, st, loop_dirs, detail):
        """The event for this stop, once: notified= is written first, so a second run never sends it again."""
        if st.get("notified"):
            return
        import health
        health.mark_notified(st["path"], self.env.now())
        for d in loop_dirs:
            try:
                if self.env.notify(d, detail):
                    return
            except Exception:  # noqa: BLE001 — a notification never breaks the doctor
                continue

    def check_health(self):
        import health
        e = self.env
        roots = self._roots()
        for root in roots:
            st = e.runner_state(platform_dir(root))
            if not st:
                continue
            self.add(f"runner {Path(root).name}", WARN, health.doctor_runner_detail(st),
                     f"start it again: {platform_dir(root) / ('start.ps1' if e.os == 'windows' else 'start.sh')}")
            self._send_once(st, [platform_dir(root)], health.doctor_event_detail(st, "runner"))
        home = e.kit_home()
        web_state = Path(os.path.expanduser(e.setting("LOOPSTER_WEB_STATE") or str(home / "web" / "state")))
        st = e.web_state(web_state) if web_state.is_dir() else None
        if st:
            self.add("web dashboard", WARN, health.doctor_runner_detail(st), "start it again: loopster web")
            self._send_once(st, [platform_dir(r) for r in sorted(roots, key=lambda r: Path(r).name)],
                            health.doctor_event_detail(st, "web"))
        facts = e.machine_facts(roots or [os.getcwd()], str(home))
        parts = health.exceeded(facts, e.policy())[1]
        if parts:
            self.add("machine", WARN, "very busy: " + ", ".join(parts),
                     "close programs you do not need, or lower the machine policy's most steps at once")
        else:
            self.add("machine", OK, health.summary_line(facts))

    def check_capacity(self):
        """CAPACITY.md § 7.5: how many steps fit now; no row when every known project runs one at a time."""
        import capacity
        settings = [self.platform_values(r)[0].get("LOOPSTER_PARALLEL") for r in self._roots()]
        if settings and not any(capacity.side_by_side(s) for s in settings):
            return
        ok, detail, fix = capacity.doctor_row(self.env.capacity())
        self.add("parallel steps", OK if ok else WARN, detail, fix)

    def run_all(self):
        for f in (self.check_shell, self.check_git, self.check_python, self.check_node, self.check_runner_tools,
                  self.check_claude, self.check_config, self.check_platforms, self.check_port,
                  self.check_secret_files, self.check_t3, self.check_desktop, self.check_health,
                  self.check_capacity):
            try:
                f()
            except Exception as ex:  # noqa: BLE001 — one broken check never hides the others
                self.add(f.__name__[6:], WARN, f"check crashed: {ex}", "report this as a kit bug")
        return self.results


def exit_code(results):
    return 1 if any(r["status"] == FAIL for r in results) else 0


def render(results):
    lines = []
    for r in results:
        lines.append(f"{r['status']:<4}  {r['check']}: {r['detail']}")
        if r["fix"]:
            lines.append(f"      fix: {r['fix']}")
    fails = sum(r["status"] == FAIL for r in results)
    warns = sum(r["status"] == WARN for r in results)
    lines.append(f"doctor: {fails} FAIL, {warns} warn, {len(results)} checks")
    return "\n".join(lines)


def platform_dir(root):
    """The installed folder of the platform at ROOT: `<root>/loopster`, or its 4.x folder until it migrates
    (RENAME.md § 5; doctor then warns that its Loopster is older than the kit)."""
    return Path(root) / (aliases.platform_folder(root, ps1=True) or "loopster")


def discover(env, repos):
    """Repo roots: --repo values, the current git top level, and loop folders under LOOPSTER_WEB_ROOTS."""
    out = list(repos)
    rc, top = env.run(["git", "rev-parse", "--show-toplevel"])
    if rc == 0 and top.strip():
        out.append(top.strip().splitlines()[0])
    roots = env.setting("LOOPSTER_WEB_ROOTS") or ""
    out.extend(aliases.scan_roots([os.path.expanduser(b) for b in roots.split(os.pathsep) if b]))
    return out


def main(argv=None):
    common.utf8_stdio()
    ap = argparse.ArgumentParser(prog="loopster doctor", description=__doc__.split("\n\n")[0])
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--repo", action="append", default=[], help="a platform to check (repeatable)")
    ap.add_argument("--os", choices=("linux", "macos", "windows"), help=argparse.SUPPRESS)
    ap.add_argument("--needs", help="check only these step prerequisites (comma-separated `needs:` items)")
    a = ap.parse_args(argv)
    if a.needs is not None:
        import needs
        m = needs.Machine(os_name=a.os, repo=(a.repo or ["."])[0])
        results = [{"check": "need " + r["need"], "status": {True: OK, False: FAIL, None: WARN}[r["ok"]],
                    "detail": r["detail"], "fix": r["fix"] if r["ok"] is not True else None}
                   for r in needs.check(needs.parse(a.needs), m)]
        print(json.dumps(results, indent=1) if a.json else render(results))
        return exit_code(results)
    env = Env(os_name=a.os)
    env.platforms = discover(env, a.repo)
    results = Doctor(env).run_all()
    print(json.dumps(results, indent=1) if a.json else render(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
