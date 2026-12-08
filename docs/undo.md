# Undo

**Undo** takes back a done step: it reverts the code changes of the step's commits in one new commit, unticks the step and records why, so the runner does the step again. History is never rewritten. Undo is an action, not a setting: nothing changes until you use it. The short version is in [Concepts](concepts.md#plan-checker-and-undo).

Before you start: read [Concepts](concepts.md). Words in bold are defined in the [Glossary](glossary.md).

## What it does

1. **Finds the step's commits** in the active phase, from the phase's start commit to `HEAD` (first parent only): every commit whose subject ends with `[<id>]` (the worker's, the runner's, a verifier reopen) and Loopster's own `chore(loopster): handoff <id>` and `chore(loopster): continue <id>` commits.
2. **Reverts their code**, newest first, in a temporary worktree (`loopster/.state/undo-wt`), and keeps Loopster's files (`loopster/TASKS.md`, `loopster/PROGRESS.md`, the archive, the owner queue) as they are: the step's PROGRESS entries stay, because PROGRESS is append-only.
3. **Unticks the step** and adds a note under it, `Note from undo (<date>, <cli|web>): <reason>; reverted <commits>`. Steps the undone step had inserted stay, and the note lists them.
4. **Appends a PROGRESS entry** `### <id> — UNDONE — <date>` with the reverted commits, the files and your reason. `UNDONE` is not a failed attempt.
5. **Commits** `chore(loopster): owner undo <id> via <cli|web>`, fast-forwards your branch to it, removes the temporary worktree, resets the step's attempt counters and logs `undo: <id> reverted <n> commits (<sha>) via <source>`.

If anything in 1–4 fails, the worktree is removed and your branch is untouched. When a runner is running, the undo waits as a request and is applied between two attempts (the runner holds the project's lock); with no runner it is applied at once.

## When it is refused

Undo refuses, changes nothing and exits 3 when:

1. the step is not done (`[x]`) in the active phase (open, deferred, unknown, or in an archived or queued phase);
2. the step is running now;
3. the working tree has changes (tracked files, or untracked files outside Loopster's ignored state);
4. no commit of the step changed code (unticking a step that only changed Loopster's files is a note or a deferral, not an undo);
5. a commit of the step is a merge commit;
6. a later done step changed a file that the step's commits changed (it lists the steps and files), unless you force it;
7. the step inserted steps and one of them is done, unless you force it;
8. the revert conflicts (even when forced).

Force (`--force`, `-Force`, or the checkbox in the web dialog) overrides only 6 and 7. Look at the later steps first: their work may depend on what you revert.

## Undo from the command line

See what would happen first. The dry run lists the commits, the files each one reverts, the refusals and what would need force:

**Linux / macOS (bash)**

```bash
python3 loopster/controls.py undo-plan --step S004                 # dry run; --json for details
loopster/start.sh --undo S004 --reason "wrong approach"            # undo it
loopster/start.sh --undo S004 --force --reason "redo with S006"    # override refusals 6 and 7
```

**Windows (PowerShell 7)**

```powershell
python loopster\controls.py undo-plan --step S004
.\loopster\start.ps1 -Undo S004 --reason "wrong approach"
.\loopster\start.ps1 -Undo S004 -Force --reason "redo with S006"
```

`start.sh --undo` is short for `python3 loopster/controls.py request undo-step --step <id> [--reason TEXT] [--force]`. A dry run and an undo of a step with three commits (two code commits and a handoff):

```text
$ python3 loopster/controls.py undo-plan --step S001
undo S001 (checkout-v2): 3 commit(s), newest first
  e783794 feat: rest [S001]  [src/a.py]
  735d73a chore(loopster): handoff S001
  003b87d feat: half [S001]  [src/a.py, src/new.py]
files: src/a.py, src/new.py

$ loopster/start.sh --undo S001 --reason "wrong approach"
queued 20261202T082802.141852-e35d68 (undo-step)
applied 1, failed 0, pending 0
  20261202T082802.141852-e35d68: ok 86117e1
```

Afterwards `loopster/TASKS.md` shows:

```text
- [ ] **S001** {rung:sonnet-high est:5m tok:1M} … Verify: …
  - Note from undo (2026-12-02, cli): wrong approach; reverted e783794 735d73a 003b87d
```

## Undo in the web dashboard

Open the step in the tree, then **Undo step…** in **Step details** (shown for a done step). The dialog loads the dry run and lists the **Commits**, the **Files restored** to their state before the step, **Inserted steps (they stay)**, **Later steps on the same files**, and any **Refused** or **Needs --force** reasons. Give an optional reason, tick the force checkbox when the dialog asks for it, and type the step id to confirm. Undo is a write action, so it needs the write token and is refused on a read-only server ([Web dashboard](web-dashboard.md#the-write-token)).

![Step details of a done step, with Undo step… at the top](images/web-step-details.png)

## If something goes wrong

- **Undo exits 3 and changes nothing.** It names the refusal (see [When it is refused](#when-it-is-refused)). Run the dry run, `python3 loopster/controls.py undo-plan --step <id>`, fix what it names (commit or move stray files, undo later steps first), then try again.
- **The undo waits.** A runner is running. The undo waits as a request until the current attempt ends. `loopster/start.sh --status` shows it; the web drawer's **Requests** panel lists it with **Cancel**.
- **The revert conflicts.** Undo refuses even with force and leaves your branch as it was. Undo the later steps that changed the same files first, newest first, or fix forward with a new step.

## Limits

- Undo reverts code, not effects outside the repository: a migration that ran against a database, a package that was published or a message that was sent stays.
- Only steps of the active phase can be undone. Steps of archived phases cannot.
- A step whose commits are interleaved with later steps' changes to the same files often conflicts; undo then refuses rather than leave a half-revert. Undo the later steps first, newest first.
- Any untracked file in the working tree blocks undo, even one unrelated to the step: commit, move or ignore it first.
- A second undo of the same step after it was done again reverts only the new commits (the undo commit carries no `[<id>]`).

Next: [Plan checker](plan-checker.md) · [Web dashboard](web-dashboard.md) · [Command line](cli.md)
