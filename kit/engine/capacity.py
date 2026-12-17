"""Capacity: how many more steps and heavy jobs this computer has room for right now (4.13).

    figures(disk_path)                      processors, load, memory, pressure and disk as they are now; each may be None
    decide(figs, jobs, ask, policy, now)    how many more jobs of one kind may start, and the one reason for no more
    reason_text(reason)                     that reason in plain words
    Register()                              the running and waiting jobs of every project on this computer
    take, bind, done, fit, show             one question each; the commands of the same names (--help)
    gate(argv)                              the command `run`, the working part of loopster/heavy.sh (§ 5)

Spec: CAPACITY.md §§ 1-3. `decide` and what it calls read no file, clock or process. Memory counts what
the running jobs have not used yet, so jobs that start together cannot outgrow it. Standard library only.
"""
import argparse
import contextlib
import hashlib
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common  # noqa: E402
import health  # noqa: E402

if os.path.dirname(HERE) not in sys.path:
    sys.path.append(os.path.dirname(HERE))      # the kit folder: os_compat.py, config.py
import os_compat  # noqa: E402

MB = 1024 * 1024
FIGURE_KEYS = ("cpus", "load1", "cpu_busy", "cpu_pressure", "mem_total_mb", "mem_free_mb", "memory_pressure",
               "disk_free_mb")
KINDS = {"worker": (500, 0.25), "shared": (3072, 1.0), "solo": (3072, 1.0)}        # expected peak MB, processor share
# Machine policy keys: key -> (lowest, highest). Not set or invalid: KEEP_SHARE and its limits, LOAD_FULL.
POLICY_RANGE = {"keep_free_memory_gb": (1, 512), "start_max_load_per_cpu": (0.5, 10)}
KEEP_SHARE, KEEP_MIN_MB, KEEP_MAX_MB, KEEP_MOST_SHARE = 0.20, 1024, 8192, 0.80
LOAD_FULL = 1.25             # load per processor
BUSY_FULL = 0.90             # Windows: part of the processors in use
CPU_PRESSURE_FULL = 60       # percent, 10 seconds
MEMORY_PRESSURE_SHORT = 10   # percent, 10 seconds; macOS gives 0, 50 or 100
UNKNOWN_USE_SECS = 120       # a job whose memory cannot be read: after this its use shows in the free memory
WIN_START_SECS = 15          # Windows: a job this young is not in the processor reading yet
PASS_SECS = 300              # nobody passes a heavy job that has waited this long
WIN_SAMPLE_SECS = 0.2

# Equal numbers: the first of these is the reason.
ORDER = ("policy", "setting", "heavy_waiting", "earlier", "unreadable", "memory_pressure", "memory", "cpu", "disk")
REASONS = {
    "memory": "memory allows no more",
    "memory_pressure": "memory is running short",
    "cpu": "the processors are busy",
    "disk": "disk space allows no more",
    "heavy_waiting": "heavy jobs are waiting for room",
    "earlier": "an earlier job goes first",
    "solo": "another solo job of this project is running",          # given by the gate, not by decide
    "setting": "your setting allows no more",
    "policy": "the machine policy allows no more",
    "unreadable": "this computer's figures cannot be read, so one at a time",
}


def reason_text(reason):
    return REASONS.get(reason, "")


# ---- the figures (§ 1) -------------------------------------------------------------------------------------------

def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _figures(**known):
    return {k: known.get(k) for k in FIGURE_KEYS}


def _cpus():
    n = os.cpu_count()
    if n and hasattr(os, "sched_getaffinity"):
        n = min(n, len(health._try(os.sched_getaffinity, 0) or ()) or n)
    return n


def _group_limits(read):
    """The tightest limits of this process's control group and its parents: (processors, total MB, free MB)."""
    cpus, total, free = [], [], []
    path = ""
    for line in (health._try(read, "/proc/self/cgroup") or "").splitlines():
        if line.startswith("0::"):
            path = line[3:].strip().strip("/")
    parts = [p for p in path.split("/") if p and p != ".."]
    for n in range(len(parts), -1, -1):
        base = "/".join(["/sys/fs/cgroup"] + parts[:n]) + "/"
        quota = (health._try(read, base + "cpu.max") or "").split()
        if len(quota) == 2 and quota[0].isdigit() and quota[1].isdigit() and int(quota[1]):
            cpus.append(max(1, math.ceil(int(quota[0]) / int(quota[1]))))
        most = (health._try(read, base + "memory.max") or "").strip()
        if not most.isdigit():
            continue
        total.append(int(most) // MB)
        used = (health._try(read, base + "memory.current") or "").strip()
        if used.isdigit():
            cache = 0                                        # file cache the system gives back when memory is needed
            for row in (health._try(read, base + "memory.stat") or "").splitlines():
                word = row.split()
                if len(word) == 2 and word[0] == "inactive_file" and word[1].isdigit():
                    cache = int(word[1])
            free.append(max(0, int(most) - max(0, int(used) - cache)) // MB)
    return min(cpus, default=None), min(total, default=None), min(free, default=None)


def _least(*values):
    return min((v for v in values if v is not None), default=None)


def linux_figures(read=health._read, cpus=None):
    load = health.parse_loadavg(health._try(read, "/proc/loadavg") or "")
    total, free = health.parse_meminfo(health._try(read, "/proc/meminfo") or "") or (None, None)
    g_cpus, g_total, g_free = _group_limits(read)
    return _figures(
        cpus=_least(cpus, g_cpus), load1=load[0] if load else None,
        cpu_pressure=health.parse_pressure(health._try(read, "/proc/pressure/cpu") or "", "avg10"),
        mem_total_mb=_least(total, g_total), mem_free_mb=_least(free, g_free),
        memory_pressure=health.parse_pressure(health._try(read, "/proc/pressure/memory") or "", "avg10"))


def macos_figures(run=health._run, loadavg=getattr(os, "getloadavg", None), cpus=None):
    f = health.macos_facts(run, loadavg, cpus)
    level = (health._try(run, ["sysctl", "-n", "kern.memorystatus_vm_pressure_level"]) or "").strip()
    return _figures(cpus=cpus, load1=f["load"][0] if f["load"] else None, mem_total_mb=f["mem_total_mb"],
                    mem_free_mb=f["mem_free_mb"], memory_pressure={"1": 0, "2": 50, "4": 100}.get(level))


def windows_figures(memory=health._win_memory_status, busy=lambda: health._win_busy(WIN_SAMPLE_SECS), cpus=None):
    total, physical, commit = health._try(memory) or (None, None, None)
    return _figures(cpus=cpus, cpu_busy=health._try(busy), mem_total_mb=total, mem_free_mb=_least(physical, commit))


def _disk_free(path):
    """Free MB on the disk of `path`, which need not exist yet."""
    path = os.path.abspath(path)
    while not os.path.exists(path) and os.path.dirname(path) != path:
        path = os.path.dirname(path)
    return shutil.disk_usage(path).free // MB


def _made_up(path):
    """Tests only: the figures from a JSON file instead of this computer's."""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = None
    return _figures(**{k: _num(d.get(k)) for k in FIGURE_KEYS} if isinstance(d, dict) else {})


def figures(disk_path=None):
    """This computer's figures now (§ 1). `disk_path`: where a new worktree would go; without it no disk is read."""
    if os.environ.get("LOOPSTER_CAPACITY_FIGURES"):
        return _made_up(os.environ["LOOPSTER_CAPACITY_FIGURES"])
    system, cpus = health.system_name(), _cpus()
    if system == "linux":
        f = linux_figures(cpus=cpus)
    elif system == "macos":
        f = macos_figures(cpus=cpus)
    elif system == "windows":
        f = windows_figures(cpus=cpus)
    else:
        load = health._try(os.getloadavg) if hasattr(os, "getloadavg") else None
        f = _figures(cpus=cpus, load1=load[0] if load else None)
    if disk_path:
        f["disk_free_mb"] = health._try(_disk_free, disk_path)
    return f


def free_again(figs):
    """The figures with the free memory of this moment. Asked after the running jobs were measured: a job that grew
    since the figures were read would otherwise count as grown while its memory still counts as free (§ 3.3)."""
    if _num(figs.get("mem_free_mb")) is None:
        return figs
    system = health.system_name()
    now = _made_up(os.environ["LOOPSTER_CAPACITY_FIGURES"]) if os.environ.get("LOOPSTER_CAPACITY_FIGURES") \
        else linux_figures() if system == "linux" else macos_figures() if system == "macos" \
        else windows_figures(busy=lambda: None) if system == "windows" else {}
    return figs if now.get("mem_free_mb") is None else dict(figs, mem_free_mb=now["mem_free_mb"])


# ---- the decision (§ 2) ------------------------------------------------------------------------------------------

def _level(policy, key):
    v = _num(policy.get(key)) if isinstance(policy, dict) else None
    lo, hi = POLICY_RANGE[key]
    return v if v is not None and lo <= v <= hi else None


def keep_free(total_mb, policy=None):
    """The memory in MB that stays free for everything outside Loopster."""
    gb = _level(policy, "keep_free_memory_gb")
    if gb is not None:
        return int(min(gb * 1024, total_mb * KEEP_MOST_SHARE))
    return int(min(KEEP_MAX_MB, max(KEEP_MIN_MB, total_mb * KEEP_SHARE)))


def _kind(job):
    return KINDS.get(job.get("kind"), KINDS["shared"])


def _need(job):
    return max(1, _num(job.get("need_mb")) or _kind(job)[0])


def _age(job, now):
    started = _num(job.get("started"))
    return 0 if started is None else max(0, now - started)


def to_come(job, now):
    """The part of a running job's expected memory that it does not use yet, in MB."""
    used = _num(job.get("used_mb"))
    if used is None:
        return round(_need(job) * max(0, 1 - _age(job, now) / UNKNOWN_USE_SECS))
    return max(0, round(_need(job) - used))


def _processors(figs, running, policy, now):
    """(load, load that counts as full), with the jobs the reading does not show yet."""
    cpus = _num(figs.get("cpus")) or 1
    load1, busy = _num(figs.get("load1")), _num(figs.get("cpu_busy"))
    full = (_level(policy, "start_max_load_per_cpu") or LOAD_FULL) * cpus
    if load1 is not None:
        return load1 + sum(_kind(j)[1] * math.exp(-_age(j, now) / 60) for j in running), full
    if busy is not None:
        return busy / 100 * cpus + sum(_kind(j)[1] for j in running if _age(j, now) < WIN_START_SECS), BUSY_FULL * cpus
    return float(sum(_kind(j)[1] for j in running)), full


def _waits_for_room(job):
    return job.get("state") == "waiting" and job.get("kind") != "worker" and job.get("wait_for") == "room"


def decide(figs, jobs, ask, policy=None, now=None):
    """How many more jobs like `ask` may start now (§ 2.5).

    `jobs`: the live jobs of this computer, without the one that asks. `checks` in the answer holds the number each
    check allows; a check that does not apply is left out. `start` is True when at least one may start; `floor` is True
    when only the rule "one always runs" allows it.
    """
    now = time.time() if now is None else now
    worker = ask.get("kind") == "worker"
    running = [j for j in jobs if j.get("state") != "waiting"]
    since = _num(ask.get("since"))
    since = now if since is None else since
    checks = {}

    if worker:
        most = _num(ask.get("policy_max")) or 0
        if most > 0:
            checks["policy"] = max(0, int(most) - sum(j.get("kind") == "worker" for j in running))
            if not ask.get("first") and any(j.get("state") == "waiting" and j.get("kind") == "worker"
                                            and j.get("wait_for") == "policy" for j in jobs):
                checks["policy"] = 0                         # a runner without a worker gets the next place
        limit = _num(ask.get("limit"))
        if limit is not None:
            checks["setting"] = max(0, int(limit) - int(_num(ask.get("running")) or 0))
        if any(_waits_for_room(j) for j in jobs):
            checks["heavy_waiting"] = 0
        tree = _num(ask.get("tree_mb"))
        disk = _num(ask.get("disk_free_mb"))
        disk = _num(figs.get("disk_free_mb")) if disk is None else disk
        if tree is not None and disk is not None:
            checks["disk"] = max(0, int((disk - (_num(ask.get("min_free_mb")) or 0)) // max(1, tree)))
    elif any(_waits_for_room(j) and (_num(j.get("since")) or now) < since and now - j["since"] >= PASS_SECS
             for j in jobs):
        checks["earlier"] = 0

    total, free = _num(figs.get("mem_total_mb")), _num(figs.get("mem_free_mb"))
    readable = bool(total) and free is not None
    coming = sum(to_come(j, now) for j in running)
    keep = room = None
    if readable:
        keep = keep_free(total, policy)
        room = int(free - keep - coming)
        checks["memory"] = max(0, int(room // _need(ask)))
    else:
        checks["unreadable"] = 0
    if (_num(figs.get("memory_pressure")) or 0) >= MEMORY_PRESSURE_SHORT:
        checks["memory_pressure"] = 0

    load, full = _processors(figs, running, policy, now)
    if load >= full or (_num(figs.get("cpu_pressure")) or 0) >= CPU_PRESSURE_FULL:
        checks["cpu"] = 0
    else:
        checks["cpu"] = math.ceil((full - load) / _kind(ask)[1] - 1e-9)

    reason = min((r for r in ORDER if r in checks), key=lambda r: checks[r])       # min keeps the first of equals
    more = checks[reason]
    if worker:
        always = bool(ask.get("first")) and checks.get("policy") != 0 and checks.get("disk") != 0
    else:
        always = "earlier" not in checks and all(j.get("kind") == "worker" for j in running)
    floor = more == 0 and always
    return {"more": more, "floor": floor, "start": more > 0 or floor, "reason": reason, "readable": readable,
            "keep_mb": keep, "room_mb": room, "to_come_mb": coming, "load": round(load, 2),
            "load_full": round(full, 2), "checks": checks}


# ---- processes (§§ 3.4-3.5) ----------------------------------------------------------------------------------------

def _linux_table():
    """pid -> (parent, start time) of every process; a process that has ended but is still listed is left out."""
    out = {}
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        text = health._try(health._read, "/proc/%s/stat" % name)
        f = text.rpartition(")")[2].split() if text else []
        if len(f) > 19 and f[0] not in "ZX":
            out[int(name)] = (int(f[1]), f[19])
    return out


def _linux_memory(pid):
    for line in health._read("/proc/%d/status" % pid).splitlines():
        if line.startswith("RssAnon:"):
            return int(line.split()[1]) / 1024
    return None


def parse_ps(text):
    """`ps -axo pid=,ppid=,rss=,lstart=` -> (pid -> (parent, start time), pid -> MB)."""
    table, memory = {}, {}
    for line in text.splitlines():
        f = line.split(None, 3)
        if len(f) == 4 and f[0].isdigit() and f[1].isdigit() and f[2].isdigit():
            table[int(f[0])] = (int(f[1]), " ".join(f[3].split()))
            memory[int(f[0])] = int(f[2]) / 1024
    return table, memory


def _win_table():
    """pid -> (parent, None); the creation time is asked per process, only where it is needed."""
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", wintypes.WCHAR * 260)]
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    for fn in (k.Process32FirstW, k.Process32NextW):
        fn.argtypes = (wintypes.HANDLE, ctypes.POINTER(Entry))
    k.CloseHandle.argtypes = (wintypes.HANDLE,)
    snap = k.CreateToolhelp32Snapshot(2, 0)                          # TH32CS_SNAPPROCESS
    if snap in (None, wintypes.HANDLE(-1).value):
        raise OSError("no process list")
    out = {}
    try:
        e = Entry()
        e.dwSize = ctypes.sizeof(Entry)
        more = k.Process32FirstW(snap, ctypes.byref(e))
        while more:
            out[e.th32ProcessID] = (e.th32ParentProcessID, None)
            more = k.Process32NextW(snap, ctypes.byref(e))
    finally:
        k.CloseHandle(snap)
    return out


def _win_memory(pid):
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
            (n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                                           "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                                           "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]
    k = os_compat._kernel32()
    k.K32GetProcessMemoryInfo.argtypes = (wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD)
    h = k.OpenProcess(os_compat.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return None
    try:
        c = Counters()
        c.cb = ctypes.sizeof(Counters)
        return c.PagefileUsage / MB if k.K32GetProcessMemoryInfo(h, ctypes.byref(c), c.cb) else None
    finally:
        k.CloseHandle(h)


class Processes:
    """The processes of this computer as they were at one moment. Tests give their own `table` and `memory`."""

    def __init__(self, table=None, memory=None, created=None):
        self._created = created
        if table is None:
            system = health.system_name()
            if system == "linux":
                table, memory = health._try(_linux_table), _linux_memory
            elif system == "windows":
                table, memory, self._created = health._try(_win_table), _win_memory, os_compat._win_process_created
            else:
                # One language and time zone: the start times are compared with those another process wrote.
                text = health._try(health._run, ["env", "LC_ALL=C", "TZ=UTC", "ps", "-axo",
                                                 "pid=,ppid=,rss=,lstart="])
                table, rss = parse_ps(text) if text else (None, {})
                memory = rss.get
        self.readable = bool(table)
        self.table, self._memory, self._children = table or {}, memory, None

    def start(self, pid):
        """The start time that tells a process from a later one with the same number; '' when unknown."""
        if pid not in self.table:
            return ""
        got = health._try(self._created, pid) if self._created else self.table[pid][1]
        return "" if got is None else str(got)

    def alive(self, pid, start):
        if not self.readable:
            return os_compat.pid_alive(pid)
        return pid in self.table and (not start or self.start(pid) in ("", start))

    def ancestors(self, pid):
        out = []
        while pid in self.table and pid not in out:
            out.append(pid)
            parent = self.table[pid][0]
            if not self._is_child(pid, parent):
                break
            pid = parent
        return out

    def _is_child(self, pid, parent):
        if not self._created:
            return True
        a, b = self.start(parent), self.start(pid)          # Windows reuses numbers: a child is never the older one
        return not (a.isdigit() and b.isdigit()) or int(b) >= int(a)

    def used(self, pid, without=()):
        """MB held by a process and everything below it, leaving out the trees of `without`; None when unreadable."""
        if self._children is None:
            self._children = {}
            for p, (parent, _) in self.table.items():
                self._children.setdefault(parent, []).append(p)
        total, seen, todo = None, set(), [pid] if pid in self.table else []
        while todo:
            p = todo.pop()
            if p in seen or (p != pid and p in without):
                continue
            seen.add(p)
            mb = health._try(self._memory, p)
            if mb is not None:
                total = (total or 0) + mb
            todo.extend(c for c in self._children.get(p, ()) if self._is_child(c, p))
        return None if total is None else round(total)


def _cgroup_used(cgroup, read=health._read):
    """MB of a job's own control group."""
    if not cgroup.startswith("/") or ".." in cgroup.split("/"):
        return None
    got = {}
    for line in (health._try(read, "/sys/fs/cgroup" + cgroup.rstrip("/") + "/memory.stat") or "").splitlines():
        word = line.split()
        if len(word) == 2 and word[0] in ("anon", "shmem") and word[1].isdigit():
            got[word[0]] = int(word[1])
    return round(sum(got.values()) / MB) if got else None


def _boot():
    """This boot's id where a start time alone does not tell two boots apart (Linux counts from the boot)."""
    return health.this_boot() if os.environ.get("LOOPSTER_BOOT_ID") or health.system_name() == "linux" else ""


def _namespace():
    return health._try(os.readlink, "/proc/self/ns/pid") or ""


# ---- the register (§ 3) --------------------------------------------------------------------------------------------

VERSION = 1
JOB_ID = re.compile(r"(worker|shared|solo)-[0-9]+-[0-9]+\Z")
NUMBERS = ("v", "holder", "pid", "since", "started", "beat", "need_mb", "used_mb", "peak_mb", "samples", "sampled_at")
LOCK_WAIT = 10               # seconds
BEAT_SECS = 60               # a waiting job that has not asked for this long is gone
FOREIGN_SECS = 2 * 3600      # a job of another process namespace cannot be checked: it counts this long at most
BROKEN_SECS = 600            # a file that cannot be read stays this long
PEAK_RUNS, PEAK_DAYS, PEAK_SAMPLES, PEAK_MARGIN, HEAVY_LEAST_MB = 10, 30, 3, 1.1, 256


def kit_home():
    try:
        import config
        return str(config.kit_home())
    except ImportError:
        return os.path.expanduser(os.environ.get("LOOPSTER_HOME") or os.path.join(
            os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude", "loopster"))


def machine_policy():
    """The machine policy as it stands in its file; `decide` checks each value it uses. {} when there is none."""
    path = os.path.join(kit_home(), "policy.json")
    try:
        import config
        path = config.get("LOOPSTER_POLICY", warn=False) or path
    except ImportError:
        path = os.environ.get("LOOPSTER_POLICY") or path
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def main_checkout(repo):
    """The project folder a repository path belongs to; its worktrees give the same one."""
    repo = os.path.realpath(repo)
    if os.path.isdir(os.path.join(repo, ".git")):
        return repo
    try:
        r = subprocess.run(["git", "-C", repo, "rev-parse", "--show-toplevel", "--git-common-dir"],
                           capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return repo
    lines = r.stdout.splitlines()
    if r.returncode or len(lines) != 2:
        return repo
    common_dir = os.path.realpath(os.path.join(repo, lines[1]))
    return os.path.dirname(common_dir) if os.path.basename(common_dir) == ".git" else os.path.realpath(lines[0])


def platform_id(root):
    """As controls.platform_id (a test compares them; loading controls.py would double the time of a question)."""
    root = str(root)
    return "%s-%s" % (os.path.basename(root.rstrip("/")) or "root", hashlib.sha1(root.encode()).hexdigest()[:6])


def parse_job(text):
    """A job's file as a dict, or None when it is not whole."""
    if not text.endswith("\n"):
        return None
    job = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep:
            job[key] = value
    try:
        for key in NUMBERS:
            if job.get(key):
                job[key] = _num(float(job[key])) if "." in job[key] else int(job[key])
            elif key in job:
                job[key] = None
    except ValueError:
        return None
    if job.get("kind") not in KINDS or job.get("state") not in ("waiting", "running"):
        return None
    return job if all(job.get(k) for k in ("v", "id", "pid", "need_mb")) else None


def job_text(job):
    def word(v):
        if v is None:
            return ""
        if isinstance(v, float):
            return "%.3f" % v
        return " ".join(str(v).split())
    return "".join("%s=%s\n" % (k, word(v)) for k, v in job.items())


def _writable(folder):
    try:
        os.makedirs(os.path.join(folder, "jobs"), mode=0o700, exist_ok=True)
        if os.name != "nt":
            os.chmod(folder, 0o700)
    except OSError:
        return False
    return os.access(folder, os.W_OK) and os.access(os.path.join(folder, "jobs"), os.W_OK)


class Register:
    """One folder per computer, one small file per job (§ 3.1).

    Where that folder cannot be written (a worker in a sandbox) the project's own folder is used; `root`, the main
    checkout, says which. `write=False` only looks and creates nothing.
    """

    def __init__(self, root=None, procs=None, now=None, write=True):
        own = os.path.join(root, "loopster", ".state", "capacity") if root else None
        self.folders = [os.environ.get("LOOPSTER_CAPACITY_DIR") or os.path.join(kit_home(), "capacity")]
        if own:
            self.folders.append(own)
        self.home = self.folders[0]
        if write and not _writable(self.home) and own and _writable(own):
            self.home = own
        self._given, self._seen, self._now, self.boot, self.ns = procs, None, now, _boot(), _namespace()

    @property
    def procs(self):
        self._seen = self._given or self._seen or Processes()
        return self._seen

    def now(self):
        return time.time() if self._now is None else self._now

    @contextlib.contextmanager
    def lock(self, wait=LOCK_WAIT):
        """Yields True when the lock was taken. It is never passed on to a program that is started."""
        try:
            held = os_compat.lock(os.path.join(self.home, "lock"), wait=wait).__enter__()
        except OSError:
            yield False
            return
        try:
            yield held.ok
        finally:
            held.__exit__()

    # one file
    def _path(self, job):
        return os.path.join(job.get("_dir") or self.home, "jobs", job["id"])

    def write(self, job):
        if (job.get("v") or VERSION) > VERSION:
            return                                                   # a newer kit's file: count it, leave it alone
        path = self._path(job)
        os_compat.write_text(path + ".tmp", job_text({k: v for k, v in job.items() if k != "_dir"}))
        os_compat.replace(path + ".tmp", path)

    def remove(self, job):
        with contextlib.suppress(OSError):
            os.unlink(self._path(job))

    def read(self, job_id):
        if not JOB_ID.match(job_id or ""):
            return None
        for folder in self.folders:
            text = health._try(health._read, os.path.join(folder, "jobs", job_id))
            job = parse_job(text) if text else None
            if job and job["id"] == job_id:
                return dict(job, _dir=folder)
        return None

    def new(self, kind, root, pid, **more):
        """A job's fields, not written yet."""
        # With this process's number: two questions for one `pid` in the same millisecond are two jobs.
        now, n = self.now(), int("%d%07d" % (self.now() * 1000, os.getpid()))
        while any(os.path.exists(os.path.join(f, "jobs", "%s-%d-%d" % (kind, pid, n))) for f in self.folders):
            n += 1
        return dict({"v": VERSION, "id": "%s-%d-%d" % (kind, pid, n), "kind": kind, "state": "waiting",
                     "wait_for": "", "platform": platform_id(root), "root": root, "step": "", "name": "",
                     "holder": pid, "pid": pid, "pstart": self.procs.start(pid), "boot": self.boot, "ns": self.ns,
                     "cgroup": "", "since": now, "started": None, "beat": now, "need_mb": KINDS[kind][0],
                     "used_mb": None, "peak_mb": None, "samples": 0, "sampled_at": None}, **more)

    # all files
    def _dead(self, job):
        if job.get("boot") and self.boot and job["boot"] != self.boot:
            return True
        if job["state"] == "waiting" and self.now() - (job.get("beat") or job.get("since") or 0) > BEAT_SECS:
            return True
        if job.get("ns") and self.ns and job["ns"] != self.ns:
            return self.now() - (job.get("started") or job.get("since") or 0) > FOREIGN_SECS
        return not self.procs.alive(job["pid"], job.get("pstart"))

    def _measure(self, jobs):
        """Each running job's memory now, without the part of another registered job (§ 3.5)."""
        mine = [j for j in jobs if not (j.get("ns") and self.ns and j["ns"] != self.ns)]
        roots = {j["pid"] for j in mine if j["state"] == "running" and j["pid"] != j.get("holder")}
        for j in mine:
            if j["state"] != "running":
                continue
            used = _cgroup_used(j["cgroup"]) if j.get("cgroup") else None
            if used is None and j["pid"] in roots:                   # else its own process is not known yet
                used = self.procs.used(j["pid"], roots)
            j["used_mb"] = used
            if used is not None:
                j["peak_mb"] = max(used, j.get("peak_mb") or 0)
                j["samples"] = (j.get("samples") or 0) + 1
                j["sampled_at"] = self.now()

    def jobs(self, change=True):
        """The live jobs, measured now. With `change` (only under the lock) the dead are removed and readings kept."""
        self._seen = None                                            # the processes of this moment
        live, dead = [], []
        for folder in self.folders:
            try:
                names = sorted(os.listdir(os.path.join(folder, "jobs")))
            except OSError:
                continue
            for name in names:
                path = os.path.join(folder, "jobs", name)
                text = health._try(health._read, path)
                job = parse_job(text) if text is not None and JOB_ID.match(name) else None
                if job is None or job["id"] != name:
                    if change:
                        with contextlib.suppress(OSError):
                            if time.time() - os.path.getmtime(path) > BROKEN_SECS:
                                os.unlink(path)
                    continue
                job["_dir"] = folder
                (dead if self._dead(job) else live).append(job)
        self._measure(live)
        if change:
            for job in dead:
                with contextlib.suppress(OSError):
                    self.keep_peak(job)
                self.remove(job)
            for job in live:
                if job["state"] == "running":
                    with contextlib.suppress(OSError):               # a sandbox may only read the other folder
                        self.write(job)
        return live

    # learned peaks (§ 3.6)
    def peaks(self):
        """`<platform>/<kind>/<name>` -> [[epoch, MB], …], the last runs that still count."""
        try:
            with open(os.path.join(self.home, "peaks.json"), encoding="utf-8") as f:
                d = json.load(f)
            items = d["peaks"].items()
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return {}
        out = {}
        for key, runs in items:
            runs = [r for r in runs if isinstance(r, list) and len(r) == 2 and _num(r[0]) is not None
                    and _num(r[1]) is not None and self.now() - r[0] <= PEAK_DAYS * 86400] \
                if isinstance(runs, list) else []
            if runs:
                out[key] = runs[-PEAK_RUNS:]
        return out

    def keep_peak(self, job, exit_code=None, oom=False):
        """Remember what a job that has ended needed. Only under the lock."""
        peak, need = job.get("peak_mb") or 0, _need(job)
        if oom:
            peak = 1.5 * max(peak, need)
        elif job.get("state") != "running" or (job.get("samples") or 0) < PEAK_SAMPLES \
                or not (exit_code == 0 or peak > need):
            return
        peaks = self.peaks()
        key = _peak_key(job)
        peaks[key] = (peaks.get(key, []) + [[int(self.now()), round(peak)]])[-PEAK_RUNS:]
        path = os.path.join(self.home, "peaks.json")
        os_compat.write_text(path + ".tmp", json.dumps({"v": 1, "peaks": peaks}, indent=1, sort_keys=True) + "\n")
        os_compat.replace(path + ".tmp", path)

    def expected(self, job, figs, policy=None, mem_mb=None):
        """The most memory a job is expected to need, in MB."""
        least = KINDS["worker"][0] if job["kind"] == "worker" else HEAVY_LEAST_MB
        runs = self.peaks().get(_peak_key(job))
        known = [mem_mb] if mem_mb else []
        if runs:
            known.append(max(least, math.ceil(PEAK_MARGIN * max(r[1] for r in runs) - 1e-9)))
        need = max(known) if known else KINDS[job["kind"]][0]
        total = _num(figs.get("mem_total_mb"))
        return max(1, min(need, int(total - keep_free(total, policy)))) if total else need


def _peak_key(job):
    name = "worker" if job["kind"] == "worker" else job.get("name") or "job"
    return "%s/%s/%s" % (job.get("platform") or "", job["kind"], name)


# ---- a job's name and size (§§ 3.5, 3.7) ---------------------------------------------------------------------------

SKIP_WORD = re.compile(r"(env|nice|node|sh|bash|python[0-9.]*)\Z")
PACKAGE_TOOLS = ("npm", "pnpm", "yarn", "npx", "bun", "bunx", "pip", "pip3", "pipx", "uv", "uvx", "poetry")
TWO_WORDS = PACKAGE_TOOLS + ("go", "make", "cargo", "docker")
INLINE = {"sh": re.compile(r"-[a-z]*c\Z"), "python": re.compile(r"-[A-Za-z]*c\Z"),
          "node": re.compile(r"(-e|-p|-pe|--eval|--print)\Z")}


def clean_name(text):
    return re.sub(r"[^a-z0-9._-]+", "-", text.lower()).strip("-.")[:40] or "job"


def job_name(argv):
    """A short name for a command, the same at every run. Options and later words are never in it: they may be secret."""
    i, inline = 0, None
    while i < len(argv):
        word = argv[i]
        base = re.split(r"[/\\]", word)[-1].lower()
        base = base[:-4] if base.endswith(".exe") else base
        if inline and inline.match(word):
            return "cmd-" + hashlib.sha1(" ".join(argv[i + 1:i + 2]).encode("utf-8", "replace")).hexdigest()[:6]
        if SKIP_WORD.match(base):
            inline = INLINE["python" if base.startswith("python") else "node" if base == "node" else "sh"]
        elif not word.startswith("-") and not re.match(r"[A-Za-z_][A-Za-z0-9_]*=|-?[0-9]+\Z", word):
            after = argv[i + 1:i + 3]
            if base in PACKAGE_TOOLS and after[:1] == ["run"]:
                after = after[1:]
            if base in TWO_WORDS and after and re.match(r"[A-Za-z0-9][A-Za-z0-9._:-]*\Z", after[0]):
                return clean_name(base + "-" + after[0])
            return clean_name(base)
        i += 1
    return "job"


def parse_size(text):
    """`3250M`, `3G`, `1.5G` or a bare number of MB -> MB; ValueError otherwise."""
    m = re.match(r"([0-9]{1,9})([Mm]?)\Z|([0-9]{1,6}(?:\.[0-9]{1,3})?)[Gg]\Z", text or "")
    mb = 0 if not m else int(m.group(1)) if m.group(1) else round(float(m.group(3)) * 1024)
    if mb < 1:
        raise ValueError("not a size: %r (write it as 3250M or 1.5G)" % text)
    return mb


# ---- questions (§§ 3.3, 3.7) ---------------------------------------------------------------------------------------

def tree_mb(root):
    """Size of the tracked files, what a new worktree needs; kept for an hour. None when git does not say."""
    path = os.path.join(root, "loopster", ".state", "tree-size")
    with contextlib.suppress(OSError, ValueError):
        if 0 <= time.time() - os.path.getmtime(path) < 3600:
            return int(health._read(path))
    try:
        r = subprocess.run(["git", "-C", root, "ls-tree", "-r", "-l", "HEAD"], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode:
        return None
    total = 0
    for line in r.stdout.splitlines():
        word = line.split(None, 4)
        if len(word) > 3 and word[3].isdigit():
            total += int(word[3])
    size = max(1, math.ceil(total / MB))
    with contextlib.suppress(OSError):
        os_compat.write_text(path, "%d\n" % size)
    return size


def _setting(root, key):
    """An effective setting of a project, or None when it cannot be read."""
    def read():
        import controls
        return controls.get_value(os.path.join(root, "loopster"), key)
    return health._try(read)


def _whole(value):
    """A whole number, or None (`auto`, empty, unreadable)."""
    text = str(value)
    return int(text) if text.isdigit() else None


def ask_room(reg, job, ask, figs, policy=None, mem_mb=None, always=False, wait_for=None):
    """§ 3.3: look, decide and register in one go, so two starters never count the same memory.

    `job` is written as running when it may start. Otherwise `wait_for(reason)` names what it waits for and it is
    written as waiting; without it, or when that gives nothing, the job is taken off the register.
    """
    with reg.lock() as held:
        if held:
            jobs = [j for j in reg.jobs() if j["id"] != job["id"]]
            figs = free_again(figs)
            job["need_mb"] = reg.expected(job, figs, policy, mem_mb)
        else:                                                        # one at a time: as unreadable figures
            jobs, figs = [j for j in reg.jobs(change=False) if j["id"] != job["id"]], {}
            job["need_mb"] = mem_mb or job["need_mb"]
        ask = dict(ask, kind=job["kind"], platform=job["platform"], need_mb=job["need_mb"], since=job["since"])
        answer = decide(figs, jobs, ask, policy, reg.now())
        started = always or answer["start"]
        waits = "" if started or not wait_for else wait_for(answer["reason"]) or ""
        job["beat"] = reg.now()
        if started:
            job.update(state="running", wait_for="", started=reg.now())
        elif waits:
            job.update(state="waiting", wait_for=waits)
        if started or waits:
            reg.write(job)
        else:
            reg.remove(job)
    return dict(answer, started=started)


def take(repo, step, pid, limit=None, running=0, policy_max=0, disk=False, min_free_mb=None, always=False,
         reg=None, figs=None):
    """One more worker for a runner (§ 4.2). `more` in the answer: how many may start after this one."""
    root = main_checkout(repo)
    reg = reg or Register(root)
    if figs is None:
        figs = figures(os.path.join(root, "loopster", ".worktrees") if disk else None)
    ask = {"first": running == 0, "running": running, "limit": limit, "policy_max": policy_max}
    if disk:
        if min_free_mb is None:
            min_free_mb = _whole(_setting(root, "LOOPSTER_MIN_FREE_MB")) or 0
        ask.update(tree_mb=tree_mb(root), min_free_mb=min_free_mb)
    job = None
    for name in _names(reg.home):                                    # this runner may wait for the policy already
        old = reg.read(name) if name.startswith("worker-%d-" % pid) else None
        if old and old["state"] == "waiting" and old["platform"] == platform_id(root) and not reg._dead(old):
            job = dict(old, step=step)
    job = job or reg.new("worker", root, pid, step=step, name="worker")
    answer = ask_room(reg, job, ask, figs, machine_policy(), always=always,
                      wait_for=lambda reason: "policy" if reason == "policy" and running == 0 else "")
    started = answer["started"]
    more = max(0, answer["more"] - 1) if started else 0
    return {"id": job["id"] if started else "", "more": more, "total": running + started + more,
            "floor": answer["floor"], "reason": answer["reason"], "text": reason_text(answer["reason"])}


def _names(folder):
    try:
        return sorted(os.listdir(os.path.join(folder, "jobs")))
    except OSError:
        return []


def bind(job_id, pid, cgroup="", reg=None, root=None):
    """The job's own process is known now. A job that is not registered any more is fine."""
    reg = reg or Register(root)
    reg._seen = None
    with reg.lock():
        job = reg.read(job_id)
        if job:
            # A process that has ended already: a start time nobody has, so a later one with its number is not it.
            job.update(pid=pid, pstart=reg.procs.start(pid) or "ended", cgroup=cgroup)
            reg.write(job)


def done(job_id, exit_code=None, oom=False, reg=None, root=None):
    """The job has ended: keep its peak, free its place. A job that is not registered any more is fine."""
    reg = reg or Register(root)
    with reg.lock():
        job = reg.read(job_id)
        if job:
            try:
                with contextlib.suppress(OSError):
                    reg.keep_peak(job, exit_code, oom)
            finally:
                reg.remove(job)


def inside(jobs, procs, pid=None):
    """The running heavy job this process is part of, or None (§ 5.3)."""
    heavy = [j for j in jobs if j["kind"] != "worker" and j["state"] == "running"]
    for j in heavy:
        if j["id"] == os.environ.get("LOOPSTER_HEAVY_JOB"):
            return j
    above = procs.ancestors(os.getpid() if pid is None else pid)
    return next((j for p in above for j in heavy if p == j["pid"]), None)


def fit(size_mb, most, reg=None, figs=None, policy=None, pid=None, root=None):
    """How many copies of one size a script may start now (§ 5.5). Inside a heavy job that job's expected memory is
    raised to hold them, so others see it as taken."""
    reg = reg or Register(root)
    figs = figures() if figs is None else figs
    policy = machine_policy() if policy is None else policy
    with reg.lock() as held:
        jobs = reg.jobs(change=held)
        mine = inside(jobs, reg.procs, pid)
        above = reg.procs.ancestors(os.getpid() if pid is None else pid)
        others = [j for j in jobs if j is not mine]
        checks = decide(free_again(figs) if held else {}, others, {"kind": "shared", "need_mb": size_mb}, policy,
                        reg.now())["checks"]
        n = min([most] + [checks[c] for c in ("unreadable", "memory_pressure", "memory", "cpu") if c in checks])
        # The worker that runs this script is no reason to start nothing: it would wait for itself.
        alone = not any(j["state"] == "running" and j["pid"] not in above for j in others)
        if mine or alone:
            n = max(1, n)
        if mine and held:
            mine["need_mb"] = max(_need(mine), (mine.get("used_mb") or 0) + n * size_mb)
            reg.write(mine)
    return n


SHOWN = ("id", "kind", "state", "wait_for", "platform", "step", "name", "pid", "since", "started", "need_mb",
         "used_mb", "peak_mb")


def show(repo=None, reg=None, figs=None, running=0, setting=None):
    """What fits now, for a worker and for a heavy job, with the figures and the jobs. Changes nothing.

    `running`: the steps the caller knows of; it counts when the register holds fewer of them (a runner that started
    before its Loopster had one). `setting`: LOOPSTER_PARALLEL when the caller has read it already.
    """
    root = main_checkout(repo) if repo else None
    reg = reg or Register(root, write=False)
    jobs = reg.jobs(change=False)
    figs = figures(root) if figs is None else figs
    policy = machine_policy()
    here = platform_id(root) if root else ""
    running = max(running, sum(j["kind"] == "worker" and j["state"] == "running" and j["platform"] == here
                               for j in jobs))
    if setting is None and root:
        setting = _setting(root, "LOOPSTER_PARALLEL")
    limit = _whole(setting)
    worker = {"kind": "worker", "platform": here, "first": running == 0, "running": running, "limit": limit,
              "policy_max": _whole(policy.get("max_active_workers")) or 0}
    heavy = {"kind": "shared", "platform": here}
    for ask in (worker, heavy):
        ask["need_mb"] = reg.expected(dict(ask, name="?"), figs, policy)
    return {"worker": decide(figs, jobs, worker, policy, reg.now()), "heavy": decide(figs, jobs, heavy, policy, reg.now()),
            "parallel": str(setting or ""), "running": running, "platform": here,
            "figures": figs, "cpu_pressure_full": CPU_PRESSURE_FULL, "read_at": round(reg.now()),
            "jobs": [{k: j.get(k) for k in SHOWN} for j in jobs]}


# ---- the gate for heavy jobs (§ 5) ---------------------------------------------------------------------------------

GATE_USAGE = "usage: loopster/heavy.sh [-w <seconds>] [--name <kind>] [--mem <size>] shared|solo <command> [args...]"
NO_ROOM, WRONG_USAGE, CANNOT_RUN, NOT_FOUND, GATE_BROKEN = 75, 64, 126, 127, 70
LOOK_SECS, LOOK_LATER_SECS = 2, 5        # between two questions: in the first minute, after it
TURN_SECS = 0.5                          # between two tries for the project's solo turn
SAMPLE_SECS = 5
RAISE_SCORE = '{ echo 500 >/proc/self/oom_score_adj; } 2>/dev/null; exec "$@"'


class Stopped(BaseException):
    """A signal came before the command was started. No `except Exception` on its way may swallow it: the job would go
    on waiting."""


def _say(text):
    print("heavy: " + text, file=sys.stderr, flush=True)


def _gate_arguments(argv):
    """(options, kind, command); ValueError with the reason when they are wrong."""
    opts, argv = {"--loop-dir": None, "-w": None, "--name": None, "--mem": None}, list(argv)
    while argv and argv[0].startswith("-"):
        key = argv.pop(0)
        if key not in opts:
            raise ValueError("unknown option %s" % key)
        if not argv:
            raise ValueError("%s needs a value" % key)
        opts[key] = argv.pop(0)
    if opts["-w"] is not None:
        if not re.match(r"[0-9]{1,9}\Z", opts["-w"]):
            raise ValueError("-w needs a whole number of seconds")
        opts["-w"] = int(opts["-w"])
    if opts["--mem"] is not None:
        opts["--mem"] = parse_size(opts["--mem"])
    if not argv or argv[0] not in ("shared", "solo"):
        raise ValueError("say shared or solo before the command")
    if len(argv) < 2:
        raise ValueError("no command")
    return opts, argv[0], argv[1:]


def _cannot_run(word):
    """The exit code a shell gives for a command that cannot be started, or 0."""
    if shutil.which(word):
        return 0
    return CANNOT_RUN if os.path.dirname(word) and os.path.exists(word) else NOT_FOUND


def _oom_kills():
    """How many processes the system has ended for lack of memory since the boot (Linux)."""
    for line in (health._try(health._read, "/proc/vmstat") or "").splitlines():
        if line.startswith("oom_kill "):
            return int(line.split()[1])
    return None


def own_scope(job_id):
    """The words that start a command in a systemd scope of its own, so that running out of memory ends that job and
    nothing else (§ 5.4); [] where this does not work."""
    if health.system_name() != "linux" or not shutil.which("systemd-run"):
        return []
    # An older systemd does not know the options. A newer one changes `$` in the command unless it is told not to.
    for more in (["--expand-environment=no", "-p", "OOMPolicy=kill"], ["-p", "OOMPolicy=kill"], []):
        def words(unit):
            return ["systemd-run", "--user", "--scope", "--quiet", "--collect", "--unit=" + unit, *more, "--"]
        try:
            # The trial has a name of its own: systemd may still hold it when the job starts.
            got = subprocess.run(words("loopster-try-" + job_id) + ["printf", "%s", "$$"], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10)
            if got.returncode == 0 and got.stdout == b"$$":
                return words("loopster-heavy-" + job_id)
        except (OSError, subprocess.SubprocessError):
            pass
    return []


def _scope_of(pid, job_id):
    """The control group of a job that runs in its own scope, or ''."""
    for line in (health._try(health._read, "/proc/%d/cgroup" % pid) or "").splitlines():
        if line.startswith("0::") and line.endswith("/loopster-heavy-%s.scope" % job_id):
            return line[3:]
    return ""


class Signals:
    """Passes the signals that ask to stop on to the command. Ctrl+C reaches both, so here it is only not obeyed.

    A signal the caller ignores (nohup, a background job) stays ignored, for the command too.
    """

    def __init__(self):
        self.child, self.starting, self.early, self.before = None, False, [], {}

    def _come(self, signum, _frame):
        if self.child is not None:
            if signum != signal.SIGINT:
                with contextlib.suppress(OSError):
                    self.child.send_signal(signum)
        elif self.starting:
            self.early.append(signum)
        else:
            raise Stopped(signum)

    def __enter__(self):
        for name in ("SIGTERM", "SIGHUP", "SIGQUIT", "SIGINT"):
            num = getattr(signal, name, None)
            if num is not None and signal.getsignal(num) is not signal.SIG_IGN:
                self.before[num] = signal.signal(num, self._come)
        return self

    def __exit__(self, *exc):
        for num, old in self.before.items():
            signal.signal(num, old)

    def start(self, argv, **kw):
        self.starting = True
        self.child = subprocess.Popen(argv, **kw)
        for num in self.early:
            self._come(num, None)
        return self.child


class SoloTurn:
    """The project's one place for a solo job: a lock in its main checkout, held until this process ends. The file
    beside it names the holder, so a solo call inside that job knows the turn is its own already."""

    def __init__(self, root):
        folder = os.path.join(root, "loopster", ".state")
        os.makedirs(folder, exist_ok=True)
        self.lock = os_compat.lock(os.path.join(folder, "heavy.lock"), wait=0)
        self.note, self.held = os.path.join(folder, "heavy.turn"), False

    def is_ours(self, procs):
        word = (health._try(health._read, self.note) or "").split(None, 1)
        if not word or not word[0].isdigit():
            return False
        pid, start = int(word[0]), word[1].strip() if len(word) > 1 else ""
        return pid in procs.ancestors(os.getpid()) and procs.alive(pid, start)

    def take(self, procs):
        self.held = self.lock.__enter__().ok
        if not self.held:
            self.lock.__exit__()
            return False
        with contextlib.suppress(OSError):
            os_compat.write_text(self.note, "%d %s\n" % (os.getpid(), procs.start(os.getpid())))
        return True

    def give_back(self):
        if self.held:
            with contextlib.suppress(OSError):
                os.unlink(self.note)
            self.lock.__exit__()
            self.held = False


class Wait:
    """How long a call has waited, and the one line it says when the reason changes."""

    def __init__(self, most):
        self.most, self.began, self.said = most, time.monotonic(), None

    def say(self, reason, text):
        if reason != self.said:
            self.said = reason
            _say(text() if callable(text) else text)

    def over(self, why):
        """True, and said, when the time of -w is up."""
        if self.most is None or time.monotonic() - self.began < self.most:
            return False
        _say("no room after %d s: %s. Nothing was started." % (self.most, why))
        return True

    def sleep(self, secs):
        left = secs if self.most is None else self.began + self.most - time.monotonic()
        time.sleep(max(0.01, min(secs, left)))

    def look_secs(self):
        return LOOK_SECS if time.monotonic() - self.began < 60 else LOOK_LATER_SECS


def _wait_for_turn(turn, reg, job, wait):
    """§ 5.2, 2. `job` is None for a call inside another job: that one is registered already."""
    beat = 0
    while not turn.take(reg.procs):
        wait.say("solo", "waiting for its turn: " + reason_text("solo"))
        if wait.over(reason_text("solo")):
            return False
        if job and time.monotonic() - beat > BEAT_SECS / 6:
            beat = time.monotonic()
            with reg.lock():
                job.update(wait_for="solo", beat=reg.now())
                reg.write(job)
        wait.sleep(TURN_SECS)
    return True


def _wait_for_room(reg, job, mem_mb, wait):
    """§ 5.2, 3."""
    def words(reason):
        n = sum(j["kind"] != "worker" and j["state"] == "running" for j in reg.jobs(change=False))
        return "waiting for room: %s%s" % (reason_text(reason), " (%s running)" % _count(n, "heavy job") if n else "")
    while True:
        answer = ask_room(reg, job, {}, figures(), machine_policy(), mem_mb=mem_mb, wait_for=lambda reason: "room")
        if answer["started"]:
            return True
        wait.say(answer["reason"], lambda: words(answer["reason"]))
        if wait.over(reason_text(answer["reason"])):
            return False
        wait.sleep(wait.look_secs())


def _start_words(kind, command, outer, job_id):
    """The command with what it needs around it: its own scope, the raised score, the low priority."""
    if os.name == "nt":
        return [shutil.which(command[0]) or command[0], *command[1:]]
    if kind == "shared" and not (outer and outer["kind"] == "shared"):      # inside a shared job it is low already
        command = ["nice", "-n", "10", *command]
    if job_id and health.system_name() == "linux":
        command = own_scope(job_id) + ["sh", "-c", RAISE_SCORE, "sh", *command]
    return command


def _watch(child, reg, job):
    """Wait for the command; measure its memory after 1 s and then every 5 s. Trouble with that never hurts the job."""
    secs, scope = 1, None
    while True:
        try:
            return child.wait(secs if job else None)
        except subprocess.TimeoutExpired:
            secs = SAMPLE_SECS
        with contextlib.suppress(Exception):
            if scope is None:                                        # known only once systemd-run has moved there
                scope = _scope_of(child.pid, job["id"])
                if scope:
                    bind(job["id"], child.pid, scope, reg)
            with reg.lock() as held:
                if held:
                    reg.jobs()


def _run_job(signals, reg, job, kind, command, outer):
    """Start the command, stay beside it, free its place. Its exit code, as a shell gives it."""
    env = dict(os.environ, LOOPSTER_HEAVY_JOB=job["id"]) if job else None
    low = {"creationflags": subprocess.BELOW_NORMAL_PRIORITY_CLASS} if os.name == "nt" and kind == "shared" else {}
    code, oom, kills = None, False, _oom_kills()
    try:
        child = signals.start(_start_words(kind, command, outer, job and job["id"]), env=env, **low)
        if job:
            with contextlib.suppress(Exception):
                bind(job["id"], child.pid, reg=reg)
        code = _watch(child, reg, job)
        code = 128 - code if code < 0 else code
        oom = code == 137 and kills is not None and (_oom_kills() or 0) > kills
        return code
    finally:
        if job:
            with contextlib.suppress(Exception):
                done(job["id"], code, oom, reg)
            if oom:
                _say("the computer ran out of memory and ended this job (%s). More memory is set aside for it next "
                     "time." % job["name"])


def gate(argv):
    """`run`: wait until a heavy job fits, run it, return its exit code (§ 5)."""
    if argv[-1:] in (["-h"], ["--help"]) and len(argv) <= 3:
        print(GATE_USAGE)
        return common.OK
    try:
        opts, kind, command = _gate_arguments(argv)
    except ValueError as e:
        print("heavy: %s\n%s" % (e, GATE_USAGE), file=sys.stderr)
        return WRONG_USAGE
    bad = _cannot_run(command[0])
    if bad:
        _say("%s: %s" % (command[0], "command not found" if bad == NOT_FOUND else "cannot be run"))
        return bad
    root = main_checkout(os.path.dirname(os.path.abspath(opts["--loop-dir"] or "loopster")))
    wait, turn, job, reg = Wait(opts["-w"]), None, None, None
    with Signals() as signals:
        try:
            reg = Register(root)
            with reg.lock() as held:
                outer = inside(reg.jobs(change=held), reg.procs)
            if not outer:
                job = reg.new(kind, root, os.getpid(), name=clean_name(opts["--name"]) if opts["--name"]
                              else job_name(command))
            if kind == "solo" and not (outer and outer["kind"] == "solo" and outer["platform"] == platform_id(root)):
                turn = SoloTurn(root)
                if not turn.is_ours(reg.procs):
                    if not _wait_for_turn(turn, reg, job, wait):
                        return NO_ROOM
                    if job:
                        job["since"] = reg.now()                     # from here on it waits for room
            if job and not _wait_for_room(reg, job, opts["--mem"], wait):
                return NO_ROOM
            return _run_job(signals, reg, job, kind, command, outer)
        except Stopped as e:
            return 128 + e.args[0]
        except Exception as e:      # noqa: BLE001  a gate that breaks says so and starts nothing
            _say("%s: %s" % (type(e).__name__, e))
            return GATE_BROKEN
        finally:
            if job and signals.child is None:
                with contextlib.suppress(Exception):
                    with reg.lock():
                        reg.remove(job)
            if turn:
                turn.give_back()


# ---- words (§ 7.5) -------------------------------------------------------------------------------------------------

def _gb(mb):
    return "%.1f GB" % (mb / 1024)


def _fits(answer, more=" more", none="no more"):
    n, why = answer["more"], reason_text(answer["reason"])
    if not answer["readable"] and answer["reason"] == "unreadable":
        return "one at a time: this computer's figures cannot be read"
    if answer["floor"]:
        return "one at a time for now: %s" % why
    if n < 1:
        return "%s fit now: %s" % (none, why)
    return "%d%s %s now, then %s" % (n, more, "fits" if n == 1 else "fit", why)


def _count(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def side_by_side(setting):
    """Does this LOOPSTER_PARALLEL let steps run side by side? (`auto`, or a number above 1)"""
    return setting == "auto" or (_whole(setting) or 0) > 1


def steps_line(data):
    """What `show` says about the steps of its project, in one line (§ 7.3); "" when they run one at a time."""
    setting, running, w = data["parallel"], data["running"], data["worker"]
    if not side_by_side(setting):
        return ""
    text = _fits(w) if running else _fits(w, "", "none")
    if not text.startswith("one at a time"):
        text = "%s running, %s" % (running or "none", text)
    return "Steps at once: %s · %s" % ("automatic" if setting == "auto" else "at most %s" % setting, text)


def heavy_line(data):
    """The heavy jobs of this computer in one line (§ 7.3); "" when there are none."""
    jobs = [j for j in data["jobs"] if j["kind"] != "worker"]
    if not jobs:
        return ""
    waiting = [j for j in jobs if j["state"] == "waiting"]
    text = "%s running" % (len(jobs) - len(waiting) or "none")
    if waiting:
        # "an earlier job goes first" is true for the next job that asks, not for those that wait already
        checks = {r: n for r, n in data["heavy"]["checks"].items() if r != "earlier"}
        why = min((r for r in ORDER if r in checks), key=lambda r: checks[r])
        if all(j["wait_for"] == "solo" for j in waiting):
            why = "solo"
        text += ", %d waiting (%s)" % (len(waiting), reason_text(why))
    others = any(j["platform"] != data["platform"] for j in jobs)
    return "Heavy jobs%s: %s" % (" (this computer)" if others else "", text)


def view_lines(data):
    """The lines a project's views show; none when its steps run one at a time."""
    steps = steps_line(data)
    return [line for line in (steps, steps and heavy_line(data)) if line]


def project_lines(repo, running=0):
    """`view_lines` for a project as it is now. The computer is not looked at when there is nothing to show."""
    setting = _setting(main_checkout(repo), "LOOPSTER_PARALLEL")
    return view_lines(show(repo, running=running, setting=setting)) if side_by_side(setting) else []


def doctor_row(data):
    """(all is well, text, what to do) for the doctor's row `parallel steps` (§ 7.5)."""
    w = data["worker"]
    if not w["readable"]:
        return False, reason_text("unreadable").replace("so one", "so steps run one"), "report this as a kit bug"
    n, why = w["more"], reason_text(w["reason"])
    more = " more" if any(j["kind"] == "worker" and j["state"] == "running" for j in data["jobs"]) else ""
    if w["floor"]:
        text = "one step at a time for now: %s" % why
    elif n < 1:
        text = "no more steps fit now: %s" % why
    else:
        text = "%d%s %s now, then %s" % (n, more, "step fits" if n == 1 else "steps fit", why)
    return True, "%s (%s free, %s stay free)" % (text, _gb(data["figures"]["mem_free_mb"]), _gb(w["keep_mb"])), None


def show_text(data):
    """The answer of `show` in words. A figure this system does not give is left out."""
    w, f, jobs = data["worker"], data["figures"], data["jobs"]
    lines = ["Steps: %s." % _fits(w), "Heavy jobs: %s." % _fits(data["heavy"])]
    if w["readable"]:
        lines.append("Memory: %s free of %s. %s stay free, %s are set aside for running jobs." % (
            _gb(f["mem_free_mb"]), _gb(f["mem_total_mb"]), _gb(w["keep_mb"]), _gb(w["to_come_mb"])))
    cpu = []
    if f.get("cpus"):
        cpu.append("%d" % f["cpus"])
    if f.get("load1") is not None:
        cpu.append("load %.1f (no new start from %g)" % (f["load1"], w["load_full"]))
    elif f.get("cpu_busy") is not None:
        cpu.append("%d %% in use (no new start from %d %%)" % (round(f["cpu_busy"]), round(BUSY_FULL * 100)))
    if f.get("cpu_pressure") is not None:
        cpu.append("CPU pressure %d %% (no new start from %d %%)" % (round(f["cpu_pressure"]),
                                                                     data["cpu_pressure_full"]))
    if cpu:
        lines.append("Processors: %s." % ", ".join(cpu))

    def tally(state):
        part = [j for j in jobs if j["state"] == state]
        steps = sum(j["kind"] == "worker" for j in part)
        return part and "%s, %s" % (_count(steps, "step"), _count(len(part) - steps, "heavy job"))
    lines.append("Running: %s. Waiting: %s." % (tally("running") or "none", tally("waiting") or "none"))
    for j in sorted(jobs, key=lambda j: (j["state"] == "waiting", j["started"] or j["since"] or 0)):
        what = "step %s" % (j["step"] or "?") if j["kind"] == "worker" else "%s %s" % (j["kind"], j["name"] or "job")
        shop = re.sub(r"-[0-9a-f]{6}\Z", "", j["platform"] or "")
        if j["state"] == "waiting":
            size, since = "waiting, up to %s" % _gb(j["need_mb"]), j["since"]
        else:
            size = ("%s now, " % _gb(j["used_mb"]) if j["used_mb"] is not None else "") + "up to %s" % _gb(j["need_mb"])
            since = j["started"]
        mins = max(0, int((data["read_at"] - (since or data["read_at"])) // 60))
        lines.append("  %s   %s   %s   %d min" % (what, shop, size, mins))
    return "\n".join(lines)


# ---- commands (§ 3.7) ----------------------------------------------------------------------------------------------

def _kv(d):
    return "\n".join("%s=%s" % (k, int(v) if isinstance(v, bool) else v) for k, v in d.items())


def _argument(fn, what):
    def read(text):
        try:
            return fn(text)
        except ValueError as e:
            raise argparse.ArgumentTypeError(str(e) if what is None else "%r: %s" % (text, what)) from None
    return read


def _number(lo):
    def read(text):
        if not text.isdigit() or int(text) < lo:
            raise ValueError
        return int(text)
    return _argument(read, "not a whole number from %d up" % lo)


def _limit(text):
    return None if text.lower() == "auto" else _number(1)(text)


def _job_id(text):
    if not JOB_ID.match(text):
        raise argparse.ArgumentTypeError("%r: not a job id" % text)
    return text


def _parser():
    ap = argparse.ArgumentParser(prog="loopster capacity", description="How many more steps and heavy jobs this "
                                 "computer has room for right now, and what holds back more.")
    sub = ap.add_subparsers(dest="cmd", metavar="<command>")
    p = sub.add_parser("show", help="what fits now, why no more, and the jobs that run (the default)")
    p.add_argument("--repo", help="a project: its setting counts too")
    p.add_argument("--json", action="store_true", help="print the answer as JSON")
    p = sub.add_parser("fit", help="how many copies of one size a script may start now: prints one number")
    p.add_argument("--mem", required=True, type=_argument(parse_size, None), metavar="SIZE",
                   help="memory of one copy, such as 3250M or 1.5G")
    p.add_argument("--max", required=True, type=_number(1), metavar="N", help="the most copies wanted")
    p = sub.add_parser("take", help="for the runner: register one more step when it fits (exit 1: no room now)")
    p.add_argument("--repo", required=True)
    p.add_argument("--step", required=True)
    p.add_argument("--pid", required=True, type=_number(1), help="the runner's process")
    p.add_argument("--limit", default=None, type=_limit, metavar="auto|N", help="the most steps at once")
    p.add_argument("--running", default=0, type=_number(0), metavar="K", help="steps this runner has running")
    p.add_argument("--policy-max", default=0, type=_number(0), metavar="M", help="most steps on this computer; 0 = no limit")
    p.add_argument("--disk", nargs="?", const=-1, default=None, type=_number(0), metavar="MIN_FREE_MB",
                   help="a new worktree is needed; the free space to keep (default: the project's setting)")
    p.add_argument("--always", action="store_true", help="register without asking")
    p = sub.add_parser("bind", help="for the runner: the step's own process")
    p.add_argument("--job", required=True, type=_job_id)
    p.add_argument("--pid", required=True, type=_number(1))
    p.add_argument("--repo")
    p = sub.add_parser("done", help="for the runner: the job has ended")
    p.add_argument("--job", required=True, type=_job_id)
    p.add_argument("--exit", type=int, metavar="N", help="its exit code")
    p.add_argument("--repo")
    sub.add_parser("run", add_help=False, help="for loopster/heavy.sh: wait until a heavy job fits, then run it")
    return ap


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["run"]:                                          # its exit codes are the command's own
        return gate(argv[1:])
    if not argv or argv[0] in ("--json", "--repo") or argv[0].startswith("--repo="):
        argv.insert(0, "show")
    try:
        a = _parser().parse_args(argv)
    except SystemExit as e:
        return e.code or common.OK
    common.utf8_stdio()
    root = main_checkout(a.repo) if getattr(a, "repo", None) else None
    try:
        if a.cmd == "show":
            data = show(root)
            print(json.dumps(data, indent=1) if a.json else show_text(data))
        elif a.cmd == "fit":
            print(fit(a.mem, a.max, root=main_checkout(os.getcwd())))
        elif a.cmd == "take":
            answer = take(root, a.step, a.pid, a.limit, a.running, a.policy_max, a.disk is not None,
                          a.disk if a.disk != -1 else None, a.always)
            print(_kv(answer))
            return common.OK if answer["id"] else common.FAILED
        elif a.cmd == "bind":
            bind(a.job, a.pid, root=root or main_checkout(os.getcwd()))
        elif a.cmd == "done":
            done(a.job, a.exit, root=root or main_checkout(os.getcwd()))
    except Exception as e:          # noqa: BLE001  the caller goes on one at a time
        print("capacity: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        return common.INTERNAL
    return common.OK


if __name__ == "__main__":
    sys.exit(main())
