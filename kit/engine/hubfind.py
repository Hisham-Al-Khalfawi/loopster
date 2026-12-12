#!/usr/bin/env python3
"""Finding machines from the hub user's own SSH sessions (HUB-REMOTE § 1).

`parse_ssh_argv(argv)` reads one process command line as data and returns where the session goes,
`{dest, user, port}`, or None when the process is not a login session the hub may look at. Nothing here runs a
command or reaches a shell, and the argv itself is never kept: only the checked destination, user and port leave
this function (a PuTTY `-pw` password or an `-o` value can sit on a command line).

`procs()` lists the hub user's own `ssh`, `putty` and `plink` processes as `[{pid, argv, exe}]` (§ 1.1): on Linux from
`/proc` (no child process), on macOS from one `ps -x -U <uid>` run, on Windows through `ctypes` (PowerShell
`Get-CimInstance` every 60 s when that fails; `read_interval()` says which). Another user's process is never listed.

`resolve(dest, user, port)` asks `ssh -G` what an alias means (§ 1.3; connects nowhere, cached 10 minutes) and checks
the answer again; `known(resolved)` says whether the hub's `ssh-keygen -F` finds the host key in the files `ssh -G`
named. A machine reached through a jump host is never "known": the hub does not probe it.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time

# The same characters as hub.SSH_RE, split into the user and host parts; neither may start with `-`.
HOST_RE = re.compile(r"^[A-Za-z0-9._][A-Za-z0-9._-]{0,252}\Z")
USER_RE = re.compile(r"^[A-Za-z0-9._][A-Za-z0-9._-]{0,63}\Z")
PORT_RE = re.compile(r"^[0-9]{1,5}\Z")
URI_RE = re.compile(r"^ssh://(?:([^@/?#]*)@)?([^@/:?#\[\]]+)(?::([^/?#]*))?\Z")

MAX_ARGS = 256
MAX_ARG_LEN = 4096

# OpenSSH's own option letters (ssh.c getopt string): those that take a value, and plain flags.
SSH_VALUE_OPTS = set("BbcDEeFIiJLlmOoPpQRSWw")
SSH_FLAG_OPTS = set("1246afgknqstvxACGKMNTVXYy")
# Options that make the process something other than a login session: the inner ssh of a ProxyJump (-W), a
# config dump (-G), a version or query (-V, -Q), a mux control command (-O), an sftp subsystem (-s), another
# config file (-F: the hub cannot know its meaning and never passes options on), a jump host (-J: the hub does
# not go through another computer, § 1.3).
SSH_SKIP_OPTS = set("WGVQOsFJ")
# `-o` keys that route the session through another computer (§ 1.3): skipped like -J.
SKIP_O_KEYS = ("proxyjump", "proxycommand")
# Remote commands of file transfers and git (§ 1.2): not sessions.
SKIP_COMMANDS = {"git-upload-pack", "git-receive-pack", "git-upload-archive", "git-lfs-authenticate",
                 "git-lfs-transfer", "scp", "rsync", "sftp-server"}

SSH_NAMES = {"ssh", "ssh.exe"}
PUTTY_NAMES = {"putty.exe", "plink.exe", "putty", "plink"}


def _base(path):
    return re.split(r"[\\/]", path)[-1].lower()


def _user(value):
    return value if USER_RE.match(value) else None


def _port(value):
    if not PORT_RE.match(value):
        return None
    n = int(value)
    return n if 1 <= n <= 65535 else None


def _dest(arg):
    """`[user@]host` or `ssh://[user@]host[:port]` → (host, user or None, port or None), or None."""
    port = None
    if arg.startswith("ssh://"):
        m = URI_RE.match(arg)
        if not m:
            return None
        user, host, p = m.group(1), m.group(2), m.group(3)
        if p is not None:
            port = _port(p)
            if port is None:
                return None
    else:
        user, sep, host = arg.rpartition("@")
        if not sep:
            user = None
    if user is not None and not _user(user):
        return None
    if not HOST_RE.match(host):
        return None
    return host, user, port


def _command_word(words):
    """The first word of the remote command (git passes it as one string: `git-upload-pack 'r.git'`)."""
    for w in words:
        parts = w.split()
        if parts:
            return _base(parts[0].strip("'\""))
    return ""


def _parse_openssh(args):
    host = user = port = None
    seen = set()
    i, n, terminated = 0, len(args), False
    while True:
        # Options, until the first argument that is not one (OpenSSH parses options again after the destination).
        while i < n and not terminated:
            a = args[i]
            if a == "--":
                terminated = True
                i += 1
                break
            if not a.startswith("-") or a == "-":
                break
            j = 1
            while j < len(a):
                c = a[j]
                if c in SSH_FLAG_OPTS:
                    seen.add(c)
                    j += 1
                    continue
                if c not in SSH_VALUE_OPTS:
                    return None
                value = a[j + 1:]
                if not value:
                    i += 1
                    if i >= n:
                        return None
                    value = args[i]
                seen.add(c)
                if c == "l":
                    if _user(value) is None:
                        return None
                    if user is None:
                        user = value
                elif c == "p":
                    p = _port(value)
                    if p is None:
                        return None
                    if port is None:
                        port = p
                elif c == "o":
                    key = re.split(r"[\s=]", value.strip(), maxsplit=1)[0].lower()
                    if key in SKIP_O_KEYS:
                        return None
                break
            i += 1
        if host is not None or i >= n:
            break
        d = _dest(args[i])
        if d is None:
            return None
        host, duser, dport = d
        if user is None:
            user = duser
        if port is None:
            port = dport
        i += 1
    if host is None:
        return None
    if seen & SSH_SKIP_OPTS or ("N" in seen and "f" in seen):
        return None
    if _command_word(args[i:]) in SKIP_COMMANDS:
        return None
    return {"dest": host, "user": user, "port": port}


def _parse_putty(args):
    """PuTTY and plink: `[-ssh] [-P port] [-l user] [user@]host`, nothing else (`-load`, `-pw`, a command …)."""
    user = port = None
    seen = set()
    i = 0
    while i < len(args) and args[i].startswith("-"):
        a = args[i]
        if a in seen or a not in ("-ssh", "-P", "-l"):
            return None
        seen.add(a)
        if a != "-ssh":
            if i + 1 >= len(args):
                return None
            value = args[i + 1]
            if a == "-P":
                port = _port(value)
                if port is None:
                    return None
            else:
                user = _user(value)
                if user is None:
                    return None
            i += 1
        i += 1
    if len(args) - i != 1 or args[i].startswith("ssh://"):
        return None
    d = _dest(args[i])
    if d is None:
        return None
    host, duser, _ = d
    return {"dest": host, "user": user if user is not None else duser, "port": port}


def parse_ssh_argv(argv):
    """Where one `ssh`, `putty` or `plink` process connects: `{dest, user, port}` (user and port None when the
    command line does not name them), or None when it is not a login session or anything fails a check (§ 1.2)."""
    if not isinstance(argv, (list, tuple)) or not argv or len(argv) > MAX_ARGS:
        return None
    if not all(isinstance(a, str) and len(a) <= MAX_ARG_LEN for a in argv):
        return None
    name = _base(argv[0])
    if name in SSH_NAMES:
        return _parse_openssh(list(argv[1:]))
    if name in PUTTY_NAMES:
        return _parse_putty(list(argv[1:]))
    return None


# --- Process readers (§ 1.1) ---------------------------------------------------------------------------------

PROC_NAMES = SSH_NAMES | PUTTY_NAMES
MAX_CMDLINE = MAX_ARGS * MAX_ARG_LEN
MAX_PS_OUT = 4 * 1024 * 1024
PS_TIMEOUT = 10
# Option letters that carry a value which may hold spaces on a space-joined macOS `ps` line (§ 1.2).
PS_SPACE_OPTS = set("oFJ")
PS_QUOTES = set("'\"`")


def _entry(pid, argv, exe):
    """A checked `{pid, argv, exe}` row, or None (wrong types, a name the finder does not read, too large)."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return None
    if not isinstance(argv, list) or not argv or len(argv) > MAX_ARGS:
        return None
    if not all(isinstance(a, str) and len(a) <= MAX_ARG_LEN for a in argv) or not argv[0]:
        return None
    if not isinstance(exe, str) or _base(exe) not in PROC_NAMES:
        return None
    return {"pid": pid, "argv": argv, "exe": _base(exe)}


def _procs_fixture(path):
    try:
        with open(path, encoding="utf-8") as f:
            rows = json.load(f)
    except (OSError, ValueError):
        return []
    if not isinstance(rows, list):
        return []
    out = []
    for r in rows:
        if isinstance(r, dict):
            e = _entry(r.get("pid"), r.get("argv"), r.get("exe"))
            if e:
                out.append(e)
    return out


def _read(path, limit):
    with open(path, "rb") as f:
        return f.read(limit + 1)


def _procs_linux(root):
    """This user's processes from `<root>/<pid>/comm` and `cmdline`; the owner is the uid of `<root>/<pid>`."""
    uid = os.getuid()
    out = []
    try:
        names = os.listdir(root)
    except OSError:
        return []
    for name in names:
        if not name.isdigit():
            continue
        d = os.path.join(root, name)
        try:
            if os.stat(d).st_uid != uid:
                continue
            comm = _read(os.path.join(d, "comm"), 64).decode("utf-8", "replace").strip()
            if comm.lower() not in PROC_NAMES:
                continue
            raw = _read(os.path.join(d, "cmdline"), MAX_CMDLINE)
        except OSError:
            continue  # the process ended, or the entry is not readable
        if len(raw) > MAX_CMDLINE:
            continue
        argv = raw.decode("utf-8", "replace").split("\0")
        if argv and argv[-1] == "":
            argv.pop()
        e = _entry(int(name), argv, comm)
        if e:
            out.append(e)
    return out


def _ps_line_unsafe(words):
    """True when a space-joined line may hide a value with spaces: a quote anywhere, or `-o`, `-F`, `-J` among the
    option letters of any word (grouped `-vJ` and joined `-oX=Y` forms too)."""
    if any(c in PS_QUOTES for w in words for c in w):
        return True
    for w in words[1:]:
        if len(w) < 2 or w[0] != "-" or w == "--" or w.startswith("--"):
            continue
        for c in w[1:]:
            if c in PS_SPACE_OPTS:
                return True
            if c in SSH_VALUE_OPTS:
                break  # the rest of the word is this option's value
    return False


def parse_ps(text):
    """Rows from `ps -o pid= -o args=` output: only ssh, putty and plink lines that are safe to split on spaces."""
    out = []
    for line in text.splitlines():
        parts = line.split(None, 1)
        if len(parts) != 2 or not parts[0].isdigit():
            continue
        words = parts[1].split()
        if not words or _base(words[0]) not in PROC_NAMES or _ps_line_unsafe(words):
            continue
        e = _entry(int(parts[0]), words, words[0])
        if e:
            out.append(e)
    return out


def _run_ps(argv):
    """`ps` output as text, or None when it fails (the tests replace this function)."""
    try:
        r = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           timeout=PS_TIMEOUT, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0 or len(r.stdout) > MAX_PS_OUT:
        return None
    return r.stdout.decode("utf-8", "replace")


def _procs_mac():
    text = _run_ps(["ps", "-x", "-U", str(os.getuid()), "-ww", "-o", "pid=", "-o", "args="])
    return parse_ps(text) if text else []


# --- Windows reader (§ 1.1) -----------------------------------------------------------------------------------

READ_EVERY = 15
WIN_FALLBACK_EVERY = 60
PS_FALLBACK_TIMEOUT = 30
SID_RE = re.compile(r"^S-1-[0-9]+(?:-[0-9]+){0,15}\Z", re.I)
WIN_NAMES = ("ssh.exe", "putty.exe", "plink.exe")
# PowerShell fallback: the hub user's SID and every ssh/putty/plink process with its owner's SID, as one JSON object.
# The script is a constant: nothing from a process reaches it.
CIM_SCRIPT = (
    "$ErrorActionPreference='Stop';"
    "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
    "$me=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value;"
    "$rows=@(Get-CimInstance Win32_Process -Filter \"Name='ssh.exe' OR Name='putty.exe' OR Name='plink.exe'\" |"
    " ForEach-Object { $s=''; try { $s=[string](Invoke-CimMethod -InputObject $_ -MethodName GetOwnerSid).Sid }"
    " catch { };"
    " [pscustomobject]@{pid=[int]$_.ProcessId; name=[string]$_.Name; cmd=[string]$_.CommandLine; sid=$s} });"
    "ConvertTo-Json -InputObject @{me=$me; procs=$rows} -Compress -Depth 3")
CIM_ARGV = ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", CIM_SCRIPT]

_WIN = {}


def _win_reset():
    _WIN.update(fallback=False, next=0.0, rows=[])


_win_reset()


def read_interval():
    """Seconds between two process reads: 15, or 60 while the Windows reader uses the PowerShell fallback."""
    return WIN_FALLBACK_EVERY if _WIN["fallback"] else READ_EVERY


def split_cmdline(s):
    """A Windows command line split as `CommandLineToArgvW` does (the program name ends at the next quote or
    space; then 2n backslashes and a quote give n backslashes and a quote mark, 2n+1 give n and a literal quote,
    three quotes in a row give a literal quote). Pure Python, so the same rules run in tests on every system."""
    if not s:
        return []
    n = len(s)
    if s[0] == '"':
        j = s.find('"', 1)
        argv, i = ([s[1:]], n) if j < 0 else ([s[1:j]], j + 1)
    else:
        i = 0
        while i < n and s[i] not in " \t":
            i += 1
        argv = [s[:i]]
    while i < n and s[i] in " \t":
        i += 1
    if i >= n:
        return argv
    cur, q, b = [], 0, 0
    while i < n:
        c = s[i]
        if c in " \t" and q == 0:
            argv.append("".join(cur))
            cur, b = [], 0
            while i < n and s[i] in " \t":
                i += 1
            if i >= n:
                return argv
            continue
        if c == "\\":
            cur.append(c)
            b += 1
            i += 1
            continue
        if c == '"':
            if b % 2 == 0:
                del cur[len(cur) - b // 2:]
                q += 1
            else:
                del cur[len(cur) - (b + 1) // 2:]
                cur.append('"')
            i += 1
            b = 0
            while i < n and s[i] == '"':
                q += 1
                if q == 3:
                    cur.append('"')
                    q = 0
                i += 1
            if q == 2:
                q = 0
            continue
        cur.append(c)
        b = 0
        i += 1
    argv.append("".join(cur))
    return argv


def owner_match(sid, own):
    """True when a process owner's SID is the hub user's own (both well-formed SID strings)."""
    return (isinstance(sid, str) and isinstance(own, str) and bool(SID_RE.match(sid)) and bool(SID_RE.match(own))
            and sid.upper() == own.upper())


def win_rows(own, raw):
    """Checked rows from `(pid, name, cmdline, owner_sid)` tuples: the hub user's own ssh, putty and plink only."""
    out = []
    for pid, name, cmd, sid in raw:
        if not owner_match(sid, own) or not isinstance(name, str) or _base(name) not in PROC_NAMES:
            continue
        if not isinstance(cmd, str) or not cmd or len(cmd) > MAX_CMDLINE:
            continue
        e = _entry(pid, split_cmdline(cmd), name)
        if e:
            out.append(e)
    return out


def parse_cim(text):
    """`(own_sid, [(pid, name, cmdline, owner_sid)])` from the PowerShell fallback's JSON, or None."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("me"), str):
        return None
    rows = data.get("procs")
    if isinstance(rows, dict):
        rows = [rows]  # one process: PowerShell may print an object, not a list
    if not isinstance(rows, list):
        return None
    raw = [(r.get("pid"), r.get("name"), r.get("cmd"), r.get("sid")) for r in rows if isinstance(r, dict)]
    return data["me"], raw


def _run_powershell(argv):
    """The fallback's output as text, or None when it fails (the tests replace this function)."""
    try:
        r = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           timeout=PS_FALLBACK_TIMEOUT, check=False,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0 or len(r.stdout) > MAX_PS_OUT:
        return None
    return r.stdout.decode("utf-8-sig", "replace")


def _win_read():
    """`(own_sid, [(pid, name, cmdline, owner_sid)])` through `ctypes` (Windows 8.1 and later). Raises when the reader
    as a whole cannot work (old Windows, a locked-down machine); a process that ended or cannot be opened is skipped.
    The command line is read only for a process whose token SID is the hub user's own. The tests replace this."""
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    ntdll = ctypes.WinDLL("ntdll")
    HANDLE, DWORD, BOOL = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", DWORD), ("cntUsage", DWORD), ("th32ProcessID", DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", DWORD), ("cntThreads", DWORD),
                    ("th32ParentProcessID", DWORD), ("pcPriClassBase", wintypes.LONG), ("dwFlags", DWORD),
                    ("szExeFile", wintypes.WCHAR * 260)]

    class UNICODE_STRING(ctypes.Structure):
        _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT), ("Buffer", ctypes.c_void_p)]

    k32.CreateToolhelp32Snapshot.argtypes, k32.CreateToolhelp32Snapshot.restype = [DWORD, DWORD], HANDLE
    k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = [HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    k32.Process32FirstW.restype = k32.Process32NextW.restype = BOOL
    k32.OpenProcess.argtypes, k32.OpenProcess.restype = [DWORD, BOOL, DWORD], HANDLE
    k32.CloseHandle.argtypes, k32.CloseHandle.restype = [HANDLE], BOOL
    k32.GetCurrentProcess.argtypes, k32.GetCurrentProcess.restype = [], HANDLE
    k32.LocalFree.argtypes, k32.LocalFree.restype = [ctypes.c_void_p], ctypes.c_void_p
    adv.OpenProcessToken.argtypes = [HANDLE, DWORD, ctypes.POINTER(HANDLE)]
    adv.OpenProcessToken.restype = BOOL
    adv.GetTokenInformation.argtypes = [HANDLE, ctypes.c_int, ctypes.c_void_p, DWORD, ctypes.POINTER(DWORD)]
    adv.GetTokenInformation.restype = BOOL
    adv.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    adv.ConvertSidToStringSidW.restype = BOOL
    ntdll.NtQueryInformationProcess.argtypes = [HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.ULONG,
                                                ctypes.POINTER(wintypes.ULONG)]
    ntdll.NtQueryInformationProcess.restype = ctypes.c_long

    TH32CS_SNAPPROCESS, PROCESS_QUERY_LIMITED_INFORMATION, TOKEN_QUERY, TOKEN_USER = 0x2, 0x1000, 0x8, 1
    PROCESS_COMMAND_LINE_INFORMATION = 60
    STATUS_INVALID_INFO_CLASS = 0xC0000003
    LENGTH_STATUSES = (0xC0000004, 0x80000005, 0xC0000023)  # info length mismatch, overflow, too small
    INVALID = ctypes.c_void_p(-1).value

    def token_sid(proc):
        tok = HANDLE()
        if not adv.OpenProcessToken(proc, TOKEN_QUERY, ctypes.byref(tok)):
            return None
        try:
            need = DWORD(0)
            adv.GetTokenInformation(tok, TOKEN_USER, None, 0, ctypes.byref(need))
            if not 0 < need.value <= 4096:
                return None
            buf = ctypes.create_string_buffer(need.value)
            if not adv.GetTokenInformation(tok, TOKEN_USER, buf, need, ctypes.byref(need)):
                return None
            psid = ctypes.c_void_p.from_buffer(buf).value  # TOKEN_USER.User.Sid is the first field
            text = ctypes.c_void_p()
            if not adv.ConvertSidToStringSidW(psid, ctypes.byref(text)):
                return None
            try:
                return ctypes.wstring_at(text.value)
            finally:
                k32.LocalFree(text)
        finally:
            k32.CloseHandle(tok)

    def cmdline(proc):
        size = 4096
        for _ in range(2):
            buf = ctypes.create_string_buffer(size)
            got = wintypes.ULONG(0)
            status = ntdll.NtQueryInformationProcess(proc, PROCESS_COMMAND_LINE_INFORMATION, buf, size,
                                                     ctypes.byref(got)) & 0xFFFFFFFF
            if status == 0:
                us = UNICODE_STRING.from_buffer(buf)
                return ctypes.wstring_at(us.Buffer, us.Length // 2) if us.Buffer and us.Length else ""
            if status == STATUS_INVALID_INFO_CLASS:
                raise OSError("NtQueryInformationProcess: no command line information class (Windows before 8.1)")
            if status not in LENGTH_STATUSES or not size < got.value <= 2 * MAX_CMDLINE + 64:
                return None
            size = got.value
        return None

    own = token_sid(k32.GetCurrentProcess())
    if not own:
        raise OSError("cannot read this process's own user SID")
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == INVALID:
        raise OSError("CreateToolhelp32Snapshot failed: %d" % ctypes.get_last_error())
    out = []
    try:
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = k32.Process32FirstW(snap, ctypes.byref(pe))
        while ok:
            name, pid = pe.szExeFile, int(pe.th32ProcessID)
            if name.lower() in WIN_NAMES:
                proc = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
                if proc:
                    try:
                        sid = token_sid(proc)
                        if owner_match(sid, own):
                            cmd = cmdline(proc)
                            if cmd:
                                out.append((pid, name, cmd, sid))
                    finally:
                        k32.CloseHandle(proc)
            ok = k32.Process32NextW(snap, ctypes.byref(pe))
    finally:
        k32.CloseHandle(snap)
    return own, out


def _procs_windows(now=None):
    """The ctypes reader; when it fails, the PowerShell fallback at most every 60 s (the last answer in between)."""
    now = time.monotonic() if now is None else now
    if _WIN["fallback"] and now < _WIN["next"]:
        return list(_WIN["rows"])
    try:
        own, raw = _win_read()
    except Exception:  # noqa: BLE001 - any ctypes failure means: use the fallback
        raw = None
    if raw is not None:
        _WIN.update(fallback=False, next=0.0, rows=[])
        return win_rows(own, raw)
    text = _run_powershell(CIM_ARGV)
    parsed = parse_cim(text) if text else None
    rows = win_rows(*parsed) if parsed else []
    _WIN.update(fallback=True, next=now + WIN_FALLBACK_EVERY, rows=rows)
    return list(rows)


def procs(system=None, now=None):
    """The hub user's own ssh, putty and plink processes: `[{pid, argv, exe}]` (§ 1.1). `LOOPSTER_HUB_PROCS=<json>`
    replaces the readers with a fixture list; `LOOPSTER_HUB_PROC_ROOT=<dir>` points the Linux reader at a fake
    `/proc`. On Windows `now` (monotonic seconds, tests) paces the 60 s fallback. The argv rows stay in memory:
    callers keep only what `parse_ssh_argv` returns."""
    fixture = os.environ.get("LOOPSTER_HUB_PROCS")
    if fixture:
        return _procs_fixture(fixture)
    system = system or sys.platform
    if system.startswith("linux"):
        return _procs_linux(os.environ.get("LOOPSTER_HUB_PROC_ROOT") or "/proc")
    if system == "darwin":
        return _procs_mac()
    if system == "win32":
        return _procs_windows(now)
    return []


# --- Resolving aliases and the known_hosts check (§ 1.3) --------------------------------------------------------

RESOLVE_TIMEOUT = 5
KEYGEN_TIMEOUT = 5
RESOLVE_TTL = 600
RESOLVE_CACHE_MAX = 256
MAX_TOOL_OUT = 256 * 1024
MAX_KNOWN_FILES = 8
G_KEYS = ("user", "hostname", "port", "hostkeyalias", "userknownhostsfile", "globalknownhostsfile",
          "proxyjump", "proxycommand")
_RESOLVED = {}


def resolve_reset():
    _RESOLVED.clear()


def _ssh_bin():
    return os.environ.get("LOOPSTER_HUB_SSH") or shutil.which("ssh") or "ssh"


def _keygen_bin():
    return os.environ.get("LOOPSTER_HUB_SSH_KEYGEN") or shutil.which("ssh-keygen") or "ssh-keygen"


def _run_tool(argv, timeout):
    """(exit code, stdout text) of a hub SSH tool, or None when it cannot run, times out or answers too much."""
    try:
        r = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if len(r.stdout) > MAX_TOOL_OUT:
        return None
    return r.returncode, r.stdout.decode("utf-8", "replace")


def parse_ssh_g(text):
    """The `ssh -G` keys the finder reads, `{key: value}` (first line of each key wins, as in OpenSSH)."""
    got = {}
    for line in text.splitlines():
        key, _, value = line.strip().partition(" ")
        key = key.lower()
        if key in G_KEYS and key not in got:
            got[key] = value.strip()
    return got


def _known_list(g, key):
    files = []
    for word in g.get(key, "").split():
        if word.lower() == "none" or "%" in word or "\0" in word:
            continue
        path = os.path.expanduser(word)
        if os.path.isabs(path) and path not in files:
            files.append(path)
    return files[:MAX_KNOWN_FILES]


def _known_files(g):
    """(user files, global files, both): kept apart for the probe's `-F none` argv (§ 1.4), joined for `known()`."""
    users, globs = _known_list(g, "userknownhostsfile"), _known_list(g, "globalknownhostsfile")
    both = []
    for path in users + globs:
        if path not in both:
            both.append(path)
    return users, globs, both[:MAX_KNOWN_FILES]


def _resolved(g):
    user, host, port = g.get("user", ""), g.get("hostname", ""), _port(g.get("port", ""))
    if not _user(user) or not HOST_RE.match(host) or port is None:
        return None
    alias = g.get("hostkeyalias", "none")
    if alias.lower() == "none":
        alias = None
    elif not HOST_RE.match(alias):
        return None
    jump = any(g.get(k, "none").lower() != "none" for k in ("proxyjump", "proxycommand"))
    users, globs, both = _known_files(g)
    return {"identity": "%s@%s:%d" % (user, host, port), "user": user, "hostname": host, "port": port,
            "hostkeyalias": alias, "jump": jump, "known_user": users, "known_global": globs, "known_files": both}


def resolve(dest, user=None, port=None, now=None):
    """What `ssh -G [-l user] [-p port] -- dest` resolves to: `{identity, user, hostname, port, hostkeyalias, jump,
    known_user, known_global, known_files}`, or None when the input or the resolved values fail the § 1.2 checks or `ssh -G` fails."""
    if not isinstance(dest, str) or not HOST_RE.match(dest):
        return None
    if user is not None and not (isinstance(user, str) and _user(user)):
        return None
    if port is not None and (isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535):
        return None
    now = time.time() if now is None else now
    key = (dest, user, port)
    hit = _RESOLVED.get(key)
    if hit and now - hit[0] < RESOLVE_TTL:
        return dict(hit[1]) if hit[1] else None
    argv = [_ssh_bin(), "-G"]
    if user is not None:
        argv += ["-l", user]
    if port is not None:
        argv += ["-p", str(port)]
    argv += ["--", dest]
    out = _run_tool(argv, RESOLVE_TIMEOUT)
    got = _resolved(parse_ssh_g(out[1])) if out and out[0] == 0 else None
    if len(_RESOLVED) >= RESOLVE_CACHE_MAX:
        for k in [k for k, v in _RESOLVED.items() if now - v[0] >= RESOLVE_TTL] or list(_RESOLVED)[:1]:
            _RESOLVED.pop(k, None)
    _RESOLVED[key] = (now, got)
    return dict(got) if got else None


def known_name(resolved):
    """The name `known_hosts` holds for a resolved machine: the HostKeyAlias as is (OpenSSH adds no port to it),
    else the host name, written `[name]:port` when the port is not 22."""
    if resolved.get("hostkeyalias"):
        return resolved["hostkeyalias"]
    if resolved["port"] == 22:
        return resolved["hostname"]
    return "[%s]:%d" % (resolved["hostname"], resolved["port"])


def known(resolved):
    """True when the hub's `ssh-keygen -F` finds the machine's host key in a file `ssh -G` named (hashed entries
    work). Never for a jump-host machine; the hub never adds a host key."""
    if not resolved or resolved.get("jump"):
        return False
    name = known_name(resolved)
    for path in resolved.get("known_files") or []:
        if not os.path.isfile(path):
            continue
        out = _run_tool([_keygen_bin(), "-F", name, "-f", path], KEYGEN_TIMEOUT)
        if out and out[0] == 0 and out[1].strip():
            return True
    return False


# --- The probe, with the hub key only (HUB-REMOTE § 1.4) -------------------------------------------------------------

PROBE_TIMEOUT = 30  # the whole run; ssh's own ConnectTimeout stays 10 s
BANNER_RE = re.compile(r"remote software version ([A-Za-z0-9._+-]{1,80})(?:\s|$)")
WIN_BANNER_RE = re.compile(r"^OpenSSH_for_Windows_[0-9]")
POSIX_BANNER_RE = re.compile(r"^OpenSSH_[0-9]")
HOST_KEY_MARKS = ("host key verification failed", "remote host identification has changed",
                  "no matching host key", "host key for ")
UNREACHABLE_MARKS = ("connection refused", "could not resolve hostname", "name or service not known",
                     "timed out", "no route to host", "network is unreachable", "nodename nor servname")
DENIED_RE = re.compile(r"permission denied \([^)]*publickey")


def _hub():
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import hub
    return hub


def parse_banner(err):
    """(system, banner) from ssh's `-v` line `Remote protocol version 2.0, remote software version <v>`:
    `OpenSSH_for_Windows_<v>` is "windows", any other `OpenSSH_<v>` "posix", anything else or nothing "unknown".
    The banner is kept only when it is a plain word of at most 80 characters."""
    m = BANNER_RE.search(err or "")
    if not m:
        return "unknown", None
    banner = m.group(1)
    if WIN_BANNER_RE.match(banner):
        return "windows", banner
    if POSIX_BANNER_RE.match(banner):
        return "posix", banner
    return "unknown", banner


def _classify(err):
    """The probe result from ssh's own messages; `-v` debug lines are not counted (they name host keys and methods
    on every connection)."""
    low = "\n".join(ln for ln in err.lower().splitlines() if not ln.startswith("debug"))
    if any(m in low for m in HOST_KEY_MARKS):
        return "host key"
    if DENIED_RE.search(low):
        return "needs key"
    if any(m in low for m in UNREACHABLE_MARKS):
        return "unreachable"
    return None


def probe(resolved, key=None, ssh=None, timeout=PROBE_TIMEOUT):
    """Today's summary poll to a found machine with the hub read key only, the `-F none` form and `-v` (§ 1.4):
    `{result, system, banner, message}` plus the checked `dump` when allowed. Results: "allowed", "needs key",
    "host key", "unreachable", "unforced" (the key works without its forced command, § 6.1), "error" (anything
    else, with one plain line), "skipped" (a jump-host machine or values that cannot be used: no ssh run). Only the
    first 64 KB of stderr is read; nothing of it is kept but the result and the banner."""
    hub = _hub()
    host = {"name": (resolved or {}).get("identity") or "?", "ssh": (resolved or {}).get("hostname") or "?",
            "port": (resolved or {}).get("port") or 22, "timeout": 10, "os": "auto",
            "identity": key or hub.KEY_PATH, "resolved": resolved}
    try:
        if not isinstance(resolved, dict) or not resolved:
            raise ValueError("no machine")
        argv = hub.ssh_argv(host, hub.remote_command(host, "summary"), list(ssh or hub.ssh_command()) + ["-v"])
    except (ValueError, TypeError, KeyError):
        return {"result": "skipped", "system": "unknown", "banner": None, "message": None}
    rc, out, err, problem = hub.run_ssh(argv, timeout)
    system, banner = parse_banner(err)
    res = {"result": "error", "system": system, "banner": banner, "message": None}
    if problem == "timeout":
        res["result"] = "unreachable"
        return res
    if rc is None:
        res["message"] = "the hub cannot start ssh"
        return res
    if rc == 0 and problem is None:
        try:
            obj = json.loads(out.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            obj = None
        if isinstance(obj, dict) and obj.get("dump") == 1 and obj.get("forced") is False:
            res["result"] = "unforced"
            return res
        try:
            res["dump"] = hub.check_dump(obj)
        except ValueError as e:
            res["message"] = str(e)[:200]
            return res
        res["result"] = "allowed"
        return res
    got = _classify(err)
    if got:
        res["result"] = got
    else:
        msg = "answer too large" if problem == "too large" else hub.classify(host, rc, err)
        res["message"] = ("ssh failed (exit %s)" % rc) if msg.startswith("ssh failed") else msg[:200]
    return res


# ---- the remembered-machines file (HUB-REMOTE § 1.5) ------------------------------------------------------------

MACHINES_VERSION = 1
MAX_MACHINES = 30
MAX_IGNORED = 200
MAX_IGNORED_PIDS = 64
FOUND_KEEP = 600  # a `found` machine is dropped 10 minutes after its last SSH session closed
IGNORE_FOR = 86400  # "Remove" and "Not now" hold for 24 h, and only against the sessions open then
MACHINE_STATES = ("found", "allowed")
MACHINE_OS = ("posix", "windows", "unknown")
IDENTITY_RE = re.compile(r"^[A-Za-z0-9._][A-Za-z0-9._-]{0,63}@[A-Za-z0-9._][A-Za-z0-9._-]{0,252}:[0-9]{1,5}\Z")
KIT_VERSION_RE = re.compile(r"^[0-9]{1,4}(?:\.[0-9]{1,4}){0,3}(?:[-+][A-Za-z0-9.]{1,32})?\Z")
IP_RE = re.compile(r"^[0-9.]+\Z|:")
BROKEN_TEXT = ("The list of machines the hub found could not be read. It was kept aside as hub-machines.json.bad, "
               "and the hub starts with no found machines.")
MACHINE_KEYS = ("name", "ssh", "ssh_port", "port", "user", "host", "key_alias", "known_user", "known_global", "os",
                "control", "state", "first_seen", "last_seen", "allowed_at", "last_ok", "kit_version")


def _engine_import(name):
    here = os.path.dirname(os.path.abspath(__file__))
    for d in (here, os.path.dirname(here)):
        if d not in sys.path:
            sys.path.insert(0, d)
    return __import__(name)


def machines_path():
    return _engine_import("hub").kit_home() / "hub-machines.json"


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0


def _typed(ssh):
    """(user or None, dest) from what the user typed (`user@dest` or `dest`), or None when it fails § 1.2."""
    if not isinstance(ssh, str):
        return None
    user, at, dest = ssh.rpartition("@")
    if not HOST_RE.match(dest) or (at and not _user(user)):
        return None
    return (user if at else None), dest


def machine_resolved(e):
    """The `resolve()` form of a remembered machine, the input of `hub.ssh_argv` (its `resolved` host key)."""
    return {"identity": "%s@%s:%d" % (e["user"], e["host"], e["port"]), "user": e["user"], "hostname": e["host"],
            "port": e["port"], "hostkeyalias": e["key_alias"] or None, "jump": False,
            "known_user": list(e["known_user"]), "known_global": list(e["known_global"]),
            "known_files": list(dict.fromkeys(e["known_user"] + e["known_global"]))[:MAX_KNOWN_FILES]}


def _resolved_ok(r):
    try:
        _engine_import("hub").found_options(r)
    except (ValueError, TypeError, AttributeError):
        return False
    return all(len(r.get(k) or []) <= MAX_KNOWN_FILES for k in ("known_user", "known_global"))


def _check_machine(e):
    hub = _engine_import("hub")
    if not isinstance(e, dict) or set(e) != set(MACHINE_KEYS):
        return False
    if not isinstance(e["name"], str) or not hub.NAME_RE.match(e["name"]) or e["name"] == hub.LOCAL:
        return False
    if _typed(e["ssh"]) is None or not (e["ssh_port"] is None or (type(e["ssh_port"]) is int
                                                                  and 1 <= e["ssh_port"] <= 65535)):
        return False
    if not isinstance(e["key_alias"], str) or not all(isinstance(e[k], list) for k in ("known_user", "known_global")):
        return False
    if e["os"] not in MACHINE_OS or e["control"] not in hub.CONTROL_VALUES or e["state"] not in MACHINE_STATES:
        return False
    if not (_num(e["first_seen"]) and _num(e["last_seen"])) \
            or not all(e[k] is None or _num(e[k]) for k in ("allowed_at", "last_ok")):
        return False
    if not (e["kit_version"] is None or (isinstance(e["kit_version"], str) and KIT_VERSION_RE.match(e["kit_version"]))):
        return False
    return _resolved_ok(machine_resolved(e)) if isinstance(e["port"], int) else False


def _check_ignored(row):
    return (isinstance(row, dict) and set(row) == {"identity", "pids", "until"} and isinstance(row["identity"], str)
            and IDENTITY_RE.match(row["identity"]) is not None and isinstance(row["pids"], list)
            and len(row["pids"]) <= MAX_IGNORED_PIDS and _num(row["until"])
            and all(type(p) is int and p > 0 for p in row["pids"]))


def parse_machines(text):
    """(machines, ignored) from the file's text; ValueError when anything in it fails a check (the whole file is
    then refused: never a half-checked machine)."""
    data = json.loads(text)
    if not isinstance(data, dict) or data.get("version") != MACHINES_VERSION or set(data) != {"version", "machines",
                                                                                            "ignored"}:
        raise ValueError("not a version %d machines file" % MACHINES_VERSION)
    machines, ignored = data["machines"], data["ignored"]
    if not isinstance(machines, list) or not isinstance(ignored, list):
        raise ValueError("machines and ignored must be lists")
    if len(machines) > MAX_MACHINES or len(ignored) > MAX_IGNORED:
        raise ValueError("more entries than the hub keeps")
    if not all(_check_machine(e) for e in machines) or not all(_check_ignored(r) for r in ignored):
        raise ValueError("a bad entry")
    names = [e["name"] for e in machines]
    idents = [machine_resolved(e)["identity"] for e in machines]
    if len(set(names)) != len(names) or len(set(idents)) != len(idents):
        raise ValueError("a name or a machine appears twice")
    return machines, ignored


class Machines:
    """`<kit home>/hub-machines.json` (HUB-REMOTE § 1.5): the machines the hub found and remembers, kept apart from
    `hosts.conf`. Mode 0600 (Windows: an owner-only ACL), written by write-then-rename under `hub-machines.lock`.
    Changes are made in memory; `with store.transaction():` re-reads the file under the lock, runs them and writes.
    A broken file is renamed `hub-machines.json.bad`; the store then starts empty and `error` says so in plain words."""

    def __init__(self, path=None, taken=()):
        self.path = str(path or machines_path())
        self.lock_path = os.path.join(os.path.dirname(self.path), "hub-machines.lock")
        self.taken = set(taken)  # hosts.conf names
        self.machines, self.ignored, self.error, self.full = [], [], None, False
        self.load()

    # ---- file ----
    def load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                text = f.read(1024 * 1024 + 1)
        except FileNotFoundError:
            self.machines, self.ignored = [], []
            return
        try:
            if len(text) > 1024 * 1024:
                raise ValueError("too large")
            self.machines, self.ignored = parse_machines(text)
        except ValueError:
            self.machines, self.ignored, self.error = [], [], BROKEN_TEXT
            _engine_import("os_compat").replace(self.path, self.path + ".bad")

    def save(self, now=None):
        os_compat = _engine_import("os_compat")
        now = time.time() if now is None else now
        self.ignored = [r for r in self.ignored if r["until"] > now][-MAX_IGNORED:]
        data = json.dumps({"version": MACHINES_VERSION, "machines": self.machines, "ignored": self.ignored},
                          indent=1, sort_keys=True).encode("utf-8") + b"\n"
        folder = os.path.dirname(self.path)
        if not os.path.isdir(folder):
            os_compat.private_dir(folder)
        import tempfile
        fd, tmp = tempfile.mkstemp(prefix="hub-machines.", suffix=".tmp", dir=folder)
        try:
            if os_compat.IS_WINDOWS:  # the owner-only ACL goes on while the file is still empty (as tokens.json)
                os.close(fd)
                fd = None
                if not os_compat.owner_only(tmp):
                    raise OSError("icacls could not restrict %s to the current user" % tmp)
                fd = os.open(tmp, os.O_WRONLY | os.O_TRUNC | getattr(os, "O_BINARY", 0))
            else:
                os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as f:
                fd = None
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os_compat.replace(tmp, self.path)
        except BaseException:
            if fd is not None:
                os.close(fd)
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    class _Txn:
        def __init__(self, store, now):
            self.store, self.now, self.lock = store, now, None

        def __enter__(self):
            self.lock = _engine_import("os_compat").lock(self.store.lock_path, wait=10)
            self.lock.__enter__()
            if not self.lock.ok:
                self.lock.__exit__(None, None, None)
                raise OSError("the machines file is locked by another writer")
            self.store.load()
            return self.store

        def __exit__(self, kind, *rest):
            try:
                if kind is None:
                    self.store.save(self.now)
            finally:
                self.lock.__exit__(None, None, None)

    def transaction(self, now=None):
        return Machines._Txn(self, now)

    # ---- reading ----
    def get(self, name):
        return next((e for e in self.machines if e["name"] == name), None)

    def by_identity(self, identity):
        return next((e for e in self.machines if machine_resolved(e)["identity"] == identity), None)

    def ignoring(self, identity, pids, now):
        """True while a Remove or Not now row holds IDENTITY back: only the sessions open then (a new pid finds it)."""
        pids = set(pids)
        return any(r["identity"] == identity and r["until"] > now and pids <= set(r["pids"]) for r in self.ignored)

    # ---- changes (in memory; persist with transaction()) ----
    def _name(self, typed_dest, hostname):
        hub = _engine_import("hub")
        if typed_dest != hostname:
            base = typed_dest
        elif IP_RE.search(hostname):
            base = hostname
        else:
            base = hostname.split(".")[0] or hostname
        base = re.sub(r"[^A-Za-z0-9._-]", "-", base)[:60] or "machine"
        taken = self.taken | {hub.LOCAL} | {e["name"] for e in self.machines}
        name, n = base, 2
        while name in taken or not hub.NAME_RE.match(name):
            name, n = "%s-%d" % (base, n), n + 1
        return name

    def add(self, ssh, ssh_port, resolved, now):
        """Remember (or refresh) the machine a session to SSH goes to, with the values `resolve()` checked. The
        entry, or None when the values fail the checks or the hub already keeps MAX_MACHINES (`full` is then set)."""
        typed = _typed(ssh)
        if typed is None or not (ssh_port is None or (type(ssh_port) is int and 1 <= ssh_port <= 65535)):
            return None
        if not isinstance(resolved, dict) or not _resolved_ok(resolved):
            return None
        alias = resolved.get("hostkeyalias") or ""
        values = {"port": resolved["port"], "user": resolved["user"], "host": resolved["hostname"], "key_alias": alias,
                  "known_user": list(resolved.get("known_user") or []),
                  "known_global": list(resolved.get("known_global") or []), "last_seen": now}
        e = self.by_identity("%s@%s:%d" % (resolved["user"], resolved["hostname"], resolved["port"]))
        if e is not None:
            e.update(values)
            return e
        if len(self.machines) >= MAX_MACHINES:
            self.full = True
            return None
        e = dict(values, name=self._name(typed[1], resolved["hostname"]), ssh=ssh, ssh_port=ssh_port, os="unknown",
                 control="off", state="found", first_seen=now, allowed_at=None, last_ok=None, kit_version=None)
        self.machines.append(e)
        return e

    def allow(self, name, now, kit_version=None, os_name=None):
        """The probe got a valid summary: the machine is allowed (kept with no session open)."""
        e = self.get(name)
        if e is None:
            return None
        if e["state"] != "allowed":
            e["state"], e["allowed_at"] = "allowed", now
        e["last_ok"] = now
        if kit_version is not None and KIT_VERSION_RE.match(str(kit_version)):
            e["kit_version"] = str(kit_version)
        if os_name in MACHINE_OS:
            e["os"] = os_name
        return e

    def set_control(self, name, level):
        e = self.get(name)
        if e is None or level not in _engine_import("hub").CONTROL_VALUES:
            return False
        e["control"] = level
        return True

    def sessions_seen(self, identities, now):
        """Mark the machines with an SSH session open now; drop a `found` one FOUND_KEEP after its last session.
        True when something changed."""
        changed, keep = False, []
        for e in self.machines:
            if machine_resolved(e)["identity"] in identities:
                e["last_seen"], changed = now, True
            elif e["state"] == "found" and now - e["last_seen"] > FOUND_KEEP:
                changed = True
                continue
            keep.append(e)
        self.machines = keep
        return changed

    def _ignore(self, identity, pids, now):
        pids = sorted({p for p in pids if type(p) is int and p > 0})[:MAX_IGNORED_PIDS]
        self.ignored = [r for r in self.ignored if r["identity"] != identity]
        self.ignored.append({"identity": identity, "pids": pids, "until": now + IGNORE_FOR})
        self.ignored = self.ignored[-MAX_IGNORED:]

    def hide(self, name, pids, now):
        """"Not now": hold the machine back from the sessions open now, without deleting it."""
        e = self.get(name)
        if e is None:
            return False
        self._ignore(machine_resolved(e)["identity"], pids, now)
        return True

    def remove(self, name, pids, now):
        """"Remove": delete the entry and hold it back from the sessions open now (PIDS), so it does not come back
        from the session that is still open; a new session finds it again."""
        e = self.get(name)
        if e is None:
            return False
        self.machines.remove(e)
        self._ignore(machine_resolved(e)["identity"], pids, now)
        return True


# ---- the finder loop (HUB-REMOTE § 1.6) -------------------------------------------------------------------------

PROBE_FAST = 15  # a found machine is probed every 15 s for the first 10 minutes after first sight
PROBE_FAST_FOR = 600
PROBE_SLOW = 300  # then every 5 minutes while a session to it is open
CHECK_NOW_EVERY = 5  # "Check now" probes at once, at most once every 5 s
KNOWN_TTL = 60  # a known_hosts answer is reused for a minute (the user may add the host key meanwhile)
MAX_DESTS = 64  # distinct destinations resolved per read: a flood of planted sessions stays bounded


class Finder:
    """The hub's machine-finding loop (HUB-REMOTE § 1.6), run in the poller's thread in hub mode only. Each
    `tick(now)` (wall-clock seconds) reads the hub user's own SSH processes when the read interval has passed
    (`read_interval()`: 15 s, 60 s with the Windows fallback), reads each destination, resolves it, keeps only
    machines whose host key is known and that are not `hosts.conf` hosts, remembers them in STORE, probes the
    `found` ones as scheduled (§ 1.4) with at most MAX_PARALLEL probes at once (SLOTS, shared with the poller),
    and marks a machine allowed when the hub key works. Allowed machines are the poller's from then on; closing
    a session changes nothing for them. Only `{dest, user, port}` of a process is kept, never its argv."""

    def __init__(self, store, hosts=(), key=None, ssh=None, slots=None, probe_fn=None, procs_fn=None):
        import threading
        self.store, self.hosts, self.key, self.ssh = store, list(hosts), key, ssh
        self.slots = slots or threading.BoundedSemaphore(_hub().MAX_PARALLEL)
        self.probe_fn, self.procs_fn = probe_fn or probe, procs_fn or procs
        self.next_read = None
        self.now = 0
        self.open = {}  # identity -> pids of the sessions open at the last read
        self.hints = []  # [{kind: "jump" | "putty", ssh}] for sessions the hub does not probe
        self.probed, self.results, self.asked = {}, {}, {}
        self._known = {}  # identity -> (time, bool)
        self.full = False

    # ---- one round ----
    def tick(self, now=None):
        now = time.time() if now is None else now
        self.now = now
        if self.next_read is not None and now < self.next_read and not self.asked:
            return self.view()
        if self.next_read is None or now >= self.next_read:
            sessions = self._read(now)
            self.next_read = now + read_interval()
        else:  # "Check now" between two reads: the sessions of the last read
            sessions = None
        due = []
        with self.store.transaction(now):
            if sessions is not None:
                self.store.full = False
                self.store.sessions_seen(set(sessions), now)
                for ident, s in sessions.items():
                    if not self.store.ignoring(ident, s["pids"], now):
                        self.store.add(s["ssh"], s["ssh_port"], s["resolved"], now)
                self.full = self.store.full
            for e in self.store.machines:
                ident = machine_resolved(e)["identity"]
                if e["state"] == "found" and ident in self.open and not self.store.ignoring(ident, self.open[ident], now) \
                        and self._due(ident, e, now):
                    due.append((e["name"], ident, machine_resolved(e)))
        got = self._probe_all(due, now)
        allowed = [(name, got[ident]) for name, ident, _ in due if got.get(ident, {}).get("result") == "allowed"]
        if allowed:
            with self.store.transaction(now):
                for name, res in allowed:
                    self.store.allow(name, now, kit_version=(res.get("dump") or {}).get("kit_version"),
                                     os_name=res.get("system"))
        self._forget(now)
        return self.view()

    def _read(self, now):
        """{identity: {ssh, ssh_port, resolved, pids}} of the sessions the hub may probe; sets `open` and `hints`."""
        dests = {}
        for row in self.procs_fn(now=now):
            p = parse_ssh_argv(row.get("argv"))
            if p is not None:
                dests.setdefault((p["dest"], p["user"], p["port"]), []).append(row)
        taken = self._taken(now)
        sessions, hints, opened = {}, {}, {}
        for (dest, user, port), rows in list(dests.items())[:MAX_DESTS]:
            r = resolve(dest, user, port, now=now)
            if r is None or r["identity"] in taken:
                continue
            typed = "%s@%s" % (user, dest) if user else dest
            if r.get("jump"):
                hints.setdefault(r["identity"], {"kind": "jump", "ssh": typed})
                continue
            if not self._is_known(r, now):
                if any(row.get("exe") in PUTTY_NAMES for row in rows):
                    hints.setdefault(r["identity"], {"kind": "putty", "ssh": typed})
                continue
            s = sessions.setdefault(r["identity"], {"ssh": typed, "ssh_port": port, "resolved": r, "pids": []})
            s["pids"] += [row["pid"] for row in rows]
            opened[r["identity"]] = s["pids"]
        self.open, self.hints = opened, list(hints.values())
        return sessions

    def _taken(self, now):
        """The identities of the `hosts.conf` hosts, resolved the way the hub polls them (`-p` always given)."""
        out = set()
        for h in self.hosts:
            typed = _typed(h.get("ssh"))
            port = h.get("port") or 22
            if typed is not None:
                r = resolve(typed[1], typed[0], port if type(port) is int else None, now=now)
                if r is not None:
                    out.add(r["identity"])
        return out

    def _is_known(self, r, now):
        hit = self._known.get(r["identity"])
        if hit and now - hit[0] < KNOWN_TTL:
            return hit[1]
        ok = known(r)
        self._known[r["identity"]] = (now, ok)
        return ok

    # ---- the schedule (§ 1.4) ----
    def _due(self, ident, e, now):
        if ident in self.asked:
            return True
        last = self.probed.get(ident)
        if last is None:
            return True
        every = PROBE_FAST if now - e["first_seen"] < PROBE_FAST_FOR else PROBE_SLOW
        return now - last >= every

    def check_now(self, name, now=None):
        """"Check now" on a found card: probe at the next tick (at most once every 5 s). False when refused."""
        now = time.time() if now is None else now
        e = self.store.get(name)
        if e is None or e["state"] != "found":
            return False
        ident = machine_resolved(e)["identity"]
        last = max(self.asked.get(ident, -CHECK_NOW_EVERY), self.probed.get(ident, -CHECK_NOW_EVERY))
        if now - last < CHECK_NOW_EVERY:
            return False
        self.asked[ident] = now
        return True

    def _probe_all(self, due, now):
        """Probe the due machines, at most MAX_PARALLEL at once (the poller's slots when it passed them)."""
        import threading
        got, todo, lock = {}, list(due), threading.Lock()

        def worker():
            while True:
                with lock:
                    if not todo:
                        return
                    _name, ident, resolved = todo.pop(0)
                with self.slots:
                    try:
                        res = self.probe_fn(resolved, key=self.key, ssh=self.ssh)
                    except Exception:  # noqa: BLE001 - one machine's failure never stops the loop
                        res = {"result": "error", "system": "unknown", "banner": None,
                               "message": "the hub could not check this machine"}
                with lock:
                    got[ident] = res
        threads = [threading.Thread(target=worker, daemon=True)
                   for _ in range(min(len(due), _hub().MAX_PARALLEL))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        for _name, ident, _r in due:
            self.probed[ident] = now
            self.asked.pop(ident, None)
            res = got.get(ident) or {}
            self.results[ident] = {"result": res.get("result", "error"), "system": res.get("system", "unknown"),
                                   "banner": res.get("banner"), "message": res.get("message"), "at": now}
        return got

    def _forget(self, now):
        """Drop what the loop keeps in memory about machines the store no longer holds."""
        keep = {machine_resolved(e)["identity"] for e in self.store.machines}
        for d in (self.probed, self.results, self.asked):
            for ident in [i for i in d if i not in keep]:
                d.pop(ident, None)
        for ident in [i for i, v in self._known.items() if now - v[0] >= KNOWN_TTL]:
            self._known.pop(ident, None)

    # ---- what the page shows ----
    def view(self):
        """`{found, hints, full, error}`: the `found` machines with a session open and not held back by Remove or
        Not now, each with its last probe result; the hint rows; whether the hub keeps no more machines."""
        rows = []
        for e in self.store.machines:
            ident = machine_resolved(e)["identity"]
            if e["state"] != "found" or ident not in self.open or self.store.ignoring(ident, self.open[ident], self.now):
                continue
            res = self.results.get(ident) or {}
            rows.append({"name": e["name"], "ssh": e["ssh"], "identity": ident, "result": res.get("result"),
                         "system": res.get("system") or e["os"], "message": res.get("message"),
                         "checked": res.get("at"), "first_seen": e["first_seen"]})
        return {"found": rows, "hints": [dict(h) for h in self.hints], "full": self.full, "error": self.store.error}
