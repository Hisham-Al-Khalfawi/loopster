#!/usr/bin/env bash
# Kit upgrade at a boundary (kit 3.7, CONTROLS § 4): finish an upgrade the runner handed over.
#
#   loopster/.state/upgrade_helper.run.sh <repo root> <runner pid>
#
# Started by loopster/runner.sh, detached (setsid, nohup, output appended to loopster/loopster.log), from a COPY of
# loopster/upgrade_helper.sh: install.sh overwrites this script, and bash reads a running script as it goes.
# The runner has written loopster/.state/upgrade-pending (from, to, t, at, program, queue) and exits 9.
#
#   1. Lock wait: every 2 s, at most LOOPSTER_UPGRADE_LOCK_WAIT seconds (600), until the runner pid is gone and
#      no runner holds the loop lock. On timeout (the owner started one meanwhile): one owner-queue line,
#      remove upgrade-pending, exit 1; nothing is installed or restarted.
#   2. Version check: <kit home>/VERSION against loopster/KIT_VERSION (sort -V). Not newer: no install.
#   3. Install: closes the finished runner's leftover tmux window (tmux_close_idle), then <kit home>/install.sh <repo> (it stages every file first, so a failure leaves the old
#      kit whole). Failure: its last 20 lines in the log, one owner-queue line, committed alone.
#   4. Restart: remove upgrade-pending, then LOOPSTER_FROM_WATCHDOG=1 loopster/start.sh (never clears an owner's
#      stop flag). Every line goes to loopster/loopster.log as `upgrade: …`.
set -uo pipefail

REPO_ROOT="$(cd "${1:?usage: upgrade_helper.sh <repo root> <runner pid>}" && pwd)" || exit 64
RPID="${2:-}"
LOOPSTER_DIR="$REPO_ROOT/loopster"
# shellcheck source=loopster/lib.sh
. "$LOOPSTER_DIR/lib.sh"
cd "$REPO_ROOT" || exit 1
ulog() { loop_log "upgrade: $*" >/dev/null; }
pkv() { sed -n "s/^$1=//p" "$UPGRADE_PENDING" 2>/dev/null | tail -n 1; }

KIT_HOME="$(loop_kit_home)"
from="$(pkv from)"; [ -n "$from" ] || from="$(cat "$LOOPSTER_DIR/KIT_VERSION" 2>/dev/null || echo unknown)"
prog="$(pkv program)"; [ -n "$prog" ] || prog="$(program_slug "$TASKS_FILE" 2>/dev/null)"
q="$(pkv queue)"; [ -n "$q" ] && LOOPSTER_OWNER_QUEUE="$q"
today="$(date -u +%Y-%m-%d)"

# 1. lock wait
max="${LOOPSTER_UPGRADE_LOCK_WAIT:-600}"; case "$max" in ''|*[!0-9]*) max=600 ;; esac
ulog "helper started (pid $$): waiting for runner ${RPID:-?} to exit (at most ${max}s)"
waited=0
while { [ -n "$RPID" ] && kill -0 "$RPID" 2>/dev/null; } || loop_runner_active; do
  if [ "$waited" -ge "$max" ]; then
    ulog "a runner still holds the Loopster lock after ${max}s; not upgrading, not restarting"
    owner_queue_add "- $today · kit upgrade $from -> $(cat "$KIT_HOME/VERSION" 2>/dev/null || echo '?') not done: a runner was still active · ${prog:-Loopster} · owner: run $KIT_HOME/install.sh $REPO_ROOT once the runner is stopped (loopster/start.sh --stop), then loopster/start.sh · meanwhile: the active runner carries on with kit $from" \
      || ulog "could not write the owner queue $LOOPSTER_OWNER_QUEUE"
    rm -f "$UPGRADE_PENDING"
    exit 1
  fi
  sleep 2; waited=$((waited + 2))
done

# 2. version check
to="$(head -n 1 "$KIT_HOME/VERSION" 2>/dev/null | tr -d '[:space:]')"
newer=0
if [ -z "$to" ]; then ulog "no installed kit version ($KIT_HOME/VERSION); not installing"
elif [ "$to" = "$from" ]; then ulog "kit already current ($from); not installing"
elif [ "$(printf '%s\n%s\n' "$from" "$to" | sort -V | tail -n 1)" != "$to" ]; then
  ulog "installed kit $to is not newer than $from; not installing"
else newer=1; fi

# 3. install
if [ "$newer" = 1 ]; then
  # The finished runner's leftover tmux window ("press Enter to close", either session name) goes first, so the
  # restarted runner gets a fresh session; a session whose pane still runs a runner is left alone.
  for s in "$(runner_session "$REPO_ROOT")" "$(runner_session "$REPO_ROOT" loop)"; do  # names: old
    tmux has-session -t "=$s" 2>/dev/null || continue
    if tmux_close_idle "$s"; then ulog "closed the finished runner's leftover tmux session $s"; fi
  done
  out="$STATE_DIR/upgrade-install.out"
  ulog "installing kit $to: $KIT_HOME/install.sh $REPO_ROOT"
  bash "$KIT_HOME/install.sh" "$REPO_ROOT" </dev/null >"$out" 2>&1 6>&- 7>&- 8>&- 9>&-; rc=$?
  if [ "$rc" -eq 0 ]; then
    tail -n 20 "$out" | while IFS= read -r l; do ulog "install: $l"; done
    ulog "kit $from -> $(cat "$LOOPSTER_DIR/KIT_VERSION" 2>/dev/null || echo "$to") installed"
  else
    ulog "install failed (rc $rc); last lines:"
    tail -n 20 "$out" | while IFS= read -r l; do ulog "install: $l"; done
    msg="chore(loopster): kit upgrade failed"
    runner_commit_begin "$msg" "$LOOPSTER_OWNER_QUEUE"
    owner_queue_add "- $today · kit upgrade $from -> $to failed · ${prog:-Loopster} · owner: read loopster/loopster.log, run $KIT_HOME/install.sh $REPO_ROOT by hand · meanwhile: the runner restarted on kit $from" \
      || ulog "could not write the owner queue $LOOPSTER_OWNER_QUEUE"
    if loop_commit "$msg" "$LOOPSTER_OWNER_QUEUE"; then runner_commit_end
    else ulog "could not commit the owner-queue line; it stays in the working tree (the next start commits it)"; fi
  fi
  rm -f "$out"
fi

# 4. restart
rm -f "$UPGRADE_PENDING"
res="$(LOOPSTER_FROM_WATCHDOG=1 "$LOOPSTER_DIR/start.sh" </dev/null 2>&1 6>&- 7>&- 8>&- 9>&-)"; rc=$?
ulog "restart: $(printf '%s\n' "$res" | head -n 1) (rc $rc)"
exit "$rc"
