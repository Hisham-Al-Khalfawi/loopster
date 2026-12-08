#!/usr/bin/env python3
"""OS seams shared by the kit's Python tools (WINDOWS § 5). Stdlib only.

Every Windows branch is chosen by IS_WINDOWS, which tests may override, and every Windows API call sits
behind a small function (_msvcrt, _win_pid_alive, _win_process_created) that tests replace. The POSIX
branches keep the 3.x behaviour exactly (fcntl.flock, os.kill(pid, 0), os.replace, chmod 0600).

  lock(path, wait=None)   context manager, exclusive lock; .ok tells whether it was taken
                          (wait None = block, 0 = do not block, n = up to n seconds)
  lock_probe(path)        True when someone else holds the lock on path (a missing file is free)
  pid_alive(pid, created) liveness (Windows: OpenProcess + exit code, plus creation time when given)
  replace(src, dst)       os.replace; on Windows retried on PermissionError (file open elsewhere)
  write_text(path, text)  UTF-8, LF line ends on every OS
  private_file(f)         0600 on POSIX (path or fd); nothing on Windows (the profile ACL applies)
  utf8_stdio()            Windows: UTF-8 stdout/stderr when they are pipes, so · — × survive
  user_name()             the current user's login name
  runner_active(loop_dir) lib.sh loop_runner_active (Windows: byte-0 lock probe of loopster/.lock)
  current_wait(loop_dir)  lib.sh current_wait ('' when the runner does not wait)
  status_facts(loop_dir)  prints lib.sh status_facts' lines (status.py on Windows or without bash)
  read_models_conf(path)  models.conf KEY=value lines as data (lib.ps1 Read-ModelsConf), never sourced
  autostart_task_enabled(root)  the Windows autostart task of a repository (schtasks / LOOPSTER_SCHTASKS_FAKE)
"""
import sys

sys.dont_write_bytecode = True

import getpass  # noqa: E402
import os  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402


def _alias_env():
    """RENAME.md § 5: an old LOOP_* environment variable keeps working until 5.0 (copied to its LOOPSTER_* name
    when that is not set, with the once-per-day notice). engine/aliases.py sits beside this file's folder."""
    mod = sys.modules.get("aliases")
    if mod is None:
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine", "aliases.py")
        if not os.path.isfile(p):
            return
        import importlib.util
        spec = importlib.util.spec_from_file_location("aliases", p)
        mod = importlib.util.module_from_spec(spec)
        sys.modules["aliases"] = mod
        try:
            spec.loader.exec_module(mod)
        except Exception:  # noqa: BLE001  (a broken alias table never stops the kit)
            sys.modules.pop("aliases", None)
            return
    try:
        mod.env_compat()
    except Exception:  # noqa: BLE001
        pass


_alias_env()

IS_WINDOWS = os.name == "nt"
LOCK_POLL = 0.1            # seconds between tries while waiting for a lock
REPLACE_TRIES = 10         # Windows: os.replace tries on PermissionError
REPLACE_DELAY = 0.05       # seconds between them
CREATED_SLACK = 10_000     # Windows creation times (FILETIME, 100 ns ticks) match within 1 ms
# os.open opens in text mode on Windows (the CRT writes LF as CRLF): every os.open that writes data adds this
O_BINARY = getattr(os, "O_BINARY", 0)

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259
ERROR_ACCESS_DENIED = 5


def _fcntl():
    import fcntl
    return fcntl


def _msvcrt():
    import msvcrt
    return msvcrt


# ---------------------------------------------------------------------------------------------- locks

def try_lock_fd(fd):
    """Exclusive non-blocking lock on fd. True when taken. Windows: LockFile on byte 0 (msvcrt.locking),
    the same lock the PowerShell runner takes with FileStream.Lock(0, 1) (WINDOWS § 3.2)."""
    if IS_WINDOWS:
        m = _msvcrt()
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            m.locking(fd, m.LK_NBLCK, 1)
        except OSError:
            return False
        return True
    f = _fcntl()
    try:
        f.flock(fd, f.LOCK_EX | f.LOCK_NB)
    except OSError:
        return False
    return True


def unlock_fd(fd):
    if IS_WINDOWS:
        m = _msvcrt()
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            m.locking(fd, m.LK_UNLCK, 1)
        except OSError:
            pass
        return
    f = _fcntl()
    f.flock(fd, f.LOCK_UN)


def lock_fd(fd, wait=None):
    """Lock fd, waiting up to WAIT seconds (None = until taken, 0 = no wait). True when taken."""
    if wait is None and not IS_WINDOWS:
        f = _fcntl()
        f.flock(fd, f.LOCK_EX)
        return True
    deadline = None if wait is None else time.monotonic() + wait
    while True:
        if try_lock_fd(fd):
            return True
        if deadline is not None and time.monotonic() >= deadline:
            return False
        time.sleep(LOCK_POLL)


class lock:
    """Exclusive lock on PATH (created with MODE when missing) for the life of the with-block."""

    def __init__(self, path, wait=None, mode=0o600):
        self.path, self.wait, self.mode, self.fd, self.ok = Path(path), wait, mode, None, False

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT | O_BINARY, self.mode)
        try:
            self.ok = lock_fd(self.fd, self.wait)
        except BaseException:
            os.close(self.fd)
            raise
        return self

    def __exit__(self, *exc):
        try:
            if self.ok:
                unlock_fd(self.fd)
        finally:
            os.close(self.fd)
            self.ok = False


def lock_probe(path):
    """True when another holder has the lock on PATH. A missing or unreadable file counts as free."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return False
    try:
        if try_lock_fd(fd):
            unlock_fd(fd)
            return False
        return True
    finally:
        os.close(fd)


# ---------------------------------------------------------------------------------------------- processes

def _kernel32():
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    k.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    k.CloseHandle.argtypes = (wintypes.HANDLE,)
    return k


def _win_pid_alive(pid):
    """OpenProcess + GetExitCodeProcess == STILL_ACTIVE. Access denied means it exists (another user's)."""
    import ctypes
    from ctypes import wintypes
    k = _kernel32()
    h = k.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ctypes.get_last_error() == ERROR_ACCESS_DENIED
    try:
        code = wintypes.DWORD()
        if not k.GetExitCodeProcess(h, ctypes.byref(code)):
            return True
        return code.value == STILL_ACTIVE
    finally:
        k.CloseHandle(h)


def _win_process_created(pid):
    """The process creation time as FILETIME ticks (100 ns since 1601-01-01 UTC), or None."""
    import ctypes
    from ctypes import wintypes
    k = _kernel32()
    h = k.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return None
    try:
        t = [wintypes.FILETIME() for _ in range(4)]
        if not k.GetProcessTimes(h, *(ctypes.byref(x) for x in t)):
            return None
        return (t[0].dwHighDateTime << 32) | t[0].dwLowDateTime
    finally:
        k.CloseHandle(h)


def pid_alive(pid, created=None):
    """True when PID names a live process. On Windows CREATED (FILETIME ticks, as the Windows pid files
    record it: PowerShell `StartTime.ToFileTimeUtc()`) must also match, so a reused pid is not alive;
    an unreadable CREATED is ignored. POSIX ignores CREATED and keeps os.kill(pid, 0)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if IS_WINDOWS:
        if not _win_pid_alive(pid):
            return False
        try:
            want = int(created) if created is not None else None
        except (TypeError, ValueError):
            want = None
        if want is None:
            return True
        got = _win_process_created(pid)
        return got is not None and abs(got - want) <= CREATED_SLACK
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def user_name():
    if IS_WINDOWS:
        try:
            return getpass.getuser()
        except Exception:
            return os.environ.get("USERNAME", "unknown")
    try:
        import pwd
        return pwd.getpwuid(os.getuid()).pw_name
    except (ImportError, KeyError):
        return os.environ.get("USER", "unknown")


# ---------------------------------------------------------------------------------------------- files

def replace(src, dst):
    """os.replace; on Windows a target held open by another process (no FILE_SHARE_DELETE: Python, an
    antivirus scanner) raises PermissionError for a moment, so retry REPLACE_TRIES times."""
    if not IS_WINDOWS:
        os.replace(src, dst)
        return
    for i in range(REPLACE_TRIES):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == REPLACE_TRIES - 1:
                raise
            time.sleep(REPLACE_DELAY)


def open_text(path, mode="r"):
    """Text file in UTF-8; written with LF line ends on every OS."""
    return open(path, mode, encoding="utf-8", newline=None if mode == "r" else "\n")


def write_text(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def private_file(f):
    """Owner-only access: chmod 0600 on POSIX (F is a path or an fd). Windows: nothing; the user
    profile's ACL already limits it (the web token file gets icacls, WINDOWS § 5.2)."""
    if IS_WINDOWS:
        return
    if isinstance(f, int):
        os.fchmod(f, 0o600)
    else:
        os.chmod(f, 0o600)


_ACL_DIRS = set()   # folders that got their owner-only ACL in this process (Windows)


def _icacls(argv):
    """Run icacls; True on exit 0."""
    import subprocess
    try:
        r = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=20,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def owner_only(path, folder=False):
    """Owner-only access to PATH. POSIX: chmod 0700 (FOLDER) or 0600. Windows: icacls, inheritance removed and
    one full-control grant to the current user (a folder's grant is inherited by what it holds). True when set."""
    if not IS_WINDOWS:
        try:
            os.chmod(path, 0o700 if folder else 0o600)
            return True
        except OSError:
            return False
    grant = user_name() + (":(OI)(CI)F" if folder else ":F")
    return _icacls(["icacls", str(path), "/inheritance:r", "/grant:r", grant])


def private_dir(d):
    """mkdir -p D and make it owner-only (Windows: icacls once per process per folder). Returns D as a Path."""
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    if not IS_WINDOWS:
        owner_only(d, folder=True)
        return d
    key = os.path.normcase(os.path.abspath(str(d)))
    if key not in _ACL_DIRS and owner_only(d, folder=True):
        _ACL_DIRS.add(key)
    return d


ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004


def enable_vt(stream=None):
    """True when STREAM's console takes ANSI colour escapes (OWNER-UX § 6l Terminal). POSIX: always. Windows:
    Windows Terminal and PowerShell 7 have VT on; a legacy console gets ENABLE_VIRTUAL_TERMINAL_PROCESSING through
    SetConsoleMode; a console that refuses it, or a stream that is not a console, gets False (no colour)."""
    if not IS_WINDOWS:
        return True
    if os.environ.get("WT_SESSION"):
        return True
    try:
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        err = stream is not None and stream is sys.stderr
        handle = k.GetStdHandle(-12 if err else -11)  # STD_ERROR_HANDLE / STD_OUTPUT_HANDLE
        mode = wintypes.DWORD()
        if not k.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        if mode.value & ENABLE_VIRTUAL_TERMINAL_PROCESSING:
            return True
        return bool(k.SetConsoleMode(handle, mode.value | ENABLE_VIRTUAL_TERMINAL_PROCESSING))
    except Exception:  # noqa: BLE001  (no kernel32: no colour)
        return False


def utf8_stdio(streams=None):
    """Windows: stdout/stderr that are pipes (not a console) write UTF-8, errors replaced. POSIX: no-op."""
    if not IS_WINDOWS:
        return
    for s in streams if streams is not None else (sys.stdout, sys.stderr):
        try:
            if s is not None and not s.isatty() and hasattr(s, "reconfigure"):
                s.reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass


# ---------------------------------------------------------------------------------------------- status facts
# Python twins of lib.sh loop_runner_active / current_wait / status_facts (and lib.ps1's), for Windows and
# for hosts without bash (WINDOWS § 5.4). Output must stay line-for-line equal to lib.sh's: the tests
# compare both on fixtures. `env` stands for the environment lib.sh would see (default os.environ):
# REPO_ROOT, LOOPSTER_OWNER_QUEUE and LOOPSTER_NO_FLOCK are read from it.

def _git_out(args):
    import subprocess
    try:
        r = subprocess.run(["git"] + args, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def _lines(path):
    """The file's lines (LF split, a trailing CR kept like grep/sed see it); [] when unreadable."""
    try:
        with open(path, encoding="utf-8", errors="replace", newline="") as f:
            text = f.read()
    except OSError:
        return []
    if text.endswith("\n"):
        text = text[:-1]
    return text.split("\n") if text else []


def _kv_last(path, key):
    v = ""
    for line in _lines(path):
        if line.startswith(key + "="):
            v = line[len(key) + 1:]
    return v


def _repo_root(loop_dir, env):
    return env.get("REPO_ROOT") or _git_out(["-C", str(loop_dir), "rev-parse", "--show-toplevel"]) \
        or str(Path(loop_dir).parent)


def _stop_file(loop_dir, env):
    g = _git_out(["-C", _repo_root(loop_dir, env), "rev-parse", "--absolute-git-dir"])
    return Path(g or loop_dir) / "loop-stop"


def _pid_runs(pid_text, pattern):
    """lib.sh pid_runs: alive and its command line holds pattern (POSIX `ps -o args=`)."""
    import subprocess
    try:
        pid = int(pid_text.strip())
    except ValueError:
        return False
    if not pid_alive(pid):
        return False
    try:
        r = subprocess.run(["ps", "-o", "args=", "-p", str(pid)], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return pattern in r.stdout


def runner_active(loop_dir, env=None):
    """lib.sh loop_runner_active: a runner holds loopster/.lock. Windows: a lock on byte 0 (lib.ps1
    Lock-LoopProbe). POSIX: flock(2) when flock(1) exists and LOOPSTER_NO_FLOCK is unset, else the .lock.d
    pid directory whose pid still runs runner.sh."""
    import shutil
    env = os.environ if env is None else env
    lock_file = Path(loop_dir) / ".lock"
    if IS_WINDOWS:
        return lock_file.is_file() and lock_probe(lock_file)
    if not env.get("LOOPSTER_NO_FLOCK") and shutil.which("flock"):
        return lock_file.is_file() and lock_probe(lock_file)
    try:
        pid = (Path(loop_dir) / ".lock.d" / "pid").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return _pid_runs(pid, "runner.sh")


def current_wait(loop_dir, env=None):
    """lib.sh current_wait: what an active runner waits for ('' when it does not wait)."""
    import re
    if not runner_active(loop_dir, env):
        return ""
    loop_dir = Path(loop_dir)
    wf = loop_dir / ".state" / "wait"
    if wf.is_file():
        wk, wu, wr = _kv_last(wf, "kind"), _kv_last(wf, "until"), _kv_last(wf, "reason")
        if wk not in ("", "usage", "env"):
            what = wr or wk
            if not wu or wu == "0" or not wu.isdigit() or not wu.isascii():
                return f"{what} until released" if wk == "hold" else f"{what} (no end time)"
            try:
                t = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(int(wu)))
            except (OverflowError, OSError, ValueError):
                t = wu
            return f"{what} until {t}"
    w = ""
    for line in _lines(loop_dir / "loopster.log")[-200:]:
        m = re.match(r"\[[^]]*\] (.*)$", line, re.S)
        if not m:
            continue
        msg = m.group(1)
        if re.match(r"(--- iteration|step done:|=== (?:Loopster|loop) (?:start|end))", msg):  # names: old (4.x log words)
            w = ""
            continue
        m = re.match(r"(account usage limit reached;|environment fault \().*waiting [0-9]+ min \(until ([^)]*)\)", msg, re.S)
        if m:
            u = m.group(2)
            if msg.startswith("account"):
                w = f"usage limit until {u}"
            else:
                k = msg[len("environment fault ("):].split(":", 1)[0]
                w = f"environment fault ({k}) until {u}"
    return w


def _run_status_cmd(cmd):
    """Runs an `autostart status` command; its stdout ('' when it cannot run). Tests replace it."""
    import subprocess
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout


def _autostart_fact(loop_dir):
    import shutil
    if IS_WINDOWS:
        script = Path(loop_dir) / "autostart.ps1"
        if not script.is_file():
            return ""
        shell = shutil.which("pwsh") or shutil.which("powershell") or "pwsh"
        cmd = [shell, "-NoProfile", "-NonInteractive", "-File", str(script), "status"]
    else:
        script = Path(loop_dir) / "autostart.sh"
        if not script.is_file():
            return ""
        cmd = [str(script), "status"]
    first = (_run_status_cmd(cmd).split("\n") or [""])[0].rstrip("\r")
    return first[len("autostart: "):] if first.startswith("autostart: ") else ""


def read_models_conf(path, keys=None, warn=None):
    """KEY=value lines of a models.conf as plain data, never sourced (WINDOWS § 5.5; lib.ps1 Read-ModelsConf):
    optional `export`, single and double quotes, backslash escapes, `#` comments, blank lines, CRLF read like
    LF. Any other line (an expansion `$…` or `` `…` ``, a shell operator, a command, a second word after the
    value) is skipped; warn(message) is called once for each such line (None = silent).
    keys: return only these names (None = all)."""
    import re
    out = {}
    for n, line in enumerate(_lines(path), 1):
        line = line.rstrip("\r")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
        if not m:
            if warn:
                warn(_conf_warning(path, n, line))
            continue
        rest, v, i, ok = m.group(2), [], 0, True
        while i < len(rest):
            c = rest[i]
            if c in " \t":
                break
            if c == "'":
                j = rest.find("'", i + 1)
                if j < 0:
                    ok = False
                    break
                v.append(rest[i + 1:j])
                i = j + 1
                continue
            if c == '"':
                i += 1
                closed = False
                while i < len(rest):
                    d = rest[i]
                    if d == '"':
                        closed, i = True, i + 1
                        break
                    if d == "\\" and i + 1 < len(rest) and rest[i + 1] in '"\\$`':
                        v.append(rest[i + 1])
                        i += 2
                        continue
                    if d in "$`":
                        ok = False
                        break
                    v.append(d)
                    i += 1
                if not closed:
                    ok = False
                if not ok:
                    break
                continue
            if c == "\\" and i + 1 < len(rest):
                v.append(rest[i + 1])
                i += 2
                continue
            if c in "$`;&|<>()":
                ok = False
                break
            v.append(c)
            i += 1
        tail = rest[i:].strip() if ok else ""
        if ok and tail and not tail.startswith("#"):
            ok = False                      # `A=a b` runs command b in sh: A is not set
        if not ok:
            if warn:
                warn(_conf_warning(path, n, line))
            continue
        if keys is None or m.group(1) in keys:
            out[m.group(1)] = "".join(v)
    return out


def _conf_warning(path, n, line):
    return "warning: %s:%d: line ignored (not a plain KEY=value): %s" % (path, n, line.strip()[:80])


# ---------------------------------------------------------------------------------------------- autostart task
TASK_PATH = "\\loopster\\"
OLD_TASK_PATH = "\\loop-kit\\"  # the 4.x folder, read until 5.0 (RENAME.md 6.1)  names: old


def runner_name(root):
    """lib.ps1 runner_name: loopster-<basename, [^A-Za-z0-9_-] as '-', trailing '-' cut>-<sha1(root)[:6]>."""
    import hashlib
    import re
    base = re.sub(r"-*$", "", re.sub(r"[^A-Za-z0-9_-]", "-", os.path.basename(str(root).rstrip("/\\"))))
    return "loopster-%s-%s" % (base, hashlib.sha1(str(root).encode()).hexdigest()[:6])


def _run_schtasks(argv):
    """(exit code, stdout) of a schtasks call; (1, '') when it cannot run. Tests replace it."""
    import subprocess
    try:
        r = subprocess.run(argv, capture_output=True, timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return 1, ""
    raw = r.stdout or b""
    text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8", "replace")
    return r.returncode, text


def autostart_task_enabled(root, env=None):
    """True when this repository's autostart task exists (autostart.ps1: task \\loopster\\<runner name> whose
    description is the repository root; until 5.0 also the 4.x task \\loop-kit\\loop-<name>-<hash>, names: old).
    LOOPSTER_SCHTASKS_FAKE=<dir>: the task is <dir>/<name>.json (tests)."""
    import html
    import re
    env = os.environ if env is None else env
    name, root = runner_name(root), str(root)
    old = "loop-" + name[len("loopster-"):]  # names: old
    fake = env.get("LOOPSTER_SCHTASKS_FAKE")
    for path, n in ((TASK_PATH, name), (OLD_TASK_PATH, old)):
        if fake:
            try:
                with open(os.path.join(fake, n + ".json"), encoding="utf-8-sig") as f:
                    import json
                    task = json.load(f)
            except (OSError, ValueError):
                continue
            if isinstance(task, dict) and task.get("Description") == root:
                return True
            continue
        rc, out = _run_schtasks(["schtasks", "/Query", "/TN", path + n, "/XML"])
        m = re.search(r"<Description>(.*?)</Description>", out or "", re.S)
        if rc == 0 and m is not None and html.unescape(m.group(1)) == root:
            return True
    return False


def status_facts(loop_dir, env=None, out=None):
    """Prints lib.sh status_facts' lines (start.sh --status, status.py) to out (default stdout):
    stop flag, autostart, deferred, waiting (when waiting), owner queue, interrupted (when it applies)."""
    import re
    env = os.environ if env is None else env
    out = sys.stdout if out is None else out
    loop_dir = Path(loop_dir)
    lines = ["stop flag: set" if os.path.lexists(_stop_file(loop_dir, env)) else "stop flag: not set",
             f"autostart: {_autostart_fact(loop_dir) or 'unknown'}"]
    tasks = loop_dir / "TASKS.md"
    task_lines = _lines(tasks)
    ids = [m.group(1) for m in (re.match(r"- \[~\] \*\*(S[0-9a-z]*)\*\*", t) for t in task_lines) if m]
    lines.append(f"deferred: {len(ids)}" + (f" ({' '.join(ids)})" if ids else ""))
    w = current_wait(loop_dir, env)
    if w:
        lines.append(f"waiting: {w}")
    q = env.get("LOOPSTER_OWNER_QUEUE") or "loopster/OWNER_QUEUE.md"
    q = read_models_conf(loop_dir / "models.conf", ["LOOPSTER_OWNER_QUEUE"]).get("LOOPSTER_OWNER_QUEUE", q)
    qf = Path(_repo_root(loop_dir, env)) / q
    k = sum(1 for t in _lines(qf) if t.startswith("- ")) if qf.is_file() else 0
    lines.append(f"owner queue: {k} line(s)")
    cur = loop_dir / ".state" / "current"
    if cur.is_file() and tasks.is_file() and not runner_active(loop_dir, env):
        m = re.match(r"<!-- program: ([a-z0-9][a-z0-9-]*) -->$", (task_lines or [""])[0])
        if _kv_last(cur, "program") == (m.group(1) if m else "program"):
            lines.append(f"interrupted: {_kv_last(cur, 'step')} (resumes on the next start)")
    out.write("".join(line + "\n" for line in lines))
