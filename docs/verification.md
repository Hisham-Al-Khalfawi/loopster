# Verification

A worker ticks its own step's box. With **runner verification** on, the runner checks that claim after the worker exits: it re-runs the step's own `Verify:` clause and reopens the step when a check fails. "Done" then means "verified", even when a worker skipped or misread a check. The short version is in [Concepts](concepts.md#verification); every key with its default is in [Controls](controls.md#safety).

Before you start: read [Concepts](concepts.md) and [Writing phases](writing-programs.md). Words in bold are defined in the [Glossary](glossary.md).

## What it does

After an attempt that marked its step done (`- [x]`, or a worker-written `- [~]`), the runner:

1. Reads the step's text from the commit the attempt **started** on, never from the worker's copy, so a worker that rewords or deletes its `Verify:` clause cannot weaken the check. If the wording changed, the runner logs `verify: <id> wording changed by the worker; the original wording is used` and adds an owner-queue line. A `Note from …` line under the step that contains `Verify:` replaces the step's clause (the last such note wins).
2. Splits the clause at `;` (outside backticks) into checks and runs them (below).
3. Records the result and either lets the step stand or reopens it.

It also catches a worker that ticked **another** step: every step that was open at the start commit and is ticked now, other than the attempt's own, is unticked again with the note `Note from verifier (<date>): ticked during <id>'s attempt, not verified`, and runs on its own later.

### How a clause becomes checks

A backticked span is a **command** when its first word is a file in the repository (`tools/check.sh`) or a program on `PATH` (`bash`, `python3`, `node`, `pwsh`, `git`, `grep`, `make`, `npm`, …) and it has no `<placeholder>`. Other spans are literal text. The words after the command decide when it passes:

| After the command | Passes when |
|---|---|
| nothing, `passes`, `pass`, `ok`, `runs`, `exits 0` | exit code 0 |
| `prints` / `shows` `` `X` `` | exit 0 and the output contains X |
| `≥ N`, `>= N`, `≤ N`, `<= N`, `= N`, `== N`, `> N`, `< N` | exit 0 and the last number printed compares true |
| `empty` / `non-empty`, `not empty` | exit 0 and the output is empty / not empty |
| `clean` (after `git status --short`) | no changes, except files the step says to leave and Loopster's ignored state |
| `fails`, `exits non-zero` | exit code not 0 |
| anything else | a **prose** condition: the command must exit 0, the rest is judged by the verifier session (`full`) or left unchecked (`commands`) |

A part with no command ("the page names every key") is a prose check. Write clauses with runnable commands where you can; [the plan checker](plan-checker.md) warns (`W7`) about a clause with none.

**Shorthands.** An optional, committed `loopster/verify.conf` maps names used in prose to commands, one per line, so "selftest passes" becomes a real check:

```text
# loopster/verify.conf
selftest = bash tests/run_all.sh
selftest.pass = ALL PASS
```

`verify.conf` is read from the attempt's start commit too: shorthands a worker adds during the attempt do not count.

### Running the checks

- Commands run from the repository root after the worker's commit, through `bash -c` (Git Bash on Windows), with no input, the runner's environment plus `LOOPSTER_VERIFY=1`, and the time limit `LOOPSTER_VERIFY_TIMEOUT` each (the whole process tree is killed on timeout). All of them together stay inside `ITERATION_TIMEOUT`.
- Each check's command, exit code, time and output (64 KB at most per stream) go to `loopster/.state/verify/<step>.log`, replaced on every attempt.
- With a [sandbox](sandbox.md) mode on, the commands run under the same confinement as the worker (through `srt` for `repo`, `strict` and `process`; in the container for `container`), because they run code the worker may have changed.
- **Verifier session** (`full` only): a fresh, cheap Claude session on `LOOPSTER_VERIFY_RUNG` with the prompt `loopster/VERIFY_PROMPT.md`. It may only read (Read, Grep, Glob and read-only shell commands), gets the step, the prose checks, the command results and the step's diff summary, checks each prose item and whether tests were weakened, and ends with `VERIFY: PASS` or `VERIFY: FAIL <reason>`. Its tokens and cost are counted in the totals.

### Results

| Result | When | What the runner does |
|---|---|---|
| `pass` ✓ | every command check passed, and (`full`) the verifier said PASS | logs `verify passed: <id> — <n> checks, <s>s`, then `step done:` |
| `unchecked` ? | commands passed, some prose not judged (`commands`), or the step has no `Verify:` clause | as `pass`, with `<k> unchecked` in the line |
| `fail` ✗ | a command check failed, or the verifier said FAIL | reopens the step |
| `error` ! | the verifier session failed, or a check could not run (no bash) | logs `verify error: <id> — <reason>`; the step stays done |
| `skipped` | `LOOPSTER_VERIFY=off`, or the step matches `LOOPSTER_VERIFY_SKIP_RE` | nothing |

**Reopening** is one runner commit `chore(loopster): verifier reopened <id> [<id>]`: the step is unticked, a note says which check failed and what it printed, and a `FAILED` entry is appended to `loopster/PROGRESS.md`. The step's commits stay; the next worker reads the note and fixes forward. It counts as a failed attempt, so the next attempt runs one rung stronger, and stuck detection, diagnose steps and deferral apply as usual ([Concepts](concepts.md#escalation-and-retries)). An `error` never reopens work: an infrastructure fault is not the worker's fault.

The status table, the terminal dashboard and the web dashboard show the result per attempt as ✓, ?, ✗ or !.

## When to turn it on

- `commands` costs no tokens, only the time the commands take. Turn it on for any phase whose `Verify:` clauses name runnable commands; it catches a worker that claims a pass it never saw.
- `full` adds one cheap verifier session per done step. Use it when many clauses are prose ("the page explains X") or when you want a second look at weakened tests.
- Leave it `off` when your checks are slow and you trust the workers, or skip only the slow steps with `LOOPSTER_VERIFY_SKIP_RE` (for example `release|deploy`).

## Settings

| Key | Default | Meaning |
|---|---|---|
| `LOOPSTER_VERIFY` | `off` | `commands`: re-run the `Verify:` commands; `full`: also the verifier session for prose; `off`: trust the worker. |
| `LOOPSTER_VERIFY_RUNG` | `sonnet-medium` | Rung of the verifier session (must be on the ladder). |
| `LOOPSTER_VERIFY_TIMEOUT` | `20m` | Time limit of each command check and of the verifier session (1m–4h). |
| `LOOPSTER_VERIFY_SKIP_RE` | empty | Steps whose text matches this extended regular expression are not verified. |

The keys apply from the next attempt. In the web dashboard they are shown read-only under **All settings**; change them from the command line.

## Turn it on

**Linux / macOS (bash)**

```bash
python3 loopster/controls.py set LOOPSTER_VERIFY commands
python3 loopster/controls.py set LOOPSTER_VERIFY_SKIP_RE 'release|deploy'     # optional
python3 -B loopster/engine/verify.py extract --step S004 --tasks loopster/TASKS.md   # what would be checked, runs nothing
```

**Windows (PowerShell 7)**

```powershell
python loopster\controls.py set LOOPSTER_VERIFY commands
python loopster\controls.py set LOOPSTER_VERIFY_SKIP_RE 'release|deploy'
python loopster\engine\verify.py extract --step S004 --tasks loopster\TASKS.md
```

`verify.py extract` prints one line per check (`--json` for details). A step ending ``Verify: `python3 -m unittest tests.test_cart` passes.`` gives one command check with the condition "exit 0"; a step ending `Verify: the page looks right.` gives one prose check:

```text
prose: the page looks right. [prose]
```

After a failed check, read `loopster/.state/verify/<step>.log` and the `Note from verifier` line under the step in `loopster/TASKS.md`. The log lines in `loopster/loopster.log` begin `verify passed:`, `verify failed:`, `verify error:` or `verify:`.

## If something goes wrong

- **A step was reopened but the work looks right.** Read `loopster/.state/verify/<step>.log`. The command may fail only on this machine (a missing tool, a path), or the clause may name the wrong command. Correct the step with a `Note from you: …` line under it, or skip it with `LOOPSTER_VERIFY_SKIP_RE`.
- **A slow check fails with `timed out after …`.** A command that runs past `LOOPSTER_VERIFY_TIMEOUT` counts as failed. Raise the limit, or skip that step with `LOOPSTER_VERIFY_SKIP_RE`.
- **The log says `verify error:`.** The verifier session failed or a check could not run (no bash); the step stays done. Fix the environment; the next step is checked as usual.
- **Nothing is checked.** `verify.py extract --step <id>` shows what the runner would run; a step with prose only is `unchecked` unless `LOOPSTER_VERIFY=full`.

## Limits

- Verification checks what the clause says, nothing more. A clause such as "`make test` passes" is only as good as the tests.
- With `commands`, prose stays unchecked; a step with only prose checks is marked `unchecked`, not failed.
- With `LOOPSTER_SANDBOX=off`, verification guards against a worker's mistakes, not against a worker that edits Loopster's own files (the runner scripts, `models.conf`). The [sandbox](sandbox.md) makes those read-only to workers.
- Shorthands in `loopster/verify.conf` are read from the attempt's start commit, so a new shorthand takes effect from the next attempt after it is committed.
- On Windows the commands run through Git Bash, so a clause must use commands Git Bash can run.

Next: [Plan checker](plan-checker.md) · [Writing phases](writing-programs.md) · [Controls](controls.md#safety)
