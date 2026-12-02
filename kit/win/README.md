# kit/win — native Windows port (PowerShell 7)

PowerShell 7 scripts that sit beside the bash kit (`docs/release/WINDOWS.md`). The
scripts are ASCII-only and start with `#Requires -Version 7.2`.

## Test bed on Linux (no sudo)

The logic tests run under PowerShell 7 on a Linux machine; real Windows behaviour is
tested by GitHub Actions `windows-latest` (WINDOWS.md § 6.2). Install the latest
stable PowerShell in user space:

```bash
V=$(curl -s https://api.github.com/repos/PowerShell/PowerShell/releases/latest \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])')   # e.g. v7.7.0
N=${V#v}
tmp=$(mktemp -d)
curl -sSL -o "$tmp/pwsh.tgz" \
  "https://github.com/PowerShell/PowerShell/releases/download/$V/powershell-$N-linux-x64.tar.gz"
mkdir -p ~/.local/opt/pwsh ~/.local/bin
tar -xzf "$tmp/pwsh.tgz" -C ~/.local/opt/pwsh
chmod +x ~/.local/opt/pwsh/pwsh
ln -sfn ~/.local/opt/pwsh/pwsh ~/.local/bin/pwsh
rm -rf "$tmp"
pwsh -NoProfile -Command '$PSVersionTable.PSVersion'
```

Use `linux-arm64` on ARM machines. On macOS: `brew install powershell/tap/powershell`
or the `osx-x64` / `osx-arm64` tarball in the same way. Installed here on 2026-12-01:
PowerShell 7.7.0. To upgrade, run the same commands again; to remove,
`rm -rf ~/.local/opt/pwsh ~/.local/bin/pwsh`.

## Tests

```bash
pwsh -NoProfile -File kit/win/tests/run.ps1              # all tests
pwsh -NoProfile -File kit/win/tests/run.ps1 -Filter stub  # names containing "stub"
```

On Windows: `pwsh -NoProfile -ExecutionPolicy Bypass -File kit\win\tests\run.ps1`.

- `tests/run.ps1` parses every `.ps1` under `kit/win` (syntax check through
  `[System.Management.Automation.Language.Parser]::ParseFile`), then dot-sources every
  `tests/test_*.ps1`. It prints `tests: <n> passed, <m> failed` (and `tests: ALL PASS`);
  the exit code is the number of failures. No Pester dependency.
- `tests/assert.ps1`: `Test-Case '<name>' { … }`, `Assert-True`, `Assert-Equal`
  (case-sensitive string compare), `Assert-Match`, `Get-TestPython`, `New-TestDir`, and
  `Invoke-WithStdin` (runs a program with exact stdin bytes; a PowerShell pipe would add
  a newline).
- `tests/stub_claude.py`: stand-in for `claude -p` (Python, so it behaves the same on
  Linux and Windows). A JSON scenario file named in `STUB_CLAUDE_SCENARIO` drives it:
  one attempt object, or `{"attempts": [...]}` used in order (the last repeats; the
  count is kept in `<scenario>.count`). Per attempt: `expect_stdin` (stdin must equal
  the file byte for byte, else exit 97), `tick` (tick the first unchecked step in
  `loop/TASKS.md`, append a DONE entry to `loop/PROGRESS.md`, commit), `marker`
  (`{step}` = that step id, e.g. `STEP_DONE {step}`), `text`, `is_error`,
  `session_id`, `stdout_tail` (e.g. a usage-limit line), `stderr`, `sleep`,
  `child_sleep` (child pid in `<scenario>.child`, for tree-kill tests), `exit`.
  Every run appends its argv as `<a><b>…` to `<scenario>.args` (or `log`); `env`
  names variables to record in `<scenario>.env`. It prints the stream-json events
  `system/init`, `assistant` and `result` (with `usage` and `modelUsage`).
  The real `claude` is never called.

## `lib.ps1`

Dot-sourced by the PowerShell scripts; the counterpart of `kit/lib.sh` (WINDOWS.md § 2.2):
the same globals as `$script:` variables (`Initialize-LoopLib -LoopDir <loop>` re-points
them) and the same function names. Covered so far (S016): `Invoke-Native` (argument
array, UTF-8 output), `Get-LoopPython`, paths, the machine config loader
(`loop_kit_home`, `loop_config_path`, `loop_config_file_get`, `loop_config_get`), locks
(`Lock-LoopFile`, `Lock-LoopProbe`, `start_lock`, `loop_lock_acquire` + `runner.pid`,
`loop_runner_active`), `loop_log`, `progress_of`, `unchecked_in`, `program_slug`,
`path_hash`, `platform_id`, `env_backoff_secs`, `boot_id`, `upgrade_pending_fresh`, the
stop flag (`stop_requested`, `stop_flag_set`, `stop_flag_clear`, `stop_check`), the push
guard (`block_push`, `restore_push`), `Read-ModelsConf` (shell assignments parsed as
data, whitelisted names only), `step_tag_rung`, `parse_tag`, the ladder helpers and
`metrics_record` (through `loop_metrics.py record`). `tests/test_lib.ps1` checks each
against `lib.sh`, `loop_os.py`, `loop_metrics.py` and `status.py` where bash exists.

## `run_loop.ps1`

The PowerShell runner (WINDOWS.md § 2.3), installed flat into `loop/` beside `lib.ps1`:
`pwsh -NoProfile -File loop/run_loop.ps1`. Part 1 (S017): the main loop (stop flag,
program advance and archive, `controls.py env`, `MAX_ITERATIONS`), step selection and
the rung (`controls.py rung`, else the 3.6 rules), the worker launch (`claude` resolved
without `cmd.exe`, the prompt on stdin, `--model`/`--effort`, stream-json copied raw into
the temp file, stderr appended after exit, `.state/current` with `out=` and
`worker_pid=`), one poll loop for the soft-limit line and the safety cap (process-tree
kill; a Job Object per attempt on Windows, seams `New-WorkerJob`, `Add-WorkerToJob`,
`Stop-WorkerTree`, `Close-WorkerJob` in `lib.ps1`; rc 124), the worker output block and
iteration lines in `loop.log`, step done by the tick, and one `metrics.jsonl` line per
attempt through `loop_metrics.py record`. `tests/test_run_loop.ps1` runs it on fixture
repositories with the stub `claude`, and where bash exists runs `run_loop.sh` on the same
fixture and compares the `status.py` table shape, the metrics keys and the log lines.

Part 2 (S018): outcomes and recovery, in `run_loop.sh` order after each attempt: Fable
usage limit (same session resumed on the fallback rung, `.state/fable-blocked-until`),
account usage limit (wait for the reset or `LIMIT_FALLBACK_WAIT`, exit 6 past
`LIMIT_MAX_WAITS`), environment faults (`LOOP_ENV_FAULT` with its `Probe:` line, exit
126/127, API/network text; back-off up to `ENV_BACKOFF_MAX`; disk and probe checked before
the next worker; the probe runs with bash, Git Bash on Windows), legacy `LOOP_BLOCKED`,
WAITING (not counted), CONTINUE with the turn-budget state `told=1` (fresh session on the
same rung up to `LOOP_MAX_CONTINUES`), counted attempts with escalation, stuck steps
(`LOOP_STUCK`, top rung, no progress) → diagnose step `<id>dx` → deferral with its
`Dependents:` and one owner-queue line, the rung trial (`trial_arm`, `trial_safety_check`),
the step's dirty baseline and `.state/resume-note`, and at start an interrupted runner
commit and an interrupted attempt (`recover_interrupted`: resume on its rung; from the
second interruption it counts). `tests/test_runner_outcomes.ps1` has one test per outcome,
each also run under `run_loop.sh` where bash exists (log lines and metrics outcomes must
agree; the usage-limit test runs ps1 only, bash sleeps 15 s per wait).

Part 3 (S019): program archive and queue advance (`loop/archive/<stamp>-<slug>/` with
`TASKS.md`, `PROGRESS.md`, `metrics.jsonl`, the same commits as `run_loop.sh`), stop after
a program, and the 3.7 controls at the loop top: owner requests applied through
`controls.py apply --as-runner` (each line logged `controls: …`), the upgrade hand-over at
a step or program boundary (`.state/owner_upgrade` → `.state/upgrade-pending`, a copy
`.state/upgrade_helper.run.ps1` of `loop/upgrade_helper.ps1` started detached — CIM on
Windows, `setsid` elsewhere — with `<repo> <runner pid>`, exit 9), and `pre_attempt_gate`
in the bash order: owner hold, run windows (`controls.py window-next`, fails open), budget
guards (`loop_metrics.py guard`, one owner-queue line per trip), machine policy
(`controls.py policy runner`, re-read when the file's creation time, write time or size
changes) and machine slots (`slots/slot-<i>.lock` file locks, `slots/waiting/<platform
id>` heartbeats), each wait in `.state/wait` and ended early by `gate_wait` on an owner
change. The attempt watchdog runs inside `run_worker`'s poll loop: owner kill
(`.state/owner_kill`, modes retry / escalate / defer / stop), relative cap, token cap
(`loop_metrics.py live`), `.state/kill-reason` and the same log lines.
`tests/test_runner_queue_controls.ps1` covers each, compared with `run_loop.sh` where
bash exists (the upgrade test runs ps1 only: `run_loop.sh` hands over to
`upgrade_helper.sh`).

## `start.ps1`, `new_program.ps1`, `detach.ps1`, `waitpid.ps1`, `turn_budget.ps1`

The counterparts of `start.sh`, `new_program.sh`, `detach.sh`, `waitpid.sh` and
`turn_budget.sh` (WINDOWS.md § 2.1, S020), installed flat into `loop/`:

- `loop/start.ps1` starts the runner hidden and detached: on Windows through CIM
  `Win32_Process.Create` (`pwsh -WindowStyle Hidden -EncodedCommand`, output in
  `loop/.state/runner.out`; `Start-Process` with a warning if CIM is blocked), `setsid`
  elsewhere. It first writes `loop/.state/start-env` (`PATH` and the loop settings of the
  caller's environment, `KEY=value`), which `run_loop.ps1` imports. `-Stop`, `-Status`,
  `-Table`, `-Steps`, `-Controls` work as the bash options; `-Status` prints the same
  lines as `start.sh --status`, and while a runner is active a
  `watch: Get-Content -Wait -Tail 40 '<loop>\loop.log'` line (there is no tmux).
- `loop/new_program.ps1 <slug> <steps-file> [-NoStart]` and `-Check <steps-file>`: same
  validation messages and exit codes as `new_program.sh`; installs or queues, then runs
  `start.ps1`.
- `loop/detach.ps1 <name> <command> [args…]` / `loop/waitpid.ps1 <name> [seconds]`: the
  job writes `loop/<name>.pid` as `<pid> <created>` (FILETIME ticks), so a reused pid
  counts as finished; exit codes 0 / 124 / 2 as in bash. `detach.sh` and `waitpid.sh`
  hand over to them under Git Bash (MINGW/MSYS).
- `loop/turn_budget.ps1`: the PostToolUse turn-budget hook, same counting, state lines and
  message as `turn_budget.sh`.

The archive and install helpers (`archive_active_program`, `install_program`),
`Start-Detached`, `current_wait` and `status_facts` live in `lib.ps1`, shared by the
runner and these scripts. `tests/test_start.ps1` runs start → status → stop on a fixture
and compares each script's output with the bash one where bash exists.
