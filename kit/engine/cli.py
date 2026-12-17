#!/usr/bin/env python3
"""The `loopster` command: one table of subcommands, each a thin wrapper over an existing kit script.

Called by the shell launchers `bin/loopster` (bash) and `bin/loopster.ps1` / `bin/loopster.cmd` (PowerShell,
cmd.exe) as `cli.py --kit <kit folder> --shell bash|pwsh <subcommand> [args…]`; the old-name launchers (aliases
until 5.0, listed in `engine/aliases.py`) add `--alias <old name>`, which prints the rename notice once per day.
The kit folder is the installed kit home (`<kit home>/bin/..`) or the source tree (`kit/`); both have the same layout for
`engine/`, `web/`, `demo/` and `templates/`.

Platform subcommands take `--repo <path>` (default: the git top level of the current folder) and run the
platform's own copy of the script in `<repo>/loopster/`. To add a subcommand, add one `Sub` to `SUBCOMMANDS`.
"""
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections import namedtuple
from pathlib import Path

USAGE = 2          # unknown subcommand, bad arguments, nothing to wrap

# name, usage line, one-line summary, handler(ctx, args) -> (argv, cwd) or an int exit code
Sub = namedtuple("Sub", "name usage summary handler")


class Ctx:
    def __init__(self, kit, shell):
        self.kit = Path(kit).resolve()
        self.shell = shell
        self.py = [sys.executable or "python3", "-B"]

    # --- locating scripts -------------------------------------------------------------------------
    def kit_file(self, *parts):
        return self.kit.joinpath(*parts)

    def ps1(self, name):
        """A PowerShell kit script: flat in the kit home, under win/ in the source tree."""
        for p in (self.kit / name, self.kit / "win" / name):
            if p.is_file():
                return p
        return self.kit / name

    def top_file(self, name):
        """setup.sh, uninstall.sh and their .ps1 twins: in the kit home (uninstall) or one level up (source)."""
        for p in (self.kit / name, self.kit.parent / name):
            if p.is_file():
                return p
        return None

    def script(self, path, args):
        """argv to run a shell script in the caller's shell family."""
        path = str(path)
        if path.endswith(".ps1"):
            return [os.environ.get("LOOPSTER_PWSH") or "pwsh", "-NoProfile", "-File", path] + list(args)
        return ["bash", path] + list(args)

    def shell_script(self, folder, stem, args, kit_ps1=False):
        """`<stem>.sh` from bash, `<stem>.ps1` from PowerShell."""
        if self.shell == "pwsh":
            p = self.ps1(stem + ".ps1") if kit_ps1 else Path(folder) / (stem + ".ps1")
        else:
            p = Path(folder) / (stem + ".sh")
        return self.script(p, args)


def die(msg, code=USAGE):
    print("loopster: " + msg, file=sys.stderr)
    return code


def take_opt(args, name):
    """Remove `name VALUE` / `name=VALUE` from args; return (value or None, rest)."""
    out, val, i = [], None, 0
    while i < len(args):
        a = args[i]
        if a == name:
            if i + 1 >= len(args):
                raise ValueError(f"{name} needs a value")
            val = args[i + 1]
            i += 2
            continue
        if a.startswith(name + "="):
            val = a[len(name) + 1:]
        else:
            out.append(a)
        i += 1
    return val, out


def take_flag(args, name):
    return name in args, [a for a in args if a != name]


def git_top(cwd):
    try:
        r = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=cwd, capture_output=True, text=True,
                           timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


def platform_dir(repo):
    """The project's Loopster folder: <repo>/loopster; a 4.x project that install has not moved yet still has <repo>/loop."""
    new, old = repo / "loopster", repo / "loop"  # names: old
    return old if old.is_dir() and not new.is_dir() else new


def resolve_repo(args, need_loop=True):
    """(repo Path, remaining args) from --repo or the current folder's git top level; raises ValueError."""
    val, rest = take_opt(args, "--repo")
    if val is not None:
        repo = Path(val).expanduser()
        if not repo.is_dir():
            raise ValueError(f"--repo {val}: no such folder")
        repo = Path(git_top(str(repo)) or repo)
    else:
        top = git_top(os.getcwd())
        if top is None:
            raise ValueError("not inside a git repository (cd into a project, or pass --repo <path>)")
        repo = Path(top)
    repo = repo.resolve()
    if need_loop and not platform_dir(repo).is_dir():
        raise ValueError(f"{repo} has no loopster/ folder (install one with: loopster init {repo})")
    return repo, rest


def need(path, what):
    """None when the file exists, else an error exit naming what is missing."""
    if path is not None and Path(path).is_file():
        return None
    return die(f"{what} is not installed in this kit version ({path} is missing)", 1)


# --- handlers ------------------------------------------------------------------------------------------
def engine_tool(script, *pre):
    def h(ctx, args):
        p = ctx.kit_file("engine", script)
        return need(p, script) or (ctx.py + [str(p)] + list(pre) + args, None)
    return h


def h_capacity(ctx, args):
    """`loopster capacity [--json]` = `capacity.py show` for the current project; other commands go through as given."""
    if args and not args[0].startswith("-") or any(a in ("-h", "--help") for a in args):
        return engine_tool("capacity.py")(ctx, args)
    repo, rest = take_opt(args, "--repo")
    repo = repo or git_top(os.getcwd())
    return engine_tool("capacity.py", "show", *(["--repo", repo] if repo else []))(ctx, rest)


def h_new(ctx, args):
    return engine_tool("templates.py", "new")(ctx, args)


def h_templates(ctx, args):
    if not args:
        args = ["list"]
    return engine_tool("templates.py")(ctx, args)


def h_demo(ctx, args):
    p = ctx.kit_file("demo", "make_demo.py")
    err = need(p, "the demo")
    if err is not None:
        return err
    if args[:1] == ["build"]:
        return ctx.py + [str(p), "build"] + args[1:], None
    if args[:1] == ["--stop"]:
        return die("the demo runs in the foreground: end it with Ctrl+C in its terminal", 1)
    return ctx.py + [str(p), "serve"] + args, None


WEB_ACTIONS = {"start": "--start", "stop": "--stop", "status": "--status", "token": "--token"}


def h_web(ctx, args):
    p = ctx.kit_file("web", "server.py")
    err = need(p, "the web dashboard")
    if err is not None:
        return err
    if args and args[0] in WEB_ACTIONS:
        args = [WEB_ACTIONS[args[0]]] + args[1:]
    return ctx.py + [str(p)] + args, None


def h_hub(ctx, args):
    """hub key|test|allow|forget → engine/hub.py; hub start [<hosts.conf>] → the web server with the hub view, detached."""
    if not args or args[0] not in ("key", "test", "start", "allow", "forget"):
        return die("usage: loopster hub key [--control] [--remote-os posix|windows] | test [<hosts.conf>] | "
                   "start [<hosts.conf>] | allow --hub <name> --read <key> [--control <key>] [--level <level>] | "
                   "forget --hub <name>")
    if args[0] == "start":
        p = ctx.kit_file("web", "server.py")
        err = need(p, "the web dashboard")
        if err is not None:
            return err
        rest = args[1:]
        conf = [] if not rest or rest[0].startswith("-") else [rest.pop(0)]
        return ctx.py + [str(p), "--start", "--hub"] + conf + rest, None
    return engine_tool("hub.py")(ctx, args)


def platform_py(script, *pre, missing=None):
    def h(ctx, args):
        repo, rest = resolve_repo(args)
        p = platform_dir(repo) / script
        if not p.is_file():
            return die(missing or f"{p} is missing (upgrade this project's Loopster: loopster update, then install.sh {repo})", 1)
        return ctx.py + [str(p)] + list(pre) + rest, str(repo)
    return h


OLD_PROBLEMS = "this project's Loopster has no problems view (kit older than 4.2)"


def h_problems(ctx, args):
    """`loopster problems` = the platform's own loopster/engine/problems.py (§ 14.7)."""
    repo, rest = resolve_repo(args)
    p = platform_dir(repo) / "engine" / "problems.py"
    if not p.is_file():
        return die(OLD_PROBLEMS, 1)
    return ctx.py + [str(p), "--loop-dir", str(platform_dir(repo))] + rest, str(repo)


def h_gate(ctx, args):
    """`loopster gate list|show|answer` = the platform's own `loopster/controls.py gate` (OWNER-UX § 6.7)."""
    repo, rest = resolve_repo(args)
    if not (platform_dir(repo) / "engine" / "gates.py").is_file():
        return die("this project's Loopster has no stage gates (kit older than 4.7)", 1)
    return ctx.py + [str(platform_dir(repo) / "controls.py"), "gate"] + rest, str(repo)


def h_deps(ctx, args):
    """`loopster deps` = the platform's own `loopster/engine/deps.py view` (§ 14.7)."""
    repo, rest = resolve_repo(args)
    p = platform_dir(repo) / "engine" / "deps.py"
    if not p.is_file() or not (platform_dir(repo) / "engine" / "problems.py").is_file():
        return die(OLD_PROBLEMS.replace("problems view", "dependency view"), 1)
    return ctx.py + [str(p), "view", "--loop-dir", str(platform_dir(repo))] + rest, str(repo)


def h_brief(ctx, args):
    """`loopster brief …` = the platform's own loopster/engine/brief.py, else the kit's: the planner builds a brief
    before its program is installed (§ 15.4). Runs in the current folder, so relative file arguments work."""
    repo, rest = resolve_repo(args)
    if not rest or rest[0].startswith("-"):
        return die("usage: loopster brief skeleton|check|stale|topic|stamp|snapshot|gain … [--repo <path>]")
    p = platform_dir(repo) / "engine" / "brief.py"
    if not p.is_file():
        p = ctx.kit_file("engine", "brief.py")
    return need(p, "brief.py") or (ctx.py + [str(p)] + rest + ["--repo", str(repo)], None)


def h_knowledge(ctx, args):
    """`loopster knowledge …` = the platform's own loopster/engine/knowledge.py, else the kit's (§ 16.2): the planner
    reads and builds a project's knowledge files. Runs in the current folder."""
    repo, rest = resolve_repo(args)
    if not rest or rest[0].startswith("-"):
        return die("usage: loopster knowledge skeleton|check|stale|section|stamp … [--repo <path>]")
    p = platform_dir(repo) / "engine" / "knowledge.py"
    if not p.is_file():
        p = ctx.kit_file("engine", "knowledge.py")
    return need(p, "knowledge.py") or (ctx.py + [str(p)] + rest + ["--repo", str(repo)], None)


def h_adopt(ctx, args):
    """`loopster adopt …` = the platform's own loopster/engine/adopt.py, else the kit's (FEATURES § 22.8): what
    adoption would do at the next program start, the knowledge-files bootstrap, the S000b step line."""
    repo, rest = resolve_repo(args)
    if not rest or rest[0].startswith("-"):
        return die("usage: loopster adopt plan|knowledge-program|brief-step … [--repo <path>]")
    p = platform_dir(repo) / "engine" / "adopt.py"
    if not p.is_file():
        p = ctx.kit_file("engine", "adopt.py")
    return need(p, "adopt.py") or (ctx.py + [str(p)] + rest + ["--repo", str(repo)], None)


def h_pitfalls(ctx, args):
    """`loopster pitfalls …` = the platform's own loopster/engine/pitfalls.py, else the kit's (FEATURES § 18.1):
    learned pitfalls of the loop's failed attempts."""
    repo, rest = resolve_repo(args)
    if not rest or rest[0].startswith("-"):
        return die("usage: loopster pitfalls list|candidates|apply|drop|propose … [--repo <path>]")
    p = platform_dir(repo) / "engine" / "pitfalls.py"
    if not p.is_file():
        p = ctx.kit_file("engine", "pitfalls.py")
    return need(p, "pitfalls.py") or (ctx.py + [str(p)] + rest + ["--repo", str(repo)], None)


def h_start(ctx, args):
    repo, rest = resolve_repo(args)
    return ctx.shell_script(platform_dir(repo), "start", rest), str(repo)


def h_stop(ctx, args):
    if any(a in ("-h", "--help") for a in args):     # help only: never sets the stop flag
        print("usage: loopster stop [--repo <path>]\n  Stop the runner after the step it is running now.")
        return 0
    repo, rest = resolve_repo(args)
    if rest:
        return die(f"stop takes only --repo <path>, not {' '.join(rest)} (see loopster stop --help)")
    flag = "-Stop" if ctx.shell == "pwsh" else "--stop"
    return ctx.shell_script(platform_dir(repo), "start", [flag] + rest), str(repo)


def h_notify(ctx, args):
    repo, rest = resolve_repo(args)
    if rest[:1] == ["test"] and len(rest) > 1 and not rest[1].startswith("-"):
        rest = ["test", "--channel"] + rest[1:]           # `notify test <channel>`, as the help shows it
    p = platform_dir(repo) / "engine" / "notify.py"
    if not p.is_file():
        p = ctx.kit_file("engine", "notify.py")
    return need(p, "notify.py") or (ctx.py + [str(p), "--loop", str(platform_dir(repo))] + rest, str(repo))


def h_schedule(ctx, args):
    """`loopster schedule …` = the platform's `controls.py schedule …`; --project <p> is --repo <p>."""
    args = ["--repo" if a == "--project" else ("--repo=" + a[10:] if a.startswith("--project=") else a)
            for a in args]
    return platform_py("controls.py", "schedule")(ctx, args)


def h_sandbox(ctx, args):
    if not args or args[0] not in ("build", "check", "token"):
        return die("usage: loopster sandbox build|check|token set [--repo <path>] [--json]")
    p = ctx.kit_file("engine", "sandbox.py")
    err = need(p, "sandbox.py")
    if err is not None:
        return err
    action, rest = args[0], args[1:]
    if action == "token":
        return ctx.py + [str(p), "token"] + rest, None
    repo, rest = resolve_repo(rest)
    loop = str(platform_dir(repo))
    if action == "build":
        return ctx.py + [str(p), "image", "build", "--loop-dir", loop] + rest, str(repo)
    return ctx.py + [str(p), "check", "--loop-dir", loop] + rest, str(repo)


def h_init(ctx, args):
    return engine_tool("init_wizard.py")(ctx, args)


def _unpack(tarball):
    dest = Path(tempfile.mkdtemp(prefix="loopster-update-"))
    with tarfile.open(tarball) as tf:
        if hasattr(tarfile, "data_filter"):
            tf.extractall(dest, filter="data")
        else:
            for m in tf.getmembers():
                if m.name.startswith("/") or ".." in Path(m.name).parts or m.issym() or m.islnk():
                    raise ValueError(f"unsafe path in {tarball}: {m.name}")
            tf.extractall(dest)
    return dest


def find_source(src):
    """The folder holding setup.sh: `src` itself or one level below it."""
    src = Path(src)
    if (src / "setup.sh").is_file() or (src / "setup.ps1").is_file():
        return src
    for d in sorted(src.iterdir()) if src.is_dir() else []:
        if d.is_dir() and ((d / "setup.sh").is_file() or (d / "setup.ps1").is_file()):
            return d
    return None


def h_update(ctx, args):
    frm, rest = take_opt(args, "--from")
    if frm is None:
        rec = ctx.kit_file("SOURCE")
        if rec.is_file():
            frm = rec.read_text(encoding="utf-8").strip()
        elif (ctx.kit.parent / "setup.sh").is_file():
            frm = str(ctx.kit.parent)
        else:
            return die("no recorded source (<kit home>/SOURCE): pass --from <folder or release tarball>", 1)
    src = Path(frm).expanduser()
    if src.is_file():
        try:
            src = _unpack(src)
        except (tarfile.TarError, OSError, ValueError) as e:
            return die(f"cannot unpack {frm}: {e}", 1)
    root = find_source(src) if src.exists() else None
    if root is None:
        return die(f"{frm}: no setup.sh or setup.ps1 found", 1)
    name = "setup.ps1" if ctx.shell == "pwsh" else "setup.sh"
    return ctx.script(root / name, rest), str(root)


def h_uninstall(ctx, args):
    plat, rest = take_opt(args, "--platform")
    if plat is not None:
        return die(f"removing one platform's Loopster is not in this kit version: stop its runner "
                   f"(loopster stop --repo {plat}), then delete {plat}/loopster by hand, keeping TASKS.md, "
                   f"PROGRESS.md and archive/ if you want the record", 1)
    _purge, rest = take_flag(rest, "--purge")
    if ctx.shell == "pwsh":                     # uninstall.ps1 takes -Yes
        rest = ["-Yes" if a in ("--yes", "-y") else a for a in rest]
    name = "uninstall.ps1" if ctx.shell == "pwsh" else "uninstall.sh"
    p = ctx.top_file(name)
    return need(p, name) or (ctx.script(p, rest), None)


def read_version(path):
    try:
        return Path(path).read_text(encoding="utf-8").strip() or "unknown"
    except OSError:
        return None


def h_version(ctx, args):
    v = read_version(ctx.kit / "VERSION") or read_version(ctx.kit.parent / "VERSION") or "unknown"
    print(f"Loopster {v} (Hisham Al-Khalfawi)")
    try:
        repo, _ = resolve_repo(args, need_loop=False)
    except ValueError:
        return 0
    lv = read_version(platform_dir(repo) / "KIT_VERSION")
    if lv:
        print(f"{repo}: Loopster {lv}" + ("  (older than the kit)" if lv != v else ""))
    return 0


SUBCOMMANDS = [
    Sub("doctor", "doctor [--json] [--needs <a,b>]", "check this machine for what Loopster needs (or only those step prerequisites)", engine_tool("doctor.py")),
    Sub("capacity", "capacity [--json]", "how many more steps and heavy jobs this computer has room for now, and why no more",
        h_capacity),
    Sub("init", "init [<repo>] [--yes …]", "set up a repository for Loopster (wizard)", h_init),
    Sub("new", "new [--template <t>] [--set K=V …] [--out <f>] [--queue]", "write a steps file from a template", h_new),
    Sub("templates", "templates [show <t>]", "list the templates, or print one", h_templates),
    Sub("demo", "demo [--port 8799] [build]", "try the dashboards on fictional demo platforms", h_demo),
    Sub("web", "web [start|stop|status|token] [--read-only]", "the web dashboard (foreground without an action)", h_web),
    Sub("hub", "hub key [--control]|test|start [<hosts.conf>]|allow|forget",
        "other machines' Loopster projects over SSH; on a machine, `allow` lets a hub in and `forget` takes it "
        "off again", h_hub),
    Sub("accounts", "accounts list|add|remove|test [<label>]", "accounts of every agent and their plan usage",
        engine_tool("accounts.py")),
    Sub("prices", "prices [--json]", "the price table per provider and model (built-in, prices.conf, LOOPSTER_AGENT_PRICES)",
        engine_tool("prices.py")),
    Sub("sessions", "sessions [hooks install|remove] [--account <a>] [--json]",
        "Claude Code sessions of every account (view); hooks: live events",
        engine_tool("sessions.py")),
    Sub("cloud", "cloud new|add|list|send|remove", "Claude Code cloud sessions on claude.ai/code",
        engine_tool("cloud.py")),
    Sub("chat", "chat send|targets|log [--project <path>]",
        "a message to a Loopster step, a background or cloud session of one project", engine_tool("chat.py")),
    Sub("token", "token create|list|show|revoke|revoke-all|catalog",
        "scoped tokens for loopster web (admin): create, list, revoke; the permission catalogue",
        engine_tool("tokens.py")),
    Sub("start", "start [--repo <path>]", "start the platform's runner", h_start),
    Sub("stop", "stop [--repo <path>]", "stop the runner after the current step", h_stop),
    Sub("status", "status [--repo <path>] [--json]", "the detailed status table", platform_py(
        "status.py", missing="this project's Loopster has no status.py (kit older than 2.0): use loopster/start.sh --status")),
    Sub("steps", "steps [--repo <path>]", "the short view: done, running and remaining steps", platform_py(
        "status.py", "--steps", missing="this project's Loopster has no status.py (kit older than 2.0): use loopster/start.sh --status")),
    Sub("problems", "problems [--repo <path>] [--json]",
        "every problem of this project's Loopster (blocked, waits, stuck, deferred …) with the owner's commands", h_problems),
    Sub("gate", "gate list|show <id>|answer <id> Q1=<n> … [--repo <path>]",
        "stage gates: the questions a program asks at a stage, and your answers", h_gate),
    Sub("deps", "deps [--repo <path>] [--step <id>] [--json]",
        "step dependencies with their states (--program, --depth: see deps --help)", h_deps),
    Sub("brief", "brief skeleton|check|stale|topic|stamp|gain [--repo <path>]",
        "program briefs: build, check, stale sources, what a step reads (see brief --help)", h_brief),
    Sub("knowledge", "knowledge skeleton|check|stale|section|stamp [--repo <path>]",
        "project knowledge files: build, check, stale entries, read a section (see knowledge --help)", h_knowledge),
    Sub("adopt", "adopt plan|knowledge-program|brief-step [--repo <path>]",
        "adopting older projects: what the next program start adds (knowledge files, a brief-writing step)", h_adopt),
    Sub("pitfalls", "pitfalls list|candidates|apply|drop|propose [--repo <path>]",
        "learned pitfalls: mistakes Loopster saw in 3 attempts and the fix that worked (see pitfalls --help)",
        h_pitfalls),
    Sub("dashboard", "dashboard [--repo <path>] [--once]", "the terminal dashboard", platform_py("dashboard.py")),
    Sub("controls", "controls <args> [--repo <path>]", "show or change settings, send requests", platform_py("controls.py")),
    Sub("tiers", "tiers show|set <tier> <candidate>…|reset [<tier>] [--repo <path>]",
        "the tier map: which agents and models run each tier (same as controls tiers)",
        platform_py("controls.py", "tiers")),
    Sub("schedule", "schedule add|list|cancel|due [--project <path>]",
        "pause, stop, resume or start the runner at a time or after a step", h_schedule),
    Sub("scheduler", "scheduler start|stop|status|boot on|off",
        "the machine scheduler: starts stopped runners for scheduled resume and start rules",
        engine_tool("scheduler.py")),
    Sub("notify", "notify setup|test|status [<channel>]", "notification channels", h_notify),
    Sub("sandbox", "sandbox build|check [--repo <path>]", "the worker sandbox: container image and checks", h_sandbox),
    Sub("update", "update [--from <folder|tarball>]", "reinstall the kit from its source or a release", h_update),
    Sub("uninstall", "uninstall [--yes]", "remove the kit from this machine (asks first)", h_uninstall),
    Sub("version", "version [--repo <path>]", "the kit version and this platform's Loopster version", h_version),
]


def help_text(shell):
    cmd = "loopster.ps1" if shell == "pwsh" else "loopster"
    w = max(len(s.usage) for s in SUBCOMMANDS)
    lines = [f"usage: {cmd} <subcommand> [args…]", "",
             "Platform subcommands work on the git repository you are in, or the one given with --repo <path>.", "",
             "Subcommands:"]
    lines += [f"  {s.usage.ljust(w)}  {s.summary}" for s in SUBCOMMANDS]
    lines += ["", f"{cmd} <subcommand> --help shows the options of the script it runs."]
    return "\n".join(lines)


def run(argv, cwd):
    if cwd and not Path(cwd).is_dir():
        cwd = None
    try:
        proc = subprocess.Popen(argv, cwd=cwd)
    except OSError:
        return die(f"cannot run {argv[0]} (not found)", 127)
    while True:
        try:
            return proc.wait()
        except KeyboardInterrupt:      # Ctrl+C reaches the child too; let it finish its own cleanup
            continue


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    kit, shell, via = None, "bash", None
    while len(argv) > 1 and argv[0] in ("--kit", "--shell", "--alias"):
        if argv[0] == "--kit":
            kit = argv[1]
        elif argv[0] == "--shell":
            shell = argv[1]
        else:                       # an old-name launcher ran us: the rename notice, once per day
            via = argv[1]
        argv = argv[2:]
    if via:
        import aliases
        aliases.notice(via, aliases.COMMANDS.get(via, "loopster"))
    ctx = Ctx(kit or Path(__file__).resolve().parent.parent, shell)
    sub = argv[0] if argv else ""
    if sub in ("", "-h", "--help", "help"):
        print(help_text(shell))
        return 0
    if sub == "--version":
        sub = "version"
    table = {s.name: s for s in SUBCOMMANDS}
    if sub not in table:
        return die(f"unknown subcommand '{sub}' (see loopster --help)")
    try:
        res = table[sub].handler(ctx, argv[1:])
    except ValueError as e:
        return die(str(e))
    if isinstance(res, int):
        return res
    return run(*res)


if __name__ == "__main__":
    sys.exit(main())
