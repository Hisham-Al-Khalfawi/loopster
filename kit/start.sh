#!/usr/bin/env bash
# Start loopster/runner.sh detached (tmux session if tmux exists, else loopster/detach.sh).
# Safe to call any time: does nothing when a runner is already active (it picks up queued
# programs by itself).
#
#   loopster/start.sh            clear the stop flag, then start if not running
#   loopster/start.sh --status   print whether a runner is active, the active program/step and progress, the
#                            stop flag, autostart, deferred steps, the current wait, the owner-queue line
#                            count and an interrupted step
#   loopster/start.sh --table    the full status table (loopster/status.py: build, done, current and remaining; time,
#                            tokens, pace, per model · effort). Options go to status.py: --all-steps,
#                            --program SLUG, --build PREFIX, --json
#   loopster/start.sh --steps    the short view (loopster/status.py --steps): steps finished, the running step, the
#                            remaining steps (first 10; --all-steps lists every one)
#   loopster/start.sh --controls every control with its effective value and source (loopster/controls.py show;
#                            --json for the machine form)
#   loopster/start.sh --undo ID [--force] [--reason TEXT]
#                            undo a done step (loopster/controls.py request undo-step): revert its commits as one
#                            commit and queue it again; loopster/controls.py undo-plan --step ID shows the dry run
#   loopster/start.sh --stop     set the stop flag: the runner finishes the current step, then exits (code 7);
#                            the flag stays set (the watchdog and new_program.sh start nothing) until a
#                            plain loopster/start.sh clears it
#   loopster/start.sh --help     this text (any other option is refused with exit 64)
# LOOPSTER_FROM_WATCHDOG=1 loopster/start.sh: never clears the flag; starts nothing while it is set, nor while a kit
# upgrade is in progress (loopster/.state/upgrade-pending younger than 15 min; loopster/upgrade_helper.sh restarts).
set -uo pipefail

LOOPSTER_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=loopster/lib.sh
. "$LOOPSTER_DIR/lib.sh"
# One tmux session per platform, unique per repository path (two repos with the same folder name
# never share or kill each other's session). Always address it with an exact "=name" target.
SESSION="$(runner_session "$REPO_ROOT")"

# The turn budget as the runner reads it (load_worker_conf): environment, then loopster/models.conf.
turn_budget_line() (
  LOOPSTER_TURN_BUDGET=${LOOPSTER_TURN_BUDGET:-50}; LOOPSTER_MAX_CONTINUES=${LOOPSTER_MAX_CONTINUES:-4}
  # shellcheck source=/dev/null
  [ -f "$LOOPSTER_DIR/models.conf" ] && eval "$(loopster_conf_text "$LOOPSTER_DIR/models.conf")" >/dev/null 2>&1
  case "$LOOPSTER_TURN_BUDGET" in ''|*[!0-9]*) LOOPSTER_TURN_BUDGET=50 ;; esac
  case "$LOOPSTER_MAX_CONTINUES" in ''|*[!0-9]*) LOOPSTER_MAX_CONTINUES=4 ;; esac
  if [ "$LOOPSTER_TURN_BUDGET" -eq 0 ]; then echo "turn budget: off"
  else echo "turn budget: $LOOPSTER_TURN_BUDGET turns (max $LOOPSTER_MAX_CONTINUES continues)"; fi
)

# lean_worker_lines: the lean worker keys as the runner reads them (environment < loopster/models.conf < the
# controls overlay, through `controls.py env` as the runner's load_controls; 4.2 S015: the overlay was ignored).
lean_worker_lines() (
  LOOPSTER_WORKER_LEAN=${LOOPSTER_WORKER_LEAN:-0}; LOOPSTER_WORKER_MCP=${LOOPSTER_WORKER_MCP:-}; LOOPSTER_WORKER_CLAUDEAI=${LOOPSTER_WORKER_CLAUDEAI:-1}
  LOOPSTER_WORKER_MEMORY=${LOOPSTER_WORKER_MEMORY:-1}; LOOPSTER_WORKER_HOOKS=${LOOPSTER_WORKER_HOOKS:-1}; LOOPSTER_WORKER_PLUGINS_DROP=${LOOPSTER_WORKER_PLUGINS_DROP:-}
  LOOPSTER_TURN_BUDGET=${LOOPSTER_TURN_BUDGET:-50}
  # shellcheck source=/dev/null
  [ -f "$LOOPSTER_DIR/models.conf" ] && eval "$(loopster_conf_text "$LOOPSTER_DIR/models.conf")" >/dev/null 2>&1
  if [ -f "$LOOPSTER_DIR/controls.py" ] && command -v python3 >/dev/null 2>&1; then
    while IFS= read -r kv; do
      case "${kv%%=*}" in
        LOOPSTER_WORKER_LEAN|LOOPSTER_WORKER_MCP|LOOPSTER_WORKER_CLAUDEAI|LOOPSTER_WORKER_MEMORY|LOOPSTER_WORKER_HOOKS|LOOPSTER_WORKER_PLUGINS_DROP|LOOPSTER_TURN_BUDGET)
          printf -v "${kv%%=*}" '%s' "${kv#*=}" ;;
      esac
    done < <(python3 -B "$LOOPSTER_DIR/controls.py" --loop-dir "$LOOPSTER_DIR" env 2>/dev/null)
  fi
  case "$LOOPSTER_TURN_BUDGET" in ''|*[!0-9]*) LOOPSTER_TURN_BUDGET=50 ;; esac
  if [ "$LOOPSTER_WORKER_LEAN" != 1 ]; then echo "lean worker: off"; return 0; fi
  if ! command -v python3 >/dev/null 2>&1; then echo "lean worker: off (needs python3)"; return 0; fi
  onoff() { if [ "$1" = 0 ]; then echo off; else echo on; fi; }
  echo "lean worker: on (mcp: ${LOOPSTER_WORKER_MCP:-none}; claude.ai: $(onoff "$LOOPSTER_WORKER_CLAUDEAI"); memory: $(onoff "$LOOPSTER_WORKER_MEMORY"); hooks: $(onoff "$LOOPSTER_WORKER_HOOKS"); plugins dropped: ${LOOPSTER_WORKER_PLUGINS_DROP:-none})"
  if [ "$LOOPSTER_WORKER_HOOKS" = 0 ] && [ "$LOOPSTER_TURN_BUDGET" -gt 0 ]; then
    echo "plugin hooks: kept (the turn budget needs hooks); drop the plugin with LOOPSTER_WORKER_PLUGINS_DROP to remove its hook"
  fi
)

# rung_trial_line: the rung trial as the runner reads it (environment < loopster/models.conf) and the arms decided
# so far (loopster/.state/trial: "<program> <step> <arm> <tag rung>").
rung_trial_line() (
  LOOPSTER_RUNG_TRIAL=${LOOPSTER_RUNG_TRIAL:-off}; LOOPSTER_RUNG_TRIAL_FLOOR=${LOOPSTER_RUNG_TRIAL_FLOOR:-sonnet-medium}
  # shellcheck source=/dev/null
  [ -f "$LOOPSTER_DIR/models.conf" ] && eval "$(loopster_conf_text "$LOOPSTER_DIR/models.conf")" >/dev/null 2>&1
  case "$LOOPSTER_RUNG_TRIAL" in alternate|all) ;; *) echo "rung trial: off"; return 0 ;; esac
  arms() { awk -v a="$1" '$3==a {n++} END{print n+0}' "$STATE_DIR/trial" 2>/dev/null || echo 0; }
  echo "rung trial: $LOOPSTER_RUNG_TRIAL (floor ${LOOPSTER_RUNG_TRIAL_FLOOR:-sonnet-medium}; $(arms shifted) shifted, $(arms control) control so far)"
)

status() {
  if loop_runner_active; then echo "runner: active"; else echo "runner: not running"; fi
  # 4.11 health (HEALTH.md § 3): one line for a runner that stopped unexpectedly, one for a very busy machine
  command -v python3 >/dev/null 2>&1 && [ -f "$LOOPSTER_DIR/engine/health.py" ] && python3 -B "$LOOPSTER_DIR/engine/health.py" status --loop "$LOOPSTER_DIR" 2>/dev/null
  status_facts
  # kit 3.7 owner controls (hold, stop after program, overlay, overrides, pending requests, last change)
  command -v python3 >/dev/null 2>&1 && [ -f "$LOOPSTER_DIR/status.py" ] && python3 -B "$LOOPSTER_DIR/status.py" --loop "$LOOPSTER_DIR" --facts 2>/dev/null
  turn_budget_line
  lean_worker_lines
  rung_trial_line
  if [ -f "$TASKS_FILE" ]; then
    echo "program: $(program_slug "$TASKS_FILE") — $(unchecked_in "$TASKS_FILE") unchecked step(s); next: $(grep -m1 '^- \[ \]' "$TASKS_FILE" | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')"
    echo "progress: $(progress_of "$TASKS_FILE")"
    if [ -f "$STATE_DIR/current" ] && loop_runner_active; then
      echo "current: $(sed -n 's/^step=//p' "$STATE_DIR/current") on $(sed -n 's/^rung=//p' "$STATE_DIR/current"), attempt $(sed -n 's/^attempt=//p' "$STATE_DIR/current"), started $(( ($(date +%s) - $(sed -n 's/^started=//p' "$STATE_DIR/current")) / 60 )) min ago"
    fi
  else
    echo "program: none active"
  fi
  echo "queued: $(ls "$QUEUE_DIR"/*.md 2>/dev/null | wc -l)"
  command -v tmux >/dev/null 2>&1 && tmux has-session -t "=$SESSION" 2>/dev/null && echo "watch: tmux attach -t $SESSION"
  echo "log: $LOG_FILE"
  command -v python3 >/dev/null 2>&1 && [ -f "$LOOPSTER_DIR/status.py" ] && echo "table: python3 loopster/status.py   (time, tokens, pace, per model · effort)"
  return 0
}

case "${1:-}" in
  -h|--help) sed -n '2,25p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
  # An unknown option must never fall through to a start (a start kills and recreates the runner's session).
  ''|--status|--table|--steps|--controls|--undo|--stop) ;;
  *) echo "loopster/start.sh: unknown option '$1' (see loopster/start.sh --help)" >&2; exit 64 ;;
esac
if [ "${1:-}" = "--status" ]; then status; exit 0; fi
if [ "${1:-}" = "--table" ]; then exec python3 "$LOOPSTER_DIR/status.py" "${@:2}"; fi
if [ "${1:-}" = "--steps" ]; then exec python3 "$LOOPSTER_DIR/status.py" --steps "${@:2}"; fi
if [ "${1:-}" = "--controls" ]; then exec python3 -B "$LOOPSTER_DIR/controls.py" --loop-dir "$LOOPSTER_DIR" show "${@:2}"; fi
if [ "${1:-}" = "--undo" ]; then
  [ -n "${2:-}" ] || { echo "usage: loopster/start.sh --undo <step id> [--force] [--reason TEXT]" >&2; exit 2; }
  exec python3 -B "$LOOPSTER_DIR/controls.py" --loop-dir "$LOOPSTER_DIR" request undo-step --step "$2" "${@:3}"
fi
if [ "${1:-}" = "--stop" ]; then
  : >"$STOP_FILE" || { echo "could not create the stop flag $STOP_FILE" >&2; exit 1; }
  if loop_runner_active; then
    echo "stop requested: the runner stops after the current step; it stays stopped until loopster/start.sh"
  else
    echo "stop flag set: no runner active; the watchdog will not start one until loopster/start.sh"
    if [ -f "$ALIVE_FILE" ]; then   # HEALTH.md § 1: the owner has just asked for "stopped"
      echo "the unexpected stop at $(alive_seen "$ALIVE_FILE") is cleared: the runner stays stopped, as you asked"
      rm -f "$ALIVE_FILE"
    fi
  fi
  exit 0
fi

# Start lock (loopster/.state/start.lock): two starts at once (watchdog, a hand-run start.sh, install.sh)
# must not both see no runner, nor kill each other's new tmux session. The flag is re-checked under it.
start_lock 30 || { echo "another loopster/start.sh or install.sh holds $START_LOCK — try again" >&2; exit 1; }
trap start_unlock EXIT
if [ "${LOOPSTER_FROM_WATCHDOG:-0}" = "1" ]; then
  if [ -e "$STOP_FILE" ]; then echo "stop flag set: not starting (loopster/start.sh clears it)"; exit 0; fi
  # Kit 3.7 (CONTROLS § 4): the upgrade helper restarts the runner itself once the new kit is installed.
  if upgrade_pending_fresh; then echo "kit upgrade in progress (loopster/.state/upgrade-pending): not starting"; exit 0; fi
else
  upgrade_pending_fresh >/dev/null || true   # removes a stale one (the helper died); a fresh one stays
  rm -f "$STOP_FILE"
fi
if loop_runner_active; then
  echo "Loopster already running — queued programs will be picked up automatically."
  status
  exit 0
fi

if command -v tmux >/dev/null 2>&1; then
  tmux kill-session -t "=$SESSION" 2>/dev/null || true
  # 7>&- 8>&-: the runner must not inherit the start lock or the watchdog lock.
  tmux new-session -d -s "$SESSION" -c "$REPO_ROOT" "'$LOOPSTER_DIR/runner.sh'; echo; echo 'Loopster exited — press Enter to close'; read -r _" 7>&- 8>&-
else
  (cd "$REPO_ROOT" && "$LOOPSTER_DIR/detach.sh" runner "$LOOPSTER_DIR/runner.sh" >/dev/null 7>&- 8>&-)
fi

for _ in 1 2 3 4 5 6 7 8 9 10; do loop_runner_active && break; sleep 1; done
if loop_runner_active; then echo "Loopster started."; else echo "Loopster did not start — see $LOG_FILE" >&2; exit 1; fi
status
