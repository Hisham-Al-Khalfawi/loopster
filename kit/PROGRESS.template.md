# Loop progress log

Append-only. One entry per worker session, newest at the bottom. Never edit or delete earlier entries.

Entry format (at most 10 lines, not counting `Defect:` lines):

```
### <step id> — <DONE | INCOMPLETE | CONTINUE | WAITING | FAILED | ENV_FAULT | STUCK | BLOCKED | UNBLOCKED> — <YYYY-MM-DD HH:MM UTC>
- Did: <what changed, files>
- Verified: <commands run and their result, e.g. "go test … -run TestX → ok">
- Commit: <short sha or "none">
- Handoff: <what the NEXT session must know: gotchas, leftovers, follow-up steps inserted; "none" if nothing. Anything for a LATER step goes under that step in loop/TASKS.md as a `Note from` line — list those here as "Notes added: …">
- Defect: <critical|important> in <step id> — <one line>   (optional, one per Critical or Important finding in a review or fix step; <step id> = step whose commit introduced it, `unknown` when it predates the program)
- Why: <one line: why this attempt ended without finishing>   (every INCOMPLETE, FAILED, CONTINUE, WAITING or STUCK entry)
- Delays: <what took the time, in minutes, e.g. "12 min chasing a flaky self-test section">   (when the step ran past its expected time or needed more than one attempt)
- Issues: <surprises the user should know>   (optional)
```

`INCOMPLETE` / `CONTINUE` / `WAITING` / `ENV_FAULT` / `STUCK` entries must name the modified files, what is left, and the next command to run. The step's "How it went" report (`loop/engine/step_report.py`) reads the `Why:`, `Delays:` and `Issues:` lines.

`BLOCKED` / `UNBLOCKED` entries are written by the runner, never by a worker: a step set aside after it could not proceed for `LOOP_BLOCK_AFTER` (its parked files and the steps it holds up), and its return. They are not attempts and never count toward the attempt cap.

---
