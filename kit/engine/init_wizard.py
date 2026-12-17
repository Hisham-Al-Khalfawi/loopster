#!/usr/bin/env python3
"""`loopster init`: set up a repository for Loopster (FEATURES § 8.3).

Asks, in order: the repository (offers `git init`), installing Loopster, sandbox mode, runner verification,
notifications, autostart at boot, the time zone for displayed times, the plan review step, steps at once,
when Claude asks the planning questions (all up front, or at stage gates with a strategy and a timeout) and the
scheduled full test step of new programs (LOOPSTER_TESTS_FINAL).
Every question has a flag; `--yes` takes the recommended answer for each question no flag answers, so scripts
need no terminal. Without a terminal and without `--yes` (or `--interactive`, which reads the answers line by
line from stdin) it exits 2 and lists the flags. Re-running shows the current values as the defaults.

Where answers go: LOOPSTER_TZ to the machine config `<kit home>/config.env` (only that line is changed);
the platform keys become the committed baseline in `loopster/models.conf` through Loopster's own `controls.py`
(`set`, then `request save-defaults`: the same validation and audit as "save defaults" in the page);
autostart through `loopster/autostart.sh enable|disable` (`autostart.ps1` on Windows). Only changed values are
written, so a re-run with the same answers changes nothing.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent                      # kit source folder or <kit home>
for _p in (str(KIT),):
    if _p not in sys.path:
        sys.path.insert(0, _p)

SANDBOX = ("off", "repo", "strict", "process", "container")
VERIFY = ("off", "commands", "full")
NOTIFY = ("none", "ntfy", "telegram", "email", "desktop", "webhook")
ONOFF = ("off", "on")
QUESTIONS = ("upfront", "gates")
GATE_STRATEGY = ("wait-then-default", "wait", "continue")
TESTS_FINAL = ("off", "program", "build")
PLATFORM_KEYS = ("LOOPSTER_SANDBOX", "LOOPSTER_VERIFY", "LOOPSTER_NOTIFY", "LOOPSTER_NOTIFY_CHANNELS", "LOOPSTER_PLAN_REVIEW",
                 "LOOPSTER_PARALLEL", "LOOPSTER_QUESTIONS", "LOOPSTER_GATE_STRATEGY", "LOOPSTER_GATE_TIMEOUT", "LOOPSTER_TESTS_FINAL")

FLAGS = """flags (each answers one question; --yes takes the recommended answer for the rest):
  --repo <path>                 1 repository (a git repository; --git-init/--no-git-init when it is not one)
  --install / --no-install      2 install the loop into it
  --sandbox off|repo|strict|process|container   3 sandbox mode for workers
  --verify off|commands|full    4 runner verification after each step
  --notify none|ntfy|telegram|email|desktop|webhook   5 notification channel
  --autostart / --no-autostart  6 start the runner at boot
  --tz local|<zone>|<offset>    7 time zone for displayed times (machine-wide)
  --plan-review off|on          8 plan review step for new programs
  --parallel auto|1-64          8 steps at once (auto: as many as the computer has room for)
  --questions upfront|gates     9 when Claude asks a new program's planning questions (gates: at each stage)
  --gate-strategy wait-then-default|wait|continue   9 what the loop does while a stage's questions are open
  --gate-timeout <duration>     9 how long it waits before it takes the recommended answers (e.g. 12h)
                                (wait-then-default; continue once nothing else can run)
  --tests-final off|program|build   10 a "Full test" step at the end of new programs (build: only the last
                                queued one)"""


class Abort(Exception):
    def __init__(self, msg, code=1):
        super().__init__(msg)
        self.code = code


def _run(argv, cwd=None, timeout=300):
    try:
        r = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return 127, str(e)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _py():
    return [sys.executable or "python3", "-B"]


def _windows():
    return os.name == "nt"


def git_top(path):
    rc, out = _run(["git", "-C", str(path), "rev-parse", "--show-toplevel"], timeout=20)
    return out.strip() if rc == 0 and out.strip() else None


# --- answers ---------------------------------------------------------------------------------------------
class Asker:
    """Asks on OUT, reads answers from INP; with ASK false every question takes its default."""

    def __init__(self, ask, inp, out):
        self.ask, self.inp, self.out = ask, inp, out

    def say(self, text=""):
        print(text, file=self.out, flush=True)

    def question(self, n, text, default, check, given=None, hint=""):
        """GIVEN (a flag) wins; else ask (empty line or end of input = DEFAULT); else DEFAULT."""
        if given is not None:
            try:
                return check(given)
            except ValueError as e:
                raise Abort(f"question {n} ({text}): {given!r}: {e}", 2) from None
        if not self.ask:
            return check(default)
        for _ in range(3):
            self.out.write(f"{n}. {text}{' (' + hint + ')' if hint else ''} [{default}]: ")
            self.out.flush()
            line = self.inp.readline()
            ans = line.strip()
            if not line or not ans:
                if not line:
                    self.say()         # end of input: finish the prompt line
                return check(default)
            try:
                return check(ans)
            except ValueError as e:
                self.say(f"   {e}")
        raise Abort(f"no valid answer to question {n}", 2)


def choice(values):
    def check(v):
        v = str(v).strip().lower()
        if v not in values:
            raise ValueError(f"choose one of: {' '.join(values)}")
        return v
    return check


def yesno(v):
    if isinstance(v, bool):
        return v
    v = str(v).strip().lower()
    if v in ("y", "yes", "on", "1", "true"):
        return True
    if v in ("n", "no", "off", "0", "false"):
        return False
    raise ValueError("answer yes or no")


def yn(b):
    return "yes" if b else "no"


def parallel(v):
    v = str(v).strip().lower()
    if v == "auto":
        return v
    if not re.match(r"^[0-9]{1,3}\Z", v) or not 1 <= int(v) <= 64:
        raise ValueError("auto or a whole number from 1 to 64")
    return str(int(v))


def parallel_old(v):
    """The answer for a Loopster older than 4.13: a whole number from 1 to 8."""
    v = str(v).strip()
    if not re.match(r"^[0-9]{1,3}\Z", v) or not 1 <= int(v) <= 8:
        raise ValueError("a whole number from 1 to 8 (automatic needs a newer Loopster: run loopster update)")
    return str(int(v))


def takes_auto(loop):
    """Whether this project's own Loopster knows LOOPSTER_PARALLEL=auto (4.13)."""
    return '"auto_int"' in (loop / "controls.py").read_text(encoding="utf-8")


def gate_timeout(v):
    """A duration as LOOPSTER_GATE_TIMEOUT takes it (`12h`, `30m`, `1d`; 1 minute to 30 days)."""
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    import gates
    v = str(v).strip()
    try:
        gates.duration(v)
    except ValueError:
        raise ValueError("a duration from 1m to 30d, such as 12h, 30m or 1d") from None
    return v


def tz(v):
    v = str(v).strip()
    if v.lower() == "local":
        return "local"
    import config
    if config.tz_spec(v, warn=False)[0] == "local":
        raise ValueError("local, a zone name such as Europe/Berlin, or an offset such as +03:00")
    return v


# --- machine config --------------------------------------------------------------------------------------
def config_file():
    import config
    return config.config_path()


def current_tz():
    import config
    return (config.raw_get("LOOPSTER_TZ", warn=False) or "local").strip() or "local"


def write_machine_key(key, value):
    """Change KEY's line in config.env (or append it); every other line stays as it is."""
    p = config_file()
    if p is None:
        raise Abort("LOOPSTER_CONFIG is set to an empty value: no machine config to write")
    text = p.read_text(encoding="utf-8") if p.is_file() else ""
    lines, done = text.splitlines(keepends=True), False
    for i, line in enumerate(lines):
        if re.match(rf"^\s*(?:export\s+)?{key}\s*=", line):
            lines[i] = f"{key}={value}\n"
            done = True
    if not done:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        lines.append(f"{key}={value}\n")
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text("".join(lines), encoding="utf-8")
    os.replace(tmp, p)
    try:
        import config
        config.clear_cache()
    except (ImportError, AttributeError):
        pass


# --- platform --------------------------------------------------------------------------------------------
def controls_argv(loop):
    script = loop / "controls.py"
    return _py() + [str(script), "--loop-dir", str(loop)] if script.is_file() else None


def platform_values(loop):
    """{key: (value, source)} of the effective platform settings, or None when Loopster has no controls."""
    argv = controls_argv(loop)
    if argv is None:
        return None
    rc, out = _run(argv + ["show", "--json"], timeout=60)
    if rc != 0:
        raise Abort(f"controls.py show failed: {out.strip()[-300:]}")
    data = json.loads(out)
    return {k: (v["value"], v["source"]) for k, v in data["values"].items()}


def recommend_sandbox(loop):
    """(mode, reason): repo when its requirements are met (Linux, macOS); container on Windows with docker or
    podman; else off."""
    if _windows():
        if shutil.which("docker") or shutil.which("podman"):
            return "container", "docker or podman found"
        return "off", "no docker or podman found (the container mode needs one)"
    rc, out = _run(_py() + [str(HERE / "sandbox.py"), "check", "--mode", "repo", "--json", "--loop-dir", str(loop)],
                   timeout=60)
    try:
        r = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        r = {"ok": rc == 0, "reason": out.strip()[:200]}
    if r.get("ok"):
        return "repo", "its requirements are met"
    return "off", (r.get("reason") or "the repo mode is not available here")


def autostart_argv(loop, cmd):
    if _windows():
        return [os.environ.get("LOOPSTER_PWSH") or "pwsh", "-NoProfile", "-File", str(loop / "autostart.ps1"), cmd]
    return ["bash", str(loop / "autostart.sh"), cmd]


def autostart_on(loop):
    rc, out = _run(autostart_argv(loop, "status"), timeout=60)
    return rc == 0 and "autostart: enabled" in out


def install(repo):
    if _windows():
        argv = [os.environ.get("LOOPSTER_PWSH") or "pwsh", "-NoProfile", "-File",
                str(next((p for p in (KIT / "install.ps1", KIT / "win" / "install.ps1") if p.is_file()),
                         KIT / "install.ps1")), str(repo)]
    else:
        argv = ["bash", str(KIT / "install.sh"), str(repo)]
    rc, out = _run(argv, timeout=600)
    if rc != 0:
        raise Abort(f"installing Loopster failed (exit {rc}): {out.strip()[-400:]}")


def save_platform(loop, changes, a):
    argv = controls_argv(loop)
    for k, v in changes.items():
        rc, out = _run(argv + ["set", k, v], timeout=60)
        if rc != 0:
            raise Abort(f"controls.py set {k} {v} failed: {out.strip()[-300:]}")
    rc, out = _run(argv + ["request", "save-defaults", "--keys", *changes], timeout=120)
    if rc != 0:
        raise Abort(f"saving the defaults failed: {out.strip()[-300:]}")
    a.say("   save-defaults request " + (out.strip().splitlines() or ["sent"])[-1].strip())


# --- the wizard ------------------------------------------------------------------------------------------
def parse_args(argv):
    ap = argparse.ArgumentParser(prog="loopster init", description=__doc__.split("\n\n")[0],
                                 epilog=FLAGS, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", nargs="?", help="the repository (same as --repo)")
    ap.add_argument("--repo")
    ap.add_argument("--yes", "-y", action="store_true", help="take the recommended answer for every question")
    ap.add_argument("--interactive", action="store_true",
                    help="ask even without a terminal (answers read line by line from stdin)")
    ap.add_argument("--git-init", dest="git_init", action="store_true", default=None)
    ap.add_argument("--no-git-init", dest="git_init", action="store_false")
    ap.add_argument("--install", dest="install", action="store_true", default=None)
    ap.add_argument("--no-install", dest="install", action="store_false")
    ap.add_argument("--sandbox", choices=SANDBOX)
    ap.add_argument("--verify", choices=VERIFY)
    ap.add_argument("--notify", choices=NOTIFY)
    ap.add_argument("--autostart", dest="autostart", action="store_true", default=None)
    ap.add_argument("--no-autostart", dest="autostart", action="store_false")
    ap.add_argument("--tz")
    ap.add_argument("--plan-review", choices=ONOFF)
    ap.add_argument("--parallel")
    ap.add_argument("--questions", choices=QUESTIONS)
    ap.add_argument("--gate-strategy", dest="gate_strategy", choices=GATE_STRATEGY)
    ap.add_argument("--gate-timeout", dest="gate_timeout")
    ap.add_argument("--tests-final", dest="tests_final", choices=TESTS_FINAL)
    return ap.parse_args(argv)


def wizard(args, a):
    if args.gate_timeout is not None:       # checked even when question 9 does not ask for it
        a.question(9, "Take the recommended answers after", "12h", gate_timeout, args.gate_timeout)
    # 1 repository
    given = args.repo or args.path
    top = git_top(os.getcwd())
    repo = Path(a.question(1, "Repository", top or os.getcwd(), str, given)).expanduser().resolve()
    if not repo.is_dir():
        raise Abort(f"{repo}: no such folder", 2)
    if repo == Path.home().resolve() or repo == Path(repo.anchor):
        raise Abort(f"refusing to set up {repo} (pick a project folder)", 2)
    found = git_top(repo)
    if found is None:
        if not a.question(1, f"{repo} is not a git repository. Run git init there?", "yes", yesno,
                          args.git_init):
            raise Abort(f"{repo} is not a git repository (create one with: git init)")
        rc, out = _run(["git", "init", "-q", str(repo)], timeout=60)
        if rc != 0:
            raise Abort(f"git init failed: {out.strip()}")
        a.say(f"   git init: {repo}")
        found = str(repo)
    repo = Path(found).resolve()
    loop = repo / "loopster"

    # 2 install
    if (loop / "runner.sh").is_file() or (loop / "runner.ps1").is_file():
        a.say(f"2. Loopster is installed in {repo} already.")
        if args.install:
            a.say("   (to upgrade it, run: loopster update)")
    elif a.question(2, f"Install Loopster into {repo}?", "yes", yesno, args.install):
        install(repo)
        a.say(f"   installed: {loop}")
    else:
        a.say("   Loopster is not installed: questions 3, 4, 5, 6, 8 and 9 are skipped (they set Loopster).")
        loop = None

    changes, autostart, notify_off = {}, None, False
    vals = platform_values(loop) if loop else None
    if loop and vals is None:
        a.say("   This project's Loopster has no controls.py: run `loopster update`, then init again for its settings.")
    if vals:
        def cur(key, recommended):
            v, src = vals.get(key, (recommended, "default"))
            return v if src != "default" else recommended

        # 3 sandbox
        rec, why = recommend_sandbox(loop)
        default = cur("LOOPSTER_SANDBOX", rec)
        sandbox = a.question(3, "Sandbox mode for workers", default, choice(SANDBOX), args.sandbox,
                             hint=f"recommended {rec}: {why}")
        # 4 verify
        verify = a.question(4, "Runner verification after each step", cur("LOOPSTER_VERIFY", "commands"),
                            choice(VERIFY), args.verify, hint="recommended commands")
        # 5 notifications
        chans = (vals.get("LOOPSTER_NOTIFY_CHANNELS", ("", ""))[0] or "").split()
        cur_notify = chans[0] if vals.get("LOOPSTER_NOTIFY", ("off", ""))[0] == "on" and chans else "none"
        # OWNER-UX § 6d.3 (4.7 S007): recommend one channel (the default stays none: earlier behaviour)
        notify = a.question(5, "Notification channel", cur_notify, choice(NOTIFY), args.notify,
                            hint="none, " + ", ".join(NOTIFY[1:])
                            + ("; recommended ntfy: no account needed, owner actions, stuck steps and an expiring"
                               " sign-in reach your phone" if cur_notify == "none" else ""))
        notify_off = notify == "none"
        # 6 autostart
        was_on = autostart_on(loop)
        autostart = a.question(6, "Start the runner at boot", yn(was_on), yesno, args.autostart)
        want = {"LOOPSTER_SANDBOX": sandbox, "LOOPSTER_VERIFY": verify}
        if notify != cur_notify:
            want["LOOPSTER_NOTIFY"] = "off" if notify == "none" else "on"
            if notify != "none":
                want["LOOPSTER_NOTIFY_CHANNELS"] = notify
    # 7 time zone (machine-wide)
    old_tz = current_tz()
    new_tz = a.question(7, "Time zone for displayed times", old_tz, tz, args.tz,
                        hint="local, a zone such as Europe/Berlin, or +03:00")
    if vals:
        # 8 plan review, steps at once
        want["LOOPSTER_PLAN_REVIEW"] = a.question(8, "Plan review step for new programs", cur("LOOPSTER_PLAN_REVIEW", "off"),
                                              choice(ONOFF), args.plan_review)
        auto = takes_auto(loop)
        want["LOOPSTER_PARALLEL"] = a.question(8, "Steps at once", cur("LOOPSTER_PARALLEL", "auto" if auto else "1"),
                                           parallel if auto else parallel_old, args.parallel,
                                           hint="auto, or 1 to 64" if auto else "1 to 8")
        # 9 planning questions: all up front, or at stage gates (a loop older than 4.7 has no such keys)
        if "LOOPSTER_QUESTIONS" in vals:
            want["LOOPSTER_QUESTIONS"] = mode = a.question(
                9, "When Claude asks a new program's planning questions", cur("LOOPSTER_QUESTIONS", "upfront"),
                choice(QUESTIONS), args.questions,
                hint="upfront: all before it starts; gates: each stage's questions when Loopster reaches it")
            if mode == "gates":
                want["LOOPSTER_GATE_STRATEGY"] = strategy = a.question(
                    9, "When a stage's questions are open, Loopster should", cur("LOOPSTER_GATE_STRATEGY",
                                                                              "wait-then-default"),
                    choice(GATE_STRATEGY), args.gate_strategy,
                    hint="wait-then-default: wait, then take the recommended answers; wait: as long as it takes; "
                         "continue: run the steps that do not need the answers")
                if strategy != "wait":       # continue takes the defaults too, once nothing else can run
                    want["LOOPSTER_GATE_TIMEOUT"] = a.question(
                        9, "Take the recommended answers after", cur("LOOPSTER_GATE_TIMEOUT", "12h"), gate_timeout,
                        args.gate_timeout, hint="1m to 30d, such as 12h")
        # 10 scheduled full test (OWNER-UX § 6n.1 item 5, 4.7 S008b; a loop older than 4.7 has no such key)
        if "LOOPSTER_TESTS_FINAL" in vals:
            want["LOOPSTER_TESTS_FINAL"] = a.question(
                10, "A \"Full test\" step that runs every test suite at the end of new programs",
                cur("LOOPSTER_TESTS_FINAL", "off"), choice(TESTS_FINAL), args.tests_final,
                hint="off; program: in every program; build: only in a program queued while no other waits. Pairs "
                     "with LOOPSTER_TESTS=changed: changed tests per step, a full test at the end")
        changes = {k: v for k, v in want.items() if vals.get(k, (None,))[0] != v}

    # --- write ---
    a.say("")
    if new_tz != old_tz:
        write_machine_key("LOOPSTER_TZ", new_tz)
        a.say(f"config: LOOPSTER_TZ={new_tz} in {config_file()}")
    if changes:
        save_platform(loop, changes, a)
        a.say("loopster/models.conf: " + " ".join(f"{k}={v}" for k, v in changes.items()))
    if vals and autostart != was_on:
        rc, out = _run(autostart_argv(loop, "enable" if autostart else "disable"), timeout=120)
        if rc != 0:
            raise Abort(f"autostart failed: {out.strip()[-300:]}")
        a.say(out.strip().splitlines()[-1] if out.strip() else f"autostart: {'enabled' if autostart else 'disabled'}")
    if new_tz == old_tz and not changes and (not vals or autostart == was_on):
        a.say("Nothing changed: every answer matches the current setting.")

    a.say("")
    a.say("Next:")
    if vals and changes.get("LOOPSTER_NOTIFY") == "on":
        a.say(f"  loopster notify setup {changes['LOOPSTER_NOTIFY_CHANNELS']}   (enter the channel's secrets)")
    if notify_off:
        a.say("  Recommended: turn on one notification channel, so owner actions, stuck or deferred steps and an")
        a.say(f"  expiring Claude Code sign-in reach you: loopster init --notify ntfy --repo {repo}"
              "   (ntfy needs no account)")
    a.say(f"  loopster new --template feature --repo {repo}   (write a program from a template)")
    a.say("  or, in Claude Code in that repository, ask for the work: the loopster-program skill splits it into steps")
    a.say("  and hands them to Loopster.")
    return 0


def main(argv=None, stdin=None, stdout=None):
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    try:
        args = parse_args(sys.argv[1:] if argv is None else argv)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 2
    if args.repo and args.path and Path(args.repo).expanduser().resolve() != Path(args.path).expanduser().resolve():
        print("loopster init: give the repository once (a path or --repo)", file=sys.stderr)
        return 2
    tty = False
    try:
        tty = stdin.isatty()
    except (AttributeError, ValueError):
        pass
    if not args.yes and not args.interactive and not tty:
        print("loopster init: no terminal to ask in. Pass --yes (recommended answers) and flags for the "
              "answers you want, or --interactive to read the answers from stdin.\n" + FLAGS, file=sys.stderr)
        return 2
    for flag, check in (("--tz", tz), ("--parallel", parallel)):     # refuse bad flags before changing anything
        val = getattr(args, flag[2:])
        if val is not None:
            try:
                check(val)
            except ValueError as e:
                print(f"loopster init: {flag} {val!r}: {e}", file=sys.stderr)
                return 2
    a = Asker(ask=not args.yes, inp=stdin, out=stdout)
    try:
        return wizard(args, a)
    except Abort as e:
        print(f"loopster init: {e}", file=sys.stderr)
        return e.code
    except KeyboardInterrupt:
        print("\nloopster init: stopped; nothing more was changed", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
