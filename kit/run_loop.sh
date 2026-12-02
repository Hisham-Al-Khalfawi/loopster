#!/usr/bin/env bash
# Autonomous loop: one fresh `claude -p` worker session per step of loop/TASKS.md.
#
# Each iteration runs loop/PROMPT.md in a fresh session for exactly one step (steps are sized for about
# 15 minutes). As soon as a worker exits, the next session starts (PAUSE_SECONDS later). A worker that
# passes SOFT_LIMIT (15m) is NOT killed: the runner logs it and waits for the step to finish. Only a
# hung session is killed, at the safety cap ITERATION_TIMEOUT (60m). Every finished step logs a
# "step done:" line with the program's progress (done/total, percent) for watchers.
# Graceful stop: loop/start.sh --stop (or SIGTERM/SIGINT to this runner) stops after the current step
# (exit 7). The stop flag (<git dir>/loop-stop) is never deleted here: it stays set until a plain
# loop/start.sh clears it, so nothing restarts the loop meanwhile. A signal stop sets no flag.
# When the active program has no unchecked step left (or a worker prints ALL_TASKS_COMPLETE),
# it is archived to loop/archive/ and the next program waiting in loop/queue/ starts
# automatically. The loop stops when nothing is left, on the stop flag or a signal, or after
# MAX_ITERATIONS when that is set above 0 (default 0 = no cap). An account usage limit ("You've hit
# your … limit · resets 7:40pm (UTC)") is not a stall: the runner waits until the reset
# (LIMIT_FALLBACK_WAIT when it cannot read the time), then retries the same step, with no cap on the
# number of waits unless LIMIT_MAX_WAITS is set above 0 (then exit 6 after that many in a row).
#
# Kit upgrade at a boundary (kit 3.7, CONTROLS § 4): loop/.state/owner_upgrade (at=step|program) makes the
# runner hand over between attempts (at=program: once the active program has no unchecked step left): it
# writes loop/.state/upgrade-pending, starts a detached copy of loop/upgrade_helper.sh (it waits for the lock,
# runs <kit home>/install.sh <repo> when that kit is newer, then restarts the runner) and exits 9.
#
# Resume (kit 3.0): loop/.state/current records the running attempt (worker pid, boot id) and stays
# when the runner dies; loop/.state/current.dirty and baseline.dirty record what was dirty before the
# attempt and before the step (loop-owned files excluded: TASKS, PROGRESS, archive, owner queue). A leftover `current` at start means the attempt was interrupted
# (reboot, kill, crash, or a signal that also ended the worker): an orphan worker is killed, stale git
# locks are removed, and the step runs again with loop/.state/resume-note naming the interrupted
# attempt's own files. The first interruption of a step is not counted; later ones count as failed
# attempts (escalate), so a step that always crashes the machine cannot loop forever. The runner's own
# commits (archive, install, diagnose, defer) are bracketed by loop/.state/runner-commit; a marker left
# at start is completed (exactly its paths, "chore(loop): complete interrupted runner commit (<msg>)").
# Loop files are never committed without a marker.
#
# Stuck steps (kit 3.0): a step is stuck when an attempt planned on the ladder's top rung ends unticked,
# after STALL_LIMIT counted attempts in a row without progress (no tick, no commit; or STALL_LIMIT counted
# attempts when escalation is off), when the worker prints LOOP_STUCK (its attempt cap), or after more
# than 8 WAITING outcomes. The runner then inserts a diagnose-and-fix step <id>dx on the top rung directly
# before it (commit "chore(loop): diagnose <id>"); once <id>dx is ticked, <id> gets one more attempt on
# the top rung. A stuck <id>dx, or <id> failing again after it, is deferred: <id>, an unfinished <id>dx
# and the ids on <id>'s "  - Dependents:" line become `- [~]` (with a "  - Deferred <date>: <reason>"
# line), one line goes to the owner queue (LOOP_OWNER_QUEUE, default loop/OWNER_QUEUE.md), commit
# "chore(loop): defer <id>", and the runner carries on. A program whose remaining steps are all deferred
# is archived like a finished one. Nothing exits on a stall any more.
#
# Model ladder (kit 2.0): each step runs on a rung (model-effort) — the step's `{rung:…}` tag, else
# LOOP_DEFAULT_RUNG from loop/models.conf. An attempt that ends without the step ticked (no progress,
# handoff, safety-cap kill) makes the next attempt run one rung higher (LOOP_ESCALATE=1). When a Fable
# rung hits a usage limit, the same session is resumed at once on LOOP_FABLE_FALLBACK (opus-xhigh) and
# Fable is skipped until its reset; any other usage limit is waited out as before. With python3 the
# worker runs with --output-format stream-json --verbose (loop_metrics.py extract reduces it to the
# result text; `out=` in loop/.state/current names the raw file, so `loop_metrics.py live` reads the
# running attempt's tokens) and every attempt is recorded in loop/metrics.jsonl (time, tokens,
# cost-equivalent, rung, outcome; tokens_source=live for an attempt that ended without a result) for
# loop/status.py.
#
# Only one runner per repository (flock on loop/.lock, or a pid lock dir where flock is missing). While it runs, `git push` is disabled
# for every remote (pushurl = no_push); the original setting is restored on exit (and on the
# next start if the runner was killed).
#
# Usage: loop/run_loop.sh   — normally started detached by loop/start.sh
# Tunables (env): SOFT_LIMIT (15m), ITERATION_TIMEOUT (60m safety cap), MAX_ITERATIONS (0 = no cap; >0: exit 3 after that many), STALL_LIMIT (3: no-progress attempts before a step is stuck), PAUSE_SECONDS (2),
#                 LIMIT_FALLBACK_WAIT (30m), LIMIT_MAX_WAITS (0 = no cap; >0: exit 6 after that many waits in a row), FABLE_FALLBACK_WAIT (5h; Fable skip
#                 when its reset time cannot be read), ENV_BACKOFF_MAX (30m: longest single environment-fault wait),
#                 LOOP_MIN_FREE_MB (2048: less free disk on the repo's filesystem is an environment fault);
#                 model ladder settings in loop/models.conf (see models.conf.template)
#
# WARNING: workers run with --dangerously-skip-permissions: every tool call (shell, file
# writes, docker, git) runs without asking.

set -uo pipefail

LOOP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# PATH and HOME written by loop/autostart.sh: a runner started by the watchdog in a tmux server that
# cron started inherits the server's minimal environment, not the watchdog's.
# shellcheck source=/dev/null
[ -f "$LOOP_DIR/.state/env" ] && . "$LOOP_DIR/.state/env"
# shellcheck source=loop/lib.sh
. "$LOOP_DIR/lib.sh"
PROMPT_FILE="$LOOP_DIR/PROMPT.md"
PUSHGUARD_FILE="$LOOP_DIR/.pushguard"

# Controls (kit 3.7, CONTROLS § 1.1): the catalogue keys set in the runner's start environment, written to
# loop/.state/env-defaults once the loop lock is held, so `controls.py env` layers env < models.conf < overlay.
# An empty value counts as unset (as the `:-` defaults below), except for the trial pin pattern.
START_ENV_LINES=""
while IFS= read -r k; do
  case "$k" in SOFT_LIMIT|ITERATION_TIMEOUT|PAUSE_SECONDS|MAX_ITERATIONS|STALL_LIMIT|LIMIT_*|FABLE_FALLBACK_WAIT|ENV_BACKOFF_MAX|LOOP_*) ;; *) continue ;; esac
  [ -n "${!k}" ] || [ "$k" = LOOP_RUNG_TRIAL_PIN_RE ] || continue
  START_ENV_LINES+="$k=${!k//$'\n'/ }"$'\n'
done < <(compgen -e)

SOFT_LIMIT="${SOFT_LIMIT:-15m}"
ITERATION_TIMEOUT="${ITERATION_TIMEOUT:-60m}"
MAX_ITERATIONS="${MAX_ITERATIONS:-0}"
STALL_LIMIT="${STALL_LIMIT:-3}"
LIMIT_FALLBACK_WAIT="${LIMIT_FALLBACK_WAIT:-30m}"
LIMIT_MAX_WAITS="${LIMIT_MAX_WAITS:-0}"
FABLE_FALLBACK_WAIT="${FABLE_FALLBACK_WAIT:-5h}"
PAUSE_SECONDS="${PAUSE_SECONDS:-2}"
ENV_BACKOFF_MAX="${ENV_BACKOFF_MAX:-30m}"
LOOP_MIN_FREE_MB="${LOOP_MIN_FREE_MB:-2048}"
# Run windows (kit 3.7, CONTROLS § 2.2): empty = always.
LOOP_RUN_WINDOWS="${LOOP_RUN_WINDOWS:-}"
LOOP_RUN_TZ="${LOOP_RUN_TZ:-}"
LOOP_DIAGNOSE="${LOOP_DIAGNOSE:-1}"
# Budget guards (kit 3.7, CONTROLS § 2.2 checks 4-6): 0 = off.
LOOP_PROGRAM_TOKEN_BUDGET="${LOOP_PROGRAM_TOKEN_BUDGET:-0}"
LOOP_PROGRAM_COST_BUDGET="${LOOP_PROGRAM_COST_BUDGET:-0}"
LOOP_DAY_TOKEN_CAP="${LOOP_DAY_TOKEN_CAP:-0}"
LOOP_DAY_COST_CAP="${LOOP_DAY_COST_CAP:-0}"
LOOP_GUARD_WEEKLY="${LOOP_GUARD_WEEKLY:-0}"
LOOP_GUARD_5H="${LOOP_GUARD_5H:-0}"
LOOP_GUARD_MAX_AGE="${LOOP_GUARD_MAX_AGE:-30m}"
# Attempt watchdog (kit 3.7, CONTROLS § 2.5): 0 = off. LOOP_TOKEN_CAP_EVERY (seconds between two live token
# counts, default 30) is a test knob, not a control.
LOOP_RELATIVE_CAP="${LOOP_RELATIVE_CAP:-0}"
LOOP_RELATIVE_CAP_FLOOR="${LOOP_RELATIVE_CAP_FLOOR:-20m}"
LOOP_STEP_TOKEN_CAP="${LOOP_STEP_TOKEN_CAP:-0}"
TOKEN_CAP_EVERY="${LOOP_TOKEN_CAP_EVERY:-30}"

# Model ladder defaults; loop/models.conf (per platform) overrides them.
LOOP_LADDER="haiku-low sonnet-medium sonnet-high sonnet-xhigh opus-medium opus-high opus-xhigh fable-high"
LOOP_DEFAULT_RUNG="opus-medium"
LOOP_FLOOR_RUNG=""
LOOP_ESCALATE=1
LOOP_FABLE_FALLBACK="opus-xhigh"
LOOP_MODEL_SELECTION=1
# Worker keys (kit 3.1): the environment gives the default, loop/models.conf overrides it, and
# load_controls re-reads them on every iteration. Capture the environment before models.conf.
WORKER_KEYS="LOOP_WORKER_LEAN LOOP_WORKER_MCP LOOP_WORKER_CLAUDEAI LOOP_WORKER_MEMORY LOOP_WORKER_HOOKS LOOP_WORKER_PLUGINS_DROP LOOP_TURN_BUDGET LOOP_MAX_CONTINUES LOOP_RUNG_TRIAL LOOP_RUNG_TRIAL_FLOOR LOOP_RUNG_TRIAL_PIN_RE LOOP_SANDBOX LOOP_VERIFY"
# Rung trial (kit 3.1): steps whose text (after the id and tag, before " Verify:") matches this ERE are
# never shifted. Documented in kit/models.conf.template.
TRIAL_PIN_RE_DEFAULT='(^|[^a-z])(recon|plan|design|expand|review|audit|verif|record|release|migrat|secur|secret|credential|auth|permission|crypt|diagnos)'
WORKER_ENV_DEFAULTS="LOOP_WORKER_LEAN=${LOOP_WORKER_LEAN:-0}
LOOP_WORKER_MCP=${LOOP_WORKER_MCP:-}
LOOP_WORKER_CLAUDEAI=${LOOP_WORKER_CLAUDEAI:-1}
LOOP_WORKER_MEMORY=${LOOP_WORKER_MEMORY:-1}
LOOP_WORKER_HOOKS=${LOOP_WORKER_HOOKS:-1}
LOOP_WORKER_PLUGINS_DROP=${LOOP_WORKER_PLUGINS_DROP:-}
LOOP_TURN_BUDGET=${LOOP_TURN_BUDGET:-50}
LOOP_MAX_CONTINUES=${LOOP_MAX_CONTINUES:-4}
LOOP_RUNG_TRIAL=${LOOP_RUNG_TRIAL:-off}
LOOP_RUNG_TRIAL_FLOOR=${LOOP_RUNG_TRIAL_FLOOR:-sonnet-medium}
LOOP_RUNG_TRIAL_PIN_RE=${LOOP_RUNG_TRIAL_PIN_RE-$TRIAL_PIN_RE_DEFAULT}
LOOP_SANDBOX=${LOOP_SANDBOX:-off}
LOOP_VERIFY=${LOOP_VERIFY:-off}"
# Controls (kit 3.7): every key below is re-read before every attempt by load_controls, from
# `controls.py env` (kit default < environment < models.conf < overlay), else (no python3) from CONTROL_BASE
# (kit default < environment) and models.conf. Only these names are ever assigned from that output.
RUNNER_KEYS="SOFT_LIMIT ITERATION_TIMEOUT PAUSE_SECONDS STALL_LIMIT MAX_ITERATIONS LIMIT_FALLBACK_WAIT LIMIT_MAX_WAITS FABLE_FALLBACK_WAIT ENV_BACKOFF_MAX LOOP_MIN_FREE_MB LOOP_LADDER LOOP_DEFAULT_RUNG LOOP_FLOOR_RUNG LOOP_ESCALATE LOOP_FABLE_FALLBACK LOOP_MODEL_SELECTION LOOP_RUN_WINDOWS LOOP_RUN_TZ LOOP_DIAGNOSE LOOP_PROGRAM_TOKEN_BUDGET LOOP_PROGRAM_COST_BUDGET LOOP_DAY_TOKEN_CAP LOOP_DAY_COST_CAP LOOP_GUARD_WEEKLY LOOP_GUARD_5H LOOP_GUARD_MAX_AGE LOOP_RELATIVE_CAP LOOP_RELATIVE_CAP_FLOOR LOOP_STEP_TOKEN_CAP"
CONTROL_KEYS="$RUNNER_KEYS $WORKER_KEYS"
CONTROL_BASE="$WORKER_ENV_DEFAULTS"
for k in $RUNNER_KEYS; do CONTROL_BASE+=$'\n'"$k=${!k//$'\n'/ }"; done
# shellcheck source=/dev/null
[ -f "$LOOP_DIR/models.conf" ] && . "$LOOP_DIR/models.conf"

RESUME_PROMPT="The model running this loop step hit its usage limit part-way through. Continue the SAME step from where it stopped, following the loop worker contract you were given at the start of this session (loop/PROMPT.md): finish the step, verify it, tick it, append the PROGRESS entry, commit, and print the marker on its own line."

die() { loop_log "ERROR: $*"; exit 1; }

# ---- preflight ---------------------------------------------------------------------------
CLAUDE_BIN="$(loop_config_get LOOP_CLAUDE_BIN claude)"
for t in "$CLAUDE_BIN" git grep sed awk; do command -v "$t" >/dev/null 2>&1 || die "$t not found on PATH"; done
[ -f "$PROMPT_FILE" ] || die "missing $PROMPT_FILE"
cd "$REPO_ROOT" || die "cannot cd to $REPO_ROOT"
mkdir -p "$QUEUE_DIR" "$STATE_DIR"
touch "$LOG_FILE"
HAVE_PY=0
if command -v python3 >/dev/null 2>&1 && [ -f "$LOOP_DIR/loop_metrics.py" ]; then HAVE_PY=1; fi

# The signal trap comes before the lock: a TERM sent as soon as the runner shows active (it holds the lock)
# must already be a graceful stop, never the default kill (macOS CI hit that window).
stop_signal=0
trap 'stop_signal=1; loop_log "stop requested by signal: finishing the current step first"' INT TERM
loop_lock_acquire || { echo "another loop/run_loop.sh is already running in $REPO_ROOT" >&2; exit 5; }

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
trap 'restore_push; loop_lock_release' EXIT   # loop/.state/current stays: a leftover one means "interrupted"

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
rung_index() { local i=0 r; for r in $LOOP_LADDER; do [ "$r" = "$1" ] && { echo "$i"; return 0; }; i=$((i + 1)); done; echo -1; }
rung_at() { local i=0 r; for r in $LOOP_LADDER; do [ "$i" -eq "$1" ] && { echo "$r"; return 0; }; i=$((i + 1)); done; return 1; }
rung_valid() { [ "$(rung_index "$1")" -ge 0 ]; }
rung_up() { local i; i="$(rung_index "$1")"; rung_at $((i + 1)) || echo "$1"; }
rung_max() { if [ "$(rung_index "$1")" -ge "$(rung_index "$2")" ]; then echo "$1"; else echo "$2"; fi; }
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
  python3 -B "$LOOP_DIR/controls.py" --loop-dir "$LOOP_DIR" rung "$@" 2>/dev/null
}
# top_rung: the effective top (highest allowed rung at or below the ceiling; 3.6: the ladder's last rung)
top_rung() {
  local r="" out
  if out="$(policy_query --tag "$(rung_at 0)")"; then r="$(sed -n 's/^top=//p' <<<"$out")"; fi
  if [ -n "$r" ] && rung_valid "$r"; then echo "$r"; return 0; fi
  for r in $LOOP_LADDER; do :; done; echo "$r"
}
# policy_up <rung>: where an escalation from <rung> goes (by LOOP_ESCALATE_BY allowed rungs, never above
# the top; 3.6: one ladder rung up)
policy_up() {
  local r="" out
  if out="$(policy_query --tag "$1" --up "$1")"; then r="$(sed -n 's/^up=//p' <<<"$out")"; fi
  if [ -n "$r" ] && rung_valid "$r"; then echo "$r"; else rung_up "$1"; fi
}

# ---- rung trial (kit 3.1) --------------------------------------------------------------------
# trial_pinned: the step (STEP_LINE, next_step) is never shifted: its tag holds the word pin, it is a
# diagnose step, or its text after the id and tag and before " Verify:" matches LOOP_RUNG_TRIAL_PIN_RE
# (case-insensitive; an invalid regex pins).
trial_pinned() {
  local tagtxt text
  case "$next_step" in *dx) return 0 ;; esac
  tagtxt="$(printf '%s' "$STEP_LINE" | sed -nE 's/.*(\{[^}]*rung:[^}]*\}).*/\1/p')"
  grep -Eq '[{[:space:]]pin([[:space:]}]|$)' <<<"$tagtxt" && return 0
  [ -n "$LOOP_RUNG_TRIAL_PIN_RE" ] || return 1
  text="${STEP_LINE#*"**${next_step}**"}"
  [ -n "$tagtxt" ] && text="${text/"$tagtxt"/}"
  text="${text%% Verify:*}"
  grep -Eiq -- "$LOOP_RUNG_TRIAL_PIN_RE" <<<"$text"; [ $? -ne 1 ]
}
# trial_arm <counted> <continues>: sets TRIAL_ARM (shifted|control|pinned|off) for the current step. The
# arm is decided once, at the step's first attempt, and kept in loop/.state/trial ("<program> <step> <arm>
# <tag rung>"); later attempts, continues and runs after a restart read it back. The alternate counter is
# loop/.state/trial-seq (eligible steps assigned so far, across programs). Trial off stores nothing.
trial_arm() {
  local stored floor seq
  stored="$(awk -v p="$program" -v s="$next_step" '$1==p && $2==s {a=$3} END{print a}' "$STATE_DIR/trial" 2>/dev/null)"
  if [ -n "$stored" ]; then TRIAL_ARM="$stored"; return 0; fi
  TRIAL_ARM=off
  [ "$LOOP_RUNG_TRIAL" != off ] && [ "$1" -eq 0 ] && [ "$2" -eq 0 ] || return 0
  floor="$LOOP_RUNG_TRIAL_FLOOR"; rung_valid "$floor" || floor="$(rung_at 0)"
  if [ -n "$LOOP_FLOOR_RUNG" ] && rung_valid "$LOOP_FLOOR_RUNG"; then floor="$(rung_max "$floor" "$LOOP_FLOOR_RUNG")"; fi
  if [ $(( $(rung_index "$BASE_RUNG") - 1 )) -lt "$(rung_index "$floor")" ]; then TRIAL_ARM=off
  elif trial_pinned; then TRIAL_ARM=pinned
  elif [ "$LOOP_RUNG_TRIAL" = all ]; then TRIAL_ARM=shifted
  else
    seq="$(cat "$STATE_DIR/trial-seq" 2>/dev/null)"; case "$seq" in ''|*[!0-9]*) seq=0 ;; esac
    if [ $(( seq % 2 )) -eq 0 ]; then TRIAL_ARM=shifted; else TRIAL_ARM=control; fi
    echo $(( seq + 1 )) >"$STATE_DIR/trial-seq"
  fi
  echo "$program $next_step $TRIAL_ARM $BASE_RUNG" >>"$STATE_DIR/trial"
  [ "$TRIAL_ARM" = shifted ] && loop_log "trial: $next_step shifted $BASE_RUNG -> $(rung_at $(( $(rung_index "$BASE_RUNG") - 1 )))"
  return 0
}

# trial_safety_check: after a `step done:` with the trial on, `loop_metrics.py trial-check` decides whether
# the shifted arm is clearly worse (docs/lean-workers.md § Rung trial › Safety stop). If so: LOOP_RUNG_TRIAL="off"
# in loop/models.conf (every uncommented LOOP_RUNG_TRIAL= line replaced, else one appended), one owner-queue
# line, both committed as "chore(loop): stop rung trial" (runner commit), log "trial stopped: <why>". The next
# iteration's load_controls reads off, so every later step runs on its tagged rung.
trial_safety_check() {
  [ "$HAVE_PY" = 1 ] && [ "$LOOP_RUNG_TRIAL" != off ] || return 0
  local out why conf="$LOOP_DIR/models.conf" rel msg="chore(loop): stop rung trial"
  out="$(python3 "$LOOP_DIR/loop_metrics.py" trial-check "$LOOP_DIR" "$LOOP_RUNG_TRIAL" 2>/dev/null)" || return 0
  case "$out" in "stop "*) why="${out#stop }" ;; *) return 0 ;; esac
  rel="loop/models.conf"
  runner_commit_begin "$msg" "$rel" "$LOOP_OWNER_QUEUE"
  if grep -qE '^[[:space:]]*(export[[:space:]]+)?LOOP_RUNG_TRIAL=' "$conf" 2>/dev/null; then
    sed -E 's/^[[:space:]]*(export[[:space:]]+)?LOOP_RUNG_TRIAL=.*/LOOP_RUNG_TRIAL="off"/' "$conf" >"$conf.tmp" && mv -f "$conf.tmp" "$conf"
  else
    printf 'LOOP_RUNG_TRIAL="off"\n' >>"$conf"
  fi
  LOOP_RUNG_TRIAL=off
  owner_queue_add "- $(date -u +%Y-%m-%d) · rung trial stopped · $program · owner: $why; review the Quality and Trial tables, set LOOP_RUNG_TRIAL in loop/models.conf to resume · meanwhile: every step runs on its tagged rung" \
    || loop_log "could not write the owner queue $LOOP_OWNER_QUEUE"
  if loop_commit "$msg" "$rel" "$LOOP_OWNER_QUEUE"; then runner_commit_end
  else loop_log "could not commit the rung trial stop; it stays in the working tree (the next start commits it)"; fi
  loop_log "trial stopped: $why"
}

# choose_rung: sets STEP_LINE, BASE_RUNG (the step's tag after the policy's override, downgrade, allowed rungs,
# floor and ceiling), TRIAL_ARM, PLANNED_RUNG (after escalation, before the Fable fallback), RUNG (this
# attempt), FABLE_FALLBACK_RUNG, ATTEMPT. A diagnosed step (<id>dx ticked) runs on the (effective) top rung.
# Rules 2-10 of CONTROLS § 2.3 come from `controls.py rung`; every change it makes is logged "rung policy:".
POLICY_FAILED=0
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
  tag="$(printf '%s' "$STEP_LINE" | sed -nE 's/.*\{[^}]*rung:[[:space:]]*([a-z]+-[a-z]+)[^}]*\}.*/\1/p')"
  BASE_RUNG="${tag:-$LOOP_DEFAULT_RUNG}"
  if ! rung_valid "$BASE_RUNG"; then
    loop_log "unknown rung '$BASE_RUNG' on step $next_step; using $LOOP_DEFAULT_RUNG"
    BASE_RUNG="$LOOP_DEFAULT_RUNG"
  fi
  read -r cnt last _ _ conts <<<"$(attempt_get "$program" "$next_step")"
  dx=0; diagnosed "$next_step" && dx=1
  fb=0; fable_blocked && fb=1
  FABLE_FALLBACK_RUNG="$LOOP_FABLE_FALLBACK"
  set -- --program "$program" --step "$next_step" --tag "$BASE_RUNG" --counted "${cnt:-0}" --last "${last:--}" --diagnosed "$dx" --fable-blocked "$fb"
  if out="$(policy_query "$@")" && policy_read "$out"; then
    BASE_RUNG="$P_BASE"
    trial_arm "${cnt:-0}" "${conts:-0}"
    if [ "$TRIAL_ARM" = shifted ] && [ "${cnt:-0}" -eq 0 ] && ! { out="$(policy_query "$@" --trial shifted)" && policy_read "$out"; }; then
      policy_fail   # 3.6 shift: one ladder rung below the base
      P_PLANNED="$(rung_at $(( $(rung_index "$BASE_RUNG") - 1 )))" || P_PLANNED="$BASE_RUNG"
      P_RUNG="$P_PLANNED"; P_FALLBACK="$LOOP_FABLE_FALLBACK"; P_LOG=""
    else
      while IFS= read -r l; do [ -n "$l" ] && loop_log "rung policy: $l"; done <<<"$P_LOG"
      [ "$POLICY_FAILED" = 1 ] && loop_log "rung policy: controls.py rung works again"
      POLICY_FAILED=0
    fi
    PLANNED_RUNG="$P_PLANNED"; RUNG="$P_RUNG"; FABLE_FALLBACK_RUNG="$P_FALLBACK"; ATTEMPT=$(( ${cnt:-0} + 1 ))
    return 0
  fi
  [ "$HAVE_CONTROLS" = 1 ] && policy_fail
  if [ -n "$LOOP_FLOOR_RUNG" ] && rung_valid "$LOOP_FLOOR_RUNG"; then BASE_RUNG="$(rung_max "$BASE_RUNG" "$LOOP_FLOOR_RUNG")"; fi
  trial_arm "${cnt:-0}" "${conts:-0}"
  r="$BASE_RUNG"
  # a shifted step runs one rung below its tag until a counted failure (continues keep the shifted rung)
  if [ "$TRIAL_ARM" = shifted ] && [ "${cnt:-0}" -eq 0 ]; then r="$(rung_at $(( $(rung_index "$BASE_RUNG") - 1 )))" || r="$BASE_RUNG"; fi
  if [ "${cnt:-0}" -gt 0 ] && [ "$LOOP_ESCALATE" = "1" ] && rung_valid "$last"; then r="$(rung_max "$(rung_up "$last")" "$BASE_RUNG")"; fi
  if diagnosed "$next_step"; then r="$(top_rung)"; fi
  PLANNED_RUNG="$r"
  if [ "${r%%-*}" = "fable" ] && [ "$fb" = 1 ]; then r="$LOOP_FABLE_FALLBACK"; fi
  RUNG="$r"; ATTEMPT=$(( ${cnt:-0} + 1 ))
}

# ---- stuck steps (kit 3.0) ------------------------------------------------------------------------
# stuck_reason <counted|waiting> <step> <planned rung> <counted> <noprog> <waits> <LOOP_STUCK 0|1>, after
# an attempt that ended with the step unticked: prints why the step is stuck, nothing when it is not.
# Waiting, limit, env-fault and first-interruption outcomes are not counted; only (e) applies to waits.
stuck_reason() {
  if [ "$1" = waiting ]; then
    if [ "$6" -gt 8 ]; then echo "$6 WAITING outcomes"; fi
    return 0
  fi
  if [ "$7" = 1 ]; then echo "worker printed LOOP_STUCK"
  elif [ "$3" = "$(top_rung)" ]; then echo "failed on the top rung $3"
  elif { [ "$LOOP_ESCALATE" != 1 ] || [ "$LOOP_MODEL_SELECTION" != 1 ]; } && [ "$4" -ge "$STALL_LIMIT" ]; then echo "$4 attempts and escalation is off"
  elif [ "$5" -ge "$STALL_LIMIT" ]; then echo "$5 attempts without progress"
  else
    case "$2" in *dx) echo "the diagnosis failed"; return 0 ;; esac   # a dx step gets one counted attempt
    if diagnosed "$2"; then echo "failed again after its diagnosis"; fi
  fi
  return 0
}

# step_stuck <step> <reason>: insert the diagnose step <step>dx (top rung) directly before <step> and
# commit it; the next iteration runs it. A stuck diagnose step, or a step stuck after its diagnosis, is
# deferred (defer_step). Runs only between iterations (no worker alive); the commit takes loop/TASKS.md
# only. Called from a subshell by recover_interrupted: use only $program and files, no other globals.
step_stuck() {
  local id="$1" why="$2" c l had_marker
  case "$id" in
    *dx) defer_step "${id%dx}" "diagnosis $id stuck" "$why"; return 0 ;;
  esac
  if diagnosed "$id"; then defer_step "$id" "stuck after diagnosis (${id}dx)" "$why"; return 0; fi
  if [ "${LOOP_DIAGNOSE:-1}" != 1 ]; then defer_step "$id" "stuck, diagnose step off (LOOP_DIAGNOSE=0)" "$why"; return 0; fi
  had_marker=0; [ -f "$RUNNER_COMMIT_FILE" ] && had_marker=1   # left by a failed runner commit earlier in this run
  runner_commit_begin "chore(loop): diagnose $id" "loop/TASKS.md"
  if ! insert_diagnose_step "$id" "$(top_rung)"; then [ "$had_marker" = 1 ] || runner_commit_end; loop_log "step $id stuck ($why); ${id}dx not inserted (it exists already or $id is not unchecked)"; return 0; fi
  read -r c l _ <<<"$(attempt_get "$program" "$id")"
  attempt_put "$program" "$id" "${c:-0}" "${l:--}" 0 0
  if loop_commit "chore(loop): diagnose $id" "loop/TASKS.md"; then runner_commit_end
  else loop_log "could not commit the diagnose step ${id}dx; it stays in loop/TASKS.md (the next start commits it)"; fi
  loop_log "step $id stuck ($why); inserted ${id}dx before it"
}

# defer_step <id> <reason> <why>: <id>, an unfinished <id>dx and every still-unchecked id on <id>'s
# "Dependents:" line become `- [~]` with a Deferred line; one owner-queue line for <id>; committed as
# "chore(loop): defer <id>". The runner then carries on with the next unchecked step (or program).
# An optional <extra> is added to the owner's action in the queue line (an owner kill: the attempt files).
defer_step() {
  local id="$1" reason="$2" why="$3" extra="${4:-}" today deps own="" dep_ok="" d text done_n total
  today="$(date -u +%Y-%m-%d)"
  deps="$(step_dependents "$id")"
  for d in $deps; do
    if grep -q "^- \[ \] \*\*${d}\*\*" "$TASKS_FILE"; then dep_ok="$dep_ok $d"
    elif ! grep -q "^- \[.\] \*\*${d}\*\*" "$TASKS_FILE"; then loop_log "Dependents of $id: no step $d in loop/TASKS.md; ignored"; fi
  done
  dep_ok="${dep_ok# }"
  grep -q "^- \[ \] \*\*${id}\*\*" "$TASKS_FILE" && own="$id"
  grep -q "^- \[ \] \*\*${id}dx\*\*" "$TASKS_FILE" && own="${own:+$own }${id}dx"
  if [ -z "$own$dep_ok" ]; then loop_log "step $id stuck ($why); nothing left to defer"; return 0; fi
  text="$(step_text "$id")"
  runner_commit_begin "chore(loop): defer $id" "loop/TASKS.md" "$LOOP_OWNER_QUEUE"
  [ -n "$own" ] && defer_steps "$today" "$reason" $own
  [ -n "$dep_ok" ] && defer_steps "$today" "depends on deferred $id" $dep_ok
  done_n="$(grep -c '^- \[x\]' "$TASKS_FILE" || true)"; total="$(grep -cE '^- \[( |x|~)\]' "$TASKS_FILE" || true)"
  owner_queue_add "- $today · ${text:-$id} · $program $id · owner: review the deferred step, its diagnosis ${id}dx and dependents ${dep_ok:-none}${extra:+; $extra} · meanwhile: $done_n/$total steps of $program completed; the runner moved on" \
    || loop_log "could not write the owner queue $LOOP_OWNER_QUEUE"
  if loop_commit "chore(loop): defer $id" "loop/TASKS.md" "$LOOP_OWNER_QUEUE"; then runner_commit_end
  else loop_log "could not commit the deferral of $id; it stays in the working tree (the next start commits it)"; fi
  attempt_put "$program" "$id" 0 -; attempt_put "$program" "${id}dx" 0 -
  interrupts_put "$program" "$id" 0; interrupts_put "$program" "${id}dx" 0
  rm -f "$BASELINE_FILE"
  loop_log "step $id stuck ($why): $reason"
  loop_log "deferred: $own${dep_ok:+ $dep_ok}"
}

# ---- runner verification (kit 4.0, FEATURES § 2) -------------------------------------------------
# verify_after_done [own]: after an attempt that ticked its step ([x], or a worker-written [~]), with
# LOOP_VERIFY != off, re-check the step with loop/engine/verify.py (the clause from the attempt's start commit).
# Sets VERIFY_REC (record_attempt fields of the attempt) and VERIFY_REOPENED=1 when a failed check reopened the
# step: one runner commit `chore(loop): verifier reopened <id> [<id>]` unticks it, adds the `Note from
# verifier` and a FAILED PROGRESS entry. `error` never reopens. Steps other than the attempt's own that were
# open at the start commit and are ticked after it (S035b, verify.py's `others`) are unticked in the same
# commit (or in their own `chore(loop): verifier reopened <ids> [<id>]` when the step itself stays done), each
# with `Note from verifier (<date>): ticked during <id>'s attempt, not verified`. own=0 (an attempt that ended
# unticked): only that check, no verification. With LOOP_VERIFY=off nothing runs and nothing is logged (3.x).
VERIFY_REC=(); VERIFY_REOPENED=0; VERIFY_PY_ERR=0
verify_after_done() {
  local own="${1:-1}"
  VERIFY_REC=(); VERIFY_REOPENED=0
  [ "${LOOP_VERIFY:-off}" = off ] && return 0
  [ -n "$next_step" ] || return 0
  [ "$own" = 0 ] || grep -qE "^- \[[x~]\] \*\*${next_step}\*\*" "$TASKS_FILE" || return 0
  if [ "$HAVE_PY" != 1 ] || [ ! -f "$LOOP_DIR/engine/verify.py" ]; then
    [ "$VERIFY_PY_ERR" = 1 ] || loop_log "verify: needs python3 and loop/engine/verify.py; off"
    VERIFY_PY_ERR=1; return 0
  fi
  VERIFY_PY_ERR=0
  local line rc res n secs unch changed reason vrung vtok vcost vsecs vres others today q msg
  line="$(python3 -B "$LOOP_DIR/engine/verify.py" run --step "$next_step" --loop-dir "$LOOP_DIR" --start-sha "$before_sha" \
    --mode "$([ "$own" = 0 ] && echo off || echo "$LOOP_VERIFY")" --total-timeout "$ITERATION_TIMEOUT" --tsv 2>"$STATE_DIR/verify.err")"; rc=$?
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
    python3 "$LOOP_DIR/loop_metrics.py" record "$LOOP_DIR" - kind=verify "program=$program" "step=$next_step" \
      "rung=$vrung" "tokens_total=${vtok:-0}" "cost_usd=$vcost" "secs=${vsecs%.*}" "result=$vres" 2>/dev/null || true
  fi
  today="$(date -u +%Y-%m-%d)"; q=""
  if [ "$changed" = 1 ]; then
    loop_log "verify: $next_step wording changed by the worker; the original wording is used"
    q="- $today · $next_step Verify: wording changed by the worker · $program $next_step · owner: check the step's wording in loop/TASKS.md · meanwhile: verified against the original wording"
    if ! grep -qF "· $next_step Verify: wording changed by the worker · $program $next_step ·" "$REPO_ROOT/$LOOP_OWNER_QUEUE" 2>/dev/null; then
      owner_queue_add "$q" || loop_log "could not write the owner queue $LOOP_OWNER_QUEUE"
    else q=""; fi
  fi
  case "$res" in
    pass|unchecked)
      loop_log "verify passed: $next_step — ${n:-0} checks, ${secs}s$([ "$res" = unchecked ] && echo ", ${unch:-0} unchecked")" ;;
    fail)
      msg="chore(loop): verifier reopened $next_step [$next_step]"
      runner_commit_begin "$msg" "loop/TASKS.md" "loop/PROGRESS.md" ${q:+"$LOOP_OWNER_QUEUE"}
      if python3 -B "$LOOP_DIR/engine/verify.py" reopen --step "$next_step" --loop-dir "$LOOP_DIR" --reason "$reason" \
          --others "$others" 2>>"$STATE_DIR/verify.err"; then
        if loop_commit "$msg" "loop/TASKS.md" "loop/PROGRESS.md" ${q:+"$LOOP_OWNER_QUEUE"}; then runner_commit_end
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
    loop_commit "chore(loop): verify wording changed $next_step [$program]" "$LOOP_OWNER_QUEUE" \
      || loop_log "could not commit the owner-queue line; it stays in the working tree (the next start commits it)"
  fi
  return 0
}

# verify_reopen_others <ids>: S035b. Untick the comma-separated steps another step's worker ticked during the
# attempt of $next_step (one runner commit `chore(loop): verifier reopened <ids> [<id>]`); nothing without ids.
verify_reopen_others() {
  local ids="$1" msg
  [ -n "$ids" ] || return 0
  msg="chore(loop): verifier reopened ${ids//,/ } [$next_step]"
  runner_commit_begin "$msg" "loop/TASKS.md"
  if python3 -B "$LOOP_DIR/engine/verify.py" reopen --step "$next_step" --loop-dir "$LOOP_DIR" --others "$ids" \
      --others-only 2>>"$STATE_DIR/verify.err"; then
    if loop_commit "$msg" "loop/TASKS.md"; then runner_commit_end
    else loop_log "could not commit the reopening of ${ids//,/ }; it stays in the working tree (the next start commits it)"; fi
    loop_log "verify: ${ids//,/ } ticked by $next_step's worker; reopened"
  else
    runner_commit_end
    loop_log "verify error: could not reopen ${ids//,/ } (ticked by $next_step's worker)"
  fi
}

# ---- worker --------------------------------------------------------------------------------
# load_controls (kit 3.7, CONTROLS § 2.1): before every attempt, sets every CONTROL_KEYS name from
# `python3 -B loop/controls.py env` (raw KEY=VALUE lines: default < env-defaults < models.conf < overlay).
# Without python3 or controls.py, or when it fails: from CONTROL_BASE overridden by loop/models.conf read now
# (in a subshell), as in 3.6. Output names outside CONTROL_KEYS are ignored; nothing is eval'd or sourced.
CONTROLS_ERR=""; CONTROLS_FAILED=0
load_controls() {
  local k v line out="" err rc
  if [ "$HAVE_CONTROLS" = 1 ]; then
    out="$(python3 -B "$LOOP_DIR/controls.py" --loop-dir "$LOOP_DIR" env 2>"$STATE_DIR/controls-env.err")"; rc=$?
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
      [ -f "$LOOP_DIR/models.conf" ] && . "$LOOP_DIR/models.conf" >/dev/null 2>&1
      for k in $CONTROL_KEYS; do printf '%s=%s\n' "$k" "${!k//$'\n'/ }"; done
    )"
  fi
  while IFS= read -r line; do
    k="${line%%=*}"; v="${line#*=}"
    case " $CONTROL_KEYS " in *" $k "*) printf -v "$k" '%s' "$v" ;; esac
  done <<<"$out"
  case "$LOOP_TURN_BUDGET" in ''|*[!0-9]*) LOOP_TURN_BUDGET=50 ;; esac
  case "$LOOP_MAX_CONTINUES" in ''|*[!0-9]*) LOOP_MAX_CONTINUES=4 ;; esac
  case "$LOOP_RUNG_TRIAL" in off|alternate|all) ;; *) LOOP_RUNG_TRIAL=off ;; esac
  TIMEOUT_SECS="$(to_seconds "$ITERATION_TIMEOUT")"
  SOFT_SECS="$(to_seconds "$SOFT_LIMIT")"
  return 0
}
# apply_owner_requests (kit 3.7, CONTROLS § 1.4): between attempts the runner applies the owner's pending
# requests (loop/.state/requests/*.json) and commits them itself; the result goes to the log.
apply_owner_requests() {
  [ "$HAVE_CONTROLS" = 1 ] || return 0
  compgen -G "$STATE_DIR/requests/*.json" >/dev/null || return 0
  local line
  while IFS= read -r line; do [ -n "$line" ] && loop_log "controls: $line"; done < <(
    python3 -B "$LOOP_DIR/controls.py" --loop-dir "$LOOP_DIR" apply --as-runner 2>&1 9>&-)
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
# @builtin ones included) in loop/.state/plugin-list.json, fetched once per runner (call it in the
# runner's own shell, not in a subshell) and only when LOOP_WORKER_PLUGINS_DROP is set.
LEAN_PLUGIN_FILE=""
lean_plugin_list() {
  [ -n "$LEAN_PLUGIN_FILE" ] && return 0
  LEAN_PLUGIN_FILE="$STATE_DIR/plugin-list.json"
  if [ -n "$TIMEOUT_BIN" ]; then "$TIMEOUT_BIN" 60 "$CLAUDE_BIN" plugin list --json </dev/null >"$LEAN_PLUGIN_FILE" 2>/dev/null || : >"$LEAN_PLUGIN_FILE"
  else "$CLAUDE_BIN" plugin list --json </dev/null >"$LEAN_PLUGIN_FILE" 2>/dev/null || : >"$LEAN_PLUGIN_FILE"; fi
  return 0
}

# lean_settings <settings file> <hook command or ''> <plugin list file or ''> <MCP config file>: writes the
# lean worker's settings file and, with LOOP_WORKER_CLAUDEAI=0, the strict MCP config holding only the
# LOOP_WORKER_MCP servers (docs/lean-workers.md § Launch recipe); prints one message per line for lean_log_once.
# The writer is loop/lean_settings.py, shared with run_loop.ps1.
lean_settings() {
  python3 "$LOOP_DIR/lean_settings.py" "$1" "$REPO_ROOT" "$2" "$LOOP_WORKER_CLAUDEAI" "$LOOP_WORKER_HOOKS" "$LOOP_WORKER_PLUGINS_DROP" "$3" "$4" "$LOOP_WORKER_MCP"
}

# worker_launch_prep [resume session id]: builds WORKER_ARGS (extra claude flags) and WORKER_ENV
# (K=V for the worker) for fresh and resumed sessions alike (docs/lean-workers.md § Turn budget,
# § Launch recipe). A fresh attempt starts without the turn-budget state; a resumed session keeps it
# (told only once). LOOP_TURN_BUDGET=0 and lean mode off: nothing added, today's command line.
# LOOP_WORKER_LEAN=1 (python3 needed for the JSON merge): one settings file with the lean switches.
WORKER_HOOK_MISSING_LOGGED=0
worker_launch_prep() {
  local resume="${1:-}" settings="$STATE_DIR/worker-settings.json" hook="$LOOP_DIR/turn_budget.sh" budget="$LOOP_TURN_BUDGET"
  local lean=0 hookcmd="" msg plist mcpfile="$STATE_DIR/worker-mcp.json"
  WORKER_ARGS=(); WORKER_ENV=()
  [ -n "$resume" ] || rm -f "$STATE_DIR/turn-budget"
  if [ "$budget" -gt 0 ] && [ ! -x "$hook" ]; then
    [ "$WORKER_HOOK_MISSING_LOGGED" = 1 ] || loop_log "turn budget: $hook missing or not executable; running without the budget (re-run install.sh)"
    WORKER_HOOK_MISSING_LOGGED=1; budget=0
  fi
  if [ "$LOOP_WORKER_LEAN" = 1 ]; then
    if command -v python3 >/dev/null 2>&1; then lean=1
    else lean_log_once "lean worker needs python3; running without it"; fi
  fi
  [ "$budget" -gt 0 ] && hookcmd="\"$hook\""
  if [ "$lean" = 1 ]; then
    plist=""; [ -n "$LOOP_WORKER_PLUGINS_DROP" ] && lean_plugin_list && plist="$LEAN_PLUGIN_FILE"
    while IFS= read -r msg; do [ -n "$msg" ] && lean_log_once "$msg"; done < <(lean_settings "$settings" "$hookcmd" "$plist" "$mcpfile")
    [ "$LOOP_WORKER_HOOKS" = 0 ] && WORKER_ARGS+=(--setting-sources "")
    WORKER_ARGS+=(--settings "$settings")
    [ "$LOOP_WORKER_CLAUDEAI" = 0 ] && WORKER_ARGS+=(--strict-mcp-config --mcp-config "$mcpfile")
    [ "$LOOP_WORKER_MEMORY" = 0 ] && WORKER_ENV+=("CLAUDE_CODE_DISABLE_AUTO_MEMORY=1")
  elif [ "$budget" -gt 0 ]; then
    printf '{"hooks":{"PostToolUse":[{"matcher":"*","hooks":[{"type":"command","command":%s}]}]}}\n' \
      "$(json_str "$hookcmd")" >"$settings"
    WORKER_ARGS=(--settings "$settings")
  fi
  [ "$budget" -gt 0 ] && WORKER_ENV+=("LOOP_TURN_BUDGET=$budget" "LOOP_TURN_STATE=$STATE_DIR/turn-budget" "LOOP_STEP_ID=${next_step:-}")
  WORKER_SKIP=(--dangerously-skip-permissions); WORKER_WRAP=(); SANDBOX_LAUNCH_FAIL=""; SANDBOX_BIN=""
  [ "$LOOP_SANDBOX" = off ] || sandbox_launch_prep "$settings" "$lean$budget"
}

# ---- sandboxed workers (kit 4.0, FEATURES § 1) ------------------------------------------------------
# With LOOP_SANDBOX=off nothing here runs: the worker argv stays the 3.x one byte for byte.
# sandbox_launch_prep <settings file> <lean+budget flags>: asks loop/engine/sandbox.py for the mode's launch
# changes (FEATURES § 1.3). It merges the sandbox settings into the one --settings file (an empty one when lean
# mode and the turn budget wrote none), drops --dangerously-skip-permissions where told, appends the mode's
# flags, prefixes the wrapper (srt / container) and adds the environment. Any failure fails closed:
# SANDBOX_LAUNCH_FAIL is set and run_worker starts no worker (an environment fault of kind sandbox).
sandbox_launch_prep() {
  local settings="$1" kind val out rc reason
  if ! command -v python3 >/dev/null 2>&1 || [ ! -f "$LOOP_DIR/engine/sandbox.py" ]; then
    SANDBOX_LAUNCH_FAIL="needs python3 and loop/engine/sandbox.py"; return 1
  fi
  [ "$2" = "00" ] && { printf '{}\n' >"$settings"; WORKER_ARGS+=(--settings "$settings"); }
  out="$(python3 -B "$LOOP_DIR/engine/sandbox.py" argv --mode "$LOOP_SANDBOX" --loop-dir "$LOOP_DIR" \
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
  [ "$LOOP_SANDBOX" = "$SANDBOX_OK" ] && return 0
  if [ "$LOOP_SANDBOX" = off ]; then loop_log "sandbox: off"; SANDBOX_OK=off; SANDBOX_FAIL=""; return 0; fi
  if ! command -v python3 >/dev/null 2>&1 || [ ! -f "$LOOP_DIR/engine/sandbox.py" ]; then
    reason="needs python3 and loop/engine/sandbox.py"
  else
    out="$(python3 -B "$LOOP_DIR/engine/sandbox.py" check --mode "$LOOP_SANDBOX" --loop-dir "$LOOP_DIR" --json 2>/dev/null)"; rc=$?
    if [ "$rc" -eq 0 ]; then
      SANDBOX_OK="$LOOP_SANDBOX"; SANDBOX_FAIL=""
      loop_log "sandbox: $LOOP_SANDBOX"
      return 0
    fi
    reason="$(printf '%s' "$out" | python3 -c 'import json, sys
try: print(json.load(sys.stdin).get("reason") or "")
except Exception: pass' 2>/dev/null)"
    [ -n "$reason" ] || reason="sandbox.py check exited $rc"
  fi
  SANDBOX_OK=""
  ENV_KIND=sandbox; ENV_DETAIL="$reason"
  if [ "$SANDBOX_FAIL" != "$LOOP_SANDBOX $reason" ]; then
    loop_log "sandbox: unavailable ($reason); waiting"
    local line="- $(date -u +%Y-%m-%d) · sandbox $LOOP_SANDBOX unavailable: $reason · $program · owner: install what is missing or set LOOP_SANDBOX=off · meanwhile: nothing runs"
    if ! grep -qF "· sandbox $LOOP_SANDBOX unavailable: $reason · $program ·" "$REPO_ROOT/$LOOP_OWNER_QUEUE" 2>/dev/null; then
      local msg="chore(loop): sandbox $LOOP_SANDBOX unavailable [$program]"
      runner_commit_begin "$msg" "$LOOP_OWNER_QUEUE"
      owner_queue_add "$line" || loop_log "could not write the owner queue $LOOP_OWNER_QUEUE"
      if loop_commit "$msg" "$LOOP_OWNER_QUEUE"; then runner_commit_end
      else loop_log "could not commit the sandbox owner-queue line; it stays in the working tree (the next start commits it)"; fi
    fi
    SANDBOX_FAIL="$LOOP_SANDBOX $reason"
  fi
  return 1
}

# run_worker <output file> <model> <effort> [resume session id] -> exit status of claude (124 = safety cap).
# The worker runs in the background so the runner can log the soft limit; a signal to the runner
# interrupts `wait`, so it waits again until the worker really exits (graceful stop). With python3 it
# streams events (stream-json) into the output file, named as `out=` in loop/.state/current.
run_worker() {
  local out="$1" model="$2" effort="$3" resume="${4:-}" prompt pid watchdog="" notifier guard rc
  local -a args=() cmd=("$CLAUDE_BIN")
  if [ -n "$resume" ]; then prompt="$RESUME_PROMPT"; args+=(--resume "$resume"); else prompt="$(cat "$PROMPT_FILE")"; fi
  [ "$HAVE_PY" = 1 ] && args+=(--output-format stream-json --verbose)
  echo "out=$out" >>"$STATE_DIR/current"
  if [ "$LOOP_MODEL_SELECTION" = "1" ] && [ -n "$model" ]; then
    args+=(--model "$model")
    [ -n "$effort" ] && args+=(--effort "$effort")
  fi
  worker_launch_prep "$resume"
  if [ -n "$SANDBOX_LAUNCH_FAIL" ]; then echo "sandbox: $SANDBOX_LAUNCH_FAIL" >"$out"; return 125; fi
  args+=(${WORKER_ARGS[@]+"${WORKER_ARGS[@]}"})
  [ -n "$SANDBOX_BIN" ] && cmd=("$SANDBOX_BIN")
  [ "${#WORKER_ENV[@]}" -gt 0 ] && cmd=(env "${WORKER_ENV[@]}" "${cmd[@]}")
  cmd=(${WORKER_WRAP[@]+"${WORKER_WRAP[@]}"} "${cmd[@]}")
  if [ -n "$TIMEOUT_BIN" ]; then
    "$TIMEOUT_BIN" --kill-after=30s "$ITERATION_TIMEOUT" \
      "${cmd[@]}" -p "$prompt" ${WORKER_SKIP[@]+"${WORKER_SKIP[@]}"} ${args[@]+"${args[@]}"} </dev/null >"$out" 2>&1 6>&- 9>&- &
    pid=$!
    echo "worker_pid=$pid" >>"$STATE_DIR/current"
  else
    "${cmd[@]}" -p "$prompt" ${WORKER_SKIP[@]+"${WORKER_SKIP[@]}"} ${args[@]+"${args[@]}"} </dev/null >"$out" 2>&1 6>&- 9>&- &
    pid=$!
    echo "worker_pid=$pid" >>"$STATE_DIR/current"
    ( sleep "$TIMEOUT_SECS"
      if kill -0 "$pid" 2>/dev/null; then kill -TERM "$pid" 2>/dev/null; sleep 30; kill -KILL "$pid" 2>/dev/null; fi
    ) 6>&- 9>&- &
    watchdog=$!
  fi
  ( sleep "$SOFT_SECS"
    kill -0 "$pid" 2>/dev/null && loop_log "step ${next_step:-?} still running after $SOFT_LIMIT; letting it finish (safety cap $ITERATION_TIMEOUT)"
  ) 6>&- 9>&- &
  notifier=$!
  watch_caps
  ( attempt_watchdog "$pid" "$out" ) 6>&- 9>&- &
  guard=$!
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
  return "$rc"
}

# ---- attempt watchdog (kit 3.7, CONTROLS §§ 2.5, 3) ----------------------------------------------------
# Runs next to the worker. Every 2 s: an owner kill naming this attempt (`.state/owner_kill`: program, step
# and started match), the relative cap (WATCH_REL s), and every TOKEN_CAP_EVERY s the token cap (WATCH_TOK
# tokens so far, `loop_metrics.py live`, the source of status.py's tokens so far). On a trigger it writes
# `.state/kill-reason` (`owner_kill <mode>` | `relative_cap` | `token_cap`) and kills the worker tree.
KILL_FILE="$STATE_DIR/owner_kill"; KILL_REASON_FILE="$STATE_DIR/kill-reason"
KILL_NOTE_STEP=""; KILL_NOTE_REASON=""; WATCH_NOEST_LOGGED=0
is_ratio() { case "$1" in ''|*[!0-9.]*|*.*.*|.) return 1 ;; esac; awk -v v="$1" 'BEGIN { exit !(v + 0 > 0) }'; }
# watch_caps: the caps of the attempt about to start, from the values load_controls read and its estimate:
# WATCH_REL = max(floor, k × est_secs), never above the safety cap; WATCH_TOK = N × est_tokens (0 = off).
watch_caps() {
  WATCH_REL=0; WATCH_TOK=0; WATCH_REL_TXT=""
  if is_ratio "$LOOP_RELATIVE_CAP"; then
    if [ -n "${est_secs:-}" ] && [ "$est_secs" -gt 0 ] 2>/dev/null; then
      WATCH_REL="$(awk -v k="$LOOP_RELATIVE_CAP" -v e="$est_secs" -v f="$(to_seconds "$LOOP_RELATIVE_CAP_FLOOR")" -v c="$TIMEOUT_SECS" \
        'BEGIN { s = k * e; if (s < f + 0) s = f + 0; if (s > c + 0) s = c + 0; printf "%d", s }')"
      WATCH_REL_TXT="$LOOP_RELATIVE_CAP × est ${est_secs}s, floor $LOOP_RELATIVE_CAP_FLOOR"
    elif [ "$WATCH_NOEST_LOGGED" = 0 ]; then
      loop_log "relative cap: step ${next_step:-?} has no time estimate; the cap is off for its attempt"; WATCH_NOEST_LOGGED=1
    fi
  fi
  if is_ratio "$LOOP_STEP_TOKEN_CAP"; then
    if [ "$HAVE_PY" = 1 ] && [ -n "${est_tokens:-}" ] && [ "$est_tokens" -gt 0 ] 2>/dev/null; then
      WATCH_TOK="$(awk -v n="$LOOP_STEP_TOKEN_CAP" -v t="$est_tokens" 'BEGIN { printf "%d", n * t }')"
    elif [ "$WATCH_NOEST_LOGGED" = 0 ]; then
      loop_log "token cap: step ${next_step:-?} has no token estimate or no live token count (python3); the cap is off for its attempt"; WATCH_NOEST_LOGGED=1
    fi
  fi
  return 0
}
attempt_watchdog() { # <worker pid> <raw output file>
  local pid="$1" out="$2" now why="" line="" next_tok=$(( start + TOKEN_CAP_EVERY )) tok mode
  while sleep 2 && proc_alive "$pid"; do
    now=$(date +%s)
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
      read -r tok _ <<<"$(python3 "$LOOP_DIR/loop_metrics.py" live "$out" 2>/dev/null)"
      case "$tok" in ''|*[!0-9]*) tok=0 ;; esac
      [ "$tok" -ge "$WATCH_TOK" ] && { why=token_cap; line="token cap $WATCH_TOK reached ($tok tokens so far)"; }
    fi
    if [ -n "$why" ]; then
      printf '%s\n' "$why" >"$KILL_REASON_FILE.tmp" && mv -f "$KILL_REASON_FILE.tmp" "$KILL_REASON_FILE"
      loop_log "attempt watchdog: $line; killing step ${next_step:-?} (worker $pid and its processes)"
      kill_tree "$pid"
      return 0
    fi
  done
  return 0
}
kill_reason_text() { # <kill-reason> -> the resume note's reason
  case "$1" in
    "owner_kill "*) echo "killed by the owner (mode ${1#owner_kill })" ;;
    relative_cap) echo "killed at the relative cap (k × the step's expected time)" ;;
    token_cap) echo "killed at the token cap (N × the step's expected tokens)" ;;
    *) echo "killed ($1)" ;;
  esac
}

# record_attempt <outcome> [extra k=v …]: one line in loop/metrics.jsonl (python3 only).
record_attempt() {
  [ "$HAVE_PY" = 1 ] || return 0
  local outcome="$1" k_cont LOOP_SANDBOX_REC=""; shift
  [ "${LOOP_SANDBOX:-off}" = off ] || LOOP_SANDBOX_REC="sandbox=$LOOP_SANDBOX"
  # continues = the step's continue count before this attempt (loop/.state/attempts, 5th value)
  read -r _ _ _ _ k_cont <<<"$(attempt_get "$program" "${next_step:-?}")"
  python3 "$LOOP_DIR/loop_metrics.py" record "$LOOP_DIR" "${info:--}" \
    "program=$program" "step=${next_step:-?}" "rung=$RUNG" "base_rung=$BASE_RUNG" "model=${RUNG%%-*}" "effort=${RUNG#*-}" \
    "attempt=$ATTEMPT" "resumed=${resume_used:-0}" "rc=$rc" "started=$start" "ended=$(date +%s)" "secs=$elapsed" \
    "est_secs=${est_secs:-}" "est_tokens=${est_tokens:-}" "est_source=${est_src:-}" "outcome=$outcome" "continues=${k_cont:-0}" \
    "tag_rung=$BASE_RUNG" "trial_arm=${TRIAL_ARM:-off}" ${LOOP_SANDBOX_REC:+"$LOOP_SANDBOX_REC"} "$@" 2>/dev/null || true
}

# stop_check: a graceful stop was requested (loop/start.sh --stop or a signal) -> stop now.
# The flag is left in place; only a plain loop/start.sh clears it.
stop_check() {
  if [ -f "$STOP_FILE" ]; then
    loop_log "stop requested by stop flag: stopping after the finished step${1:+ ($1)}; loop/start.sh clears the flag."
    loop_log "=== loop end ==="
    exit 7
  fi
  if [ "$stop_signal" -eq 1 ]; then
    loop_log "stop requested by signal: stopping after the finished step${1:+ ($1)}."
    loop_log "=== loop end ==="
    exit 7
  fi
}

# upgrade_check (kit 3.7, CONTROLS §§ 2.4, 4): between attempts, no worker alive. `.state/owner_upgrade`
# with at=step hands over now; at=program only when the active program has no unchecked step left (before
# advance_program archives it or finds nothing queued). Hand-over: log, `.state/upgrade-pending` (from, to,
# t, at, program, queue, runner), the request removed, a copy of loop/upgrade_helper.sh started detached
# (install.sh overwrites the script itself; setsid + nohup survive start.sh killing this tmux session; fds
# 6-9 closed so it never holds the loop lock), then exit 9. No stop flag is set.
UPGRADE_REQ="$STATE_DIR/owner_upgrade"
upgrade_check() {
  [ -f "$UPGRADE_REQ" ] || return 0
  local at from to helper="$LOOP_DIR/upgrade_helper.sh" run="$STATE_DIR/upgrade_helper.run.sh"
  at="$(sed -n 's/^at=//p' "$UPGRADE_REQ" 2>/dev/null | tail -n 1)"
  case "$at" in
    step) ;;
    program) [ "$(unchecked_in "$TASKS_FILE")" -eq 0 ] || return 0 ;;
    *) loop_log "upgrade request ignored and removed: at='$at' (step or program)"; rm -f "$UPGRADE_REQ"; return 0 ;;
  esac
  from="$(head -n 1 "$LOOP_DIR/KIT_VERSION" 2>/dev/null | tr -d '[:space:]')"; from="${from:-unknown}"
  to="$(head -n 1 "$(loop_kit_home)/VERSION" 2>/dev/null | tr -d '[:space:]')"; to="${to:-unknown}"
  if [ ! -f "$helper" ]; then
    loop_log "upgrade requested at $at boundary, but loop/upgrade_helper.sh is missing; request removed (run $(loop_kit_home)/install.sh by hand while the runner is stopped)"
    rm -f "$UPGRADE_REQ"; return 0
  fi
  loop_log "upgrade requested at $at boundary: $from -> $to; handing over to the upgrade helper"
  printf 'from=%s\nto=%s\nt=%s\nat=%s\nprogram=%s\nqueue=%s\nrunner=%s\n' "$from" "$to" "$(date +%s)" "$at" \
    "$(program_slug "$TASKS_FILE" 2>/dev/null)" "$LOOP_OWNER_QUEUE" "$$" >"$UPGRADE_PENDING.tmp" \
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
  loop_log "=== loop end ==="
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
  [ -n "$LOOP_RUN_WINDOWS" ] || return 0
  if [ "$HAVE_CONTROLS" != 1 ]; then gate_err_once "run windows set but python3 or loop/controls.py missing; windows ignored"; return 0; fi
  out="$(python3 -B "$LOOP_DIR/controls.py" --loop-dir "$LOOP_DIR" window-next --windows "$LOOP_RUN_WINDOWS" --tz "$LOOP_RUN_TZ" 2>&1 9>&-)"; rc=$?
  case "$out" in ''|*[!0-9]*) [ "$rc" -eq 0 ] && rc=1 ;; esac
  if [ "$rc" -ne 0 ]; then gate_err_once "run windows ignored: $(printf '%s' "$out" | head -c 200 | tr '\n' ' ')"; return 0; fi
  WIN_NX="$out"
}
# ---- budget guards (kit 3.7, CONTROLS § 2.2 checks 4-6) ------------------------------------------------
# Program token / cost budget, rolling 24-hour token / cost cap (loop/metrics.jsonl, archives included) and
# the plan-usage guard (plan-usage.json, ignored with one warning per stale or missing spell), decided by
# `loop_metrics.py guard`. A trip adds one owner-queue line (de-duplicated by .state/guard-tripped, key=) and
# the runner waits (kind budget or guard) until the condition clears or the owner raises or clears the limit.
GUARD_FILE="$STATE_DIR/guard-tripped"; GUARD_WARN=""
plan_usage_file() { loop_config_get LOOP_PLAN_USAGE "$(loop_kit_home)/plan-usage.json" | tr -d '\n'; }
guard_clear() {
  [ -f "$GUARD_FILE" ] || return 0
  loop_log "guard: $(kv key "$GUARD_FILE") cleared; resuming"
  rm -f "$GUARD_FILE"
}
guard_trip() { # <key> <reason> <until epoch|0>
  [ "$(kv key "$GUARD_FILE")" = "$1" ] && return 0
  local msg="chore(loop): guard $1 tripped" meanwhile="the runner holds before the next step"
  [ "$3" -gt 0 ] && meanwhile="$meanwhile until $(utc_of "$3")"
  printf 'key=%s\nt=%s\nreason=%s\n' "$1" "$(date +%s)" "$2" >"$GUARD_FILE.tmp" && mv -f "$GUARD_FILE.tmp" "$GUARD_FILE"
  runner_commit_begin "$msg" "$LOOP_OWNER_QUEUE"
  local how="raise or clear $1 (loop/controls.py set|unset $1, or the web page)"
  case "$1" in policy:*) how="raise or clear the machine policy's ${1#policy:} (loop/controls.py policy set|unset ${1#policy:}, or the web page)" ;; esac
  owner_queue_add "- $(date -u +%Y-%m-%d) · $2 · $program · owner: $how to resume · meanwhile: $meanwhile" \
    || loop_log "could not write the owner queue $LOOP_OWNER_QUEUE"
  if loop_commit "$msg" "$LOOP_OWNER_QUEUE"; then runner_commit_end
  else loop_log "could not commit the guard owner-queue line; it stays in the working tree (the next start commits it)"; fi
}
# budget_guard: 0 = no guard tripped (or none set); 1 = GATE_* set (kind budget or guard).
budget_guard() {
  local k on=0 out line wc="" wt="" hit="" kind until key reason gw="$LOOP_GUARD_WEEKLY" g5="$LOOP_GUARD_5H" gws="" g5s=""
  # the machine policy's plan_guard (CONTROLS § 5): the stricter (lower non-zero) threshold of policy and platform
  if [ "$POL_WEEKLY" != 0 ] && [ "$(pct_stricter "$gw" "$POL_WEEKLY")" = b ]; then gw="$POL_WEEKLY"; gws=1; fi
  if [ "$POL_5H" != 0 ] && [ "$(pct_stricter "$g5" "$POL_5H")" = b ]; then g5="$POL_5H"; g5s=1; fi
  for k in LOOP_PROGRAM_TOKEN_BUDGET LOOP_PROGRAM_COST_BUDGET LOOP_DAY_TOKEN_CAP LOOP_DAY_COST_CAP gw g5; do
    case "${!k:-0}" in ''|0|0.0|0.00) ;; *) on=1 ;; esac
  done
  if [ "$on" = 0 ]; then GUARD_WARN=""; guard_clear; return 0; fi
  if [ "$HAVE_PY" != 1 ]; then gate_err_once "budget guards set but python3 or loop/loop_metrics.py missing; guards ignored"; return 0; fi
  out="$(python3 -B "$LOOP_DIR/loop_metrics.py" guard "$LOOP_DIR" "$program" \
    "LOOP_PROGRAM_TOKEN_BUDGET=$LOOP_PROGRAM_TOKEN_BUDGET" "LOOP_PROGRAM_COST_BUDGET=$LOOP_PROGRAM_COST_BUDGET" \
    "LOOP_DAY_TOKEN_CAP=$LOOP_DAY_TOKEN_CAP" "LOOP_DAY_COST_CAP=$LOOP_DAY_COST_CAP" "LOOP_GUARD_WEEKLY=$gw" \
    "LOOP_GUARD_5H=$g5" "LOOP_GUARD_MAX_AGE=$LOOP_GUARD_MAX_AGE" "usage=$(plan_usage_file)" 2>&1 9>&-)" \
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
  if [ "$key" = LOOP_GUARD_WEEKLY ] && [ -n "$gws" ]; then key="policy:plan_guard.weekly"; reason="${reason/(LOOP_GUARD_WEEKLY)/(machine policy plan_guard.weekly)}"; fi
  if [ "$key" = LOOP_GUARD_5H ] && [ -n "$g5s" ]; then key="policy:plan_guard.five_hour"; reason="${reason/(LOOP_GUARD_5H)/(machine policy plan_guard.five_hour)}"; fi
  GATE_KIND="$kind"; GATE_UNTIL="$until"; GATE_REASON="$reason"
  if [ "$until" -gt 0 ]; then GATE_LINE="guard: $reason; waiting until $(utc_of "$until")"
  else GATE_LINE="guard: $reason; waiting until the owner raises or clears $key"; fi
  guard_trip "$key" "$reason" "$until"
  return 1
}
# ---- machine policy (kit 3.7, CONTROLS § 5) ------------------------------------------------------------
# policy.json (LOOP_POLICY, default <kit home>/policy.json), read through `controls.py policy runner`
# whenever its inode, mtime or size changes; missing, invalid or unreadable = no limits, one log line.
# max_active_workers N > 0: before an attempt the runner takes one of N flock slots (slots/slot-<i>.lock next to
# the policy file, fd 6; without flock(1) a pid dir slot-<i>.d), held until run_worker returns; the worker and
# every background job run with 6>&-. While it waits it refreshes the heartbeat slots/waiting/<platform id>
# (pid, repo, since, rank) each round; it leaves a free slot to a better-ranked runner whose heartbeat is fresh
# (< 120 s, pid alive). plan_guard joins budget_guard (stricter threshold wins).
POLICY_FILE="$(loop_config_get LOOP_POLICY "$(loop_kit_home)/policy.json")"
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
    loop_log "machine policy: python3 or loop/controls.py missing; no machine limits"; return 0
  fi
  out="$(python3 -B "$LOOP_DIR/controls.py" --loop-dir "$LOOP_DIR" policy runner --platform "$PLATFORM_ID" 2>&1 6>&- 9>&-)" \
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
    pid_runs "$pid" run_loop.sh || continue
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
      elif pid_dir_lock "$SLOTS_DIR/slot-$i.d" 0 run_loop.sh; then SLOT_HELD="$SLOTS_DIR/slot-$i.d"; break; fi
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
trap 'restore_push; slot_release >/dev/null 2>&1; slot_unwait; loop_lock_release' EXIT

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
    GATE_LINE="outside run window, next start $(utc_of "$nx") (windows ${LOOP_RUN_WINDOWS}${LOOP_RUN_TZ:+, zone $LOOP_RUN_TZ})"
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
  for f in "$STATE_DIR/controls.json" "$HOLD_FILE" "$LOOP_DIR/models.conf" "$STATE_DIR/owner_stop_after_program" "$POLICY_FILE" ${pu:+"$pu"}; do
    [ -e "$f" ] || { printf '%s - ' "$f"; continue; }
    stat -c '%n %i %Y %s ' "$f" 2>/dev/null || stat -f '%N %i %m %z ' "$f" 2>/dev/null
  done
}
# gate_wait: one wait round of at most 15 s; ends early on the stop flag, a signal, the until time, or an
# owner change. The caller then re-runs the loop top (requests, stop check, load_controls, the gate).
gate_wait() {
  local sig0 i=0 n=15
  [ "$GATE_KIND" = slot ] && n="${LOOP_SLOT_POLL:-5}"   # a slot wait re-checks the slots every 5 s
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
  local s end rem
  env_waits=$((env_waits + 1))
  s="$(env_backoff_secs "$env_waits" "$(to_seconds "$ENV_BACKOFF_MAX")")"
  end=$(( $(date +%s) + s ))
  loop_log "environment fault ($1: $2); waiting $(( (s + 59) / 60 )) min (until $(date -u -d "@$end" '+%H:%M UTC' 2>/dev/null || date -u -r "$end" '+%H:%M UTC' 2>/dev/null || echo later)), then retrying step ${next_step:-?} on $RUNG (wait $env_waits)." || true
  wait_state_set env "$end" "environment fault ($1)"
  while :; do
    { [ -f "$STOP_FILE" ] || [ "$stop_signal" -eq 1 ]; } && break
    rem=$(( end - $(date +%s) )); [ "$rem" -gt 0 ] || break
    sleep $(( rem < 15 ? rem : 15 ))
  done
  wait_state_clear
  return 0
}
# env_precheck: the environment is fit to start a worker (enough free disk; the pending probe of a
# worker's ENV_FAULT entry passes). Otherwise sets ENV_KIND/ENV_DETAIL and fails.
env_precheck() {
  local mb prc
  mb="$(free_mb "$REPO_ROOT")"
  if [ -n "$mb" ] && [ "$LOOP_MIN_FREE_MB" -gt 0 ] && [ "$mb" -lt "$LOOP_MIN_FREE_MB" ]; then
    ENV_KIND=disk; ENV_DETAIL="$mb MB free, below $LOOP_MIN_FREE_MB MB"; return 1
  fi
  if [ "${LOOP_SANDBOX:-off}" != off ] || [ "${SANDBOX_OK:-off}" != off ]; then sandbox_check || return 1; fi
  if [ -n "$ENV_PROBE" ] && [ "$ENV_PROBE_STEP" = "$next_step" ]; then
    (cd "$REPO_ROOT" && ${TIMEOUT_BIN:+"$TIMEOUT_BIN" 60} bash -c "$ENV_PROBE") </dev/null >/dev/null 2>&1 6>&- 9>&-; prc=$?
    if [ "$prc" -ne 0 ]; then ENV_KIND=probe; ENV_DETAIL="$ENV_PROBE exited $prc"; return 1; fi
    loop_log "environment probe passed for step $next_step: $ENV_PROBE"
  fi
  ENV_PROBE=""; ENV_PROBE_STEP=""
  return 0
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

# untick_uncommitted <step>: a step is done only when its tick is committed. A tick in loop/TASKS.md
# that HEAD does not have (worker killed at the safety cap after ticking, a failed commit or hook) is
# undone, so the attempt counts as unfinished and its leftovers stay attempt files for the retry.
# head_has_tick <step>: HEAD's loop/TASKS.md has the step ticked. Captured first, then grepped: under
# pipefail, `git show … | grep -q` fails on a file larger than the pipe buffer (grep -q exits at the
# first match, git show dies of SIGPIPE), which made every committed tick look uncommitted.
head_has_tick() {
  local committed
  committed="$(git show "HEAD:loop/TASKS.md" 2>/dev/null)" || return 1
  grep -q "^- \[x\] \*\*$1\*\*" <<<"$committed"
}

untick_uncommitted() {
  grep -q "^- \[x\] \*\*$1\*\*" "$TASKS_FILE" || return 0
  head_has_tick "$1" && return 0
  sed -i.bak "s/^- \[x\] \*\*$1\*\*/- [ ] **$1**/" "$TASKS_FILE" && rm -f "$TASKS_FILE.bak"
  loop_log "un-ticked $1: its tick was never committed"
}

# Called once at start, before recover_interrupted. A leftover loop/.state/runner-commit (lib.sh) means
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
  if { [ "${#add[@]}" -eq 0 ] || git add -- "${add[@]}"; } && git commit -q -m "chore(loop): complete interrupted runner commit ($msg)" -- "${com[@]}"; then
    loop_log "completed an interrupted runner commit ($msg): ${com[*]}"
    runner_commit_end
  else
    loop_log "could not complete the interrupted runner commit ($msg); loop/.state/runner-commit kept for the next start"
  fi
}

# raw_info <raw output file>: extract an interrupted attempt's raw output (its live tokens, python3 only)
# into "<raw>.info" and print that path; prints nothing when there is no such file.
raw_info() {
  [ "$HAVE_PY" = 1 ] && [ -n "$1" ] && [ -f "$1" ] || return 0
  python3 "$LOOP_DIR/loop_metrics.py" extract "$1" "$1.txt" "$1.info" 2>/dev/null && echo "$1.info"
}
# drop_raw <raw output file>: an interrupted attempt's output is not needed once it is handled (only
# the runner's own mktemp files, never another path a damaged state file might name).
drop_raw() { case "${1##*/}" in claude-loop-iter.*) rm -f "$1" "$1.txt" "$1.info" ;; esac; return 0; }

# Called once at start. A leftover loop/.state/current is an attempt this runner did not see to its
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
    drop_raw "$(kv out "$cur")"
    attempt_put "$c_prog" "$c_step" 0 -; interrupts_put "$c_prog" "$c_step" 0; rm -f "$RESUME_NOTE" "$cur"
    case "$c_step" in *dx) ;; *) rm -f "$BASELINE_FILE" ;; esac
    return 0
  fi
  # ticked but not committed: the step is not done; the next attempt verifies it again and ticks it
  untick_uncommitted "$c_step"
  # no baseline for this step (kit upgrade): what was dirty when the attempt began is the best guess
  if [ "$(head -n 1 "$BASELINE_FILE" 2>/dev/null)" != "# program=$c_prog step=${c_step%dx}" ] && [ -f "$STATE_DIR/current.dirty" ]; then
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
      loop_log "step $c_step interrupted $n times: this interruption counts as a failed attempt$( [ -z "$why" ] && [ "$LOOP_ESCALATE" = 1 ] && [ "$LOOP_MODEL_SELECTION" = 1 ] && rung_valid "$c_rung" && echo "; next attempt escalates to $(policy_up "$c_rung")")."
      [ -n "$why" ] && ( program="$c_prog"; step_stuck "$c_step" "$why" )
    fi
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

# loop/.state/resume-note for the worker (loop/PROMPT.md step 5): which dirty files are the loop's own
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
      if [ -n "$af" ] && [ "$next_step" = "$KILL_NOTE_STEP" ]; then echo "reason=$KILL_NOTE_REASON"
      else case "$next_step" in
        *dx) [ -n "$af" ] && echo "reason=attempts of ${next_step%dx} (the step this one diagnoses) left changes" ;;
        *) [ -n "$af" ] && echo "reason=an earlier attempt of this step left changes" ;;
      esac; fi
      [ -z "$af" ] && echo "reason=the loop's own files have uncommitted changes"
    fi
    echo "dirty before the step (not the loop's; never touch):"
    baseline_lines
    echo "dirty now (loop files not included):"
    step_dirty_list
    echo "loop files (the loop's own; keep their changes and commit them with your step):"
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
elif [ ! -f "$LOOP_DIR/controls.py" ]; then loop_log "controls: loop/controls.py missing; overlay ignored"
else HAVE_CONTROLS=1; fi
load_controls

# ---- main loop -----------------------------------------------------------------------------
ladder_txt="off"; [ "$LOOP_MODEL_SELECTION" = "1" ] && ladder_txt="on, default $LOOP_DEFAULT_RUNG"
metrics_txt="off (no python3)"; [ "$HAVE_PY" = 1 ] && metrics_txt="on"
loop_log "=== loop start: repo=$REPO_ROOT soft limit=$SOFT_LIMIT, safety cap=$ITERATION_TIMEOUT (${TIMEOUT_BIN:-bash watchdog}) push disabled while running; model ladder $ladder_txt; metrics $metrics_txt ==="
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
while :; do
  apply_owner_requests
  stop_check
  upgrade_check
  advance_program; arc=$?
  if [ "$arc" -eq 2 ]; then
    if [ -n "$STOPPED_STAY" ]; then
      loop_log "stop after program $STOPPED_AFTER: archived; owner asked to stop after it; the stop flag is set, so the runner stays stopped (the next queued program starts on the next loop/start.sh)."
    else
      loop_log "stop after program $STOPPED_AFTER: archived; owner asked to stop after it (the next queued program starts on the next loop/start.sh)."
    fi
    loop_log "=== loop end ==="
    exit 7
  fi
  if [ "$arc" -ne 0 ]; then
    loop_log "No unchecked steps and no queued program. Stopping."
    break
  fi
  current="$(program_slug "$TASKS_FILE")"
  if [ "$current" != "$program" ]; then program="$current"; stalls=0; FORCE_RUNG=""; RESUME_SID=""; loop_log "active program: $program"; fi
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
  iteration=$((iteration + 1))

  remaining="$(unchecked_in "$TASKS_FILE")"
  next_step="$(grep -m1 '^- \[ \]' "$TASKS_FILE" | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')"
  choose_rung
  resume_used=0
  # the first interruption is not counted: the resumed attempt keeps the interrupted attempt's rung
  if [ "$next_step" = "$RESUME_STEP" ] && [ -n "$RESUME_RUNG" ] && rung_valid "$RESUME_RUNG"; then RUNG="$RESUME_RUNG"; fi
  if [ -n "$FORCE_RUNG" ]; then RUNG="$FORCE_RUNG"; fi
  # Environment fault before a worker starts (low disk, failing probe): wait, then check again.
  if ! env_precheck; then
    slot_release
    iteration=$((iteration - 1))
    env_fault_wait "$ENV_KIND" "$ENV_DETAIL"
    continue
  fi
  resume="$RESUME_SID"; [ -n "$resume" ] && resume_used=1
  FORCE_RUNG=""; RESUME_SID=""
  est_secs=""; est_tokens=""; est_src=""
  if [ "$HAVE_PY" = 1 ]; then
    read -r est_secs est_tokens est_src <<<"$(python3 "$LOOP_DIR/loop_metrics.py" estimate "$LOOP_DIR" "$BASE_RUNG" "$STEP_LINE" 2>/dev/null)"
  fi
  before_sha="$(head_sha)"
  out="$(mktemp "${TMPDIR:-/tmp}/claude-loop-iter.XXXXXX")"; txt="$out.txt"; info="$out.info"

  dirty_list >"$STATE_DIR/current.dirty"
  baseline_ensure "$program" "${next_step%dx}"   # a diagnose step <id>dx works on <id>'s baseline
  write_resume_note; KILL_NOTE_STEP=""
  rm -f "$KILL_FILE" "$KILL_REASON_FILE"   # an owner kill left for an earlier attempt never hits this one
  start=$(date +%s)
  printf 'program=%s\nstep=%s\nrung=%s\nbase_rung=%s\nattempt=%s\nresumed=%s\nstarted=%s\nest_secs=%s\nest_tokens=%s\nest_source=%s\nboot_id=%s\nplanned_rung=%s\ntrial_arm=%s\n' \
    "$program" "$next_step" "$RUNG" "$BASE_RUNG" "$ATTEMPT" "$resume_used" "$start" "$est_secs" "$est_tokens" "$est_src" "$(boot_id)" "$PLANNED_RUNG" "$TRIAL_ARM" >"$STATE_DIR/current"
  ladder_note=""; [ "$LOOP_MODEL_SELECTION" = "1" ] && ladder_note=" on $RUNG, attempt $ATTEMPT${resume:+, resumed}"
  loop_log "--- iteration $iteration [$program]: step ${next_step:-?} ($remaining unchecked)$ladder_note ---"
  run_worker "$out" "${RUNG%%-*}" "${RUNG#*-}" "$resume"; rc=$?
  slot_release   # before the post-attempt work: a long apply or commit never holds a machine slot
  elapsed=$(( $(date +%s) - start ))
  kill_reason="$(head -n 1 "$KILL_REASON_FILE" 2>/dev/null)"; kill_outcome=""; kill_mode=""

  if [ "$HAVE_PY" = 1 ]; then
    python3 "$LOOP_DIR/loop_metrics.py" extract "$out" "$txt" "$info" 2>/dev/null || { cp "$out" "$txt"; : >"$info"; }
  else
    cp "$out" "$txt"; : >"$info"
  fi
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
    loop_log "iteration $iteration hit the $ITERATION_TIMEOUT limit (safety cap; session killed) after ${elapsed}s."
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
        loop_log "owner kill (mode stop): step $next_step not counted; stop flag set (loop/start.sh runs it again on $RUNG)."
        loop_log "=== loop end ==="
        exit 7 ;;
      defer)
        kill_files="$(attempt_files | cut -c4- | paste -sd ' ' -)"   # before defer_step drops the baseline
        defer_step "${next_step%dx}" "deferred by the owner (killed)" "owner kill, mode defer" "attempt files left in the tree: ${kill_files:-none}"
        continue ;;
    esac
  fi

  # A signal stopped the runner and the worker ended with it, step not ticked (shutdown, tmux kill):
  # not the step's fault. Count nothing, keep loop/.state/current: the next start resumes the step.
  if [ "$stop_signal" -eq 1 ] && [ "$rc" -ne 0 ] && grep -q "^- \[ \] \*\*${next_step}\*\*" "$TASKS_FILE"; then
    record_attempt "interrupted"
    rm -f "$out" "$txt" "$info"
    loop_log "step $next_step interrupted by signal; it resumes on the next start."
    loop_log "=== loop end ==="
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
    FORCE_RUNG="${FABLE_FALLBACK_RUNG:-$LOOP_FABLE_FALLBACK}"; RESUME_SID="$session_id"
    iteration=$((iteration - 1))
    loop_log "Fable usage limit reached at step ${next_step:-?}; continuing ${session_id:+the same session }on $FORCE_RUNG now (Fable skipped for $(( (fs + 59) / 60 )) min)."
    continue
  fi

  # Account usage limit: not the step's fault and not a stall. Wait for the reset, retry the same step
  # (a half-done attempt is picked up like a timed-out one: loop/PROMPT.md dirty-tree rule).
  if [ -z "$kill_outcome" ] && [ "$failed" = 1 ] && usage_limit_hit "$txt"; then
    limit_waits=$((limit_waits + 1))
    if [ "$LIMIT_MAX_WAITS" -gt 0 ] && [ "$limit_waits" -gt "$LIMIT_MAX_WAITS" ]; then
      record_attempt "limit"
      rm -f "$out" "$txt" "$info"
      loop_log "usage limit still in force after $LIMIT_MAX_WAITS waits; stopping."
      exit 6
    fi
    wait_s="$(limit_wait_seconds "$txt")"
    record_attempt "limit" "wait_secs=$wait_s"
    rm -f "$out" "$txt" "$info"
    iteration=$((iteration - 1))
    until_txt="$(date -u -d "@$(( $(date +%s) + wait_s ))" '+%H:%M UTC' 2>/dev/null || echo 'the reset')"
    wait_of="$limit_waits"; [ "$LIMIT_MAX_WAITS" -gt 0 ] && wait_of="$limit_waits/$LIMIT_MAX_WAITS"
    loop_log "account usage limit reached; waiting $(( (wait_s + 59) / 60 )) min (until $until_txt), then retrying step ${next_step:-?} (wait $wait_of)."
    wait_end=$(( $(date +%s) + wait_s ))
    wait_state_set usage "$wait_end" "usage limit"
    while [ "$(date +%s)" -lt "$wait_end" ]; do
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
    if grep -qE '^[[:space:]]*LOOP_ENV_FAULT[[:space:]]*$' "$txt"; then
      ENV_KIND=worker; ENV_DETAIL="worker reported LOOP_ENV_FAULT, see loop/PROGRESS.md"
      ENV_PROBE="$(env_probe_of "$next_step")"; ENV_PROBE_STEP="$next_step"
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
  if [ -n "$ENV_KIND" ]; then
    record_attempt "env_fault" "env_kind=$ENV_KIND"
    rm -f "$out" "$txt" "$info"
    FORCE_RUNG="$RUNG"
    iteration=$((iteration - 1))
    env_fault_wait "$ENV_KIND" "$ENV_DETAIL"
    continue
  fi
  env_waits=0; ENV_PROBE=""; ENV_PROBE_STEP=""

  # Markers must stand on their own line (mentions inside sentences are ignored).
  # A legacy LOOP_BLOCKED (a worker on a pre-3.0 PROMPT) is a failed attempt: it escalates and feeds
  # the stuck-step path below like any unticked attempt. Nothing exits on it (kit 3.0).
  legacy_blocked=0
  if grep -qE '^[[:space:]]*LOOP_BLOCKED[[:space:]]*$' "$txt"; then
    legacy_blocked=1
    loop_log "Worker printed legacy LOOP_BLOCKED at $program step ${next_step:-?}; counted as a failed attempt (never a stop). See loop/PROGRESS.md."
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
  if [ "$step_finished" = 1 ]; then verify_after_done; [ "$VERIFY_REOPENED" = 1 ] && step_finished=0
  else verify_after_done 0; fi
  read -r cnt last noprog waits conts <<<"$(attempt_get "$program" "$next_step")"
  if [ "$step_finished" = 1 ]; then
    record_attempt "done" ${VERIFY_REC[@]+"${VERIFY_REC[@]}"}
    attempt_put "$program" "$next_step" 0 -; interrupts_put "$program" "$next_step" 0
    case "$next_step" in *dx) ;; *) rm -f "$BASELINE_FILE" ;; esac   # a dx step shares its step's baseline
    loop_log "step done: ${next_step:-?} [$program] — $(progress_of "$TASKS_FILE"), ${elapsed}s; next: $(grep -m1 '^- \[ \]' "$TASKS_FILE" | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*' || true)"
    trial_safety_check
  else
    # Not ticked: a WAITING handoff (background job) keeps the rung; a turn-budget CONTINUE the worker
    # was told to make (hook state told=1, below LOOP_MAX_CONTINUES) gets a fresh session on the same
    # rung without counting; anything else escalates next time (docs/lean-workers.md § Turn budget).
    # A step that is stuck (stuck_reason) gets a diagnose step instead: step_stuck.
    stuck_mark=0; grep -qE '^[[:space:]]*LOOP_STUCK[[:space:]]*$' "$txt" && stuck_mark=1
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
    elif [ "$cont_told" = 1 ] && [ "$conts" -lt "$LOOP_MAX_CONTINUES" ]; then
      conts=$((conts + 1))
      turns="$(sed -n 's/^num_turns=//p' "$info" 2>/dev/null | head -n 1)"
      case "$turns" in ''|0|*[!0-9]*) turns="$(kv turns "$STATE_DIR/turn-budget")" ;; esac
      record_attempt "continue" "turns=${turns:-}"
      attempt_put "$program" "$next_step" "$cnt" "$last" "$noprog" "$waits" "$conts"
      FORCE_RUNG="$RUNG"
      loop_log "continue: $next_step after ${turns:-?} turns — fresh session on $RUNG"
      why=""
    else
      if [ "$cont_told" = 1 ]; then loop_log "continue: $next_step limit LOOP_MAX_CONTINUES=$LOOP_MAX_CONTINUES reached; counted as INCOMPLETE"
      elif [ "$cont_claim" = 1 ]; then loop_log "continue: $next_step claimed without a turn-budget message; counted as INCOMPLETE"; fi
      if [ "$VERIFY_REOPENED" = 1 ]; then record_attempt "verify_failed" "${VERIFY_REC[@]}"
      elif [ -n "$kill_outcome" ]; then record_attempt "$kill_outcome" ${kill_mode:+"kill_mode=$kill_mode"}
      elif [ "$rc" -eq 124 ]; then record_attempt "killed"
      elif [ "$legacy_blocked" = 1 ]; then record_attempt "blocked"
      elif [ "$(head_sha)" != "$before_sha" ]; then record_attempt "handoff"
      else record_attempt "no_progress"; fi
      cnt=$((cnt + 1))
      if [ "$(head_sha)" != "$before_sha" ]; then noprog=0; else noprog=$((noprog + 1)); fi
      attempt_put "$program" "$next_step" "$cnt" "$RUNG" "$noprog" "$waits" "$conts"
      why="$(stuck_reason counted "$next_step" "$PLANNED_RUNG" "$cnt" "$noprog" "$waits" "$stuck_mark")"
      if [ -z "$why" ] && [ "$LOOP_ESCALATE" = "1" ] && [ "$LOOP_MODEL_SELECTION" = "1" ] && [ "$(policy_up "$RUNG")" != "$RUNG" ]; then
        loop_log "step ${next_step:-?} not finished on $RUNG; next attempt escalates to $(policy_up "$RUNG")."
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

loop_log "=== loop end ==="
