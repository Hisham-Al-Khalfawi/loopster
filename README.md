# Loopster

Loopster — autonomous loops for Claude Code: big work in small fresh-session steps. Multi-step work becomes a program of small steps, each run by a fresh `claude -p` session on the model and effort that step needs. One loop per project repository, never shared.

The runner does not stop for decisions: it waits out usage limits and environment faults, resumes interrupted steps, and defers stuck steps to an owner queue. It ends only when no work is left or on `loop/start.sh --stop`.

## Install on a machine

```bash
git clone <your private remote>/loopster.git && cd loopster && ./setup.sh
# or, from the bundle file:
tar xzf loopster-<version>.tar.gz && cd loopster-<version> && ./setup.sh
```

`setup.sh` writes Loopster's install directory `~/.claude/loop-kit/`, Loopster's skills `loop-program` and `loop-status`, and the loop-kit block of `~/.claude/CLAUDE.md` (the rest of that file is kept, a backup is made). Then it runs the self-test. `CLAUDE_CONFIG_DIR` is honoured. Update later with `git pull && ./setup.sh`.

Needs `bash`, `git`, the `claude` CLI; `python3` for metrics and the status table. `tmux`, `flock` and `timeout` are optional.

## Use in a project

Nothing to do by hand: ask Claude Code for work that takes more than about 15 minutes, and the `loop-program` skill installs `loop/` into that repository, writes the steps (each tagged with a model · effort) and starts the runner. To upgrade a project's loop after updating the kit: `~/.claude/loop-kit/install.sh <repo>` while its runner is idle (`./setup.sh --repo <repo>` does the same).

- Restart at boot and by a watchdog (opt-in per project): `loop/autostart.sh enable`. Details: `kit/README.md`.
- Status table on demand: `/loop-status`, or `loop/start.sh --table`.
- Live dashboard in your own terminal: `python3 loop/dashboard.py` (still screen, redraws every second; `p` lists every pending step of the running program with model, effort, expected time and tokens; `q` quits).
- Web dashboard of every loop on this machine: say `loop web` (or `python3 ~/.claude/loop-kit/web/loop_web.py --start`; `--token`, `--status`, `--stop`). Serves `127.0.0.1:8765` only; from another machine `ssh -L 8765:127.0.0.1:8765 <user>@<host>`. See "Controls".
- Charts on the web dashboard (kit 3.8): a live progress line graph (projects, phases, topics, steps), overview charts, a chart in each details panel, Timeline and Activity sections. "Show numbers" swaps a chart for its table (remembered per chart); "Export SVG" and "Export CSV" save it from the browser, nothing sent anywhere.
- Table after every step, in this session only: `/loop-status watch` ("watch the loop"); `/loop-status stop`.
- Model ladder per project: `loop/models.conf`.
- Step tags: `{rung:<model>-<effort> est:<n>m tok:<n>M}`, sized from `loop/status.py --calibration`; the extra word `pin` excludes a step from the rung trial.
- Worker launch, per project in `loop/models.conf`: turn budget (on, 50 turns), lean worker (opt-in), rung trial (opt-in). Details: `kit/README.md`.

## Controls

Steer a running loop from the web dashboard or the command line. Nothing changes until you set something. Changes apply from the next step, without a restart.

- **Web.** `loop web` prints `http://127.0.0.1:8765/#token=<t>`. Viewing needs no token; every change does. The token lets its holder append steps and queue programs that workers run, so treat it as the right to run code on this machine. Each server start makes a new one; `loop web token` prints it again; the page can rotate it. `loop web --read-only` has no write route.
- **Command line.** `python3 loop/controls.py show` (or `loop/start.sh --controls`) lists every setting, its value and source.
  - Settings: `controls.py set|unset|get <KEY>`, `reset`, `undo`, `preset list|apply|save|delete`, `override set|clear` (rung of a step or phase), `log`.
  - Runner: `controls.py pause|release|stop-after-program|kill|upgrade|resume`; `loop/start.sh --stop`.
  - Tasks and queue: `controls.py request note|append-step|defer|undefer|queue-*|save-defaults`; applied between attempts and committed by the runner, or at once when none is active.
  - Machine-wide: `controls.py policy show|set` (workers at once, platform priority, plan guard).
- **What can be set:** time limits and run windows, model ladder floor, ceiling and allowed rungs, retries, turn, token and cost budgets, plan-usage guard, worker setup. Settings live in `loop/.state/controls.json` (not committed) over `loop/models.conf`.
- **Version gate.** A project whose loop is older than kit 3.7 has only stop, resume and autostart; upgrade its kit for the rest.

Details: `docs/web/CONTROLS.md`.

## Name

The product is Loopster (repository `loopster`, bundles `loopster-<version>`). Earlier versions were called `claude-loop-kit`; some parts keep the old name so existing installs and standing rules keep working: the install directory `~/.claude/loop-kit/`, the skills `loop-program` and `loop-status`, the `loop-kit` markers in `CLAUDE.md` and in crontab / Task Scheduler entries. The command-line tool (from 4.1) is `loopster`, with `loop-kit` kept as an alias. An unrelated commercial sales tool and a few small repositories also use the name "Loopster"; search results may mix them.

## Layout

| Path | What |
|---|---|
| `kit/` | Files installed to `~/.claude/loop-kit/` (runner, helpers, prompt, templates, self-test); `kit/README.md` explains each |
| `skills/loop-program/`, `skills/loop-status/` | Claude Code skills |
| `claude-md/loop-kit-block.md` | Standing rules merged into `~/.claude/CLAUDE.md` |
| `setup.sh` | Machine installer / updater |
| `make_bundle.sh` | Builds `dist/loopster-<version>.tar.gz` and `.zip` + `.sha256` from HEAD |
| `VERSION`, `CHANGELOG.md` | Release number and notes |

## Release

Edit, run `kit/selftest.sh`, bump `VERSION`, add a `CHANGELOG.md` entry, commit, `./make_bundle.sh`, push.
