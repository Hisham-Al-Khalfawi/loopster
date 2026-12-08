#!/usr/bin/env bash
# Loop worker turn budget: a PostToolUse hook (registered only in loop workers by the runner's
# worker settings file). Counts the session's turns = distinct assistant message ids in the
# transcript; at LOOPSTER_TURN_BUDGET it tells the worker ONCE to hand off (STEP_CONTINUE).
#
# Env (exported by loopster/runner.sh): LOOPSTER_TURN_BUDGET (0 = off), LOOPSTER_TURN_STATE (state file,
# lines turns=<n> and told=1), LOOPSTER_STEP_ID. Never breaks a worker: any problem → exit 0, silent.
budget="${LOOPSTER_TURN_BUDGET:-0}"
state="${LOOPSTER_TURN_STATE:-}"
step="${LOOPSTER_STEP_ID:-the step}"
case "$budget" in '' | *[!0-9]*) exit 0 ;; esac
[ "$budget" -gt 0 ] && [ -n "$state" ] || exit 0

input="$(cat 2>/dev/null)" || exit 0
transcript="$(printf '%s' "$input" | sed -n 's/.*"transcript_path" *: *"\([^"]*\)".*/\1/p' | head -n 1)"
[ -n "$transcript" ] && [ -r "$transcript" ] || exit 0

turns="$(grep -o '"id":"msg_[A-Za-z0-9_]*"' "$transcript" 2>/dev/null | sort -u | wc -l | tr -d ' ')"
case "$turns" in '' | *[!0-9]*) exit 0 ;; esac

told=0
[ -f "$state" ] && grep -qx 'told=1' "$state" 2>/dev/null && told=1
{ echo "turns=$turns"; if [ "$told" -eq 1 ]; then echo "told=1"; fi; } >"$state" 2>/dev/null || exit 0

[ "$told" -eq 0 ] && [ "$turns" -ge "$budget" ] || exit 0
echo "told=1" >>"$state" 2>/dev/null || exit 0

esc_step="$(printf '%s' "$step" | sed 's/\\/\\\\/g; s/"/\\"/g')"
msg="LOOP TURN BUDGET: this session has used $turns turns (budget $budget). Do not start any new work. Finish only the action in progress. If the step is now complete and verified, tick it, record it and commit as usual (STEP_DONE). Otherwise hand off at once: append a CONTINUE entry to loopster/PROGRESS.md (status CONTINUE; what is done, what is left, the modified files, the next command to run), commit only loopster/PROGRESS.md with the message \`chore(loopster): continue $esc_step\`, leave the code changes in the working tree, print \`STEP_CONTINUE $esc_step\` on its own line and exit. A fresh session on the same model continues from your entry; a CONTINUE is not a failure."
printf '{"hookSpecificOutput":{"hookEventName":"PostToolUse","additionalContext":"%s"}}\n' "$msg"
exit 0
