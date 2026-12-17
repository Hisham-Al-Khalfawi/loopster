#!/usr/bin/env bash
# Autonomous loop: one fresh `claude -p` worker session per step of loopster/TASKS.md.
#
# Each iteration runs loopster/PROMPT.md in a fresh session for exactly one step (steps are sized for about
# 15 minutes). As soon as a worker exits, the next session starts (PAUSE_SECONDS later). A worker that
# passes SOFT_LIMIT (15m) is NOT killed: the runner logs it and waits for the step to finish. Only a
# hung session is killed, at the safety cap ITERATION_TIMEOUT (60m). Every finished step logs a
# "step done:" line with the program's progress (done/total, percent) for watchers.
# Graceful stop: loopster/start.sh --stop (or SIGTERM/SIGINT to this runner) stops after the current step
# (exit 7). The stop flag (<git dir>/loop-stop) is never deleted here: it stays set until a plain
# loopster/start.sh clears it, so nothing restarts the loop meanwhile. A signal stop sets no flag.
# When the active program has no unchecked step left (or a worker prints ALL_TASKS_COMPLETE),
# it is archived to loopster/archive/ and the next program waiting in loopster/queue/ starts
# automatically. The loop stops when nothing is left, on the stop flag or a signal, or after
# MAX_ITERATIONS when that is set above 0 (default 0 = no cap). An account usage limit ("You've hit
# your … limit · resets 7:40pm (UTC)") is not a stall: the runner waits until the reset
# (LIMIT_FALLBACK_WAIT when it cannot read the time), then retries the same step, with no cap on the
# number of waits unless LIMIT_MAX_WAITS is set above 0 (then exit 6 after that many in a row).
#
# Kit upgrade at a boundary (kit 3.7, CONTROLS § 4): loopster/.state/owner_upgrade (at=step|program) makes the
# runner hand over between attempts (at=program: once the active program has no unchecked step left): it
# writes loopster/.state/upgrade-pending, starts a detached copy of loopster/upgrade_helper.sh (it waits for the lock,
# runs <kit home>/install.sh <repo> when that kit is newer, then restarts the runner) and exits 9.
#
# Resume (kit 3.0): loopster/.state/current records the running attempt (worker pid, boot id) and stays
# when the runner dies; loopster/.state/current.dirty and baseline.dirty record what was dirty before the
# attempt and before the step (loop-owned files excluded: TASKS, PROGRESS, archive, owner queue). A leftover `current` at start means the attempt was interrupted
# (reboot, kill, crash, or a signal that also ended the worker): an orphan worker is killed, stale git
# locks are removed, and the step runs again with loopster/.state/resume-note naming the interrupted
# attempt's own files. The first interruption of a step is not counted; later ones count as failed
# attempts (escalate), so a step that always crashes the machine cannot loop forever. The runner's own
# commits (archive, install, diagnose, defer) are bracketed by loopster/.state/runner-commit; a marker left
# at start is completed (exactly its paths, "chore(loopster): complete interrupted runner commit (<msg>)").
# Loop files are never committed without a marker.
#
# Stuck steps (kit 3.0): a step is stuck when an attempt planned on the ladder's top rung ends unticked,
# after STALL_LIMIT counted attempts in a row without progress (no tick, no commit; or STALL_LIMIT counted
# attempts when escalation is off), when the worker prints LOOPSTER_STUCK (its attempt cap), or after more
# than 8 WAITING outcomes. The runner then inserts a diagnose-and-fix step <id>dx on the top rung directly
# before it (commit "chore(loopster): diagnose <id>"); once <id>dx is ticked, <id> gets one more attempt on
# the top rung. A stuck <id>dx, or <id> failing again after it, is deferred: <id>, an unfinished <id>dx
# and every open step that depends on <id> (kit 4.2: the dependency graph of loopster/engine/deps.py, which
# also honours the old "  - Dependents:" lines) become `- [~]` (with a "  - Deferred <date>: <reason>"
# line), one line goes to the owner queue (LOOPSTER_OWNER_QUEUE, default loopster/OWNER_QUEUE.md), commit
# "chore(loopster): defer <id>", and the runner carries on. A program whose remaining steps are all deferred
# is archived like a finished one. Nothing exits on a stall any more.
#
# Model ladder (kit 2.0): each step runs on a rung (model-effort) — the step's `{rung:…}` tag, else
# LOOPSTER_DEFAULT_RUNG from loopster/models.conf. An attempt that ends without the step ticked (no progress,
# handoff, safety-cap kill) makes the next attempt run one rung higher (LOOPSTER_ESCALATE=1). When a Fable
# rung hits a usage limit, the same session is resumed at once on LOOPSTER_FABLE_FALLBACK (opus-xhigh) and
# Fable is skipped until its reset; any other usage limit is waited out as before. With python3 the
# worker runs with --output-format stream-json --verbose (metrics.py extract reduces it to the
# result text; `out=` in loopster/.state/current names the raw file, so `metrics.py live` reads the
# running attempt's tokens) and every attempt is recorded in loopster/metrics.jsonl (time, tokens,
# cost-equivalent, rung, outcome; tokens_source=live for an attempt that ended without a result) for
# loopster/status.py.
#
# Only one runner per repository (flock on loopster/.lock, or a pid lock dir where flock is missing). While it runs, `git push` is disabled
# for every remote (pushurl = no_push); the original setting is restored on exit (and on the
# next start if the runner was killed).
#
# Usage: loopster/runner.sh   — normally started detached by loopster/start.sh
# Tunables (env): SOFT_LIMIT (15m), ITERATION_TIMEOUT (60m safety cap), MAX_ITERATIONS (0 = no cap; >0: exit 3 after that many), STALL_LIMIT (3: no-progress attempts before a step is stuck), PAUSE_SECONDS (2),
#                 LIMIT_FALLBACK_WAIT (30m), LIMIT_MAX_WAITS (0 = no cap; >0: exit 6 after that many waits in a row), FABLE_FALLBACK_WAIT (5h; Fable skip
#                 when its reset time cannot be read), ENV_BACKOFF_MAX (30m: longest single environment-fault wait),
#                 LOOPSTER_MIN_FREE_MB (2048: less free disk on the repo's filesystem is an environment fault),
#                 SIGNIN_CHECK (1; 0 = no daily Claude Code sign-in expiry check, the self-test's stand-in claude);
#                 model ladder settings in loopster/models.conf (see models.conf.template)
#
# WARNING: workers run with --dangerously-skip-permissions: every tool call (shell, file
# writes, docker, git) runs without asking.

set -uo pipefail

LOOPSTER_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# A runner started from inside a worker session (the self-tests start runners) must not hand that worker's own
# per-step variables to its workers (4.12 S015a). Dropped under both names before lib.sh maps old LOOP_* names and
# before any setting is read; settings an owner sets for a runner (LOOPSTER_TURN_BUDGET, LOOPSTER_GUARD_REPEATS …) stay.
for _v in BRIEF_FILE BRIEF_TOPIC GUARD_STATE TURN_STATE STEP_ID TESTS_LEVEL FROM_WATCHDOG PARALLEL_WORKER WORKTREE HEAVY_JOB; do
  unset "LOOPSTER_$_v" "LOOP_$_v"
done; unset _v
# PATH and HOME written by loopster/autostart.sh: a runner started by the watchdog in a tmux server that
# cron started inherits the server's minimal environment, not the watchdog's.
# shellcheck source=/dev/null
[ -f "$LOOPSTER_DIR/.state/env" ] && . "$LOOPSTER_DIR/.state/env"
LOOPSTER_ALIAS_LOG="$LOOPSTER_DIR/loopster.log"   # old-name notices (RENAME.md § 5) go to the runner's log
# shellcheck source=loopster/lib.sh
. "$LOOPSTER_DIR/lib.sh"
ALIVE_LOG_MTIME="$(file_mtime "$LOG_FILE")"   # before this run writes the log: "last seen" of a left marker
PROMPT_FILE="$LOOPSTER_DIR/PROMPT.md"
PUSHGUARD_FILE="$LOOPSTER_DIR/.pushguard"

# Controls (kit 3.7, CONTROLS § 1.1): the catalogue keys set in the runner's start environment, written to
# loopster/.state/env-defaults once the loop lock is held, so `controls.py env` layers env < models.conf < overlay.
# An empty value counts as unset (as the `:-` defaults below), except for the trial pin pattern.
START_ENV_LINES=""
while IFS= read -r k; do
  case "$k" in SOFT_LIMIT|ITERATION_TIMEOUT|PAUSE_SECONDS|MAX_ITERATIONS|STALL_LIMIT|LIMIT_*|FABLE_FALLBACK_WAIT|ENV_BACKOFF_MAX|LOOPSTER_*) ;; *) continue ;; esac
  [ -n "${!k}" ] || [ "$k" = LOOPSTER_RUNG_TRIAL_PIN_RE ] || continue
  START_ENV_LINES+="$k=${!k//$'\n'/ }"$'\n'
done < <(compgen -e)

SOFT_LIMIT="${SOFT_LIMIT:-15m}"
ITERATION_TIMEOUT="${ITERATION_TIMEOUT:-60m}"
# kit 4.12.1 (FULL-TEST-CAP.md): the safety cap of an attempt whose tests level is full; empty = ITERATION_TIMEOUT
LOOPSTER_FULL_TEST_TIMEOUT="${LOOPSTER_FULL_TEST_TIMEOUT:-}"
MAX_ITERATIONS="${MAX_ITERATIONS:-0}"
STALL_LIMIT="${STALL_LIMIT:-3}"
LIMIT_FALLBACK_WAIT="${LIMIT_FALLBACK_WAIT:-30m}"
LIMIT_MAX_WAITS="${LIMIT_MAX_WAITS:-0}"
FABLE_FALLBACK_WAIT="${FABLE_FALLBACK_WAIT:-5h}"
PAUSE_SECONDS="${PAUSE_SECONDS:-2}"
ENV_BACKOFF_MAX="${ENV_BACKOFF_MAX:-30m}"
LOOPSTER_MIN_FREE_MB="${LOOPSTER_MIN_FREE_MB:-2048}"
# Run windows (kit 3.7, CONTROLS § 2.2): empty = always.
LOOPSTER_RUN_WINDOWS="${LOOPSTER_RUN_WINDOWS:-}"
LOOPSTER_RUN_TZ="${LOOPSTER_RUN_TZ:-}"
LOOPSTER_DIAGNOSE="${LOOPSTER_DIAGNOSE:-1}"
# Budget guards (kit 3.7, CONTROLS § 2.2 checks 4-6): 0 = off.
LOOPSTER_PROGRAM_TOKEN_BUDGET="${LOOPSTER_PROGRAM_TOKEN_BUDGET:-0}"
LOOPSTER_PROGRAM_COST_BUDGET="${LOOPSTER_PROGRAM_COST_BUDGET:-0}"
LOOPSTER_DAY_TOKEN_CAP="${LOOPSTER_DAY_TOKEN_CAP:-0}"
LOOPSTER_DAY_COST_CAP="${LOOPSTER_DAY_COST_CAP:-0}"
LOOPSTER_GUARD_WEEKLY="${LOOPSTER_GUARD_WEEKLY:-0}"
LOOPSTER_GUARD_5H="${LOOPSTER_GUARD_5H:-0}"
LOOPSTER_GUARD_MAX_AGE="${LOOPSTER_GUARD_MAX_AGE:-30m}"
# Attempt watchdog (kit 3.7, CONTROLS § 2.5): 0 = off. LOOPSTER_TOKEN_CAP_EVERY (seconds between two live token
# counts, default 30) is a test knob, not a control.
LOOPSTER_RELATIVE_CAP="${LOOPSTER_RELATIVE_CAP:-0}"
LOOPSTER_RELATIVE_CAP_FLOOR="${LOOPSTER_RELATIVE_CAP_FLOOR:-20m}"
LOOPSTER_STEP_TOKEN_CAP="${LOOPSTER_STEP_TOKEN_CAP:-0}"
TOKEN_CAP_EVERY="${LOOPSTER_TOKEN_CAP_EVERY:-30}"
# Parallel steps (kit 4.1, FEATURES § 5.8): 1 = the 3.x serial order (`par` and `after:` ignored); a number up to 64
# = the most steps at once; auto (kit 4.13, the default) = as many as fit on this computer (engine/capacity.py).
LOOPSTER_PARALLEL="${LOOPSTER_PARALLEL:-auto}"
LOOPSTER_WORKTREE_KEEP="${LOOPSTER_WORKTREE_KEEP:-0}"
# Other agents (kit 4.1, FEATURES §§ 6.5, 6.8): empty LOOPSTER_LIMIT_FALLBACK = a Claude usage limit is waited out
# (3.x); a rung runs eligible steps on that agent during the wait.
LOOPSTER_LIMIT_FALLBACK="${LOOPSTER_LIMIT_FALLBACK:-}"
LOOPSTER_LIMIT_FALLBACK_MAX_RUNG="${LOOPSTER_LIMIT_FALLBACK_MAX_RUNG:-sonnet-high}"
LOOPSTER_AGENT_PRICES="${LOOPSTER_AGENT_PRICES:-}"
LOOPSTER_ACCOUNTS="${LOOPSTER_ACCOUNTS:-}"   # FEATURES § 20.3 (4.8): <agent>=<label> …; empty = every agent's default (today)
# Notifications (kit 4.1, FEATURES § 7): off = the runner never calls loopster/engine/notify.py.
LOOPSTER_NOTIFY="${LOOPSTER_NOTIFY:-off}"
# Blocked steps and skip-ahead (kit 4.2, FEATURES §§ 14.2–14.5): 0 = off, the 4.1 waits and step order.
LOOPSTER_BLOCK_AFTER="${LOOPSTER_BLOCK_AFTER:-5m}"
# Step work view (kit 4.5, OWNER-UX § 6f): each attempt's stream kept under loopster/.state/activity/ (engine/activity.py).
LOOPSTER_ACTIVITY_MAX_MB="${LOOPSTER_ACTIVITY_MAX_MB:-20}"
LOOPSTER_ACTIVITY_KEEP_DAYS="${LOOPSTER_ACTIVITY_KEEP_DAYS:-30}"
# OWNER-UX § 6f.2 (4.5 S009e): on = Claude Code workers stream partial messages (text word by word, Live screen)
LOOPSTER_LIVE_PARTIAL="${LOOPSTER_LIVE_PARTIAL:-off}"
# Stage gates (kit 4.7, OWNER-UX § 6): what the loop does while a stage's questions are open, and for how long.
LOOPSTER_GATE_STRATEGY="${LOOPSTER_GATE_STRATEGY:-wait-then-default}"
LOOPSTER_PITFALLS="${LOOPSTER_PITFALLS:-on}"
LOOPSTER_PITFALLS_PROPOSE="${LOOPSTER_PITFALLS_PROPOSE:-0}"
# In-session loop guard (kit 4.7, FEATURES § 18.2): a worker hook beside the turn budget (LOOPSTER_GUARD=0: none).
LOOPSTER_GUARD="${LOOPSTER_GUARD:-1}"
LOOPSTER_GUARD_REPEATS="${LOOPSTER_GUARD_REPEATS:-3}"
LOOPSTER_GUARD_NUDGES="${LOOPSTER_GUARD_NUDGES:-1}"
LOOPSTER_GUARD_STOP="${LOOPSTER_GUARD_STOP:-off}"
LOOPSTER_GATE_TIMEOUT="${LOOPSTER_GATE_TIMEOUT:-12h}"

# Model ladder defaults; loopster/models.conf (per platform) overrides them.
LOOPSTER_LADDER="haiku-low sonnet-medium sonnet-high sonnet-xhigh opus-medium opus-high opus-xhigh fable-high"
LOOPSTER_DEFAULT_RUNG="opus-medium"
LOOPSTER_FLOOR_RUNG=""
LOOPSTER_ESCALATE=1
LOOPSTER_VENDOR_POLICY="${LOOPSTER_VENDOR_POLICY:-same-vendor-first}"   # kit 4.8 (FEATURES § 21.4)
LOOPSTER_RUNG_TRIAL_VENDORS="${LOOPSTER_RUNG_TRIAL_VENDORS:-0}"            # kit 4.8 (FEATURES § 21.5)
LOOPSTER_ADOPT="${LOOPSTER_ADOPT:-on}"                                      # kit 4.10 (FEATURES § 22.4): off = no adopt.py call
LOOPSTER_FABLE_FALLBACK="opus-xhigh"
LOOPSTER_MODEL_SELECTION=1
# Worker keys (kit 3.1): the environment gives the default, loopster/models.conf overrides it, and
# load_controls re-reads them on every iteration. Capture the environment before models.conf.
WORKER_KEYS="LOOPSTER_WORKER_LEAN LOOPSTER_WORKER_MCP LOOPSTER_WORKER_CLAUDEAI LOOPSTER_WORKER_MEMORY LOOPSTER_WORKER_HOOKS LOOPSTER_WORKER_PLUGINS_DROP LOOPSTER_TURN_BUDGET LOOPSTER_MAX_CONTINUES LOOPSTER_RUNG_TRIAL LOOPSTER_RUNG_TRIAL_FLOOR LOOPSTER_RUNG_TRIAL_PIN_RE LOOPSTER_SANDBOX LOOPSTER_VERIFY LOOPSTER_BRIEF LOOPSTER_KNOWLEDGE LOOPSTER_TESTS LOOPSTER_TESTS_AT_REVIEW"
# Rung trial (kit 3.1): steps whose text (after the id and tag, before " Verify:") matches this ERE are
# never shifted. Documented in kit/models.conf.template.
TRIAL_PIN_RE_DEFAULT='(^|[^a-z])(recon|plan|design|expand|review|audit|verif|record|release|migrat|secur|secret|credential|auth|permission|crypt|diagnos)'
WORKER_ENV_DEFAULTS="LOOPSTER_WORKER_LEAN=${LOOPSTER_WORKER_LEAN:-0}
LOOPSTER_WORKER_MCP=${LOOPSTER_WORKER_MCP:-}
LOOPSTER_WORKER_CLAUDEAI=${LOOPSTER_WORKER_CLAUDEAI:-1}
LOOPSTER_WORKER_MEMORY=${LOOPSTER_WORKER_MEMORY:-1}
LOOPSTER_WORKER_HOOKS=${LOOPSTER_WORKER_HOOKS:-1}
LOOPSTER_WORKER_PLUGINS_DROP=${LOOPSTER_WORKER_PLUGINS_DROP:-}
LOOPSTER_TURN_BUDGET=${LOOPSTER_TURN_BUDGET:-50}
LOOPSTER_MAX_CONTINUES=${LOOPSTER_MAX_CONTINUES:-4}
LOOPSTER_RUNG_TRIAL=${LOOPSTER_RUNG_TRIAL:-off}
LOOPSTER_RUNG_TRIAL_FLOOR=${LOOPSTER_RUNG_TRIAL_FLOOR:-sonnet-medium}
LOOPSTER_RUNG_TRIAL_PIN_RE=${LOOPSTER_RUNG_TRIAL_PIN_RE-$TRIAL_PIN_RE_DEFAULT}
LOOPSTER_SANDBOX=${LOOPSTER_SANDBOX:-off}
LOOPSTER_VERIFY=${LOOPSTER_VERIFY:-off}
LOOPSTER_BRIEF=${LOOPSTER_BRIEF:-1}
LOOPSTER_KNOWLEDGE=${LOOPSTER_KNOWLEDGE:-1}
LOOPSTER_TESTS=${LOOPSTER_TESTS:-smart}
LOOPSTER_TESTS_AT_REVIEW=${LOOPSTER_TESTS_AT_REVIEW:-full}"
# Controls (kit 3.7): every key below is re-read before every attempt by load_controls, from
# `controls.py env` (kit default < environment < models.conf < overlay), else (no python3) from CONTROL_BASE
# (kit default < environment) and models.conf. Only these names are ever assigned from that output.
RUNNER_KEYS="SOFT_LIMIT ITERATION_TIMEOUT LOOPSTER_FULL_TEST_TIMEOUT PAUSE_SECONDS STALL_LIMIT MAX_ITERATIONS LIMIT_FALLBACK_WAIT LIMIT_MAX_WAITS FABLE_FALLBACK_WAIT ENV_BACKOFF_MAX LOOPSTER_MIN_FREE_MB LOOPSTER_LADDER LOOPSTER_DEFAULT_RUNG LOOPSTER_FLOOR_RUNG LOOPSTER_ESCALATE LOOPSTER_FABLE_FALLBACK LOOPSTER_MODEL_SELECTION LOOPSTER_RUN_WINDOWS LOOPSTER_RUN_TZ LOOPSTER_DIAGNOSE LOOPSTER_PROGRAM_TOKEN_BUDGET LOOPSTER_PROGRAM_COST_BUDGET LOOPSTER_DAY_TOKEN_CAP LOOPSTER_DAY_COST_CAP LOOPSTER_GUARD_WEEKLY LOOPSTER_GUARD_5H LOOPSTER_GUARD_MAX_AGE LOOPSTER_RELATIVE_CAP LOOPSTER_RELATIVE_CAP_FLOOR LOOPSTER_STEP_TOKEN_CAP LOOPSTER_PARALLEL LOOPSTER_WORKTREE_KEEP LOOPSTER_LIMIT_FALLBACK LOOPSTER_LIMIT_FALLBACK_MAX_RUNG LOOPSTER_AGENT_PRICES LOOPSTER_ACCOUNTS LOOPSTER_NOTIFY LOOPSTER_BLOCK_AFTER LOOPSTER_ACTIVITY_MAX_MB LOOPSTER_ACTIVITY_KEEP_DAYS LOOPSTER_LIVE_PARTIAL LOOPSTER_GATE_STRATEGY LOOPSTER_GATE_TIMEOUT LOOPSTER_PITFALLS LOOPSTER_PITFALLS_PROPOSE LOOPSTER_GUARD LOOPSTER_GUARD_REPEATS LOOPSTER_GUARD_NUDGES LOOPSTER_GUARD_STOP LOOPSTER_VENDOR_POLICY LOOPSTER_RUNG_TRIAL_VENDORS LOOPSTER_ADOPT"
CONTROL_KEYS="$RUNNER_KEYS $WORKER_KEYS"
CONTROL_BASE="$WORKER_ENV_DEFAULTS"
for k in $RUNNER_KEYS; do CONTROL_BASE+=$'\n'"$k=${!k//$'\n'/ }"; done
# shellcheck source=/dev/null
[ -f "$LOOPSTER_DIR/models.conf" ] && eval "$(loopster_conf_text "$LOOPSTER_DIR/models.conf")"

RESUME_PROMPT="The model running this Loopster step hit its usage limit part-way through. Continue the SAME step from where it stopped, following the Loopster worker contract you were given at the start of this session (loopster/PROMPT.md): finish the step, verify it, tick it, append the PROGRESS entry, commit, and print the marker on its own line."

die() { loop_log "ERROR: $*"; exit 1; }

# ---- preflight ---------------------------------------------------------------------------
CLAUDE_BIN="$(loop_config_get LOOPSTER_CLAUDE_BIN claude)"
for t in "$CLAUDE_BIN" git grep sed awk; do command -v "$t" >/dev/null 2>&1 || die "$t not found on PATH"; done
[ -f "$PROMPT_FILE" ] || die "missing $PROMPT_FILE"
cd "$REPO_ROOT" || die "cannot cd to $REPO_ROOT"
mkdir -p "$QUEUE_DIR" "$STATE_DIR"
touch "$LOG_FILE"
HAVE_PY=0
if command -v python3 >/dev/null 2>&1 && [ -f "$LOOPSTER_DIR/metrics.py" ]; then HAVE_PY=1; fi

# The signal trap comes before the lock: a TERM sent as soon as the runner shows active (it holds the lock)
# must already be a graceful stop, never the default kill (macOS CI hit that window).
stop_signal=0
trap 'stop_signal=1; loop_log "stop requested by signal: finishing the current step first"' INT TERM
loop_lock_acquire || { echo "another loopster/runner.sh is already running in $REPO_ROOT" >&2; exit 5; }

# ---- push guard --------------------------------------------------------------------------
restore_push() {
  [ -f "$PUSHGUARD_FILE" ] || return 0
  local remote url
  while IFS=$'\t' read -r remote url; do
    [ -n "$remote" ] || continue
    if [ "$url" = "__unset__" ]; then
      git config --unset "remote.$remote.pushurl" 2>/dev/null || true
    else
      git config "remote.$remote.pushurl" "$url"
    fi
  done <"$PUSHGUARD_FILE"
  rm -f "$PUSHGUARD_FILE"
}
block_push() {
  restore_push # a previous runner may have been killed before restoring
  local remote url
  : >"$PUSHGUARD_FILE"
  for remote in $(git remote); do
    url="$(git config --get "remote.$remote.pushurl" || true)"
    printf '%s\t%s\n' "$remote" "${url:-__unset__}" >>"$PUSHGUARD_FILE"
    git config "remote.$remote.pushurl" "no_push"
  done
}
block_push

# ---- runner marker (kit 4.11) ----------------------------------------------------------------------------------------
# A marker left from before (we hold the lock, so its runner is gone) means the last run stopped unexpectedly: the
# start log line and the stopped_unexpectedly event come once the log and notify are ready (alive_report), unless
# a doctor run already sent it (notified=). The new marker replaces it, which clears the alert.
ALIVE_PREV_SEEN=""; ALIVE_PREV_CAUSE=""; ALIVE_PREV_NOTIFIED=""
if [ -f "$ALIVE_FILE" ]; then
  ALIVE_PREV_SEEN="$(alive_seen "$ALIVE_FILE" "$ALIVE_LOG_MTIME")"; ALIVE_PREV_CAUSE="$(alive_cause "$ALIVE_FILE")"
  grep -q '^notified=' "$ALIVE_FILE" 2>/dev/null && ALIVE_PREV_NOTIFIED=1
fi
printf 'pid=%s\nboot=%s\nstarted=%s\nkit=%s\n' "$$" "$(boot_id)" "$(date +%s)" \
  "$(head -n 1 "$LOOPSTER_DIR/KIT_VERSION" 2>/dev/null | tr -d '[:space:]')" >"$ALIVE_FILE.tmp" \
  && mv -f "$ALIVE_FILE.tmp" "$ALIVE_FILE"
# alive_exit <rc>: first in every EXIT trap. Asked-for exits remove the marker: nothing left (0), MAX_ITERATIONS (3),
# the stop flag or an owner stop (7), the upgrade hand-over (9). Any other exit, and a signal without the stop flag
# (a shutdown sends the same TERM a person would), appends ended/exit/why and leaves it. SIGKILL runs no trap.
alive_exit() {
  local rc="$1" why=""
  [ -f "$ALIVE_FILE" ] && [ "$(sed -n 's/^pid=//p' "$ALIVE_FILE" 2>/dev/null | head -n 1)" = "$$" ] || return 0
  case "$rc" in
    0|7) if [ "$stop_signal" -eq 1 ] && [ ! -f "$STOP_FILE" ]; then why=signal
         elif [ "$rc" = 0 ] && [ "${NOTIFY_FINAL:-0}" != 1 ] && [ ! -f "$STOP_FILE" ]; then why=error; fi ;;
    3|9) ;;
    6) why=limit ;;
    129|130|143) why=signal ;;
    *) why=error ;;
  esac
  if [ -z "$why" ]; then rm -f "$ALIVE_FILE"
  else printf 'ended=%s\nexit=%s\nwhy=%s\n' "$(date +%s)" "$rc" "$why" >>"$ALIVE_FILE"; fi
  return 0
}
trap 'alive_exit $?; restore_push; loop_lock_release' EXIT   # loopster/.state/current stays: a leftover one means "interrupted"

# ---- timeout implementation ----------------------------------------------------------------
TIMEOUT_BIN=""
if command -v timeout >/dev/null 2>&1 && timeout --version >/dev/null 2>&1; then
  TIMEOUT_BIN="timeout"
elif command -v gtimeout >/dev/null 2>&1; then
  TIMEOUT_BIN="gtimeout"
fi
to_seconds() { case "$1" in *d) echo $(( ${1%d} * 86400 ));; *h) echo $(( ${1%h} * 3600 ));; *m) echo $(( ${1%m} * 60 ));; *s) echo "${1%s}";; *) echo "$1";; esac; }
TIMEOUT_SECS="$(to_seconds "$ITERATION_TIMEOUT")"
SOFT_SECS="$(to_seconds "$SOFT_LIMIT")"

head_sha() { git rev-parse HEAD 2>/dev/null || echo none; }

# usage_limit_hit <worker text>: the session ended on an account usage / rate limit.
usage_limit_hit() {
  tail -n 5 "$1" | grep -qiE "(hit|reached|exceeded) your .*limit|usage limit|rate limit"
}

# limit_reset_seconds <worker text>: seconds until the reset the message names (+60 s, at most 6 h);
# empty when no reset time can be read (needs GNU date for the parse).
limit_reset_seconds() {
  local line when tz now target s
  line="$(tail -n 5 "$1" | grep -oiE 'resets? (at )?[^·]*' | tail -n 1)"
  when="$(printf '%s' "$line" | sed -E 's/^[Rr]esets? (at )?//; s/\([^)]*\)//; s/[[:space:]]+$//')"
  tz="$(printf '%s' "$line" | sed -nE 's/.*\(([^)]*)\).*/\1/p')"
  now=$(date +%s); target=""
  [ -n "$when" ] && target="$(TZ="${tz:-UTC}" date -d "$when" +%s 2>/dev/null)"
  [ -n "$target" ] || return 0
  while [ "$target" -le "$now" ]; do target=$((target + 86400)); done
  s=$((target - now + 60)); [ "$s" -gt 21600 ] && s=21600
  echo "$s"
}
limit_wait_seconds() { local s; s="$(limit_reset_seconds "$1")"; echo "${s:-$(to_seconds "$LIMIT_FALLBACK_WAIT")}"; }

# ---- model ladder ------------------------------------------------------------------------------
rung_index() { local i=0 r; for r in $LOOPSTER_LADDER; do [ "$r" = "$1" ] && { echo "$i"; return 0; }; i=$((i + 1)); done; echo -1; }
rung_at() { local i=0 r; for r in $LOOPSTER_LADDER; do [ "$i" -eq "$1" ] && { echo "$r"; return 0; }; i=$((i + 1)); done; return 1; }
rung_valid() { [ "$(rung_index "$1")" -ge 0 ]; }
rung_up() { local i; i="$(rung_index "$1")"; rung_at $((i + 1)) || echo "$1"; }
rung_max() { if [ "$(rung_index "$1")" -ge "$(rung_index "$2")" ]; then echo "$1"; else echo "$2"; fi; }
# Other agents (kit 4.1, FEATURES § 6.4): a rung `<agent>:<model>[-<effort>]`. rung_split sets R_AGENT, R_MODEL,
# R_EFFORT; a Claude rung splits as in 3.x without python. 1 = the agent is not built in or in agents.conf.
rung_split() {
  R_AGENT=claude; R_MODEL="${1%%-*}"; R_EFFORT="${1#*-}"
  case "$1" in *:*) ;; *) return 0 ;; esac
  R_AGENT="${1%%:*}"; R_MODEL=""; R_EFFORT=""
  local line; line="$(python3 -B "$LOOPSTER_DIR/engine/agents/cli.py" rung "$1" 2>/dev/null)" || return 1
  read -r R_AGENT R_MODEL R_EFFORT <<<"$line"
}
fable_blocked() { local u; u="$(cat "$STATE_DIR/fable-blocked-until" 2>/dev/null || echo 0)"; [ "$(date +%s)" -lt "${u:-0}" ]; }

# attempts file: "<program> <step> <counted> <last rung> <noprog> <waits> <continues>": counted = attempts
# that ended without the step ticked; noprog = counted attempts in a row with no tick and no commit; waits =
# WAITING outcomes; continues = turn-budget CONTINUE handoffs (kit 3.1). A missing field reads 0 (kit 2.x
# files have four, kit 3.0 files six).
attempt_get() {
  awk -v p="$1" -v s="$2" '$1==p && $2==s {print $3, $4, ($5 == "" ? 0 : $5), ($6 == "" ? 0 : $6), ($7 == "" ? 0 : $7); f=1} END{if(!f) print "0 - 0 0 0"}' \
    "$STATE_DIR/attempts" 2>/dev/null || echo "0 - 0 0 0"
}
attempt_put() { # <program> <step> <counted> <last rung> [<noprog> <waits> <continues>]; all 0 = forget the step
  local n="${5:-0}" w="${6:-0}" c="${7:-0}"
  { grep -v -E "^$1 $2 " "$STATE_DIR/attempts" 2>/dev/null
    if [ "$3" -gt 0 ] || [ "$n" -gt 0 ] || [ "$w" -gt 0 ] || [ "$c" -gt 0 ]; then echo "$1 $2 $3 $4 $n $w $c"; fi; } >"$STATE_DIR/attempts.tmp"
  mv -f "$STATE_DIR/attempts.tmp" "$STATE_DIR/attempts"
}
# Model policy (kit 3.7, CONTROLS § 2.3): `controls.py rung` holds the rules (overrides, downgrade, allowed
# rungs, floor, ceiling, escalation size, effective top, Fable fallback); without python3 or controls.py, or
# when it fails, the 3.6 rules below apply. policy_query <args…> prints its key=value lines.
policy_query() {
  [ "$HAVE_CONTROLS" = 1 ] || return 1
  python3 -B "$LOOPSTER_DIR/controls.py" --loop-dir "$LOOPSTER_DIR" rung "$@" 2>/dev/null
}
# top_rung: the effective top (highest allowed rung at or below the ceiling; 3.6: the ladder's last rung)
top_rung() {
  local r="" out
  if out="$(policy_query --tag "$(rung_at 0)")"; then r="$(sed -n 's/^top=//p' <<<"$out")"; fi
  if [ -n "$r" ] && rung_valid "$r"; then echo "$r"; return 0; fi
  for r in $LOOPSTER_LADDER; do :; done; echo "$r"
}
# policy_up <rung>: where an escalation from <rung> goes (by LOOPSTER_ESCALATE_BY allowed rungs, never above
# the top; 3.6: one ladder rung up)
policy_up() {
  local r="" out
  if out="$(policy_query --tag "$1" --up "$1")"; then r="$(sed -n 's/^up=//p' <<<"$out")"; fi
  if [ -n "$r" ] && rung_valid "$r"; then echo "$r"; else rung_up "$1"; fi
}

# ---- rung trial (kit 3.1) --------------------------------------------------------------------
# trial_pinned: the step (STEP_LINE, next_step) is never shifted: its tag holds the word pin, it is a
# diagnose step, or its text after the id and tag and before " Verify:" matches LOOPSTER_RUNG_TRIAL_PIN_RE
# (case-insensitive; an invalid regex pins).
trial_pinned() {
  local tagtxt text
  case "$next_step" in *dx) return 0 ;; esac
  tagtxt="$(printf '%s' "$STEP_LINE" | sed -nE 's/.*(\{[^}]*rung:[^}]*\}).*/\1/p')"
  grep -Eq '[{[:space:]]pin([[:space:]}]|$)' <<<"$tagtxt" && return 0
  [ -n "$LOOPSTER_RUNG_TRIAL_PIN_RE" ] || return 1
  text="${STEP_LINE#*"**${next_step}**"}"
  [ -n "$tagtxt" ] && text="${text/"$tagtxt"/}"
  text="${text%% Verify:*}"
  grep -Eiq -- "$LOOPSTER_RUNG_TRIAL_PIN_RE" <<<"$text"; [ $? -ne 1 ]
}
# trial_arm <counted> <continues>: sets TRIAL_ARM (shifted|control|pinned|off) for the current step. The
# arm is decided once, at the step's first attempt, and kept in loopster/.state/trial ("<program> <step> <arm>
# <tag rung>"); later attempts, continues and runs after a restart read it back. The alternate counter is
# loopster/.state/trial-seq (eligible steps assigned so far, across programs). Trial off stores nothing.
# kit 4.8 (FEATURES § 21.5): with LOOPSTER_RUNG_TRIAL_VENDORS=1 a shifted step whose tier has a candidate of another
# vendor (`tiers.py next --why trial`) runs on it instead of one rung down; the line then also carries
# "<candidate> <tier>" (trial_vendor reads them back).
trial_arm() {
  local stored floor seq vr=""
  stored="$(awk -v p="$program" -v s="$next_step" '$1==p && $2==s {a=$3} END{print a}' "$STATE_DIR/trial" 2>/dev/null)"
  if [ -n "$stored" ]; then TRIAL_ARM="$stored"; return 0; fi
  TRIAL_ARM=off
  [ "$LOOPSTER_RUNG_TRIAL" != off ] && [ "$1" -eq 0 ] && [ "$2" -eq 0 ] || return 0
  floor="$LOOPSTER_RUNG_TRIAL_FLOOR"; rung_valid "$floor" || floor="$(rung_at 0)"
  if [ -n "$LOOPSTER_FLOOR_RUNG" ] && rung_valid "$LOOPSTER_FLOOR_RUNG"; then floor="$(rung_max "$floor" "$LOOPSTER_FLOOR_RUNG")"; fi
  if [ $(( $(rung_index "$BASE_RUNG") - 1 )) -lt "$(rung_index "$floor")" ]; then TRIAL_ARM=off
  elif trial_pinned; then TRIAL_ARM=pinned
  elif [ "$LOOPSTER_RUNG_TRIAL" = all ]; then TRIAL_ARM=shifted
  else
    seq="$(cat "$STATE_DIR/trial-seq" 2>/dev/null)"; case "$seq" in ''|*[!0-9]*) seq=0 ;; esac
    if [ $(( seq % 2 )) -eq 0 ]; then TRIAL_ARM=shifted; else TRIAL_ARM=control; fi
    echo $(( seq + 1 )) >"$STATE_DIR/trial-seq"
  fi
  if [ "$TRIAL_ARM" = shifted ] && [ "$LOOPSTER_RUNG_TRIAL_VENDORS" = 1 ] && vendor_on \
    && vendor_query trial --planned "$BASE_RUNG" && [ -n "$VQ_RUNG" ]; then vr="$VQ_RUNG ${VQ_TIER:--}"; fi
  echo "$program $next_step $TRIAL_ARM $BASE_RUNG${vr:+ $vr}" >>"$STATE_DIR/trial"
  if [ -n "$vr" ]; then loop_log "trial: $next_step vendor $BASE_RUNG -> ${vr%% *}"
  elif [ "$TRIAL_ARM" = shifted ]; then loop_log "trial: $next_step shifted $BASE_RUNG -> $(rung_at $(( $(rung_index "$BASE_RUNG") - 1 )))"; fi
  return 0
}
# trial_vendor_rung: "<candidate> <tier>" of the current step's vendor trial (loopster/.state/trial), or nothing
trial_vendor_rung() {
  awk -v p="$program" -v s="$next_step" '$1==p && $2==s && $3=="shifted" && NF>=5 {v=$5" "$6} END{print v}' "$STATE_DIR/trial" 2>/dev/null
}
# trial_vendor <counted> <last rung> <diagnosed 0|1>: the vendor trial's choice instead of vendor_choose (§ 21.5).
# The first attempt (and its continues) runs on the stored candidate; a failed trial attempt retries on the tier's
# first candidate (`next --why start`, no escalation); later attempts escalate as usual. 1 = not a vendor trial.
trial_vendor() {
  local vr vt
  [ "$TRIAL_ARM" = shifted ] && [ "$3" != 1 ] || return 1
  read -r vr vt <<<"$(trial_vendor_rung)"
  [ -n "$vr" ] || return 1
  VENDOR_DEFER=""; TIER=""
  if [ "$1" -eq 0 ]; then
    PLANNED_RUNG="$vr"; RUNG="$vr"; [ -n "$TIER_TAG" ] && [ "$vt" != - ] && TIER="$vt"
    return 0
  fi
  [ "$2" = "$vr" ] && vendor_query start --planned "$BASE_RUNG" && [ -n "$VQ_RUNG" ] || return 1
  [ -n "$TIER_TAG" ] && TIER="$VQ_TIER"
  loop_log "vendor switch: $next_step $vr → $VQ_RUNG (rung trial failed)"
  PLANNED_RUNG="$VQ_RUNG"; RUNG="$VQ_RUNG"
  if [ "${RUNG%%-*}" = fable ] && fable_blocked; then RUNG="$FABLE_FALLBACK_RUNG"; fi
  return 0
}

# trial_safety_check: after a `step done:` with the trial on, `metrics.py trial-check` decides whether
# the shifted arm is clearly worse (docs/lean-workers.md § Rung trial › Safety stop). If so: LOOPSTER_RUNG_TRIAL="off"
# in loopster/models.conf (every uncommented LOOPSTER_RUNG_TRIAL= line replaced, else one appended), one owner-queue
# line, both committed as "chore(loopster): stop rung trial" (runner commit), log "trial stopped: <why>". The next
# iteration's load_controls reads off, so every later step runs on its tagged rung.
trial_safety_check() {
  [ "$HAVE_PY" = 1 ] && [ "$LOOPSTER_RUNG_TRIAL" != off ] || return 0
  local out why conf="$LOOPSTER_DIR/models.conf" rel msg="chore(loopster): stop rung trial"
  out="$(python3 "$LOOPSTER_DIR/metrics.py" trial-check "$LOOPSTER_DIR" "$LOOPSTER_RUNG_TRIAL" 2>/dev/null)" || return 0
  case "$out" in "stop "*) why="${out#stop }" ;; *) return 0 ;; esac
  rel="loopster/models.conf"
  runner_commit_begin "$msg" "$rel" "$LOOPSTER_OWNER_QUEUE"
  if grep -qE '^[[:space:]]*(export[[:space:]]+)?LOOPSTER_RUNG_TRIAL=' "$conf" 2>/dev/null; then
    sed -E 's/^[[:space:]]*(export[[:space:]]+)?LOOPSTER_RUNG_TRIAL=.*/LOOPSTER_RUNG_TRIAL="off"/' "$conf" >"$conf.tmp" && mv -f "$conf.tmp" "$conf"
  else
    printf 'LOOPSTER_RUNG_TRIAL="off"\n' >>"$conf"
  fi
  LOOPSTER_RUNG_TRIAL=off
  owner_queue_add "- $(date -u +%Y-%m-%d) · rung trial stopped · $program · owner: $why; review the Quality and Trial tables, set LOOPSTER_RUNG_TRIAL in loopster/models.conf to resume · meanwhile: every step runs on its tagged rung" \
    || loop_log "could not write the owner queue $LOOPSTER_OWNER_QUEUE"
  if loop_commit "$msg" "$rel" "$LOOPSTER_OWNER_QUEUE"; then runner_commit_end
  else loop_log "could not commit the rung trial stop; it stays in the working tree (the next start commits it)"; fi
  loop_log "trial stopped: $why"
}

# choose_rung: sets STEP_LINE, BASE_RUNG (the step's tag after the policy's override, downgrade, allowed rungs,
# floor and ceiling), TRIAL_ARM, PLANNED_RUNG (after escalation, before the Fable fallback), RUNG (this
# attempt), FABLE_FALLBACK_RUNG, ATTEMPT. A diagnosed step (<id>dx ticked) runs on the (effective) top rung.
# Rules 2-10 of CONTROLS § 2.3 come from `controls.py rung`; every change it makes is logged "rung policy:".
POLICY_FAILED=0; PINNED_LOGGED=0
# policy_read <output>: P_BASE, P_PLANNED, P_RUNG, P_FALLBACK, P_LOG (whitelisted names; every rung valid)
policy_read() {
  local l
  P_BASE=""; P_PLANNED=""; P_RUNG=""; P_FALLBACK=""; P_LOG=""
  while IFS= read -r l; do
    case "$l" in
      base=*) P_BASE="${l#base=}" ;; planned=*) P_PLANNED="${l#planned=}" ;; rung=*) P_RUNG="${l#rung=}" ;;
      fallback=*) P_FALLBACK="${l#fallback=}" ;; log=*) P_LOG+="${l#log=}"$'\n' ;;
    esac
  done <<<"$1"
  rung_valid "$P_BASE" && rung_valid "$P_PLANNED" && rung_valid "$P_RUNG" && rung_valid "$P_FALLBACK"
}
policy_fail() {   # the rung choice falls back to the 3.6 rules; logged once until it works again
  [ "$POLICY_FAILED" = 1 ] || loop_log "rung policy: controls.py rung failed; using the 3.6 rung rules until it works again"
  POLICY_FAILED=1
}
choose_rung() {
  local tag cnt last conts r out dx fb l
  STEP_LINE="$(grep -m1 "^- \[ \] \*\*${next_step}\*\*" "$TASKS_FILE")"
  tag="$(printf '%s' "$STEP_LINE" | sed -nE 's/.*\{[^}]*rung:[[:space:]]*([a-z]+-[a-z]+|[a-z][a-z0-9_-]*:[A-Za-z0-9._:/@+-]+)[^}]*\}.*/\1/p')"
  # kit 4.8 (FEATURES § 21.1): a tier tag starts the 4.7 rules on its Claude start; vendor_choose picks the candidate
  TIER_TAG=""
  if [ -z "$tag" ]; then
    TIER_TAG="$(printf '%s' "$STEP_LINE" | sed -nE 's/.*\{[^}]*tier:[[:space:]]*(t[1-6](-[a-z]+)?)[^}]*\}.*/\1/p')"
    [ -n "$TIER_TAG" ] && tag="$(tier_claude "$TIER_TAG")"
  fi
  BASE_RUNG="${tag:-$LOOPSTER_DEFAULT_RUNG}"
  if ! rung_valid "$BASE_RUNG"; then
    loop_log "unknown rung '$BASE_RUNG' on step $next_step; using $LOOPSTER_DEFAULT_RUNG"
    BASE_RUNG="$LOOPSTER_DEFAULT_RUNG"
  fi
  read -r cnt last _ _ conts <<<"$(attempt_get "$program" "$next_step")"
  dx=0; diagnosed "$next_step" && dx=1
  fb=0; fable_blocked && fb=1
  FABLE_FALLBACK_RUNG="$LOOPSTER_FABLE_FALLBACK"
  set -- --program "$program" --step "$next_step" --tag "$BASE_RUNG" --counted "${cnt:-0}" --last "${last:--}" --diagnosed "$dx" --fable-blocked "$fb"
  if out="$(policy_query "$@")" && policy_read "$out"; then
    BASE_RUNG="$P_BASE"
    trial_arm "${cnt:-0}" "${conts:-0}"
    if [ "$TRIAL_ARM" = shifted ] && [ "${cnt:-0}" -eq 0 ] && ! { out="$(policy_query "$@" --trial shifted)" && policy_read "$out"; }; then
      policy_fail   # 3.6 shift: one ladder rung below the base
      P_PLANNED="$(rung_at $(( $(rung_index "$BASE_RUNG") - 1 )))" || P_PLANNED="$BASE_RUNG"
      P_RUNG="$P_PLANNED"; P_FALLBACK="$LOOPSTER_FABLE_FALLBACK"; P_LOG=""
    else
      while IFS= read -r l; do [ -n "$l" ] && loop_log "rung policy: $l"; done <<<"$P_LOG"
      [ "$POLICY_FAILED" = 1 ] && loop_log "rung policy: controls.py rung works again"
      POLICY_FAILED=0
    fi
    PLANNED_RUNG="$P_PLANNED"; RUNG="$P_RUNG"; FABLE_FALLBACK_RUNG="$P_FALLBACK"; ATTEMPT=$(( ${cnt:-0} + 1 ))
    trial_vendor "${cnt:-0}" "${last:--}" "$dx" || vendor_choose "${cnt:-0}" "${last:--}" "$dx"
    return 0
  fi
  [ "$HAVE_CONTROLS" = 1 ] && policy_fail
  if [ -n "$LOOPSTER_FLOOR_RUNG" ] && rung_valid "$LOOPSTER_FLOOR_RUNG"; then BASE_RUNG="$(rung_max "$BASE_RUNG" "$LOOPSTER_FLOOR_RUNG")"; fi
  trial_arm "${cnt:-0}" "${conts:-0}"
  r="$BASE_RUNG"
  # a shifted step runs one rung below its tag until a counted failure (continues keep the shifted rung)
  if [ "$TRIAL_ARM" = shifted ] && [ "${cnt:-0}" -eq 0 ]; then r="$(rung_at $(( $(rung_index "$BASE_RUNG") - 1 )))" || r="$BASE_RUNG"; fi
  if [ "${cnt:-0}" -gt 0 ] && [ "$LOOPSTER_ESCALATE" = "1" ] && rung_valid "$last"; then r="$(rung_max "$(rung_up "$last")" "$BASE_RUNG")"; fi
  if diagnosed "$next_step"; then r="$(top_rung)"; fi
  PLANNED_RUNG="$r"
  if [ "${r%%-*}" = "fable" ] && [ "$fb" = 1 ]; then r="$LOOPSTER_FABLE_FALLBACK"; fi
  RUNG="$r"; ATTEMPT=$(( ${cnt:-0} + 1 ))
  trial_vendor "${cnt:-0}" "${last:--}" "$dx" || vendor_choose "${cnt:-0}" "${last:--}" "$dx"
}

# ---- vendor-neutral mapping (kit 4.8, FEATURES § 21.4) ----------------------------------------------------
# vendor_on: the step has a tier tag or a step key (vendors:, local-only, caps:), loopster/tiers.conf names another
# vendor, or LOOPSTER_VENDOR_POLICY is not the default. Otherwise nothing below runs: the 4.7 path is untouched.
vendor_on() {
  [ "$HAVE_PY" = 1 ] && [ -f "$LOOPSTER_DIR/engine/tiers.py" ] || return 1
  if [ "$LOOPSTER_VENDOR_POLICY" != same-vendor-first ] || [ "$TIERS_OTHER" = 1 ]; then return 0; fi
  printf '%s' "$STEP_LINE" | grep -Eq '\{[^}]*(tier:|vendors:|local-only|caps:)'
}
# vendor_query <why> [args…]: `tiers.py next` for next_step; sets VQ_AGENT VQ_RUNG VQ_TIER VQ_SWITCH VQ_FROM
# VQ_DEFER VQ_WAIT VQ_ERR (key=value lines, whitelisted names).
vendor_query() {
  local why="$1" l out; shift
  VQ_AGENT=""; VQ_RUNG=""; VQ_TIER=""; VQ_SWITCH=""; VQ_FROM=""; VQ_DEFER=""; VQ_WAIT=""; VQ_ERR=""
  out="$(cd "$REPO_ROOT" && LOOPSTER_LADDER="$LOOPSTER_LADDER" python3 -B "$LOOPSTER_DIR/engine/tiers.py" next --loop "$LOOPSTER_DIR" \
    --step "$next_step" --why "$why" --program "$program" --policy "$LOOPSTER_VENDOR_POLICY" --sandbox "${LOOPSTER_SANDBOX:-off}" \
    "$@" 2>&1 </dev/null 6>&- 9>&-)"
  while IFS= read -r l; do
    case "$l" in
      agent=*) VQ_AGENT="${l#agent=}" ;; rung=*) VQ_RUNG="${l#rung=}" ;; tier=*) VQ_TIER="${l#tier=}" ;;
      switch=*) VQ_SWITCH="${l#switch=}" ;; from=*) VQ_FROM="${l#from=}" ;; defer=*) VQ_DEFER="${l#defer=}" ;;
      wait=*) VQ_WAIT="${l#wait=}" ;; error=*) VQ_ERR="${l#error=}" ;;
    esac
  done <<<"$out"
  if [ -z "$VQ_RUNG$VQ_DEFER$VQ_WAIT$VQ_ERR" ]; then VQ_ERR="$(printf '%s' "$out" | tail -n 1 | head -c 200)"; fi
  [ -n "$VQ_ERR" ] && return 1
  return 0
}
# vendor_checkable: § 6.5 guard 3 for the usage-limit chain (§ 21.4): the step's Verify: clause gives a command
# check (fallback.py checkable, the one parser). Not checkable → logged once per step; it waits for Claude.
VCHECK_LOGGED=""
vendor_checkable() {
  local why
  [ -f "$LOOPSTER_DIR/engine/fallback.py" ] || return 1
  why="$(cd "$REPO_ROOT" && python3 -B "$LOOPSTER_DIR/engine/fallback.py" checkable --loop-dir "$LOOPSTER_DIR" --step "$next_step" \
    </dev/null 2>/dev/null 6>&- 9>&-)" && return 0
  [ "$VCHECK_LOGGED" = "$next_step" ] || loop_log "vendor: $next_step waits for Claude in the usage limit (${why#guard 3: })"
  VCHECK_LOGGED="$next_step"; return 1
}
# esc_next <counted> <escalate-to rung>: the tail of the `not finished` line. Under switch-first, when the next
# attempt switches vendor (tiers.py next --why retry gives a switch), `next attempt: see vendor switch`; else the
# 4.7 `next attempt escalates to <rung>`.
esc_next() {
  if [ "$LOOPSTER_VENDOR_POLICY" = switch-first ] && vendor_on \
    && vendor_query retry --planned "$2" --last "$RUNG" --counted "$1" --diagnosed 0 --escalate 1 && [ -n "$VQ_SWITCH" ]; then
    echo "next attempt: see vendor switch"
  else
    echo "next attempt escalates to $2"
  fi
}
# vendor_choose <counted> <last rung> <diagnosed 0|1>: after the 4.7 choice (PLANNED_RUNG, RUNG) the tier map, the
# step keys and LOOPSTER_VENDOR_POLICY decide the candidate (§ 21.4). Sets TIER (tier-tagged steps only) and
# VENDOR_DEFER (no candidate fits: the caller blocks the step); logs `vendor switch: <id> <from> → <to> (<why>)`.
VENDOR_DEFER=""; TIER=""; TIER_TAG=""
vendor_choose() {
  local why=start esc=0
  VENDOR_DEFER=""; TIER=""
  vendor_on || return 0
  [ "$1" -gt 0 ] && why=retry
  [ "$LOOPSTER_ESCALATE" = 1 ] && [ "$LOOPSTER_MODEL_SELECTION" = 1 ] && esc=1
  if ! vendor_query "$why" --planned "$PLANNED_RUNG" --last "$2" --counted "$1" --diagnosed "$3" --escalate "$esc"; then
    loop_log "vendor: $next_step — tiers.py next failed ($VQ_ERR); runs on $RUNG"; return 0
  fi
  if [ -n "$VQ_DEFER" ]; then VENDOR_DEFER="$VQ_DEFER"; [ -n "$TIER_TAG" ] && TIER="$VQ_TIER"; return 0; fi
  [ -n "$TIER_TAG" ] && TIER="$VQ_TIER"
  [ -n "$VQ_RUNG" ] || return 0
  if [ "$VQ_RUNG" = "$PLANNED_RUNG" ]; then   # back to the 4.7 rung from another vendor (S025): still a switch
    case "$VQ_FROM" in *:*) [ -n "$VQ_SWITCH" ] && [ "${VQ_FROM%%:*}" != "${VQ_RUNG%%:*}" ] \
      && loop_log "vendor switch: $next_step $VQ_FROM → $VQ_RUNG ($VQ_SWITCH)" ;; esac
    return 0
  fi
  [ -n "$VQ_SWITCH" ] && loop_log "vendor switch: $next_step ${VQ_FROM:-$RUNG} → $VQ_RUNG ($VQ_SWITCH)"
  PLANNED_RUNG="$VQ_RUNG"; RUNG="$VQ_RUNG"
  if [ "${RUNG%%-*}" = fable ] && fable_blocked; then RUNG="$FABLE_FALLBACK_RUNG"; fi
}
# vendor_no_claude: the step's keys leave Claude out (local-only, or vendors: without claude); its verifier session
# (a Claude session, § 2.3) gives way to `commands` (§ 21.4)
vendor_no_claude() {
  local v
  printf '%s' "$STEP_LINE" | grep -Eq '\{[^}]*local-only' && return 0
  v="$(printf '%s' "$STEP_LINE" | sed -nE 's/.*\{[^}]*vendors:[[:space:]]*([A-Za-z0-9_.,-]+)[^}]*\}.*/\1/p')"
  [ -n "$v" ] || return 1
  case ",$v," in *,claude,*) return 1 ;; esac
  return 0
}
# vendor_block <step>: no candidate fits the step (§ 21.4): logged, blocked at once with kind owner_action and the
# probe `tiers.py can-run <id>` (block_step writes the owner-queue line); never run on a wrong agent. Without the
# blocked-steps engine (LOOPSTER_BLOCK_AFTER=0) the step is deferred instead. 0 = set aside, 1 = not.
vendor_block() {
  local id="$1" rel keys="$VENDOR_DEFER" rc
  loop_log "vendor: $id fits no candidate ($keys)"
  OWNER_WHAT="$id fits no candidate ($keys): add a candidate to loopster/tiers.conf (loopster tiers set ${TIER:-<tier>} …) or change the step's keys"
  if ! block_on; then
    defer_step "$id" "fits no candidate ($keys)" "add a candidate to loopster/tiers.conf or change the step's keys"; return 0
  fi
  rel="${LOOPSTER_DIR#"$REPO_ROOT"/}"; [ "$rel" = "$LOOPSTER_DIR" ] && rel=loopster
  OWNER_PROBE="python3 -B $rel/engine/tiers.py can-run $id --loop $rel"
  BLOCK_NOPARK=1; BLOCK_BY=""
  owner_block; rc=$?
  BLOCK_NOPARK=0; OWNER_PROBE=""
  return "$rc"
}

# ---- stuck steps (kit 3.0) ------------------------------------------------------------------------
# stuck_reason <counted|waiting> <step> <planned rung> <counted> <noprog> <waits> <LOOPSTER_STUCK 0|1>, after
# an attempt that ended with the step unticked: prints why the step is stuck, nothing when it is not.
# Waiting, limit, env-fault and first-interruption outcomes are not counted; only (e) applies to waits.
stuck_reason() {
  if [ "$1" = waiting ]; then
    if [ "$6" -gt 8 ]; then echo "$6 WAITING outcomes"; fi
    return 0
  fi
  if [ "$7" = 1 ]; then echo "worker printed LOOPSTER_STUCK"
  elif [ "$3" = "$(top_rung)" ]; then echo "failed on the top rung $3"
  elif { [ "$LOOPSTER_ESCALATE" != 1 ] || [ "$LOOPSTER_MODEL_SELECTION" != 1 ]; } && [ "$4" -ge "$STALL_LIMIT" ]; then echo "$4 attempts and escalation is off"
  elif [ "$5" -ge "$STALL_LIMIT" ]; then echo "$5 attempts without progress"
  else
    case "$2" in *dx) echo "the diagnosis failed"; return 0 ;; esac   # a dx step gets one counted attempt
    if diagnosed "$2"; then echo "failed again after its diagnosis"; fi
  fi
  return 0
}

# step_stuck <step> <reason>: insert the diagnose step <step>dx (top rung) directly before <step> and
# commit it; the next iteration runs it. A stuck diagnose step, or a step stuck after its diagnosis, is
# deferred (defer_step). Runs only between iterations (no worker alive); the commit takes loopster/TASKS.md
# only. Called from a subshell by recover_interrupted: use only $program and files, no other globals.
step_stuck() {
  local id="$1" why="$2" c l had_marker
  notify_event stuck "$id" "" "$why"
  case "$id" in
    *dx) defer_step "${id%dx}" "diagnosis $id stuck" "$why"; return 0 ;;
  esac
  if diagnosed "$id"; then defer_step "$id" "stuck after diagnosis (${id}dx)" "$why"; return 0; fi
  if [ "${LOOPSTER_DIAGNOSE:-1}" != 1 ]; then defer_step "$id" "stuck, diagnose step off (LOOPSTER_DIAGNOSE=0)" "$why"; return 0; fi
  had_marker=0; [ -f "$RUNNER_COMMIT_FILE" ] && had_marker=1   # left by a failed runner commit earlier in this run
  runner_commit_begin "chore(loopster): diagnose $id" "loopster/TASKS.md"
  if ! insert_diagnose_step "$id" "$(top_rung)"; then [ "$had_marker" = 1 ] || runner_commit_end; loop_log "step $id stuck ($why); ${id}dx not inserted (it exists already or $id is not unchecked)"; return 0; fi
  read -r c l _ <<<"$(attempt_get "$program" "$id")"
  attempt_put "$program" "$id" "${c:-0}" "${l:--}" 0 0
  if loop_commit "chore(loopster): diagnose $id" "loopster/TASKS.md"; then runner_commit_end
  else loop_log "could not commit the diagnose step ${id}dx; it stays in loopster/TASKS.md (the next start commits it)"; fi
  loop_log "step $id stuck ($why); inserted ${id}dx before it"
}

# graph_dependents <id>: every step that depends on <id>, directly or through others (FEATURES § 14.1:
# barriers, par, after:, <id>dx inheritance, old Dependents lines), space-separated in file order, from
# loopster/engine/deps.py. Returns 1 when python3 or deps.py is missing or the call fails.
graph_dependents() {
  local out
  command -v python3 >/dev/null 2>&1 && [ -f "$LOOPSTER_DIR/engine/deps.py" ] || return 1
  out="$(python3 -B "$LOOPSTER_DIR/engine/deps.py" dependents --tasks "$TASKS_FILE" --step "$1" 2>/dev/null)" || return 1
  printf '%s' "$out" | tr '\n' ' ' | sed 's/ *$//'
}

# defer_step <id> <reason> <why>: <id>, an unfinished <id>dx and every open step that depends on <id>
# (graph_dependents; without the graph, the ids on <id>'s "Dependents:" line as in 4.1) become `- [~]`
# with a Deferred line; one owner-queue line for <id> naming them; committed as "chore(loopster): defer <id>".
# The runner then carries on with the next unchecked step (or program). An optional <extra> is added to
# the owner's action in the queue line (an owner kill: the attempt files).
defer_step() {
  local id="$1" reason="$2" why="$3" extra="${4:-}" today deps line_ids graph=1 own="" dep_ok="" d text done_n total
  today="$(date -u +%Y-%m-%d)"
  line_ids="$(step_dependents "$id")"
  if ! deps="$(graph_dependents "$id")"; then
    graph=0; deps="$line_ids"
    loop_log "deferral of $id: no dependency graph (needs python3 and loopster/engine/deps.py); deferring the ids on its Dependents line only"
  fi
  for d in $line_ids; do   # ids on the old Dependents line the graph does not use: unknown, or not after <id>
    if ! grep -q "^- \[.\] \*\*${d}\*\*" "$TASKS_FILE"; then loop_log "Dependents of $id: no step $d in loopster/TASKS.md; ignored"
    elif [ "$graph" = 1 ] && grep -q "^- \[ \] \*\*${d}\*\*" "$TASKS_FILE"; then
      case " $deps " in *" $d "*) ;; *) loop_log "Dependents of $id: $d is not after $id; ignored" ;; esac
    fi
  done
  for d in $deps; do
    [ "$d" = "${id}dx" ] && continue
    grep -q "^- \[ \] \*\*${d}\*\*" "$TASKS_FILE" && dep_ok="$dep_ok $d"
  done
  dep_ok="${dep_ok# }"
  grep -q "^- \[ \] \*\*${id}\*\*" "$TASKS_FILE" && own="$id"
  grep -q "^- \[ \] \*\*${id}dx\*\*" "$TASKS_FILE" && own="${own:+$own }${id}dx"
  if [ -z "$own$dep_ok" ]; then loop_log "step $id stuck ($why); nothing left to defer"; return 0; fi
  text="$(step_text "$id")"
  # kit 4.2 (§ 14.4): deferral wins over blocked; the parked work stays on its branch for the owner
  if [ "$HAVE_PY" = 1 ] && [ -f "$BLOCKED_FILE" ] && [ -f "$LOOPSTER_DIR/engine/blocked.py" ]; then
    blocked_py clear --step "$(printf '%s' "$own $dep_ok" | tr -s ' ' ',' | sed 's/^,//; s/,$//')" >/dev/null; engine_err_log
  fi
  git -C "$REPO_ROOT" show-ref --verify --quiet "refs/heads/loopster/parked/$id" && extra="${extra:+$extra; }its parked work is on branch loopster/parked/$id"
  runner_commit_begin "chore(loopster): defer $id" "loopster/TASKS.md" "$LOOPSTER_OWNER_QUEUE"
  [ -n "$own" ] && defer_steps "$today" "$reason" $own
  [ -n "$dep_ok" ] && defer_steps "$today" "depends on deferred $id" $dep_ok
  done_n="$(grep -c '^- \[x\]' "$TASKS_FILE" || true)"; total="$(grep -cE '^- \[( |x|~)\]' "$TASKS_FILE" || true)"
  owner_queue_add "- $today · ${text:-$id} · $program $id · owner: review the deferred step, its diagnosis ${id}dx and dependents ${dep_ok:-none}${extra:+; $extra} · meanwhile: $done_n/$total steps of $program completed; the runner moved on" \
    || loop_log "could not write the owner queue $LOOPSTER_OWNER_QUEUE"
  if loop_commit "chore(loopster): defer $id" "loopster/TASKS.md" "$LOOPSTER_OWNER_QUEUE"; then runner_commit_end
  else loop_log "could not commit the deferral of $id; it stays in the working tree (the next start commits it)"; fi
  attempt_put "$program" "$id" 0 -; attempt_put "$program" "${id}dx" 0 -
  interrupts_put "$program" "$id" 0; interrupts_put "$program" "${id}dx" 0
  rm -f "$BASELINE_FILE"
  loop_log "step $id stuck ($why): $reason"
  loop_log "deferred: $own${dep_ok:+ $dep_ok}"
  notify_event deferred "$id" "" "$reason"
}

# ---- runner verification (kit 4.0, FEATURES § 2) -------------------------------------------------
# verify_after_done [own]: after an attempt that ticked its step ([x], or a worker-written [~]), with
# LOOPSTER_VERIFY != off, re-check the step with loopster/engine/verify.py (the clause from the attempt's start commit).
# Sets VERIFY_REC (record_attempt fields of the attempt) and VERIFY_REOPENED=1 when a failed check reopened the
# step: one runner commit `chore(loopster): verifier reopened <id> [<id>]` unticks it, adds the `Note from
# verifier` and a FAILED PROGRESS entry. `error` never reopens. Steps other than the attempt's own that were
# open at the start commit and are ticked after it (S035b, verify.py's `others`) are unticked in the same
# commit (or in their own `chore(loopster): verifier reopened <ids> [<id>]` when the step itself stays done), each
# with `Note from verifier (<date>): ticked during <id>'s attempt, not verified`. own=0 (an attempt that ended
# unticked): only that check, no verification. With LOOPSTER_VERIFY=off nothing runs and nothing is logged (3.x).
VERIFY_REC=(); VERIFY_REOPENED=0; VERIFY_PY_ERR=0
verify_after_done() {
  local own="${1:-1}"
  VERIFY_REC=(); VERIFY_REOPENED=0
  [ "${LOOPSTER_VERIFY:-off}" = off ] && return 0
  [ -n "$next_step" ] || return 0
  [ "$own" = 0 ] || grep -qE "^- \[[x~]\] \*\*${next_step}\*\*" "$TASKS_FILE" || return 0
  if [ "$HAVE_PY" != 1 ] || [ ! -f "$LOOPSTER_DIR/engine/verify.py" ]; then
    [ "$VERIFY_PY_ERR" = 1 ] || loop_log "verify: needs python3 and loopster/engine/verify.py; off"
    VERIFY_PY_ERR=1; return 0
  fi
  VERIFY_PY_ERR=0
  local line rc res n secs unch changed reason vrung vtok vcost vsecs vres others today q msg
  line="$(python3 -B "$LOOPSTER_DIR/engine/verify.py" run --step "$next_step" --loop-dir "$LOOPSTER_DIR" --start-sha "$before_sha" \
    --mode "$([ "$own" = 0 ] && echo off || echo "$LOOPSTER_VERIFY")" --total-timeout "$ITERATION_TIMEOUT" --tsv 2>"$STATE_DIR/verify.err")"; rc=$?
  # tab is IFS whitespace (empty fields would collapse and shift): split on \x1f instead
  IFS=$'\x1f' read -r res n secs unch changed reason vrung vtok vcost vsecs vres others <<<"${line//$'\t'/$'\x1f'}"
  if [ "$rc" -gt 1 ] || [ -z "$res" ]; then
    res=error; n=0; secs=0; unch=0; changed=0; vrung=""; others=""
    reason="verify.py exited $rc: $(head -c 200 "$STATE_DIR/verify.err" | tr '\n' ' ')"
  fi
  secs="${secs%.*}"; secs="${secs:-0}"
  if [ "$own" = 0 ] || [ "$res" = skipped ]; then verify_reopen_others "$others"; return 0; fi
  VERIFY_REC=("verify=$res" "verify_secs=$secs" "verify_checks=${n:-0}")
  if [ -n "$vrung" ]; then
    attempt_actor
    python3 "$LOOPSTER_DIR/metrics.py" record "$LOOPSTER_DIR" - kind=verify "program=$program" "step=$next_step" \
      "rung=$vrung" "tokens_total=${vtok:-0}" "cost_usd=$vcost" "secs=${vsecs%.*}" "result=$vres" \
      "account=$ATTEMPT_ACCOUNT" "actor=$ATTEMPT_ACTOR" 2>/dev/null || true
  fi
  today="$(date -u +%Y-%m-%d)"; q=""
  if [ "$changed" = 1 ]; then
    loop_log "verify: $next_step wording changed by the worker; the original wording is used"
    q="- $today · $next_step Verify: wording changed by the worker · $program $next_step · owner: check the step's wording in loopster/TASKS.md · meanwhile: verified against the original wording"
    if ! grep -qF "· $next_step Verify: wording changed by the worker · $program $next_step ·" "$REPO_ROOT/$LOOPSTER_OWNER_QUEUE" 2>/dev/null; then
      owner_queue_add "$q" || loop_log "could not write the owner queue $LOOPSTER_OWNER_QUEUE"
    else q=""; fi
  fi
  case "$res" in
    pass|unchecked)
      loop_log "verify passed: $next_step — ${n:-0} checks, ${secs}s$([ "$res" = unchecked ] && echo ", ${unch:-0} unchecked")" ;;
    fail)
      msg="chore(loopster): verifier reopened $next_step [$next_step]"
      runner_commit_begin "$msg" "loopster/TASKS.md" "loopster/PROGRESS.md" ${q:+"$LOOPSTER_OWNER_QUEUE"}
      if python3 -B "$LOOPSTER_DIR/engine/verify.py" reopen --step "$next_step" --loop-dir "$LOOPSTER_DIR" --reason "$reason" \
          --others "$others" 2>>"$STATE_DIR/verify.err"; then
        if loop_commit "$msg" "loopster/TASKS.md" "loopster/PROGRESS.md" ${q:+"$LOOPSTER_OWNER_QUEUE"}; then runner_commit_end
        else loop_log "could not commit the reopening of $next_step; it stays in the working tree (the next start commits it)"; fi
        q=""
        VERIFY_REOPENED=1
        loop_log "verify failed: $next_step — $reason; reopened"
        [ -n "$others" ] && loop_log "verify: ${others//,/ } ticked by $next_step's worker; reopened"
        others=""
      else
        runner_commit_end
        loop_log "verify error: $next_step — could not reopen the step ($reason)"; VERIFY_REC=("verify=error" "verify_secs=$secs" "verify_checks=${n:-0}")
      fi ;;
    *) loop_log "verify error: $next_step — ${reason:-unknown}"; VERIFY_REC=("verify=error" "verify_secs=$secs" "verify_checks=${n:-0}") ;;
  esac
  verify_reopen_others "$others"
  if [ -n "$q" ]; then
    loop_commit "chore(loopster): verify wording changed $next_step [$program]" "$LOOPSTER_OWNER_QUEUE" \
      || loop_log "could not commit the owner-queue line; it stays in the working tree (the next start commits it)"
  fi
  return 0
}

# verify_reopen_others <ids>: S035b. Untick the comma-separated steps another step's worker ticked during the
# attempt of $next_step (one runner commit `chore(loopster): verifier reopened <ids> [<id>]`); nothing without ids.
verify_reopen_others() {
  local ids="$1" msg
  [ -n "$ids" ] || return 0
  msg="chore(loopster): verifier reopened ${ids//,/ } [$next_step]"
  runner_commit_begin "$msg" "loopster/TASKS.md"
  if python3 -B "$LOOPSTER_DIR/engine/verify.py" reopen --step "$next_step" --loop-dir "$LOOPSTER_DIR" --others "$ids" \
      --others-only 2>>"$STATE_DIR/verify.err"; then
    if loop_commit "$msg" "loopster/TASKS.md"; then runner_commit_end
    else loop_log "could not commit the reopening of ${ids//,/ }; it stays in the working tree (the next start commits it)"; fi
    loop_log "verify: ${ids//,/ } ticked by $next_step's worker; reopened"
  else
    runner_commit_end
    loop_log "verify error: could not reopen ${ids//,/ } (ticked by $next_step's worker)"
  fi
}

# ---- worker --------------------------------------------------------------------------------
# load_controls (kit 3.7, CONTROLS § 2.1): before every attempt, sets every CONTROL_KEYS name from
# `python3 -B loopster/controls.py env` (raw KEY=VALUE lines: default < env-defaults < models.conf < overlay).
# Without python3 or controls.py, or when it fails: from CONTROL_BASE overridden by loopster/models.conf read now
# (in a subshell), as in 3.6. Output names outside CONTROL_KEYS are ignored; nothing is eval'd or sourced.
CONTROLS_ERR=""; CONTROLS_FAILED=0
load_controls() {
  local k v line out="" err rc
  if [ "$HAVE_CONTROLS" = 1 ]; then
    out="$(python3 -B "$LOOPSTER_DIR/controls.py" --loop-dir "$LOOPSTER_DIR" env 2>"$STATE_DIR/controls-env.err")"; rc=$?
    if [ "$rc" -ne 0 ] || [ -z "$out" ]; then
      [ "$CONTROLS_FAILED" = 1 ] || loop_log "controls: controls.py env failed (rc $rc: $(head -c 300 "$STATE_DIR/controls-env.err" | tr '\n' ' ')); using environment < models.conf until it works again"
      CONTROLS_FAILED=1; out=""
    else
      [ "$CONTROLS_FAILED" = 1 ] && loop_log "controls: controls.py env works again"
      CONTROLS_FAILED=0
      err="$(head -c 600 "$STATE_DIR/controls-env.err" | tr '\n' ' ')"
      if [ "$err" != "$CONTROLS_ERR" ]; then [ -n "$err" ] && loop_log "controls: $err"; CONTROLS_ERR="$err"; fi
    fi
  fi
  if [ -z "$out" ]; then
    out="$(
      while IFS= read -r line; do printf -v "${line%%=*}" '%s' "${line#*=}"; done <<<"$CONTROL_BASE"
      # shellcheck source=/dev/null
      [ -f "$LOOPSTER_DIR/models.conf" ] && eval "$(loopster_conf_text "$LOOPSTER_DIR/models.conf")" >/dev/null 2>&1
      for k in $CONTROL_KEYS; do printf '%s=%s\n' "$k" "${!k//$'\n'/ }"; done
    )"
  fi
  while IFS= read -r line; do
    k="${line%%=*}"; v="${line#*=}"
    case " $CONTROL_KEYS " in *" $k "*) printf -v "$k" '%s' "$v" ;; esac
  done <<<"$out"
  case "$LOOPSTER_TURN_BUDGET" in ''|*[!0-9]*) LOOPSTER_TURN_BUDGET=50 ;; esac
  case "$LOOPSTER_MAX_CONTINUES" in ''|*[!0-9]*) LOOPSTER_MAX_CONTINUES=4 ;; esac
  case "$LOOPSTER_PARALLEL" in [Aa][Uu][Tt][Oo]) LOOPSTER_PARALLEL=auto ;; esac
  case "$LOOPSTER_RUNG_TRIAL" in off|alternate|all) ;; *) LOOPSTER_RUNG_TRIAL=off ;; esac
  case "$LOOPSTER_GUARD" in 0|1) ;; *) LOOPSTER_GUARD=1 ;; esac
  case "$LOOPSTER_GUARD_REPEATS" in ''|*[!0-9]*) LOOPSTER_GUARD_REPEATS=3 ;; esac
  case "$LOOPSTER_GUARD_NUDGES" in ''|*[!0-9]*) LOOPSTER_GUARD_NUDGES=1 ;; esac
  case "$LOOPSTER_GUARD_STOP" in on|off) ;; *) LOOPSTER_GUARD_STOP=off ;; esac
  case "$LOOPSTER_VENDOR_POLICY" in same-vendor-first|switch-first|pinned) ;; *) LOOPSTER_VENDOR_POLICY=same-vendor-first ;; esac
  case "$LOOPSTER_RUNG_TRIAL_VENDORS" in 0|1) ;; *) LOOPSTER_RUNG_TRIAL_VENDORS=0 ;; esac
  tiers_settings
  TIMEOUT_SECS="$(to_seconds "$ITERATION_TIMEOUT")"
  SOFT_SECS="$(to_seconds "$SOFT_LIMIT")"
  return 0
}
# tiers_settings (kit 4.8, FEATURES § 21.1, 21.3): TIERS_OTHER=1 when loopster/tiers.conf names an agent other than
# Claude; a rung setting given as a tier (LOOPSTER_DEFAULT_RUNG=t4) becomes its tier's Claude start on LOOPSTER_LADDER
# (`tiers.py resolve`, claude= line), so the 4.7 rung rules index the ladder as before.
TIERS_OTHER=0
tiers_settings() {
  local k v r
  TIERS_OTHER=0
  if [ -f "$LOOPSTER_DIR/tiers.conf" ] && awk '!/^[[:space:]]*#/ && /^[[:space:]]*t[1-6][[:space:]]*=/ { sub(/#.*/, ""); sub(/^[^=]*=/, ""); n = split($0, w, /[[:space:]]+/); for (i = 1; i <= n; i++) if (w[i] ~ /:/ && w[i] !~ /^claude:/) f = 1 } END { exit !f }' "$LOOPSTER_DIR/tiers.conf"; then
    TIERS_OTHER=1
  fi
  for k in LOOPSTER_DEFAULT_RUNG LOOPSTER_FLOOR_RUNG LOOPSTER_FABLE_FALLBACK LOOPSTER_LIMIT_FALLBACK_MAX_RUNG LOOPSTER_RUNG_TRIAL_FLOOR; do
    v="${!k}"
    case "$v" in t[1-6]|t[1-6]-*) ;; *) continue ;; esac
    r="$(tier_claude "$v")"
    if [ -n "$r" ]; then printf -v "$k" '%s' "$r"; fi
  done
}
# tier_claude <tier tag>: the tier's Claude start on LOOPSTER_LADDER (empty without tiers.py or when none is on it)
tier_claude() {
  [ "$HAVE_PY" = 1 ] && [ -f "$LOOPSTER_DIR/engine/tiers.py" ] || return 0
  LOOPSTER_LADDER="$LOOPSTER_LADDER" python3 -B "$LOOPSTER_DIR/engine/tiers.py" resolve "$1" --loop "$LOOPSTER_DIR" 2>/dev/null </dev/null 6>&- 9>&- | sed -n 's/^claude=//p'
}
# apply_owner_requests (kit 3.7, CONTROLS § 1.4): between attempts the runner applies the owner's pending
# requests (loopster/.state/requests/*.json) and commits them itself; the result goes to the log.
apply_owner_requests() {
  [ "$HAVE_CONTROLS" = 1 ] || return 0
  compgen -G "$STATE_DIR/requests/*.json" >/dev/null || return 0
  local line
  while IFS= read -r line; do [ -n "$line" ] && loop_log "controls: $line"; done < <(
    python3 -B "$LOOPSTER_DIR/controls.py" --loop-dir "$LOOPSTER_DIR" apply --as-runner 2>&1 9>&-)
  return 0
}
# problem_actions (kit 4.2, FEATURES § 14.7): the owner's retry-now, resolve and skip requests, which `apply
# --as-runner` hands over in loopster/.state/problem-actions (`<action>\t<step|->\t<actor>\t<reason>`). Called with no
# worker of the main tree alive: at the loop top and in the env-fault and blocked waits. PA_ACTED=1: one was applied
# (the caller's wait ends).
PA_FILE="$STATE_DIR/problem-actions"; PA_ACTED=0
problem_actions() {
  local f="$PA_FILE.run" act sid who why
  PA_ACTED=0
  [ -s "$PA_FILE" ] || return 0
  mv -f "$PA_FILE" "$f" 2>/dev/null || return 0
  [ -n "$program" ] || program="$(program_slug "$TASKS_FILE" 2>/dev/null)"
  while IFS=$'\t' read -r act sid who why; do
    [ -n "$act" ] || continue
    [ "$sid" = - ] && sid=""
    PA_ACTED=1
    case "$act" in
      retry-now) owner_retry_now "$sid" ;;
      resolve)
        # the owner's --reason after the words, as the no-runner path writes it (S023); "owner resolved" = none given
        case "$why" in ""|"owner resolved") why="owner resolved" ;; *) why="owner resolved: $why" ;; esac
        # kit 4.7 (OWNER-UX § 6d.2): a needs block the owner resolved runs once without the needs check
        [ -n "$sid" ] && [ "$(blocked_entry_field "$sid" kind)" = needs ] && NEEDS_WAIVE="$sid"
        if [ -n "$sid" ] && [ -n "$(blocked_entry_field "$sid" step)" ]; then block_unblock "$sid" "$why"
        else loop_log "owner resolve: ${sid:-?} is not blocked; nothing to do"; fi ;;
      skip) owner_skip "$sid" "$who" "$why" ;;
    esac
  done <"$f"
  rm -f "$f"
  return 0
}
# owner_retry_now [<id>]: a blocked step is checked now (an owner block: unblocked); a step in an env-fault wait
# ends its back-off (the caller's wait ends on PA_ACTED); no id: every blocked step is re-checked now
owner_retry_now() {
  if [ -z "$1" ]; then
    loop_log "owner retry now: every blocked step is re-checked; the current wait ends"
    block_recheck all; return 0
  fi
  if [ -n "$(blocked_entry_field "$1" step)" ]; then
    RETRY_OWNER="$1"; block_recheck "$1"; RETRY_OWNER=""
  else
    loop_log "owner retry now: $1 — the back-off ends; the step is tried again"
    env_waits=0
  fi
  return 0
}
# owner_skip <id> <actor> <reason>: § 14.4 "Owner skip" — block the step at once with kind owner, park its work
# (only when its attempt files are in the tree), skip ahead. Refused (one log line) when skip-ahead is off, the
# step is not open or is blocked already.
owner_skip() {
  local id="$1" by="${2:-owner}" why="${3:-set aside by the owner}" keep="${next_step:-}" bl nopark=1
  local sv=("$env_waits" "$ENV_PROBE" "$ENV_PROBE_STEP" "$BLOCK_NOW" "$SAME_FAULT_SIG" "$BLOCK_KIND" "$BLOCK_FAULT" "$BLOCK_REASON")
  if ! block_on; then loop_log "owner skip: $id refused: skip-ahead is off (LOOPSTER_BLOCK_AFTER=0)"; return 0; fi
  if ! grep -q "^- \[ \] \*\*${id}\*\*" "$TASKS_FILE"; then loop_log "owner skip: $id refused: it is not an open step"; return 0; fi
  if [ -n "$(blocked_entry_field "$id" step)" ]; then loop_log "owner skip: $id refused: it is blocked already"; return 0; fi
  bl="$(head -n 1 "$BASELINE_FILE" 2>/dev/null)"
  [ "$bl" = "# program=$program step=$id" ] && nopark=0
  next_step="$id"; BLOCK_KIND=owner; BLOCK_FAULT=owner; BLOCK_REASON="$why"; BLOCK_WAITED=0; BLOCK_BY="$by"; BLOCK_NOPARK="$nopark"
  block_step || loop_log "owner skip: $id could not be set aside; it stays open"
  BLOCK_BY=""; BLOCK_NOPARK=0; SKIP_LAST=""
  if [ "$id" != "$keep" ]; then
    env_waits="${sv[0]}"; ENV_PROBE="${sv[1]}"; ENV_PROBE_STEP="${sv[2]}"; BLOCK_NOW="${sv[3]}"; SAME_FAULT_SIG="${sv[4]}"
    BLOCK_KIND="${sv[5]}"; BLOCK_FAULT="${sv[6]}"; BLOCK_REASON="${sv[7]}"
  fi
  next_step="$keep"
  return 0
}
# schedule_due (kit 4.1, FEATURES § 12.6): fires the due scheduled controls of loopster/.state/schedule.json
# (`controls.py schedule due --fire`: pause, stop flag, resume) and logs each line as printed, e.g.
# `schedule fired: <kind> <args> (<rule id>)`, `schedule missed: …`. Called between attempts (the loop top, so in
# every gate wait round too), in the usage-limit and environment-fault wait rounds, and right after a step is
# ticked. Nothing runs while no rule is pending, so a loop without rules behaves and logs as before. A failing
# call (an older controls.py without `schedule` exits 2) is ignored, one log line per distinct error.
SCHED_FILE="$STATE_DIR/schedule.json"; SCHED_ERR=""
schedule_due() {
  [ "$HAVE_CONTROLS" = 1 ] && [ -f "$SCHED_FILE" ] || return 0
  grep -qE '"state"[[:space:]]*:[[:space:]]*"pending"' "$SCHED_FILE" 2>/dev/null || return 0
  local out rc line
  out="$(python3 -B "$LOOPSTER_DIR/controls.py" --loop-dir "$LOOPSTER_DIR" schedule due --fire 2>&1 6>&- 9>&-)"; rc=$?
  if [ "$rc" -ne 0 ]; then
    line="schedule: due check failed (rc $rc: $(printf '%s' "$out" | head -c 300 | tr '\n' ' '))"
    [ "$SCHED_ERR" = "$line" ] || loop_log "$line"
    SCHED_ERR="$line"; return 0
  fi
  SCHED_ERR=""
  while IFS= read -r line; do [ -n "$line" ] && loop_log "$line"; done <<<"$out"
  return 0
}
json_str() { local s="${1//\\/\\\\}"; printf '"%s"' "${s//\"/\\\"}"; }

# lean_log_once <message>: logs a lean-worker message only the first time this runner sees it.
LEAN_LOGGED=""
lean_log_once() {
  case "$LEAN_LOGGED" in *"|$1|"*) return 0 ;; esac
  LEAN_LOGGED="$LEAN_LOGGED|$1|"; loop_log "$1"
}

# lean_plugin_list: sets LEAN_PLUGIN_FILE to the CLI's installed plugins (`claude plugin list --json`,
# @builtin ones included) in loopster/.state/plugin-list.json, fetched once per runner (call it in the
# runner's own shell, not in a subshell) and only when LOOPSTER_WORKER_PLUGINS_DROP is set.
LEAN_PLUGIN_FILE=""
lean_plugin_list() {
  [ -n "$LEAN_PLUGIN_FILE" ] && return 0
  LEAN_PLUGIN_FILE="$STATE_DIR/plugin-list.json"
  if [ -n "$TIMEOUT_BIN" ]; then "$TIMEOUT_BIN" 60 "$CLAUDE_BIN" plugin list --json </dev/null >"$LEAN_PLUGIN_FILE" 2>/dev/null || : >"$LEAN_PLUGIN_FILE"
  else "$CLAUDE_BIN" plugin list --json </dev/null >"$LEAN_PLUGIN_FILE" 2>/dev/null || : >"$LEAN_PLUGIN_FILE"; fi
  return 0
}

# lean_settings <settings file> <hook command or ''> <plugin list file or ''> <MCP config file> [<guard hook>]: writes the
# lean worker's settings file and, with LOOPSTER_WORKER_CLAUDEAI=0, the strict MCP config holding only the
# LOOPSTER_WORKER_MCP servers (docs/lean-workers.md § Launch recipe); prints one message per line for lean_log_once.
# The writer is loopster/lean_settings.py, shared with runner.ps1.
lean_settings() {
  python3 "$LOOPSTER_DIR/lean_settings.py" "$1" "$REPO_ROOT" "$2" "$LOOPSTER_WORKER_CLAUDEAI" "$LOOPSTER_WORKER_HOOKS" "$LOOPSTER_WORKER_PLUGINS_DROP" "$3" "$4" "$LOOPSTER_WORKER_MCP" ${5:+"" "$5"}
}

# worker_launch_prep [resume session id]: builds WORKER_ARGS (extra claude flags) and WORKER_ENV
# (K=V for the worker) for fresh and resumed sessions alike (docs/lean-workers.md § Turn budget,
# § Launch recipe). A fresh attempt starts without the turn-budget state; a resumed session keeps it
# (told only once). LOOPSTER_TURN_BUDGET=0 and lean mode off: nothing added, today's command line.
# LOOPSTER_WORKER_LEAN=1 (python3 needed for the JSON merge): one settings file with the lean switches.
# Loop guard (kit 4.7, FEATURES § 18.2): with LOOPSTER_GUARD=1, python3 and loopster/guard.sh, the guard hook goes into
# the same settings file on PostToolUse and PostToolUseFailure, and the worker gets LOOPSTER_GUARD_STATE and its
# settings; a fresh attempt starts without the guard state, a resumed session keeps it. LOOPSTER_GUARD=0: nothing.
WORKER_HOOK_MISSING_LOGGED=0; GUARD_OFF_LOGGED=""
guard_off_once() { [ "$GUARD_OFF_LOGGED" = "$1" ] || loop_log "repeat guard: $1; off"; GUARD_OFF_LOGGED="$1"; }
worker_launch_prep() {
  local resume="${1:-}" settings="$STATE_DIR/worker-settings.json" hook="$LOOPSTER_DIR/turn_budget.sh" budget="$LOOPSTER_TURN_BUDGET"
  local lean=0 hookcmd="" msg plist mcpfile="$STATE_DIR/worker-mcp.json" guard=0 guardcmd="" tb gd
  WORKER_ARGS=(); WORKER_ENV=()
  [ -n "$resume" ] || rm -f "$TURN_STATE"
  if [ "$LOOPSTER_GUARD" = 1 ]; then
    [ -n "$resume" ] || rm -f "$GUARD_STATE"
    if ! command -v python3 >/dev/null 2>&1; then guard_off_once "needs python3"
    elif [ ! -x "$LOOPSTER_DIR/guard.sh" ] || [ ! -f "$LOOPSTER_DIR/engine/guard.py" ]; then
      guard_off_once "the hook script or loopster/engine/guard.py missing (re-run the installer)"   # same text in runner.ps1
    else guard=1; guardcmd="\"$LOOPSTER_DIR/guard.sh\""; fi
  fi
  if [ "$budget" -gt 0 ] && [ ! -x "$hook" ]; then
    [ "$WORKER_HOOK_MISSING_LOGGED" = 1 ] || loop_log "turn budget: $hook missing or not executable; running without the budget (re-run install.sh)"
    WORKER_HOOK_MISSING_LOGGED=1; budget=0
  fi
  if [ "$LOOPSTER_WORKER_LEAN" = 1 ]; then
    if command -v python3 >/dev/null 2>&1; then lean=1
    else lean_log_once "lean worker needs python3; running without it"; fi
  fi
  [ "$budget" -gt 0 ] && hookcmd="\"$hook\""
  if [ "$lean" = 1 ]; then
    plist=""; [ -n "$LOOPSTER_WORKER_PLUGINS_DROP" ] && lean_plugin_list && plist="$LEAN_PLUGIN_FILE"
    while IFS= read -r msg; do [ -n "$msg" ] && lean_log_once "$msg"; done < <(lean_settings "$settings" "$hookcmd" "$plist" "$mcpfile" "$guardcmd")
    [ "$LOOPSTER_WORKER_HOOKS" = 0 ] && WORKER_ARGS+=(--setting-sources "")
    WORKER_ARGS+=(--settings "$settings")
    [ "$LOOPSTER_WORKER_CLAUDEAI" = 0 ] && WORKER_ARGS+=(--strict-mcp-config --mcp-config "$mcpfile")
    [ "$LOOPSTER_WORKER_MEMORY" = 0 ] && WORKER_ENV+=("CLAUDE_CODE_DISABLE_AUTO_MEMORY=1")
  elif [ "$guard" = 1 ]; then
    tb=""; gd="{\"type\":\"command\",\"command\":$(json_str "$guardcmd")}"
    [ "$budget" -gt 0 ] && tb="{\"type\":\"command\",\"command\":$(json_str "$hookcmd")},"
    printf '{"hooks":{"PostToolUse":[{"matcher":"*","hooks":[%s%s]}],"PostToolUseFailure":[{"matcher":"*","hooks":[%s]}]}}\n' \
      "$tb" "$gd" "$gd" >"$settings"
    WORKER_ARGS=(--settings "$settings")
  elif [ "$budget" -gt 0 ]; then
    printf '{"hooks":{"PostToolUse":[{"matcher":"*","hooks":[{"type":"command","command":%s}]}]}}\n' \
      "$(json_str "$hookcmd")" >"$settings"
    WORKER_ARGS=(--settings "$settings")
  fi
  [ "$budget" -gt 0 ] && WORKER_ENV+=("LOOPSTER_TURN_BUDGET=$budget" "LOOPSTER_TURN_STATE=$TURN_STATE" "LOOPSTER_STEP_ID=${next_step:-}")
  [ "$budget" -le 0 ] && [ -n "$SKIP_PROMPT" ] && WORKER_ENV+=("LOOPSTER_STEP_ID=${next_step:-}")   # skip-ahead (§ 14.3)
  if [ "$guard" = 1 ]; then
    WORKER_ENV+=("LOOPSTER_GUARD_STATE=$GUARD_STATE" "LOOPSTER_GUARD_REPEATS=$LOOPSTER_GUARD_REPEATS" "LOOPSTER_GUARD_NUDGES=$LOOPSTER_GUARD_NUDGES" "LOOPSTER_GUARD_STOP=$LOOPSTER_GUARD_STOP")
    [ "$budget" -le 0 ] && [ -z "$SKIP_PROMPT" ] && WORKER_ENV+=("LOOPSTER_STEP_ID=${next_step:-}")
  fi
  [ "${LOOPSTER_KNOWLEDGE:-1}" = 0 ] && WORKER_ENV+=("LOOPSTER_KNOWLEDGE=0")   # knowledge files off (§ 16.5); only when 0
  WORKER_SKIP=(--dangerously-skip-permissions); WORKER_WRAP=(); SANDBOX_LAUNCH_FAIL=""; SANDBOX_BIN=""
  [ "$guard" = 1 ] && budget=1   # the settings file exists (only the flag below reads it)
  [ "$LOOPSTER_SANDBOX" = off ] || sandbox_launch_prep "$settings" "$lean$budget"
}

# ---- sandboxed workers (kit 4.0, FEATURES § 1) ------------------------------------------------------
# With LOOPSTER_SANDBOX=off nothing here runs: the worker argv stays the 3.x one byte for byte.
# sandbox_launch_prep <settings file> <lean+budget flags>: asks loopster/engine/sandbox.py for the mode's launch
# changes (FEATURES § 1.3). It merges the sandbox settings into the one --settings file (an empty one when lean
# mode and the turn budget wrote none), drops --dangerously-skip-permissions where told, appends the mode's
# flags, prefixes the wrapper (srt / container) and adds the environment. Any failure fails closed:
# SANDBOX_LAUNCH_FAIL is set and run_worker starts no worker (an environment fault of kind sandbox).
sandbox_launch_prep() {
  local settings="$1" kind val out rc reason
  if ! command -v python3 >/dev/null 2>&1 || [ ! -f "$LOOPSTER_DIR/engine/sandbox.py" ]; then
    SANDBOX_LAUNCH_FAIL="needs python3 and loopster/engine/sandbox.py"; return 1
  fi
  [ "$2" = "00" ] && { printf '{}\n' >"$settings"; WORKER_ARGS+=(--settings "$settings"); }
  out="$(python3 -B "$LOOPSTER_DIR/engine/sandbox.py" argv --mode "$LOOPSTER_SANDBOX" --loop-dir "$LOOPSTER_DIR" \
    --workdir "$REPO_ROOT" --settings-out "$settings" --json 2>"$STATE_DIR/sandbox.err" | python3 -c '
import json, sys
r = json.load(sys.stdin)
if not r.get("ok"):
    print("F\t" + (r.get("reason") or "sandbox.py argv refused").replace("\n", " ")); sys.exit()
for k, key in (("D", "drop"), ("A", "add"), ("W", "wrap")):
    for v in r.get(key) or []: print(k + "\t" + v)
for k, v in (r.get("env") or {}).items(): print("E\t%s=%s" % (k, v))
if r.get("bin"): print("B\t" + r["bin"])' 2>/dev/null)"; rc=$?
  [ "$rc" -eq 0 ] && [ -n "$out" ] || { SANDBOX_LAUNCH_FAIL="sandbox.py argv failed: $(head -c 200 "$STATE_DIR/sandbox.err" | tr '\n' ' ')"; return 1; }
  while IFS=$'\t' read -r kind val; do
    case "$kind" in
      F) SANDBOX_LAUNCH_FAIL="$val"; return 1 ;;
      D) [ "$val" = --dangerously-skip-permissions ] && WORKER_SKIP=() ;;
      A) WORKER_ARGS+=("$val") ;;
      W) WORKER_WRAP+=("$val") ;;
      E) WORKER_ENV+=("$val") ;;
      B) SANDBOX_BIN="$val" ;;
    esac
  done <<<"$out"
  return 0
}
# sandbox_check: the mode can run here (sandbox.py check, FEATURES § 1.4). Runs when the mode changes and
# after every failed check (so before the first attempt after a wait). Logs `sandbox: <mode>` when a mode
# starts; on failure logs `sandbox: unavailable (<reason>); waiting` and adds one owner-queue line per mode
# and reason, sets ENV_KIND=sandbox / ENV_DETAIL and fails (never an unconfined worker).
SANDBOX_OK="off"; SANDBOX_FAIL=""
# sandbox_start_fault <worker output>: the error line when Claude Code refused to start without its sandbox
# (only the last 5 lines, like env_fault_text; empty otherwise).
SANDBOX_START_RE='sandbox required but unavailable|Refusing to start without a working sandbox'
sandbox_start_fault() {
  tail -n 5 "$1" 2>/dev/null | grep -E -m1 "$SANDBOX_START_RE" | sed -E 's/^Error: //' | tr -s '[:space:]' ' ' | cut -c1-160
}
sandbox_check() {
  local out rc reason=""
  [ "$LOOPSTER_SANDBOX" = "$SANDBOX_OK" ] && return 0
  if [ "$LOOPSTER_SANDBOX" = off ]; then loop_log "sandbox: off"; SANDBOX_OK=off; SANDBOX_FAIL=""; return 0; fi
  if ! command -v python3 >/dev/null 2>&1 || [ ! -f "$LOOPSTER_DIR/engine/sandbox.py" ]; then
    reason="needs python3 and loopster/engine/sandbox.py"
  else
    out="$(python3 -B "$LOOPSTER_DIR/engine/sandbox.py" check --mode "$LOOPSTER_SANDBOX" --loop-dir "$LOOPSTER_DIR" --json 2>/dev/null)"; rc=$?
    if [ "$rc" -eq 0 ]; then
      SANDBOX_OK="$LOOPSTER_SANDBOX"; SANDBOX_FAIL=""
      loop_log "sandbox: $LOOPSTER_SANDBOX"
      return 0
    fi
    reason="$(printf '%s' "$out" | python3 -c 'import json, sys
try: print(json.load(sys.stdin).get("reason") or "")
except Exception: pass' 2>/dev/null)"
    [ -n "$reason" ] || reason="sandbox.py check exited $rc"
  fi
  SANDBOX_OK=""
  ENV_KIND=sandbox; ENV_DETAIL="$reason"
  if [ "$SANDBOX_FAIL" != "$LOOPSTER_SANDBOX $reason" ]; then
    loop_log "sandbox: unavailable ($reason); waiting"
    local line="- $(date -u +%Y-%m-%d) · sandbox $LOOPSTER_SANDBOX unavailable: $reason · $program · owner: install what is missing or set LOOPSTER_SANDBOX=off · meanwhile: nothing runs"
    if ! grep -qF "· sandbox $LOOPSTER_SANDBOX unavailable: $reason · $program ·" "$REPO_ROOT/$LOOPSTER_OWNER_QUEUE" 2>/dev/null; then
      local msg="chore(loopster): sandbox $LOOPSTER_SANDBOX unavailable [$program]"
      runner_commit_begin "$msg" "$LOOPSTER_OWNER_QUEUE"
      owner_queue_add "$line" || loop_log "could not write the owner queue $LOOPSTER_OWNER_QUEUE"
      if loop_commit "$msg" "$LOOPSTER_OWNER_QUEUE"; then runner_commit_end
      else loop_log "could not commit the sandbox owner-queue line; it stays in the working tree (the next start commits it)"; fi
    fi
    SANDBOX_FAIL="$LOOPSTER_SANDBOX $reason"
  fi
  return 1
}

# Room on this computer (kit 4.13, CAPACITY.md §§ 3, 4): every attempt is an entry in the register all
# Loopsters of this computer share, from before its worker starts until it ended. An entry a killed runner leaves
# behind goes away by itself once its process has ended.
cap_on() { [ "$HAVE_PY" = 1 ] && [ -f "$LOOPSTER_DIR/engine/capacity.py" ]; }
cap_py() { python3 -B "$LOOPSTER_DIR/engine/capacity.py" "$1" --repo "$REPO_ROOT" "${@:2}" 2>/dev/null </dev/null 6>&- 9>&-; }
cap_done() { # <job id, may be empty> [<exit code>]: the attempt ended; its place is free
  [ -n "$1" ] && cap_py done --job "$1" ${2:+--exit "$2"}
  return 0
}
cap_main_tree() { # a step on the main tree is registered without asking; it never waits and never logs (§ 4.2)
  CAP_JOB=""
  cap_on && CAP_JOB="$(cap_py take --step "${next_step:-none}" --pid "$$" --always | sed -n 's/^id=//p')"
  return 0
}

# run_worker <output file> <model> <effort> [resume session id] -> exit status of claude (124 = safety cap).
# The worker runs in the background so the runner can log the soft limit; a signal to the runner
# interrupts `wait`, so it waits again until the worker really exits (graceful stop). With python3 it
# streams events (stream-json) into the output file, named as `out=` in loopster/.state/current.
run_worker() {
  local out="$1" model="$2" effort="$3" resume="${4:-}" prompt pid watchdog="" notifier guard rc stdin_src=/dev/null
  local -a args=() cmd=("$CLAUDE_BIN") full=()
  AGENT_FAULT=""
  account_prep "${RUNG%%:*}" || { echo "agent: $AGENT_FAULT" >"$out"; return 125; }
  case "$RUNG" in
  *:*) # a rung of another agent (kit 4.1, FEATURES § 6.2): argv, env and stdin from engine/agents/cli.py launch
    echo "out=$out" >>"$CUR_FILE"
    agent_launch_prep "$out" || { echo "agent: $AGENT_FAULT" >"$out"; return 125; }
    full=("${AGENT_CMD[@]}"); stdin_src="$AGENT_STDIN" ;;
  *)
  if [ -n "$resume" ]; then prompt="$RESUME_PROMPT"; args+=(--resume "$resume"); else prompt="$(cat "$PROMPT_FILE")$PAR_PROMPT$SKIP_PROMPT$BRIEF_PROMPT"; fi
  [ "$HAVE_PY" = 1 ] && args+=(--output-format stream-json --verbose)
  [ "$HAVE_PY" = 1 ] && [ "$LOOPSTER_LIVE_PARTIAL" = on ] && args+=(--include-partial-messages)
  echo "out=$out" >>"$CUR_FILE"
  if [ "$LOOPSTER_MODEL_SELECTION" = "1" ] && [ -n "$model" ]; then
    args+=(--model "$model")
    [ -n "$effort" ] && args+=(--effort "$effort")
  fi
  worker_launch_prep "$resume"
  if [ -n "$SANDBOX_LAUNCH_FAIL" ]; then echo "sandbox: $SANDBOX_LAUNCH_FAIL" >"$out"; return 125; fi
  args+=(${WORKER_ARGS[@]+"${WORKER_ARGS[@]}"})
  WORKER_ENV+=(${PAR_ENV[@]+"${PAR_ENV[@]}"} ${BRIEF_ENV[@]+"${BRIEF_ENV[@]}"})
  # RENAME.md § 5: until 5.0 the worker and its hooks get every LOOPSTER_* variable under its old name too
  loopster_old_env ${WORKER_ENV[@]+"${WORKER_ENV[@]}"}; WORKER_ENV+=(${LOOPSTER_OLD_ENV[@]+"${LOOPSTER_OLD_ENV[@]}"})
  [ -n "$SANDBOX_BIN" ] && cmd=("$SANDBOX_BIN")
  [ "${#WORKER_ENV[@]}" -gt 0 ] && cmd=(env "${WORKER_ENV[@]}" "${cmd[@]}")
  cmd=(${WORKER_WRAP[@]+"${WORKER_WRAP[@]}"} "${cmd[@]}")
  full=("${cmd[@]}" -p "$prompt" ${WORKER_SKIP[@]+"${WORKER_SKIP[@]}"} ${args[@]+"${args[@]}"}) ;;
  esac
  if [ -n "$TIMEOUT_BIN" ]; then
    ( account_apply; exec "$TIMEOUT_BIN" --kill-after=30s "${ATTEMPT_CAP:-$ITERATION_TIMEOUT}" \
      "${full[@]}" ) <"$stdin_src" >"$out" 2>&1 6>&- 9>&- &
    pid=$!
    echo "worker_pid=$pid" >>"$CUR_FILE"
  else
    ( account_apply; exec "${full[@]}" ) <"$stdin_src" >"$out" 2>&1 6>&- 9>&- &
    pid=$!
    echo "worker_pid=$pid" >>"$CUR_FILE"
    ( sleep "${ATTEMPT_CAP_SECS:-$TIMEOUT_SECS}"
      if kill -0 "$pid" 2>/dev/null; then kill -TERM "$pid" 2>/dev/null; sleep 30; kill -KILL "$pid" 2>/dev/null; fi
    ) 6>&- 9>&- &
    watchdog=$!
  fi
  ( sleep "$SOFT_SECS"
    kill -0 "$pid" 2>/dev/null && loop_log "step ${next_step:-?} still running after $SOFT_LIMIT; letting it finish (safety cap ${ATTEMPT_CAP:-$ITERATION_TIMEOUT})$WSFX"
  ) 6>&- 9>&- &
  notifier=$!
  watch_caps
  ( attempt_watchdog "$pid" "$out" ) 6>&- 9>&- &
  guard=$!
  [ -n "$CAP_JOB" ] && cap_py bind --job "$CAP_JOB" --pid "$pid"   # kit 4.13: its memory is measured from now on
  wait "$pid"; rc=$?
  while kill -0 "$pid" 2>/dev/null; do wait "$pid"; rc=$?; done
  kill "$notifier" 2>/dev/null; wait "$notifier" 2>/dev/null
  # a watchdog that killed the worker finishes kill_tree (its survivors); otherwise it is stopped now
  [ -f "$KILL_REASON_FILE" ] || kill "$guard" 2>/dev/null
  wait "$guard" 2>/dev/null
  if [ -n "$watchdog" ]; then
    kill "$watchdog" 2>/dev/null; wait "$watchdog" 2>/dev/null
    if [ "$rc" -eq 143 ] || [ "$rc" -eq 137 ]; then rc=124; fi
  fi
  rm -f "$out.prompt"; rm -rf "$out.settings"
  return "$rc"
}

# account_prep <agent>: the attempt's account (FEATURES § 20.3) from accounts.py launch-env under LOOPSTER_ACCOUNTS:
# ATTEMPT_ACCOUNT, ACCOUNT_ENV ("K V": the agent's folder variable) and ACCOUNT_ENV_FROM ("DST SRC": variable
# NAMES; account_apply copies the value inside the worker's subshell, so a key never reaches argv, a file or a log).
# Empty LOOPSTER_ACCOUNTS: a Claude rung (model words with no agent prefix → claude) runs nothing, default account; another
# agent still asks launch-env, for its agents.conf section's own key_env (4.8 S006, type qwen, FEATURES § 20.5).
# 1 = fail closed (a removed label, another agent's account, an unset key variable): AGENT_FAULT, kind agent.
ACCOUNT_ENV=(); ACCOUNT_ENV_FROM=()
account_prep() {
  local agent="$1" line k v
  [ "$agent" = "$RUNG" ] && agent=claude
  ATTEMPT_ACCOUNT=default; ACCOUNT_ENV=(); ACCOUNT_ENV_FROM=()
  if [ -z "$LOOPSTER_ACCOUNTS" ]; then
    [ "$agent" != claude ] && [ "$HAVE_PY" = 1 ] && [ -f "$LOOPSTER_DIR/engine/accounts.py" ] || return 0
  elif [ "$HAVE_PY" != 1 ] || [ ! -f "$LOOPSTER_DIR/engine/accounts.py" ]; then
    AGENT_FAULT="$agent unavailable (LOOPSTER_ACCOUNTS needs python3 and engine/accounts.py)"; return 1
  fi
  while IFS= read -r line; do
    case "$line" in
      account=*) ATTEMPT_ACCOUNT="${line#account=}" ;;
      error=*) AGENT_FAULT="$agent unavailable (${line#error=})" ;;
      "env "*) line="${line#env }"; k="${line%% *}"; v="${line#* }"; ACCOUNT_ENV+=("$k" "$v") ;;
      "env_from "*) line="${line#env_from }"; k="${line%% *}"; v="${line#* }"; ACCOUNT_ENV_FROM+=("$k" "$v") ;;
    esac
  done < <(python3 -B "$LOOPSTER_DIR/engine/accounts.py" launch-env --agent "$agent" --choice "$LOOPSTER_ACCOUNTS" 2>/dev/null \
           || echo "error=accounts.py launch-env failed")
  [ -z "$AGENT_FAULT" ]
}
# account_apply: inside the worker's subshell only, export the account's folder variable and copy each key variable
# by name (`export DST="${!SRC}"`); the runner's own environment is never changed.
account_apply() {
  local i
  for ((i = 0; i < ${#ACCOUNT_ENV[@]}; i += 2)); do export "${ACCOUNT_ENV[i]}=${ACCOUNT_ENV[i+1]}"; done
  for ((i = 0; i < ${#ACCOUNT_ENV_FROM[@]}; i += 2)); do export "${ACCOUNT_ENV_FROM[i]}=${!ACCOUNT_ENV_FROM[i+1]}"; done
  return 0
}

# agent_launch_prep <output file>: the launch of a rung of another agent (FEATURES § 6.2) from cli.py launch --nul:
# AGENT_CMD (env K=V … then the argv; never a shell string) and AGENT_STDIN (the prompt file). 1 = it cannot
# start, AGENT_FAULT = "<agent> unavailable (<reason>)" (an environment fault of kind agent). In 4.1 other agents
# run only with LOOPSTER_SANDBOX=off (§ 6.6 fails closed: repo/strict/process/container are not built for them yet).
agent_launch_prep() {
  local out="$1" pf="$1.prompt" lf="$1.launch" n i x stdin cwd; local -a envs=() argv=() extra=()
  AGENT_CMD=(); AGENT_STDIN=/dev/null; AGENT_FAULT=""
  rung_split "$RUNG" || { AGENT_FAULT="$R_AGENT unavailable (rung $RUNG: not built in or defined in agents.conf)"; return 1; }
  if [ "${LOOPSTER_SANDBOX:-off}" != off ]; then AGENT_FAULT="$R_AGENT unavailable (LOOPSTER_SANDBOX=$LOOPSTER_SANDBOX cannot run it yet)"; return 1; fi
  { cat "$PROMPT_FILE"; printf '%s' "$PAR_PROMPT$SKIP_PROMPT$BRIEF_PROMPT"; } >"$pf"
  for x in ${PAR_ENV[@]+"${PAR_ENV[@]}"} ${BRIEF_ENV[@]+"${BRIEF_ENV[@]}"}; do extra+=("--env=$x"); done
  [ -n "$SKIP_PROMPT" ] && extra+=("--env=LOOPSTER_STEP_ID=$next_step")
  [ "${LOOPSTER_KNOWLEDGE:-1}" = 0 ] && extra+=("--env=LOOPSTER_KNOWLEDGE=0")   # § 16.5
  for x in ${extra[@]+"${extra[@]}"}; do   # RENAME.md § 5: the same variables under their old names too, until 5.0
    case "$x" in --env=LOOPSTER_*=*) loopster_old_env "${x#--env=}"; [ "${#LOOPSTER_OLD_ENV[@]}" -gt 0 ] && extra+=("--env=${LOOPSTER_OLD_ENV[0]}") ;; esac
  done
  extra+=("--settings-dir=$out.settings")   # § 21.2: Gemini/Qwen effort file, removed after the attempt
  extra+=("--notes-file=$out.notes")        # S016b: the adapter's `effort: …` notes, logged below
  if ! python3 -B "$LOOPSTER_DIR/engine/agents/cli.py" launch --agent "$R_AGENT" --model="$R_MODEL" --effort="$R_EFFORT" \
      --prompt-file "$pf" --workdir "$PWD" --out "$out" ${extra[@]+"${extra[@]}"} --nul >"$lf" 2>/dev/null; then
    AGENT_FAULT="$R_AGENT unavailable ($(sed -n 's/.*"reason": *"\([^"]*\)".*/\1/p' "$lf" | head -n 1))"; rm -f "$lf" "$out.notes"; return 1
  fi
  { IFS= read -r -d '' stdin; IFS= read -r -d '' cwd; IFS= read -r -d '' n
    for ((i = 0; i < ${n:-0}; i++)); do IFS= read -r -d '' x; envs+=("$x"); done
    while IFS= read -r -d '' x; do argv+=("$x"); done; } <"$lf"
  rm -f "$lf"
  if [ -s "$out.notes" ]; then
    while IFS= read -r x; do [ -n "$x" ] && loop_log "effort: $next_step ${x#effort: }"; done <"$out.notes"
  fi
  rm -f "$out.notes"
  [ "${#argv[@]}" -gt 0 ] || { AGENT_FAULT="$R_AGENT unavailable (empty launch)"; return 1; }
  AGENT_CMD=("${argv[@]}"); [ "${#envs[@]}" -gt 0 ] && AGENT_CMD=(env "${envs[@]}" "${argv[@]}")
  [ -n "$stdin" ] && AGENT_STDIN="$stdin"
  return 0
}

# agent_limit <txt> <rc>: the attempt of another agent ended on that agent's usage limit (cli.py limit);
# AL_SECS = seconds to its reset (empty: unknown). AL_BILLING (kit 4.11): the provider whose credit or billing
# error ended the attempt (then the answer is never a limit hit: the step waits for the owner, not for a reset).
agent_limit() {
  local j; AL_SECS=""; AL_BILLING=""
  j="$(python3 -B "$LOOPSTER_DIR/engine/agents/cli.py" limit --agent "$R_AGENT" --txt "$1" --rc "$2" 2>/dev/null)" || return 1
  AL_SECS="$(printf '%s' "$j" | sed -n 's/.*"reset_secs": *\([0-9][0-9]*\).*/\1/p')"
  AL_BILLING="$(printf '%s' "$j" | sed -n 's/.*"billing": *"\([a-z0-9_-]*\)".*/\1/p')"
  printf '%s' "$j" | grep -q '"hit": *true'
}
# agent_sample <txt> <rc>: kit 4.11: keep the first failure of this API-key agent that matched no known pattern
# (masked, loopster/.state/agent-errors/<agent>.txt, never overwritten; cli.py sample skips limits and billing itself).
agent_sample() {
  local j
  j="$(python3 -B "$LOOPSTER_DIR/engine/agents/cli.py" sample --agent "$R_AGENT" --txt "$1" --loop "$LOOPSTER_DIR" --rc "$2" --json 2>/dev/null)" || return 0
  case "$j" in *'"kept": "'*) loop_log "agent error kept: $R_AGENT failed with text Loopster does not recognise; a masked copy is in loopster/.state/agent-errors/$R_AGENT.txt" ;; esac
  return 0
}

# ---- limit fallback (kit 4.1, FEATURES § 6.5) ----------------------------------------------------------------
# CLAUDE_WAIT_END > 0: Claude is in a usage-limit wait until then and LOOPSTER_LIMIT_FALLBACK is set. Before each
# attempt the runner asks engine/fallback.py whether the next step may run on the fallback rung; an ineligible
# step waits out the rest (claude_wait, the 3.x wait line), serial order kept. Empty LOOPSTER_LIMIT_FALLBACK: none
# of this runs (3.x).
CLAUDE_WAIT_END=0; CLAUDE_WAIT_OF=""; FALLBACK_ATTEMPT=0
fallback_ok() {
  [ -n "$LOOPSTER_LIMIT_FALLBACK" ] && [ "$HAVE_PY" = 1 ] && [ -f "$LOOPSTER_DIR/engine/fallback.py" ] || return 1
  python3 -B "$LOOPSTER_DIR/engine/fallback.py" eligible --loop-dir "$LOOPSTER_DIR" --step "$next_step" \
    --fallback "$LOOPSTER_LIMIT_FALLBACK" --planned "${PLANNED_RUNG:-$RUNG}" --ladder "$LOOPSTER_LADDER" \
    --max-rung "$LOOPSTER_LIMIT_FALLBACK_MAX_RUNG" --pin-re="$LOOPSTER_RUNG_TRIAL_PIN_RE" --sandbox "${LOOPSTER_SANDBOX:-off}" >/dev/null 2>&1
}
claude_wait() {
  local wait_s until_txt
  wait_s=$(( CLAUDE_WAIT_END - $(date +%s) ))
  if [ "$wait_s" -le 0 ]; then CLAUDE_WAIT_END=0; return 0; fi
  until_txt="$(date -u -d "@$CLAUDE_WAIT_END" '+%H:%M UTC' 2>/dev/null || date -u -r "$CLAUDE_WAIT_END" '+%H:%M UTC' 2>/dev/null || echo 'the reset')"
  loop_log "account usage limit reached; waiting $(( (wait_s + 59) / 60 )) min (until $until_txt), then retrying step ${next_step:-?} (wait ${CLAUDE_WAIT_OF:-1})."
  wait_state_set usage "$CLAUDE_WAIT_END" "usage limit"
  notify_wait usage_wait "$wait_s" "$CLAUDE_WAIT_END"
  while [ "$(date +%s)" -lt "$CLAUDE_WAIT_END" ]; do
    schedule_due
    { [ -f "$STOP_FILE" ] || [ "$stop_signal" -eq 1 ]; } && break
    sleep 15
  done
  wait_state_clear
  [ "$(date +%s)" -lt "$CLAUDE_WAIT_END" ] || CLAUDE_WAIT_END=0
}

# ---- attempt watchdog (kit 3.7, CONTROLS §§ 2.5, 3) ----------------------------------------------------
# Runs next to the worker. Every 2 s: an owner kill naming this attempt (`.state/owner_kill`: program, step
# and started match), the relative cap (WATCH_REL s), and every TOKEN_CAP_EVERY s the token cap (WATCH_TOK
# tokens so far, `metrics.py live`, the source of status.py's tokens so far). On a trigger it writes
# `.state/kill-reason` (`owner_kill <mode>` | `relative_cap` | `token_cap`) and kills the worker tree.
KILL_FILE="$STATE_DIR/owner_kill"; KILL_REASON_FILE="$STATE_DIR/kill-reason"
# Parallel steps (kit 4.1, FEATURES §§ 5.6–5.7): a parallel worker's subshell points these at its own files
# (loopster/.state/workers/w<n>…) and sets the log suffix; the serial path keeps the 3.x files and adds nothing.
CUR_FILE="$STATE_DIR/current"; TURN_STATE="$STATE_DIR/turn-budget"; GUARD_STATE="$STATE_DIR/guard.json"; WSFX=""; PAR_PROMPT=""; PAR_ENV=(); SKIP_PROMPT=""; SKIP_REC=()
BRIEF_PROMPT=""; BRIEF_ENV=(); BRIEF_REC=(); BRIEF_KEYS=""; BRIEF_OFF=""
WORKERS_DIR="$STATE_DIR/workers"; PAR_WIDS=""; PAR_HOLD_UNTIL=0; PAR_HOLD_LINE=""
# kit 4.2 (§ 14.5, LOOPSTER_PARALLEL > 1): the par step whose block clock runs during its dispatch hold (one at a time),
# the steps dispatched into their kept worktree next (PAR_REUSE), the probe of the last recorded handoff (PAR_PROBE)
PAR_CLK=""; PAR_CLK_UNTIL=0; PAR_CLK_T0=0; PAR_CLK_KIND=""; PAR_CLK_FAULT=""; PAR_CLK_REASON=""; PAR_CLK_PROBE=""
PAR_REUSE=""; PAR_PROBE=""
# kit 4.13 (CAPACITY.md § 4): the attempt's entry in the machine's register of running jobs; the last answer of
# capacity.py take; what the log said last; a first worker the machine policy refused; no worktree for lack of disk
CAP_JOB=""; TAKE_JOB=""; TAKE_TOTAL=""; TAKE_MORE=0; TAKE_REASON=""; TAKE_TEXT=""; TAKE_FLOOR=0
PAR_SAID=""; PAR_FULL=0; PAR_WAIT=0; PAR_DISK_UNTIL=0
KILL_NOTE_STEP=""; KILL_NOTE_REASON=""; WATCH_NOEST_LOGGED=0
is_ratio() { case "$1" in ''|*[!0-9.]*|*.*.*|.) return 1 ;; esac; awk -v v="$1" 'BEGIN { exit !(v + 0 > 0) }'; }
# watch_caps: the caps of the attempt about to start, from the values load_controls read and its estimate:
# WATCH_REL = max(floor, k × est_secs), never above the safety cap; WATCH_TOK = N × est_tokens (0 = off).
watch_caps() {
  WATCH_REL=0; WATCH_TOK=0; WATCH_REL_TXT=""
  [ "${ATTEMPT_FULL:-0}" = 1 ] && return 0   # kit 4.12.1: a full-test attempt with its own cap: neither cap stops it
  if is_ratio "$LOOPSTER_RELATIVE_CAP"; then
    if [ -n "${est_secs:-}" ] && [ "$est_secs" -gt 0 ] 2>/dev/null; then
      WATCH_REL="$(awk -v k="$LOOPSTER_RELATIVE_CAP" -v e="$est_secs" -v f="$(to_seconds "$LOOPSTER_RELATIVE_CAP_FLOOR")" -v c="$TIMEOUT_SECS" \
        'BEGIN { s = k * e; if (s < f + 0) s = f + 0; if (s > c + 0) s = c + 0; printf "%d", s }')"
      WATCH_REL_TXT="$LOOPSTER_RELATIVE_CAP × est ${est_secs}s, floor $LOOPSTER_RELATIVE_CAP_FLOOR"
    elif [ "$WATCH_NOEST_LOGGED" = 0 ]; then
      loop_log "relative cap: step ${next_step:-?} has no time estimate; the cap is off for its attempt"; WATCH_NOEST_LOGGED=1
    fi
  fi
  if is_ratio "$LOOPSTER_STEP_TOKEN_CAP"; then
    if [ "$HAVE_PY" = 1 ] && [ -n "${est_tokens:-}" ] && [ "$est_tokens" -gt 0 ] 2>/dev/null; then
      WATCH_TOK="$(awk -v n="$LOOPSTER_STEP_TOKEN_CAP" -v t="$est_tokens" 'BEGIN { printf "%d", n * t }')"
    elif [ "$WATCH_NOEST_LOGGED" = 0 ]; then
      loop_log "token cap: step ${next_step:-?} has no token estimate or no live token count (python3); the cap is off for its attempt"; WATCH_NOEST_LOGGED=1
    fi
  fi
  return 0
}
attempt_watchdog() { # <worker pid> <raw output file>
  local pid="$1" out="$2" now why="" line="" next_tok=$(( start + TOKEN_CAP_EVERY )) tok mode g_seen=""
  while sleep 2 && proc_alive "$pid"; do
    now=$(date +%s)
    [ "$g_seen" = ended ] || guard_watch
    if [ -f "$KILL_FILE" ] && [ "$(kv program "$KILL_FILE")" = "$program" ] && [ "$(kv step "$KILL_FILE")" = "$next_step" ] \
      && [ "$(kv started "$KILL_FILE")" = "$start" ]; then
      mode="$(kv mode "$KILL_FILE")"
      case "$mode" in
        retry|escalate|defer|stop) why="owner_kill $mode"; line="owner kill (mode $mode, by $(kv by "$KILL_FILE"))" ;;
        *) [ "$line" = "bad mode $mode" ] || loop_log "attempt watchdog: owner_kill with unknown mode '$mode' ignored"; line="bad mode $mode" ;;
      esac
    fi
    if [ -z "$why" ] && [ "$WATCH_REL" -gt 0 ] && [ $(( now - start )) -ge "$WATCH_REL" ]; then
      why=relative_cap; line="relative cap ${WATCH_REL}s reached ($WATCH_REL_TXT)"
    fi
    if [ -z "$why" ] && [ "$WATCH_TOK" -gt 0 ] && [ "$now" -ge "$next_tok" ]; then
      next_tok=$(( now + TOKEN_CAP_EVERY ))
      read -r tok _ <<<"$(python3 "$LOOPSTER_DIR/metrics.py" live "$out" 2>/dev/null)"
      case "$tok" in ''|*[!0-9]*) tok=0 ;; esac
      [ "$tok" -ge "$WATCH_TOK" ] && { why=token_cap; line="token cap $WATCH_TOK reached ($tok tokens so far)"; }
    fi
    if [ -n "$why" ]; then
      printf '%s\n' "$why" >"$KILL_REASON_FILE.tmp" && mv -f "$KILL_REASON_FILE.tmp" "$KILL_REASON_FILE"
      loop_log "attempt watchdog: $line; killing step ${next_step:-?} (worker $pid and its processes)$WSFX"
      kill_tree "$pid"
      return 0
    fi
  done
  return 0
}
# guard_watch (in attempt_watchdog, kit 4.7 FEATURES § 18.2): once per attempt, `loop guard: <id> looping (…)` when the
# guard state turns looping and `loop guard: <id> ending the attempt (…)` when the hook ends the session; both
# send the `looping` event. g_seen is the caller's local (looping|ended).
guard_watch() {
  [ "$LOOPSTER_GUARD" = 1 ] && [ -f "$GUARD_STATE" ] || return 0
  local kind="" gl
  if [ -z "$g_seen" ] && grep -q '"looping":true' "$GUARD_STATE" 2>/dev/null; then kind=looping; fi
  grep -q '"stop":"ended"' "$GUARD_STATE" 2>/dev/null && kind=ended
  [ -n "$kind" ] || return 0
  if [ "$kind" = ended ] && [ -z "$g_seen" ]; then
    gl="$(python3 -B "$LOOPSTER_DIR/engine/guard.py" line looping --state "$GUARD_STATE" --step "${next_step:-?}" 2>/dev/null </dev/null)"
    [ -n "$gl" ] && loop_log "$gl$WSFX"
  fi
  gl="$(python3 -B "$LOOPSTER_DIR/engine/guard.py" line "$kind" --state "$GUARD_STATE" --step "${next_step:-?}" 2>/dev/null </dev/null)"
  [ -n "$gl" ] || return 0
  loop_log "$gl$WSFX"; g_seen="$kind"
  notify_event looping "${next_step:-}" "" "${gl#repeat guard: }"
}
kill_reason_text() { # <kill-reason> -> the resume note's reason
  case "$1" in
    "owner_kill "*) echo "killed by the owner (mode ${1#owner_kill })" ;;
    relative_cap) echo "killed at the relative cap (k × the step's expected time)" ;;
    token_cap) echo "killed at the token cap (N × the step's expected tokens)" ;;
    *) echo "killed ($1)" ;;
  esac
}

# Program briefs (kit 4.2, FEATURES § 15.2–15.3). brief_prepare runs before every attempt (serial, and each
# parallel dispatch). A program without a `Brief:` line in its TASKS header gets nothing: no Python call, file,
# log line, prompt text or metrics field (4.1 byte for byte). Otherwise BRIEF_REC=(brief=on|stale|off); on and
# stale also set BRIEF_ENV (LOOPSTER_BRIEF_FILE, LOOPSTER_BRIEF_TOPIC) and BRIEF_PROMPT, and loopster/.state/brief-stale
# holds the stale report (removed when fresh). A brief is not a safety feature: it never makes the runner wait.
# Knowledge files (§ 16.4–16.5): brief.py stale also reports the stale knowledge entries the step's topic and the
# shared part point to (a second block of the report; the log line lists them as <file>#<anchor> after the source
# keys); LOOPSTER_KNOWLEDGE=0 passes --no-knowledge.
brief_off() { # <reason|empty>: brief off for this attempt; `brief: off (<reason>)` once per program and reason
  BRIEF_REC=("brief=off"); rm -f "$STATE_DIR/brief-stale"
  [ -n "$1" ] || return 0
  case "$BRIEF_OFF" in *"|$program:$1|"*) ;; *) loop_log "brief: off ($1)"; BRIEF_OFF="$BRIEF_OFF|$program:$1|" ;; esac
}
brief_prepare() {
  local f js rc state topic keys
  BRIEF_PROMPT=""; BRIEF_ENV=(); BRIEF_REC=()
  f="$(brief_of "$TASKS_FILE")"
  [ -n "$f" ] || return 0
  [ "${LOOPSTER_BRIEF:-1}" = 0 ] && { brief_off ""; return 0; }
  [ -f "$REPO_ROOT/$f" ] || { brief_off "missing $f"; return 0; }
  if ! command -v python3 >/dev/null 2>&1 || [ ! -f "$LOOPSTER_DIR/engine/brief.py" ]; then brief_off "needs python3 and loopster/engine/brief.py"; return 0; fi
  local nok=""; [ "${LOOPSTER_KNOWLEDGE:-1}" = 0 ] && nok=--no-knowledge
  js="$(python3 -B "$LOOPSTER_DIR/engine/brief.py" stale --repo "$REPO_ROOT" --brief "$REPO_ROOT/$f" ${next_step:+--step "$next_step"} \
    --write "$STATE_DIR/brief-stale" --json $nok 2>/dev/null 6>&- 9>&-)"; rc=$?
  case "$rc" in
    0) state=on ;;
    1) state=stale ;;
    3) brief_off "$f missing or not a brief"; return 0 ;;
    *) brief_off "brief.py stale failed (exit $rc)"; return 0 ;;
  esac
  topic="$(printf '%s\n' "$js" | json_field topic)"; [ "$topic" = null ] && topic=""
  if [ "$state" = stale ]; then
    keys="$( { printf '%s\n' "$js" | grep -o '"key": *"[^"]*"' | sed 's/.*"\([^"]*\)"$/\1/'
      printf '%s\n' "$js" | grep -o '"anchor": *"[^"]*", *"file": *"[^"]*"' | sed 's/^"anchor": *"\([^"]*\)", *"file": *"\([^"]*\)"$/\2#\1/'
    } | paste -sd ',' - | sed 's/,/, /g')"
    [ "$BRIEF_KEYS" = "$program:$keys" ] || loop_log "brief: stale ${next_step:-?} ($keys)$WSFX"
    BRIEF_KEYS="$program:$keys"
  else
    [ -n "$BRIEF_KEYS" ] && loop_log "brief: fresh ${next_step:-?}$WSFX"
    BRIEF_KEYS=""
  fi
  BRIEF_REC=("brief=$state")
  BRIEF_ENV=("LOOPSTER_BRIEF_FILE=$f" "LOOPSTER_BRIEF_TOPIC=$topic")
  BRIEF_PROMPT="$(printf '\n\nBrief mode: this program has a brief (%s). In procedure step 2, run `python3 -B loopster/engine/brief.py topic <step id>` instead of reading loopster/RULES.md and the TASKS header in full; in step 7 its output replaces the Context loading reads.\n' "$f")"
}

# Tests level (kit 4.7, OWNER-UX § 6n). tests_prepare runs right after brief_prepare before every attempt (serial,
# and each parallel dispatch): engine/testlevel.py resolves the step's level (an owner override of the step, its
# topic or the program from loopster/.state/controls.json (§ 6n.1), else its {tests:…} tag, else LOOPSTER_TESTS_AT_REVIEW for a review or release step, else LOOPSTER_TESTS); the worker gets it in its environment
# (LOOPSTER_TESTS_LEVEL) and as one prompt line, carried on BRIEF_ENV and BRIEF_PROMPT. Without python3: LOOPSTER_TESTS.
# attempt_cap (kit 4.12.1, FULL-TEST-CAP.md § 3): the safety cap of the attempt about to start, right
# after tests_prepare (serial and each parallel dispatch): LOOPSTER_FULL_TEST_TIMEOUT when the step's level is full
# and the setting is longer than ITERATION_TIMEOUT; else ITERATION_TIMEOUT (TIMEOUT_SECS stays the plain value).
attempt_cap() {
  local s
  ATTEMPT_CAP="$ITERATION_TIMEOUT"; ATTEMPT_CAP_SECS="$TIMEOUT_SECS"; ATTEMPT_FULL=0
  [ "${TESTS_LEVEL:-}" = full ] && [ -n "${LOOPSTER_FULL_TEST_TIMEOUT:-}" ] || return 0
  s="$(to_seconds "$LOOPSTER_FULL_TEST_TIMEOUT" 2>/dev/null)"; case "$s" in ''|*[!0-9]*) s=0 ;; esac
  case "$TIMEOUT_SECS" in ''|*[!0-9]*) return 0 ;; esac
  [ "$s" -gt "$TIMEOUT_SECS" ] || return 0
  ATTEMPT_CAP="$LOOPSTER_FULL_TEST_TIMEOUT"; ATTEMPT_CAP_SECS="$s"; ATTEMPT_FULL=1
  loop_log "full-test step ${next_step:-?}: safety cap $ATTEMPT_CAP (LOOPSTER_FULL_TEST_TIMEOUT)$WSFX"
}
tests_prepare() {
  local out=""
  TESTS_LEVEL="${LOOPSTER_TESTS:-smart}"; TESTS_FROM=LOOPSTER_TESTS
  if [ "$HAVE_PY" = 1 ] && [ -f "$LOOPSTER_DIR/engine/testlevel.py" ] && [ -n "${next_step:-}" ]; then
    out="$(python3 -B "$LOOPSTER_DIR/engine/testlevel.py" level --tasks "$TASKS_FILE" --step "$next_step" \
      --loop "$LOOPSTER_DIR" ${program:+--program "$program"} --setting "${LOOPSTER_TESTS:-smart}" --at-review "${LOOPSTER_TESTS_AT_REVIEW:-full}" 2>/dev/null 6>&- 9>&-)"
    case "$out" in *" "*) TESTS_LEVEL="${out%% *}"; TESTS_FROM="${out#* }" ;; esac
  fi
  BRIEF_ENV+=("LOOPSTER_TESTS_LEVEL=$TESTS_LEVEL")
  BRIEF_PROMPT="$BRIEF_PROMPT$(printf '\n\nTests for this step: %s (set by %s). loopster/PROMPT.md § "Tests level" says what each level runs.\n' "$TESTS_LEVEL" "$TESTS_FROM")"
  # kit 4.7 (FEATURES § 18.1 "The proposer"): LOOPSTER_PITFALLS_PROPOSE=1 gives a review step one prompt line
  if [ "${LOOPSTER_PITFALLS_PROPOSE:-0}" = 1 ] && [ "${LOOPSTER_PITFALLS:-on}" != off ] && [ "$HAVE_PY" = 1 ] \
     && [ -f "$LOOPSTER_DIR/engine/pitfalls.py" ] && [ -n "${next_step:-}" ]; then
    out="$(python3 -B "$LOOPSTER_DIR/engine/pitfalls.py" prompt --tasks "$TASKS_FILE" --step "$next_step" 2>/dev/null </dev/null 6>&- 9>&-)"
    [ -z "$out" ] || BRIEF_PROMPT="$BRIEF_PROMPT$(printf '\n\n%s\n' "$out")"
  fi
  # kit 4.7 (FEATURES § 18.2 "The runner"): the retry of a step whose newest attempt was looping gets one line
  if [ "$LOOPSTER_GUARD" = 1 ] && [ "$HAVE_PY" = 1 ] && [ -f "$LOOPSTER_DIR/engine/guard.py" ] && [ -n "${next_step:-}" ] \
     && grep -q '"guard_looping":1' "$LOOPSTER_DIR/metrics.jsonl" 2>/dev/null; then
    out="$(python3 -B "$LOOPSTER_DIR/engine/guard.py" prompt --state "$GUARD_STATE" --metrics "$LOOPSTER_DIR/metrics.jsonl" \
      --program "${program:-}" --step "$next_step" 2>/dev/null </dev/null 6>&- 9>&-)"
    [ -z "$out" ] || BRIEF_PROMPT="$BRIEF_PROMPT$(printf '\n\n%s\n' "$out")"
  fi
}

# The attempt record (FEATURES § 20.1): the account label (§ 20.3) and the person (§ 20.4) every metrics line counts
# for, passed as record pairs; metrics.py record fills agent, provider, model, model_id and effort itself.
ATTEMPT_ACCOUNT=default; ATTEMPT_ACTOR=unknown
# attempt_actor: ATTEMPT_ACTOR = the active program's `Queued-by:` (§ 20.4; header lines only, cheap), else unknown.
attempt_actor() {
  local a
  a="$(head -n 40 "$TASKS_FILE" 2>/dev/null | sed -n '/^## /q;s/^Queued-by:[[:space:]]*\([A-Za-z0-9_.:@-]\{1,64\}\)[[:space:]]*$/\1/p' | head -n 1)"
  ATTEMPT_ACTOR="${a:-unknown}"
}

# record_attempt <outcome> [extra k=v …]: one line in loopster/metrics.jsonl (python3 only).
record_attempt() {
  [ "$HAVE_PY" = 1 ] || return 0
  local outcome="$1" k_cont LOOPSTER_SANDBOX_REC=""; shift
  attempt_actor
  [ "${LOOPSTER_SANDBOX:-off}" = off ] || LOOPSTER_SANDBOX_REC="sandbox=$LOOPSTER_SANDBOX"
  local r_model="${RUNG%%-*}" r_effort="${RUNG#*-}"; local -a a_rec=() g_rec=()
  case "$RUNG" in *:*) rung_split "$RUNG"; r_model="$R_MODEL"; r_effort="$R_EFFORT"; a_rec+=("agent=$R_AGENT") ;; esac
  [ "${FALLBACK_ATTEMPT:-0}" = 1 ] && a_rec+=("fallback=1")
  [ -n "${TIER:-}" ] && a_rec+=("tier=$TIER")   # kit 4.8 (§ 21.1): tier-tagged steps only
  if [ "${TRIAL_ARM:-off}" = shifted ] && [ "$(trial_vendor_rung | cut -d' ' -f1)" = "$RUNG" ]; then a_rec+=("trial=vendor"); fi   # § 21.5
  # continues = the step's continue count before this attempt (loopster/.state/attempts, 5th value)
  read -r _ _ _ _ k_cont <<<"$(attempt_get "$program" "${next_step:-?}")"
  # loop guard (FEATURES § 18.3): its four fields, only when it fired in this attempt (state written since start)
  if [ -n "${GUARD_STATE:-}" ] && [ -f "$GUARD_STATE" ] && grep -q '"trigger":"' "$GUARD_STATE" 2>/dev/null; then
    mapfile -t g_rec < <(python3 -B "$LOOPSTER_DIR/engine/guard.py" summary --state "$GUARD_STATE" --since "${start:-0}" 2>/dev/null </dev/null)
  fi
  python3 "$LOOPSTER_DIR/metrics.py" record "$LOOPSTER_DIR" "${info:--}" \
    "program=$program" "step=${next_step:-?}" "rung=$RUNG" "base_rung=$BASE_RUNG" "model=$r_model" "effort=$r_effort" \
    "attempt=$ATTEMPT" "resumed=${resume_used:-0}" "rc=$rc" "started=$start" "ended=$(date +%s)" "secs=$elapsed" \
    "est_secs=${est_secs:-}" "est_tokens=${est_tokens:-}" "est_source=${est_src:-}" "outcome=$outcome" "continues=${k_cont:-0}" \
    "tag_rung=$BASE_RUNG" "trial_arm=${TRIAL_ARM:-off}" "account=$ATTEMPT_ACCOUNT" "actor=$ATTEMPT_ACTOR" ${LOOPSTER_SANDBOX_REC:+"$LOOPSTER_SANDBOX_REC"} ${a_rec[@]+"${a_rec[@]}"} \
    ${SKIP_REC[@]+"${SKIP_REC[@]}"} ${RET_REC[@]+"${RET_REC[@]}"} ${BRIEF_REC[@]+"${BRIEF_REC[@]}"} \
    ${TESTS_LEVEL:+"tests=$TESTS_LEVEL"} ${TESTS_FROM:+"tests_from=$TESTS_FROM"} ${g_rec[@]+"${g_rec[@]}"} "$@" 2>/dev/null || true
  [ "${REC_NOTIFY:-1}" = 0 ] || notify_after_attempt "$outcome"
  pitfalls_after_attempt
}

# pitfalls_after_attempt (4.7 S016, FEATURES § 18.1 "The runner"): after every attempt that ends, once its metrics
# line is recorded (parallel: after the merge, on the main tree), engine/pitfalls.py mines it (no model call) and
# prints the rows to relay: `log<TAB>line`, `event<TAB>name<TAB>detail`, `file<TAB>path`, `msg<TAB>message`. The
# runner logs, notifies and commits exactly the files it names (facts.md, the owner queue). The miner leaves a
# facts.md with someone else's uncommitted change alone. An error or a run over 5 s: one `pitfalls: …; skipped`
# line per program. LOOPSTER_PITFALLS=off: never called.
PIT_ERR_PROG=""; PIT_DIRTY_PROG=""
pitfalls_after_attempt() {
  [ "${LOOPSTER_PITFALLS:-on}" = off ] && return 0
  [ "$HAVE_PY" = 1 ] && [ -f "$LOOPSTER_DIR/engine/pitfalls.py" ] || return 0
  local out err rc=0 kind a b msg="" ; local -a files=()
  err="$STATE_DIR/pitfalls.err"
  out="$(cd "$REPO_ROOT" && if [ -n "$TIMEOUT_BIN" ]; then "$TIMEOUT_BIN" 60 python3 -B "$LOOPSTER_DIR/engine/pitfalls.py" apply \
      --runner --program "${program:-?}" --step "${next_step:-?}" --queue "$LOOPSTER_OWNER_QUEUE" --repo "$REPO_ROOT"
    else python3 -B "$LOOPSTER_DIR/engine/pitfalls.py" apply --runner --program "${program:-?}" --step "${next_step:-?}" \
      --queue "$LOOPSTER_OWNER_QUEUE" --repo "$REPO_ROOT"; fi 2>"$err" </dev/null 6>&- 9>&-)" || rc=$?
  if [ "$rc" != 0 ]; then
    a="$(head -n 1 "$err" 2>/dev/null)"; a="${a#pitfalls.py: }"; [ "$rc" = 124 ] && a="no answer in 60 s"
    [ "$PIT_ERR_PROG" = "${program:-}" ] || loop_log "pitfalls: ${a:-exit $rc}; skipped"
    PIT_ERR_PROG="${program:-}"; rm -f "$err"; return 0
  fi
  rm -f "$err"
  while IFS=$'\t' read -r kind a b; do
    case "$kind" in
      log) case "$a" in
             "pitfalls: "*"; skipped") [ "$PIT_ERR_PROG" = "${program:-}" ] && continue; PIT_ERR_PROG="${program:-}" ;;
             "pitfalls: "*) [ "$PIT_DIRTY_PROG" = "${program:-}" ] && continue; PIT_DIRTY_PROG="${program:-}" ;;
           esac
           loop_log "$a" ;;
      event) notify_event "$a" "${next_step:-}" "" "$b" ;;
      file) files+=("$a") ;;
      msg) msg="$a" ;;
    esac
  done <<<"$out"
  if [ "${#files[@]}" -gt 0 ]; then
    runner_commit_begin "$msg" "${files[@]}"
    if loop_commit "$msg" "${files[@]}"; then runner_commit_end
    else loop_log "pitfalls: could not commit ${files[*]}; they stay in the working tree (the next start commits them)"; fi
  fi
  [ "${LOOPSTER_NOTIFY:-off}" = on ] && NOTIFY_OQ_LINES="$(owner_queue_lines)"
  return 0
}

# Notifications (kit 4.1, FEATURES § 7.4): with LOOPSTER_NOTIFY=on an event goes to loopster/engine/notify.py in a
# detached background process (double fork: no job of this shell, `$!` unchanged, 60 s timeout, output to
# /dev/null, the lock fd closed). The runner never waits for it and ignores its status; off = no call at all.
notify_bg() { # <notify.py arguments…>
  [ "${LOOPSTER_NOTIFY:-off}" = on ] && [ "$HAVE_PY" = 1 ] && [ -f "$LOOPSTER_DIR/engine/notify.py" ] || return 0
  ( ( if [ -n "$TIMEOUT_BIN" ]; then exec "$TIMEOUT_BIN" 60 python3 -B "$LOOPSTER_DIR/engine/notify.py" --loop "$LOOPSTER_DIR" "$@"
      else exec python3 -B "$LOOPSTER_DIR/engine/notify.py" --loop "$LOOPSTER_DIR" "$@"; fi ) </dev/null >/dev/null 2>&1 9>&- & ) 2>/dev/null
  return 0
}
notify_event() { # <event> [<step>] [<until epoch>] [<detail line>]
  NOTIFY_SENT=1
  notify_bg emit --event "$1" --program "${program:-}" ${2:+--step "$2"} ${3:+--until "$3"} ${4:+--detail "$4"}
}
notify_wait() { # <event> <wait seconds> <until epoch>: usage waits of 30 minutes or more only (FEATURES § 7.2)
  [ "$1" = usage_wait ] && [ "${2:-0}" -lt 1800 ] && return 0
  notify_event "$1" "${next_step:-}" "$3"
}
# OWNER-UX § 6d.3 (kit 4.7): once a day (engine/signin.py keeps its clock in loopster/.state/signin.json and runs only
# `claude auth status`, never a model), warn 3 days before the Claude Code sign-in expires: `sign-in expiring:` log
# line, one committed owner-queue line and the signin_expiring event; the web banner reads the state file.
signin_daily() {
  [ "${SIGNIN_CHECK:-1}" = 1 ] && [ "$HAVE_PY" = 1 ] && [ -f "$LOOPSTER_DIR/engine/signin.py" ] || return 0
  local out what q
  if [ -n "$TIMEOUT_BIN" ]; then out="$("$TIMEOUT_BIN" 60 python3 -B "$LOOPSTER_DIR/engine/signin.py" daily --loop "$LOOPSTER_DIR" --claude "$CLAUDE_BIN" --program "${program:-}" </dev/null 2>/dev/null)"
  else out="$(python3 -B "$LOOPSTER_DIR/engine/signin.py" daily --loop "$LOOPSTER_DIR" --claude "$CLAUDE_BIN" --program "${program:-}" </dev/null 2>/dev/null)"; fi
  [ -n "$out" ] || return 0
  what="$(printf '%s\n' "$out" | sed -n '2s/^- [0-9-]* · \([^·]*\) · .*/\1/p' | sed 's/ $//')"
  q="$(printf '%s\n' "$out" | sed -n 2p)"
  loop_log "sign-in expiring: ${what:-Claude Code sign-in ends soon}; run claude setup-token (unattended machines) or claude, then /login"
  if [ -n "$q" ] && ! grep -qF "$q" "$REPO_ROOT/$LOOPSTER_OWNER_QUEUE" 2>/dev/null; then
    runner_commit_begin "chore(loopster): sign-in expiring" "$LOOPSTER_OWNER_QUEUE"
    if owner_queue_add "$q"; then
      if loop_commit "chore(loopster): sign-in expiring" "$LOOPSTER_OWNER_QUEUE"; then runner_commit_end
      else loop_log "could not commit the owner queue $LOOPSTER_OWNER_QUEUE; it stays in the working tree"; fi
    else runner_commit_end; loop_log "could not write the owner queue $LOOPSTER_OWNER_QUEUE"; fi
  fi
  notify_event signin_expiring "" "" "$what"
}
owner_queue_lines() { local n; n="$(grep -c '' "$REPO_ROOT/$LOOPSTER_OWNER_QUEUE" 2>/dev/null)" || n=0; echo "${n:-0}"; }
# notify_after_attempt <outcome>: the attempt's own event (step done, merge conflict, verify failed), a line
# added to the owner queue since the last check, else a flush so quiet hours and digests end without an event.
notify_after_attempt() {
  [ "${LOOPSTER_NOTIFY:-off}" = on ] || return 0
  NOTIFY_SENT=0
  case "$1" in
    done) notify_event step_done "${next_step:-}" ;;
    merge_conflict|verify_failed) notify_event "$1" "${next_step:-}" ;;
  esac
  local n; n="$(owner_queue_lines)"
  if [ "$n" -gt "${NOTIFY_OQ_LINES:-0}" ]; then
    notify_event owner_queue "${next_step:-}" "" "$(tail -n 1 "$REPO_ROOT/$LOOPSTER_OWNER_QUEUE" 2>/dev/null)"
  fi
  NOTIFY_OQ_LINES="$n"
  [ "$NOTIFY_SENT" = 1 ] || notify_bg flush
}

# stop_check: a graceful stop was requested (loopster/start.sh --stop or a signal) -> stop now.
# The flag is left in place; only a plain loopster/start.sh clears it.
stop_check() {
  if [ -f "$STOP_FILE" ]; then
    loop_log "stop requested by stop flag: stopping after the finished step${1:+ ($1)}; loopster/start.sh clears the flag."
    loop_log "=== Loopster end ==="
    exit 7
  fi
  if [ "$stop_signal" -eq 1 ]; then
    loop_log "stop requested by signal: stopping after the finished step${1:+ ($1)}."
    loop_log "=== Loopster end ==="
    exit 7
  fi
}

# upgrade_check (kit 3.7, CONTROLS §§ 2.4, 4): between attempts, no worker alive. `.state/owner_upgrade`
# with at=step hands over now; at=program only when the active program has no unchecked step left (before
# advance_program archives it or finds nothing queued). Hand-over: log, `.state/upgrade-pending` (from, to,
# t, at, program, queue, runner), the request removed, a copy of loopster/upgrade_helper.sh started detached
# (install.sh overwrites the script itself; setsid + nohup survive start.sh killing this tmux session; fds
# 6-9 closed so it never holds the loop lock), then exit 9. No stop flag is set.
UPGRADE_REQ="$STATE_DIR/owner_upgrade"
upgrade_check() {
  [ -f "$UPGRADE_REQ" ] || return 0
  local at from to helper="$LOOPSTER_DIR/upgrade_helper.sh" run="$STATE_DIR/upgrade_helper.run.sh"
  at="$(sed -n 's/^at=//p' "$UPGRADE_REQ" 2>/dev/null | tail -n 1)"
  case "$at" in
    step) ;;
    program) [ "$(unchecked_in "$TASKS_FILE")" -eq 0 ] || return 0 ;;
    *) loop_log "upgrade request ignored and removed: at='$at' (step or program)"; rm -f "$UPGRADE_REQ"; return 0 ;;
  esac
  from="$(head -n 1 "$LOOPSTER_DIR/KIT_VERSION" 2>/dev/null | tr -d '[:space:]')"; from="${from:-unknown}"
  to="$(head -n 1 "$(loop_kit_home)/VERSION" 2>/dev/null | tr -d '[:space:]')"; to="${to:-unknown}"
  if [ ! -f "$helper" ]; then
    loop_log "upgrade requested at $at boundary, but loopster/upgrade_helper.sh is missing; request removed (run $(loop_kit_home)/install.sh by hand while the runner is stopped)"
    rm -f "$UPGRADE_REQ"; return 0
  fi
  loop_log "upgrade requested at $at boundary: $from -> $to; handing over to the upgrade helper"
  printf 'from=%s\nto=%s\nt=%s\nat=%s\nprogram=%s\nqueue=%s\nrunner=%s\n' "$from" "$to" "$(date +%s)" "$at" \
    "$(program_slug "$TASKS_FILE" 2>/dev/null)" "$LOOPSTER_OWNER_QUEUE" "$$" >"$UPGRADE_PENDING.tmp" \
    && mv -f "$UPGRADE_PENDING.tmp" "$UPGRADE_PENDING"
  rm -f "$UPGRADE_REQ"
  if ! cp "$helper" "$run" || ! chmod +x "$run"; then
    loop_log "upgrade: could not copy the helper to $run; not upgrading, carrying on"
    rm -f "$UPGRADE_PENDING"; return 0
  fi
  if command -v setsid >/dev/null 2>&1; then
    setsid nohup bash "$run" "$REPO_ROOT" "$$" </dev/null >>"$LOG_FILE" 2>&1 6>&- 7>&- 8>&- 9>&- &
  elif command -v perl >/dev/null 2>&1; then
    nohup perl -e 'setpgrp; exec @ARGV' bash "$run" "$REPO_ROOT" "$$" </dev/null >>"$LOG_FILE" 2>&1 6>&- 7>&- 8>&- 9>&- &
  else
    nohup bash "$run" "$REPO_ROOT" "$$" </dev/null >>"$LOG_FILE" 2>&1 6>&- 7>&- 8>&- 9>&- &
  fi
  wait_state_clear
  loop_log "upgrade: runner exits (code 9) for the upgrade; the helper restarts it"
  loop_log "=== Loopster end ==="
  exit 9
}

# ---- owner holds and run windows (kit 3.7, CONTROLS §§ 1.5, 2.2) ----------------------------------
# .state/wait (kind, until epoch or 0, reason, since) tells status.py, the dashboard and the page what the
# runner waits for; it is removed when the wait ends. `since` is kept while the kind stays the same.
WAIT_FILE="$STATE_DIR/wait"; HOLD_FILE="$STATE_DIR/owner_hold"
GATE_SIG=""; GATE_ERR=""; GATE_KIND=""; GATE_UNTIL=0; GATE_REASON=""; GATE_LINE=""
wait_state_set() { # <kind> <until epoch|0> <reason>
  local since=""
  [ "$(kv kind "$WAIT_FILE")" = "$1" ] && since="$(kv since "$WAIT_FILE")"
  printf 'kind=%s\nuntil=%s\nreason=%s\nsince=%s\n' "$1" "$2" "$3" "${since:-$(date +%s)}" >"$WAIT_FILE.tmp" \
    && mv -f "$WAIT_FILE.tmp" "$WAIT_FILE"
}
wait_state_clear() { rm -f "$WAIT_FILE"; }
gate_err_once() { [ "$GATE_ERR" = "$1" ] || loop_log "$1"; GATE_ERR="$1"; }
# window_start: sets WIN_NX to 0 when a new attempt may start now (inside a run window, or none set), else to
# the epoch of the next window start (controls.py window-next). Fails open, with one log line, when it cannot
# tell. Not run in $(…): its log line would land in the value and GATE_ERR would not stick.
window_start() {
  local out rc
  WIN_NX=0
  [ -n "$LOOPSTER_RUN_WINDOWS" ] || return 0
  if [ "$HAVE_CONTROLS" != 1 ]; then gate_err_once "run windows set but python3 or loopster/controls.py missing; windows ignored"; return 0; fi
  out="$(python3 -B "$LOOPSTER_DIR/controls.py" --loop-dir "$LOOPSTER_DIR" window-next --windows "$LOOPSTER_RUN_WINDOWS" --tz "$LOOPSTER_RUN_TZ" 2>&1 9>&-)"; rc=$?
  case "$out" in ''|*[!0-9]*) [ "$rc" -eq 0 ] && rc=1 ;; esac
  if [ "$rc" -ne 0 ]; then gate_err_once "run windows ignored: $(printf '%s' "$out" | head -c 200 | tr '\n' ' ')"; return 0; fi
  WIN_NX="$out"
}
# ---- budget guards (kit 3.7, CONTROLS § 2.2 checks 4-6) ------------------------------------------------
# Program token / cost budget, rolling 24-hour token / cost cap (loopster/metrics.jsonl, archives included) and
# the plan-usage guard (plan-usage.json, ignored with one warning per stale or missing spell), decided by
# `metrics.py guard`. A trip adds one owner-queue line (de-duplicated by .state/guard-tripped, key=) and
# the runner waits (kind budget or guard) until the condition clears or the owner raises or clears the limit.
GUARD_FILE="$STATE_DIR/guard-tripped"; GUARD_WARN=""
plan_usage_file() { loop_config_get LOOPSTER_PLAN_USAGE "$(loop_kit_home)/plan-usage.json" | tr -d '\n'; }
guard_clear() {
  [ -f "$GUARD_FILE" ] || return 0
  loop_log "guard: $(kv key "$GUARD_FILE") cleared; resuming"
  rm -f "$GUARD_FILE"
}
guard_trip() { # <key> <reason> <until epoch|0>
  [ "$(kv key "$GUARD_FILE")" = "$1" ] && return 0
  local msg="chore(loopster): guard $1 tripped" meanwhile="the runner holds before the next step"
  [ "$3" -gt 0 ] && meanwhile="$meanwhile until $(utc_of "$3")"
  printf 'key=%s\nt=%s\nreason=%s\n' "$1" "$(date +%s)" "$2" >"$GUARD_FILE.tmp" && mv -f "$GUARD_FILE.tmp" "$GUARD_FILE"
  runner_commit_begin "$msg" "$LOOPSTER_OWNER_QUEUE"
  local how="raise or clear $1 (loopster/controls.py set|unset $1, or the web page)"
  case "$1" in policy:*) how="raise or clear the machine policy's ${1#policy:} (loopster/controls.py policy set|unset ${1#policy:}, or the web page)" ;; esac
  owner_queue_add "- $(date -u +%Y-%m-%d) · $2 · $program · owner: $how to resume · meanwhile: $meanwhile" \
    || loop_log "could not write the owner queue $LOOPSTER_OWNER_QUEUE"
  if loop_commit "$msg" "$LOOPSTER_OWNER_QUEUE"; then runner_commit_end
  else loop_log "could not commit the guard owner-queue line; it stays in the working tree (the next start commits it)"; fi
}
# budget_guard: 0 = no guard tripped (or none set); 1 = GATE_* set (kind budget or guard).
budget_guard() {
  local k on=0 out line wc="" wt="" hit="" kind until key reason gw="$LOOPSTER_GUARD_WEEKLY" g5="$LOOPSTER_GUARD_5H" gws="" g5s=""
  # the machine policy's plan_guard (CONTROLS § 5): the stricter (lower non-zero) threshold of policy and platform
  if [ "$POL_WEEKLY" != 0 ] && [ "$(pct_stricter "$gw" "$POL_WEEKLY")" = b ]; then gw="$POL_WEEKLY"; gws=1; fi
  if [ "$POL_5H" != 0 ] && [ "$(pct_stricter "$g5" "$POL_5H")" = b ]; then g5="$POL_5H"; g5s=1; fi
  for k in LOOPSTER_PROGRAM_TOKEN_BUDGET LOOPSTER_PROGRAM_COST_BUDGET LOOPSTER_DAY_TOKEN_CAP LOOPSTER_DAY_COST_CAP gw g5; do
    case "${!k:-0}" in ''|0|0.0|0.00) ;; *) on=1 ;; esac
  done
  if [ "$on" = 0 ]; then GUARD_WARN=""; guard_clear; return 0; fi
  if [ "$HAVE_PY" != 1 ]; then gate_err_once "budget guards set but python3 or loopster/metrics.py missing; guards ignored"; return 0; fi
  out="$(python3 -B "$LOOPSTER_DIR/metrics.py" guard "$LOOPSTER_DIR" "$program" \
    "LOOPSTER_PROGRAM_TOKEN_BUDGET=$LOOPSTER_PROGRAM_TOKEN_BUDGET" "LOOPSTER_PROGRAM_COST_BUDGET=$LOOPSTER_PROGRAM_COST_BUDGET" \
    "LOOPSTER_DAY_TOKEN_CAP=$LOOPSTER_DAY_TOKEN_CAP" "LOOPSTER_DAY_COST_CAP=$LOOPSTER_DAY_COST_CAP" "LOOPSTER_GUARD_WEEKLY=$gw" \
    "LOOPSTER_GUARD_5H=$g5" "LOOPSTER_GUARD_MAX_AGE=$LOOPSTER_GUARD_MAX_AGE" "usage=$(plan_usage_file)" 2>&1 9>&-)" \
    || { gate_err_once "budget guards ignored: $(printf '%s' "$out" | tail -n 1 | head -c 200)"; return 0; }
  while IFS= read -r line; do
    case "$line" in
      "warn "*) line="${line#warn }"; wc="${wc:+$wc }${line%% *}"; wt="${wt:+$wt; }${line#* }" ;;
      "wait "*) hit="${line#wait }" ;;
    esac
  done <<<"$out"
  # one warning per spell: logged again only when its class (stale, nodata) changes
  if [ -n "$wc" ] && [ "$GUARD_WARN" != "$wc" ]; then loop_log "$wt"; fi
  GUARD_WARN="$wc"
  [ -n "$hit" ] || { guard_clear; return 0; }
  read -r kind until key reason <<<"$hit"
  case "$until" in ''|*[!0-9]*) until=0 ;; esac
  if [ "$key" = LOOPSTER_GUARD_WEEKLY ] && [ -n "$gws" ]; then key="policy:plan_guard.weekly"; reason="${reason/(LOOPSTER_GUARD_WEEKLY)/(machine policy plan_guard.weekly)}"; fi
  if [ "$key" = LOOPSTER_GUARD_5H ] && [ -n "$g5s" ]; then key="policy:plan_guard.five_hour"; reason="${reason/(LOOPSTER_GUARD_5H)/(machine policy plan_guard.five_hour)}"; fi
  GATE_KIND="$kind"; GATE_UNTIL="$until"; GATE_REASON="$reason"
  if [ "$until" -gt 0 ]; then GATE_LINE="guard: $reason; waiting until $(utc_of "$until")"
  else GATE_LINE="guard: $reason; waiting until the owner raises or clears $key"; fi
  guard_trip "$key" "$reason" "$until"
  return 1
}
# ---- machine policy (kit 3.7, CONTROLS § 5) ------------------------------------------------------------
# policy.json (LOOPSTER_POLICY, default <kit home>/policy.json), read through `controls.py policy runner`
# whenever its inode, mtime or size changes; missing, invalid or unreadable = no limits, one log line.
# max_active_workers N > 0: before an attempt the runner takes one of N flock slots (slots/slot-<i>.lock next to
# the policy file, fd 6; without flock(1) a pid dir slot-<i>.d), held until run_worker returns; the worker and
# every background job run with 6>&-. While it waits it refreshes the heartbeat slots/waiting/<platform id>
# (pid, repo, since, rank) each round; it leaves a free slot to a better-ranked runner whose heartbeat is fresh
# (< 120 s, pid alive). plan_guard joins budget_guard (stricter threshold wins).
POLICY_FILE="$(loop_config_get LOOPSTER_POLICY "$(loop_kit_home)/policy.json")"
SLOTS_DIR="$(dirname "$POLICY_FILE")/slots"
PLATFORM_ID="$(platform_id "$REPO_ROOT")"
POLICY_SIG="unread"; POL_MAX=0; POL_RANK=0; POL_WEEKLY=0; POL_5H=0
SLOT_HELD=""; SLOT_INDEX=""; SLOT_SINCE=""; SLOT_LOGGED=""
pct_stricter() { awk -v a="$1" -v b="$2" 'BEGIN { a += 0; b += 0; print (b > 0 && (a <= 0 || b < a)) ? "b" : "a" }'; }
policy_load() {
  local sig out line valid="" err="" mx=0 rk=0 wk=0 fh=0
  sig="$(stat -c '%i %Y %s' "$POLICY_FILE" 2>/dev/null || stat -f '%i %m %z' "$POLICY_FILE" 2>/dev/null || echo none)"
  [ "$sig" = "$POLICY_SIG" ] && return 0
  POLICY_SIG="$sig"; POL_MAX=0; POL_RANK=0; POL_WEEKLY=0; POL_5H=0
  if [ "$HAVE_CONTROLS" != 1 ]; then
    loop_log "machine policy: python3 or loopster/controls.py missing; no machine limits"; return 0
  fi
  out="$(python3 -B "$LOOPSTER_DIR/controls.py" --loop-dir "$LOOPSTER_DIR" policy runner --platform "$PLATFORM_ID" 2>&1 6>&- 9>&-)" \
    || { loop_log "machine policy: $POLICY_FILE unreadable ($(printf '%s' "$out" | tail -n 1 | head -c 200)); no machine limits"; return 0; }
  while IFS= read -r line; do   # whitelisted names, whole numbers only
    case "$line" in
      valid=*) valid="${line#valid=}" ;;
      error=*) err="${line#error=}" ;;
      max=*) mx="${line#max=}" ;;
      rank=*) rk="${line#rank=}" ;;
      weekly=*) wk="${line#weekly=}" ;;
      five_hour=*) fh="${line#five_hour=}" ;;
    esac
  done <<<"$out"
  for line in "$mx" "$rk" "$wk" "$fh"; do case "$line" in ''|*[!0-9]*) valid=0; err="unexpected output from controls.py policy runner" ;; esac; done
  case "$valid" in
    1) POL_MAX="$mx"; POL_RANK="$rk"; POL_WEEKLY="$wk"; POL_5H="$fh"
       loop_log "machine policy: max_active_workers=$POL_MAX, rank $POL_RANK ($PLATFORM_ID), plan_guard weekly=$POL_WEEKLY 5h=$POL_5H ($POLICY_FILE)" ;;
    none) loop_log "machine policy: none ($POLICY_FILE); no machine limits" ;;
    *) loop_log "machine policy: $POLICY_FILE ${err:-invalid}; no machine limits" ;;
  esac
}
slot_hb() { printf '%s/waiting/%s' "$SLOTS_DIR" "$PLATFORM_ID"; }
slot_unwait() { [ -n "$SLOT_SINCE" ] || return 0; rm -f "$(slot_hb)"; SLOT_SINCE=""; }
slot_release() {
  [ -n "$SLOT_HELD" ] || return 0
  if [ "$SLOT_HELD" = fd ]; then exec 6>&-; else pid_dir_unlock "$SLOT_HELD"; fi
  loop_log "machine slot $SLOT_INDEX released"
  SLOT_HELD=""; SLOT_INDEX=""
}
# slot_better_waiter <my since>: prints the id of a fresh waiting heartbeat ranked better than this runner
# (lower rank; equal rank and earlier since); stale (> 2 min) or dead ones are ignored.
slot_better_waiter() {
  local f id r s pid m now
  now="$(date +%s)"
  for f in "$SLOTS_DIR"/waiting/*; do
    [ -f "$f" ] || continue
    id="${f##*/}"; case "$id" in "$PLATFORM_ID"|*.tmp) continue ;; esac
    m="$(stat -c %Y "$f" 2>/dev/null || stat -f %m "$f" 2>/dev/null)" || continue
    [ $((now - m)) -lt 120 ] || continue
    r="$(kv rank "$f")"; s="$(kv since "$f")"; pid="$(kv pid "$f")"
    case "$r" in ''|*[!0-9]*) continue ;; esac
    case "$s" in ''|*[!0-9]*) continue ;; esac
    pid_runs "$pid" runner.sh || continue
    if [ "$r" -lt "$POL_RANK" ] || { [ "$r" -eq "$POL_RANK" ] && [ "$s" -lt "$1" ]; }; then echo "$id"; return 0; fi
  done
  return 1
}
# slot_take: 0 = no limit, or a slot is held now (SLOT_HELD, SLOT_INDEX); 1 = GATE_* set (kind slot).
slot_take() {
  local i=0 n="$POL_MAX" who
  [ "$n" -gt 0 ] || { slot_unwait; return 0; }
  [ -n "$SLOT_HELD" ] && return 0
  if ! mkdir -p "$SLOTS_DIR/waiting" 2>/dev/null; then gate_err_once "machine policy: cannot create $SLOTS_DIR; no machine slot taken"; return 0; fi
  [ -n "$SLOT_SINCE" ] || SLOT_SINCE="$(date +%s)"
  if who="$(slot_better_waiter "$SLOT_SINCE")"; then
    GATE_REASON="waiting for a machine slot ($who ranks higher)"
  else
    while [ "$i" -lt "$n" ]; do
      if have_flock; then
        if { exec 6>>"$SLOTS_DIR/slot-$i.lock"; } 2>/dev/null && flock -n 6; then SLOT_HELD=fd; break; fi
        exec 6>&-
      elif pid_dir_lock "$SLOTS_DIR/slot-$i.d" 0 runner.sh; then SLOT_HELD="$SLOTS_DIR/slot-$i.d"; break; fi
      i=$((i + 1))
    done
    if [ -n "$SLOT_HELD" ]; then
      SLOT_INDEX="$i"
      loop_log "machine slot $i of $n taken$( [ "$GATE_KIND" = slot ] && echo " after waiting $(( $(date +%s) - SLOT_SINCE ))s")"
      slot_unwait; return 0
    fi
    GATE_REASON="waiting for a machine slot ($n of $n busy)"
  fi
  printf 'pid=%s\nrepo=%s\nsince=%s\nrank=%s\n' "$$" "$REPO_ROOT" "$SLOT_SINCE" "$POL_RANK" >"$(slot_hb).tmp" 2>/dev/null \
    && mv -f "$(slot_hb).tmp" "$(slot_hb)"
  GATE_KIND=slot; GATE_UNTIL=0
  GATE_LINE="$GATE_REASON; rank $POL_RANK in the machine policy"
  return 1
}
trap 'alive_exit $?; notify_exit; restore_push; slot_release >/dev/null 2>&1; slot_unwait; loop_lock_release' EXIT
# notify_exit: once the main loop has started, any exit other than "nothing left" is `runner_stopped`.
notify_exit() { [ "${NOTIFY_ARMED:-0}" = 1 ] && [ "${NOTIFY_FINAL:-0}" != 1 ] && notify_event runner_stopped "${next_step:-}"; return 0; }

# pre_attempt_gate: an owner hold (.state/owner_hold: until epoch, 0 = until released), a run window or a
# budget guard keeps the next attempt from starting; the running attempt is never stopped. Fails (1) with
# GATE_KIND, GATE_UNTIL, GATE_REASON and GATE_LINE set while the runner must wait.
pre_attempt_gate() {
  local now u r nx kind="$GATE_KIND"
  now="$(date +%s)"; GATE_KIND=""
  if [ -f "$HOLD_FILE" ]; then
    u="$(kv until "$HOLD_FILE")"
    case "$u" in
      ''|*[!0-9]*) gate_err_once "owner hold file has no valid until= ($HOLD_FILE); ignored" ;;
      *) if [ "$u" -eq 0 ] || [ "$now" -lt "$u" ]; then
           r="$(kv reason "$HOLD_FILE" | tr -d '\r' | head -c 120)"
           GATE_KIND=hold; GATE_UNTIL="$u"; GATE_REASON="owner hold${r:+ ($r)}"
           if [ "$u" -eq 0 ]; then GATE_LINE="$GATE_REASON until released"; else GATE_LINE="$GATE_REASON until $(utc_of "$u")"; fi
           return 1
         fi
         rm -f "$HOLD_FILE"; loop_log "owner hold expired ($(utc_of "$u")); removed" ;;
    esac
  fi
  window_start; nx="$WIN_NX"
  if [ "$nx" != 0 ]; then
    GATE_KIND=window; GATE_UNTIL="$nx"; GATE_REASON="outside run window"
    GATE_LINE="outside run window, next start $(utc_of "$nx") (windows ${LOOPSTER_RUN_WINDOWS}${LOOPSTER_RUN_TZ:+, zone $LOOPSTER_RUN_TZ})"
    return 1
  fi
  policy_load
  budget_guard || return 1
  GATE_KIND="$kind"   # slot_take tells a wait that went on from a fresh take
  slot_take || return 1
  return 0
}
# owner_sig: changes when the owner changes the overlay, the hold, models.conf or the stop-after-program flag
# (an atomic replace changes the inode), so a wait ends early. A plan-usage guard wait also wakes when
# plan-usage.json changes.
owner_sig() {
  local f pu=""
  [ "$GATE_KIND" = guard ] && pu="$(plan_usage_file)"
  local sg=()   # a stage gate wait wakes when an answer is recorded (atomic replace: a new inode) or a request lands
  [ "$GATE_KIND" = gate ] && sg=("$STATE_DIR/gates/${SG_WAIT:-none}.json" "$STATE_DIR/gates" "$STATE_DIR/requests")
  for f in "$STATE_DIR/controls.json" "$HOLD_FILE" "$LOOPSTER_DIR/models.conf" "$STATE_DIR/owner_stop_after_program" "$POLICY_FILE" ${pu:+"$pu"} ${sg[@]+"${sg[@]}"}; do
    [ -e "$f" ] || { printf '%s - ' "$f"; continue; }
    stat -c '%n %i %Y %s ' "$f" 2>/dev/null || stat -f '%N %i %m %z ' "$f" 2>/dev/null
  done
}
# gate_wait: one wait round of at most 15 s; ends early on the stop flag, a signal, the until time, or an
# owner change. The caller then re-runs the loop top (requests, stop check, load_controls, the gate).
gate_wait() {
  local sig0 i=0 n=15
  [ "$GATE_KIND" = slot ] && n="${LOOPSTER_SLOT_POLL:-5}"   # a slot wait re-checks the slots every 5 s
  sig0="$(owner_sig)"
  while [ "$i" -lt "$n" ]; do
    { [ -f "$STOP_FILE" ] || [ "$stop_signal" -eq 1 ]; } && return 0
    [ "$GATE_UNTIL" -gt 0 ] && [ "$(date +%s)" -ge "$GATE_UNTIL" ] && return 0
    [ "$(owner_sig)" != "$sig0" ] && return 0
    sleep 1; i=$((i + 1))
  done
  return 0
}

# ---- environment faults (kit 3.0) -----------------------------------------------------------
# env_fault_wait <kind> <detail>: one back-off wait (1, 2, 4 … min, each at most ENV_BACKOFF_MAX, no
# cap on their number), one log line; returns early on the stop flag or a signal (the caller's
# `continue` reaches stop_check). The same step is then retried on the same rung: no escalation, no
# attempt or stall counted.
env_fault_wait() {
  local s end rem nap bt=0 last now
  env_waits=$((env_waits + 1))
  s="$(env_backoff_secs "$env_waits" "$(to_seconds "$ENV_BACKOFF_MAX")")"
  end=$(( $(date +%s) + s ))
  loop_log "environment fault ($1: $2); waiting $(( (s + 59) / 60 )) min (until $(date -u -d "@$end" '+%H:%M UTC' 2>/dev/null || date -u -r "$end" '+%H:%M UTC' 2>/dev/null || echo later)), then retrying step ${next_step:-?} on $RUNG (wait $env_waits)." || true
  wait_state_set env "$end" "environment fault ($1)"
  [ "$env_waits" -eq 1 ] && notify_event env_fault "${next_step:-}" "$end" "$1: $2"
  # kit 4.2 (§ 14.2): a step-scope wait runs next_step's block clock, one tick per poll; at the limit the wait
  # ends with BLOCK_NOW=1 and the caller blocks the step (block_step)
  block_wait_start "$1" "$2" && bt=1
  last=$(date +%s)
  while :; do
    # kit 4.2 (§ 14.7): the owner's requests are applied at each poll; a retry-now, resolve or skip ends the wait
    apply_owner_requests; problem_actions
    [ "$PA_ACTED" = 1 ] && { BLOCK_NOW=0; break; }
    schedule_due
    { [ -f "$STOP_FILE" ] || [ "$stop_signal" -eq 1 ]; } && break
    rem=$(( end - $(date +%s) )); [ "$rem" -gt 0 ] || break
    nap=$(( rem < 15 ? rem : 15 ))
    [ "$bt" = 1 ] && [ "$BLOCK_LEFT" -gt 0 ] && [ "$BLOCK_LEFT" -lt "$nap" ] && nap="$BLOCK_LEFT"
    sleep "$nap"
    if [ "$bt" = 1 ]; then
      now=$(date +%s); block_tick $(( now - last )); last="$now"
      [ "$BLOCK_NOW" = 1 ] && break
    fi
  done
  wait_state_clear
  return 0
}
# env_fault_wait_block <kind> <detail>: env_fault_wait, then block the step when its clock reached the limit
env_fault_wait_block() {
  env_fault_wait "$1" "$2"
  env_fault_block
}
# env_fault_block: after env_fault_wait, block next_step when its clock reached the limit (block_step)
env_fault_block() {
  [ "$BLOCK_NOW" = 1 ] || return 0
  { [ -f "$STOP_FILE" ] || [ "$stop_signal" -eq 1 ]; } && return 0
  block_step || true
  BLOCK_NOW=0
}
# env_precheck: the environment is fit to start a worker (enough free disk; the pending probe of a
# worker's ENV_FAULT entry passes). Otherwise sets ENV_KIND/ENV_DETAIL and fails.
env_precheck() {
  local mb prc
  mb="$(free_mb "$REPO_ROOT")"
  if [ -n "$mb" ] && [ "$LOOPSTER_MIN_FREE_MB" -gt 0 ] && [ "$mb" -lt "$LOOPSTER_MIN_FREE_MB" ]; then
    ENV_KIND=disk; ENV_DETAIL="$mb MB free, below $LOOPSTER_MIN_FREE_MB MB"; return 1
  fi
  if [ "${LOOPSTER_SANDBOX:-off}" != off ] || [ "${SANDBOX_OK:-off}" != off ]; then sandbox_check || return 1; fi
  if [ -n "$ENV_PROBE" ] && [ "$ENV_PROBE_STEP" = "$next_step" ]; then
    (cd "$REPO_ROOT" && ${TIMEOUT_BIN:+"$TIMEOUT_BIN" 60} bash -c "$ENV_PROBE") </dev/null >/dev/null 2>&1 6>&- 9>&-; prc=$?
    if [ "$prc" -ne 0 ]; then ENV_KIND=probe; ENV_DETAIL="$ENV_PROBE exited $prc"; return 1; fi
    loop_log "environment probe passed for step $next_step: $ENV_PROBE"
  fi
  ENV_PROBE=""; ENV_PROBE_STEP=""
  return 0
}

# ---- blocked steps and skip-ahead (kit 4.2, FEATURES §§ 14.2–14.5) ---------------------------------------
# With LOOPSTER_BLOCK_AFTER=0 (or without python3 and the engine) nothing here calls the engine: no blocked.json, no
# connection check, no parking; the waits, the log lines and the step order are those of 4.1.
# The block clock runs only inside step-scope waits (env_fault_wait of kind worker with Fault scope step, probe,
# sandbox, agent; blocked.py tick). At the limit the runner parks the step's own files (parking.py), marks it
# blocked, commits a BLOCKED PROGRESS entry (and the owner-queue line the first time) and picks the next step
# that is ready without it (deps.py ready --blocked): skip ahead.
BLOCKED_FILE="$STATE_DIR/blocked.json"; BLOCK_ERR="$STATE_DIR/blocked.err"
BLOCK_NOW=0; BLOCK_LEFT=0; BLOCK_WAITED=0; BLOCK_KIND=""; BLOCK_FAULT=""; BLOCK_REASON=""; BLOCK_ERR_LAST=""
CONN_DOWN=0; SAME_FAULT_SIG=""; SKIP_LAST=""; BLOCK_WAIT_IDS=""; BLOCK_WAITING=0; BLOCK_RECHECK=all; RETRY_OWNER=""; BLOCK_BY=""; BLOCK_NOPARK=0
RETURN_FILE="$STATE_DIR/returning"; UNPARK_NOTE=""; RET_REC=()
block_secs() { local s; s="$(to_seconds "${LOOPSTER_BLOCK_AFTER:-0}")"; case "$s" in ''|*[!0-9]*) s=0 ;; esac; echo "$s"; }
block_on() { [ "$HAVE_PY" = 1 ] && [ -f "$LOOPSTER_DIR/engine/blocked.py" ] && [ -f "$LOOPSTER_DIR/engine/deps.py" ] && [ "$(block_secs)" -gt 0 ]; }
# engine_err_log: the engine's stderr lines (a state file moved aside, an unknown fault scope) go to the log,
# a line equal to the one logged last is not repeated
engine_err_log() {
  local l
  [ -s "$BLOCK_ERR" ] || { rm -f "$BLOCK_ERR"; return 0; }
  while IFS= read -r l; do
    [ -n "$l" ] && [ "$l" != "$BLOCK_ERR_LAST" ] && { loop_log "$l"; BLOCK_ERR_LAST="$l"; }
  done <"$BLOCK_ERR"
  rm -f "$BLOCK_ERR"; return 0
}
blocked_py() { python3 -B "$LOOPSTER_DIR/engine/blocked.py" "$1" --state "$BLOCKED_FILE" --program "$program" "${@:2}" 2>>"$BLOCK_ERR" 6>&- 9>&-; }
deps_py() { python3 -B "$LOOPSTER_DIR/engine/deps.py" "$@" 2>>"$BLOCK_ERR" 6>&- 9>&-; }
json_field() { sed -n "s/.*\"$1\": *\"\{0,1\}\([^\",}]*\).*/\1/p" | head -n 1; }   # <key>: a scalar of one JSON line on stdin
# blocked_entry_field <step> <field>: one field of the step's blocked.json entry (empty when not blocked)
blocked_entry_field() {
  python3 -B -c 'import json, sys
try:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    sys.exit(0)
for e in d.get("blocked") or []:
    if e.get("step") == sys.argv[2]:
        print(str(e.get(sys.argv[3]) or "")); break' "$BLOCKED_FILE" "$1" "$2" 2>/dev/null
}
# conn_ok: the connection check (§ 14.2, connectivity.py, cached 60 s in loopster/.state/connection.json); one log
# line when its result changes. Down = the wait is machine-scope (no step is blocked).
conn_ok() {
  local r
  [ -f "$LOOPSTER_DIR/engine/connectivity.py" ] || return 0
  r="$(python3 -B "$LOOPSTER_DIR/engine/connectivity.py" check --repo "$REPO_ROOT" --cache "$STATE_DIR/connection.json" \
    --max-age "${LOOPSTER_CONN_MAX_AGE:-60}" 2>/dev/null 6>&- 9>&-)" || r=ok
  case "$r" in
    down\ *) [ "$CONN_DOWN" = 1 ] || loop_log "connection: down (${r#down }); Loopster waits, no step is blocked"
             CONN_DOWN=1; return 1 ;;
  esac
  [ "$CONN_DOWN" = 1 ] && loop_log "connection: back"
  CONN_DOWN=0; return 0
}
# block_wait_start <kind> <detail>: 0 = this wait runs the block clock of next_step (sets BLOCK_KIND, BLOCK_FAULT,
# BLOCK_REASON); 1 = it does not (off, or machine scope). BLOCK_SCOPE: step or machine (the metrics' fault_scope).
block_wait_start() {
  local scope
  BLOCK_NOW=0; BLOCK_LEFT=0; BLOCK_SCOPE=machine
  block_on && [ -n "$next_step" ] || return 1
  case "$1" in
    worker|probe)
      scope="$(python3 -B "$LOOPSTER_DIR/engine/connectivity.py" scope --progress "$PROGRESS_FILE" --step "$next_step" 2>>"$BLOCK_ERR" 6>&- 9>&-)"
      engine_err_log
      [ "$scope" = machine ] && return 1
      BLOCK_FAULT=""; [ -n "$ENV_PROBE" ] && [ "$ENV_PROBE_STEP" = "$next_step" ] && BLOCK_FAULT="probe:$ENV_PROBE" ;;
    sandbox) BLOCK_FAULT=sandbox ;;
    agent) BLOCK_FAULT="agent:${R_AGENT:-${RUNG%%:*}}" ;;
    *) return 1 ;;
  esac
  BLOCK_KIND="$1"; BLOCK_REASON="$2"; BLOCK_SCOPE=step
  return 0
}
# block_env_rec: the § 14.5 fields of an env_fault row, after its wait (none while the block clock is off):
# fault_scope (step = the wait ran the step's clock) and block_secs (the step's clock after this wait)
block_env_rec() {
  local w
  ENV_REC=()
  block_on && [ -n "$next_step" ] || return 0
  w="$(blocked_py list | sed -n "s/^$next_step clock [^ ]* waited=\([0-9]*\)s.*/\1/p" | head -n 1)"; engine_err_log
  ENV_REC=("fault_scope=${BLOCK_SCOPE:-machine}" "block_secs=${w:-0}")
}
# block_tick <secs>: one tick of next_step's clock (§ 14.2 rules 1, 3, 4). BLOCK_NOW=1 at the limit;
# BLOCK_LEFT = seconds still to go (0 = unknown or paused).
block_tick() {
  local out res sf w
  BLOCK_LEFT=0
  conn_ok || return 0
  out="$(blocked_py tick --step "$next_step" --kind "$BLOCK_KIND" --fault "$BLOCK_FAULT" --secs "$1" \
    --after "$(block_secs)" --reason "$BLOCK_REASON" --json)" || { engine_err_log; return 0; }
  engine_err_log
  res="$(printf '%s\n' "$out" | json_field result)"
  case "$res" in
    blocked) BLOCK_NOW=1; BLOCK_WAITED="$(printf '%s\n' "$out" | json_field waited)" ;;
    counting) w="$(printf '%s\n' "$out" | json_field waited)"; BLOCK_WAITED="${w:-0}"; BLOCK_LEFT=$(( $(block_secs) - ${w:-0} )) ;;
    paused)
      sf="$(printf '%s\n' "$out" | json_field same_fault)"
      if [ -n "$sf" ] && [ "$SAME_FAULT_SIG" != "$next_step:$sf" ]; then
        loop_log "same fault: $next_step — $BLOCK_KIND as blocked $sf; Loopster waits (not the step's fault)"
        SAME_FAULT_SIG="$next_step:$sf"
      fi ;;
  esac
  return 0
}
# held_up_of <ids…>: the open steps that depend on any of them (deps.py dependents), comma-separated, file order
held_up_of() {
  local b d all=""
  for b in "$@"; do
    for d in $(deps_py dependents --tasks "$TASKS_FILE" --step "$b"); do
      grep -q "^- \[ \] \*\*${d}\*\*" "$TASKS_FILE" || continue
      case ",$all," in *",$d,"*) ;; *) all="${all:+$all,}$d" ;; esac
    done
  done
  printf '%s' "$all"
}
# owner_fault <step>: kit 4.7 (OWNER-UX § 6d.1): 0 = the step's last ENV_FAULT entry says `Kind: owner` (an action
# only the owner can take) and the block machinery is on (LOOPSTER_BLOCK_AFTER > 0); OWNER_WHAT = what the owner must do.
# Kind transient, no Kind line, Fault scope machine, or LOOPSTER_BLOCK_AFTER=0: 1 (the 4.2 back-off wait).
owner_fault() {
  local r
  OWNER_WHAT=""
  block_on && [ -f "$LOOPSTER_DIR/engine/connectivity.py" ] || return 1
  r="$(python3 -B "$LOOPSTER_DIR/engine/connectivity.py" kind --progress "$PROGRESS_FILE" --step "$1" 2>>"$BLOCK_ERR" 6>&- 9>&-)"
  engine_err_log
  case "$r" in owner\ *) OWNER_WHAT="${r#owner }"; return 0 ;; esac
  return 1
}
# needs_gate <step>: kit 4.7 (OWNER-UX § 6d.2): the step's `needs:` prerequisites, checked before any session.
# 0 = unmet and the step is now blocked at once (kind needs, reason needs:<what>, the needs check as its probe;
# nothing parked: it never ran); 1 = met, no needs, no needs.py, LOOPSTER_BLOCK_AFTER=0 (one log line, it runs as
# before) or the block failed. next_step and the fault state of the caller are kept.
NEEDS_LOGGED=""; NEEDS_WAIVE=""
needs_gate() {
  local id="$1" r rel keep="${next_step:-}" rc
  [ -n "$id" ] && [ "$HAVE_PY" = 1 ] && [ -f "$LOOPSTER_DIR/engine/needs.py" ] || return 1
  grep -m1 -- "^- \[ \] \*\*$id\*\*" "$TASKS_FILE" 2>/dev/null | grep -q 'needs:' || return 1
  if [ "$NEEDS_WAIVE" = "$id" ]; then loop_log "needs: $id — not checked this once (the owner marked it resolved)"; NEEDS_WAIVE=""; return 1; fi
  [ -n "$(blocked_entry_field "$id" step 2>/dev/null)" ] && return 1
  r="$(cd "$REPO_ROOT" && python3 -B "$LOOPSTER_DIR/engine/needs.py" unmet --tasks "$TASKS_FILE" --step "$id" \
    --repo "$REPO_ROOT" </dev/null 2>>"$BLOCK_ERR" 6>&- 9>&-)"
  engine_err_log
  case "$r" in unmet\ *) r="${r#unmet }" ;; *) return 1 ;; esac
  if ! block_on; then
    [ "$NEEDS_LOGGED" = "$id:$r" ] || loop_log "needs: $id — unmet: $r; runs anyway (LOOPSTER_BLOCK_AFTER=0)"
    NEEDS_LOGGED="$id:$r"; return 1
  fi
  rel="${LOOPSTER_DIR#"$REPO_ROOT"/}"; [ "$rel" = "$LOOPSTER_DIR" ] && rel=loopster
  local sv=("$ENV_PROBE" "$ENV_PROBE_STEP" "$BLOCK_KIND" "$BLOCK_FAULT" "$BLOCK_REASON" "$BLOCK_WAITED" "${BLOCK_SCOPE:-}")
  next_step="$id"; BLOCK_KIND=needs; BLOCK_FAULT="needs:$id"; BLOCK_REASON="needs:$r"; BLOCK_SCOPE=step; BLOCK_WAITED=0
  ENV_PROBE="python3 -B $rel/engine/needs.py check --tasks $rel/TASKS.md --step $id"; ENV_PROBE_STEP="$id"
  BLOCK_NOPARK=1; BLOCK_BY=""
  block_step; rc=$?
  BLOCK_NOPARK=0; next_step="$keep"
  ENV_PROBE="${sv[0]}"; ENV_PROBE_STEP="${sv[1]}"; BLOCK_KIND="${sv[2]}"; BLOCK_FAULT="${sv[3]}"; BLOCK_REASON="${sv[4]}"
  BLOCK_WAITED="${sv[5]}"; BLOCK_SCOPE="${sv[6]}"
  return "$rc"
}
# owner_block [<worktree>]: block next_step at once (no wait, no clock) with kind owner_action and reason owner:<what>;
# its re-check is the entry's probe (OWNER_PROBE first: a parallel worker's `--- probe` handoff section), without one
# only the owner's retry now or resolve (§ 14.4). 1 = parking failed.
owner_block() {
  BLOCK_KIND=owner_action; BLOCK_FAULT="owner_action:$next_step"; BLOCK_REASON="owner:$OWNER_WHAT"; BLOCK_SCOPE=step
  BLOCK_WAITED=0; ENV_PROBE="${OWNER_PROBE:-$(env_probe_of "$next_step")}"; ENV_PROBE_STEP="$next_step"
  block_step "$@"
}
# block_step [<worktree>]: § 14.3 for next_step (no worker alive): park its own files, mark it blocked, commit the
# BLOCKED entry (and the owner-queue line on its first block), log and notify. 1 = parking failed: the step is not
# blocked, the runner keeps waiting as 4.1 (the clock stays at its limit, the next round tries again).
# <worktree> (a par step at LOOPSTER_PARALLEL > 1, § 14.5): nothing is parked, its worktree and branch loopster/<id> stay.
block_step() {
  local id="$next_step" wtk="${1:-}" pout=kept prc=0 n=0 ref="" sha="" base="" files="" ftxt htxt mins first held nxt today text q oq=() parked_txt probe=""
  if [ -z "$wtk" ] && [ "${BLOCK_NOPARK:-0}" != 1 ]; then
    pout="$(cd "$REPO_ROOT" && python3 -B "$LOOPSTER_DIR/engine/parking.py" park --step "$id" --kind "$BLOCK_KIND" \
      --reason "$BLOCK_REASON" --owner-queue "$LOOPSTER_OWNER_QUEUE" 2>>"$BLOCK_ERR" 6>&- 9>&-)"; prc=$?
    engine_err_log
  fi
  case "$pout" in
    parked\ *) read -r _ n ref sha base <<<"$pout"
               files="$(git -C "$REPO_ROOT" diff --name-only "$base" "$sha" 2>/dev/null | paste -sd, -)" ;;
    nothing|kept) ;;
    *) [ "$prc" -eq 0 ] && pout="failed: ${pout:-no output}"
       [ -n "$pout" ] || pout="failed: parking.py exited $prc"
       loop_log "park failed: $id — ${pout#failed: }; not skipping ahead"; return 1 ;;
  esac
  case "$BLOCK_KIND" in worker|probe|owner_action|needs) [ "$ENV_PROBE_STEP" = "$id" ] && probe="$ENV_PROBE" ;; esac
  held="$(held_up_of "$id")"
  first="$(blocked_py mark --step "$id" --kind "$BLOCK_KIND" --fault "$BLOCK_FAULT" --reason "$BLOCK_REASON" \
    ${probe:+--probe "$probe"} ${BLOCK_BY:+--by "$BLOCK_BY"} --held-up "$held" --backoff-max "$(to_seconds "$ENV_BACKOFF_MAX")" \
    ${ref:+--parked-ref "$ref" --parked-sha "$sha" --parked-base "$base" --parked-files "$files"} ${wtk:+--worktree "$wtk"})"
  engine_err_log
  [ -n "$first" ] || { loop_log "park: $id parked but blocked.py mark failed; not skipping ahead"; return 1; }
  nxt="$(deps_py ready --tasks "$TASKS_FILE" --blocked "$(blocked_py ids)" | head -n 1)"; engine_err_log
  mins=$(( (${BLOCK_WAITED:-0} + 59) / 60 )); today="$(date -u +%Y-%m-%d)"
  ftxt="${files//,/, }"; htxt="${held//,/, }"; parked_txt="parked $n files on loopster/parked/$id"; [ -n "$ref" ] || parked_txt="nothing to park"
  [ -n "$wtk" ] && parked_txt="work kept in worktree $wtk"
  runner_commit_begin "chore(loopster): blocked $id" "loopster/PROGRESS.md" "$LOOPSTER_OWNER_QUEUE"
  {
    printf '\n### %s — BLOCKED — %s\n' "$id" "$(date -u '+%Y-%m-%d %H:%M UTC')"
    if [ "$BLOCK_KIND" = owner ]; then printf -- '- Did: owner set the step aside (skip, by %s): %s\n' "${BLOCK_BY:-owner}" "$BLOCK_REASON"
    elif [ "$BLOCK_KIND" = owner_action ]; then
      if [ -n "${OWNER_SRC:-}" ]; then printf -- '- Did: runner set the step aside at once: %s; only the owner can fix it: %s\n' "$OWNER_SRC" "${BLOCK_REASON#owner:}"
      else printf -- '- Did: runner set the step aside at once: the worker reported an action only the owner can take (Kind: owner): %s\n' "${BLOCK_REASON#owner:}"; fi
    elif [ "$BLOCK_KIND" = needs ]; then
      printf -- '- Did: runner set the step aside before starting it: its needs: prerequisites are missing: %s\n' "${BLOCK_REASON#needs:}"
    else printf -- '- Did: runner set the step aside after waiting %s min (LOOPSTER_BLOCK_AFTER=%s): %s: %s\n' "$mins" "$LOOPSTER_BLOCK_AFTER" "$BLOCK_KIND" "$BLOCK_REASON"; fi
    if [ -n "$ref" ]; then printf -- '- Parked: %s files on branch %s (%s)\n' "$n" "$ref" "$ftxt"
    elif [ -n "$wtk" ]; then printf -- '- Parked: work kept in worktree %s (branch loopster/%s)\n' "$wtk" "$id"
    else printf -- '- Parked: nothing to park\n'; fi
    printf -- '- Held up: %s' "${htxt:-none}"; [ -n "$held" ] && printf ' (they depend on it)'
    if [ -n "$nxt" ]; then printf '; next: %s (skip ahead)\n' "$nxt"; else printf '; nothing else is ready; Loopster waits on it\n'; fi
    if [ "$BLOCK_KIND" = owner_action ] && [ -z "$probe" ]; then
      printf -- '- Handoff: no probe: it runs again after the owner says retry now or mark resolved; its parked files come back first\n'
    else printf -- '- Handoff: the runner re-checks it after every finished step; when the check passes it runs next and its parked files come back first\n'; fi
  } >>"$PROGRESS_FILE"
  oq=("loopster/PROGRESS.md")
  if [ "$first" = first ]; then
    text="$(step_text "$id")"
    q="- $today · ${text:-$id} · $program $id blocked · owner: fix $BLOCK_KIND: $BLOCK_REASON, then retry now or mark resolved (or defer it) · meanwhile: steps that do not depend on it run; held up: ${htxt:-none}"
    if [ "$BLOCK_KIND" = owner_action ]; then   # kit 4.7 (OWNER-UX § 6d.1): the action itself, and how the step returns
      if [ -n "$probe" ]; then q="- $today · ${text:-$id} · $program $id owner action · owner: ${BLOCK_REASON#owner:} (Loopster runs it again by itself once \`$probe\` passes; or retry now, mark resolved or defer it) · meanwhile: steps that do not depend on it run; held up: ${htxt:-none}"
      else q="- $today · ${text:-$id} · $program $id owner action · owner: ${BLOCK_REASON#owner:}, then retry now or mark resolved (or defer it) · meanwhile: steps that do not depend on it run; held up: ${htxt:-none}"; fi
    elif [ "$BLOCK_KIND" = needs ]; then   # kit 4.7 (OWNER-UX § 6d.2): what is missing and the fix commands
      q="- $today · ${text:-$id} · $program $id needs · owner: provide ${BLOCK_REASON#needs:} (Loopster runs it by itself once \`$probe\` passes; or retry now, mark resolved or defer it) · meanwhile: steps that do not depend on it run; held up: ${htxt:-none}"
    fi
    [ -n "$ref" ] && q="$q; its work is on branch $ref"
    [ -n "$wtk" ] && q="$q; its work is in worktree $wtk (branch loopster/$id)"
    if ! grep -qxF -- "$q" "$REPO_ROOT/$LOOPSTER_OWNER_QUEUE" 2>/dev/null; then
      owner_queue_add "$q" && oq+=("$LOOPSTER_OWNER_QUEUE") || loop_log "could not write the owner queue $LOOPSTER_OWNER_QUEUE"
    fi
  fi
  if loop_commit "chore(loopster): blocked $id" "${oq[@]}"; then runner_commit_end
  else loop_log "could not commit the BLOCKED entry of $id; it stays in the working tree (the next start commits it)"; fi
  if [ "$BLOCK_KIND" = owner ]; then loop_log "blocked: $id — owner: $BLOCK_REASON; set aside by ${BLOCK_BY:-owner} (skip); $parked_txt"
  elif [ "$BLOCK_KIND" = owner_action ]; then loop_log "blocked: $id — owner action: ${BLOCK_REASON#owner:}; set aside at once ($([ -n "${OWNER_SRC:-}" ] && echo 'out of credits' || echo 'Kind: owner')); $parked_txt"
  elif [ "$BLOCK_KIND" = needs ]; then loop_log "blocked: $id — needs: ${BLOCK_REASON#needs:}; set aside before any session; $parked_txt"
  else loop_log "blocked: $id — $BLOCK_KIND: $BLOCK_REASON; waited $mins min (LOOPSTER_BLOCK_AFTER=$LOOPSTER_BLOCK_AFTER); $parked_txt"; fi
  if [ "$BLOCK_KIND" = owner_action ] || [ "$BLOCK_KIND" = needs ]; then
    notify_event owner_action "$id" "" "$id owner action; held up: $(printf '%s' "$held" | tr ',' '\n' | grep -c .)"
  else notify_event blocked "$id" "" "$id $BLOCK_KIND; held up: $(printf '%s' "$held" | tr ',' '\n' | grep -c .)"; fi
  # its files are parked (or it had none): the next step takes a fresh baseline (a worktree step never had one)
  [ -n "$wtk" ] || [ "${BLOCK_NOPARK:-0}" = 1 ] || { rm -f "$BASELINE_FILE"; FORCE_RUNG=""; RESUME_SID=""; }
  env_waits=0; ENV_PROBE=""; ENV_PROBE_STEP=""; BLOCK_NOW=0; SAME_FAULT_SIG=""
  return 0
}
# block_pick: while steps are blocked, the step to run instead of the first open one (§ 14.3 "The choice"):
# deps.py ready --blocked <ids>, logged `skip ahead:` once per choice. None ready: BLOCK_WAIT_IDS = the blocked
# ids and the caller waits on them (block_wait, § 14.4); a blocked step is never attempted while it is blocked.
block_pick() {
  local ids="" first held why=""
  SKIP_PROMPT=""; SKIP_REC=(); BLOCK_WAIT_IDS=""
  if [ -f "$BLOCKED_FILE" ] && block_on; then ids="$(blocked_py ids)"; engine_err_log; fi
  [ -n "$ids" ] || [ -n "$SG_HELD" ] || { SKIP_LAST=""; return 0; }
  # kit 4.7 (OWNER-UX § 6.4.3): open `continue` stage gates hold their steps the way blocked steps do
  first="$(deps_py ready --tasks "$TASKS_FILE" ${ids:+--blocked "$ids"} ${SG_HELD:+--held "$SG_HELD"} | head -n 1)"; engine_err_log
  if [ -n "$first" ]; then
    [ "$first" = "$next_step" ] && return 0
    if [ -n "$ids" ]; then
      held="$(held_up_of ${ids//,/ })"
      if [ "$SKIP_LAST" != "$first:$ids" ]; then
        loop_log "skip ahead: $first (${ids//,/, } blocked; held up: $([ -n "$held" ] && echo "${held//,/, }" || echo none))"
        notify_event skip_ahead "$first" "" "$first; blocked: $ids; held up: $(printf '%s' "$held" | tr ',' '\n' | grep -c .)"
        SKIP_LAST="$first:$ids"
      fi
      why="steps ${ids//,/, } are set aside (blocked) and are not yours"
    fi
    if [ -n "$SG_HELD" ]; then
      if [ "$SG_HELD_LAST" != "$first:$SG_HELD:$SG_STEPS" ]; then
        loop_log "gate held: ${SG_STEPS//,/, } wait for ${SG_HELD//,/, } (continue); next: $first"
        SG_HELD_LAST="$first:$SG_HELD:$SG_STEPS"
      fi
      why="${why:+$why; }steps ${SG_STEPS//,/, } wait for answers at stage gate ${SG_HELD//,/, } and are not yours"
    fi
    next_step="$first"
    SKIP_PROMPT="$(printf '\n\nSkip-ahead: this session does step %s; %s.\n' "$first" "$why")"
    SKIP_REC=("skip_ahead=1" "blocked_by=$ids")
    return 0
  fi
  [ -n "$ids" ] && BLOCK_WAIT_IDS="$ids"
  SKIP_LAST=""
  return 0
}

# ---- stage gates (kit 4.7, OWNER-UX § 6) -----------------------------------------------------
# A gate step ({gate}) never starts a worker session. At each check point the runner asks loopster/engine/gates.py
# `check` what to do: apply answers (or the recommended ones at the default time), open a gate it reached, hold the
# steps an open `continue` gate holds (SG_HELD, SG_STEPS: deps/schedule --held, the skip-ahead clause), or wait
# (wait kind `gate`). A program without a gate step never calls python here (sg_on fails on the grep).
SG_HELD=""; SG_STEPS=""; SG_WAIT=""; SG_UNTIL=0; SG_SIG=""; SG_HELD_LAST=""
sg_on() {
  [ -f "$TASKS_FILE" ] && grep -qE '^- \[.\] \*\*S[0-9a-z]+\*\*.*\{([^}]* )?gate( [^}]*)?\}' "$TASKS_FILE" || return 1
  [ "$HAVE_PY" = 1 ] && [ -f "$LOOPSTER_DIR/engine/gates.py" ] && [ -f "$LOOPSTER_DIR/engine/deps.py" ]
}
sg_is_gate() { [ -n "$1" ] && grep -E "^- \[.\] \*\*$1\*\*" "$TASKS_FILE" | head -n 1 | grep -qE '\{([^}]* )?gate( [^}]*)?\}'; }
gates_py() { python3 -B "$LOOPSTER_DIR/engine/gates.py" "$1" --tasks "$TASKS_FILE" --state-dir "$STATE_DIR" "${@:2}" 2>>"$BLOCK_ERR" 6>&- 9>&- </dev/null; }
# stage_gate_check <serial|parallel> [<running ids>]: 0 = go on (SG_HELD / SG_STEPS set while `continue` gates
# hold steps); 1 = wait at a gate (SG_WAIT, SG_UNTIL: the caller runs stage_gate_wait, no attempt starts).
stage_gate_check() {
  local mode="$1" running="${2:-}" bl="" out act id a b c d w q n=0 again line lines=()
  SG_HELD=""; SG_STEPS=""; SG_WAIT=""; SG_UNTIL=0
  sg_on || { SG_HELD_LAST=""; return 0; }
  if [ -f "$BLOCKED_FILE" ] && block_on; then bl="$(blocked_py ids)"; fi
  while [ "$n" -lt 8 ]; do
    n=$((n + 1)); again=0; SG_HELD=""; SG_STEPS=""; SG_WAIT=""; SG_UNTIL=0
    out="$(gates_py check --mode "$mode" --strategy "$LOOPSTER_GATE_STRATEGY" --timeout "$LOOPSTER_GATE_TIMEOUT" \
      --queue "$REPO_ROOT/$LOOPSTER_OWNER_QUEUE" ${bl:+--blocked "$bl"} ${running:+--running "$running"})"
    engine_err_log
    mapfile -t lines <<<"$out"
    for line in "${lines[@]}"; do
      IFS=$'\t' read -r act id a b c d <<<"$line"
      case "$act" in
        apply) stage_gate_apply "$id" "$a" "$b" "$c"; again=1 ;;
        open)   # open <id> <questions> <default_at|0> <strategy> <affects>
          case "$c" in
            continue|wait) w="$c" ;;
            *) w="$c; default at $(until_hm "$b") UTC" ;;
          esac
          q="questions"; [ "$a" = 1 ] && q="question"
          loop_log "gate open: $id — $a $q ($w); affects ${d//,/, }"
          notify_event gate_open "$id" "${b#0}" "$a $q"
          runner_commit_begin "chore(loopster): gate $id open" "$LOOPSTER_OWNER_QUEUE"
          if loop_commit "chore(loopster): gate $id open" "$LOOPSTER_OWNER_QUEUE"; then runner_commit_end
          else runner_commit_end; loop_log "gate $id: could not commit the owner-queue line; it stays in the working tree"; fi ;;
        idle) loop_log "gate $id: nothing else to run; default at $(utc_of "$a")" ;;
        held) SG_HELD="$id"; SG_STEPS="$a" ;;
        wait) SG_WAIT="$id"; SG_UNTIL="${a:-0}" ;;
      esac
    done
    [ "$again" = 1 ] || break   # answers applied: check again (the next gate, the next step)
  done
  [ -n "$SG_HELD" ] || SG_HELD_LAST=""
  [ -z "$SG_WAIT" ]
}
# stage_gate_apply <id> <answered|default|amended> <answers text> <by | the timeout for a default>: write the answers (gates.py apply), commit
# them as the runner, log the `gate answered:` / `gate default taken:` line.
stage_gate_apply() {
  local id="$1" how="$2" txt="$3" by="$4" msg dflt="" q=""
  case "$how" in
    default) msg="chore(loopster): gate $id default taken"; dflt="--default"; q="$LOOPSTER_OWNER_QUEUE" ;;
    amended) msg="chore(loopster): gate $id amended" ;;
    *) msg="chore(loopster): gate $id answered" ;;
  esac
  runner_commit_begin "$msg" "loopster/TASKS.md" "loopster/PROGRESS.md" ${q:+"$q"}
  if ! gates_py apply --step "$id" $dflt --queue "$REPO_ROOT/$LOOPSTER_OWNER_QUEUE" --metrics "$LOOPSTER_DIR/metrics.jsonl" >/dev/null; then
    engine_err_log; runner_commit_end
    loop_log "gate $id: applying the answers failed; tried again at the next check"
    return 1
  fi
  if loop_commit "$msg" "loopster/TASKS.md" "loopster/PROGRESS.md" ${q:+"$q"}; then runner_commit_end
  else loop_log "gate $id: could not commit the answers; they stay in the working tree (the next start commits them)"; fi
  if [ "$how" = default ]; then
    loop_log "gate default taken: $id — after $by; $txt"
    notify_event gate_default "$id" "" "$txt"
  else
    loop_log "gate answered: $id — $txt (by $by)"
  fi
  [ "$SG_SIG" = "" ] || { SG_SIG=""; wait_state_clear; }
  SG_HELD_LAST=""
  return 0
}
# stage_gate_wait: one wait round (at most 15 s; gate_wait: stop flag, signal, default time, an answer recorded)
stage_gate_wait() {
  local r="waiting for answers to stage gate $SG_WAIT"
  if [ "$SG_SIG" != "$SG_WAIT:$SG_UNTIL" ]; then
    if [ "${SG_UNTIL:-0}" -gt 0 ]; then loop_log "stage gate $SG_WAIT: $r, default at $(utc_of "$SG_UNTIL")"
    else loop_log "stage gate $SG_WAIT: $r"; fi
    SG_SIG="$SG_WAIT:$SG_UNTIL"
  fi
  wait_state_set gate "${SG_UNTIL:-0}" "$r"
  GATE_KIND=gate; GATE_UNTIL="${SG_UNTIL:-0}"
  gate_wait
  GATE_KIND=""
  return 0
}
# in_file_order <comma ids>: those ids in loopster/TASKS.md order, space-separated (ids not in the file are dropped)
in_file_order() {
  local b out=""
  for b in $(grep -o '^- \[.\] \*\*S[0-9a-z]*\*\*' "$TASKS_FILE" | grep -o 'S[0-9a-z]*'); do
    case ",$1," in *",$b,"*) out="${out:+$out }$b" ;; esac
  done
  printf '%s' "$out"
}
until_hm() { date -u -d "@$1" '+%H:%M' 2>/dev/null || date -u -r "$1" '+%H:%M' 2>/dev/null || echo later; }
# block_unblock <id> <why>: § 14.4 unblock — clear it in blocked.json, commit an UNBLOCKED entry, log, notify.
# The return is remembered in loopster/.state/returning ("<program> <id> <blocked secs>") for the metrics of its
# next attempt; that attempt restores its parked files first (block_unpark).
block_unblock() {
  local id="$1" why="$2" since secs=0
  since="$(blocked_entry_field "$id" since)"
  case "$since" in ''|*[!0-9]*) ;; *) secs=$(( $(date +%s) - since )) ;; esac
  blocked_py clear --step "$id" >/dev/null; engine_err_log
  { grep -v -E "^$program $id " "$RETURN_FILE" 2>/dev/null; echo "$program $id $secs"; } >"$RETURN_FILE.tmp" && mv -f "$RETURN_FILE.tmp" "$RETURN_FILE"
  runner_commit_begin "chore(loopster): unblocked $id" "loopster/PROGRESS.md"
  printf '\n### %s — UNBLOCKED — %s\n- Did: %s\n- Handoff: runs next; parked files come back first\n' "$id" "$(date -u '+%Y-%m-%d %H:%M UTC')" "$why" >>"$PROGRESS_FILE"
  if loop_commit "chore(loopster): unblocked $id" "loopster/PROGRESS.md"; then runner_commit_end
  else loop_log "could not commit the UNBLOCKED entry of $id; it stays in the working tree (the next start commits it)"; fi
  loop_log "unblocked: $id — $why; runs next"
  notify_event unblocked "$id" "" "$id; $why"
  SKIP_LAST=""
}
# block_recheck <all|due|<id>>: the § 14.4 check point (no worker alive): every blocked step (all: runner start, after a
# finished step) or those whose next_check is due (due: after any other attempt end, after a wait on blocked), in
# file order. A down connection checks none. Per kind: worker/probe with a probe → the probe (repo root, 60 s);
# worker without one → passes; sandbox → sandbox_check; agent → agents/cli.py check; owner → never by itself.
# LOOPSTER_BLOCK_AFTER=0 with steps still blocked: all are unblocked (the 4.1 order from here on).
block_recheck() {
  local ids id k probe why detail prc a
  [ "$HAVE_PY" = 1 ] && [ -f "$BLOCKED_FILE" ] && [ -f "$LOOPSTER_DIR/engine/blocked.py" ] || return 0
  # a step ticked or deferred meanwhile (the owner's defer, a manual tick) is no longer blocked: it holds nothing back
  blocked_py refresh-held --tasks "$TASKS_FILE" >/dev/null; engine_err_log
  if [ "$(block_secs)" -eq 0 ]; then
    ids="$(blocked_py ids)"; engine_err_log
    for id in $(in_file_order "$ids"); do block_unblock "$id" "LOOPSTER_BLOCK_AFTER=0"; done
    return 0
  fi
  block_on || return 0
  if [ "$1" = due ]; then ids="$(blocked_py check-due --tasks "$TASKS_FILE")"
  elif [ "$1" = all ]; then ids="$(in_file_order "$(blocked_py ids)")"
  else ids="$1"; fi   # <id>: the owner's retry now of that step
  engine_err_log
  [ -n "$ids" ] || return 0
  conn_ok || return 0
  for id in $ids; do
    k="$(blocked_entry_field "$id" kind)"; probe="$(blocked_entry_field "$id" probe)"; why=""; detail=""
    case "$k" in
      worker|probe)
        if [ -n "$probe" ]; then
          (cd "$REPO_ROOT" && ${TIMEOUT_BIN:+"$TIMEOUT_BIN" 60} bash -c "$probe") </dev/null >/dev/null 2>&1 6>&- 9>&-; prc=$?
          if [ "$prc" -eq 0 ]; then why="probe passed"; else detail="probe $probe exited $prc"; fi
        else why="the step gets another try"; fi ;;
      sandbox) if sandbox_check; then why="sandbox available"; else detail="sandbox: $ENV_DETAIL"; fi ;;
      agent) a="$(blocked_entry_field "$id" fault)"; a="${a#agent:}"; a="${a%%:*}"
        if [ -n "$a" ] && python3 -B "$LOOPSTER_DIR/engine/agents/cli.py" check --agent "$a" </dev/null >/dev/null 2>&1 6>&- 9>&-; then why="agent available"
        else detail="${a:-agent} unavailable"; fi ;;
      owner) if [ -n "$RETRY_OWNER" ] && [ "$RETRY_OWNER" = "$id" ]; then why="owner retry now"; else detail="set aside by the owner"; fi ;;
      owner_action)   # kit 4.7 (OWNER-UX § 6d.1): the entry's probe; without one only the owner's retry now
        if [ -n "$probe" ]; then
          (cd "$REPO_ROOT" && ${TIMEOUT_BIN:+"$TIMEOUT_BIN" 60} bash -c "$probe") </dev/null >/dev/null 2>&1 6>&- 9>&-; prc=$?
          if [ "$prc" -eq 0 ]; then why="probe passed"; else detail="waits for the owner; probe $probe exited $prc"; fi
        elif [ -n "$RETRY_OWNER" ] && [ "$RETRY_OWNER" = "$id" ]; then why="owner retry now"
        else detail="waits for the owner: $(blocked_entry_field "$id" reason | sed 's/^owner://')"; fi ;;
      needs)   # kit 4.7 (OWNER-UX § 6d.2): the needs check is its probe (retry now runs it too; resolve skips it once)
        if [ -n "$probe" ] && (cd "$REPO_ROOT" && ${TIMEOUT_BIN:+"$TIMEOUT_BIN" 60} bash -c "$probe") </dev/null >/dev/null 2>&1 6>&- 9>&-; then why="needs met"
        else detail="needs still missing: $(blocked_entry_field "$id" reason | sed 's/^needs://')"; fi ;;
      *) why="the step gets another try" ;;
    esac
    if [ -n "$why" ]; then block_unblock "$id" "$why"
    else
      loop_log "blocked check: $id — still failing ($detail)"
      blocked_py checked --step "$id" --result "$detail" --backoff-max "$(to_seconds "$ENV_BACKOFF_MAX")" >/dev/null; engine_err_log
    fi
  done
  [ -f "$BLOCKED_FILE" ] && { blocked_py refresh-held --tasks "$TASKS_FILE" >/dev/null; engine_err_log; }
  return 0
}
# block_wait_sig: changes when blocked.json, loopster/TASKS.md or the owner's files change (a wait on blocked ends)
block_wait_sig() {
  local f
  for f in "$BLOCKED_FILE" "$TASKS_FILE"; do stat -c '%i %Y %s ' "$f" 2>/dev/null || stat -f '%i %m %z ' "$f" 2>/dev/null; done
  owner_sig
}
# block_wait <comma ids>: § 14.4 "Waiting on blocked" (no step ready, no worker alive): wait state kind=blocked
# until the earliest next_check, one log line per wait, notify + owner-queue line on the first wait of a stretch
# (BLOCK_WAITING, reset when an attempt starts). Polls every 15 s: owner requests, scheduled controls, the stop
# flag; ends early when blocked.json, loopster/TASKS.md or the owner's files change. The caller then re-checks.
block_wait() {
  local ids="$1" d until secs held n q nap sig0
  d="$(blocked_py due)"; engine_err_log
  read -r _ until secs <<<"$d"
  case "$until" in ''|*[!0-9]*) secs=60; until=$(( $(date +%s) + 60 )) ;; esac
  case "$secs" in ''|*[!0-9]*) secs=0 ;; esac
  # a check that is due already did not run (connection down, an engine error): wait one poll, never spin
  if [ "$secs" -le 0 ]; then
    secs="$(to_seconds "$ENV_BACKOFF_MAX")"; case "$secs" in ''|*[!0-9]*|0) secs=15 ;; esac
    [ "$secs" -gt 15 ] && secs=15
    until=$(( $(date +%s) + secs ))
  fi
  held="$(held_up_of ${ids//,/ })"; n="$(printf '%s' "$held" | tr ',' '\n' | grep -c .)"
  wait_state_set blocked "$until" "waiting on blocked ${ids//,/, }"
  loop_log "waiting on blocked: ${ids//,/, } (held up: $n); next check in $(( (secs + 59) / 60 )) min (until $(until_hm "$until") UTC)"
  owner_waiting "$ids"
  if [ "$BLOCK_WAITING" = 0 ]; then
    BLOCK_WAITING=1
    notify_event waiting_blocked "${ids%%,*}" "$until" "${ids//,/ }; held up: $n"
    q="- $(date -u +%Y-%m-%d) · Loopster waits on blocked steps · $program ${ids//,/ } · owner: fix them, then retry now or mark resolved, or defer them · meanwhile: nothing runs; held up: $n steps"
    if ! grep -qxF -- "$q" "$REPO_ROOT/$LOOPSTER_OWNER_QUEUE" 2>/dev/null; then
      runner_commit_begin "chore(loopster): waiting on blocked ${ids//,/ }" "$LOOPSTER_OWNER_QUEUE"
      if owner_queue_add "$q" && loop_commit "chore(loopster): waiting on blocked ${ids//,/ }" "$LOOPSTER_OWNER_QUEUE"; then runner_commit_end
      else loop_log "could not write or commit the owner queue $LOOPSTER_OWNER_QUEUE"; fi
    fi
  fi
  sig0="$(block_wait_sig)"
  while :; do
    apply_owner_requests; problem_actions; schedule_due
    [ "$PA_ACTED" = 1 ] && break
    { [ -f "$STOP_FILE" ] || [ "$stop_signal" -eq 1 ]; } && break
    [ "$(block_wait_sig)" != "$sig0" ] && break
    nap=$(( until - $(date +%s) )); [ "$nap" -gt 0 ] || break
    [ "$nap" -gt 15 ] && nap=15
    sleep "$nap"
  done
  wait_state_clear
  return 0
}
# owner_waiting <comma ids>: kit 4.7 (OWNER-UX § 6d.1): when nothing else can run and steps wait for an owner action,
# one line per change of the list: `waiting for owner: <id> (<what>), …` (the hold and the probes go on as § 14.4)
OWNER_WAIT_LAST=""
owner_waiting() {
  local id r txt=""
  for id in ${1//,/ }; do
    [ "$(blocked_entry_field "$id" kind)" = owner_action ] || continue
    r="$(blocked_entry_field "$id" reason)"; txt="${txt:+$txt, }$id (${r#owner:})"
  done
  [ -n "$txt" ] && [ "$txt" != "$OWNER_WAIT_LAST" ] && loop_log "waiting for owner: $txt"
  OWNER_WAIT_LAST="$txt"
  return 0
}
# block_unpark: at the start of every attempt (after baseline_ensure, before write_resume_note), the step's parked
# work comes back (parking.py unpark; § 14.3). No branch loopster/parked/<id>: nothing is called. Sets UNPARK_NOTE (the
# resume-note reason) and RET_REC (the metrics of a returning attempt: returned, blocked_secs, unparked,
# parked_conflict).
block_unpark() {
  local id="$next_step" out rc st n=0 why ret oq parsed conf=0
  UNPARK_NOTE=""; RET_REC=()
  ret="$(awk -v p="$program" -v s="$id" '$1==p && $2==s {print $3}' "$RETURN_FILE" 2>/dev/null | tail -n 1)"
  if [ -n "$ret" ]; then
    grep -v -E "^$program $id " "$RETURN_FILE" >"$RETURN_FILE.tmp" 2>/dev/null; mv -f "$RETURN_FILE.tmp" "$RETURN_FILE"
    [ -s "$RETURN_FILE" ] || rm -f "$RETURN_FILE"
  fi
  if [ "$HAVE_PY" = 1 ] && [ -n "$id" ] && [ -f "$LOOPSTER_DIR/engine/parking.py" ] \
    && git -C "$REPO_ROOT" show-ref --verify --quiet "refs/heads/loopster/parked/$id"; then
    why="$(git -C "$REPO_ROOT" log -1 --format=%b "loopster/parked/$id" 2>/dev/null | sed -n 's/^Blocked: //p' | head -n 1)"
    out="$(cd "$REPO_ROOT" && python3 -B "$LOOPSTER_DIR/engine/parking.py" unpark --step "$id" --tasks "$TASKS_FILE" \
      --program "$program" --json 2>>"$BLOCK_ERR" 6>&- 9>&-)"; rc=$?
    engine_err_log
    parsed="$(printf '%s' "$out" | python3 -B -c 'import json, sys
try:
    r = json.load(sys.stdin)
except Exception:
    r = {}
print(r.get("status") or "failed")
print(len(r.get("files") or []))
print(", ".join(r.get("conflicts") or []))
print(r.get("owner_queue") or "")
print(r.get("reason") or "no output")' 2>/dev/null)"
    st="$(sed -n 1p <<<"$parsed")"; n="$(sed -n 2p <<<"$parsed")"
    case "$st" in
      restored)
        loop_log "unpark: $id — restored $n files from loopster/parked/$id"
        UNPARK_NOTE="parked work restored from loopster/parked/$id (the step was set aside: ${why:-blocked})" ;;
      conflict)
        conf=1; n=0
        oq="$(sed -n 4p <<<"$parsed")"
        runner_commit_begin "chore(loopster): unpark conflict $id" "loopster/TASKS.md" "$LOOPSTER_OWNER_QUEUE"
        local -a cf=("loopster/TASKS.md")
        if [ -n "$oq" ] && ! grep -qxF -- "$oq" "$REPO_ROOT/$LOOPSTER_OWNER_QUEUE" 2>/dev/null; then
          owner_queue_add "$oq" && cf+=("$LOOPSTER_OWNER_QUEUE") || loop_log "could not write the owner queue $LOOPSTER_OWNER_QUEUE"
        fi
        if loop_commit "chore(loopster): unpark conflict $id" "${cf[@]}"; then runner_commit_end
        else loop_log "could not commit the unpark conflict note of $id; it stays in the working tree (the next start commits it)"; fi
        loop_log "unpark conflict: $id — $(sed -n 3p <<<"$parsed"); branch loopster/parked/$id kept; starting clean" ;;
      none|already|kept) n=0 ;;
      *) n=0; loop_log "unpark failed: $id — $(sed -n 5p <<<"$parsed"); starting the step anyway" ;;
    esac
  fi
  if [ -n "$ret" ]; then
    RET_REC=("returned=1" "blocked_secs=$ret" "unparked=${n:-0}")
    [ "$conf" = 1 ] && RET_REC+=("parked_conflict=1")
  fi
  return 0
}
# block_switch: the step about to start is not the one whose baseline is in loopster/.state/baseline.dirty, and that
# other step is still open with attempt files in the tree (a skip-ahead step's INCOMPLETE/CONTINUE/WAITING handoff
# or an interrupted attempt, then a blocked step returns or LOOPSTER_BLOCK_AFTER=0 unblocks all): its half-work is
# parked on loopster/parked/<id> (kind switch), so the starting step gets a clean tree and that step gets its files back
# from the branch when it runs again (block_unpark). Only with the block clock on or for a returning step; a park
# failure keeps the 4.1 behaviour (the files become the starting step's "dirty before the step") with a log line.
block_switch() {
  local bl bid pid pout prc n
  [ "$HAVE_PY" = 1 ] && [ -n "$next_step" ] && [ -f "$LOOPSTER_DIR/engine/parking.py" ] || return 0
  bl="$(head -n 1 "$BASELINE_FILE" 2>/dev/null)"
  case "$bl" in "# program=$program step="?*) bid="${bl#"# program=$program step="}" ;; *) return 0 ;; esac
  [ "$bid" != "${next_step%dx}" ] || return 0
  block_on || awk -v p="$program" -v s="$next_step" '$1==p && $2==s {f=1} END {exit !f}' "$RETURN_FILE" 2>/dev/null || return 0
  pid="$bid"; grep -q "^- \[ \] \*\*${bid}dx\*\*" "$TASKS_FILE" && pid="${bid}dx"   # its open diagnose step ran last
  grep -q "^- \[ \] \*\*${pid}\*\*" "$TASKS_FILE" || return 0   # done, deferred or gone: its files stay (4.1)
  [ -n "$(attempt_files)" ] || return 0
  pout="$(cd "$REPO_ROOT" && python3 -B "$LOOPSTER_DIR/engine/parking.py" park --step "$pid" --kind switch \
    --reason "set aside: $next_step runs first" --owner-queue "$LOOPSTER_OWNER_QUEUE" 2>>"$BLOCK_ERR" 6>&- 9>&-)"; prc=$?
  engine_err_log
  case "$pout" in
    parked\ *) read -r _ n _ <<<"$pout"
               loop_log "set aside: $pid — $n files parked on loopster/parked/$pid ($next_step runs first)"
               rm -f "$BASELINE_FILE" ;;
    nothing) ;;
    *) [ "$prc" -eq 0 ] && pout="failed: ${pout:-no output}"
       [ -n "$pout" ] || pout="failed: parking.py exited $prc"
       loop_log "park failed: $pid — ${pout#failed: }; its files stay in the tree ($next_step runs first)" ;;
  esac
  return 0
}
# block_drop <id>: after `step done:`, its restored parked branch goes (a branch never restored is the owner's)
block_drop() {
  local r
  [ "$HAVE_PY" = 1 ] && [ -n "$1" ] && [ -f "$LOOPSTER_DIR/engine/parking.py" ] || return 0
  git -C "$REPO_ROOT" show-ref --verify --quiet "refs/heads/loopster/parked/$1" || return 0
  r="$(cd "$REPO_ROOT" && python3 -B "$LOOPSTER_DIR/engine/parking.py" drop --step "$1" 2>>"$BLOCK_ERR" 6>&- 9>&-)"; engine_err_log
  [ "$r" = removed ] && loop_log "parked branch loopster/parked/$1 removed (step done)"
  return 0
}
# block_next_name: the step that runs next as `step done:` names it (the first ready one without the blocked)
block_next_name() {
  local ids nx=""
  if [ -f "$BLOCKED_FILE" ] && block_on; then
    ids="$(blocked_py ids)"
    [ -n "$ids" ] && nx="$(deps_py ready --tasks "$TASKS_FILE" --blocked "$ids" | head -n 1)"
    engine_err_log
  fi
  [ -n "$nx" ] || nx="$(grep -m1 '^- \[ \]' "$TASKS_FILE" | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*' || true)"
  printf '%s' "$nx"
}

# ---- resume of an interrupted attempt (kit 3.0) ---------------------------------------------
kv() { sed -n "s/^$1=//p" "$2" 2>/dev/null | tail -n 1; }
utc_of() { date -u -d "@$1" '+%Y-%m-%d %H:%M UTC' 2>/dev/null || date -u -r "$1" '+%Y-%m-%d %H:%M UTC' 2>/dev/null || echo "$1"; }
file_age() { local m; m="$(stat -c %Y "$1" 2>/dev/null || stat -f %m "$1" 2>/dev/null)" || return 1; echo $(( $(date +%s) - m )); }
# interrupts file: "<program> <step> <interruptions>"
interrupts_get() { awk -v p="$1" -v s="$2" '$1==p && $2==s {print $3; f=1} END{if(!f) print 0}' "$STATE_DIR/interrupts" 2>/dev/null || echo 0; }
interrupts_put() {
  { grep -v -E "^$1 $2 " "$STATE_DIR/interrupts" 2>/dev/null; [ "$3" -gt 0 ] && echo "$1 $2 $3"; } >"$STATE_DIR/interrupts.tmp"
  mv -f "$STATE_DIR/interrupts.tmp" "$STATE_DIR/interrupts"
}

# A worker still running after its runner was killed would share the tree with the next worker:
# TERM it (timeout passes it to the worker's process group), KILL after 30 s. Only when it is from
# this boot and its command line is still a loop worker's (a pid can be reused).
kill_orphan_worker() { # <pid> <boot id> <step>
  local pid="$1" i=0
  [ -n "$pid" ] && [ "$2" = "$(boot_id)" ] || return 0
  ps -ww -o args= -p "$pid" 2>/dev/null | grep -qF -- "$CLAUDE_BIN -p " || return 0
  kill -TERM "$pid" 2>/dev/null
  while kill -0 "$pid" 2>/dev/null && [ "$i" -lt 30 ]; do sleep 1; i=$((i + 1)); done
  if kill -0 "$pid" 2>/dev/null; then kill -KILL -- "-$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null; fi
  loop_log "killed orphan worker $pid of step $3"
}

# Git locks left by a killed git (index.lock, HEAD.lock, refs/heads/*.lock) block every later commit.
# Only locks older than 60 s are removed: a younger one may be the owner's git in another terminal.
# remove_stale_git_locks [<from> <to>]: git locks older than 60 s; with an epoch span (a killed attempt's start
# and kill time, CONTROLS § 3) also younger locks last modified inside it. The owner's git elsewhere is safe.
remove_stale_git_locks() {
  local gd f a m from="${1:-}" to="${2:-}"
  gd="$(git rev-parse --absolute-git-dir 2>/dev/null)" || return 0
  { printf '%s\n' "$gd/index.lock" "$gd/HEAD.lock"; find "$gd/refs/heads" -name '*.lock' -type f 2>/dev/null; } |
    while IFS= read -r f; do
      [ -f "$f" ] || continue
      a="$(file_age "$f")" || continue
      if [ "$a" -le 60 ]; then
        [ -n "$from" ] || continue
        m=$(( $(date +%s) - a )); { [ "$m" -ge "$from" ] && [ "$m" -le "$to" ]; } || continue
      fi
      rm -f "$f" && loop_log "removed stale git lock ${f#"$gd"/} (${a}s old)"
    done
}

# untick_uncommitted <step>: a step is done only when its tick is committed. A tick in loopster/TASKS.md
# that HEAD does not have (worker killed at the safety cap after ticking, a failed commit or hook) is
# undone, so the attempt counts as unfinished and its leftovers stay attempt files for the retry.
# head_has_tick <step>: HEAD's loopster/TASKS.md has the step ticked. Captured first, then grepped: under
# pipefail, `git show … | grep -q` fails on a file larger than the pipe buffer (grep -q exits at the
# first match, git show dies of SIGPIPE), which made every committed tick look uncommitted.
head_has_tick() {
  local committed
  committed="$(git show "HEAD:loopster/TASKS.md" 2>/dev/null)" || return 1
  grep -q "^- \[x\] \*\*$1\*\*" <<<"$committed"
}

untick_uncommitted() {
  grep -q "^- \[x\] \*\*$1\*\*" "$TASKS_FILE" || return 0
  head_has_tick "$1" && return 0
  sed -i.bak "s/^- \[x\] \*\*$1\*\*/- [ ] **$1**/" "$TASKS_FILE" && rm -f "$TASKS_FILE.bak"
  loop_log "un-ticked $1: its tick was never committed"
}

# Called once at start, before recover_interrupted. A leftover loopster/.state/runner-commit (lib.sh) means
# the runner died between one of its own edits (archive, install, diagnose, defer) and the commit:
# commit exactly the marker's paths, nothing else. An uncommitted tick of the interrupted worker's step
# is undone first, so it never rides along. A commit that fails keeps the marker for the next start.
complete_runner_commit() {
  [ -f "$RUNNER_COMMIT_FILE" ] || return 0
  local msg p cs add=() com=()
  msg="$(kv msg "$RUNNER_COMMIT_FILE")"
  while IFS= read -r p; do
    [ -n "$p" ] || continue
    if [ -e "$p" ] || git ls-files --error-unmatch -- "$p" >/dev/null 2>&1; then add+=("$p"); com+=("$p")
    elif git cat-file -e "HEAD:$p" 2>/dev/null; then com+=("$p"); fi   # removed and staged (archive's git mv)
  done < <(sed -n 's/^path=//p' "$RUNNER_COMMIT_FILE")
  cs="$(kv step "$STATE_DIR/current")"; [ -n "$cs" ] && untick_uncommitted "$cs"
  if [ "${#com[@]}" -eq 0 ] || [ -z "$(git status --porcelain -- "${com[@]}" 2>/dev/null)" ]; then
    loop_log "runner-commit marker ($msg): nothing left to commit; dropped"
    runner_commit_end; return 0
  fi
  remove_stale_git_locks
  if { [ "${#add[@]}" -eq 0 ] || git add -- "${add[@]}"; } && git commit -q -m "chore(loopster): complete interrupted runner commit ($msg)" -- "${com[@]}"; then
    loop_log "completed an interrupted runner commit ($msg): ${com[*]}"
    runner_commit_end
  else
    loop_log "could not complete the interrupted runner commit ($msg); loopster/.state/runner-commit kept for the next start"
  fi
}

# raw_info <raw output file>: extract an interrupted attempt's raw output (its live tokens, python3 only)
# into "<raw>.info" and print that path; prints nothing when there is no such file.
raw_info() {
  [ "$HAVE_PY" = 1 ] && [ -n "$1" ] && [ -f "$1" ] || return 0
  python3 "$LOOPSTER_DIR/metrics.py" extract "$1" "$1.txt" "$1.info" 2>/dev/null && echo "$1.info"
}
# activity_keep <raw output file> <program> <step> <attempt> (kit 4.5, OWNER-UX § 6f): the attempt's stream is kept
# as loopster/.state/activity/<program>/<step>-a<n>.jsonl.gz (gzip, LOOPSTER_ACTIVITY_MAX_MB cap, a summary beside it) and
# streams older than LOOPSTER_ACTIVITY_KEEP_DAYS are removed (never the running program's). Best effort, python3 only:
# a failure never changes the attempt's outcome. Before the raw file is removed.
activity_keep() { # <raw> <program> <step> <attempt> [rung]
  case "${1##*/}" in claude-loop-iter.*) ;; *) return 0 ;; esac   # only the runner's own temp files
  [ "$HAVE_PY" = 1 ] && [ -s "$1" ] && [ -n "$3" ] && [ -f "$LOOPSTER_DIR/engine/activity.py" ] || return 0
  python3 -B "$LOOPSTER_DIR/engine/activity.py" keep --loop "$LOOPSTER_DIR" --raw "$1" --program "$2" --step "$3" \
    --attempt "${4:-1}" --rung "${5:-$RUNG}" --max-mb "${LOOPSTER_ACTIVITY_MAX_MB:-20}" --keep-days "${LOOPSTER_ACTIVITY_KEEP_DAYS:-30}" \
    >/dev/null 2>&1 || loop_log "could not keep the stream of $3 attempt ${4:-1} (engine/activity.py keep)"
  return 0
}
# drop_raw <raw output file>: an interrupted attempt's output is not needed once it is handled (only
# the runner's own mktemp files, never another path a damaged state file might name).
drop_raw() { case "${1##*/}" in claude-loop-iter.*) rm -f "$1" "$1.txt" "$1.info" ;; esac; return 0; }

# Called once at start. A leftover loopster/.state/current is an attempt this runner did not see to its
# end. Sets RESUME_STEP/RESUME_RUNG/RESUME_STARTED/RESUME_DETECTED for the step's next attempt.
RESUME_STEP=""; RESUME_RUNG=""; RESUME_STARTED=""; RESUME_DETECTED=""; RESUME_OF_RUNG=""
recover_interrupted() {
  local cur="$STATE_DIR/current" c_prog c_step c_rung n cnt last np w pr why l
  [ -f "$cur" ] || return 0
  c_prog="$(kv program "$cur")"; c_step="$(kv step "$cur")"; c_rung="$(kv rung "$cur")"
  if [ ! -f "$TASKS_FILE" ] || [ -z "$c_step" ] || [ "$c_prog" != "$(program_slug "$TASKS_FILE")" ]; then
    loop_log "dropping the record of an interrupted attempt ($c_prog ${c_step:-?}): not the active program"
    rm -f "$cur"; return 0
  fi
  if [ -z "$(kv recovered "$cur")" ]; then
    kill_orphan_worker "$(kv worker_pid "$cur")" "$(kv boot_id "$cur")" "$c_step"
    remove_stale_git_locks
  fi
  # finished and committed by the worker before the runner went down: nothing to resume
  if head_has_tick "$c_step"; then
    loop_log "interrupted attempt of $c_step had finished"
    ( program="$c_prog"; next_step="$c_step"; RUNG="$c_rung"; BASE_RUNG="$(kv base_rung "$cur")"; TRIAL_ARM="$(kv trial_arm "$cur")"; ATTEMPT="$(kv attempt "$cur")"
      rc=""; start="$(kv started "$cur")"; elapsed=$(( $(date +%s) - ${start:-0} )); info="$(raw_info "$(kv out "$cur")")"; resume_used=0; est_secs=""
      record_attempt "done_orphan" )
    activity_keep "$(kv out "$cur")" "$(kv program "$cur")" "$(kv step "$cur")" "$(kv attempt "$cur")" "$(kv rung "$cur")"
    drop_raw "$(kv out "$cur")"
    attempt_put "$c_prog" "$c_step" 0 -; interrupts_put "$c_prog" "$c_step" 0; rm -f "$RESUME_NOTE" "$cur"
    case "$c_step" in *dx) ;; *) rm -f "$BASELINE_FILE" ;; esac
    return 0
  fi
  # ticked but not committed: the step is not done; the next attempt verifies it again and ticks it
  untick_uncommitted "$c_step"
  # no baseline for this step (kit upgrade): what was dirty when the attempt began is the best guess; a parallel worker
  # has its own worktree and leaves nothing on the main tree
  if [ -z "$(kv worker "$cur")" ] && [ "$(head -n 1 "$BASELINE_FILE" 2>/dev/null)" != "# program=$c_prog step=${c_step%dx}" ] && [ -f "$STATE_DIR/current.dirty" ]; then
    { echo "# program=$c_prog step=${c_step%dx}"; echo "# started=$(kv started "$cur")"
      while IFS= read -r l; do loop_owned "${l:3}" || printf '%s %s\n' "$(git hash-object -- "${l:3}" 2>/dev/null || echo -)" "$l"; done <"$STATE_DIR/current.dirty"
    } >"$BASELINE_FILE"
  fi
  if [ -z "$(kv recovered "$cur")" ]; then
    n=$(( $(interrupts_get "$c_prog" "$c_step") + 1 )); interrupts_put "$c_prog" "$c_step" "$n"
    printf 'recovered=%s\ninterruptions=%s\n' "$(date +%s)" "$n" >>"$cur"
    if [ "$n" -ge 2 ]; then
      read -r cnt last np w cn <<<"$(attempt_get "$c_prog" "$c_step")"
      cnt=$(( ${cnt:-0} + 1 )); np=$(( ${np:-0} + 1 ))
      attempt_put "$c_prog" "$c_step" "$cnt" "$c_rung" "$np" "${w:-0}" "${cn:-0}"
      ( program="$c_prog"; next_step="$c_step"; RUNG="$c_rung"; BASE_RUNG="$(kv base_rung "$cur")"; TRIAL_ARM="$(kv trial_arm "$cur")"; ATTEMPT="$(kv attempt "$cur")"
        rc=""; start="$(kv started "$cur")"; elapsed=$(( $(date +%s) - ${start:-0} )); info="$(raw_info "$(kv out "$cur")")"; resume_used=0
        record_attempt "interrupted" )
      # a step that keeps crashing the machine on the top rung is stuck like any other
      pr="$(kv planned_rung "$cur")"
      why="$(stuck_reason counted "$c_step" "${pr:-$c_rung}" "$cnt" "$np" "${w:-0}" 0)"
      loop_log "step $c_step interrupted $n times: this interruption counts as a failed attempt$( [ -z "$why" ] && [ "$LOOPSTER_ESCALATE" = 1 ] && [ "$LOOPSTER_MODEL_SELECTION" = 1 ] && rung_valid "$c_rung" && echo "; next attempt escalates to $(policy_up "$c_rung")")."
      [ -n "$why" ] && ( program="$c_prog"; step_stuck "$c_step" "$why" )
    fi
    activity_keep "$(kv out "$cur")" "$(kv program "$cur")" "$(kv step "$cur")" "$(kv attempt "$cur")" "$(kv rung "$cur")"
    drop_raw "$(kv out "$cur")"
  fi
  # deferred by the stuck path just now: nothing to resume, the next unchecked step runs
  if ! grep -q "^- \[ \] \*\*${c_step}\*\*" "$TASKS_FILE"; then
    loop_log "interrupted step $c_step is no longer unchecked; not resuming it"
    rm -f "$cur" "$RESUME_NOTE"; return 0
  fi
  RESUME_STEP="$c_step"; RESUME_STARTED="$(kv started "$cur")"; RESUME_DETECTED="$(kv recovered "$cur")"; RESUME_OF_RUNG="$c_rung"
  [ "$(kv interruptions "$cur")" -le 1 ] 2>/dev/null && RESUME_RUNG="$c_rung"
  loop_log "resuming step $c_step (interrupted at $(utc_of "$RESUME_STARTED"))"
}

# loopster/.state/resume-note for the worker (loopster/PROMPT.md step 5): which dirty files are the loop's own
# half-work (attempt files) and which it must never touch. Written for a resumed step, and for any
# attempt that starts with changes an earlier attempt of the same step left.
write_resume_note() {
  local af lf
  af="$(attempt_files)"; lf="$(loop_dirty_list)"
  if [ "$next_step" != "$RESUME_STEP" ] && [ -z "$af" ] && [ -z "$lf" ]; then rm -f "$RESUME_NOTE"; return 0; fi
  {
    echo "step=$next_step"
    echo "program=$program"
    if [ "$next_step" = "$RESUME_STEP" ]; then
      echo "reason=interrupted (the runner or the machine stopped during the attempt)"
      echo "started=$RESUME_STARTED ($(utc_of "$RESUME_STARTED"))"
      echo "detected=$RESUME_DETECTED ($(utc_of "$RESUME_DETECTED"))"
      echo "rung=$RESUME_OF_RUNG"
    else
      if [ -n "$af" ] && [ -n "$UNPARK_NOTE" ]; then echo "reason=$UNPARK_NOTE"
      elif [ -n "$af" ] && [ "$next_step" = "$KILL_NOTE_STEP" ]; then echo "reason=$KILL_NOTE_REASON"
      else case "$next_step" in
        *dx) [ -n "$af" ] && echo "reason=attempts of ${next_step%dx} (the step this one diagnoses) left changes" ;;
        *) [ -n "$af" ] && echo "reason=an earlier attempt of this step left changes" ;;
      esac; fi
      [ -z "$af" ] && echo "reason=Loopster's own files have uncommitted changes"
    fi
    echo "dirty before the step (not Loopster's; never touch):"
    baseline_lines
    echo "dirty now (Loopster files not included):"
    step_dirty_list
    echo "Loopster files (Loopster's own; keep their changes and commit them with your step):"
    [ -n "$lf" ] && printf '%s\n' "$lf"
    echo "attempt files (dirty now, not dirty before; finish or discard only these, and only those this step's work explains: the owner may have changed others meanwhile):"
    [ -n "$af" ] && printf '%s\n' "$af"
    echo "foreign files changed during the attempt (dirty before, content changed since; never discard; mention in PROGRESS):"
    foreign_changed
  } >"$RESUME_NOTE.tmp" && mv -f "$RESUME_NOTE.tmp" "$RESUME_NOTE"
}

# ---- controls (kit 3.7) ----------------------------------------------------------------------
printf '%s' "$START_ENV_LINES" >"$STATE_DIR/env-defaults.tmp" && mv -f "$STATE_DIR/env-defaults.tmp" "$STATE_DIR/env-defaults"
HAVE_CONTROLS=0
if ! command -v python3 >/dev/null 2>&1; then loop_log "controls: python3 missing; overlay ignored"
elif [ ! -f "$LOOPSTER_DIR/controls.py" ]; then loop_log "controls: loopster/controls.py missing; overlay ignored"
else HAVE_CONTROLS=1; fi
load_controls

# ---- parallel steps (kit 4.1, FEATURES §§ 5.2–5.7) ---------------------------------------------------
# Only when LOOPSTER_PARALLEL is auto or above 1 (and python3): at 1 the scheduler is never called and nothing below
# runs, so the 3.x order, log, metrics and files stay byte-identical. The runner dispatches the ready `par` /
# `after:` steps to workers w1..wN, each in its own worktree loopster/.worktrees/<id> on branch loopster/<id>
# (engine/worktrees.py), each with its own output, safety cap, soft-limit line and watchdog. Workers never write
# loopster/TASKS.md or loopster/PROGRESS.md: the runner rebases a DONE branch onto HEAD, fast-forwards the main tree and
# applies the worker's handoff file in one `chore(loopster): record <id> [<id>]` commit. A barrier waits until no
# worker runs and then goes through the serial path, alone, on the main tree.
# Kit 4.13 (CAPACITY.md § 4): before each dispatch engine/capacity.py is asked whether this computer has
# room for one more worker. Running workers are never stopped for lack of room. In auto a step that is ready alone also
# takes the serial path, so a program whose steps all follow each other runs as at 1.
par_engine() { python3 -B "$LOOPSTER_DIR/engine/$1.py" "${@:2}"; }
par_count() { set -- $PAR_WIDS; echo "$#"; }
par_running() { # [<worker to leave out>]: the running steps, comma-separated
  local w ids=""
  for w in $PAR_WIDS; do [ "$w" = "${1:-}" ] || ids+="${ids:+,}$(kv step "$WORKERS_DIR/$w")"; done
  printf '%s' "$ids"
}
par_ready() { # [<at most>]: the ready steps up to the first barrier, one id per line (none: a barrier or nothing is next)
  # kit 4.13: a step whose work is parked (loopster/parked/<id>) gets it back on the main tree only: never listed
  local bl="" parked
  parked="$(git -C "$REPO_ROOT" for-each-ref --format='%(refname:lstrip=4)' refs/heads/loopster/parked 2>/dev/null)"
  # kit 4.2 (§ 14.5): blocked steps and the steps they hold up are never ready (no log call here: stdout = ids)
  block_on && [ -f "$BLOCKED_FILE" ] && bl="$(blocked_py ids)"
  # kit 4.7 (OWNER-UX § 6.4): open `continue` stage gates hold their steps (--held); a gate is never dispatched
  par_engine schedule ready --tasks "$TASKS_FILE" --running "$(par_running)" ${bl:+--blocked "$bl"} ${SG_HELD:+--held "$SG_HELD"} \
    --slots auto --json 2>/dev/null | python3 -c '
import json, sys
try:
    o = json.load(sys.stdin)
except ValueError:
    sys.exit(0)
for s in o.get("steps") or []:
    if s.get("kind") == "barrier":
        break
    if s.get("kind") != "gate" and s["id"] not in sys.argv[1].split():
        print(s["id"])' "$parked" | head -n "${1:-9999}"
}
# par_keep: the steps whose worktree stays through recovery and is reused at dispatch (§ 14.3, § 14.5): blocked ones,
# the one whose block clock runs, the ones released from it and the returning ones (unblocked, not yet dispatched).
# Comma-separated; no log call here (stdout = ids).
par_keep() {
  local ids="" r
  if [ "$HAVE_PY" = 1 ] && [ -f "$BLOCKED_FILE" ] && [ -f "$LOOPSTER_DIR/engine/blocked.py" ]; then ids="$(blocked_py ids)"; fi
  r="$(awk -v p="$program" '$1==p {print $2}' "$RETURN_FILE" 2>/dev/null)"
  for r in $PAR_CLK $PAR_REUSE $r; do case ",$ids," in *",$r,"*) ;; *) ids="${ids:+$ids,}$r" ;; esac; done
  printf '%s' "$ids"
}
# par_order: the ready steps, an unblocked (returning) one first (§ 14.5 "Return")
par_order() {
  local ready ret id out=""
  ready="$(par_ready)"
  ret=" $(awk -v p="$program" '$1==p {printf "%s ", $2}' "$RETURN_FILE" 2>/dev/null)"
  for id in $ready; do case "$ret" in *" $id "*) out="$out $id" ;; esac; done
  for id in $ready; do case "$ret" in *" $id "*) ;; *) out="$out $id" ;; esac; done
  # shellcheck disable=SC2086  # step ids
  [ -n "$out" ] && printf '%s\n' $out
  return 0
}
# par_clock: § 14.5 "Clock" at LOOPSTER_PARALLEL > 1. After a par step's step-scope fault (par_finish) its block clock
# runs while dispatch is held (one tick when its hold ends, as env_fault_wait ticks). At LOOPSTER_BLOCK_AFTER the step is
# blocked without parking (block_step <worktree>) and dispatch resumes; below it, a failing probe holds dispatch
# again (at most 1 min, never past the limit), a passing one (or none) releases the step: it is dispatched again
# into its kept worktree.
par_clock() {
  local now sv="${next_step:-}" prc h
  [ -n "$PAR_CLK" ] || return 0
  now=$(date +%s); [ "$now" -ge "$PAR_CLK_UNTIL" ] || return 0
  { [ -f "$STOP_FILE" ] || [ "$stop_signal" -eq 1 ]; } && return 0
  if ! grep -q "^- \[ \] \*\*${PAR_CLK}\*\*" "$TASKS_FILE"; then PAR_CLK=""; return 0; fi   # done, deferred or gone
  next_step="$PAR_CLK"; BLOCK_KIND="$PAR_CLK_KIND"; BLOCK_FAULT="$PAR_CLK_FAULT"; BLOCK_REASON="$PAR_CLK_REASON"
  BLOCK_NOW=0; block_tick $(( now - PAR_CLK_T0 )); PAR_CLK_T0="$now"
  if [ "$BLOCK_NOW" = 1 ]; then
    ENV_PROBE="$PAR_CLK_PROBE"; ENV_PROBE_STEP="$PAR_CLK"
    if block_step "loopster/.worktrees/$PAR_CLK"; then PAR_CLK=""
    else PAR_CLK_UNTIL=$(( now + 60 )); [ "$PAR_HOLD_UNTIL" -lt "$PAR_CLK_UNTIL" ] && PAR_HOLD_UNTIL="$PAR_CLK_UNTIL"; fi
    ENV_PROBE=""; ENV_PROBE_STEP=""
  elif [ -n "$PAR_CLK_PROBE" ] && { (cd "$REPO_ROOT" && ${TIMEOUT_BIN:+"$TIMEOUT_BIN" 60} bash -c "$PAR_CLK_PROBE") </dev/null >/dev/null 2>&1 6>&- 9>&-; prc=$?; [ "$prc" -ne 0 ]; }; then
    h=60; [ "$BLOCK_LEFT" -gt 0 ] && [ "$BLOCK_LEFT" -lt 60 ] && h="$BLOCK_LEFT"
    PAR_CLK_UNTIL=$(( now + h )); [ "$PAR_HOLD_UNTIL" -lt "$PAR_CLK_UNTIL" ] && PAR_HOLD_UNTIL="$PAR_CLK_UNTIL"
    loop_log "environment fault (probe: $PAR_CLK_PROBE exited $prc); no new dispatch for $([ "$h" -ge 60 ] && echo "1 min" || echo "$h s"), then retrying step $PAR_CLK."
  else
    [ -n "$PAR_CLK_PROBE" ] && loop_log "environment probe passed for step $PAR_CLK: $PAR_CLK_PROBE"
    case " $PAR_REUSE " in *" $PAR_CLK "*) ;; *) PAR_REUSE="${PAR_REUSE:+$PAR_REUSE }$PAR_CLK" ;; esac
    PAR_CLK=""
  fi
  next_step="$sv"
  return 0
}
par_mode() { # LOOPSTER_PARALLEL is auto or above 1, and the engine is installed
  case "$LOOPSTER_PARALLEL" in
    auto) cap_on && [ "${POL_MAX:-0}" -ne 1 ] || return 1 ;;   # one step at a time anyway: no separate copies
    ''|*[!0-9]*) return 1 ;;
    *) [ "$LOOPSTER_PARALLEL" -gt 1 ] || return 1 ;;
  esac
  [ "$HAVE_PY" = 1 ] && [ -f "$LOOPSTER_DIR/engine/schedule.py" ] && [ -f "$LOOPSTER_DIR/engine/worktrees.py" ]
}
par_wanted() { # parallel mode applies now: par_mode and a par step is ready (auto: par_fan)
  par_mode && [ "$(date +%s)" -ge "$PAR_DISK_UNTIL" ] && ! par_main_open || return 1
  # shellcheck disable=SC2046  # step ids
  if [ "$LOOPSTER_PARALLEL" = auto ]; then par_fan $(par_ready 2); else [ -n "$(par_ready 1)" ]; fi
}
par_fan() { # <ready step id>…: auto: two steps are ready, or one with a worktree (kept, or left by a killed runner:
  # par_recover); one alone runs on the main tree
  [ $# -ge 2 ] || { [ $# -eq 1 ] && [ -d "$REPO_ROOT/loopster/.worktrees/$1" ]; }
}
par_main_open() { # a step begun on the main tree is still open: its half-work is there, so it is finished there first
  local b
  b="$(head -n 1 "$BASELINE_FILE" 2>/dev/null)"
  case "$b" in "# program=$program step="?*) grep -q "^- \[ \] \*\*${b#"# program=$program step="}\*\*" "$TASKS_FILE" ;; *) return 1 ;; esac
}
par_free() { # how many more workers the setting and the machine policy leave; this computer is asked in par_take
  local n most pol="${POL_MAX:-0}"
  par_mode || { echo 0; return 0; }   # the owner set 1 meanwhile: the running workers finish, then the main loop goes on
  n="$(par_count)"
  if [ "$LOOPSTER_PARALLEL" = auto ]; then most="$(unchecked_in "$TASKS_FILE")"; else most="$LOOPSTER_PARALLEL"; fi
  [ "$pol" -gt 0 ] && [ "$pol" -lt "$most" ] && most="$pol"
  echo $(( most - n ))
}
# par_take [<kept worktree>]: ask this computer for room for next_step (CAPACITY.md § 4.2). 0 = it may start: TAKE_JOB
# (its entry in the register), TAKE_TOTAL (how many fit at once); 1 = no room now: TAKE_REASON, TAKE_TEXT.
par_take() {
  local out rc l n
  TAKE_JOB=""; TAKE_TOTAL=""; TAKE_MORE=0; TAKE_REASON=""; TAKE_TEXT=""; TAKE_FLOOR=0
  cap_on || return 0   # a number without capacity.py: as in 4.12
  n="$(par_count)"
  out="$(cap_py take --step "$next_step" --pid "$$" --limit "$LOOPSTER_PARALLEL" --running "$n" --policy-max "${POL_MAX:-0}" \
    $([ -n "${1:-}" ] || echo "--disk ${LOOPSTER_MIN_FREE_MB:-0}"))"; rc=$?
  while IFS= read -r l; do
    case "$l" in
      id=*) TAKE_JOB="${l#id=}" ;; total=*) TAKE_TOTAL="${l#total=}" ;; more=*) TAKE_MORE="${l#more=}" ;;
      floor=*) TAKE_FLOOR="${l#floor=}" ;; reason=*) TAKE_REASON="${l#reason=}" ;; text=*) TAKE_TEXT="${l#text=}" ;;
    esac
  done <<<"$out"
  if [ "$rc" -gt 1 ] || [ -z "$TAKE_REASON" ]; then   # no answer: one at a time, as when the figures cannot be read
    TAKE_JOB=""; TAKE_TOTAL=1; TAKE_MORE=0; TAKE_REASON=unreadable; TAKE_TEXT="this computer's figures cannot be read, so one at a time"
    [ "$n" -eq 0 ]; return
  fi
  return "$rc"
}
# par_say <started|refused>: the log line about room, only when the number or the reason is not the one last written
par_say() {
  local n fit
  [ -n "$TAKE_REASON" ] || return 0
  n="$(par_count)"
  if [ "$1" = refused ]; then
    [ "$PAR_SAID" = "$n $TAKE_REASON" ] || loop_log "no more steps start for now: $TAKE_TEXT ($n running)"
    PAR_SAID="$n $TAKE_REASON"; PAR_FULL=1
  elif [ "$n" -eq 0 ]; then
    if [ "$PAR_SAID" != "$TAKE_TOTAL $TAKE_REASON" ]; then
      if [ "$TAKE_REASON" = unreadable ]; then fit="$TAKE_TEXT"
      elif [ "$TAKE_FLOOR" = 1 ]; then fit="one at a time for now: $TAKE_TEXT"
      else fit="$TAKE_TOTAL $([ "$TAKE_TOTAL" = 1 ] && echo fits || echo fit) now, then $TAKE_TEXT"; fi
      loop_log "parallel steps run; $([ "$LOOPSTER_PARALLEL" = auto ] && echo automatic || echo "at most $LOOPSTER_PARALLEL at once"): $fit"
    fi
    PAR_SAID="$TAKE_TOTAL $TAKE_REASON"; PAR_FULL=0
  elif [ "$PAR_FULL" = 1 ] && [ "$TAKE_MORE" -gt 0 ]; then
    loop_log "room again: steps start as they become ready ($n running)"
    PAR_SAID=room; PAR_FULL=0
  fi
}
par_current() { # loopster/.state/current names the oldest running step (3.x readers); none running: removed
  local w best="" bs=0 s
  for w in $PAR_WIDS; do s="$(kv started "$WORKERS_DIR/$w")"; if [ -z "$best" ] || [ "${s:-0}" -lt "$bs" ]; then best="$w"; bs="${s:-0}"; fi; done
  if [ -n "$best" ]; then cp -f "$WORKERS_DIR/$best" "$STATE_DIR/current.tmp" && mv -f "$STATE_DIR/current.tmp" "$STATE_DIR/current"
  else rm -f "$STATE_DIR/current"; fi
}
par_files_rm() { # <worker file>: the worker's own state files
  rm -f "$1" "$1.rc" "$1.rc.t" "$1.kill" "$1.kill.tmp" "$1.turn"
}
par_dispatch() { # <step id>: start the step on the lowest free worker id, in its own worktree (a kept one, § 14.3)
  # 1 = no worktree; 2 = no room on this computer now (kit 4.13)
  local n=1 w wt raw reuse="" ret="" job par
  while case " $PAR_WIDS " in *" w$n "*) true ;; *) false ;; esac; do n=$((n + 1)); done
  w="w$n"; next_step="$1"
  case ",$(par_keep)," in *",$next_step,"*) reuse=--reuse ;; esac
  # kit 4.13: asked before the model is chosen: a refused step is asked again every 5 s, and that choice may write to the log
  if ! par_take "$([ -n "$reuse" ] && [ -d "$REPO_ROOT/loopster/.worktrees/$next_step" ] && echo kept)"; then par_say refused; return 2; fi
  job="$TAKE_JOB"
  choose_rung
  # kit 4.8 (§ 21.4): no candidate fits: set aside like the serial path, never dispatched on a wrong agent
  if [ -n "$VENDOR_DEFER" ]; then cap_done "$job"; vendor_block "$next_step"; FORCE_RUNG=""; return 0; fi
  if ! wt="$(par_engine worktrees create --repo "$REPO_ROOT" --step "$next_step" $reuse 2>&1)"; then
    cap_done "$job"
    PAR_HOLD_UNTIL=$(( $(date +%s) + 60 ))
    loop_log "dispatch: $next_step has no worktree ($(printf '%s' "$wt" | tail -n 1 | head -c 200)); no new dispatch for 1 min"
    return 1
  fi
  iteration=$((iteration + 1))
  PAR_REUSE="$(printf '%s\n' $PAR_REUSE | grep -vx "$next_step" | paste -sd ' ' -)"
  # a returning step (§ 14.4) takes its entry out of loopster/.state/returning; its attempt's metrics say so
  ret="$(awk -v p="$program" -v s="$next_step" '$1==p && $2==s {print $3}' "$RETURN_FILE" 2>/dev/null | tail -n 1)"
  if [ -n "$ret" ]; then
    grep -v -E "^$program $next_step " "$RETURN_FILE" >"$RETURN_FILE.tmp" 2>/dev/null; mv -f "$RETURN_FILE.tmp" "$RETURN_FILE"
    [ -s "$RETURN_FILE" ] || rm -f "$RETURN_FILE"
  fi
  est_secs=""; est_tokens=""; est_src=""
  read -r est_secs est_tokens est_src <<<"$(python3 "$LOOPSTER_DIR/metrics.py" estimate "$LOOPSTER_DIR" "$BASE_RUNG" "$STEP_LINE" 2>/dev/null)"
  raw="$(mktemp "${TMPDIR:-/tmp}/claude-loop-iter.XXXXXX")"
  mkdir -p "$WORKERS_DIR"; par_files_rm "$WORKERS_DIR/$w"
  local wsfx0="$WSFX"; WSFX=" · worker=$w"; brief_prepare; WSFX="$wsfx0"   # kit 4.2 (§ 15.2): the worktree gets the stale report
  tests_prepare   # kit 4.7 (OWNER-UX § 6n): the step's tests level, in the prompt and the environment
  wsfx0="$WSFX"; WSFX=" · worker=$w"; attempt_cap; WSFX="$wsfx0"   # kit 4.12.1: this dispatch's safety cap
  if [ -f "$STATE_DIR/brief-stale" ]; then mkdir -p "$wt/loopster/.state" && cp -f "$STATE_DIR/brief-stale" "$wt/loopster/.state/brief-stale"
  else rm -f "$wt/loopster/.state/brief-stale"; fi
  start=$(date +%s)
  par="$LOOPSTER_PARALLEL"; [ "$par" = auto ] && par="${TAKE_TOTAL:-$(( $(par_count) + 1 ))}"   # metrics.py reads a whole number
  printf 'program=%s\nstep=%s\nrung=%s\nbase_rung=%s\nattempt=%s\nresumed=0\nstarted=%s\nest_secs=%s\nest_tokens=%s\nest_source=%s\nboot_id=%s\nplanned_rung=%s\ntrial_arm=%s\nworker=%s\nworktree=%s\nparallel=%s\niteration=%s\nbefore_sha=%s\nreturned=%s\n' \
    "$program" "$next_step" "$RUNG" "$BASE_RUNG" "$ATTEMPT" "$start" "$est_secs" "$est_tokens" "$est_src" "$(boot_id)" "$PLANNED_RUNG" \
    "$TRIAL_ARM" "$w" "$wt" "$par" "$iteration" "$(git -C "$wt" rev-parse HEAD 2>/dev/null)" "$ret" >"$WORKERS_DIR/$w"
  [ "${#BRIEF_REC[@]}" -gt 0 ] && echo "${BRIEF_REC[0]}" >>"$WORKERS_DIR/$w"
  printf 'tests=%s\ntests_from=%s\ncap=%s\njob=%s\n' "$TESTS_LEVEL" "$TESTS_FROM" "$ATTEMPT_CAP" "$job" >>"$WORKERS_DIR/$w"
  [ "$ATTEMPT_FULL" = 1 ] && echo "cap_full=1" >>"$WORKERS_DIR/$w"
  par_say started
  loop_log "dispatch: $next_step → $w ($RUNG)"
  loop_log "--- iteration $iteration [$program]: step $next_step ($(unchecked_in "$TASKS_FILE") unchecked) on $RUNG, attempt $ATTEMPT --- · worker=$w"
  ( cd "$wt" || exit 1
    CUR_FILE="$WORKERS_DIR/$w"; TURN_STATE="$WORKERS_DIR/$w.turn"; KILL_REASON_FILE="$WORKERS_DIR/$w.kill"; WSFX=" · worker=$w"
    GUARD_STATE="$STATE_DIR/guard-$w.json"; CAP_JOB="$job"
    PAR_ENV=("LOOPSTER_PARALLEL_WORKER=1" "LOOPSTER_STEP_ID=$next_step" "LOOPSTER_WORKTREE=$wt")
    PAR_PROMPT="$(printf '\n\n## Parallel mode: this session\n\nYou are parallel worker %s. Your step is step %s (not the first unchecked step). Your working directory is the git worktree %s on branch loopster/%s. Follow the "Parallel mode" section above: commit your code there, never edit loopster/TASKS.md or loopster/PROGRESS.md, and finish with the handoff file loopster/.state/handoff/%s.md.\n' \
      "$w" "$next_step" "$wt" "$next_step" "$next_step")"
    run_worker "$raw" "${RUNG%%-*}" "${RUNG#*-}" ""; echo "$?" >"$WORKERS_DIR/$w.rc.t"
    echo "account=$ATTEMPT_ACCOUNT" >>"$CUR_FILE"   # the parent records the attempt (FEATURES § 20.3)
    mv -f "$WORKERS_DIR/$w.rc.t" "$WORKERS_DIR/$w.rc"
  ) </dev/null 6>&- 9>&- &
  PAR_WIDS="${PAR_WIDS:+$PAR_WIDS }$w"
  par_current
}
# Merge-back (FEATURES § 5.5, S004). The runner holds the loop lock (loopster/.lock, the repository lock) for its whole
# life and merges one DONE step at a time from its own loop, so nothing else writes the main tree meanwhile: workers
# only write their worktrees and branches, and controls.py applies TASKS actions only while no runner holds the lock.
par_json() { # <field>: the field of the engine's JSON on stdin (a list joined by spaces); nothing when not JSON
  python3 -c '
import json, sys
try:
    v = json.load(sys.stdin).get(sys.argv[1])
except (ValueError, AttributeError):
    sys.exit(0)
print(" ".join(v) if isinstance(v, list) else ("" if v is None else v))' "$1" 2>/dev/null
}
par_merge() { # <worktree>: rebase loopster/<id> onto HEAD, verify there, fast-forward the main tree; 0 = merged,
  # 1 = conflict or a loop-file edit (MERGE_FILES), 2 = a verification check failed (VERIFY_REASON)
  local wt="$1" t0 js
  t0=$(date +%s); MERGE_FILES=""; MERGE_SECS=""; VERIFY_REC=(); VERIFY_REASON=""
  if ! js="$(par_engine worktrees rebase --repo "$REPO_ROOT" --step "$next_step" --json 2>&1)"; then
    MERGE_FILES="$(printf '%s' "$js" | par_json files)"
    [ -n "$MERGE_FILES" ] || MERGE_FILES="(rebase failed: $(printf '%s' "$js" | tail -n 1 | head -c 120))"
    return 1
  fi
  par_verify "$wt" || return 2
  if ! js="$(par_engine worktrees ff --repo "$REPO_ROOT" --step "$next_step" --json 2>&1)"; then
    MERGE_FILES="(fast-forward refused: $(printf '%s' "$js" | par_json reason | head -c 120))"
    return 1
  fi
  MERGE_SECS=$(( $(date +%s) - t0 ))
  loop_log "merge: $next_step fast-forwarded ($(git rev-parse --short HEAD))$WSFX"
}
par_verify() { # <worktree>: § 5.5 step 3, runner verification (§ 2) in the rebased worktree, so it checks the code as
  # it will land; the clause comes from the main HEAD (workers cannot edit TASKS.md). 1 = a check failed.
  [ "${LOOPSTER_VERIFY:-off}" = off ] && return 0
  if [ ! -f "$LOOPSTER_DIR/engine/verify.py" ]; then
    [ "$VERIFY_PY_ERR" = 1 ] || loop_log "verify: needs python3 and loopster/engine/verify.py; off"
    VERIFY_PY_ERR=1; return 0
  fi
  VERIFY_PY_ERR=0
  local line rc res n secs unch changed reason vrung vtok vcost vsecs vres others
  line="$(python3 -B "$LOOPSTER_DIR/engine/verify.py" run --step "$next_step" --loop-dir "$LOOPSTER_DIR" --start-sha "$(head_sha)" \
    --mode "$LOOPSTER_VERIFY" --workdir "$1" --total-timeout "$ITERATION_TIMEOUT" --tsv 2>"$STATE_DIR/verify.err")"; rc=$?
  IFS=$'\x1f' read -r res n secs unch changed reason vrung vtok vcost vsecs vres others <<<"${line//$'\t'/$'\x1f'}"
  if [ "$rc" -gt 1 ] || [ -z "$res" ]; then
    res=error; n=0; secs=0; vrung=""
    reason="verify.py exited $rc: $(head -c 200 "$STATE_DIR/verify.err" | tr '\n' ' ')"
  fi
  secs="${secs%.*}"; secs="${secs:-0}"
  [ "$res" = skipped ] && return 0
  VERIFY_REC=("verify=$res" "verify_secs=$secs" "verify_checks=${n:-0}")
  if [ -n "$vrung" ]; then
    attempt_actor
    python3 "$LOOPSTER_DIR/metrics.py" record "$LOOPSTER_DIR" - kind=verify "program=$program" "step=$next_step" \
      "rung=$vrung" "tokens_total=${vtok:-0}" "cost_usd=$vcost" "secs=${vsecs%.*}" "result=$vres" \
      "account=$ATTEMPT_ACCOUNT" "actor=$ATTEMPT_ACTOR" 2>/dev/null || true
  fi
  case "$res" in
    pass|unchecked) loop_log "verify passed: $next_step — ${n:-0} checks, ${secs}s$([ "$res" = unchecked ] && echo ", ${unch:-0} unchecked")$WSFX" ;;
    fail) VERIFY_REASON="${reason:-a check failed}"; return 1 ;;
    *) loop_log "verify error: $next_step — ${reason:-unknown}$WSFX"; VERIFY_REC=("verify=error" "verify_secs=$secs" "verify_checks=${n:-0}") ;;
  esac
  return 0
}
par_conflict() { # § 5.5 step 4 after an aborted merge-back: branch kept as loopster/conflict/<id>, the step marked serial
  # (a barrier from now on, it runs alone on the main tree) and `Note from runner` under it in its own runner commit
  local files msg="chore(loopster): merge conflict $next_step [$next_step]"
  files="$(par_engine worktrees conflict --repo "$REPO_ROOT" --step "$next_step" --files="${MERGE_FILES:-unknown files}" --json 2>/dev/null | par_json files)"
  [ -f "$STATE_DIR/serial/$next_step" ] || { mkdir -p "$STATE_DIR/serial"; : >"$STATE_DIR/serial/$next_step"; }
  loop_log "merge conflict: $next_step — ${MERGE_FILES:-unknown files}; re-queued to run alone$WSFX"
  [ -n "$files" ] || return 0
  # shellcheck disable=SC2086  # repository-relative paths without spaces (loopster/TASKS.md)
  runner_commit_begin "$msg" $files
  if loop_commit "$msg" $files; then runner_commit_end; else loop_log "could not commit the merge-conflict note of $next_step ($files)$WSFX"; fi
}
par_reopen() { # <worktree>: a DONE step whose verification failed is not merged: its handoff is recorded and the
  # step reopened (Note from verifier, FAILED entry) in one runner commit, as in serial mode; its branch is kept as
  # loopster/stale/<id>-<epoch> and the next attempt starts from the main HEAD
  local msg="chore(loopster): verifier reopened $next_step [$next_step]" files kept
  files="$(par_engine worktrees record --repo "$REPO_ROOT" --worktree "$1" --step "$next_step" --queue "$LOOPSTER_OWNER_QUEUE" --json 2>/dev/null | par_json files)"
  if python3 -B "$LOOPSTER_DIR/engine/verify.py" reopen --step "$next_step" --loop-dir "$LOOPSTER_DIR" --reason "$VERIFY_REASON" 2>>"$STATE_DIR/verify.err"; then
    files="$(printf '%s\n' $files loopster/TASKS.md loopster/PROGRESS.md | sort -u | paste -sd ' ' -)"
  fi
  if [ -n "$files" ]; then
    # shellcheck disable=SC2086  # repository-relative paths without spaces (loopster/TASKS.md, PROGRESS.md, the queue)
    runner_commit_begin "$msg" $files
    if loop_commit "$msg" $files; then runner_commit_end; else loop_log "could not commit the reopening of $next_step ($files)$WSFX"; fi
  fi
  kept="$(par_engine worktrees discard --repo "$REPO_ROOT" --step "$next_step" --json 2>/dev/null | par_json branch)"
  loop_log "verify failed: $next_step — $VERIFY_REASON; reopened, not merged${kept:+ (work kept on branch $kept)}$WSFX"
}
par_orphans() { # kit 4.13: the workers a killed runner left behind end now, before their worktrees go; their places are free
  local f p
  for f in "$WORKERS_DIR"/w*; do
    case "${f##*/}" in *.*) continue ;; esac
    [ -f "$f" ] || continue
    # first the killed runner's own child that waits for this worker, or it reports the end (w<n>.rc) to this runner
    p="$(kv worker_pid "$f")"; [ -n "$p" ] && [ "$(kv boot_id "$f")" = "$(boot_id)" ] && p="$(ps -o ppid= -p "$p" 2>/dev/null | tr -d ' ')" || p=""
    [ -n "$p" ] && [ "$p" -gt 1 ] && pid_runs "$p" runner.sh && kill -KILL "$p" 2>/dev/null
    kill_orphan_worker "$(kv worker_pid "$f")" "$(kv boot_id "$f")" "$(kv step "$f")"
    cap_done "$(kv job "$f")"; drop_raw "$(kv out "$f")"; par_files_rm "$f"
  done
}
par_recover() { # crash recovery (§ 5.3) before dispatching: a worktree left with a DONE handoff merges back now (no new
  # attempt, nothing in metrics: the attempt's numbers died with the old runner); the others go (engine recover),
  # except the worktree of a step blocked.json lists (kit 4.2, § 14.3: par_keep)
  local id wt WSFX=""
  par_orphans
  while read -r id wt; do
    [ -n "$id" ] || continue
    next_step="$id"
    if ! grep -qE "^- \[ \] \*\*$id\*\*" "$TASKS_FILE"; then   # recorded before the crash, or no longer open
      par_engine worktrees discard --repo "$REPO_ROOT" --step "$id" >/dev/null 2>&1
      loop_log "recover: $id is not open; its worktree is removed"
      continue
    fi
    par_merge "$wt"
    case $? in
      0) par_record "$wt" "chore(loopster): record $id [$id]"
         attempt_put "$program" "$id" 0 -; interrupts_put "$program" "$id" 0
         loop_log "recover: $id merged after a restart; recorded"
         [ "$LOOPSTER_WORKTREE_KEEP" = 1 ] || par_engine worktrees remove --repo "$REPO_ROOT" --step "$id" >/dev/null 2>&1 ;;
      1) par_conflict ;;
      *) par_reopen "$wt" ;;
    esac
  done < <(par_engine worktrees recover --repo "$REPO_ROOT" --live "$(par_running)" --keep "$(par_keep)" --json 2>/dev/null | python3 -c '
import json, sys
try:
    o = json.load(sys.stdin)
except ValueError:
    sys.exit(0)
for r in o.get("recovered") or []:
    if r.get("action") == "merge":
        print(r["step"], r["worktree"])' 2>/dev/null)
}
par_record() { # <worktree> <msg>: apply the handoff to the main tree's loop files and commit them; PAR_PROBE = its probe
  local files js
  js="$(par_engine worktrees record --repo "$REPO_ROOT" --worktree "$1" --step "$next_step" --queue "$LOOPSTER_OWNER_QUEUE" --json 2>/dev/null)"
  files="$(printf '%s' "$js" | par_json files)"; PAR_PROBE="$(printf '%s' "$js" | par_json probe)"
  [ -n "$files" ] || return 0
  # shellcheck disable=SC2086  # repository-relative paths without spaces (loopster/TASKS.md, PROGRESS.md, the queue)
  runner_commit_begin "$2" $files
  if loop_commit "$2" $files; then runner_commit_end; else loop_log "could not commit the handoff of $next_step ($files)$WSFX"; fi
}
par_finish() { # <worker id>: its session ended; record the attempt, merge and apply the handoff, free the worker
  local w="$1" f="$WORKERS_DIR/$1" wt it par hres status="" outcome="" cnt last noprog waits conts why="" wait_s ahead=0 mrc hold cap capw
  program="$(kv program "$f")"; next_step="$(kv step "$f")"; RUNG="$(kv rung "$f")"; BASE_RUNG="$(kv base_rung "$f")"
  ATTEMPT="$(kv attempt "$f")"; start="$(kv started "$f")"; PLANNED_RUNG="$(kv planned_rung "$f")"; TRIAL_ARM="$(kv trial_arm "$f")"
  est_secs="$(kv est_secs "$f")"; est_tokens="$(kv est_tokens "$f")"; est_src="$(kv est_source "$f")"
  wt="$(kv worktree "$f")"; it="$(kv iteration "$f")"; par="$(kv parallel "$f")"; out="$(kv out "$f")"
  rc="$(cat "$f.rc" 2>/dev/null)"; case "$rc" in ''|*[!0-9]*) rc=1 ;; esac
  cap_done "$(kv job "$f")" "$rc"   # kit 4.13: its place on this computer is free
  ATTEMPT_ACCOUNT="$(kv account "$f")"; [ -n "$ATTEMPT_ACCOUNT" ] || ATTEMPT_ACCOUNT=default
  resume_used=0; elapsed=$(( $(date +%s) - start )); WSFX=" · worker=$w"; MERGE_SECS=""; PAR_PROBE=""
  local GUARD_STATE="$STATE_DIR/guard-$w.json"   # the worker's loop guard state (FEATURES § 18.2), read by record_attempt
  RET_REC=(); [ -n "$(kv returned "$f")" ] && RET_REC=("returned=1" "blocked_secs=$(kv returned "$f")" "unparked=0")
  BRIEF_REC=(); [ -n "$(kv brief "$f")" ] && BRIEF_REC=("brief=$(kv brief "$f")")
  TESTS_LEVEL="$(kv tests "$f")"; TESTS_FROM="$(kv tests_from "$f")"   # kit 4.7 (§ 6n.1): the metrics fields
  txt="$out.txt"; info="$out.info"
  kill_reason="$(head -n 1 "$f.kill" 2>/dev/null)"
  python3 "$LOOPSTER_DIR/metrics.py" extract "$out" "$txt" "$info" 2>/dev/null || { cp "$out" "$txt" 2>/dev/null; : >"$info"; }
  activity_keep "$out" "$program" "$next_step" "$ATTEMPT"
  failed=0; { [ "$rc" -ne 0 ] || [ "$(sed -n 's/^is_error=//p' "$info" 2>/dev/null | head -n 1)" = "1" ]; } && failed=1
  { printf '%s\n' "----- worker output (iteration $it, $w, step $next_step, exit $rc, ${elapsed}s) -----"
    cat "$txt" 2>/dev/null; printf '%s\n' "----- end worker output -----"; } >>"$LOG_FILE"
  if [ -n "$kill_reason" ]; then loop_log "iteration $it: worker killed by the attempt watchdog ($kill_reason) after ${elapsed}s.$WSFX"
  elif [ "$rc" -eq 124 ]; then
    cap="$(kv cap "$f")"; capw=""; [ "$(kv cap_full "$f")" = 1 ] && capw=" LOOPSTER_FULL_TEST_TIMEOUT"
    loop_log "iteration $it hit the ${cap:-$ITERATION_TIMEOUT} limit (safety cap$capw; session killed) after ${elapsed}s.$WSFX"
  elif [ "$rc" -ne 0 ]; then loop_log "iteration $it: claude exited with status $rc after ${elapsed}s.$WSFX"
  else loop_log "iteration $it finished in ${elapsed}s.$WSFX"; fi
  hres="$(par_engine worktrees handoff --worktree "$wt" --step "$next_step" 2>/dev/null)" && status="${hres#* }"
  [ "$(git rev-list --count "$(kv before_sha "$f")..loopster/$next_step" 2>/dev/null || echo 0)" -gt 0 ] && ahead=1
  read -r cnt last noprog waits conts <<<"$(attempt_get "$program" "$next_step")"
  VERIFY_REC=()
  if [ "$status" = DONE ]; then
    par_merge "$wt"; mrc=$?
    if [ "$mrc" -eq 0 ]; then
      par_record "$wt" "chore(loopster): record $next_step [$next_step]"
      record_attempt done "worker=$w" "parallel=$par" "worktree=1" "merge=ff" "merge_secs=$MERGE_SECS" ${VERIFY_REC[@]+"${VERIFY_REC[@]}"}
      attempt_put "$program" "$next_step" 0 -; interrupts_put "$program" "$next_step" 0
      loop_log "step done: $next_step [$program] — $(progress_of "$TASKS_FILE"), ${elapsed}s; next: $(grep -m1 '^- \[ \]' "$TASKS_FILE" | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*' || true)$WSFX"
      schedule_due
      [ "$LOOPSTER_WORKTREE_KEEP" = 1 ] || par_engine worktrees remove --repo "$REPO_ROOT" --step "$next_step" >/dev/null 2>&1
    elif [ "$mrc" -eq 1 ]; then
      # merge-back conflict: not the worker's fault, not counted; the step runs alone on the main tree next
      record_attempt merge_conflict "worker=$w" "parallel=$par" "worktree=1" "merge=conflict"
      par_conflict
    else
      par_reopen "$wt"; outcome=verify_failed   # counted below, as a serial verify_failed attempt
    fi
  fi
  if [ "$status" != DONE ] || [ "$outcome" = verify_failed ]; then
    case "$status" in ''|DONE) ;; *) par_record "$wt" "chore(loopster): record $next_step [$next_step]" ;; esac
    if [ -n "$outcome" ]; then :
    elif [ -n "$kill_reason" ]; then
      case "$kill_reason" in "owner_kill "*) outcome=owner_kill ;; *) outcome="$kill_reason" ;; esac
    elif [ "$failed" = 1 ] && usage_limit_hit "$txt"; then outcome=limit
    elif [ "$status" = ENV_FAULT ] || grep -qE '^[[:space:]]*LOOP(STER)?_ENV_FAULT[[:space:]]*$' "$txt" 2>/dev/null; then outcome=env_fault  # names: old (marker alias until 5.0)
    elif [ "$status" = WAITING ]; then outcome=waiting
    elif [ "$rc" -eq 124 ]; then outcome=killed
    elif [ "$ahead" = 1 ] || [ -n "$status" ]; then outcome=handoff
    else outcome=no_progress; fi
    case "$outcome:$kill_reason" in
      limit:*)
        wait_s="$(limit_wait_seconds "$txt")"; record_attempt limit "wait_secs=$wait_s" "worker=$w" "parallel=$par" "worktree=1"
        PAR_HOLD_UNTIL=$(( $(date +%s) + wait_s ))
        loop_log "account usage limit reached; waiting $(( (wait_s + 59) / 60 )) min (until $(utc_of "$PAR_HOLD_UNTIL")), then retrying step $next_step (no new dispatch meanwhile).$WSFX"
        notify_wait usage_wait "$wait_s" "$PAR_HOLD_UNTIL" ;;
      env_fault:*)
        # kit 4.2 (§ 14.5): a step-scope fault (connectivity.py scope, the connection check first) runs the step's
        # block clock during the dispatch hold (par_clock); its worktree stays (par_keep). One clock at a time.
        hold=60; BLOCK_SCOPE=machine
        if owner_fault "$next_step" && OWNER_PROBE="$PAR_PROBE" owner_block "loopster/.worktrees/$next_step"; then
          # kit 4.7 (OWNER-UX § 6d.1): an owner action sets the step aside at once, its worktree stays (par_keep),
          # dispatch goes on with the steps that do not depend on it
          [ "$PAR_CLK" = "$next_step" ] && PAR_CLK=""
          record_attempt env_fault "env_kind=owner_action" "worker=$w" "parallel=$par" "worktree=1" "fault_scope=step" "block_secs=0"
        else
        if [ -z "$PAR_CLK" ] || [ "$PAR_CLK" = "$next_step" ]; then
          ENV_PROBE="${PAR_PROBE:-$(env_probe_of "$next_step")}"; ENV_PROBE_STEP="$next_step"
          if block_wait_start worker "worker reported LOOPSTER_ENV_FAULT, see the handoff"; then
            block_tick 0
            PAR_CLK="$next_step"; PAR_CLK_T0=$(date +%s); PAR_CLK_KIND="$BLOCK_KIND"; PAR_CLK_FAULT="$BLOCK_FAULT"
            PAR_CLK_REASON="$BLOCK_REASON"; PAR_CLK_PROBE="$ENV_PROBE"
            if [ "$BLOCK_NOW" = 1 ]; then hold=1
            elif [ "$BLOCK_LEFT" -gt 0 ] && [ "$BLOCK_LEFT" -lt 60 ]; then hold="$BLOCK_LEFT"; fi
            PAR_CLK_UNTIL=$(( PAR_CLK_T0 + hold ))
          fi
          ENV_PROBE=""; ENV_PROBE_STEP=""; BLOCK_NOW=0
        fi
        block_env_rec
        record_attempt env_fault "env_kind=worker" "worker=$w" "parallel=$par" "worktree=1" ${ENV_REC[@]+"${ENV_REC[@]}"}
        [ "$PAR_HOLD_UNTIL" -lt $(( $(date +%s) + hold )) ] && PAR_HOLD_UNTIL=$(( $(date +%s) + hold ))
        loop_log "environment fault (worker: worker reported LOOPSTER_ENV_FAULT, see the handoff); no new dispatch for $([ "$hold" -ge 60 ] && echo "1 min" || echo "$hold s"), then retrying step $next_step.$WSFX"
        fi ;;
      waiting:*)
        record_attempt waiting "worker=$w" "parallel=$par" "worktree=1"
        waits=$((waits + 1)); attempt_put "$program" "$next_step" "$cnt" "$last" "$noprog" "$waits" "$conts"
        why="$(stuck_reason waiting "$next_step" "$PLANNED_RUNG" "$cnt" "$noprog" "$waits" 0)" ;;
      "owner_kill:owner_kill retry")
        record_attempt owner_kill "kill_mode=retry" "worker=$w" "parallel=$par" "worktree=1"
        loop_log "owner kill (mode retry): step $next_step runs again on $RUNG (not counted).$WSFX" ;;
      "owner_kill:owner_kill stop")
        record_attempt owner_kill "kill_mode=stop" "worker=$w" "parallel=$par" "worktree=1"; : >"$STOP_FILE"
        loop_log "owner kill (mode stop): step $next_step not counted; stop flag set (running workers finish first).$WSFX" ;;
      "owner_kill:owner_kill defer")
        record_attempt owner_kill "kill_mode=defer" "worker=$w" "parallel=$par" "worktree=1"
        defer_step "${next_step%dx}" "deferred by the owner (killed)" "owner kill, mode defer" "its commits, if any, stay on a loopster/stale/$next_step-<epoch> branch" ;;
      *)
        cnt=$((cnt + 1)); if [ "$ahead" = 1 ]; then noprog=0; else noprog=$((noprog + 1)); fi
        attempt_put "$program" "$next_step" "$cnt" "$RUNG" "$noprog" "$waits" "$conts"
        why="$(stuck_reason counted "$next_step" "$PLANNED_RUNG" "$cnt" "$noprog" "$waits" 0)"
        esc_to=""
        if [ -z "$why" ] && [ "$LOOPSTER_ESCALATE" = "1" ] && [ "$LOOPSTER_MODEL_SELECTION" = "1" ] && rung_valid "$RUNG" && [ "$(policy_up "$RUNG")" != "$RUNG" ]; then
          esc_to="$(policy_up "$RUNG")"
        fi
        record_attempt "$outcome" ${kill_reason:+"kill_mode=${kill_reason#owner_kill }"} "worker=$w" "parallel=$par" "worktree=1" \
          ${VERIFY_REC[@]+"${VERIFY_REC[@]}"} "entry_status=$status" "escalate_to=$esc_to"
        [ -n "$esc_to" ] && loop_log "step $next_step not finished on $RUNG; $(esc_next "$cnt" "$esc_to").$WSFX" ;;
    esac
    # the worktree goes; commits it made stay on loopster/stale/<id>-<epoch> (engine/worktrees.py recover); a blocked
    # step's, or one whose block clock runs, stays (par_keep)
    par_engine worktrees recover --repo "$REPO_ROOT" --live "$(par_running "$w")" --keep "$(par_keep)" >/dev/null 2>&1
  fi
  # rule 2 (§ 14.2): an attempt that ends without an environment fault (or a usage limit) resets the step's clock
  case "$outcome" in env_fault|limit) ;; *) block_on && [ -f "$BLOCKED_FILE" ] && { blocked_py reset --step "$next_step" >/dev/null; engine_err_log; } ;; esac
  rm -f "$out" "$txt" "$info"; par_files_rm "$f"
  PAR_WIDS="$(printf '%s\n' $PAR_WIDS | grep -vx "$w" | paste -sd ' ' -)"
  par_current
  [ -n "$why" ] && step_stuck "$next_step" "$why"
  WSFX=""; RET_REC=()
  return 0
}
par_run() { # dispatch ready steps while there is room; return when no worker runs and no par step is ready (auto: fewer
  # than two, par_fan). A dispatch hold, or a first worker the machine policy refuses, is waited out here.
  local w free id now fin ready rc look=1 next_look=0 sig="" s waited=0
  par_recover
  PAR_WAIT=0
  while :; do
    fin=0
    for w in $PAR_WIDS; do [ -f "$WORKERS_DIR/$w.rc" ] && { par_finish "$w"; fin=1; look=1; }; done
    # kit 4.2 (§ 14.5): the block clock of a faulted par step; the re-check of blocked steps after every finished worker
    par_clock
    [ "$fin" = 1 ] && [ -f "$BLOCKED_FILE" ] && block_recheck all
    now=$(date +%s)
    # graceful stop, iteration cap, usage-limit or fault hold: no new dispatch, running workers finish
    if [ ! -f "$STOP_FILE" ] && [ "$stop_signal" -eq 0 ] && [ "$now" -ge "$PAR_HOLD_UNTIL" ] \
      && { [ "$MAX_ITERATIONS" -le 0 ] || [ "$iteration" -lt "$MAX_ITERATIONS" ]; }; then
      apply_owner_requests; load_controls
      # kit 4.13: auto nearly always has a free place, so the gates, the scheduler and the computer are asked after a
      # finished worker, when the steps or the blocked ones changed, and otherwise every 5 s
      s="$(for id in "$TASKS_FILE" "$BLOCKED_FILE"; do stat -c '%i %Y %s' "$id" 2>/dev/null || stat -f '%i %m %z' "$id" 2>/dev/null || echo -; done)"
      if [ "$s" != "$sig" ] || [ "$now" -ge "$next_look" ]; then look=1; fi
      if [ "$look" = 1 ]; then
        look=0; sig="$s"; next_look=$((now + 5)); PAR_WAIT=0; rc=0
        free="$(par_free)"
        # kit 4.7 (OWNER-UX § 6.4): stage gates between dispatches
        if [ "$free" -gt 0 ] && pre_attempt_gate && stage_gate_check parallel "$(par_running)"; then
          ready="$(par_order)"
          # auto: one ready step and nothing running: it runs on the main tree (the main loop)
          # shellcheck disable=SC2086  # step ids
          if [ "$LOOPSTER_PARALLEL" = auto ] && [ -z "$PAR_WIDS" ] && ! par_fan $ready; then ready=""; fi
          for id in $ready; do
            # starting many takes a while: a stop and MAX_ITERATIONS count from one to the next
            [ "$free" -gt 0 ] && [ ! -f "$STOP_FILE" ] && [ "$stop_signal" -eq 0 ] \
              && { [ "$MAX_ITERATIONS" -le 0 ] || [ "$iteration" -lt "$MAX_ITERATIONS" ]; } || break
            needs_gate "$id" && continue   # kit 4.7 (OWNER-UX § 6d.2): unmet needs: blocked before any session
            par_dispatch "$id"; rc=$?
            [ "$rc" -eq 0 ] || break
            free=$((free - 1))
          done
          if [ "$rc" -eq 2 ] && [ -z "$PAR_WIDS" ]; then
            # not even the first one: without disk space for a worktree the steps go on one by one on the main tree; the
            # machine policy's places are taken by other projects: wait for one here
            if [ "$TAKE_REASON" = disk ]; then PAR_DISK_UNTIL=$((now + 60))
            else PAR_WAIT=1; waited=1; wait_state_set slot 0 "$TAKE_TEXT"; fi
          fi
        fi
      fi
    fi
    if [ "$waited" = 1 ] && [ "$PAR_WAIT" = 0 ]; then waited=0; wait_state_clear; fi
    if [ -z "$PAR_WIDS" ]; then
      # nothing runs and only a dispatch hold (or the machine policy) keeps the next step back: wait here in 1 s ticks
      # (no engine calls) rather than return, or the main loop re-runs recovery, controls, the gate and the scheduler every
      # round for the whole hold. Ends at once on the stop flag, a stop signal or MAX_ITERATIONS; then dispatch as above.
      [ ! -f "$STOP_FILE" ] && [ "$stop_signal" -eq 0 ] && { [ "$PAR_WAIT" = 1 ] || [ "$(date +%s)" -lt "$PAR_HOLD_UNTIL" ]; } \
        && { [ "$MAX_ITERATIONS" -le 0 ] || [ "$iteration" -lt "$MAX_ITERATIONS" ]; } || break
    fi
    sleep 1
  done
  [ "$waited" = 1 ] && wait_state_clear
  rmdir "$WORKERS_DIR" 2>/dev/null
  return 0
}

# ---- main loop -----------------------------------------------------------------------------
ladder_txt="off"; [ "$LOOPSTER_MODEL_SELECTION" = "1" ] && ladder_txt="on, default $LOOPSTER_DEFAULT_RUNG"
metrics_txt="off (no python3)"; [ "$HAVE_PY" = 1 ] && metrics_txt="on"
loop_log "=== Loopster start: repo=$REPO_ROOT soft limit=$SOFT_LIMIT, safety cap=$ITERATION_TIMEOUT${LOOPSTER_FULL_TEST_TIMEOUT:+, full-test cap=$LOOPSTER_FULL_TEST_TIMEOUT} (${TIMEOUT_BIN:-bash watchdog}) push disabled while running; model ladder $ladder_txt; metrics $metrics_txt ==="
[ -z "$(git status --short 2>/dev/null)" ] || loop_log "note: working tree is not clean at start; the first worker will inspect it"
complete_runner_commit
recover_interrupted

stalls=0
limit_waits=0
env_waits=0
ENV_PROBE=""; ENV_PROBE_STEP=""; ENV_KIND=""; ENV_DETAIL=""
iteration=0
program=""
FORCE_RUNG=""; RESUME_SID=""
wait_state_clear
NOTIFY_OQ_LINES="$(owner_queue_lines)"; NOTIFY_ARMED=1
if [ -n "$ALIVE_PREV_CAUSE" ]; then   # HEALTH.md § 1/§ 6: the earlier run stopped unexpectedly
  loop_log "health: the runner stopped unexpectedly (last seen $ALIVE_PREV_SEEN; $ALIVE_PREV_CAUSE); started again"
  [ -n "$ALIVE_PREV_NOTIFIED" ] || notify_event stopped_unexpectedly "" "" "runner stopped at $ALIVE_PREV_SEEN: $ALIVE_PREV_CAUSE; started again"
fi
while :; do
  apply_owner_requests
  schedule_due
  stop_check
  upgrade_check
  # program_done: the active program has no unchecked step left, so advance_program archives it now.
  done_prog=""; [ -f "$TASKS_FILE" ] && [ "$(unchecked_in "$TASKS_FILE")" -eq 0 ] && done_prog="$(program_slug "$TASKS_FILE" 2>/dev/null)"
  advance_program; arc=$?
  [ -n "$done_prog" ] && { p0="$program"; program="$done_prog"; notify_event program_done; program="$p0"; }
  if [ "$arc" -eq 2 ]; then
    if [ -n "$STOPPED_STAY" ]; then
      loop_log "stop after program $STOPPED_AFTER: archived; owner asked to stop after it; the stop flag is set, so the runner stays stopped (the next queued program starts on the next loopster/start.sh)."
    else
      loop_log "stop after program $STOPPED_AFTER: archived; owner asked to stop after it (the next queued program starts on the next loopster/start.sh)."
    fi
    loop_log "=== Loopster end ==="
    exit 7
  fi
  if [ "$arc" -ne 0 ]; then
    loop_log "No unchecked steps and no queued program. Stopping."
    NOTIFY_FINAL=1; notify_event all_done
    break
  fi
  current="$(program_slug "$TASKS_FILE")"
  if [ "$current" != "$program" ]; then program="$current"; stalls=0; FORCE_RUNG=""; RESUME_SID=""; rm -rf "$STATE_DIR/fallback-skip"; loop_log "active program: $program"; fi
  load_controls

  if [ "$MAX_ITERATIONS" -gt 0 ] && [ "$iteration" -ge "$MAX_ITERATIONS" ]; then
    loop_log "MAX_ITERATIONS=$MAX_ITERATIONS reached; stopping."
    exit 3
  fi
  # Owner hold, outside the run windows or a budget guard: wait without starting an attempt (not an iteration).
  if ! pre_attempt_gate; then
    [ "$GATE_KIND" = slot ] || slot_unwait
    if [ "$GATE_KIND:$GATE_UNTIL:$GATE_REASON" != "$GATE_SIG" ]; then loop_log "$GATE_LINE"; GATE_SIG="$GATE_KIND:$GATE_UNTIL:$GATE_REASON"; fi
    wait_state_set "$GATE_KIND" "$GATE_UNTIL" "$GATE_REASON"
    gate_wait
    continue
  fi
  if [ -n "$GATE_SIG" ]; then GATE_SIG=""; wait_state_clear; fi
  # Parallel steps (kit 4.1): not at LOOPSTER_PARALLEL=1, only while a `par`/`after:` step is ready (auto: two)
  SKIP_PROMPT=""; SKIP_REC=(); RET_REC=(); BRIEF_PROMPT=""; BRIEF_ENV=(); BRIEF_REC=(); TESTS_LEVEL=""; TESTS_FROM=""
  # kit 4.2 (§ 14.4): re-check blocked steps — all at runner start and after a finished step, else the due ones
  problem_actions   # kit 4.2 (§ 14.7): the owner's retry-now, resolve and skip, handed over by apply_owner_requests
  block_recheck "$BLOCK_RECHECK"; BLOCK_RECHECK=due
  signin_daily      # kit 4.7 (OWNER-UX § 6d.3): at most once a day
  # kit 4.7 (OWNER-UX § 6.4): stage gates — apply answers and defaults, open a gate the loop reached, wait at one
  sg_mode=serial; par_mode && sg_mode=parallel
  if ! stage_gate_check "$sg_mode"; then slot_release; stage_gate_wait; continue; fi
  if [ -n "$SG_SIG" ]; then SG_SIG=""; wait_state_clear; fi
  if par_wanted; then par_run; slot_release; BLOCK_RECHECK=all; stop_check; continue; fi
  iteration=$((iteration + 1))

  remaining="$(unchecked_in "$TASKS_FILE")"
  next_step="$(grep -m1 '^- \[ \]' "$TASKS_FILE" | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')"
  block_pick   # kit 4.2: steps are blocked → the first step ready without them (skip ahead, § 14.3)
  if [ -n "$BLOCK_WAIT_IDS" ]; then   # nothing is ready without the blocked steps: wait on them, then re-check
    slot_release; iteration=$((iteration - 1))
    block_wait "$BLOCK_WAIT_IDS"
    continue
  fi
  if sg_is_gate "$next_step"; then   # kit 4.7: a stage gate never gets a worker session
    slot_release; iteration=$((iteration - 1))
    if [ "$SG_SIG" != "stuck:$next_step" ]; then
      loop_log "stage gate $next_step is next but cannot be opened (needs python3 and loopster/engine/gates.py; see the lines above); waiting"
      SG_SIG="stuck:$next_step"
    fi
    wait_state_set gate 0 "stage gate $next_step cannot be opened"
    GATE_KIND=gate; GATE_UNTIL=0; gate_wait; GATE_KIND=""
    continue
  fi
  # kit 4.7 (OWNER-UX § 6d.2): unmet `needs:` prerequisites block the step before any session (skip ahead)
  if needs_gate "$next_step"; then slot_release; iteration=$((iteration - 1)); BLOCK_RECHECK=due; continue; fi
  BLOCK_WAITING=0
  choose_rung
  if [ -n "$VENDOR_DEFER" ]; then   # kit 4.8 (§ 21.4): no candidate fits: set aside, never run on a wrong agent
    vendor_block "$next_step"; slot_release; iteration=$((iteration - 1)); BLOCK_RECHECK=due; FORCE_RUNG=""; continue
  fi
  resume_used=0
  # the first interruption is not counted: the resumed attempt keeps the interrupted attempt's rung
  if [ "$next_step" = "$RESUME_STEP" ] && [ -n "$RESUME_RUNG" ] && rung_valid "$RESUME_RUNG"; then RUNG="$RESUME_RUNG"; fi
  if [ -n "$FORCE_RUNG" ]; then RUNG="$FORCE_RUNG"; fi
  # Limit fallback (kit 4.1, FEATURES § 6.5): while Claude waits, an eligible step runs on LOOPSTER_LIMIT_FALLBACK;
  # an ineligible one waits for Claude (never skipping ahead). Not reached with LOOPSTER_LIMIT_FALLBACK empty.
  FALLBACK_ATTEMPT=0
  if [ "$CLAUDE_WAIT_END" -gt 0 ]; then
    if [ "$(date +%s)" -ge "$CLAUDE_WAIT_END" ]; then CLAUDE_WAIT_END=0
    elif [ "${RUNG%%:*}" != "$RUNG" ] && [ "${RUNG%%:*}" != claude ]; then :   # another agent's rung: Claude's limit does not hold it (S025)
    elif [ "${RUNG%%:*}" = "$RUNG" ] && vendor_on && [ "$LOOPSTER_VENDOR_POLICY" != pinned ] && [ -z "$FORCE_RUNG" ] \
      && [ ! -e "$STATE_DIR/fallback-skip/$next_step" ] && vendor_checkable && vendor_query limit --planned "$RUNG" --limited claude && [ -n "$VQ_RUNG" ]; then
      # kit 4.8 (§ 21.4): the usage-limit chain, first the tier's later candidates of other vendors
      loop_log "vendor switch: $next_step $RUNG → $VQ_RUNG (usage limit)"
      RUNG="$VQ_RUNG"; FALLBACK_ATTEMPT=1; resume_used=0; RESUME_SID=""
      notify_event limit_fallback "${next_step:-}" "$CLAUDE_WAIT_END"
    elif [ "$LOOPSTER_VENDOR_POLICY" = pinned ] && [ -n "$LOOPSTER_LIMIT_FALLBACK" ]; then
      [ "$PINNED_LOGGED" = 1 ] || loop_log "vendor: LOOPSTER_VENDOR_POLICY=pinned ignores LOOPSTER_LIMIT_FALLBACK; the usage limit is waited out"
      PINNED_LOGGED=1
      slot_release; iteration=$((iteration - 1)); FORCE_RUNG=""
      claude_wait
      continue
    elif fallback_ok; then
      RUNG="$LOOPSTER_LIMIT_FALLBACK"; FALLBACK_ATTEMPT=1; resume_used=0; RESUME_SID=""
      loop_log "limit fallback: ${next_step:-?} on $RUNG while Claude waits (until $(date -u -d "@$CLAUDE_WAIT_END" '+%H:%M UTC' 2>/dev/null || date -u -r "$CLAUDE_WAIT_END" '+%H:%M UTC' 2>/dev/null))"
      notify_event limit_fallback "${next_step:-}" "$CLAUDE_WAIT_END"
    else
      slot_release; iteration=$((iteration - 1)); FORCE_RUNG=""
      claude_wait
      continue
    fi
  fi
  # Environment fault before a worker starts (low disk, failing probe): wait, then check again.
  if ! env_precheck; then
    slot_release
    iteration=$((iteration - 1))
    env_fault_wait_block "$ENV_KIND" "$ENV_DETAIL"
    continue
  fi
  resume="$RESUME_SID"; [ -n "$resume" ] && resume_used=1
  FORCE_RUNG=""; RESUME_SID=""
  est_secs=""; est_tokens=""; est_src=""
  if [ "$HAVE_PY" = 1 ]; then
    read -r est_secs est_tokens est_src <<<"$(python3 "$LOOPSTER_DIR/metrics.py" estimate "$LOOPSTER_DIR" "$BASE_RUNG" "$STEP_LINE" 2>/dev/null)"
  fi
  before_sha="$(head_sha)"
  out="$(mktemp "${TMPDIR:-/tmp}/claude-loop-iter.XXXXXX")"; txt="$out.txt"; info="$out.info"

  block_switch   # kit 4.2: another open step's half-work is set aside first (§§ 14.3–14.4)
  dirty_list >"$STATE_DIR/current.dirty"
  baseline_ensure "$program" "${next_step%dx}"   # a diagnose step <id>dx works on <id>'s baseline
  block_unpark   # kit 4.2: a step set aside earlier gets its parked work back (§ 14.3)
  write_resume_note; KILL_NOTE_STEP=""
  rm -f "$KILL_FILE" "$KILL_REASON_FILE"   # an owner kill left for an earlier attempt never hits this one
  brief_prepare   # kit 4.2 (§ 15.3): the stale check, prompt paragraph and environment of a program with a brief
  tests_prepare   # kit 4.7 (OWNER-UX § 6n): the step's tests level, in the prompt and the environment
  attempt_cap     # kit 4.12.1: the attempt's safety cap (LOOPSTER_FULL_TEST_TIMEOUT for a full-test step)
  start=$(date +%s)
  printf 'program=%s\nstep=%s\nrung=%s\nbase_rung=%s\nattempt=%s\nresumed=%s\nstarted=%s\nest_secs=%s\nest_tokens=%s\nest_source=%s\nboot_id=%s\nplanned_rung=%s\ntrial_arm=%s\n' \
    "$program" "$next_step" "$RUNG" "$BASE_RUNG" "$ATTEMPT" "$resume_used" "$start" "$est_secs" "$est_tokens" "$est_src" "$(boot_id)" "$PLANNED_RUNG" "$TRIAL_ARM" >"$STATE_DIR/current"
  printf 'tests=%s\ntests_from=%s\ncap=%s\n' "$TESTS_LEVEL" "$TESTS_FROM" "$ATTEMPT_CAP" >>"$STATE_DIR/current"   # kit 4.7 (§ 6n, § 6n.1); cap: 4.12.1
  case "$RUNG" in *:*) echo "agent=${RUNG%%:*}" >>"$STATE_DIR/current" ;; esac
  [ -n "$TIER" ] && echo "tier=$TIER" >>"$STATE_DIR/current"   # kit 4.8 (§ 21.1)
  [ -n "$SKIP_PROMPT" ] && printf 'skip_ahead=1\nblocked=%s\n' "${SKIP_REC[1]#blocked_by=}" >>"$STATE_DIR/current"
  ladder_note=""; [ "$LOOPSTER_MODEL_SELECTION" = "1" ] && ladder_note=" on $RUNG, attempt $ATTEMPT${resume:+, resumed}"
  loop_log "--- iteration $iteration [$program]: step ${next_step:-?} ($remaining unchecked)$ladder_note ---"
  cap_main_tree
  run_worker "$out" "${RUNG%%-*}" "${RUNG#*-}" "$resume"; rc=$?
  cap_done "$CAP_JOB" "$rc"; CAP_JOB=""
  slot_release   # before the post-attempt work: a long apply or commit never holds a machine slot
  elapsed=$(( $(date +%s) - start ))
  kill_reason="$(head -n 1 "$KILL_REASON_FILE" 2>/dev/null)"; kill_outcome=""; kill_mode=""

  ASFX=""
  case "$RUNG" in
  *:*) # another agent (FEATURES § 6.2): its adapter writes the same txt and info files; engine/prices.py prices it (§ 20.2)
    rung_split "$RUNG"; ASFX=" · agent=$R_AGENT"
    python3 -B "$LOOPSTER_DIR/engine/agents/cli.py" parse --agent "$R_AGENT" --raw "$out" --txt "$txt" --info "$info" --rc "$rc" >/dev/null 2>&1 \
      || { cp "$out" "$txt"; : >"$info"; }
    python3 -B "$LOOPSTER_DIR/engine/fallback.py" price --info "$info" --rung "$RUNG" --prices "${LOOPSTER_AGENT_PRICES:-}" >/dev/null 2>&1 || true ;;
  *)
  R_AGENT=claude
  if [ "$HAVE_PY" = 1 ]; then
    python3 "$LOOPSTER_DIR/metrics.py" extract "$out" "$txt" "$info" 2>/dev/null || { cp "$out" "$txt"; : >"$info"; }
  else
    cp "$out" "$txt"; : >"$info"
  fi ;;
  esac
  activity_keep "$out" "$program" "$next_step" "$ATTEMPT"
  session_id="$(sed -n 's/^session_id=//p' "$info" 2>/dev/null | head -n 1)"
  failed=0   # the session ended in an error (exit status, or is_error in the JSON result)
  if [ "$rc" -ne 0 ] || [ "$(sed -n 's/^is_error=//p' "$info" 2>/dev/null | head -n 1)" = "1" ]; then failed=1; fi

  {
    printf '%s\n' "----- worker output (iteration $iteration, exit $rc, ${elapsed}s) -----"
    cat "$txt"
    printf '%s\n' "----- end worker output -----"
  } >>"$LOG_FILE"
  tail -n 3 "$txt"

  if [ -n "$kill_reason" ]; then
    loop_log "iteration $iteration: worker killed by the attempt watchdog ($kill_reason) after ${elapsed}s."
  elif [ "$rc" -eq 124 ]; then
    capw=""; [ "$ATTEMPT_FULL" = 1 ] && capw=" LOOPSTER_FULL_TEST_TIMEOUT"
    loop_log "iteration $iteration hit the $ATTEMPT_CAP limit (safety cap$capw; session killed) after ${elapsed}s."
  elif [ "$rc" -ne 0 ]; then
    loop_log "iteration $iteration: claude exited with status $rc after ${elapsed}s."
  else
    loop_log "iteration $iteration finished in ${elapsed}s."
  fi
  [ -n "$next_step" ] && untick_uncommitted "$next_step"

  # Attempt watchdog kill (kit 3.7, CONTROLS § 3). The runner reads .state/kill-reason, never the rc. A step
  # that was committed as finished before the kill took effect is simply done. Retry: same step, same rung,
  # not counted. Stop: not counted, stop flag set. Defer: the step is deferred, the runner moves on.
  # Escalate and the caps are counted below like a safety-cap kill (the next attempt escalates).
  if [ -n "$kill_reason" ]; then
    rm -f "$KILL_REASON_FILE" "$KILL_FILE"
    if [ -n "$next_step" ] && grep -qE "^- \[[x~]\] \*\*${next_step}\*\*" "$TASKS_FILE"; then
      loop_log "step $next_step was finished before the kill took effect ($kill_reason); counted as done."
    else
      remove_stale_git_locks "$start" "$(date +%s)"
      case "$kill_reason" in "owner_kill "*) kill_outcome=owner_kill; kill_mode="${kill_reason#owner_kill }" ;; *) kill_outcome="$kill_reason" ;; esac
      KILL_NOTE_STEP="$next_step"; KILL_NOTE_REASON="$(kill_reason_text "$kill_reason")"
    fi
  fi
  if [ "$kill_mode" = retry ] || [ "$kill_mode" = stop ] || [ "$kill_mode" = defer ]; then
    record_attempt owner_kill "kill_mode=$kill_mode"
    rm -f "$out" "$txt" "$info" "$STATE_DIR/current" "$RESUME_NOTE"; RESUME_STEP=""; RESUME_RUNG=""
    case "$kill_mode" in
      retry)
        FORCE_RUNG="$RUNG"; iteration=$((iteration - 1))
        loop_log "owner kill (mode retry): step $next_step runs again on $RUNG (not counted)."
        continue ;;
      stop)
        : >"$STOP_FILE"
        loop_log "owner kill (mode stop): step $next_step not counted; stop flag set (loopster/start.sh runs it again on $RUNG)."
        loop_log "=== Loopster end ==="
        exit 7 ;;
      defer)
        kill_files="$(attempt_files | cut -c4- | paste -sd ' ' -)"   # before defer_step drops the baseline
        defer_step "${next_step%dx}" "deferred by the owner (killed)" "owner kill, mode defer" "attempt files left in the tree: ${kill_files:-none}"
        continue ;;
    esac
  fi

  # A signal stopped the runner and the worker ended with it, step not ticked (shutdown, tmux kill):
  # not the step's fault. Count nothing, keep loopster/.state/current: the next start resumes the step.
  if [ "$stop_signal" -eq 1 ] && [ "$rc" -ne 0 ] && grep -q "^- \[ \] \*\*${next_step}\*\*" "$TASKS_FILE"; then
    record_attempt "interrupted"
    rm -f "$out" "$txt" "$info"
    loop_log "step $next_step interrupted by signal; it resumes on the next start."
    loop_log "=== Loopster end ==="
    exit 7
  fi
  rm -f "$STATE_DIR/current" "$RESUME_NOTE"; RESUME_STEP=""; RESUME_RUNG=""

  # Fable hit its usage limit: resume the same session on the fallback rung at once (no wait); Fable is
  # skipped until its reset. If the fallback also hits a limit, the plain wait below applies.
  if [ -z "$kill_outcome" ] && [ "$failed" = 1 ] && [ "${RUNG%%-*}" = "fable" ] && usage_limit_hit "$txt"; then
    fs="$(limit_reset_seconds "$txt")"; fs="${fs:-$(to_seconds "$FABLE_FALLBACK_WAIT")}"
    echo $(( $(date +%s) + fs )) >"$STATE_DIR/fable-blocked-until"
    record_attempt "limit_fable"
    rm -f "$out" "$txt" "$info"
    FORCE_RUNG="${FABLE_FALLBACK_RUNG:-$LOOPSTER_FABLE_FALLBACK}"; RESUME_SID="$session_id"
    iteration=$((iteration - 1))
    loop_log "Fable usage limit reached at step ${next_step:-?}; continuing ${session_id:+the same session }on $FORCE_RUNG now (Fable skipped for $(( (fs + 59) / 60 )) min)."
    continue
  fi

  # Another agent's usage limit (FEATURES § 6.5): a fallback attempt marks the agent waiting and the step waits
  # for Claude (no fallback-skip: not the step's fault); a ladder rung of that agent waits as in 3.x below.
  limit_now=0; AL_SECS=""; AL_BILLING=""
  if [ -z "$kill_outcome" ] && [ "$failed" = 1 ]; then
    case "$RUNG" in *:*) agent_limit "$txt" "$rc" && limit_now=1 ;; *) usage_limit_hit "$txt" && limit_now=1 ;; esac
  fi
  if [ "$limit_now" = 1 ] && [ "$FALLBACK_ATTEMPT" = 1 ]; then
    fb_until=$(( $(date +%s) + ${AL_SECS:-$(to_seconds "$LIMIT_FALLBACK_WAIT")} ))
    mkdir -p "$STATE_DIR/agents"; echo "$fb_until" >"$STATE_DIR/agents/$R_AGENT.limit"
    record_attempt "limit" "wait_secs=$(( fb_until - $(date +%s) ))"
    rm -f "$out" "$txt" "$info"
    iteration=$((iteration - 1))
    loop_log "limit fallback: $R_AGENT limit until $(date -u -d "@$fb_until" '+%H:%M UTC' 2>/dev/null || date -u -r "$fb_until" '+%H:%M UTC' 2>/dev/null); waiting for Claude"
    continue
  fi

  # Account usage limit: not the step's fault and not a stall. Wait for the reset, retry the same step
  # (a half-done attempt is picked up like a timed-out one: loopster/PROMPT.md dirty-tree rule).
  if [ "$limit_now" = 1 ]; then
    limit_waits=$((limit_waits + 1))
    if [ "$LIMIT_MAX_WAITS" -gt 0 ] && [ "$limit_waits" -gt "$LIMIT_MAX_WAITS" ]; then
      record_attempt "limit"
      rm -f "$out" "$txt" "$info"
      loop_log "usage limit still in force after $LIMIT_MAX_WAITS waits; stopping."
      exit 6
    fi
    case "$RUNG" in *:*) wait_s="${AL_SECS:-$(to_seconds "$LIMIT_FALLBACK_WAIT")}" ;; *) wait_s="$(limit_wait_seconds "$txt")" ;; esac
    record_attempt "limit" "wait_secs=$wait_s"
    rm -f "$out" "$txt" "$info"
    iteration=$((iteration - 1))
    wait_of="$limit_waits"; [ "$LIMIT_MAX_WAITS" -gt 0 ] && wait_of="$limit_waits/$LIMIT_MAX_WAITS"
    # a Claude limit with LOOPSTER_LIMIT_FALLBACK set: the next attempts decide between the fallback and the wait
    # kit 4.8 (§ 21.4): also when tiers.conf names another vendor (the usage-limit chain), never under pinned
    if { [ -n "$LOOPSTER_LIMIT_FALLBACK" ] || { [ "$TIERS_OTHER" = 1 ] && [ "$LOOPSTER_VENDOR_POLICY" != pinned ]; }; } && [ -z "$ASFX" ]; then
      CLAUDE_WAIT_END=$(( $(date +%s) + wait_s )); CLAUDE_WAIT_OF="$wait_of"
      continue
    fi
    until_txt="$(date -u -d "@$(( $(date +%s) + wait_s ))" '+%H:%M UTC' 2>/dev/null || echo 'the reset')"
    wait_of="$limit_waits"; [ "$LIMIT_MAX_WAITS" -gt 0 ] && wait_of="$limit_waits/$LIMIT_MAX_WAITS"
    loop_log "account usage limit reached; waiting $(( (wait_s + 59) / 60 )) min (until $until_txt), then retrying step ${next_step:-?} (wait $wait_of)."
    wait_end=$(( $(date +%s) + wait_s ))
    wait_state_set usage "$wait_end" "usage limit"
    notify_wait usage_wait "$wait_s" "$wait_end"
    while [ "$(date +%s)" -lt "$wait_end" ]; do
      schedule_due
      { [ -f "$STOP_FILE" ] || [ "$stop_signal" -eq 1 ]; } && break
      sleep 15
    done
    wait_state_clear
    continue
  fi
  limit_waits=0

  # Environment fault (database down, network, API overloaded, claude missing): not the step's fault.
  # Wait with back-off and retry the same step on the same rung; never escalate, count or stall.
  ENV_KIND=""
  if [ -z "$kill_outcome" ] && ! grep -q "^- \[x\] \*\*${next_step}\*\*" "$TASKS_FILE"; then
    if grep -qE '^[[:space:]]*LOOP(STER)?_ENV_FAULT[[:space:]]*$' "$txt"; then  # names: old (marker alias until 5.0)
      ENV_KIND=worker; ENV_DETAIL="worker reported LOOPSTER_ENV_FAULT, see loopster/PROGRESS.md"
      ENV_PROBE="$(env_probe_of "$next_step")"; ENV_PROBE_STEP="$next_step"
    elif [ -n "$AL_BILLING" ]; then   # kit 4.11: an API-key agent out of credits: only the owner can top them up
      ENV_KIND=billing; ENV_DETAIL="$R_AGENT is out of credits or its billing is off ($AL_BILLING)"
      loop_log "agent: $ENV_DETAIL; this is an owner action, not a failed attempt"
    elif [ "$rc" -eq 125 ] && [ -n "$AGENT_FAULT" ]; then
      ENV_KIND=agent; ENV_DETAIL="$AGENT_FAULT"; loop_log "agent: $AGENT_FAULT"
    elif [ -n "$ASFX" ] && { [ "$rc" -eq 126 ] || [ "$rc" -eq 127 ]; }; then
      ENV_KIND=agent; ENV_DETAIL="$R_AGENT unavailable (exit $rc, not installed or not runnable)"; loop_log "agent: $ENV_DETAIL"
    elif [ "$rc" -eq 125 ] && [ -n "$SANDBOX_LAUNCH_FAIL" ]; then
      ENV_KIND=sandbox; ENV_DETAIL="$SANDBOX_LAUNCH_FAIL"; SANDBOX_OK=""
    elif [ "$failed" = 1 ] && [ "$rc" -ne 124 ] && [ -n "$(sandbox_start_fault "$out")" ]; then
      # Claude Code refused to start its own sandbox (sandbox.failIfUnavailable, FEATURES § 1.9): the host,
      # not the step. Forget the cached check so sandbox_check runs again before the next attempt.
      ENV_KIND=sandbox; ENV_DETAIL="$(sandbox_start_fault "$out")"; SANDBOX_OK=""
    elif [ "$rc" -eq 126 ] || [ "$rc" -eq 127 ]; then
      ENV_KIND=claude; ENV_DETAIL="exit $rc, $CLAUDE_BIN missing or not runnable"
    elif [ "$failed" = 1 ] && [ "$rc" -ne 124 ] && [ -n "$(env_fault_text "$txt")" ]; then
      ENV_KIND=api; ENV_DETAIL="$(env_fault_text "$txt")"
    fi
  fi
  if [ -n "$ENV_KIND" ] && [ "$FALLBACK_ATTEMPT" = 1 ] && { [ "$ENV_KIND" = agent ] || [ "$ENV_KIND" = billing ]; }; then
    # the fallback agent cannot run: the step waits for Claude (FEATURES § 6.5 guard 4, one try)
    record_attempt "env_fault" "env_kind=$ENV_KIND"
    rm -f "$out" "$txt" "$info"
    mkdir -p "$STATE_DIR/fallback-skip"; : >"$STATE_DIR/fallback-skip/$next_step"
    iteration=$((iteration - 1))
    continue
  fi
  if [ -n "$ENV_KIND" ]; then
    # kit 4.2 (§ 14.5): the row is written after the wait (fault_scope, block_secs = the clock after it), with the
    # attempt's own end time; its notifications go out before the wait, as in 4.1
    env_ended=$(date +%s)
    notify_after_attempt env_fault
    FORCE_RUNG="$RUNG"; [ "$FALLBACK_ATTEMPT" = 1 ] && FORCE_RUNG=""
    iteration=$((iteration - 1))
    # kit 4.7 (OWNER-UX § 6d.1): `Kind: owner` in the worker's entry sets the step aside at once (no back-off wait,
    # no block clock): parked, its dependents held up, the next ready step runs. Parking failed: the 4.2 wait below.
    # kit 4.11: an API-key agent out of credits is set aside the same way (top up, then retry now or mark resolved)
    # (OWNER_SRC: why it is the owner's, for the BLOCKED entry and log line; empty = the worker's `Kind: owner`)
    if { [ "$ENV_KIND" = worker ] && owner_fault "$next_step" && owner_block; } \
       || { [ "$ENV_KIND" = billing ] && block_on && OWNER_WHAT="top up credits for $R_AGENT ($AL_BILLING account)" \
            && OWNER_SRC="$ENV_DETAIL" owner_block; }; then
      REC_NOTIFY=0 record_attempt "env_fault" "env_kind=owner_action" "fault_scope=step" "block_secs=0" "ended=$env_ended"
      rm -f "$out" "$txt" "$info"
      continue
    fi
    env_fault_wait "$ENV_KIND" "$ENV_DETAIL"
    block_env_rec
    REC_NOTIFY=0 record_attempt "env_fault" "env_kind=$ENV_KIND" ${ENV_REC[@]+"${ENV_REC[@]}"} "ended=$env_ended"
    rm -f "$out" "$txt" "$info"
    env_fault_block
    continue
  fi
  env_waits=0; ENV_PROBE=""; ENV_PROBE_STEP=""
  # kit 4.11: a failed API-key attempt whose text matched no known pattern: keep a masked sample for later tuning
  if [ -z "$kill_outcome" ] && [ "$failed" = 1 ]; then case "$RUNG" in *:*) agent_sample "$txt" "$rc" ;; esac; fi
  # rule 2 (§ 14.2): an attempt that ends without an environment fault resets the step's block clock
  block_on && [ -f "$BLOCKED_FILE" ] && { blocked_py reset --step "$next_step" >/dev/null; engine_err_log; }

  # Markers must stand on their own line (mentions inside sentences are ignored).
  # A legacy LOOPSTER_BLOCKED (a worker on a pre-3.0 PROMPT) is a failed attempt: it escalates and feeds
  # the stuck-step path below like any unticked attempt. Nothing exits on it (kit 3.0).
  legacy_blocked=0
  if grep -qE '^[[:space:]]*LOOP(STER)?_BLOCKED[[:space:]]*$' "$txt"; then  # names: old (marker alias until 5.0)
    legacy_blocked=1
    loop_log "Worker printed legacy LOOPSTER_BLOCKED at $program step ${next_step:-?}; counted as a failed attempt (never a stop). See loopster/PROGRESS.md."
  fi
  if grep -qE '^[[:space:]]*ALL_TASKS_COMPLETE[[:space:]]*$' "$txt"; then
    left="$(unchecked_in "$TASKS_FILE")"
    if [ "$left" -ne 0 ]; then
      loop_log "Worker printed ALL_TASKS_COMPLETE but $left step(s) are still unchecked; continuing with them."
    else
      loop_log "ALL_TASKS_COMPLETE for program $program."
    fi
  fi

  # The step is done when its own line is ticked (or deferred) after the attempt, whatever the count:
  # a step that ticks itself and inserts steps (expansion, review follow-ups) adds unchecked lines.
  # An uncommitted tick was undone above. The count stays for a step line without an id only.
  after_remaining="$(unchecked_in "$TASKS_FILE")"
  step_finished=0
  if [ -n "$next_step" ]; then
    grep -qE "^- \[[x~]\] \*\*${next_step}\*\*" "$TASKS_FILE" && step_finished=1
  elif [ "$after_remaining" -lt "$remaining" ]; then step_finished=1; fi
  VERIFY_REC=(); VERIFY_REOPENED=0
  # a fallback attempt runs with verification at least `commands` (FEATURES § 6.5 guard 3)
  verify_save="$LOOPSTER_VERIFY"; [ "$FALLBACK_ATTEMPT" = 1 ] && [ "$LOOPSTER_VERIFY" != full ] && LOOPSTER_VERIFY=commands
  if [ "$LOOPSTER_VERIFY" = full ] && vendor_no_claude; then   # kit 4.8 (§ 21.4): no Claude verifier session
    LOOPSTER_VERIFY=commands; [ "$step_finished" = 1 ] && loop_log "verify: ${next_step:-?} on commands only (no allowed verifier)"
  fi
  if [ "$step_finished" = 1 ]; then verify_after_done; [ "$VERIFY_REOPENED" = 1 ] && step_finished=0
  else verify_after_done 0; fi
  LOOPSTER_VERIFY="$verify_save"
  read -r cnt last noprog waits conts <<<"$(attempt_get "$program" "$next_step")"
  if [ "$step_finished" = 1 ]; then
    record_attempt "done" ${VERIFY_REC[@]+"${VERIFY_REC[@]}"}
    attempt_put "$program" "$next_step" 0 -; interrupts_put "$program" "$next_step" 0
    [ -n "$LOOPSTER_LIMIT_FALLBACK" ] && rm -f "$STATE_DIR/fallback-skip/$next_step"
    case "$next_step" in *dx) ;; *) rm -f "$BASELINE_FILE" ;; esac   # a dx step shares its step's baseline
    loop_log "step done: ${next_step:-?} [$program] — $(progress_of "$TASKS_FILE"), ${elapsed}s; next: $(block_next_name)$ASFX${TIER:+ · tier=$TIER}"
    block_drop "$next_step"; BLOCK_RECHECK=all   # its restored parked branch goes; every blocked step is re-checked
    schedule_due   # pause-after-step / stop-after-step fire right after the tick (stop_check below exits)
    trial_safety_check
  elif [ "$FALLBACK_ATTEMPT" = 1 ]; then
    # a fallback attempt that did not finish (or failed verification): one try only, no count, no escalation;
    # the step waits for Claude and its next attempt runs on the planned Claude rung (FEATURES § 6.5)
    record_attempt "fallback_failed" ${VERIFY_REC[@]+"${VERIFY_REC[@]}"} ${kill_outcome:+"kill_outcome=$kill_outcome"}
    mkdir -p "$STATE_DIR/fallback-skip"; : >"$STATE_DIR/fallback-skip/$next_step"
    loop_log "limit fallback: $next_step not finished on $RUNG; it waits for Claude (one try)$ASFX"
    why=""
  else
    # Not ticked: a WAITING handoff (background job) keeps the rung; a turn-budget CONTINUE the worker
    # was told to make (hook state told=1, below LOOPSTER_MAX_CONTINUES) gets a fresh session on the same
    # rung without counting; anything else escalates next time (docs/lean-workers.md § Turn budget).
    # A step that is stuck (stuck_reason) gets a diagnose step instead: step_stuck.
    stuck_mark=0; grep -qE '^[[:space:]]*LOOP(STER)?_STUCK[[:space:]]*$' "$txt" && stuck_mark=1  # names: old (marker alias until 5.0)
    latest_entry="$(grep -E "^### ${next_step} — " "$PROGRESS_FILE" 2>/dev/null | tail -n 1)"
    cont_claim=0; cont_told=0
    if [ "$VERIFY_REOPENED" = 0 ] && [ -z "$kill_outcome" ] && [ "$stuck_mark" = 0 ] && [ "$legacy_blocked" = 0 ] && [ "$failed" = 0 ] && [ -n "$next_step" ]; then
      if grep -qE "^[[:space:]]*STEP_CONTINUE[[:space:]]+${next_step}[[:space:]]*$" "$txt" || printf '%s\n' "$latest_entry" | grep -q ' — CONTINUE — '; then
        cont_claim=1
        grep -qx 'told=1' "$STATE_DIR/turn-budget" 2>/dev/null && cont_told=1
      fi
    fi
    if [ "$VERIFY_REOPENED" = 0 ] && [ -z "$kill_outcome" ] && [ "$stuck_mark" = 0 ] && [ "$legacy_blocked" = 0 ] && printf '%s\n' "$latest_entry" | grep -q ' — WAITING — '; then
      record_attempt "waiting"
      waits=$((waits + 1))
      attempt_put "$program" "$next_step" "$cnt" "$last" "$noprog" "$waits" "$conts"
      why="$(stuck_reason waiting "$next_step" "$PLANNED_RUNG" "$cnt" "$noprog" "$waits" 0)"
    elif [ "$cont_told" = 1 ] && [ "$conts" -lt "$LOOPSTER_MAX_CONTINUES" ]; then
      conts=$((conts + 1))
      turns="$(sed -n 's/^num_turns=//p' "$info" 2>/dev/null | head -n 1)"
      case "$turns" in ''|0|*[!0-9]*) turns="$(kv turns "$STATE_DIR/turn-budget")" ;; esac
      record_attempt "continue" "turns=${turns:-}"
      attempt_put "$program" "$next_step" "$cnt" "$last" "$noprog" "$waits" "$conts"
      FORCE_RUNG="$RUNG"
      loop_log "continue: $next_step after ${turns:-?} turns — fresh session on $RUNG"
      why=""
    else
      if [ "$cont_told" = 1 ]; then loop_log "continue: $next_step limit LOOPSTER_MAX_CONTINUES=$LOOPSTER_MAX_CONTINUES reached; counted as INCOMPLETE"
      elif [ "$cont_claim" = 1 ]; then loop_log "continue: $next_step claimed without a turn-budget message; counted as INCOMPLETE"; fi
      cnt=$((cnt + 1))
      if [ "$(head_sha)" != "$before_sha" ]; then noprog=0; else noprog=$((noprog + 1)); fi
      attempt_put "$program" "$next_step" "$cnt" "$RUNG" "$noprog" "$waits" "$conts"
      why="$(stuck_reason counted "$next_step" "$PLANNED_RUNG" "$cnt" "$noprog" "$waits" "$stuck_mark")"
      esc_to=""   # the record's escalate_to (kit 4.5): the rung the next attempt runs on, when it escalates
      if [ -z "$why" ] && [ "$LOOPSTER_ESCALATE" = "1" ] && [ "$LOOPSTER_MODEL_SELECTION" = "1" ] && rung_valid "$RUNG" && [ "$(policy_up "$RUNG")" != "$RUNG" ]; then
        esc_to="$(policy_up "$RUNG")"
      fi
      # entry_status: the status of the step's latest PROGRESS entry, so the record's `end` tells a handoff,
      # an INCOMPLETE, a FAILED and a STUCK entry apart (metrics.end_of)
      ent_st="$(printf '%s\n' "$latest_entry" | sed -nE 's/^### [^ ]+ — ([A-Z_]+) — .*/\1/p')"
      if [ "$VERIFY_REOPENED" = 1 ]; then record_attempt "verify_failed" "${VERIFY_REC[@]}" "escalate_to=$esc_to"
      elif [ -n "$kill_outcome" ]; then record_attempt "$kill_outcome" ${kill_mode:+"kill_mode=$kill_mode"} "escalate_to=$esc_to"
      elif [ "$rc" -eq 124 ]; then record_attempt "killed" "escalate_to=$esc_to"
      elif [ "$legacy_blocked" = 1 ]; then record_attempt "blocked" "escalate_to=$esc_to"
      elif [ "$(head_sha)" != "$before_sha" ]; then record_attempt "handoff" "entry_status=$ent_st" "escalate_to=$esc_to"
      else record_attempt "no_progress" "escalate_to=$esc_to"; fi
      if [ -n "$esc_to" ]; then
        loop_log "step ${next_step:-?} not finished on $RUNG; $(esc_next "$cnt" "$esc_to")."
      fi
    fi
    [ -n "$why" ] && step_stuck "$next_step" "$why"
  fi
  rm -f "$out" "$txt" "$info"
  # Information only: stalls feed the stuck-step path above, nothing exits on them (kit 3.0).
  if [ "$step_finished" = 1 ] || [ "$(head_sha)" != "$before_sha" ]; then
    stalls=0
  else
    stalls=$((stalls + 1))
    loop_log "no progress this iteration (no step ticked, no commit): $stalls in a row"
  fi

  stop_check
  sleep "$PAUSE_SECONDS"
done

loop_log "=== Loopster end ==="
