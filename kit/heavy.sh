#!/usr/bin/env bash
# Loopster kit file: heavy   (install.sh keeps a project's own heavy.sh, which lacks this line, as heavy.project.sh)
# Run a big job (tests, a build) when this computer has room for it, so big jobs do not push each other out of memory.
#
#   loopster/heavy.sh [-w <seconds>] [--name <kind>] [--mem <size>] shared|solo <command> [args...]
#
# shared   tests, type checks, docs and security checks: as many at once as fit, at low processor priority
# solo     image builds, browser tests, anything that uses one shared thing: one at a time per project
# -w       give up after this many seconds (exit 75, nothing was started); without it: wait as long as it takes
# --name   what Loopster remembers the job's memory under; without it: made from the command
# --mem    the most memory the job needs, such as 3G or 800M; without it: learned from earlier runs
#
# Same output and exit code as the command. Works from a worktree too. A call inside a heavy job runs at once.
# engine/capacity.py does the work (CAPACITY.md § 5); without Python one heavy job runs at a time.
set -u
LOOPSTER_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Git Bash / MSYS on Windows: hand over to the PowerShell version, as detach.sh does.
case "$(uname -s 2>/dev/null)" in
  MINGW*|MSYS*) if [ -f "$LOOPSTER_DIR/heavy.ps1" ] && command -v pwsh >/dev/null 2>&1; then exec pwsh -NoProfile -NonInteractive -File "$LOOPSTER_DIR/heavy.ps1" "$@"; fi ;;
esac
if command -v python3 >/dev/null 2>&1 && [ -f "$LOOPSTER_DIR/engine/capacity.py" ]; then
  exec python3 -B "$LOOPSTER_DIR/engine/capacity.py" run --loop-dir "$LOOPSTER_DIR" "$@"
fi

# ---- without Python: one heavy job at a time per project ----
usage() { echo "usage: loopster/heavy.sh [-w <seconds>] [--name <kind>] [--mem <size>] shared|solo <command> [args...]" >&2; exit 64; }
max=""
while :; do
  case "${1:-}" in
    -w) max="${2:-}"; case "$max" in ''|*[!0-9]*) usage ;; esac; shift 2 ;;
    --name|--mem) [ $# -ge 2 ] || usage; shift 2 ;;
    *) break ;;
  esac
done
kind="${1:-}"
case "$kind" in shared|solo) ;; *) usage ;; esac
[ $# -ge 2 ] || usage
shift
start() { # <command…>: the lock (fd 8) is not passed on, so a process the command leaves behind cannot hold it
  if [ "$kind" = shared ]; then nice -n 10 "$@" 8>&-; else "$@" 8>&-; fi
}
# Inside a heavy job that still runs (its id holds the process number of its gate): waiting would never end.
outer="${LOOPSTER_HEAVY_JOB:-}"; outer="${outer#*-}"; outer="${outer%%-*}"
case "$outer" in ''|*[!0-9]*) ;; *) if kill -0 "$outer" 2>/dev/null; then start "$@"; exit $?; fi ;; esac

# The lock lives in the main checkout, so its worktrees share it.
root="$(cd "$LOOPSTER_DIR" && d="$(git rev-parse --git-common-dir 2>/dev/null)" && cd "$d" && pwd -P)"
case "$root" in
  */.git) root="${root%/.git}" ;;
  *) root="$(git -C "$LOOPSTER_DIR" rev-parse --show-toplevel 2>/dev/null)" || root="$(dirname "$LOOPSTER_DIR")" ;;
esac
state="$root/loopster/.state"
mkdir -p "$state" || exit 70
say() { echo "heavy: Python is missing, so heavy jobs run one at a time" >&2; }
busy() { echo "heavy: no room after $max s: another heavy job of this project is running. Nothing was started." >&2; exit 75; }
if [ -z "${LOOPSTER_NO_FLOCK:-}" ] && command -v flock >/dev/null 2>&1; then
  exec 8>>"$state/heavy.lock" || exit 70
  if ! flock -n 8; then
    say
    if [ -n "$max" ]; then flock -w "$max" 8 || busy; else flock 8; fi
  fi
else
  # shellcheck source=/dev/null
  . "$LOOPSTER_DIR/lib.sh"
  if ! pid_dir_lock "$state/heavy.lock.d" 0 heavy.sh; then
    say
    pid_dir_lock "$state/heavy.lock.d" "${max:-999999999}" heavy.sh || busy
  fi
  trap 'pid_dir_unlock "$state/heavy.lock.d"' EXIT
fi
echo "$$" >"$state/heavy.turn"            # a solo call inside this job that does find Python reads it
export LOOPSTER_HEAVY_JOB="$kind-$$-$(date +%s)000"
start "$@"; rc=$?
rm -f "$state/heavy.turn"
exit "$rc"
