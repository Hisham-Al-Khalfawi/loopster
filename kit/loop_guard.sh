#!/usr/bin/env bash
# Loop worker in-session loop guard (kit 4.7, FEATURES § 18.2): a PostToolUse and PostToolUseFailure hook,
# registered only in loop workers by the runner's worker settings file, beside turn_budget.sh. A thin wrapper:
# the logic is loop/engine/guard.py (one module for both shells), fed the hook input on stdin.
#
# Env (exported by loop/run_loop.sh): LOOP_GUARD_STATE (state file of the attempt), LOOP_GUARD_REPEATS,
# LOOP_GUARD_NUDGES, LOOP_GUARD_STOP, LOOP_STEP_ID. Never breaks a worker: any problem → exit 0, silent.
[ -n "${LOOP_GUARD_STATE:-}" ] || exit 0
py="$(dirname "$0")/engine/guard.py"
[ -f "$py" ] && command -v python3 >/dev/null 2>&1 || exit 0
python3 -B "$py" hook 2>/dev/null
exit 0
