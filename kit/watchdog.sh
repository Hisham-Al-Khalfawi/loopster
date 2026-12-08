#!/usr/bin/env bash
# Restart this repository's loop runner when it should be running (kit 3.0). Run by cron
# (loopster/autostart.sh enable: every 5 minutes, and with --boot after a reboot) or by hand.
#
#   loopster/watchdog.sh          start loopster/start.sh when no stop flag is set, no runner is active, no kit
#                             upgrade is in progress (loopster/.state/upgrade-pending younger than 15 min) and
#                             work is queued (an unchecked step, or a queued program); else do nothing
#   loopster/watchdog.sh --boot   the same; before starting, run loopster/on_boot.sh when it exists and is
#                             executable (platform-owned hook, e.g. start the platform's containers;
#                             the kit never ships or overwrites it); output goes to loopster/loopster.log.
#                             The first plain run after a reboot runs the hook too (once per boot id).
#
# Only this repository's runner: every path comes from this script's own location. One watchdog per
# repo at a time (loopster/.state/watchdog.lock; a second one exits at once). Actions are logged to
# loopster/loopster.log as `watchdog: …`; a no-op logs nothing (with --boot: one line saying why). Exit 0
# unless the start failed (then start.sh's exit code).
set -uo pipefail

LOOPSTER_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Cron has a minimal environment: PATH and HOME come from loopster/autostart.sh (before lib.sh: it runs git).
# shellcheck source=/dev/null
[ -f "$LOOPSTER_DIR/.state/env" ] && . "$LOOPSTER_DIR/.state/env"
export PATH HOME
# shellcheck source=loopster/lib.sh
. "$LOOPSTER_DIR/lib.sh"

boot=0
case "${1:-}" in
  --boot) boot=1 ;;
  "") ;;
  *) echo "usage: loopster/watchdog.sh [--boot]" >&2; exit 64 ;;
esac

mkdir -p "$STATE_DIR" || exit 1
WD_LOCK="$STATE_DIR/watchdog.lock"
if have_flock; then
  exec 8>"$WD_LOCK"
  flock -n 8 || exit 0
else
  pid_dir_lock "$WD_LOCK.d" 0 watchdog.sh || exit 0
  trap 'pid_dir_unlock "$WD_LOCK.d"' EXIT
fi
cd "$REPO_ROOT" || exit 1

why=""
if [ -e "$STOP_FILE" ]; then why="stop flag set (loopster/start.sh clears it)"
elif loop_runner_active; then why="runner already active"
elif upgrade_pending_fresh; then why="kit upgrade in progress (loopster/.state/upgrade-pending)"
elif [ "$(unchecked_in "$TASKS_FILE")" -eq 0 ] && [ -z "$(next_queued)" ]; then why="no work (no unchecked step, no queued program)"
fi
if [ -n "$why" ]; then
  [ "$boot" -eq 1 ] && loop_log "watchdog: boot: $why; not starting" >/dev/null
  exit 0
fi

# The hook also runs on the first watchdog run of a boot without --boot: cron may fire the */5 line
# before `@reboot sleep 60 && … --boot`, which would then find the runner active and skip the hook.
# loopster/.state/boot-hook.done holds the boot id of the last hook run (boot_id in lib.sh; LOOPSTER_BOOT_ID
# overrides it: tests).
HOOK_DONE="$STATE_DIR/boot-hook.done"
bid="$(boot_id)"
if [ "$boot" -eq 0 ] && [ -n "$bid" ] && [ -x "$LOOPSTER_DIR/on_boot.sh" ] \
   && [ "$(cat "$HOOK_DONE" 2>/dev/null || true)" != "$bid" ]; then
  boot=1; loop_log "watchdog: first run since boot; running the boot hook first" >/dev/null
fi

# 8>&-: nothing started from here (hook daemons, the runner) may inherit the watchdog lock.
if [ "$boot" -eq 1 ] && [ -f "$LOOPSTER_DIR/on_boot.sh" ] && [ -x "$LOOPSTER_DIR/on_boot.sh" ]; then
  loop_log "watchdog: boot: running loopster/on_boot.sh" >/dev/null
  [ -n "$bid" ] && printf '%s\n' "$bid" >"$HOOK_DONE"
  if command -v timeout >/dev/null 2>&1; then
    timeout 15m "$LOOPSTER_DIR/on_boot.sh" </dev/null >>"$LOG_FILE" 2>&1 8>&-; rc=$?
  else
    "$LOOPSTER_DIR/on_boot.sh" </dev/null >>"$LOG_FILE" 2>&1 8>&-; rc=$?
  fi
  loop_log "watchdog: on_boot.sh exited $rc" >/dev/null
fi

out="$(LOOPSTER_FROM_WATCHDOG=1 "$LOOPSTER_DIR/start.sh" </dev/null 2>&1 8>&-)"; rc=$?
if [ "$rc" -eq 0 ] && printf '%s\n' "$out" | grep -Eq '^(Loopster|loop) started\.'; then  # names: old
  loop_log "watchdog: started runner" >/dev/null
elif [ "$rc" -eq 0 ]; then
  loop_log "watchdog: start.sh started nothing: $(printf '%s\n' "$out" | head -n 1)" >/dev/null
else
  loop_log "watchdog: start failed (rc $rc): $(printf '%s\n' "$out" | tail -n 1)" >/dev/null
  exit "$rc"
fi
exit 0
