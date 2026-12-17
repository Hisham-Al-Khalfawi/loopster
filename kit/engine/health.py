"""Health: how busy this machine is, and when it counts as overloaded (4.11).

    machine_facts(paths, kit_home, quick)   load, CPU pressure, memory and disk of this machine; every fact optional
    overloaded(facts, policy, a6_mounts)    the A8 warning record (a list of zero or one record)
    python3 -B health.py machine [--json]   the same from the command line
    runner_state(loop_dir)                  a runner marker left behind: the runner stopped unexpectedly (§ 1)
    python3 -B health.py runner --loop DIR [--json]

One reader per system (Linux, macOS, Windows). The parse functions are pure: they take the text of a source, so the
tests feed fixture text. A fact this system has no source for is None, never a guess or a zero. Standard library only.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time

# Machine policy keys (controls.py HEALTH_LEVELS holds the same with labels): key -> (default, lowest, highest).
LEVELS = {
    "warn_load_per_cpu": (1.5, 0.5, 10),
    "warn_cpu_pressure_pct": (40, 5, 95),
    "warn_cpu_busy_pct": (90, 50, 100),
    "warn_free_memory_pct": (10, 1, 50),
    "warn_free_disk_gb": (5, 1, 1000),
}
FACT_KEYS = ("system", "read_at", "cpus", "load", "load_per_cpu", "cpu_pressure", "memory_pressure", "io_pressure",
             "cpu_busy", "mem_total_mb", "mem_free_mb", "mem_free_pct", "disks")
CMD_TIMEOUT = 5
MB = 1024 * 1024


# ---- pure parse functions ----------------------------------------------------------------------------------------

def parse_loadavg(text):
    """/proc/loadavg → (1, 5, 15 min) or None."""
    try:
        parts = text.split()
        return tuple(float(x) for x in parts[:3]) if len(parts) >= 3 else None
    except (ValueError, AttributeError):
        return None


def parse_meminfo(text):
    """/proc/meminfo → (total MB, free MB) or None. Free is MemAvailable, else MemFree + Buffers + Cached."""
    kb = {}
    for line in (text or "").splitlines():
        m = re.match(r"^(\w+):\s+(\d+)\s*kB", line)
        if m:
            kb[m.group(1)] = int(m.group(2))
    if "MemTotal" not in kb:
        return None
    if "MemAvailable" in kb:
        free = kb["MemAvailable"]
    elif "MemFree" in kb:
        free = kb["MemFree"] + kb.get("Buffers", 0) + kb.get("Cached", 0)
    else:
        return None
    return kb["MemTotal"] // 1024, free // 1024


def parse_pressure(text, window="avg60"):
    """/proc/pressure/{cpu,memory,io} → the `some` percent of `window` (avg10, avg60, avg300), or None."""
    m = re.search(r"^some\b.*\b" + window + r"=([0-9.]+)", text or "", re.M)
    return float(m.group(1)) if m else None


def parse_macos_memory(sysctl_text, vm_stat_text):
    """`sysctl -n hw.memsize hw.pagesize` and `vm_stat` → (total MB, free MB); (None, None) when unreadable.
    Free = free + inactive + speculative pages."""
    try:
        nums = [int(x) for x in (sysctl_text or "").split()]
        total = nums[0]
        page = nums[1] if len(nums) > 1 else 4096
    except (ValueError, IndexError):
        return None, None
    m = re.search(r"page size of (\d+) bytes", vm_stat_text or "")
    if m:
        page = int(m.group(1))
    pages = {}
    for line in (vm_stat_text or "").splitlines():
        mm = re.match(r"^Pages (free|inactive|speculative):\s+(\d+)", line.strip())
        if mm:
            pages[mm.group(1)] = int(mm.group(2))
    if "free" not in pages:
        return total // MB, None
    return total // MB, sum(pages.values()) * page // MB


# ---- readers ------------------------------------------------------------------------------------------------------

def _read(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def _run(argv):
    return subprocess.run(argv, capture_output=True, text=True, timeout=CMD_TIMEOUT, check=True).stdout


def _try(fn, *a):
    try:
        return fn(*a)
    except Exception:          # noqa: BLE001  a source that fails leaves its facts None
        return None


def _empty(cpus):
    return {"cpus": cpus, "load": None, "load_per_cpu": None, "cpu_pressure": None, "memory_pressure": None,
            "io_pressure": None, "cpu_busy": None, "mem_total_mb": None, "mem_free_mb": None, "mem_free_pct": None}


def _load(f, load, cpus):
    if load:
        f["load"] = [round(x, 2) for x in load]
        if cpus:
            f["load_per_cpu"] = round(load[1] / cpus, 2)


def _memory(f, total, free):
    if total:
        f["mem_total_mb"] = total
    if total and free is not None:
        f["mem_free_mb"] = free
        f["mem_free_pct"] = round(100.0 * free / total, 1)


def linux_facts(read=_read, cpus=None):
    f = _empty(cpus)
    _load(f, parse_loadavg(_try(read, "/proc/loadavg") or ""), cpus)
    for name in ("cpu", "memory", "io"):
        f[name + "_pressure"] = parse_pressure(_try(read, "/proc/pressure/" + name) or "")
    mem = parse_meminfo(_try(read, "/proc/meminfo") or "")
    if mem:
        _memory(f, *mem)
    return f


def macos_facts(run=_run, loadavg=os.getloadavg if hasattr(os, "getloadavg") else None, cpus=None):
    f = _empty(cpus)
    _load(f, _try(loadavg) if loadavg else None, cpus)
    sysctl = _try(run, ["sysctl", "-n", "hw.memsize", "hw.pagesize"])
    vm = _try(run, ["vm_stat"])
    if sysctl:
        _memory(f, *parse_macos_memory(sysctl, vm or ""))
    return f


def _win_memory_status():
    """(total, free physical, free commit) MB, or None. capacity.py needs the third: Windows refuses memory beyond it."""
    import ctypes

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
    st = MEMORYSTATUSEX()
    st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
        return None
    return st.ullTotalPhys // MB, st.ullAvailPhys // MB, st.ullAvailPageFile // MB


def _win_memory():
    st = _win_memory_status()
    return st[:2] if st else None


def _win_busy(secs=0.5):
    """Processor use in percent from two GetSystemTimes samples `secs` apart."""
    import ctypes

    def sample():
        idle, kern, user = (ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong())
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user)):
            raise OSError("GetSystemTimes failed")
        return idle.value, kern.value + user.value          # kernel time includes idle time
    i1, t1 = sample()
    time.sleep(secs)
    i2, t2 = sample()
    total = t2 - t1
    return round(100.0 * (total - (i2 - i1)) / total, 1) if total > 0 else None


def windows_facts(memory=_win_memory, busy=_win_busy, cpus=None, quick=False):
    f = _empty(cpus)                                         # no load average on Windows
    mem = _try(memory)
    if mem:
        _memory(f, *mem)
    if not quick:
        f["cpu_busy"] = _try(busy)
    return f


def _mount_of(path):
    p = os.path.realpath(path)
    if os.name == "nt":
        return os.path.splitdrive(p)[0].upper() + "\\" if os.path.splitdrive(p)[0] else p
    while not os.path.ismount(p):
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    return p


def disk_facts(paths, kit_home=None, usage=shutil.disk_usage, mount=_mount_of):
    """One entry per mount: {mount, free_mb, total_mb, projects} (projects: the repositories' folder names)."""
    out = {}
    items = [(p, os.path.basename(str(p).rstrip("/\\")) or str(p)) for p in paths or ()]
    if kit_home:
        items.append((kit_home, None))
    for path, name in items:
        m = _try(mount, str(path))
        if m is None:
            continue
        if m not in out:
            u = _try(usage, str(path))
            if u is None:
                continue
            out[m] = {"mount": m, "free_mb": u[2] // MB, "total_mb": u[0] // MB, "projects": []}
        if name and name not in out[m]["projects"]:
            out[m]["projects"].append(name)
    return list(out.values())


def system_name():
    if sys.platform.startswith("linux"):
        return "linux"
    if sys.platform == "darwin":
        return "macos"
    if os.name == "nt":
        return "windows"
    return "other"


def machine_facts(paths=(), kit_home=None, quick=False, system=None):
    """This machine's facts (HEALTH.md § 4). `paths`: the repositories whose disks to read; `quick` skips the
    Windows two-sample processor reading."""
    system = system or system_name()
    cpus = os.cpu_count()
    if system == "linux":
        f = linux_facts(cpus=cpus)
    elif system == "macos":
        f = macos_facts(cpus=cpus)
    elif system == "windows":
        f = windows_facts(cpus=cpus, quick=quick)
    else:
        f = _empty(cpus)
        _load(f, _try(os.getloadavg) if hasattr(os, "getloadavg") else None, cpus)
    f["disks"] = disk_facts(paths, kit_home) or None
    f["system"] = system
    f["read_at"] = int(time.time())
    return f


# ---- the overloaded warning --------------------------------------------------------------------------------------

def level(policy, key):
    """The policy's level for `key`, or its default when missing or invalid."""
    default, lo, hi = LEVELS[key]
    v = policy.get(key) if isinstance(policy, dict) else None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
        return default
    return v


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _fmt(x):
    return ("%.1f" % x).rstrip("0").rstrip(".") if isinstance(x, float) else str(x)


def overloaded(facts, policy, a6_mounts=()):
    """[the A8 record] when a figure passes its level (HEALTH.md § 5), else []. Missing facts give nothing; a disk
    the A6 warning already names is left out."""
    figures, parts = exceeded(facts, policy, a6_mounts)
    if not parts:
        return []
    return [{"id": "A8:-:machine", "kind": "A8", "label": "Machine very busy", "severity": "warn",
             "project": None, "step": None, "since": None,
             "reason": "This computer is very busy: %s. Steps may run slowly or time out." % ", ".join(parts),
             "todo": "Close programs you do not need, or let fewer steps run at once. "
                     "The warning levels are in the machine policy.",
             "links": [], "figures": figures, "sig": "A8:" + ",".join(sorted(figures))}]


def exceeded(facts, policy, a6_mounts=()):
    """({figure: value}, [plain text per exceeded figure]) — the figures past their level (HEALTH.md § 5, § 6)."""
    facts = facts if isinstance(facts, dict) else {}
    figures, parts = {}, []
    v, lv = _num(facts.get("load_per_cpu")), level(policy, "warn_load_per_cpu")
    if v is not None and v >= lv:
        figures["load_per_cpu"] = v
        parts.append("load %s per processor (warning at %s)" % (_fmt(round(float(v), 1)), _fmt(float(lv))))
    v, lv = _num(facts.get("cpu_pressure")), level(policy, "warn_cpu_pressure_pct")
    if v is not None and v >= lv:
        figures["cpu_pressure"] = v
        parts.append("CPU pressure %d %% (warning at %s %%)" % (round(v), _fmt(lv)))
    v, lv = _num(facts.get("cpu_busy")), level(policy, "warn_cpu_busy_pct")
    if v is not None and v >= lv:
        figures["cpu_busy"] = v
        parts.append("processors %d %% busy (warning at %s %%)" % (round(v), _fmt(lv)))
    v, lv = _num(facts.get("mem_free_pct")), level(policy, "warn_free_memory_pct")
    if v is not None and v < lv:
        figures["mem_free_pct"] = v
        parts.append("%d %% of memory free (warning below %s %%)" % (round(v), _fmt(lv)))
    lv = level(policy, "warn_free_disk_gb")
    low = []
    for d in facts.get("disks") or ():
        free = _num(d.get("free_mb")) if isinstance(d, dict) else None
        if free is None or d.get("mount") in a6_mounts or free >= lv * 1024:
            continue
        names = ", ".join(d.get("projects") or ()) or d.get("mount")
        low.append({"mount": d.get("mount"), "free_mb": free})
        parts.append("%.1f GB free on the disk of %s (warning below %s GB)" % (free / 1024.0, names, _fmt(lv)))
    if low:
        figures["disks"] = low
    return figures, parts


def summary_line(facts):
    """The doctor's OK detail: only the figures this system has, e.g. "load 0.6 per processor, 42 % of memory free"."""
    out = []
    if _num(facts.get("load_per_cpu")) is not None:
        out.append("load %s per processor" % _fmt(round(float(facts["load_per_cpu"]), 1)))
    if _num(facts.get("cpu_busy")) is not None:
        out.append("processors %d %% busy" % round(facts["cpu_busy"]))
    if _num(facts.get("mem_free_pct")) is not None:
        out.append("%d %% of memory free" % round(facts["mem_free_pct"]))
    if _num(facts.get("cpu_pressure")) is not None:
        out.append("CPU pressure %d %%" % round(facts["cpu_pressure"]))
    disks = [d.get("free_mb") for d in facts.get("disks") or () if _num(d.get("free_mb")) is not None]
    if disks:
        out.append("%d GB free" % (min(disks) // 1024))
    return ", ".join(out) or "no figures on this system"


# ---- runner marker (HEALTH.md § 1, § 6) -----------------------------------------------------------------------------

CAUSES = {
    "reboot": "the computer restarted",
    "signal": "it was ended from outside (its window was closed or the computer was shutting down)",
    "limit": "it gave up waiting for the usage limit to reset",
    "error": "it stopped with an error (exit code {exit})",
    "gone": "it was killed or crashed",
}


def read_marker(path):
    """key=value lines of a marker (the last value of a key wins), or None when it cannot be read."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return None
    d = {}
    for line in text.splitlines():
        k, sep, v = line.partition("=")
        if sep:
            d[k.strip()] = v.strip()
    return d


def this_boot():
    """This boot's id, as lib.sh boot_id gives it (LOOPSTER_BOOT_ID wins), or '' where unknown."""
    if os.environ.get("LOOPSTER_BOOT_ID"):
        return os.environ["LOOPSTER_BOOT_ID"]
    t = _try(_read, "/proc/sys/kernel/random/boot_id")
    if t is None and sys.platform == "darwin":
        t = _try(_run, ["sysctl", "-n", "kern.boottime"])
    return (t or "").strip()


def cause_of(marker, boot):
    """reboot | the why= the exit trap wrote | gone (first match, § 1)."""
    if marker.get("boot") and boot and marker["boot"] != boot:
        return "reboot"
    if marker.get("exit") is not None and marker.get("why") in CAUSES:
        return marker["why"]
    return "gone"


def cause_text(cause, exit_code=None):
    return CAUSES.get(cause, CAUSES["gone"]).format(exit=exit_code if exit_code not in (None, "") else "unknown")


def _mtime(path):
    try:
        return int(os.path.getmtime(path))
    except OSError:
        return 0


def _runner_active(loop_dir):
    kit = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for d in (kit, os.path.abspath(loop_dir)):
        if os.path.isfile(os.path.join(d, "os_compat.py")) and d not in sys.path:
            sys.path.insert(0, d)
            break
    import os_compat
    return os_compat.runner_active(loop_dir)


def runner_state(loop_dir, active=None, boot=None):
    """None, or {state: "stopped_unexpectedly", cause, cause_text, exit, last_seen, notified} when the runner
    marker loopster/.state/runner-alive is left while no runner holds the lock. ACTIVE and BOOT are for tests."""
    path = os.path.join(loop_dir, ".state", "runner-alive")
    marker = read_marker(path)
    if marker is None:
        return None
    if active is None:
        active = _runner_active(loop_dir)
    if active:
        return None
    cause = cause_of(marker, this_boot() if boot is None else boot)
    exit_code = marker.get("exit")
    return {"state": "stopped_unexpectedly", "cause": cause, "cause_text": cause_text(cause, exit_code),
            "exit": int(exit_code) if (exit_code or "").lstrip("-").isdigit() else None,
            "last_seen": max(_mtime(path), _mtime(os.path.join(loop_dir, "loopster.log"))),
            "notified": bool(marker.get("notified")), "path": path}


def mark_notified(path, now=None):
    """Append notified=<epoch>: the stopped_unexpectedly event for this stop is sent, never again."""
    with open(path, "a", encoding="utf-8") as f:
        f.write("notified=%d\n" % int(time.time() if now is None else now))


def fmt_seen(epoch):
    """The last-seen time in the display zone (config.fmt_when), else UTC."""
    try:
        kit = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if kit not in sys.path:
            sys.path.insert(0, kit)
        import config
        return config.fmt_when(epoch) or str(epoch)
    except Exception:          # noqa: BLE001  config missing: plain UTC
        return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(epoch))


# ---- web dashboard marker (HEALTH.md § 2, § 6) ---------------------------------------------------------------------

WEB_ALIVE, WEB_LAST_STOP, WEB_LOG = "loopster-web.alive", "loopster-web.last-stop", "loopster-web.log"
WEB_SERVER_CMD = re.compile(r"web[/\\]server\.py|loop_web\.py")  # names: old (loop_web.py)


def web_state_dir():
    """$LOOPSTER_WEB_STATE, else <kit home>/web/state (as server.py state_dir())."""
    if os.environ.get("LOOPSTER_WEB_STATE"):
        return os.path.abspath(os.environ["LOOPSTER_WEB_STATE"])
    kit = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        if kit not in sys.path:
            sys.path.insert(0, kit)
        import config
        home = str(config.kit_home())
    except Exception:          # noqa: BLE001  config missing: the kit folder's parent
        home = os.path.dirname(kit)
    return os.path.abspath(os.path.join(home, "web", "state"))


def _web_server_alive(pid, created=None):
    """Whether PID is a live web server (server.py `_is_server` without importing it)."""
    if os.name == "nt":
        kit = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if kit not in sys.path:
            sys.path.insert(0, kit)
        import os_compat
        return os_compat.pid_alive(pid, created=created)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            return bool(WEB_SERVER_CMD.search(f.read().decode("utf-8", "replace")))
    except OSError:  # no /proc
        return bool(WEB_SERVER_CMD.search(_try(_run, ["ps", "-p", str(pid), "-o", "command="]) or ""))


def web_marker_text(pid, port, created=None, kit="", now=None):
    """The marker the detached server writes once its port is bound."""
    lines = ["pid=%d" % pid, "boot=%s" % this_boot(), "started=%d" % int(time.time() if now is None else now),
             "kit=%s" % kit, "port=%d" % port] + (["created=%d" % created] if created is not None else [])
    return "\n".join(lines) + "\n"


def web_state(state_dir=None, is_server=None, boot=None):
    """None, or {state: "stopped_unexpectedly", cause, cause_text, exit, last_seen, notified, path} when the web
    marker is left while its server is gone. IS_SERVER(pid, created) and BOOT are for tests and server.py."""
    state_dir = state_dir or web_state_dir()
    path = os.path.join(state_dir, WEB_ALIVE)
    marker = read_marker(path)
    if marker is None:
        return None
    try:
        pid = int(marker.get("pid", "0"))
    except ValueError:
        pid = 0
    try:
        created = int(marker["created"]) if marker.get("created") else None
    except ValueError:
        created = None
    if pid > 1 and (is_server or _web_server_alive)(pid, created):
        return None
    cause = cause_of(marker, this_boot() if boot is None else boot)
    return {"state": "stopped_unexpectedly", "cause": cause, "cause_text": cause_text(cause),
            "exit": None, "last_seen": max(_mtime(path), _mtime(os.path.join(state_dir, WEB_LOG))),
            "notified": bool(marker.get("notified")), "path": path}


def web_status_line(st):
    return ("loopster web: stopped unexpectedly (last seen %s; %s); start it with: loopster web"
            % (fmt_seen(st["last_seen"]), st["cause_text"]))


def web_start_line(st):
    return ("loopster web: the dashboard had stopped unexpectedly (last seen %s; %s); starting it again"
            % (fmt_seen(st["last_seen"]), st["cause_text"]))


def web_event_detail(st):
    return "web dashboard stopped at %s: %s; started again" % (fmt_seen(st["last_seen"]), st["cause_text"])


# ---- status lines and the doctor (HEALTH.md § 3, § 6) ----------------------------------------------------------------

def runner_status_line(st):
    return ("Runner: stopped unexpectedly at %s (%s). Start it again: loopster/start.sh"
            % (fmt_seen(st["last_seen"]), st["cause_text"]))


def machine_status_line(parts):
    return "Machine: very busy (%s). Steps may run slowly." % ", ".join(parts)


def status_lines(loop_dir, runner=None, facts=None, policy=None):
    """The lines `start.sh --status`, `start.ps1 -Status` and `status.py --steps` add: one for a runner that stopped
    unexpectedly, one for an overloaded machine (quick facts: no Windows processor sample); [] when all is well.
    RUNNER, FACTS and POLICY are for tests (RUNNER False = no stale marker)."""
    out = []
    try:
        st = runner_state(loop_dir) if runner is None else runner
        if st:
            out.append(runner_status_line(st))
    except Exception:          # noqa: BLE001  a status line never breaks the status view
        pass
    try:
        if facts is None:
            kit_home = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            facts = machine_facts([os.path.dirname(os.path.abspath(loop_dir))], kit_home, quick=True)
        parts = exceeded(facts, _policy() if policy is None else policy)[1]
        if parts:
            out.append(machine_status_line(parts))
    except Exception:          # noqa: BLE001
        pass
    return out


def doctor_runner_detail(st):
    return "stopped unexpectedly at %s: %s" % (fmt_seen(st["last_seen"]), st["cause_text"])


def doctor_event_detail(st, what="runner"):
    """The notification text when the doctor sends the event (HEALTH.md § 6: "; start it with …")."""
    fix = "loopster/start.sh" if what == "runner" else "loopster web"
    return "%s stopped at %s: %s; start it with %s" % (
        "runner" if what == "runner" else "web dashboard", fmt_seen(st["last_seen"]), st["cause_text"], fix)


# ---- command line -------------------------------------------------------------------------------------------------

# ---- the web page's top bar: figures, liveness and 24 hours of history ---------------------------------------------
# The page shows this machine's health and the runners' liveness in its top bar. The server samples every SAMPLE_EVERY s in its own thread (never in a request) and
# keeps KEEP_SECS; GET /api/health serves the last sample, and with ?history=1 the samples thinned to HISTORY_POINTS.

SAMPLE_EVERY = 30
KEEP_SECS = 24 * 3600
RING_MAX = KEEP_SECS // SAMPLE_EVERY + 120
HISTORY_POINTS = 288
SAMPLES_FILE = "health-samples.jsonl"
SERIES_WORST = {"load": max, "cpu": max, "busy": max, "mem": min, "disk": min, "run": min, "down": max}


def disk_free_gb(facts):
    """The least free space (GB, one decimal) over the disks of the monitored projects and the kit home, or None."""
    free = [_num(d.get("free_mb")) for d in (facts or {}).get("disks") or () if isinstance(d, dict)]
    free = [f for f in free if f is not None]
    return round(min(free) / 1024.0, 1) if free else None


def _state(warn, bad):
    return "bad" if bad else ("warn" if warn else "ok")


def figures(facts, policy):
    """The top bar's figure chips: [{key, label, value, text, level, level_text, state}] for the figures this
    machine has, in chip order. Amber ("warn") exactly where exceeded() warns; red ("bad") far past the level:
    twice the level for load, CPU pressure and processor use (at most 100 %), below half of it for free memory
    and free disk."""
    facts = facts if isinstance(facts, dict) else {}
    out = []
    v, lv = _num(facts.get("load_per_cpu")), level(policy, "warn_load_per_cpu")
    if v is not None:
        out.append({"key": "load", "label": "Load per processor", "value": round(float(v), 2),
                    "text": "load %s" % _fmt(round(float(v), 1)), "value_text": _fmt(round(float(v), 1)), "level": lv,
                    "level_text": "warning at %s" % _fmt(float(lv)), "state": _state(v >= lv, v >= 2 * lv)})
    v, lv = _num(facts.get("cpu_pressure")), level(policy, "warn_cpu_pressure_pct")
    if v is not None:
        out.append({"key": "cpu", "label": "CPU pressure", "value": round(float(v), 1),
                    "text": "CPU %d %%" % round(v), "value_text": "%d %%" % round(v), "level": lv,
                    "level_text": "warning at %s %%" % _fmt(lv), "state": _state(v >= lv, v >= min(2 * lv, 100))})
    v, lv = _num(facts.get("cpu_busy")), level(policy, "warn_cpu_busy_pct")
    if v is not None:
        out.append({"key": "busy", "label": "Processors busy", "value": round(float(v), 1),
                    "text": "CPU %d %% busy" % round(v), "value_text": "%d %%" % round(v), "level": lv,
                    "level_text": "warning at %s %%" % _fmt(lv),
                    "state": _state(v >= lv, v >= min(2 * lv, 100))})
    v, lv = _num(facts.get("mem_free_pct")), level(policy, "warn_free_memory_pct")
    if v is not None:
        out.append({"key": "mem", "label": "Free memory", "value": round(float(v), 1),
                    "text": "mem %d %% free" % round(v), "value_text": "%d %%" % round(v), "level": lv,
                    "level_text": "warning below %s %%" % _fmt(lv), "state": _state(v < lv, v < lv / 2.0)})
    v, lv = disk_free_gb(facts), level(policy, "warn_free_disk_gb")
    if v is not None:
        out.append({"key": "disk", "label": "Free disk", "value": v,
                    "text": "disk %s GB" % (_fmt(v) if v < 10 else "%d" % v),
                    "value_text": "%s GB" % (_fmt(v) if v < 10 else "%d" % v), "level": lv,
                    "level_text": "warning below %s GB" % _fmt(lv), "state": _state(v < lv, v < lv / 2.0)})
    return out


def liveness(runners):
    """The liveness chip from [{state: running | stopped | stopped_unexpectedly}]: red when a runner stopped
    unexpectedly, green while one runs, grey ("idle") when every runner is stopped as asked or there is none."""
    runners = runners or []
    run = sum(1 for r in runners if r.get("state") == "running")
    down = sum(1 for r in runners if r.get("state") == "stopped_unexpectedly")
    if down:
        return {"state": "bad", "text": "%d stopped" % down, "running": run, "down": down}
    if run:
        return {"state": "ok", "text": "%d running" % run, "running": run, "down": 0}
    return {"state": "idle", "text": "idle" if runners else "no projects", "running": 0, "down": 0}


def sample(facts, runners, now):
    """One history record: t plus the figures this machine has and the runner counts."""
    facts = facts if isinstance(facts, dict) else {}
    rec = {"t": int(now)}
    for key, src in (("load", "load_per_cpu"), ("cpu", "cpu_pressure"), ("busy", "cpu_busy"), ("mem", "mem_free_pct")):
        v = _num(facts.get(src))
        if v is not None:
            rec[key] = round(float(v), 2)
    d = disk_free_gb(facts)
    if d is not None:
        rec["disk"] = d
    live = liveness(runners)
    rec["run"], rec["down"] = live["running"], live["down"]
    return rec


def _clean_sample(rec):
    if not isinstance(rec, dict) or _num(rec.get("t")) is None:
        return None
    out = {"t": int(rec["t"])}
    for k in SERIES_WORST:
        v = _num(rec.get(k))
        if v is not None:
            out[k] = v
    return out


def load_samples(path, now, keep=KEEP_SECS):
    """The samples of PATH newer than NOW - KEEP, oldest first; damaged or partly written lines are skipped."""
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    rec = _clean_sample(json.loads(line))
                except ValueError:
                    continue
                if rec is not None and rec["t"] > now - keep:
                    out.append(rec)
    except OSError:
        return []
    out.sort(key=lambda r: r["t"])
    return out[-RING_MAX:]


class Ring:
    """The last KEEP seconds of samples, in memory (thread-safe), mirrored to a JSONL file when PATH is given: one
    appended line per sample; the file is rewritten from memory once it holds a quarter more lines than kept."""

    def __init__(self, path=None, keep=KEEP_SECS, cap=RING_MAX):
        import collections
        import threading
        self.path, self.keep, self.cap = path, keep, cap
        self._items = collections.deque(maxlen=cap)
        self._lock = threading.Lock()
        self._lines = 0

    def load(self, now):
        if not self.path:
            return
        recs = load_samples(self.path, now, self.keep)
        with self._lock:
            self._items.clear()
            self._items.extend(recs)
        self._rewrite()

    def add(self, rec):
        rec = _clean_sample(rec)
        if rec is None:
            return
        with self._lock:
            if self._items and rec["t"] <= self._items[-1]["t"]:
                return
            self._items.append(rec)
            while self._items and self._items[0]["t"] <= rec["t"] - self.keep:
                self._items.popleft()
        if not self.path:
            return
        if self._lines >= self.cap + self.cap // 4:
            self._rewrite()
            return
        try:
            with open(self.path, "a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(rec, separators=(",", ":")) + "\n")
            self._lines += 1
        except OSError:
            pass

    def _rewrite(self):
        if not self.path:
            return
        items = self.items()
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                for rec in items:
                    f.write(json.dumps(rec, separators=(",", ":")) + "\n")
            os.replace(tmp, self.path)
            self._lines = len(items)
        except OSError:
            pass

    def items(self):
        with self._lock:
            return list(self._items)


def thin(samples, points=HISTORY_POINTS):
    """At most POINTS samples over the same time span: one per equal time bucket, each figure its worst value in
    the bucket (highest load, pressure, busy and stopped count; lowest free memory, free disk and running count),
    so a short peak stays visible; t is the bucket's last sample time."""
    samples = [s for s in samples or () if isinstance(s, dict) and _num(s.get("t")) is not None]
    if len(samples) <= points:
        return [dict(s) for s in samples]
    t0, t1 = samples[0]["t"], samples[-1]["t"]
    width = max((t1 - t0) / float(points), 1e-9)
    buckets = {}
    for s in samples:
        b = min(int((s["t"] - t0) / width), points - 1)
        cur = buckets.get(b)
        if cur is None:
            buckets[b] = dict(s)
            continue
        cur["t"] = s["t"]
        for k, pick in SERIES_WORST.items():
            if _num(s.get(k)) is not None:
                cur[k] = pick(cur[k], s[k]) if _num(cur.get(k)) is not None else s[k]
    return [buckets[b] for b in sorted(buckets)]


def health_answer(facts, policy, runners, read_at, web_started, now, samples=None):
    """The GET /api/health answer (no reads here: every value is passed in)."""
    figs = figures(facts, policy)
    live = liveness(runners)
    states = [f["state"] for f in figs] + [live["state"]]
    worst = "bad" if "bad" in states else ("warn" if "warn" in states else "ok")
    out = {"read_at": read_at, "figures": figs, "live": live, "runners": runners or [], "worst": worst,
           "web": {"started": int(web_started), "up_secs": max(0, int(now - web_started))},
           "every": SAMPLE_EVERY, "keep": KEEP_SECS, "system": (facts or {}).get("system")}
    if samples is not None:
        out["history"] = thin(samples, HISTORY_POINTS)
    return out


def _policy():
    """The machine policy (controls.py next to engine/), or {} when it cannot be read."""
    kit = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        if kit not in sys.path:
            sys.path.insert(0, kit)
        import controls
        return controls.read_policy()[0]
    except Exception:          # noqa: BLE001  the defaults hold
        return {}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="health.py", description="How busy this computer is, and whether a runner or the web dashboard "
                                 "stopped without being asked.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("machine", help="load, memory, disk and CPU pressure of this computer")
    p.add_argument("--json", action="store_true", help="print the figures as JSON")
    p.add_argument("--repo", action="append", default=[], help="a repository whose disk to read (repeatable)")
    p.add_argument("--quick", action="store_true", help="skip the half-second processor reading on Windows")
    r = sub.add_parser("runner", help="did this project's runner stop without being asked?")
    r.add_argument("--loop", default="loopster", help="the project's loopster folder (default: ./loopster)")
    r.add_argument("--json", action="store_true", help="print the state as JSON (null when all is well)")
    w = sub.add_parser("web", help="did the web dashboard stop without being asked?")
    w.add_argument("--state", help="the web state folder (default: $LOOPSTER_WEB_STATE or <kit home>/web/state)")
    w.add_argument("--json", action="store_true", help="print the state as JSON (null when all is well)")
    s = sub.add_parser("status", help="the status lines: a runner that stopped unexpectedly, an overloaded machine "
                       "(nothing when all is well)")
    s.add_argument("--loop", default="loopster", help="the project's loopster folder (default: ./loopster)")
    a = ap.parse_args(argv)
    if a.cmd == "status":
        for line in status_lines(a.loop):
            print(line)
        return 0
    if a.cmd == "web":
        st = web_state(a.state)
        if a.json:
            print(json.dumps(st, indent=1))
        else:
            print(web_status_line(st) if st else "loopster web: no unexpected stop")
        return 0
    if a.cmd == "runner":
        st = runner_state(a.loop)
        if a.json:
            print(json.dumps(st, indent=1))
        elif st:
            print(runner_status_line(st))
        else:
            print("Runner: no unexpected stop")
        return 0
    kit_home = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    facts = machine_facts(a.repo or [os.getcwd()], kit_home, quick=a.quick)
    recs = overloaded(facts, _policy())
    if a.json:
        out = dict(facts)
        out["overloaded"] = recs
        print(json.dumps(out, indent=1))
    else:
        print("machine: " + (recs[0]["reason"] if recs else "ok: " + summary_line(facts)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
