#!/usr/bin/env bash
# Wait for a job started with loopster/detach.sh.
#
#   loopster/waitpid.sh <name> [max seconds, default 600]
#
# Exit 0: the job has finished (read loopster/<name>.log for its result).
# Exit 124: still running after the wait — record WAITING in loopster/PROGRESS.md and hand off.
# Exit 2: no pid file.
set -u
LOOPSTER_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Git Bash / MSYS on Windows: MSYS pids are not Windows pids and MSYS setsid does not leave the worker's
# Job Object, so hand over to the PowerShell version (kit 4.0, WINDOWS.md 3.3).
case "$(uname -s 2>/dev/null)" in
  MINGW*|MSYS*) if [ -f "$LOOPSTER_DIR/waitpid.ps1" ] && command -v pwsh >/dev/null 2>&1; then exec pwsh -NoProfile -NonInteractive -File "$LOOPSTER_DIR/waitpid.ps1" "$@"; fi ;;
esac
[ $# -ge 1 ] || { echo "usage: loopster/waitpid.sh <name> [max seconds]" >&2; exit 64; }
pidf="$LOOPSTER_DIR/$1.pid"; max="${2:-600}"
[ -f "$pidf" ] || { echo "no pid file $pidf" >&2; exit 2; }
pid="$(cat "$pidf")"
end=$((SECONDS + max))
while kill -0 "$pid" 2>/dev/null; do
  if [ "$SECONDS" -ge "$end" ]; then echo "$1 (pid $pid) still running after ${max}s"; exit 124; fi
  sleep 5
done
echo "$1 (pid $pid) finished; see $LOOPSTER_DIR/$1.log"
