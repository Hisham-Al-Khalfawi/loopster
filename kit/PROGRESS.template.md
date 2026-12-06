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
```

`INCOMPLETE` / `CONTINUE` / `WAITING` / `ENV_FAULT` / `STUCK` entries must name the modified files, what is left, and the next command to run.

`BLOCKED` / `UNBLOCKED` entries are written by the runner, never by a worker: a step set aside after it could not proceed for `LOOP_BLOCK_AFTER` (its parked files and the steps it holds up), and its return. They are not attempts and never count toward the attempt cap.

---
