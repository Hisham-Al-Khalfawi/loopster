# Shared helpers for loopster/runner.sh, loopster/new_program.sh and loopster/start.sh. Source, do not run.
# shellcheck shell=bash

# Old names (RENAME.md § 5): aliases.sh beside this file holds the alias tables; an old LOOP_* environment variable
# is exported under its LOOPSTER_* name (new wins) with the once-per-day notice, on stderr or appended to
# LOOPSTER_ALIAS_LOG (the runner sets it to its log before sourcing this file).
# shellcheck source=/dev/null
if [ -f "$(dirname "${BASH_SOURCE[0]}")/aliases.sh" ]; then
  . "$(dirname "${BASH_SOURCE[0]}")/aliases.sh"
  loopster_env_compat ${LOOPSTER_ALIAS_LOG:+"$LOOPSTER_ALIAS_LOG"}
else
  loopster_conf_text() { [ -f "$1" ] && cat "$1"; return 0; }
  loopster_old_env() { LOOPSTER_OLD_ENV=(); }
fi

LOOPSTER_DIR="${LOOPSTER_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
# Started through the 4.x link `loop` -> `loopster` (RENAME.md § 6.1, until 5.0): use the real folder, so git paths  # names: old
# never cross the link.
[ -L "$LOOPSTER_DIR" ] && LOOPSTER_DIR="$(cd "$LOOPSTER_DIR" && pwd -P)"
REPO_ROOT="${REPO_ROOT:-$(git -C "$LOOPSTER_DIR" rev-parse --show-toplevel 2>/dev/null || dirname "$LOOPSTER_DIR")}"
TASKS_FILE="$LOOPSTER_DIR/TASKS.md"
PROGRESS_FILE="$LOOPSTER_DIR/PROGRESS.md"
PROGRESS_TEMPLATE="$LOOPSTER_DIR/PROGRESS.template.md"
QUEUE_DIR="$LOOPSTER_DIR/queue"        # gitignored: programs waiting their turn
ARCHIVE_DIR="$LOOPSTER_DIR/archive"    # committed: finished programs (TASKS + PROGRESS)
LOCK_FILE="$LOOPSTER_DIR/.lock"
LOG_FILE="$LOOPSTER_DIR/loopster.log"
STATE_DIR="$LOOPSTER_DIR/.state"      # gitignored: attempts per step, Fable skip, current attempt (kit 2.0)
METRICS_FILE="$LOOPSTER_DIR/metrics.jsonl"  # gitignored: one record per attempt of the active program
# Owner queue (kit 3.0): items the loop could not settle, relative to the repo root; spans programs.
LOOPSTER_OWNER_QUEUE="${LOOPSTER_OWNER_QUEUE:-loopster/OWNER_QUEUE.md}"
S000_STEP='- [ ] **S000** {rung:sonnet-high est:15m tok:3M} Fill the "Project specifics" section of `loopster/RULES.md` from the repository itself: stack; install; exact commands to build, run all unit tests, run one test, run integration/e2e tests, lint and type-check (give each a short name for Verify lines); how to start the app and check it works; required services/containers; slow or flaky areas; paths not to touch. Then delete the PROJECT-SPECIFICS-PENDING line. Verify: each command written there was run once and behaved as described (results in the PROGRESS entry); `grep -c PROJECT-SPECIFICS-PENDING loopster/RULES.md` prints 0.'

# Machine config (kit 4.0, GENERALIZE § 2): <kit home>/config.env, PARSED here, never sourced. Same grammar as
# config.py: KEY=value lines, '#' comments, blank lines, optional quotes around the whole value, CRLF ok.
# loop_kit_home: LOOPSTER_HOME, else LOOP_KIT_HOME, else ${CLAUDE_CONFIG_DIR:-$HOME/.claude}/loopster; the old folder  # names: old
# <claude home>/loop-kit only while setup has not moved it (RENAME.md § 2; engine/aliases.py kit_home).  # names: old
loop_kit_home() {
  local base="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
  if [ -n "${LOOPSTER_HOME:-}" ]; then printf '%s\n' "$LOOPSTER_HOME"
  elif [ -n "${LOOP_KIT_HOME:-}" ]; then printf '%s\n' "$LOOP_KIT_HOME"  # names: old
  elif [ ! -e "$base/loopster" ] && [ -d "$base/loop-kit" ]; then printf '%s/loop-kit\n' "$base"  # names: old
  else printf '%s/loopster\n' "$base"; fi
}
# loop_config_path: LOOPSTER_CONFIG when set (empty = no file), else <kit home>/config.env.
loop_config_path() { if [ -n "${LOOPSTER_CONFIG+x}" ]; then printf '%s\n' "$LOOPSTER_CONFIG"; else printf '%s/config.env\n' "$(loop_kit_home)"; fi; }
# loop_config_file_get KEY: the file's value (last line wins); status 1 when the file or the key is absent.
# An old LOOP_* key in the file is read as its LOOPSTER_* name; the new key wins when the file has both (RENAME § 5).
loop_config_file_get() {
  local f line k v out="" found=1 oldk="" oldout="" oldfound=1
  f="$(loop_config_path)"; [ -n "$f" ] && [ -f "$f" ] && [ -r "$f" ] || return 1
  oldk="$(loopster_setting_old "$1" 2>/dev/null)" || oldk=""
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    line="${line#"${line%%[![:space:]]*}"}"; line="${line%"${line##*[![:space:]]}"}"
    case "$line" in ''|'#'*) continue ;; esac
    k="${line%%=*}"; [ "$k" != "$line" ] || continue
    k="${k%"${k##*[![:space:]]}"}"
    [ "$k" = "$1" ] || { [ -n "$oldk" ] && [ "$k" = "$oldk" ]; } || continue
    v="${line#*=}"; v="${v#"${v%%[![:space:]]*}"}"
    if [ "${#v}" -ge 2 ] && [ "${v:0:1}" = "${v: -1}" ] && { [ "${v:0:1}" = '"' ] || [ "${v:0:1}" = "'" ]; }; then
      v="${v:1:${#v}-2}"
    fi
    if [ "$k" = "$1" ]; then out="$v"; found=0; else oldout="$v"; oldfound=0; fi
  done <"$f"
  if [ "$found" != 0 ] && [ "$oldfound" = 0 ]; then out="$oldout"; found=0; fi
  [ "$found" = 0 ] && printf '%s\n' "$out"
  return "$found"
}
# loop_config_get KEY [default]: environment (non-empty) > config.env > DEFAULT; a leading '~/' becomes $HOME/.
loop_config_get() {
  local v
  [[ "$1" =~ ^[A-Z][A-Z0-9_]*$ ]] || { printf '%s\n' "${2-}"; return 0; }
  if [ -n "${!1:-}" ]; then v="${!1}"; elif ! v="$(loop_config_file_get "$1")"; then v="${2-}"; fi
  case "$v" in "~") v="$HOME" ;; "~/"*) v="$HOME/${v#\~/}" ;; esac
  printf '%s\n' "$v"
}

loop_log() { printf '[%s] %s\n' "$(date -u '+%Y-%m-%d %H:%M:%S UTC')" "$*" | tee -a "$LOG_FILE"; }
# log_strip_suffixes: stdin -> stdout without the trailing " · worker=w<n>" / " · agent=<name>" of kit 4.1 attempt
# lines (FEATURES § 11.2 rule 2), so a 3.x pattern reads them unchanged. engine/common.py split_log_suffixes is its twin.
log_strip_suffixes() { sed -E 's/( · (worker|agent)=[A-Za-z0-9_.-]+)+$//'; }

# progress_of <tasks file>: "<done>/<total> steps (<pct>%)" — inserted steps count, so it can dip.
# Deferred steps (`- [~]`) count in the total: "…, <k> deferred" when there are any.
progress_of() {
  local d t k
  [ -f "$1" ] || { echo "0/0 steps (0%)"; return; }
  d="$(grep -c '^- \[x\]' "$1" || true)"; t="$(grep -cE '^- \[( |x|~)\]' "$1" || true)"
  k="$(grep -c '^- \[~\]' "$1" || true)"
  [ "${t:-0}" -gt 0 ] || { echo "0/0 steps (0%)"; return; }
  echo "$d/$t steps ($(( d * 100 / t ))%)$( [ "${k:-0}" -gt 0 ] && echo ", $k deferred")"
}
# Graceful-stop flag inside .git (never shows in `git status`, so workers never see a dirty tree).
STOP_FILE="$(git -C "$REPO_ROOT" rev-parse --absolute-git-dir 2>/dev/null || echo "$LOOPSTER_DIR")/loop-stop"
# Number of unchecked steps in a tasks file (0 when the file does not exist). Deferred (`- [~]`) and
# ticked steps do not count: a program whose remaining steps are all deferred is finished.
unchecked_in() { [ -f "$1" ] || { echo 0; return; }; grep -c '^- \[ \]' "$1" || true; }

# Program slug from the first line `<!-- program: <slug> -->` (falls back to "program").
program_slug() {
  local s
  s="$(sed -n '1s/^<!-- program: \([a-z0-9][a-z0-9-]*\) -->$/\1/p' "$1" 2>/dev/null)"
  echo "${s:-program}"
}

LOCK_DIR="$LOOPSTER_DIR/.lock.d"       # lock fallback where flock(1) is missing (e.g. macOS)
have_flock() { [ -z "${LOOPSTER_NO_FLOCK:-}" ] && command -v flock >/dev/null 2>&1; }  # LOOPSTER_NO_FLOCK=1 forces the fallback (tests)

# True when <pid> is alive and its command line contains <pattern> (a pid from before a reboot may
# now belong to an unrelated process).
pid_runs() { [ -n "$1" ] && kill -0 "$1" 2>/dev/null && ps -o args= -p "$1" 2>/dev/null | grep -qF -- "$2"; }

# Lock fallback where flock(1) is missing: pid_dir_lock <dir> <wait seconds> <command pattern>.
# Takes <dir> (pid inside); a holder that is dead or no longer runs <pattern> is stale. Returns 1
# when still held after <wait> seconds (0 = do not wait). Release: pid_dir_unlock <dir>.
pid_dir_lock() {
  local d="$1" w="$2" pat="$3" pid i=0
  while :; do
    if mkdir "$d" 2>/dev/null; then echo $$ >"$d/pid"; return 0; fi
    pid="$(cat "$d/pid" 2>/dev/null || true)"
    if [ -n "$pid" ] && ! pid_runs "$pid" "$pat"; then rm -rf "$d"; continue; fi
    [ "$i" -ge "$w" ] && return 1
    i=$((i + 1)); sleep 1
  done
}
pid_dir_unlock() { [ "$(cat "$1/pid" 2>/dev/null || true)" = "$$" ] && rm -rf "$1"; return 0; }

# Start lock: serializes start.sh, install.sh and the watchdog's start (check → launch) on fd 7.
# start_lock <wait seconds>. The flock is released when the process exits; the fallback needs
# start_unlock (an EXIT trap). Close fd 7 (7>&-) for anything that outlives the caller.
START_LOCK="$STATE_DIR/start.lock"
start_lock() {
  mkdir -p "$STATE_DIR" || return 1
  if have_flock; then exec 7>"$START_LOCK"; flock -w "$1" 7; return; fi
  pid_dir_lock "$START_LOCK.d" "$1" "$(basename "$0")"
}
start_unlock() { have_flock && return 0; pid_dir_unlock "$START_LOCK.d"; }

# Runner side: take the per-repo lock for the rest of this process. Returns 1 when held elsewhere.
# Waits up to 3 s: a status probe (loop_runner_active) may hold the lock for an instant.
loop_lock_acquire() {
  if have_flock; then exec 9>"$LOCK_FILE"; flock -w 3 9; return; fi
  pid_dir_lock "$LOCK_DIR" 3 runner.sh
}
loop_lock_release() {
  have_flock && return 0
  [ "$(cat "$LOCK_DIR/pid" 2>/dev/null || true)" = "$$" ] && rm -rf "$LOCK_DIR"
  return 0
}
loop_runner_active() { # true when a runner.sh holds this repo's lock
  if have_flock; then
    [ -f "$LOCK_FILE" ] || return 1
    ! flock -n "$LOCK_FILE" true 2>/dev/null
    return
  fi
  pid_runs "$(cat "$LOCK_DIR/pid" 2>/dev/null || true)" runner.sh
}

# runner_session <repo root> [prefix]: the runner's tmux session name, <prefix>-<name>-<hash> (prefix loopster;
# kits before 4.9 used loop).
runner_session() { printf '%s-%s-%s' "${2:-loopster}" "$(basename "$1" | tr -c 'A-Za-z0-9_-' '-' | sed 's/-*$//')" "$(path_hash "$1")"; }
# tmux_runner_live <session>: true only while a runner (runner.sh, or the old run_loop.sh) still runs in one of  # names: old
# the session's panes. start.sh's session outlives its runner ("press Enter to close"): that leftover window,
# a missing session and a missing tmux server (after a reboot) are all idle. The pane's own command
# (bash -c "'…/runner.sh'; echo …; read -r _") names the runner too, so the pane process counts only when it
# is the runner itself (no `read -r _`); otherwise one of its descendants must be.
tmux_runner_live() {
  command -v tmux >/dev/null 2>&1 || return 1
  local panes
  panes="$(tmux list-panes -s -t "=$1" -F '#{pane_pid}' 2>/dev/null)" || return 1
  [ -n "$panes" ] || return 1
  ps -A -o pid= -o ppid= -o args= 2>/dev/null | awk -v panes="$panes" '
    BEGIN { n = split(panes, p, "\n"); for (i = 1; i <= n; i++) if (p[i] != "") root[p[i]] = 1 }
    { pid = $1; par[pid] = $2; $1 = ""; $2 = ""; args[pid] = $0 }
    END {
      for (pid in args) {
        if (args[pid] !~ /(^|[ \/])(runner|run_loop)\.sh/) continue  # names: old
        if (pid in root) { if (args[pid] !~ /read -r _/) found = 1; continue }
        q = par[pid]
        for (d = 0; d < 64 && q != "" && q > 1; d++) { if (q in root) { found = 1; break }; q = par[q] }
      }
      exit found ? 0 : 1
    }'
}
# tmux_close_idle <session>: closes the session when it exists and no runner runs in it (a finished runner's
# leftover window), so the next start gets a fresh session. A live runner's session is never touched.
tmux_close_idle() {
  command -v tmux >/dev/null 2>&1 || return 0
  tmux has-session -t "=$1" 2>/dev/null || return 0
  tmux_runner_live "$1" && return 1
  tmux kill-session -t "=$1" 2>/dev/null || true
  return 0
}

# Kit upgrade at a boundary (kit 3.7, CONTROLS § 4): loopster/.state/upgrade-pending (from, to, t) exists from the
# runner's hand-over until loopster/upgrade_helper.sh restarts it. upgrade_pending_fresh: true while it is younger
# than 15 min (the watchdog and start.sh from the watchdog start nothing then, so the old runner cannot take
# the lock before the install); an older one (the helper died) is removed and ignored.
UPGRADE_PENDING="$STATE_DIR/upgrade-pending"
upgrade_pending_fresh() {
  [ -f "$UPGRADE_PENDING" ] || return 1
  local t now; t="$(sed -n 's/^t=//p' "$UPGRADE_PENDING" 2>/dev/null | tail -n 1)"; now="$(date +%s)"
  case "$t" in ''|*[!0-9]*) t=0 ;; esac
  [ $((now - t)) -lt 900 ] && return 0
  rm -f "$UPGRADE_PENDING"; return 1
}

# This boot's id (empty where unknown). LOOPSTER_BOOT_ID overrides it (tests).
boot_id() {
  [ -n "${LOOPSTER_BOOT_ID:-}" ] && { echo "$LOOPSTER_BOOT_ID"; return; }
  cat /proc/sys/kernel/random/boot_id 2>/dev/null || sysctl -n kern.boottime 2>/dev/null || true
}

# ---- runner marker (kit 4.11) -----------------------------------------------------------------------------------------
# loopster/.state/runner-alive: written by the runner after it takes the lock, removed by every asked-for exit. One
# left behind while no runner holds the lock means the runner stopped unexpectedly (engine/health.py runner_state).
ALIVE_FILE="$STATE_DIR/runner-alive"
file_mtime() { stat -c %Y "$1" 2>/dev/null || stat -f %m "$1" 2>/dev/null || echo 0; }
# alive_seen <marker> [<log mtime>]: "last seen", the newer mtime of the marker and loopster.log (the runner passes
# the log's mtime from before it wrote to it), in the display zone.
alive_seen() {
  local a b tz="${LOOPSTER_TZ:-}"
  a="$(file_mtime "$1")"; b="${2:-$(file_mtime "$LOG_FILE")}"
  case "$a" in ''|*[!0-9]*) a=0 ;; esac; case "$b" in ''|*[!0-9]*) b=0 ;; esac
  [ "$b" -gt "$a" ] && a="$b"
  case "$tz" in ''|local|*[!A-Za-z_/+-]*|[+-]*) tz="" ;; esac   # an offset: the system zone (Python shows it exactly)
  if [ -n "$tz" ]; then
    TZ="$tz" date -d "@$a" '+%Y-%m-%d %H:%M %Z' 2>/dev/null || TZ="$tz" date -r "$a" '+%Y-%m-%d %H:%M %Z' 2>/dev/null || echo "$a"
  else
    date -d "@$a" '+%Y-%m-%d %H:%M %Z' 2>/dev/null || date -r "$a" '+%Y-%m-%d %H:%M %Z' 2>/dev/null || echo "$a"
  fi
}
# alive_cause <marker>: the cause phrase (HEALTH.md § 6): another boot, the exit the trap wrote, else killed.
alive_cause() {
  local b cur w x
  b="$(sed -n 's/^boot=//p' "$1" 2>/dev/null | tail -n 1)"; cur="$(boot_id)"
  w="$(sed -n 's/^why=//p' "$1" 2>/dev/null | tail -n 1)"; x="$(sed -n 's/^exit=//p' "$1" 2>/dev/null | tail -n 1)"
  if [ -n "$b" ] && [ -n "$cur" ] && [ "$b" != "$cur" ]; then w=reboot; fi
  case "${w:-gone}" in
    reboot) echo "the computer restarted" ;;
    signal) echo "it was ended from outside (its window was closed or the computer was shutting down)" ;;
    limit) echo "it gave up waiting for the usage limit to reset" ;;
    error) echo "it stopped with an error (exit code ${x:-unknown})" ;;
    *) echo "it was killed or crashed" ;;
  esac
}

# ---- environment faults (kit 3.0) ----------------------------------------------------------
# env_backoff_secs <wait number n ≥ 1> <cap secs>: 60·2^(n−1) s (1, 2, 4, 8, 16 … min), at most the cap.
env_backoff_secs() {
  local n="$1" cap="$2" s=60
  while [ "$n" -gt 1 ] && [ "$s" -lt "$cap" ]; do s=$((s * 2)); n=$((n - 1)); done
  [ "$s" -gt "$cap" ] && s="$cap"
  echo "$s"
}
# free_mb <dir>: free space (MiB) on the filesystem holding <dir>; prints nothing when unknown.
free_mb() { df -Pk "$1" 2>/dev/null | awk 'NR==2 && $4 ~ /^[0-9]+$/ {print int($4 / 1024)}'; }
# env_fault_text <worker text>: the error line when the session's last 5 lines show an API or network
# fault (only the tail, so "took 500ms" earlier in normal output never matches).
ENV_FAULT_RE='API Error|ECONNREFUSED|ENOTFOUND|ETIMEDOUT|ECONNRESET|EAI_AGAIN|fetch failed|socket hang up|[Oo]verloaded|(HTTP|status|API Error:?) ?5[0-9][0-9]'
env_fault_text() { tail -n 5 "$1" | grep -E -m1 "$ENV_FAULT_RE" | tr -s '[:space:]' ' ' | cut -c1-160; }
# env_probe_of <step>: the `- Probe: `<cmd>`` line of the step's last PROGRESS entry when that entry is
# an ENV_FAULT one (empty otherwise).
env_probe_of() {
  awk -v h="### $1 — " '
    index($0, h) == 1 { on = (index($0, " — ENV_FAULT — ") > 0); p = ""; next }
    /^### / { on = 0; next }
    on && /^- Probe: `.*`[[:space:]]*$/ { sub(/^- Probe: `/, ""); sub(/`[[:space:]]*$/, ""); p = $0 }
    END { print p }' "$PROGRESS_FILE" 2>/dev/null
}

# ---- resume of an interrupted attempt (kit 3.0) ----------------------------------------------
# dirty_list: the working tree's changes, one "XY path" per line (git status porcelain v1, paths
# relative to the repo root, every untracked file listed; a rename lists its new path). Paths that
# hold a newline are not supported and skipped.
dirty_list() {
  local e skip=0
  while IFS= read -r -d '' e; do
    if [ "$skip" = 1 ]; then skip=0; continue; fi
    case "${e:0:2}" in R?|C?|?R|?C) skip=1 ;; esac
    case "$e" in *$'\n'*) continue ;; esac
    printf '%s\n' "$e"
  done < <(git -C "$REPO_ROOT" status --porcelain=v1 -z --untracked-files=all 2>/dev/null)
}
# Loop-owned paths: the loop's own files (TASKS, PROGRESS, archive, owner queue). Workers and the
# runner edit and commit them, so they are never in a step's baseline, never attempt files and never
# foreign files. step_dirty_list: dirty_list without them; loop_dirty_list: only them.
loop_owned() {
  case "$1" in loopster/TASKS.md|loopster/PROGRESS.md|loopster/archive/*|"$LOOPSTER_OWNER_QUEUE") return 0 ;; esac
  return 1
}
step_dirty_list() { local l; dirty_list | while IFS= read -r l; do loop_owned "${l:3}" || printf '%s\n' "$l"; done; }
loop_dirty_list() { local l; dirty_list | while IFS= read -r l; do loop_owned "${l:3}" && printf '%s\n' "$l"; done; return 0; }
# dirty_snapshot: step_dirty_list with the content hash of each path first: "<hash|-> XY path".
dirty_snapshot() {
  local l h
  step_dirty_list | while IFS= read -r l; do
    h="$(cd "$REPO_ROOT" && git hash-object -- "${l:3}" 2>/dev/null)" || h=""
    printf '%s %s\n' "${h:--}" "$l"
  done
}
# The step's dirty baseline: what was dirty before the step's first attempt (not the loop's). It is
# kept across every attempt of the step (retries, handoffs, resumes) and dropped when the step is
# ticked, so an earlier attempt's leftovers are never mistaken for the owner's changes.
BASELINE_FILE="$STATE_DIR/baseline.dirty"
RESUME_NOTE="$STATE_DIR/resume-note"
baseline_ensure() { # <program> <step>
  [ "$(head -n 1 "$BASELINE_FILE" 2>/dev/null)" = "# program=$1 step=$2" ] && return 0
  { echo "# program=$1 step=$2"; echo "# started=$(date +%s)"; dirty_snapshot; } >"$BASELINE_FILE.tmp" \
    && mv -f "$BASELINE_FILE.tmp" "$BASELINE_FILE"
}
# baseline_lines: the baseline's "XY path" lines; attempt_files: dirty now and not in the baseline
# (the loop's own half-work); foreign_changed: baseline paths whose content changed since.
# A baseline written by an older kit may hold loop-owned paths: they are skipped here too.
baseline_lines() {
  local l
  grep -v '^#' "$BASELINE_FILE" 2>/dev/null | sed 's/^[^ ]* //' | while IFS= read -r l; do loop_owned "${l:3}" || printf '%s\n' "$l"; done
}
attempt_files() {
  step_dirty_list | awk 'NR==FNR { if ($0 !~ /^#/) { sub(/^[^ ]* .. /, ""); seen[$0]=1 }; next } !(substr($0,4) in seen)' \
    "${BASELINE_FILE}" - 2>/dev/null
}
foreign_changed() {
  local l h p
  grep -v '^#' "$BASELINE_FILE" 2>/dev/null | while IFS= read -r l; do
    p="${l#* }"; p="${p:3}"
    loop_owned "$p" && continue
    h="$(cd "$REPO_ROOT" && git hash-object -- "$p" 2>/dev/null)" || h=""
    [ "${h:--}" = "${l%% *}" ] || printf '%s\n' "$p"
  done
  return 0   # a baseline without entries: grep -v fails, which under pipefail kept write_resume_note's mv from running
}

# ---- kill the worker tree (kit 3.7, CONTROLS § 3) ---------------------------------------------------
# proc_tree <pid>: <pid> and its descendants in its session, one per line. Jobs a worker started with
# loopster/detach.sh run in their own session (setsid) and are left alive, as with the safety cap.
proc_tree() {
  ps -A -o pid=,ppid=,sess= 2>/dev/null | awk -v root="$1" '
    { ses[$1] = $3; kids[$2] = kids[$2] " " $1 }
    END { n = 1; q[1] = root; s = ses[root]
          for (i = 1; i <= n; i++) { m = split(kids[q[i]], k, " ")
            for (j = 1; j <= m; j++) if (s == "" || ses[k[j]] == s) q[++n] = k[j] }
          for (i = 1; i <= n; i++) print q[i] }'
}
proc_alive() { kill -0 "$1" 2>/dev/null && case "$(ps -o stat= -p "$1" 2>/dev/null)" in *Z*) return 1 ;; esac; }
# kill_tree <pid>: used by the owner kill, the relative cap and the token cap. Snapshot the descendants
# first (a dead parent's children are re-parented), TERM the worker (a `timeout` process forwards it to
# its own process group, as at the safety cap) and every descendant; after at most KILL_TREE_GRACE (30 s)
# KILL the group (only when <pid> leads one: never the runner's) and every survivor.
kill_tree() {
  local pid="$1" tree p n=0 alive lead=0
  tree="$(proc_tree "$pid")"
  [ "$(ps -o pgid= -p "$pid" 2>/dev/null | tr -d ' ')" = "$pid" ] && lead=1
  kill -TERM "$pid" 2>/dev/null
  for p in $tree; do kill -TERM "$p" 2>/dev/null; done
  while [ "$n" -lt $(( ${KILL_TREE_GRACE:-30} * 5 )) ]; do
    alive=""; for p in $tree; do proc_alive "$p" && alive="$alive $p"; done
    [ -z "$alive" ] && return 0
    sleep 0.2; n=$((n + 1))
  done
  [ "$lead" = 1 ] && kill -KILL -- "-$pid" 2>/dev/null
  for p in $tree; do kill -KILL "$p" 2>/dev/null; done
  return 0
}

# ---- stuck steps (kit 3.0) -------------------------------------------------------------------
# A stuck step <id> gets a diagnose step <id>dx on the top rung, directly before it. After <id>dx is
# ticked, <id> is "diagnosed": it gets one more attempt on the top rung.
diagnosed() { grep -q "^- \[x\] \*\*${1}dx\*\*" "$TASKS_FILE" 2>/dev/null; }
# insert_diagnose_step <id> <top rung>: writes the <id>dx line before <id>'s unchecked line in
# TASKS.md. Returns 1 (file unchanged) when <id>dx already exists or <id> has no unchecked line.
insert_diagnose_step() {
  local id="$1" line
  grep -q "^- \[.\] \*\*${id}dx\*\*" "$TASKS_FILE" && return 1
  grep -q "^- \[ \] \*\*${id}\*\*" "$TASKS_FILE" || return 1
  line="- [ ] **${id}dx** {rung:$2 est:30m tok:4M} Diagnose and fix why $id keeps failing: read every PROGRESS entry and loopster.log excerpt for $id; find the root cause; fix it (code, environment, wrong assumption in the plan) or record why it cannot be fixed; add a \"Note from ${id}dx\" under $id; add an indented \"  - Dependents: <ids>|none\" line under $id naming the later steps that cannot succeed without it. Verify: the root cause is named in PROGRESS and the Dependents line exists."
  DX_LINE="$line" awk -v id="$id" '!d && index($0, "- [ ] **" id "**") == 1 { print ENVIRON["DX_LINE"]; d = 1 } { print }' \
    "$TASKS_FILE" >"$TASKS_FILE.tmp" && mv -f "$TASKS_FILE.tmp" "$TASKS_FILE"
}

# ---- deferred steps (kit 3.0) -----------------------------------------------------------------
# A step stuck after its diagnosis is deferred: `- [~]` with "  - Deferred <date>: <reason>" after the
# notes under it. Deferred steps are not unchecked; the owner un-defers by changing `[~]` back to `[ ]`.
# step_dependents <id>: the ids on <id>'s indented "  - Dependents: <ids>|none" line (none: nothing).
step_dependents() {
  awk -v id="$1" '
    index($0, "- [") == 1 { on = (index($0, "] **" id "**") == 5); next }
    on && /^[ \t]+[^ \t]/ { if ($0 ~ /^  - Dependents:/) { sub(/^  - Dependents:/, ""); print }; next }
    { on = 0 }' "$TASKS_FILE" 2>/dev/null | grep -oE 'S[0-9]+[a-z0-9]*' | awk '!s[$0]++' | tr '\n' ' ' | sed 's/ $//'
}
# defer_steps <date> <reason> <ids…>: marks the still-unchecked ones `- [~]` (ticked or already deferred
# lines are never touched) and adds the Deferred line after each one's indented block.
defer_steps() {
  local d="$1" r="$2"; shift 2
  DEFER_IDS=" $* " DEFER_NOTE="  - Deferred $d: $r" awk '
    function flush() { if (pending) { print ENVIRON["DEFER_NOTE"]; pending = 0 } }
    pending && !/^[ \t]+[^ \t]/ { flush() }
    /^- \[ \] \*\*S[0-9a-z]*\*\*/ {
      id = $0; sub(/^- \[ \] \*\*/, "", id); sub(/\*\*.*/, "", id)
      if (index(ENVIRON["DEFER_IDS"], " " id " ")) { sub(/^- \[ \]/, "- [~]"); print; pending = 1; next }
    }
    { print }
    END { flush() }' "$TASKS_FILE" >"$TASKS_FILE.tmp" && mv -f "$TASKS_FILE.tmp" "$TASKS_FILE"
}
# step_text <id>: the step's text without its id and tags, first 80 characters.
step_text() {
  sed -n "s/^- \[.\] \*\*$1\*\* *//p" "$TASKS_FILE" 2>/dev/null | head -n 1 | sed -E 's/\{[^}]*\}//g; s/[[:space:]]+/ /g; s/^ //' | cut -c1-80 | sed 's/ $//'
}
# owner_queue_add <line>: appends to the owner-queue file, created with its two-line header first.
owner_queue_add() {
  local f="$REPO_ROOT/$LOOPSTER_OWNER_QUEUE"
  mkdir -p "$(dirname "$f")" || return 1
  [ -f "$f" ] || printf '%s\n%s\n' '# Owner queue' 'Items Loopster could not settle. Loopster only appends; delete or edit lines once handled.' >"$f"
  printf '%s\n' "$1" >>"$f"
}
deferred_ids() { grep -o '^- \[~\] \*\*S[0-9a-z]*\*\*' "$1" 2>/dev/null | grep -o 'S[0-9a-z]*' | tr '\n' ' ' | sed 's/ $//'; }

# ---- status facts (kit 3.0) --------------------------------------------------------------------
# current_wait: what an active runner is waiting for, from the last runner event in loopster.log:
# "usage limit until <t>" or "environment fault (<kind>) until <t>"; empty when it is not waiting.
current_wait() {
  loop_runner_active || return 0
  # kit 3.7: an owner hold, a run window and the later guards write .state/wait (kind, until, reason);
  # usage-limit and environment waits keep their log wording below.
  local wf="$STATE_DIR/wait" wk wu wr
  if [ -f "$wf" ]; then
    wk="$(sed -n 's/^kind=//p' "$wf" | tail -n 1)"; wu="$(sed -n 's/^until=//p' "$wf" | tail -n 1)"
    wr="$(sed -n 's/^reason=//p' "$wf" | tail -n 1)"
    case "$wk" in
      ''|usage|env) ;;
      *) case "$wu" in
           ''|0|*[!0-9]*) if [ "$wk" = hold ]; then echo "${wr:-$wk} until released"; else echo "${wr:-$wk} (no end time)"; fi ;;
           *) echo "${wr:-$wk} until $(date -u -d "@$wu" '+%Y-%m-%d %H:%M UTC' 2>/dev/null || date -u -r "$wu" '+%Y-%m-%d %H:%M UTC' 2>/dev/null || echo "$wu")" ;;
         esac
         return 0 ;;
    esac
  fi
  tail -n 200 "$LOG_FILE" 2>/dev/null | log_strip_suffixes | awk '
    !/^\[[^]]*\] / { next }
    { msg = $0; sub(/^\[[^]]*\] /, "", msg) }
    msg ~ /^(--- iteration|step done:|=== (Loopster|loop) (start|end))/ { w = ""; next }  # names: old (4.x log words read until 5.0)
    msg ~ /^(account usage limit reached;|environment fault \().*waiting [0-9]+ min \(until [^)]*\)/ {
      u = msg; sub(/.*waiting [0-9]+ min \(until /, "", u); sub(/\).*/, "", u)
      if (msg ~ /^account/) w = "usage limit until " u
      else { k = msg; sub(/^environment fault \(/, "", k); sub(/:.*/, "", k); w = "environment fault (" k ") until " u }
    }
    END { if (w != "") print w }'
}
# status_facts: the "key: value" lines start.sh --status prints and loopster/status.py parses: stop flag,
# autostart, deferred steps of the active program, owner-queue lines; waiting and interrupted only
# when they apply.
status_facts() {
  local a k ids q w id
  if [ -e "$STOP_FILE" ]; then echo "stop flag: set"; else echo "stop flag: not set"; fi
  a="$("$LOOPSTER_DIR/autostart.sh" status 2>/dev/null | sed -n '1s/^autostart: //p')"
  echo "autostart: ${a:-unknown}"
  ids="$(deferred_ids "$TASKS_FILE")"
  k="$(printf '%s' "$ids" | wc -w | tr -d ' ')"
  echo "deferred: $k${ids:+ ($ids)}"
  w="$(current_wait)"
  [ -n "$w" ] && echo "waiting: $w"
  # models.conf may move the owner queue (read in a subshell: nothing else of it leaks out)
  q="$( [ -f "$LOOPSTER_DIR/models.conf" ] && eval "$(loopster_conf_text "$LOOPSTER_DIR/models.conf")" >/dev/null 2>&1; echo "$LOOPSTER_OWNER_QUEUE" )"
  k="$(grep -c '^- ' "$REPO_ROOT/$q" 2>/dev/null)"
  echo "owner queue: ${k:-0} line(s)"
  # a leftover .state/current with no runner: the next start resumes that step
  if [ -f "$STATE_DIR/current" ] && [ -f "$TASKS_FILE" ] && ! loop_runner_active \
    && [ "$(sed -n 's/^program=//p' "$STATE_DIR/current")" = "$(program_slug "$TASKS_FILE")" ]; then
    id="$(sed -n 's/^step=//p' "$STATE_DIR/current")"
    echo "interrupted: $id (resumes on the next start)"
  fi
  return 0
}

# Short stable hash of a path (same result with sha1sum or shasum; cksum as a last resort).
path_hash() {
  if command -v sha1sum >/dev/null 2>&1; then printf '%s' "$1" | sha1sum | cut -c1-6
  elif command -v shasum >/dev/null 2>&1; then printf '%s' "$1" | shasum | cut -c1-6
  else printf '%s' "$1" | cksum | cut -d' ' -f1; fi
}
# platform_id <repo root>: <basename>-<path_hash>, the id server.py and the machine policy (CONTROLS § 5) use.
platform_id() { printf '%s-%s' "$(basename "$1")" "$(path_hash "$1")"; }

# Runner-commit marker (kit 3.0): before each of its own edits that it then commits (archive, install,
# diagnose, defer) the runner writes loopster/.state/runner-commit (`msg=<commit message>`, one
# `path=<repo-relative path>` line per path) and deletes it once the commit succeeded. A marker left at
# start means the runner died between its edit and its commit; runner.sh then commits exactly those
# paths. Loop files are never committed without a marker. A marker still there from a commit that
# failed earlier in this run keeps its paths (the new commit's message wins).
RUNNER_COMMIT_FILE="$STATE_DIR/runner-commit"
runner_commit_begin() { # <msg> <path>...
  local msg="$1" old=""; shift
  mkdir -p "$STATE_DIR"
  [ -f "$RUNNER_COMMIT_FILE" ] && old="$(sed -n 's/^path=//p' "$RUNNER_COMMIT_FILE")"
  { printf 'msg=%s\n' "$msg"
    { [ -n "$old" ] && printf '%s\n' "$old"; printf '%s\n' "$@"; } | awk 'NF && !seen[$0]++ { print "path=" $0 }'
  } >"$RUNNER_COMMIT_FILE.tmp" && mv -f "$RUNNER_COMMIT_FILE.tmp" "$RUNNER_COMMIT_FILE"
}
runner_commit_end() { rm -f "$RUNNER_COMMIT_FILE"; }

# Commit only the given paths (never anything else that happens to be staged or dirty).
loop_commit() {
  local msg="$1"; shift
  git -C "$REPO_ROOT" add -- "$@" || return 1
  git -C "$REPO_ROOT" commit -q -m "$msg" -- "$@" || return 1
}

# Move the finished active program into loopster/archive/<date>-<slug>/ and commit.
archive_active_program() {
  [ -f "$TASKS_FILE" ] || return 0
  local slug dest rel_dest
  local deferred msg
  slug="$(program_slug "$TASKS_FILE")"
  msg="chore(loopster): archive finished program $slug"
  # Kit 3.0: a program whose remaining steps are all deferred is archived too; its record says so.
  deferred="$(deferred_ids "$TASKS_FILE")"
  [ -n "$deferred" ] && msg="chore(loopster): archive program $slug (deferred: $deferred)"
  dest="$ARCHIVE_DIR/$(date -u +%Y%m%d-%H%M)-$slug"
  rel_dest="${dest#"$REPO_ROOT"/}"
  # Kit 4.2 (FEATURES § 15.3): the program's brief moves with it (no brief: nothing changes).
  local -a bpath=(); [ -f "$LOOPSTER_DIR/briefs/$slug.md" ] && bpath=("loopster/briefs/$slug.md")
  runner_commit_begin "$msg" "loopster/TASKS.md" "loopster/PROGRESS.md" "$rel_dest" ${bpath[@]+"${bpath[@]}"}
  if [ -n "$deferred" ]; then
    [ -f "$PROGRESS_FILE" ] && printf '\n### %s — ARCHIVED WITH DEFERRED STEPS — %s\n- Deferred: %s (marked `- [~]` in TASKS.md, each with its reason)\n- Owner queue: %s (one line per deferred step)\n- Done: %s\n' \
      "$slug" "$(date -u '+%Y-%m-%d %H:%M UTC')" "$deferred" "$LOOPSTER_OWNER_QUEUE" "$(progress_of "$TASKS_FILE")" >>"$PROGRESS_FILE"
  fi
  mkdir -p "$dest"
  git -C "$REPO_ROOT" mv -f "loopster/TASKS.md" "$rel_dest/TASKS.md"
  if [ -f "$PROGRESS_FILE" ]; then
    git -C "$REPO_ROOT" mv -f "loopster/PROGRESS.md" "$rel_dest/PROGRESS.md"
  fi
  if [ "${#bpath[@]}" -gt 0 ]; then
    git -C "$REPO_ROOT" mv -f "loopster/briefs/$slug.md" "$rel_dest/brief.md" 2>/dev/null \
      || { mv -f "$LOOPSTER_DIR/briefs/$slug.md" "$dest/brief.md" && git -C "$REPO_ROOT" add -- "$rel_dest/brief.md" 2>/dev/null; }
    rm -rf "$STATE_DIR/brief-snap/$slug" "$STATE_DIR/brief-stale"
  fi
  # Kit 2.0: the program's attempt records travel with it (committed history for calibration and reports).
  if command -v python3 >/dev/null 2>&1 && [ -f "$LOOPSTER_DIR/metrics.py" ] && [ -f "$METRICS_FILE" ]; then
    if [ "$(python3 "$LOOPSTER_DIR/metrics.py" archive "$LOOPSTER_DIR" "$slug" "$dest" 2>/dev/null)" = "1" ]; then
      git -C "$REPO_ROOT" add -- "$rel_dest/metrics.jsonl" 2>/dev/null || true
    fi
  fi
  # Kit 4.5 (OWNER-UX § 6f): a small summary per kept attempt stream travels with it; the raw streams stay local.
  if command -v python3 >/dev/null 2>&1 && [ -f "$LOOPSTER_DIR/engine/activity.py" ] && [ -d "$STATE_DIR/activity/$slug" ]; then
    if [ "$(python3 -B "$LOOPSTER_DIR/engine/activity.py" archive --loop "$LOOPSTER_DIR" --program "$slug" --dest "$dest" 2>/dev/null)" = "1" ]; then
      git -C "$REPO_ROOT" add -- "$rel_dest/activity.json" 2>/dev/null || true
    fi
  fi
  if git -C "$REPO_ROOT" commit -q -m "$msg" -- \
    "loopster/TASKS.md" "loopster/PROGRESS.md" "$rel_dest" ${bpath[@]+"${bpath[@]}"} 2>/dev/null \
    || git -C "$REPO_ROOT" commit -q -m "$msg" -- "loopster/TASKS.md" "$rel_dest" ${bpath[@]+"${bpath[@]}"}; then
    runner_commit_end
  else
    loop_log "could not commit the archive of $slug; the next start completes it (loopster/.state/runner-commit)"
  fi
  loop_log "archived program $slug -> $rel_dest${deferred:+ (deferred: $deferred)}"
}

# Install a tasks file as the active program (fresh PROGRESS.md) and commit. Kit 4.2 (FEATURES § 15.3): with
# <brief file> (new_program --brief, or the queued copy at promotion) the brief becomes loopster/briefs/<slug>.md in
# the same start commit and its source snapshots are written; without it nothing changes.
install_program() {
  local src="$1" brief="${2:-}" slug; local -a bpath=() opath=()
  slug="$(program_slug "$src")"
  [ -n "$brief" ] && [ -f "$brief" ] && bpath=("loopster/briefs/$slug.md")
  [ -n "${ADOPT_OQ:-}" ] && opath=("$LOOPSTER_OWNER_QUEUE"); ADOPT_OQ=""   # kit 4.10: adoption's owner-queue line (§ 22.2)
  runner_commit_begin "chore(loopster): start program $slug" "loopster/TASKS.md" "loopster/PROGRESS.md" ${bpath[@]+"${bpath[@]}"} ${opath[@]+"${opath[@]}"}
  cp "$src" "$TASKS_FILE"
  if [ "${#bpath[@]}" -gt 0 ]; then
    mkdir -p "$LOOPSTER_DIR/briefs"
    [ "$brief" -ef "$LOOPSTER_DIR/briefs/$slug.md" ] || cp "$brief" "$LOOPSTER_DIR/briefs/$slug.md"
  fi
  # A freshly bootstrapped repo: the first program starts by teaching loopster/RULES.md the project.
  if grep -q 'PROJECT-SPECIFICS-PENDING' "$LOOPSTER_DIR/RULES.md" 2>/dev/null && ! grep -qE '^- \[[ x~]\] \*\*S000\*\*' "$TASKS_FILE"; then
    awk -v step="$S000_STEP" '!done && /^- \[ \] \*\*S/ { print step; done=1 } { print }' "$TASKS_FILE" >"$TASKS_FILE.tmp" \
      && mv "$TASKS_FILE.tmp" "$TASKS_FILE"
  fi
  cp "$PROGRESS_TEMPLATE" "$PROGRESS_FILE"
  if loop_commit "chore(loopster): start program $slug" "loopster/TASKS.md" "loopster/PROGRESS.md" ${bpath[@]+"${bpath[@]}"} ${opath[@]+"${opath[@]}"}; then runner_commit_end
  else loop_log "could not commit the start of program $slug; the next start completes it (loopster/.state/runner-commit)"; fi
  [ "${#bpath[@]}" -gt 0 ] && brief_snapshot "$LOOPSTER_DIR/briefs/$slug.md"
  loop_log "started program $slug ($(unchecked_in "$TASKS_FILE") steps)"
}

# ---- program briefs (kit 4.2, FEATURES § 15) ----------------------------------------------------------------
# brief_of <tasks file>: the brief path its header's `Brief:` line names (relative to the repository), else nothing.
brief_of() {
  [ -f "$1" ] || return 0
  awk '/^## /{exit} {print}' "$1" | sed -nE 's/^Brief: `([^`]+)`.*/\1/p' | head -n 1
}
# brief_line_set <tasks file> <brief path>: the header's `Brief:` line, directly after `Spec / plan:`, else after the
# `# ` title line, else first; an existing `Brief:` line of the header is replaced.
brief_line_set() {
  local line="Brief: \`$2\` (compiled view; loopster/RULES.md, CLAUDE.md and the spec stay the source of truth)"
  awk -v L="$line" '
    hdr == 0 && /^## / { hdr = 1 }
    hdr == 0 && /^Brief: `/ { next }
    { a[++n] = $0 }
    hdr == 0 && !spec && /^Spec \/ plan:/ { spec = n }
    hdr == 0 && !title && /^# / { title = n }
    END { at = spec ? spec : title; if (!at) print L
          for (i = 1; i <= n; i++) { print a[i]; if (i == at) print L } }' "$1" >"$1.brief.tmp" && mv -f "$1.brief.tmp" "$1"
}
# brief_snapshot <brief file>: the snapshots of its sources (loopster/.state/brief-snap/<slug>/, for the changed-lines
# report); a failure only costs the old text of the report.
brief_snapshot() {
  command -v python3 >/dev/null 2>&1 && [ -f "$LOOPSTER_DIR/engine/brief.py" ] || return 0
  python3 -B "$LOOPSTER_DIR/engine/brief.py" snapshot "$1" --repo "$REPO_ROOT" >/dev/null 2>&1 6>&- 9>&- || true
}

next_queued() { ls "$QUEUE_DIR"/*.md 2>/dev/null | sort | head -n 1; }

# Ensure there is an active program with unchecked steps: archive a finished one and promote the
# next queued program. Returns 1 when nothing is left to do, 2 when the owner asked to stop after the
# program just archived (kit 3.7: .state/owner_stop_after_program holds program=<that slug> or current;
# the file is removed and STOPPED_AFTER names the slug; nothing queued is installed). With stay=1 in that
# file the stop flag is set too, so a watchdog (autostart) does not restart the runner; STOPPED_STAY=1).
STOPPED_AFTER=""; STOPPED_STAY=""
advance_program() {
  if [ -f "$TASKS_FILE" ] && [ "$(unchecked_in "$TASKS_FILE")" -gt 0 ]; then return 0; fi
  local next done_slug="" want f="$STATE_DIR/owner_stop_after_program"
  if [ -f "$TASKS_FILE" ]; then
    done_slug="$(program_slug "$TASKS_FILE")"
    archive_active_program
    if [ -f "$f" ]; then
      want="$(sed -n 's/^program=//p' "$f" | tail -n 1)"
      if [ "$want" = current ] || { [ -n "$want" ] && [ "$want" = "$done_slug" ]; }; then
        if grep -q '^stay=1$' "$f"; then touch "$STOP_FILE"; STOPPED_STAY=1; fi
        rm -f "$f"; STOPPED_AFTER="$done_slug"; return 2
      fi
    fi
  fi
  next="$(next_queued)"
  [ -n "$next" ] || return 1
  # kit 4.2: a queued brief (loopster/queue/briefs/<slug>.md) moves to loopster/briefs/ with the start (§ 15.3)
  local qb; qb="$QUEUE_DIR/briefs/$(program_slug "$next").md"; [ -f "$qb" ] || qb=""
  # kit 4.10 (FEATURES § 22.1): adoption, before install_program copies the queued file
  adopt_program "$next"; [ $? -eq 3 ] && return 0
  install_program "$next" "$qb" && rm -f "$next" ${qb:+"$qb"} || return 1
}

# ---- adoption (kit 4.10, FEATURES § 22) ---------------------------------------------------------------------
# adopt_program <queued file>: the knowledge rule and the brief rule for the program about to start (adopt.py plan).
# Returns 3 when the bootstrap knowledge-files was installed instead (the queued file and its queued brief stay
# queued); otherwise 0, with S000b written into the queued file when the brief rule applied. LOOPSTER_ADOPT=off: no
# Python call and nothing logged (4.9 bytes). A missing or failing adopt.py never stops a start (§ 22.5).
ADOPT_OQ=""
adopt_program() {
  [ "${LOOPSTER_ADOPT:-on}" = off ] && return 0
  local next="$1" slug eng="$LOOPSTER_DIR/engine/adopt.py" js rc f kn kr km bn br n mn q
  slug="$(program_slug "$next")"
  command -v python3 >/dev/null 2>&1 || { loop_log "adopt: skipped for $slug (no python3)"; return 0; }
  [ -f "$eng" ] || { loop_log "adopt: skipped for $slug (adopt.py missing)"; return 0; }
  js="$(python3 -B "$eng" plan --repo "$REPO_ROOT" --program-file "$next" --json 2>/dev/null 6>&- 9>&-)"; rc=$?
  [ "$rc" -eq 0 ] || { loop_log "adopt: skipped for $slug (adopt.py exit $rc)"; return 0; }
  IFS='|' read -r kn kr km bn br n mn <<<"$(printf '%s' "$js" | python3 -c 'import json, sys
d = json.load(sys.stdin); k = d["knowledge"]; b = d["brief"]
print("|".join([str(k["needed"]).lower(), k["reason"], ", ".join(k["missing"]), str(b["needed"]).lower(), b["reason"],
                str(d.get("open_steps") or 0), str(b.get("min", ""))]))' 2>/dev/null)"
  [ -n "$kn" ] || { loop_log "adopt: skipped for $slug (adopt.py exit 4)"; return 0; }
  if [ "$kn" = true ]; then
    f="$STATE_DIR/adopt-knowledge.md"; mkdir -p "$STATE_DIR"
    if python3 -B "$eng" knowledge-program --repo "$REPO_ROOT" --out "$f" >/dev/null 2>&1 6>&- 9>&-; then
      loop_log "adopt: knowledge files first (missing: $km)"
      install_program "$f" ""; rm -f "$f"; return 3
    fi
    rm -f "$f"; loop_log "adopt: skipped for $slug (knowledge-program failed)"; return 0
  fi
  if [ "$kr" = ran-before ]; then
    loop_log "adopt: knowledge files still missing after knowledge-files (missing: $km); not run again"
    q="knowledge files still missing after the knowledge-files program (missing: $km) ·"
    if ! grep -qF "· $q" "$REPO_ROOT/$LOOPSTER_OWNER_QUEUE" 2>/dev/null; then
      owner_queue_add "- $(date -u +%Y-%m-%d) · $q $slug adopt · owner: build them by hand (python3 -B loopster/engine/adopt.py knowledge-program --out <file>, then loopster/new_program.sh knowledge-files <file>) or set LOOPSTER_ADOPT off · meanwhile: programs start without them" \
        && ADOPT_OQ=1 || loop_log "could not write the owner queue $LOOPSTER_OWNER_QUEUE"
    fi
  fi
  if [ "$bn" = true ]; then
    if python3 -B "$eng" brief-step "$slug" --repo "$REPO_ROOT" --insert "$next" >/dev/null 2>&1 6>&- 9>&-; then
      loop_log "adopt: brief step S000b for $slug ($n open steps)"
    else
      rc=$?; loop_log "adopt: skipped for $slug (adopt.py exit $rc)"
    fi
  elif [ "$br" = below-min ]; then
    loop_log "adopt: no brief step for $slug ($n open steps < $mn)"
  fi
  return 0
}
