#!/usr/bin/env bash
# Run a command fully detached from the current session, so it survives the worker session being
# killed at its time limit (GNU timeout kills the worker's whole process group).
#
#   loopster/detach.sh <name> <command> [args...]
#
# Output goes to loopster/<name>.log, the pid to loopster/<name>.pid. Runs in the current directory.
# Wait for it with: loopster/waitpid.sh <name> [max seconds]
set -u
LOOPSTER_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Git Bash / MSYS on Windows: MSYS pids are not Windows pids and MSYS setsid does not leave the worker's
# Job Object, so hand over to the PowerShell version (kit 4.0, WINDOWS.md 3.3).
case "$(uname -s 2>/dev/null)" in
  MINGW*|MSYS*) if [ -f "$LOOPSTER_DIR/detach.ps1" ] && command -v pwsh >/dev/null 2>&1; then exec pwsh -NoProfile -NonInteractive -File "$LOOPSTER_DIR/detach.ps1" "$@"; fi ;;
esac
[ $# -ge 2 ] || { echo "usage: loopster/detach.sh <name> <command> [args...]" >&2; exit 64; }
name="$1"; shift
log="$LOOPSTER_DIR/$name.log"; pidf="$LOOPSTER_DIR/$name.pid"

# The job writes its OWN pid (after any fork setsid/perl does), so the pid file never names a parent
# that exits at once. `setsid nohup cmd & echo $!` is wrong for exactly that reason.
rm -f "$pidf"
if command -v setsid >/dev/null 2>&1; then
  setsid sh -c 'echo $$ >"$0"; exec "$@"' "$pidf" "$@" >"$log" 2>&1 </dev/null &
elif command -v perl >/dev/null 2>&1; then
  perl -MPOSIX -e 'exit 0 if fork; POSIX::setsid(); open(my $f, ">", shift) or die "pidfile: $!\n"; print $f "$$\n"; close $f; exec @ARGV or die "exec: $!\n"' "$pidf" "$@" >"$log" 2>&1 </dev/null &
else
  nohup sh -c 'echo $$ >"$0"; exec "$@"' "$pidf" "$@" >"$log" 2>&1 </dev/null &
fi
for _ in $(seq 1 50); do [ -s "$pidf" ] && break; sleep 0.1; done
[ -s "$pidf" ] || { echo "detach: $name did not start (see $log)" >&2; exit 1; }
echo "started $name (pid $(cat "$pidf")); log $log"
