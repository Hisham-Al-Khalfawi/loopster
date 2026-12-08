#!/usr/bin/env python3
"""Machine scheduler (FEATURES § 12.6): fires the start kinds of scheduled controls (resume-at, start-at,
resume-after) for platforms whose runner is not active. Pause and stop rules are the runner's own.

One instance per machine: lock <kit home>/scheduler/lock (held for the scheduler's life, so a dead holder frees
it), pid file <kit home>/scheduler/pid (first integer = pid; scheduled.scheduler_running reads it), log
<kit home>/scheduler/scheduler.log (1 MB, one rotation). Which platforms: <kit home>/scheduler/platforms, one
root per line (`schedule add` adds its root; the scheduler drops a root with no pending rule or no loopster/ left).

Every 30 s, and at the exact time of the next time rule, for each listed platform with a due start-kind rule
and no active runner (the 3.x lock check), it runs that platform's own `loopster/controls.py schedule due --fire
--start-only`, which moves the rule pending -> fired once under the platform's schedule lock and calls its
loopster/start.sh (Windows start.ps1). It never starts a second runner: it checks first, the platform's code checks
again under its lock, and start.sh refuses a second runner itself.

Linux and macOS: it runs in the tmux session `loop-sched`. Windows: a hidden detached background process.
Start at boot or logon is opt-in (`boot on`): a crontab @reboot line or a Task Scheduler logon task in the
kit's task path. Nothing starts the scheduler unasked.

CLI: loopster scheduler start|stop|status [--json]|boot on|off (`run` is the scheduler itself). Stdlib only.
"""
import sys

sys.dont_write_bytecode = True

import argparse  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import shlex  # noqa: E402
import shutil  # noqa: E402
import signal  # noqa: E402
import subprocess  # noqa: E402
import time  # noqa: E402
from datetime import datetime, timezone  # noqa: E402
from pathlib import Path  # noqa: E402

HERE = Path(__file__).resolve().parent
for _p in (str(HERE.parent), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import config  # noqa: E402
import os_compat  # noqa: E402
import scheduled  # noqa: E402

WINDOWS = os_compat.IS_WINDOWS
SESSION = "loop-sched"
TASK_NAME = "scheduler"
# The 4.x names (RENAME.md 6.2 item 6), read and removed until 5.0.
OLD_TASK_PATH, OLD_TASK_NAME = "\\loop-kit\\", "loop-sched"  # names: old
OLD_CRON_TAG = "# loop-kit scheduler"  # names: old
TICK = 30
LOG_MAX = 1 << 20
FIRE_TIMEOUT = scheduled.START_TIMEOUT + 30
START_WAIT = 8
CRON_TAG = "# loopster scheduler"
CRON_BAD = ("'", "%", "\n")
ENV_KEYS = ("LOOPSTER_HOME", "CLAUDE_CONFIG_DIR", "LOOPSTER_CONFIG", "LOOPSTER_TZ", "LOOPSTER_WEB_ROOTS", "PATH", "HOME")
DEVNULL = subprocess.DEVNULL
_logged_errors = set()


class BootError(Exception):
    def __init__(self, msg, code=1):
        super().__init__(msg)
        self.code = code


# ---------------------------------------------------------------- files

def sdir():
    return scheduled.scheduler_dir()


def _ensure_dir():
    return os_compat.private_dir(sdir())   # 0700; Windows: owner-only ACL


def _write_private(path, text):
    tmp = path.with_name("." + path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os_compat.O_BINARY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        os_compat.private_file(f.fileno())
        f.write(text)
    os_compat.replace(tmp, path)


def log(msg, now=None):
    """One line in scheduler.log (UTC time); at 1 MB the log moves to scheduler.log.1 (one rotation)."""
    d = _ensure_dir()
    p = d / "scheduler.log"
    try:
        if p.stat().st_size > LOG_MAX:
            os_compat.replace(p, d / "scheduler.log.1")
    except OSError:
        pass
    t = datetime.fromtimestamp(time.time() if now is None else now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os_compat.O_BINARY, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8", newline="\n") as f:
            f.write(f"{t} {msg}\n")
    except OSError:
        pass


def read_platforms():
    try:
        text = (sdir() / "platforms").read_text(encoding="utf-8")
    except OSError:
        return []
    out = []
    for x in text.splitlines():
        x = x.strip()
        if x and x not in out:
            out.append(x)
    return out


def pending_rules(root):
    """The pending rules of the platform at ROOT, or None when it has no loopster/ left (a broken file raises)."""
    if not scheduled.is_platform(root):
        return None
    return [r for r in scheduled.read(Path(root) / "loopster")["rules"] if r.get("state") == "pending"]


def drop_platforms(gone):
    """Drop the roots in GONE from the platforms list, under its lock; a root that got a pending rule meanwhile
    (`schedule add` writes the rule first, then the list) stays. Returns the roots dropped."""
    if not gone:
        return []
    d = _ensure_dir()
    with os_compat.lock(d / "platforms.lock"):
        lines = read_platforms()
        drop = []
        for root in lines:
            if root not in gone:
                continue
            try:
                if pending_rules(root):
                    continue
            except Exception:  # noqa: BLE001  (broken file: keep the root)
                continue
            drop.append(root)
        if drop:
            keep = [x for x in lines if x not in drop]
            _write_private(d / "platforms", "".join(x + "\n" for x in keep))
    return drop


# ---------------------------------------------------------------- one pass

def runner_active(root):
    """The 3.x check: a runner holds loopster/.lock (or the .lock.d pid on a machine without flock)."""
    return os_compat.runner_active(Path(root) / "loopster")


def fire_platform(root, now):
    """Run the platform's own `controls.py schedule due --fire --start-only`; returns its log lines."""
    loop_dir = Path(root) / "loopster"
    name = scheduled.platform_id(root)
    ctl = loop_dir / "controls.py"
    if not ctl.is_file() or not (loop_dir / "engine" / "scheduled.py").is_file():
        return [f"{name}: cannot fire: its Loopster has no scheduled controls (upgrade it)"]
    env = dict(os.environ, LOOPSTER_CONTROLS_ACTOR="scheduler", GIT_OPTIONAL_LOCKS="0")
    env.pop("LOOPSTER_CONTROLS_SRC", None)
    kw = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if WINDOWS else {}
    argv = [sys.executable or "python3", "-B", str(ctl), "schedule", "due", "--fire", "--start-only",
            "--now", str(int(now)), "--json"]
    try:
        r = subprocess.run(argv, cwd=root, env=env, stdin=DEVNULL, capture_output=True, text=True,
                           errors="replace", timeout=FIRE_TIMEOUT, **kw)
    except subprocess.TimeoutExpired:
        return [f"{name}: controls.py timed out after {FIRE_TIMEOUT} s"]
    except OSError as e:
        return [f"{name}: cannot run controls.py: {e}"]
    if r.returncode != 0:
        first = ((r.stderr or "").strip().splitlines() or [""])[0][:200]
        return [f"{name}: controls.py exit {r.returncode}: {first}"]
    try:
        rows = json.loads(r.stdout or "[]")
        lines = [str(x.get("line", "")) for x in rows if isinstance(x, dict)]
    except ValueError:
        lines = (r.stdout or "").strip().splitlines()
    return [f"{name}: {ln}" for ln in lines if ln]


def tick(now, fire=None, active=None):
    """One pass at NOW (epoch seconds): fire the due start rules of stopped platforms, drop finished roots.
    Returns the lines it logged for fired rules."""
    fire = fire or fire_platform
    active = active or runner_active
    lines, gone = [], {}
    for root in read_platforms():
        try:
            rules = pending_rules(root)
        except Exception as e:  # noqa: BLE001  (one broken platform never stops the others)
            msg = f"{root}: {e}"
            if msg not in _logged_errors:
                _logged_errors.add(msg)
                log(msg, now)
            continue
        if rules is None:
            gone[root] = "no loopster/ left"
            continue
        if not rules:
            gone[root] = "no pending rule"
            continue
        start = [r for r in rules if r.get("kind") in scheduled.START_KINDS]
        if not start:
            continue
        loop_dir = Path(root) / "loopster"
        try:
            todo = scheduled.due(now, {"rules": start, "facts": scheduled.rule_facts(loop_dir, start),
                                       "kinds": scheduled.START_KINDS})
        except Exception as e:  # noqa: BLE001
            log(f"{root}: {e}", now)
            continue
        if not todo or active(root):
            continue                    # nothing due, or the runner fires its own rules
        out = fire(root, now)
        for ln in out:
            log(ln, now)
        lines += out
    for root in drop_platforms(gone):
        log(f"dropped {root}: {gone[root]}", now)
    return lines


def next_wait(now):
    """Seconds until the next pass: TICK, or less when a start rule's time comes sooner (at least 1 s)."""
    nxt = None
    for root in read_platforms():
        try:
            rules = pending_rules(root) or []
        except Exception:  # noqa: BLE001
            continue
        for r in rules:
            at = r.get("at")
            if r.get("kind") in scheduled.START_KINDS and isinstance(at, int) and at > now:
                nxt = at if nxt is None else min(nxt, at)
    return TICK if nxt is None else max(1, min(TICK, nxt - now))


# ---------------------------------------------------------------- the scheduler process

def running_pid():
    """The scheduler's pid when its pid file names a live process that holds the lock, else None."""
    try:
        text = (sdir() / "pid").read_text(encoding="utf-8")
        pid = int(re.search(r"[0-9]+", text).group(0))
    except (OSError, AttributeError, ValueError):
        return None
    if not os_compat.pid_alive(pid) or not os_compat.lock_probe(sdir() / "lock"):
        return None
    return pid


def run(clock=time.time, sleep=time.sleep, max_ticks=None):
    """The scheduler loop. Returns 1 at once when another instance holds the lock."""
    d = _ensure_dir()
    lk = os_compat.lock(d / "lock", wait=0)
    lk.__enter__()
    if not lk.ok:
        lk.__exit__(None, None, None)
        pid = running_pid()
        print("The machine scheduler is already running" + (f" (pid {pid})" if pid else "") + ".")
        return 1
    pidf = d / "pid"
    try:
        _write_private(pidf, f"{os.getpid()}\n")
        log(f"scheduler started (pid {os.getpid()})", clock())
        n = 0
        while True:
            now = int(clock())
            try:
                tick(now)
            except Exception as e:  # noqa: BLE001  (a pass that fails is logged; the next one runs)
                log(f"pass failed: {e}", now)
            n += 1
            if max_ticks is not None and n >= max_ticks:
                break
            sleep(next_wait(now))
    finally:
        try:
            if pidf.read_text(encoding="utf-8").split()[0] == str(os.getpid()):
                pidf.unlink()
        except (OSError, IndexError):
            pass
        log("scheduler stopped", clock())
        lk.__exit__(None, None, None)
    return 0


def _tmux():
    return shutil.which("tmux")


def _tmux_has(tmux):
    try:
        return subprocess.run([tmux, "has-session", "-t", "=" + SESSION], capture_output=True, timeout=10,
                              stdin=DEVNULL).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _pythonw():
    exe = Path(sys.executable)
    w = exe.with_name("pythonw" + exe.suffix)
    return str(w) if w.is_file() else str(exe)


def cmd_start():
    pid = running_pid()
    if pid:
        print(f"The machine scheduler is already running (pid {pid}).")
        return 0
    d = _ensure_dir()
    script = str(HERE / "scheduler.py")
    if WINDOWS:
        flags = 0
        for f in ("DETACHED_PROCESS", "CREATE_NEW_PROCESS_GROUP", "CREATE_NO_WINDOW"):
            flags |= getattr(subprocess, f, 0)
        try:
            subprocess.Popen([_pythonw(), "-B", script, "run"], cwd=str(d), stdin=DEVNULL, stdout=DEVNULL,
                             stderr=DEVNULL, creationflags=flags, close_fds=True)
        except OSError as e:
            print(f"scheduler: cannot start the background process: {e}")
            return 1
    else:
        tmux = _tmux()
        if not tmux:
            print("scheduler: tmux is missing, and the scheduler runs in a tmux session (as the runner does). "
                  "Install tmux, then run `loopster scheduler start` again.")
            return 1
        if _tmux_has(tmux):             # a leftover session whose scheduler is gone
            subprocess.run([tmux, "kill-session", "-t", "=" + SESSION], capture_output=True, timeout=10,
                           stdin=DEVNULL)
        env = " ".join(shlex.quote(f"{k}={os.environ[k]}") for k in ENV_KEYS if os.environ.get(k))
        cmd = f"exec env {env} {shlex.quote(sys.executable)} -B {shlex.quote(script)} run"
        try:
            r = subprocess.run([tmux, "new-session", "-d", "-s", SESSION, "-c", str(d), cmd], capture_output=True,
                               text=True, timeout=15, stdin=DEVNULL)
        except (OSError, subprocess.SubprocessError) as e:
            print(f"scheduler: tmux could not start the session: {e}")
            return 1
        if r.returncode != 0:
            print("scheduler: tmux could not start the session: " + ((r.stderr or "").strip().splitlines() or [""])[0])
            return 1
    deadline = time.time() + START_WAIT
    while time.time() < deadline:
        pid = running_pid()
        if pid:
            where = f"tmux session {SESSION}" if not WINDOWS else "a hidden background process"
            print(f"The machine scheduler is running (pid {pid}, {where}). Log: {d / 'scheduler.log'}")
            return 0
        time.sleep(0.2)
    print(f"scheduler: it did not start; see {d / 'scheduler.log'}")
    return 1


def cmd_stop():
    d = sdir()
    pid = running_pid()
    tmux = None if WINDOWS else _tmux()
    has = bool(tmux) and _tmux_has(tmux)
    if pid is None and not has:
        try:
            (d / "pid").unlink()
        except OSError:
            pass
        print("The machine scheduler is not running.")
        return 0
    if pid:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
        deadline = time.time() + 5
        while os_compat.pid_alive(pid) and time.time() < deadline:
            time.sleep(0.1)
        if os_compat.pid_alive(pid) and not WINDOWS:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    if has:
        subprocess.run([tmux, "kill-session", "-t", "=" + SESSION], capture_output=True, timeout=10, stdin=DEVNULL)
    try:
        (d / "pid").unlink()
    except OSError:
        pass
    print("The machine scheduler stopped.")
    return 0


# ---------------------------------------------------------------- start at boot or logon

def _crontab():
    return os.environ.get("LOOPSTER_CRONTAB_BIN") or "crontab"


def _cron_read():
    try:
        r = subprocess.run([_crontab(), "-l"], capture_output=True, text=True, timeout=15, stdin=DEVNULL)
    except (OSError, subprocess.SubprocessError):
        raise BootError("no `crontab` command on this machine, so the scheduler cannot start at boot", 3) from None
    if r.returncode != 0:
        if "no crontab" in (r.stderr or "").lower():
            return []
        raise BootError("cannot read the crontab: " + ((r.stderr or "").strip().splitlines() or [""])[0])
    return r.stdout.splitlines()


def _cron_write(lines):
    d = _ensure_dir()
    tmp = d / ".crontab.tmp"
    _write_private(tmp, "".join(x + "\n" for x in lines))
    try:
        r = subprocess.run([_crontab(), str(tmp)], capture_output=True, text=True, timeout=15, stdin=DEVNULL)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    if r.returncode != 0:
        raise BootError("cannot write the crontab: " + ((r.stderr or "").strip().splitlines() or [""])[0])


def cron_line():
    home, script, py = str(config.kit_home()), str(HERE / "scheduler.py"), sys.executable
    for v in (home, script, py):
        if any(c in v for c in CRON_BAD):
            raise BootError(f"refusing {v}: a path with ', % or a newline cannot be used in a crontab line "
                            "(cron turns % into a newline). Move it to a plain path.", 2)
    env = f"LOOPSTER_HOME='{home}' " if os.environ.get("LOOPSTER_HOME") else ""
    path = os.environ.get("PATH", "")
    if path and not any(c in path for c in CRON_BAD):
        env = f"PATH='{path}' " + env
    return f"@reboot sleep 60 && {env}'{py}' -B '{script}' start >/dev/null 2>&1 {CRON_TAG}"


def _ps(s):
    return "'" + str(s).replace("'", "''") + "'"


def task_script(on, python=None, script=None):
    """The PowerShell that registers (on) or removes (off) the logon task \\loopster\\scheduler; both remove the 4.x
    task \\loop-kit\\loop-sched (names: old)."""
    tp, tn = _ps(os_compat.TASK_PATH), _ps(TASK_NAME)
    drop_old = (f"Get-ScheduledTask -TaskPath {_ps(OLD_TASK_PATH)} -TaskName {_ps(OLD_TASK_NAME)} -ErrorAction "
                "SilentlyContinue | Unregister-ScheduledTask -Confirm:$false -ErrorAction Stop; ")
    if not on:
        return (f"Import-Module ScheduledTasks -ErrorAction Stop; {drop_old}Get-ScheduledTask -TaskPath {tp} "
                f"-TaskName {tn} -ErrorAction SilentlyContinue | Unregister-ScheduledTask -Confirm:$false -ErrorAction Stop")
    python = python or _pythonw()
    script = script or str(HERE / "scheduler.py")
    args = f'-B "{script}"'
    if os.environ.get("LOOPSTER_HOME"):
        args += f' --home "{config.kit_home()}"'
    args += " start"
    return ("Import-Module ScheduledTasks -ErrorAction Stop; "
            f"$a = New-ScheduledTaskAction -Execute {_ps(python)} -Argument {_ps(args)}; "
            "$u = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name; "
            "$t = New-ScheduledTaskTrigger -AtLogOn -User $u; "
            "$s = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable "
            "-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 5); "
            "$p = New-ScheduledTaskPrincipal -UserId $u -LogonType Interactive -RunLevel Limited; "
            f"[void](Register-ScheduledTask -TaskPath {tp} -TaskName {tn} -Description 'Loopster machine scheduler' "
            "-Action $a -Trigger $t -Settings $s -Principal $p -Force -ErrorAction Stop); " + drop_old)


def boot_enabled():
    if WINDOWS:
        fake = os.environ.get("LOOPSTER_SCHTASKS_FAKE")
        if fake:
            return any((Path(fake) / (n + ".json")).is_file() for n in (TASK_NAME, OLD_TASK_NAME))
        return any(os_compat._run_schtasks(["schtasks", "/Query", "/TN", p + n])[0] == 0
                   for p, n in ((os_compat.TASK_PATH, TASK_NAME), (OLD_TASK_PATH, OLD_TASK_NAME)))
    try:
        return any(CRON_TAG in ln or OLD_CRON_TAG in ln for ln in _cron_read())
    except BootError:
        return False


def boot(on):
    """Add (on) or remove (off) the boot or logon start. Returns the exit code."""
    try:
        if WINDOWS:
            fake = os.environ.get("LOOPSTER_SCHTASKS_FAKE")
            if fake:
                f = Path(fake) / (TASK_NAME + ".json")
                if on:
                    f.write_text(json.dumps({"Description": "Loopster machine scheduler",
                                             "Script": task_script(True)}), encoding="utf-8")
                elif f.exists():
                    f.unlink()
                old = Path(fake) / (OLD_TASK_NAME + ".json")
                if old.exists():
                    old.unlink()
            elif on or boot_enabled():
                r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", task_script(on)],
                                   capture_output=True, text=True, timeout=60, stdin=DEVNULL,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if r.returncode != 0:
                    raise BootError("Task Scheduler refused: " + ((r.stderr or "").strip().splitlines() or [""])[0])
            where = f"logon task {os_compat.TASK_PATH}{TASK_NAME}"
        else:
            line = cron_line() if on else None
            cur = _cron_read()
            new = [ln for ln in cur if CRON_TAG not in ln and OLD_CRON_TAG not in ln] + ([line] if on else [])
            if new != cur:
                _cron_write(new)
            where = "crontab @reboot line"
    except BootError as e:
        print(f"scheduler: {e}")
        return e.code
    print(f"scheduler boot: {'on' if on else 'off'} ({where} {'added' if on else 'removed'})")
    return 0


# ---------------------------------------------------------------- status

def status_data():
    pid = running_pid()
    plats = []
    for root in read_platforms():
        item = {"root": root, "platform": scheduled.platform_id(root), "pending": 0, "start": 0, "next": None,
                "rules": [], "error": None}
        try:
            rules = pending_rules(root)
        except Exception as e:  # noqa: BLE001
            item["error"] = str(e)
            plats.append(item)
            continue
        if rules is None:
            item["error"] = "no loopster/ left"
            plats.append(item)
            continue
        item["pending"] = len(rules)
        item["start"] = sum(1 for r in rules if r.get("kind") in scheduled.START_KINDS)
        for r in rules:
            at = r.get("at") if isinstance(r.get("at"), int) else None
            item["rules"].append({"id": r["id"], "kind": r["kind"], "args": scheduled.args_text(r), "at": at,
                                  "at_text": scheduled.show_time(at) if at else None})
        nxt = scheduled.next_rule(rules)
        if nxt:
            at = nxt.get("at") if isinstance(nxt.get("at"), int) else None
            item["next"] = {"id": nxt["id"], "kind": nxt["kind"], "args": scheduled.args_text(nxt), "at": at,
                            "text": scheduled.show_time(at) if at else "when its step is done"}
        plats.append(item)
    return {"running": pid is not None, "pid": pid, "boot": boot_enabled(),
            "where": "a hidden background process" if WINDOWS else f"tmux session {SESSION}",
            "log": str(sdir() / "scheduler.log"), "platforms": plats}


def print_status(st):
    print(f"Machine scheduler: running (pid {st['pid']}, {st['where']})" if st["running"]
          else "Machine scheduler: not running (start it with `loopster scheduler start`)")
    print(f"boot: {'on' if st['boot'] else 'off'}")
    print(f"log: {st['log']}")
    if not st["platforms"]:
        print("platforms: none with pending rules")
    for p in st["platforms"]:
        if p["error"]:
            print(f"  {p['root']}: {p['error']}")
            continue
        nxt = p["next"]
        print(f"  {p['root']}: {p['pending']} pending ({p['start']} start)"
              + (f"; next: {nxt['kind']} {nxt['args']} — {nxt['text']}" if nxt else ""))


# ---------------------------------------------------------------- CLI

def _stop_signal(signum, frame):
    raise SystemExit(0)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="loopster scheduler",
                                 description="The machine scheduler: starts stopped runners for their scheduled "
                                             "resume-at, start-at and resume-after rules.")
    ap.add_argument("--home", help=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="op", required=True, metavar="start|stop|status|boot")
    sub.add_parser("start", help="start it (tmux session loop-sched; Windows: a hidden background process)")
    sub.add_parser("stop", help="stop it")
    p = sub.add_parser("status", help="running or not, boot start, and each platform's pending rules")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("boot", help="on: start it at boot (crontab @reboot) or logon (Task Scheduler); off: remove")
    p.add_argument("state", choices=("on", "off"))
    sub.add_parser("run")             # the scheduler itself (start runs it)
    a = ap.parse_args(argv)
    if a.home:
        os.environ["LOOPSTER_HOME"] = a.home
    if a.op == "start":
        return cmd_start()
    if a.op == "stop":
        return cmd_stop()
    if a.op == "boot":
        return boot(a.state == "on")
    if a.op == "status":
        st = status_data()
        if a.json:
            print(json.dumps(st, indent=1, sort_keys=True))
        else:
            print_status(st)
        return 0
    signal.signal(signal.SIGTERM, _stop_signal)
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, _stop_signal)
    return run()


if __name__ == "__main__":
    os_compat.utf8_stdio()
    sys.exit(main())
