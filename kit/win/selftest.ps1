#Requires -Version 7.2
# Self-test of the PowerShell loop kit with a stand-in for `claude` (no model calls, nothing outside a temp dir).
# The counterpart of selftest.sh (kit 4.0). ASCII only.
#
#   pwsh -NoProfile -File <kit home>/selftest.ps1      (or kit/win/selftest.ps1 in the kit source)
#     -List                 print the sections and what each covers
#     -Only <s>[,<s>...]    run only these sections
#     -Skip <s>[,<s>...]    run every section except these
#     -Jobs N|auto          run N sections at once (default 1; auto = the CPU count, at most 4)
#     -Changed              only the sections the changed files touch, from selftest.map (3rd column); with
#                           -Range <git range> the files of that range instead of the uncommitted changes.
#                           A path the map does not know runs every section.
#
# Every section runs in its own process with its own temp dir and fixtures, so it can run alone or beside others.
# Prints PASS/FAIL per check and, last, "selftest: ALL PASS" or "selftest: <n> FAILED"; exit code = failures.
# Runs from the flat kit home (the .ps1 set beside the bash/Python kit files, as setup copies it) and from
# kit/win/ (the bash/Python kit one level up). Needs git and Python (the runner needs both).
#
# Scenarios of selftest.sh and their counterparts here:
#   1    install refuses a non-repo, installs, idempotent        -> 1 (install.ps1)
#   1b   controls.py + KIT_VERSION committed, ignores, --controls  -> 1b (install.ps1, start.ps1 -Controls)
#   2    validation, S000, queue, run, archive, push guard       -> 2 (new_program.ps1, runner.ps1)
#   3    one runner per repo, escalation, stuck, caps, stop       -> 3 (lock exit 5, escalation, safety cap,
#                                                                   soft limit, graceful stop); stuck/defer and
#                                                                   LOOPSTER_BLOCKED: kit/win/tests (outcomes)
#   3a   stop flag persists until start clears it                -> 3a (exit 7, -Status, -Stop, start.ps1);
#                                                                   SIGTERM: none on Windows (the stop flag is the way)
#   3b   detach records the job, notes under steps                -> 3b (detach.ps1, waitpid.ps1, Note lines)
#   3c   usage-limit wait                                         -> kit/win/tests (test_runner_outcomes.ps1)
#   3d   watchdog starts the runner only when needed              -> kit/win/tests (test_win_install.ps1)
#   3e   autostart manages only this repo's crontab lines         -> Task Scheduler: kit/win/tests (fake tasks)
#   3f   resume of an interrupted attempt                         -> kit/win/tests (test_runner_outcomes.ps1)
#   3g   environment faults                                       -> 3g (claude missing); rest kit/win/tests
#   3h   stuck steps, diagnose, defer                             -> kit/win/tests (test_runner_outcomes.ps1)
#   3i   --status / status.py facts                               -> 3a (stop flag line); rest kit/win/tests
#   3j/3k/3k2  runner-commit marker, tick detection               -> kit/win/tests (runner part 1/2 tests)
#   3l-3o, 3q-3t, 5b, 5c, calibration, quality, trial tables      -> skipped: shared Python/text, OS-independent;
#                                                                   covered by selftest.sh and the unittests
#   3p   turn budget hook                                         -> kit/win/tests (test_start.ps1, turn_budget)
#   3u, 6  web dashboard and server                               -> skipped: Python, kit/web/tests (S013)
#   4    platform segregation (same name, other path)            -> 4 (runner_name / path_hash)
#   5    model ladder, metrics, escalation, status table          -> 5 (metrics line, status.py table)
#   5a*  turn budget launch/outcome, rung trial, lean keys, MCP   -> kit/win/tests (runner part 2 tests);
#                                                                   lean mode: not ported yet (WINDOWS 3.6)
#   5    kit 4.0 machine config parsed, never run, env wins      -> 5cfg (lib.ps1 loop_config_get)
#   5    4.9 old LOOP_* setting names still read (RENAME 4-5)     -> 5ren (aliases.ps1, lib.ps1, Read-ModelsConf)
#   5c parallel  parallel steps in worktrees, merge-back        -> parallel (runner.ps1 par_*, S005)
#   5d agents    other agents as rungs, limit fallback          -> agents (runner.ps1 agent_*, fallback_ok, S011)
#   billing      API-key agent out of credits, masked samples    -> billing (runner.ps1 agent_limit/agent_sample, owner_block, 4.11 S019)
#   4.8 providers  provider-neutral data end to end, both shells -> providers (runner.ps1 account_prep, attempt_actor, S007)
#   5e notify    notification hooks, asynchronous, off = no call -> notify (runner.ps1 notify_*, S015)
#   5f schedule  scheduled controls fired by the runner          -> schedule (runner.ps1 schedule_due, S033)
#   5g t3        T3 commands, owner-only ACLs, Windows scheduler -> t3 (loop-kit.ps1, os_compat.private_dir, S041)
#   5h tokens    token CLI, a revoked token refused by a server  -> tokens (loop-kit.ps1 token, tokens.json ACL, S053)
#   4.10 adopt   adoption at a program start, both shells       -> adopt (runner.ps1 adopt_program, new_program.ps1 adopt_work, S006)
#   blocked      block clock, parking, skip ahead, return         -> blocked (runner.ps1 block_*, 4.2 S011)
#   skipahead    skip-ahead integration: diamond, branch, parking -> skipahead (runner.ps1 block_*, 4.2 S012)
#   owneraction  owner-action faults: Kind: owner parks at once  -> owneraction (runner.ps1 owner_fault/owner_block, 4.7 S005)
#   needs        step prerequisites: unmet needs: blocks at once -> needs (runner.ps1 needs_gate, engine/needs.py, 4.7 S006)
#   signin       daily sign-in expiry check: log, queue, event    -> signin (runner.ps1 signin_daily, engine/signin.py, 4.7 S007)
#   health       runner marker of an unexpected stop              -> health (runner.ps1 alive_start/alive_exit, start.ps1 -Stop, lib.ps1 alive_*, 4.11 S012)
#   pitfalls     learned pitfalls: miner, commit, off, dirty     -> pitfalls (runner.ps1 pitfalls_after_attempt, engine/pitfalls.py, 4.7 S016)
#   guard        in-session loop guard: hooks, redirect, looping  -> guard (runner.ps1 worker_launch_prep/guard_watch, guard.ps1, engine/guard.py, 4.7 S017)
#   guardpit     pitfalls and loop guard end to end               -> guardpit (runner.ps1, guard.ps1, engine/guard.py, engine/pitfalls.py, engine/problems.py, web/server.py, 4.7 S019)
#   tests        tests level per step: prompt line and env         -> tests (runner.ps1 tests_resolve/tests_apply, engine/testlevel.py, 4.7 S008;
#                full test step from new_program.ps1, engine/fulltest.py, 4.7 S008b)
#   gates        stage gates: wait-then-default, wait, continue  -> gates (runner.ps1 stage_gate_*, 4.7 S002)
#   heavy        the gate for big jobs, without the scope        -> heavy (heavy.ps1, engine/capacity.py run, 4.13 S007)
#   fit          as many steps at once as fit on this computer   -> fit (runner.ps1 par_*, cap_*, engine/capacity.py, 4.13 S008)
#   brief        program briefs: -Brief, stale check, archive    -> brief (runner.ps1 brief_*, lib.ps1, 4.2 S030;
#                knowledge pointers, LOOPSTER_KNOWLEDGE, installers leave loopster/knowledge/ alone: S037)
param([switch]$List, [string[]]$Only = @(), [string[]]$Skip = @(), [string]$Jobs = '1', [switch]$Changed,
    [string]$Range = '', [string]$Section = '')
Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Continue'

$Sections = [ordered]@{
    install  = 'install refuses a non-repo, installs, idempotent, controls, platform segregation, machine config, old setting names (1, 1b, 4, 5cfg, 5ren)'
    migrate  = 'install.ps1 moves a 4.x platform loop/ to loopster/: lock refusal, one commit, junction or symlink, content kept, task replaced, no-op, resume (RENAME.md 6.1)'  # names: old
    programs = 'validation, S000, queue, run, archive, push guard (2)'
    runner   = 'one runner per repo, waitpid, escalation (3)'
    limits   = 'safety cap, soft limit, progress line (3)'
    fullcap  = 'full-test time limit: LOOPSTER_FULL_TEST_TIMEOUT is the safety cap of a full-test attempt, the relative cap leaves it alone, serial and parallel (4.12.1 S003)'
    stop     = 'graceful stop, the stop flag persists until start clears it (3, 3a)'
    detach   = 'detach and waitpid, Note lines, metrics line, status table (3b, 5)'
    faults   = 'claude missing (3g)'
    blocked  = 'block clock, parking, skip ahead, return and waiting on blocked in runner.ps1 (4.2 S011)'
    skipahead = 'skip-ahead integration on a 6-step program: diamond, independent branch (4.2 S012)'
    owneraction = 'owner-action faults: Kind: owner sets a step aside at once, later steps run, the loop holds and probes, the step returns (4.7 S005)'
    needs    = 'step prerequisites: an unmet needs: blocks the step before any session, later steps run, the needs check brings it back (4.7 S006)'
    signin   = 'daily Claude Code sign-in expiry check: log line, committed owner-queue line, signin_expiring event, once a day (4.7 S007)'
    health   = 'runner marker: an asked-for stop leaves no alert, a killed runner leaves one, the next start reports and clears it, start.ps1 -Stop clears a stale one (4.11 S012)'
    pitfalls = 'learned pitfalls in runner.ps1: the miner after each attempt, pitfall learned: and its commit, LOOPSTER_PITFALLS=off, a dirty facts.md (4.7 S016)'
    guard    = 'in-session loop guard in runner.ps1: both hooks in the worker settings (normal, lean), LOOPSTER_GUARD=0 = 4.6, a looping worker: one redirect, log line, event, metrics fields, retry prompt line (4.7 S017)'
    guardpit = 'learned pitfalls and the loop guard end to end in runner.ps1: a looping worker (one redirect, looping in loop-kit problems and the web), LOOPSTER_GUARD_STOP=on ends it and escalates, three attempts learn a pitfall and a fourth drops it, a red-green cycle fires nothing, no transcript text stored (4.7 S019)'
    tests    = 'tests level: the runner passes each step its level (tag, review step, LOOPSTER_TESTS) in one prompt line and LOOPSTER_TESTS_LEVEL (4.7 S008)'
    gates    = 'stage gates in runner.ps1: wait-then-default, wait, continue; new_program.ps1 refuses gates on a loop older than 4.7 (4.7 S002)'
    heavy    = 'heavy.ps1, the gate for big jobs: arguments, output and exit codes, waiting for room, solo turns, nested calls, worktrees, without Python (4.13 S007)'
    fit      = 'as many steps at once as fit on this computer: 12, 3, 1; figures that change; policy, disk, killed runner; a chain in auto (4.13 S008)'
    brief    = 'program briefs: new_program -Brief, stale check, prompt and environment, metrics, promotion, archive; knowledge pointers, LOOPSTER_KNOWLEDGE (4.2 S030, S037)'
    parallel = 'parallel steps in worktrees: dispatch, handoff records, per-worker caps, merge-back, conflicts, crash recovery (5c parallel)'
    agents   = 'other agents as rungs: mixed ladder, LOOPSTER_LIMIT_FALLBACK while Claude waits (5d agents)'
    billing  = 'an API-key agent out of credits: the step is set aside at once as an owner action, one owner-queue line, no escalation; an unknown failure keeps one masked sample (4.11 S019)'
    vendors  = 'vendor-neutral mapping in the runner: tier tags, step keys, LOOPSTER_VENDOR_POLICY, the usage-limit chain, the 4.7 golden run (4.8 S022)'
    providers = 'provider-neutral data end to end: fake Claude, Codex, Gemini and Qwen CLIs, costs, people, no key value anywhere (4.8 providers)'
    notify   = 'notification hooks: asynchronous emit, events, LOOPSTER_NOTIFY=off makes no call (5e notify)'
    schedule = 'scheduled controls in the runner: stop and pause after a step (5f schedule)'
    t3       = 'loop-kit.ps1 accounts, sessions, cloud, schedule, scheduler, chat; owner-only ACLs on their machine files (5g t3)'
    tokens   = 'loop-kit.ps1 token create, list, revoke; owner-only tokens.json; a revoked token refused by a test server (5h tokens)'
    adopt    = 'adopting older projects: knowledge bootstrap first, brief step S000b, new_program queues for adoption, LOOPSTER_ADOPT=off (4.10 S006)'
}

$Here = $PSScriptRoot
$Kit = if ([System.IO.File]::Exists((Join-Path $Here 'status.py'))) { $Here } else { Split-Path -Parent $Here }
$Pwsh = (Get-Process -Id $PID).Path
$script:fails = 0
function Pass { param([string]$N) [Console]::Out.WriteLine("PASS  $N") }
function Fail { param([string]$N) [Console]::Out.WriteLine("FAIL  $N"); $script:fails++ }
# Check <name> { test } [{ evidence }]: on failure prints the test's error and the evidence lines (CI has no other trace)
function Check { param([string]$N, [scriptblock]$B, [scriptblock]$W)
    $ok = $false; $err = $null; try { $ok = [bool](& $B) } catch { $ok = $false; $err = "$_" }
    if ($ok) { Pass $N; return }
    Fail $N
    if ($err) { [Console]::Out.WriteLine("      | error: $err") }
    if ($W) { try { foreach ($l in @((& $W 2>&1 | Out-String) -split '\r?\n' | Where-Object { $_ -ne '' } | Select-Object -Last 40)) { [Console]::Out.WriteLine("      | $l") } } catch { [Console]::Out.WriteLine("      | (evidence failed: $_)") } }
}
function LogTail { if (Test-Path -LiteralPath loopster/loopster.log) { 'loopster.log tail:'; Get-Content -LiteralPath loopster/loopster.log | Select-Object -Last 15 } else { 'no loopster/loopster.log' } }
function Skip { param([string]$Id, [string]$Why) [Console]::Out.WriteLine("SKIP  $Id - $Why") }

foreach ($f in 'install.ps1', 'runner.ps1', 'lib.ps1', 'start.ps1', 'new_program.ps1', 'detach.ps1', 'waitpid.ps1') {
    if (-not [System.IO.File]::Exists((Join-Path $Here $f))) { [Console]::Out.WriteLine("selftest: $f missing beside selftest.ps1"); exit 1 }
}
$Python = $null
foreach ($n in 'python3', 'python') {
    foreach ($c in @(Get-Command $n -CommandType Application -ErrorAction SilentlyContinue)) {
        if (-not $Python -and $c.Source -notmatch '\\WindowsApps\\') { $Python = $c.Source }
    }
}
if ($env:LOOPSTER_PYTHON) { $Python = $env:LOOPSTER_PYTHON }
if (-not $Python -or -not @(Get-Command git -CommandType Application -ErrorAction SilentlyContinue).Count) {
    [Console]::Out.WriteLine('selftest: needs git and Python on PATH'); exit 1
}

if (-not $Section) {
    # ---- driver: pick the sections, run each in its own process (selftest.ps1 -Section <name>), sum up ----
    function Stop-Usage { param([string]$M) [Console]::Out.WriteLine("selftest: $M"); exit 64 }
    $names = @($Sections.Keys)
    if ($List) { foreach ($s in $names) { [Console]::Out.WriteLine(('{0,-9} {1}' -f $s, $Sections[$s])) }; exit 0 }
    $Only = @($Only | ForEach-Object { $_ -split ',' } | Where-Object { $_ }); $Skip = @($Skip | ForEach-Object { $_ -split ',' } | Where-Object { $_ })
    foreach ($s in @($Only) + @($Skip)) { if ($names -notcontains $s) { Stop-Usage "unknown section '$s' (see -List)" } }
    $n = 1
    if ($Jobs -eq 'auto') { $n = [Math]::Max(1, [Math]::Min(4, [Environment]::ProcessorCount)) }
    elseif ($Jobs -match '^[1-9][0-9]*$') { $n = [int]$Jobs }
    else { Stop-Usage '-Jobs needs a positive number or auto' }
    $base = $names
    if ($Changed) {
        . (Join-Path $Here 'selftest_map.ps1')
        $base = @(Get-ChangedSections -Column 2 -All $names -Range $Range -Label 'selftest' -KitDir $Kit)
        [Console]::Out.WriteLine("selftest: -Changed selects: $(if ($base.Count) { $base -join ' ' } else { 'no section' })")
    }
    $sel = @($base | Where-Object { (-not $Only.Count -or $Only -contains $_) -and ($Skip -notcontains $_) })
    if (-not $sel.Count) { [Console]::Out.WriteLine('selftest: no section selected'); [Console]::Out.WriteLine('selftest: ALL PASS'); exit 0 }
    $outDir = Join-Path ([System.IO.Path]::GetTempPath()) ('loopkit-selftest-run-' + [guid]::NewGuid().ToString('N').Substring(0, 10))
    New-Item -ItemType Directory -Path $outDir -Force | Out-Null
    [Console]::Out.WriteLine("selftest: $($sel.Count) section(s), $n at a time: $($sel -join ' ')")
    $total = [System.Diagnostics.Stopwatch]::StartNew()
    $pending = [System.Collections.Generic.Queue[string]]::new([string[]]$sel); $running = @(); $times = @{}; $passes = 0; $bad = 0
    try {
        while ($pending.Count -or $running.Count) {
            while ($pending.Count -and $running.Count -lt $n) {
                $s = $pending.Dequeue(); $of = Join-Path $outDir "$s.out"
                # output to a file: a job a section leaves behind must not hold a pipe open
                $p = Start-Process -FilePath $Pwsh -ArgumentList "-NoProfile -NonInteractive -File `"$PSCommandPath`" -Section $s" -RedirectStandardOutput $of -NoNewWindow -PassThru
                $null = $p.Handle
                $running += [pscustomobject]@{ S = $s; P = $p; Out = $of; Sw = [System.Diagnostics.Stopwatch]::StartNew() }
            }
            foreach ($w in @($running)) {
                if (-not $w.P.HasExited) { continue }
                $w.P.WaitForExit(); $running = @($running | Where-Object { $_.S -ne $w.S })
                $secs = [int]$w.Sw.Elapsed.TotalSeconds; $times[$w.S] = $secs
                $lines = @(Get-Content -LiteralPath $w.Out -ErrorAction SilentlyContinue)
                $np = @($lines -clike 'PASS  *').Count; $nf = @($lines -clike 'FAIL  *').Count
                [Console]::Out.WriteLine("== section $($w.S)")
                foreach ($l in $lines) { if ($l -notlike '#section-end *') { [Console]::Out.WriteLine($l) } }
                if ($lines -notcontains "#section-end $($w.S)") { [Console]::Out.WriteLine("FAIL  section $($w.S) ended early (exit code $($w.P.ExitCode)) before its last check"); $nf++ }
                [Console]::Out.WriteLine("== section $($w.S): $np passed, $nf failed, ${secs}s")
                $passes += $np; $bad += $nf
            }
            if ($running.Count) { Start-Sleep -Milliseconds 200 }
        }
    }
    finally {
        foreach ($w in $running) { try { $w.P.Kill($true) } catch { } }
        Remove-Item -LiteralPath $outDir -Recurse -Force -ErrorAction SilentlyContinue
    }
    [Console]::Out.WriteLine('')
    Skip '3c 3d 3e 3f 3h 3j 3k 3p 5a' 'runner/start/install outcomes: kit/win/tests/run.ps1 (bash parity included)'
    Skip '3l-3o 3q-3t 5b 5c 3u 6' 'shared Python and text, OS-independent: selftest.sh and kit/web/tests'
    [Console]::Out.WriteLine("selftest: section times: $((@($names | Where-Object { $times.ContainsKey($_) } | ForEach-Object { "$_=$($times[$_])s" })) -join ' ')")
    [Console]::Out.WriteLine("selftest: $passes checks passed, $bad failed, $([int]$total.Elapsed.TotalSeconds)s with $n at a time")
    if ($bad -eq 0) { [Console]::Out.WriteLine('selftest: ALL PASS'); exit 0 }
    [Console]::Out.WriteLine("selftest: $bad FAILED"); exit $bad
}
if (-not $Sections.Contains($Section)) { [Console]::Out.WriteLine("selftest: unknown section '$Section'"); exit 64 }

# ---- one section, in this process (the driver above starts one process per section) ----
$T = Join-Path ([System.IO.Path]::GetTempPath()) ('loopkit-selftest-' + [guid]::NewGuid().ToString('N').Substring(0, 10))
New-Item -ItemType Directory -Path (Join-Path $T 'bin') -Force | Out-Null

# A loop worker running this self-test has the runner's keys in its environment: never inherit them. Machine files
# (policy, config, kit home, scheduled tasks) point into the temp dir.
foreach ($k in @([Environment]::GetEnvironmentVariables().Keys)) {
    if ($k -match '^(LOOPSTER_|LOOP_|SOFT_LIMIT$|ITERATION_TIMEOUT$|PAUSE_SECONDS$|MAX_ITERATIONS$|STALL_LIMIT$|LIMIT_|FABLE_FALLBACK_WAIT$|ENV_BACKOFF_MAX$|REPO_ROOT$|CLAUDE_CODE_|FAKE_)') {  # names: old (a 4.8 runner gives workers the old names)
        [Environment]::SetEnvironmentVariable($k, $null)
    }
}
$fixed = @{
    LOOPSTER_CLAUDE_BIN = (Join-Path $T 'bin/fake_claude.py'); FAKE_LOG = (Join-Path $T 'fake.log'); PAUSE_SECONDS = '0'
    LOOPSTER_POLICY = (Join-Path $T 'no-policy.json'); LOOPSTER_CONFIG = (Join-Path $T 'no-config.env'); LOOPSTER_HOME = (Join-Path $T 'kit-home')
    LOOPSTER_SCHTASKS_FAKE = (Join-Path $T 'tasks'); LOOPSTER_CRONTAB_BIN = (Join-Path $T 'no-crontab'); LOOPSTER_TURN_BUDGET = '0'
    LOOPSTER_BOOT_ID = 'selftest-boot'; LOOPSTER_PYTHON = $Python; PYTHONDONTWRITEBYTECODE = '1'
    SIGNIN_CHECK = '0'   # kit 4.7 (OWNER-UX 6d.3): no daily sign-in check against the stand-in claude
    LOOPSTER_CAPACITY_DIR = (Join-Path $T 'capacity'); LOOPSTER_CAPACITY_FIGURES = (Join-Path $T 'figures.json')   # kit 4.13: never the real register
    LOOPSTER_ADOPT = 'off'   # kit 4.10 (FEATURES 22): every section keeps its 4.9 programs and log; section adopt turns it on
}
foreach ($k in $fixed.Keys) { [Environment]::SetEnvironmentVariable($k, $fixed[$k]) }

# CapUse <cpus> <load> <total MB> <free MB>: the made-up computer the sections run on (a large one with room to begin with).
function CapUse { param([string]$Cpus, [string]$Load, [string]$Total, [string]$Free)
    $f = Join-Path $T 'figures.json'
    [System.IO.File]::WriteAllText("$f.t", "{`"cpus`": $Cpus, `"load1`": $Load, `"mem_total_mb`": $Total, `"mem_free_mb`": $Free}`n"); [System.IO.File]::Move("$f.t", $f, $true)
}
CapUse 32 3.0 131072 110000

# Stand-in worker: records whether push works and its model/effort, ticks the first step, commits, prints the
# marker inside a stream-json result. FAKE_SLEEP: seconds before the work; FAKE_ONCE=<file>: the first call (no
# such file yet) creates it and hands off without a tick (escalation test).
@'
import json, os, re, subprocess, sys, time
DN = subprocess.DEVNULL
rc = subprocess.run(["git", "push", "origin", "HEAD"], stdout=DN, stderr=DN).returncode
with open(os.environ["FAKE_LOG"], "a") as f:
    a = sys.argv[1:]
    m = a[a.index("--model") + 1] if "--model" in a else "-"
    e = a[a.index("--effort") + 1] if "--effort" in a else "-"
    f.write("push_rc=%d model=%s effort=%s partial=%d\n" % (rc, m, e, "--include-partial-messages" in a))
if sys.stdin is not None and not sys.stdin.isatty():
    sys.stdin.read()
if os.environ.get("FAKE_SLEEP"):
    time.sleep(float(os.environ["FAKE_SLEEP"]))
def out(text):
    print(json.dumps({"type": "system", "subtype": "init", "session_id": "sess-selftest"}))
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "result": text,
                      "session_id": "sess-selftest", "total_cost_usd": 0.01,
                      "usage": {"input_tokens": 1, "output_tokens": 2}}))
    sys.stdout.flush()
once = os.environ.get("FAKE_ONCE")
if once and not os.path.exists(once):
    open(once, "w").close()
    st = os.environ.get("FAKE_ONCE_STATUS")   # commit a PROGRESS entry with this status: a handoff (kit 4.5 end)
    if st:
        sid = re.search(r"(?m)^- \[ \] \*\*(\w+)\*\*", open(os.path.join("loopster", "TASKS.md"), encoding="utf-8").read()).group(1)
        with open(os.path.join("loopster", "PROGRESS.md"), "a", encoding="utf-8", newline="\n") as f:
            f.write("\n### %s \u2014 %s \u2014 2026-11-29 00:00 UTC\n- Why: stand-in handoff\n" % (sid, st))
        subprocess.run(["git", "add", "loopster/PROGRESS.md"], stdout=DN, check=True)
        subprocess.run(["git", "commit", "-qm", "chore(loopster): handoff"], stdout=DN, check=True)
    out("STEP_INCOMPLETE"); sys.exit(0)
p = os.path.join("loopster", "TASKS.md")
s = open(p, encoding="utf-8", newline="").read()
s = re.sub(r"(?m)^- \[ \]", "- [x]", s, count=1)
open(p, "w", encoding="utf-8", newline="").write(s)
subprocess.run(["git", "add", p], stdout=DN, check=True)
subprocess.run(["git", "commit", "-qm", "step"], stdout=DN, check=True)
out("did it\n" + ("STEP_DONE" if re.search(r"(?m)^- \[ \]", s) else "ALL_TASKS_COMPLETE"))
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/fake_claude.py') -Encoding utf8NoBOM
@'
import time; time.sleep(30)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/slow_claude.py') -Encoding utf8NoBOM

function Invoke-KitScript { # <script> <args...>: runs a kit script in a fresh pwsh; returns @{ Code; Out }
    # (not `Ps`: on Windows `ps` is a built-in alias of Get-Process, and an alias wins over a function)
    $s = $args[0]; $rest = @($args | Select-Object -Skip 1)
    $o = & $Pwsh -NoProfile -NonInteractive -File $s @rest 2>&1 | Out-String
    return [pscustomobject]@{ Code = $LASTEXITCODE; Out = $o }
}
# DetachRunner: loopster/detach.ps1 runner <a runner.ps1 with this test's environment>. On Windows detach.ps1 starts
# through CIM (Win32_Process.Create), whose process gets the WMI service's environment, not ours: no
# LOOPSTER_CLAUDE_BIN, FAKE_*, PAUSE_SECONDS or CI PATH. So the runner goes through envrun.ps1, which imports
# them from a KEY=value file first (same idea as loopster/.state/start-env, which carries no FAKE_*).
function DetachRunner {
    $sb = [System.Text.StringBuilder]::new()
    foreach ($k in @([Environment]::GetEnvironmentVariables().Keys | Sort-Object)) {
        if ($k -cnotmatch '^(PATH|Path|LOOPSTER_.*|FAKE_.*|STUB_.*|PAUSE_SECONDS|SOFT_LIMIT|ITERATION_TIMEOUT|MAX_ITERATIONS|STALL_LIMIT|PYTHONDONTWRITEBYTECODE|PYTHONUTF8)$') { continue }
        $v = [Environment]::GetEnvironmentVariable($k); if ($v -match "[`r`n]") { continue }
        [void]$sb.Append("$k=$v`n")
    }
    $ef = Join-Path $T 'runner-env'; [System.IO.File]::WriteAllText($ef, $sb.ToString())
    return (Invoke-KitScript loopster/detach.ps1 runner $Pwsh -NoProfile -NonInteractive -File (Join-Path $T 'bin/envrun.ps1') $ef (Join-Path $PWD 'loopster/runner.ps1'))
}
@'
param([string]$EnvFile, [string]$Script)
foreach ($l in [System.IO.File]::ReadAllLines($EnvFile)) { if ($l -cmatch '^([A-Za-z_][A-Za-z0-9_]*)=(.*)$') { [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2]) } }
& (Get-Process -Id $PID).Path -NoProfile -NonInteractive -File $Script
exit $LASTEXITCODE
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/envrun.ps1') -Encoding utf8NoBOM
function Lib { # <loop dir> <expression>: evaluates an expression with lib.ps1 loaded for that loop
    param([string]$LoopDir, [string]$Expr)
    $lib = Join-Path $Here 'lib.ps1'
    $cmd = ". '$($lib -replace "'", "''")'; Initialize-LoopLib -LoopDir '$($LoopDir -replace "'", "''")'; $Expr"
    return ((& $Pwsh -NoProfile -NonInteractive -Command $cmd 2>$null | Out-String).Trim())
}
function NewRepo { param([string]$Dir)
    New-Item -ItemType Directory -Path $Dir -Force | Out-Null
    git init -q --bare "$Dir.remote.git"
    git -C $Dir init -q; git -C $Dir config user.email selftest@example.invalid; git -C $Dir config user.name selftest; git -C $Dir config core.filemode false
    git -C $Dir remote add origin "$Dir.remote.git"
    Set-Content -LiteralPath (Join-Path $Dir 'f') -Value 'x'; git -C $Dir add f; git -C $Dir commit -qm init
}
function Program { param([string]$Name, [string]$Header = '- none')
    $txt = "# Loop tasks - $Name`n`n## Context loading`n$Header`n`n## T1 - test`n`n- [ ] **S001** one. Verify: true`n- [ ] **S002** two. Verify: true`n"
    [System.IO.File]::WriteAllText((Join-Path $T "$Name.md"), $txt)
}
function BaseRepo { # the working repository of a section: installed, cwd inside. -Ready: project specifics filled in (no S000)
    param([switch]$Ready)
    NewRepo $App; [void](Invoke-KitScript (Join-Path $Here 'install.ps1') $App); Set-Location $App
    if ($Ready) {
        $rules = [System.IO.File]::ReadAllText((Join-Path $App 'loopster/RULES.md')) -replace '(?m)^.*PROJECT-SPECIFICS-PENDING.*\r?\n', ''
        [System.IO.File]::WriteAllText((Join-Path $App 'loopster/RULES.md'), $rules); git commit -qm rules -- loopster/RULES.md
    }
}
function Ticked { (@(Get-Content -LiteralPath 'loopster/TASKS.md') -match '^- \[x\]').Count }
function IsClean { -not (git status --short) }
function WaitActive { param([bool]$Want) for ($i = 0; $i -lt 60; $i++) { if (((Lib (Join-Path $PWD 'loopster') 'loop_runner_active') -eq 'True') -eq $Want) { return $true }; Start-Sleep -Milliseconds 500 }; return $false }
# the runner has started a step: a stop flag or a second runner that lands before the first step tests nothing (CI race)
function LogLines { if (Test-Path -LiteralPath loopster/loopster.log) { @(Get-Content -LiteralPath loopster/loopster.log).Count } else { 0 } }
function WaitIteration { param([int]$From) for ($i = 0; $i -lt 80; $i++) { if (@(Get-Content -LiteralPath loopster/loopster.log -ErrorAction SilentlyContinue | Select-Object -Skip $From | Where-Object { $_ -match '--- iteration ' }).Count) { return $true }; Start-Sleep -Milliseconds 250 }; return $false }

$App = Join-Path $T 'a/app'
try {
  switch ($Section) {
  'install' {
    # 1. install refuses a non-repo, installs into a repo, is idempotent
    New-Item -ItemType Directory -Path (Join-Path $T 'nogit') | Out-Null
    NewRepo $App
    Check '1 install.ps1 refuses a directory that is not a git repo' { (Invoke-KitScript (Join-Path $Here 'install.ps1') (Join-Path $T 'nogit')).Code -ne 0 }
    Check '1 install.ps1 into a repo' { (Invoke-KitScript (Join-Path $Here 'install.ps1') $App).Code -eq 0 }
    $script:ev = $null
    Check '1 install.ps1 is idempotent' { $script:ev = Invoke-KitScript (Join-Path $Here 'install.ps1') $App; $script:ev.Out -match 'already up to date' } {
        "install rc=$($script:ev.Code) output:"; $script:ev.Out; 'git status --short:'; git -C $App status --short; 'git log:'; git -C $App log --format='%h %s' -3
        'HEAD changes:'; git -C $App show --stat --format= HEAD; 'git config core.*:'; git -C $App config --get-regexp '^core\.' }
    # Git for Windows sets core.filemode=false: `git commit -- <paths>` re-read the work tree and dropped the +x that
    # update-index gave the scripts, so HEAD kept 100644, the index 100755, and a second install failed to commit
    Check '1 install commits the scripts executable (100755 in HEAD, also with core.filemode=false)' {
        (git -C $App ls-tree HEAD loopster/runner.sh loopster/status.py) -match '^100755 ' -and -not (git -C $App diff --cached --name-only) } {
        'ls-tree HEAD:'; git -C $App ls-tree HEAD loopster/runner.sh loopster/status.py; 'ls-files -s:'; git -C $App ls-files -s loopster/runner.sh loopster/status.py; 'staged:'; git -C $App diff --cached --name-status }
    Check '1 rules start with project specifics pending' { (Get-Content -Raw (Join-Path $App 'loopster/RULES.md')) -match 'PROJECT-SPECIFICS-PENDING' }

    # 1b. controls.py, KIT_VERSION and the ps1 set installed and committed; overlay and queue folders ignored;
    # start.ps1 -Controls lists the keys with their source.
    Set-Location $App
    $vf = if ([System.IO.File]::Exists((Join-Path $Kit 'VERSION'))) { Join-Path $Kit 'VERSION' } else { Join-Path $Kit '../VERSION' }
    $kv = (Get-Content -Raw $vf).Trim()
    Check '1b install ships controls.py, KIT_VERSION and the ps1 runner, committed' {
        git ls-files --error-unmatch loopster/controls.py loopster/KIT_VERSION loopster/runner.ps1 loopster/lib.ps1 loopster/start.ps1 *> $null
        ($LASTEXITCODE -eq 0) -and ((Get-Content -Raw loopster/KIT_VERSION).Trim() -eq $kv) -and (IsClean)
    } {
        "VERSION '$kv' KIT_VERSION '$((Get-Content -Raw loopster/KIT_VERSION -ErrorAction SilentlyContinue))'"; 'ls-files loopster/:'; git ls-files loopster/ | Select-Object -First 30
        'git status --short:'; git status --short; 'git diff --stat:'; git diff --stat }
    Check '1b install ships the agent adapters (loopster/engine/agents/), committed, cli.py runs and leaves the tree clean' {
        git ls-files --error-unmatch loopster/engine/agents/__init__.py loopster/engine/agents/base.py loopster/engine/agents/claude.py loopster/engine/agents/cli.py loopster/engine/agents/codex.py loopster/engine/agents/gemini.py loopster/engine/agents/qwen.py loopster/engine/agents/custom.py loopster/engine/fallback.py loopster/engine/notify.py *> $null
        $ok = $LASTEXITCODE -eq 0
        $j = (& $Python loopster/engine/agents/cli.py rung codex:gpt-6.2-sol-high --json | Out-String) | ConvertFrom-Json
        $ok -and ($j.agent -eq 'codex') -and ($j.model -eq 'gpt-6.2-sol') -and ($j.effort -eq 'high') -and (IsClean)
    } { 'git status --short:'; git status --short; git ls-files loopster/engine }
    Check '1b install ignores the overlay and the queue folders' {
        git check-ignore -q loopster/.state/controls.json; $a = $LASTEXITCODE; git check-ignore -q loopster/queue/held/x.md; ($a -eq 0) -and ($LASTEXITCODE -eq 0)
    }
    $env:PAUSE_SECONDS = $null; $c = (Invoke-KitScript loopster/start.ps1 -Controls).Out; $env:PAUSE_SECONDS = '0'
    Check '1b start.ps1 -Controls lists the keys with source default' { ($c -match '(?m)^MAX_ITERATIONS +default ') -and ($c -match '(?m)^PAUSE_SECONDS +default ') }

    # 1c. kit 4.13 (CAPACITY.md 5.7; the twin of selftest.sh 1c): the gate for heavy jobs; a project's own is kept once, committed
    Check '1c install ships heavy.sh and heavy.ps1, committed' {
        git ls-files --error-unmatch loopster/heavy.sh loopster/heavy.ps1 *> $null; ($LASTEXITCODE -eq 0) -and -not (Test-Path 'loopster/heavy.project.*') }
    $O = Join-Path $T 'own/app'; NewRepo $O; [void](Invoke-KitScript (Join-Path $Here 'install.ps1') $O); Set-Location $O
    git rm -q --cached loopster/heavy.sh loopster/heavy.ps1; git commit -qm untrack; Add-Content -LiteralPath .git/info/exclude -Value 'loopster/heavy.sh', 'loopster/heavy.ps1'
    function OwnPut { param([string]$Text) foreach ($x in 'sh', 'ps1') { [System.IO.File]::WriteAllText((Join-Path $O "loopster/heavy.$x"), "# own $x $Text`n") }; $script:ev = Invoke-KitScript (Join-Path $Here 'install.ps1') $O }
    function OwnOk { param([string]$Base, [string]$Text) # both kept under <Base>.<ext>, committed and named; the kit's files in place; clean tree
        foreach ($x in 'sh', 'ps1') {
            git ls-files --error-unmatch "loopster/$Base.$x" "loopster/heavy.$x" *> $null
            if ($LASTEXITCODE -ne 0 -or (Get-Content -Raw "loopster/$Base.$x") -cne "# own $x $Text`n" -or (Get-Content -Raw "loopster/heavy.$x") -cnotmatch '(?m)^# Loopster kit file: heavy' -or
                -not $script:ev.Out.Contains("kept your own loopster/heavy.$x as loopster/$Base.$x; Loopster's heavy.$x replaces it (same command form)")) { return $false }
        }
        return (IsClean)
    }
    $own = { $script:ev.Out; git status --short; Get-ChildItem loopster -Name -Filter 'heavy*' }
    OwnPut 'one'; Check "1c install keeps a project's own heavy.sh and heavy.ps1 (never tracked) and says so" { OwnOk 'heavy.project' 'one' } $own
    $script:ev = Invoke-KitScript (Join-Path $Here 'install.ps1') $O
    Check '1c a second install changes nothing' { $script:ev.Out.Contains('already up to date') -and -not $script:ev.Out.Contains('kept your own') -and @(Get-ChildItem loopster -Filter 'heavy.*').Count -eq 4 } $own
    OwnPut 'two'; Check '1c another own gate becomes heavy.project.2' { OwnOk 'heavy.project.2' 'two' } $own
    OwnPut 'one'; Check '1c an identical copy is not made twice' { (OwnOk 'heavy.project' 'one') -and -not (Test-Path 'loopster/heavy.project.3.*') } $own

    # 1d. CAPACITY.md 9: the upgrade from a Loopster without automatic steps says so once, not to a project with its own number
    $autoSays = 'Steps that do not depend on each other now run side by side when this computer has room. To keep one at a time: python3 loopster/controls.py set LOOPSTER_PARALLEL 1'; $envPar = $env:LOOPSTER_PARALLEL
    function AutoUp { param([string]$Number) # the installed copy becomes an older one, then an upgrade and one more install
        $c = Join-Path $O 'loopster/controls.py'
        [System.IO.File]::WriteAllText($c, [System.IO.File]::ReadAllText($c).Replace('"auto_int"', '"int"')); git commit -qam older
        if ($Number) { Add-Content -LiteralPath loopster/models.conf -Value "LOOPSTER_PARALLEL=$Number"; git commit -qam number }
        Remove-Item Env:LOOPSTER_PARALLEL -ErrorAction SilentlyContinue
        $script:autoOut = @(foreach ($i in 1, 2) { (Invoke-KitScript (Join-Path $Here 'install.ps1') $O).Out })
    }
    $autoShow = { $script:autoOut }
    AutoUp; Check '1d the upgrade to automatic steps says so once' { $script:autoOut[0].Contains($autoSays) -and -not $script:autoOut[1].Contains('side by side') } $autoShow
    AutoUp '2'; Check '1d a project with its own number hears nothing and keeps it' { -not "$($script:autoOut)".Contains('side by side') -and (& $Python loopster/controls.py get LOOPSTER_PARALLEL) -eq '2' } $autoShow
    if ($envPar) { $env:LOOPSTER_PARALLEL = $envPar }
    Set-Location $App

    # 4. platform segregation: same folder name, different paths -> different runners
    $B = Join-Path $T 'b/app'; NewRepo $B; [void](Invoke-KitScript (Join-Path $Here 'install.ps1') $B)
    $na = Lib (Join-Path $App 'loopster') 'runner_name'; $nb = Lib (Join-Path $B 'loopster') 'runner_name'
    Check "4 same folder name, different paths: different runner names ($na / $nb)" { $na -and $nb -and ($na -ne $nb) -and ($na -match '^loopster-app-[0-9a-f]{6}$') }

    # 5cfg. kit 4.0 machine config: parsed, never run; the environment wins over the file
    $cfg = Join-Path $T 'config.env'; $pw = Join-Path $T 'pwned'
    [System.IO.File]::WriteAllText($cfg, "# comment`nLOOPSTER_SELFTEST_A=`$(New-Item '$pw')`nLOOPSTER_SELFTEST_B=`"file b`"`nLOOPSTER_SELFTEST_C=file`n")
    $env:LOOPSTER_CONFIG = $cfg; $env:LOOPSTER_SELFTEST_C = 'env'
    $v = Lib (Join-Path $App 'loopster') "(loop_config_get LOOPSTER_SELFTEST_A) + '|' + (loop_config_get LOOPSTER_SELFTEST_B) + '|' + (loop_config_get LOOPSTER_SELFTEST_C) + '|' + (loop_config_get LOOPSTER_SELFTEST_D dflt)"
    $env:LOOPSTER_CONFIG = $fixed.LOOPSTER_CONFIG; $env:LOOPSTER_SELFTEST_C = $null
    Check "5cfg config values are read as text, quotes stripped, env wins, default last ($v)" { $v -ceq "`$(New-Item '$pw')|file b|env|dflt" }
    Check '5cfg nothing in the config file was run' { -not (Test-Path -LiteralPath $pw) }
    # 5ren. 4.9 settings rename (RENAME.md 4-5): an old LOOP_* name still works until 5.0 (old only, new only, both:
    # new wins, unset) in the environment, config.env and models.conf; workers get the old names too. names: old
    $ren = @()
    foreach ($case in @(@{ LOOP_SELFTEST_E = 'old' }, @{ LOOPSTER_SELFTEST_E = 'new' }, @{ LOOP_SELFTEST_E = 'old'; LOOPSTER_SELFTEST_E = 'new' }, @{})) {
        foreach ($k in $case.Keys) { [Environment]::SetEnvironmentVariable($k, $case[$k]) }
        $ren += Lib (Join-Path $App 'loopster') "'' + `$env:LOOPSTER_SELFTEST_E + '|' + (loop_config_get LOOPSTER_SELFTEST_E none)"
        foreach ($k in 'LOOP_SELFTEST_E', 'LOOPSTER_SELFTEST_E') { [Environment]::SetEnvironmentVariable($k, $null) }
    }
    Check "5ren environment: old only / new only / both (new wins) / unset ($($ren -join ' '))" { ($ren -join ' ') -ceq 'old|old new|new new|new |none' }
    $ren = @()
    foreach ($text in "LOOP_SELFTEST_F=old`n", "LOOPSTER_SELFTEST_F=new`n", "LOOPSTER_SELFTEST_F=new`nLOOP_SELFTEST_F=old`n", "# none`n") {
        [System.IO.File]::WriteAllText($cfg, $text); $env:LOOPSTER_CONFIG = $cfg
        $ren += Lib (Join-Path $App 'loopster') "loop_config_get LOOPSTER_SELFTEST_F none"
    }
    $env:LOOPSTER_CONFIG = $fixed.LOOPSTER_CONFIG
    Check "5ren config.env: old only / new only / both (new wins) / unset ($($ren -join ' '))" { ($ren -join ' ') -ceq 'old new new none' }
    $mc = Join-Path $T 'ren-models.conf'; $ren = @()
    foreach ($text in "LOOP_SELFTEST_M=4`n", "export LOOPSTER_SELFTEST_M=5`n", "LOOPSTER_SELFTEST_M=5`nLOOP_SELFTEST_M=4`n", "# none`n") {
        [System.IO.File]::WriteAllText($mc, $text)
        $ren += Lib (Join-Path $App 'loopster') "`$m = Read-ModelsConf '$mc' @('LOOPSTER_SELFTEST_M'); if (`$m.Contains('LOOPSTER_SELFTEST_M')) { `$m['LOOPSTER_SELFTEST_M'] } else { 'unset' }"
    }
    Check "5ren models.conf: old only / new only / both (new wins) / unset ($($ren -join ' '))" { ($ren -join ' ') -ceq '4 5 5 unset' }
    $v = Lib (Join-Path $App 'loopster') "`$o = Get-LoopsterOldEnv ([ordered]@{ LOOPSTER_STEP_ID = 'S001'; LOOPSTER_HOME = '/kh'; OTHER = '1' }); ((@(`$o.Keys) | ForEach-Object { `$_ + '=' + `$o[`$_] }) -join ' ') + ' ' + (Get-LoopsterSettingNew LOOP_ENV_FAULT) + ' ' + [string](Get-LoopsterSettingNew SOFT_LIMIT)"
    Check "5ren workers get the old names too; the rule and its exceptions ($v)" { $v -ceq 'LOOP_STEP_ID=S001 LOOP_KIT_HOME=/kh LOOPSTER_ENV_FAULT' }
  }
  'migrate' {
    # RENAME.md 6.1: a scratch 4.8 platform (old folder, file names, .gitignore/.gitattributes lines, setting keys,
    # an archive, a queued program with a brief, metrics, .state, the 4.x autostart task) moves to loopster/.  names: old
    $env:LOOPSTER_SCHTASKS_FAKE = Join-Path $T 'tasks'
    function Mk48 { param([string]$Dir)
        NewRepo $Dir; [void](Invoke-KitScript (Join-Path $Here 'install.ps1') $Dir); Set-Location $Dir
        foreach ($d in 'archive/old-prog', 'briefs', 'knowledge', 'queue', '.state') { New-Item -ItemType Directory -Force -Path "loopster/$d" | Out-Null }
        Set-Content -LiteralPath loopster/archive/old-prog/TASKS.md -Value '# archived program'
        Set-Content -LiteralPath loopster/briefs/next.md -Value '# brief'; Set-Content -LiteralPath loopster/knowledge/facts.md -Value '# facts'
        Set-Content -LiteralPath loopster/queue/001-next.md -Value '# queued'; Set-Content -LiteralPath loopster/metrics.jsonl -Value '{"n": 1}'
        Set-Content -LiteralPath loopster/.state/attempts -Value 'S001=1'
        Add-Content -LiteralPath loopster/models.conf -Value "LOOP_TZ=UTC`nLOOP_TESTS=fast  # a comment"  # names: old
        Set-Content -LiteralPath loopster/loopster.log -Value 'old log line'
        git add loopster *> $null; git commit -qm 'test: platform files'
        git mv loopster loop  # names: old
        foreach ($p in 'runner.sh:run_loop.sh', 'runner.ps1:run_loop.ps1', 'guard.ps1:loop_guard.ps1', 'os_compat.py:loop_os.py') { $a, $b = $p -split ':'; git mv "loop/$a" "loop/$b" }  # names: old
        Move-Item loop/loopster.log loop/loop.log; Set-Content -LiteralPath loop/KIT_VERSION -Value '4.8.0'  # names: old
        $gi = (Get-Content -Raw .gitignore) -replace '(?m)^/loopster/', '/loop/' -replace '(?m)^# --- Loopster runtime files ---', '# --- autonomous loop runtime files ---'  # names: old
        [System.IO.File]::WriteAllText((Join-Path $Dir '.gitignore'), $gi)
        $ga = (Get-Content -Raw .gitattributes) -replace '(?m)^loopster/\*\* text eol=lf', 'loop/** text eol=lf'  # names: old
        [System.IO.File]::WriteAllText((Join-Path $Dir '.gitattributes'), $ga)
        git add -A . *> $null; git commit -qm 'test: a 4.8 platform'
        git branch loop/parked/S002  # names: old
    }
    $M = Join-Path $T 'mig/app'; Mk48 $M
    $rn = (Lib (Join-Path $M 'loop') 'runner_name').Trim()  # names: old
    $oldTask = 'loop-' + $rn.Substring('loopster-'.Length)  # names: old
    New-Item -ItemType Directory -Force -Path $env:LOOPSTER_SCHTASKS_FAKE | Out-Null
    Set-Content -LiteralPath (Join-Path $env:LOOPSTER_SCHTASKS_FAKE "$oldTask.json") -Value (@{ Name = $oldTask; Path = '\loop-kit\'; Description = $M; Execute = 'pwsh'; Arguments = "-File $M/loop/watchdog.ps1"; WorkingDirectory = $M; Triggers = @('logon:PT1M', 'repeat:PT5M') } | ConvertTo-Json)  # names: old
    Check 'mig fixture: a 4.8 platform (loop/, run_loop.ps1, the 4.x task)' { (Test-Path loop/run_loop.ps1) -and -not (Test-Path loopster) -and (IsClean) }  # names: old
    if (-not $IsWindows -and (Get-Command flock -ErrorAction SilentlyContinue)) {
        $o = & flock -n loop/.lock $Pwsh -NoProfile -File (Join-Path $Here 'install.ps1') $M 2>&1 | Out-String; $rc = $LASTEXITCODE  # names: old
        Check "mig refuses while the runner holds the lock: exit 4, nothing moved (rc=$rc)" { $rc -eq 4 -and $o -match 'stop the runner first' -and -not (Test-Path loopster) } { $o }
    }
    $head0 = (git rev-parse HEAD).Trim()
    $script:ev = Invoke-KitScript (Join-Path $Here 'install.ps1') $M
    Check "mig install exits 0, one commit 'chore(loopster): move loop/ to loopster/'" { $script:ev.Code -eq 0 -and (git rev-parse HEAD~1).Trim() -eq $head0 -and (git log -1 --format=%s).Trim() -eq 'chore(loopster): move loop/ to loopster/' } { $script:ev.Out; git status --short; git log --format='%h %s' -3 }  # names: old
    Check 'mig loop is a link to loopster (junction on Windows), untracked; the tree is clean' { ([System.IO.DirectoryInfo]::new((Join-Path $M 'loop'))).LinkTarget -and -not (git ls-files loop) -and (IsClean) } { git status --short }  # names: old
    Check 'mig content kept, renames in the commit, .state, queue, metrics arrived' {
        (Get-Content -Raw loopster/archive/old-prog/TASKS.md).Trim() -eq '# archived program' -and (Get-Content -Raw loopster/queue/001-next.md).Trim() -eq '# queued' -and
        (Test-Path loopster/.state/attempts) -and (Test-Path loopster/metrics.jsonl) -and (Test-Path loopster/briefs/next.md) -and
        ((git diff --name-status -M HEAD~1 HEAD) -match '^R100\s+loop/archive/old-prog/TASKS.md') } { git diff --name-status -M HEAD~1 HEAD | Select-Object -First 20 }  # names: old
    Check 'mig old kit files gone, new ones in place and executable in HEAD, loop.log renamed' {
        -not (Test-Path loopster/run_loop.ps1) -and -not (Test-Path loopster/loop_os.py) -and (Test-Path loopster/runner.ps1) -and
        ((git ls-tree HEAD loopster/runner.sh) -match '^100755 ') -and -not (Test-Path loopster/loop.log) -and ((Get-Content -Raw loopster/loopster.log) -match 'old log line') }  # names: old
    Check 'mig .gitignore, .gitattributes and setting keys rewritten' {
        $g = @(Get-Content .gitignore); $m = @(Get-Content loopster/models.conf)
        ($g -ccontains '/loopster/.state/') -and ($g -ccontains '/loop') -and -not ($g -match '^/loop/') -and (@(Get-Content .gitattributes) -ccontains 'loopster/** text eol=lf') -and
        ($m -ccontains 'LOOPSTER_TZ=UTC') -and ($m -ccontains 'LOOPSTER_TESTS=fast  # a comment') -and -not ($m -match '^LOOP_') } { Get-Content .gitignore; Get-Content loopster/models.conf | Select-Object -Last 3 }  # names: old
    Check 'mig parked branch renamed' { (git branch --list 'loopster/parked/S002') -and -not (git branch --list 'loop/parked/S002') }  # names: old
    Check 'mig the 4.x task replaced by the new one' { -not (Test-Path (Join-Path $env:LOOPSTER_SCHTASKS_FAKE "$oldTask.json")) -and (Test-Path (Join-Path $env:LOOPSTER_SCHTASKS_FAKE "$rn.json")) } { Get-ChildItem $env:LOOPSTER_SCHTASKS_FAKE }
    $head1 = (git rev-parse HEAD).Trim()
    $script:ev = Invoke-KitScript (Join-Path $Here 'install.ps1') $M
    Check 'mig a second install is a no-op' { $script:ev.Code -eq 0 -and $script:ev.Out -match 'already up to date' -and (git rev-parse HEAD).Trim() -eq $head1 -and $script:ev.Out -notmatch 'migration:' } { $script:ev.Out }
    Check 'mig lib.ps1 through the old link uses the real folder' { (Lib (Join-Path $M 'loop') '$script:LOOPSTER_DIR').Trim() -eq (Join-Path $M 'loopster') }  # names: old
    $I = Join-Path $T 'mig2/app'; Mk48 $I
    & $Python -B (Join-Path $Kit 'engine/migrate.py') pre --repo $I *> $null
    Check 'mig interrupted after the move: loopster/ there, no link, nothing committed' { (Test-Path loopster) -and -not (Test-Path loop) -and (git log -1 --format=%s).Trim() -eq 'test: a 4.8 platform' }  # names: old
    $script:ev = Invoke-KitScript (Join-Path $Here 'install.ps1') $I
    Check 'mig resumes: one move commit, link, clean tree' { $script:ev.Code -eq 0 -and (git log -1 --format=%s).Trim() -eq 'chore(loopster): move loop/ to loopster/' -and ([System.IO.DirectoryInfo]::new((Join-Path $I 'loop'))).LinkTarget -and (IsClean) } { $script:ev.Out; git status --short }  # names: old
    Remove-Item Env:LOOPSTER_SCHTASKS_FAKE
  }
  'programs' {
    BaseRepo
    # 2. validation, S000 insertion, queueing, running, archive, push guard
    [System.IO.File]::WriteAllText((Join-Path $T 'bad.md'), "## Context loading`n- [ ] **S001** no verify clause`n")
    Check '2 new_program.ps1 rejects a step without Verify' { (Invoke-KitScript loopster/new_program.ps1 bad (Join-Path $T 'bad.md') -NoStart).Code -ne 0 }
    Program alpha '- format: `- [ ] **S000** {rung:opus-medium} What to do. Verify: true`'; Program beta
    Check '2 new_program.ps1 installs the first program' { (Invoke-KitScript loopster/new_program.ps1 alpha (Join-Path $T 'alpha.md') -NoStart).Code -eq 0 }
    Check '2 first program gets S000, even with a step-format example in its header' { (Get-Content loopster/TASKS.md) -match '^- \[ \] \*\*S000\*\*' }
    Check '2 second program is queued' { (Invoke-KitScript loopster/new_program.ps1 beta (Join-Path $T 'beta.md') -NoStart).Out -match 'queued' }
    $r = Invoke-KitScript loopster/runner.ps1
    Check "2 runner exits 0 when everything is done (rc=$($r.Code))" { $r.Code -eq 0 }
    Check '2 both programs archived' { @(Get-ChildItem loopster/archive -Directory).Count -eq 2 }
    Check '2 queued program started automatically' { (Get-Content -Raw loopster/loopster.log) -match 'started program beta' }
    Check '2 push was refused while the loop ran' { $l = Get-Content -Raw $env:FAKE_LOG; ($l -match 'push_rc=[1-9]') -and ($l -notmatch 'push_rc=0') }
    Check '2 push setting restored after the run' { -not (git config --get remote.origin.pushurl) }
    Check '2 working tree clean after the run' { IsClean }

  }
  'runner' {
    BaseRepo -Ready
    # 3. one runner per repo (exit 5), waitpid, escalation, safety cap, soft limit, graceful stop
    Program gamma; [void](Invoke-KitScript loopster/new_program.ps1 gamma (Join-Path $T 'gamma.md') -NoStart)
    $n0 = LogLines
    $env:FAKE_SLEEP = '4'; [void](DetachRunner); $env:FAKE_SLEEP = $null
    [void](WaitActive $true); [void](WaitIteration $n0)
    Check '3 a second runner in the same repo is refused (exit 5)' { $script:ev = Invoke-KitScript loopster/runner.ps1; $script:ev.Code -eq 5 } {
        "second runner rc=$($script:ev.Code) output:"; $script:ev.Out; "first runner active: $(Lib (Join-Path $PWD 'loopster') 'loop_runner_active')"; LogTail; 'runner.log tail:'; Get-Content -LiteralPath loopster/runner.log -ErrorAction SilentlyContinue | Select-Object -Last 10 }
    Check '3 waitpid.ps1 sees the runner finish' { (Invoke-KitScript loopster/waitpid.ps1 runner 90).Code -eq 0 }
    Program esc; [void](Invoke-KitScript loopster/new_program.ps1 esc (Join-Path $T 'esc.md') -NoStart)
    Set-Content -LiteralPath $env:FAKE_LOG -Value $null
    $env:FAKE_ONCE = Join-Path $T 'esc-once'; $r = Invoke-KitScript loopster/runner.ps1; $env:FAKE_ONCE = $null
    Check "3 a handoff escalates the next attempt one rung, the program finishes (rc=$($r.Code))" {
        $m = @(Get-Content $env:FAKE_LOG | Where-Object { $_ })
        ($r.Code -eq 0) -and ((Get-Content -Raw loopster/loopster.log) -match 'not finished on \S+; next attempt escalates to') -and ($m.Count -ge 2) -and (($m[0] -replace 'push_rc=\d+ ') -ne ($m[1] -replace 'push_rc=\d+ '))
    }
    # kit 4.5: each attempt record says why it ended (`end`) and where the next attempt escalates (`escalate_to`)
    function ArchRows { param([string]$Name) $d = @(Get-ChildItem loopster/archive -Directory -Filter "*-$Name")[0].FullName
        @(Get-Content (Join-Path $d 'metrics.jsonl') | Where-Object { $_ } | ForEach-Object { $_ | ConvertFrom-Json } | Where-Object { -not ($_.PSObject.Properties.Name -contains 'kind') -and $_.step -ceq 'S001' }) }
    Check '3 attempt end: S001 with no commit ends no-progress with its escalation target, then ticked' {
        $x = ArchRows esc; (($x.end -join ' ') -ceq 'no-progress ticked') -and $x[0].escalate_to -and -not ($x[1].PSObject.Properties.Name -contains 'escalate_to') } { ArchRows esc | ConvertTo-Json -Compress }
    Check '3 Live screen: no partial messages by default (LOOPSTER_LIVE_PARTIAL=off) (4.5 S009e)' {
        $m = @(Get-Content $env:FAKE_LOG | Where-Object { $_ }); ($m.Count -ge 2) -and -not ($m -match 'partial=1') } { Get-Content $env:FAKE_LOG }
    Program esc2; [void](Invoke-KitScript loopster/new_program.ps1 esc2 (Join-Path $T 'esc.md') -NoStart)
    Set-Content -LiteralPath $env:FAKE_LOG -Value $null
    $env:FAKE_ONCE = Join-Path $T 'esc2-once'; $env:FAKE_ONCE_STATUS = 'FAILED'; $env:LOOPSTER_LIVE_PARTIAL = 'on'
    $r = Invoke-KitScript loopster/runner.ps1; $env:FAKE_ONCE = $null; $env:FAKE_ONCE_STATUS = $null; $env:LOOPSTER_LIVE_PARTIAL = $null
    Check '3 Live screen: LOOPSTER_LIVE_PARTIAL=on adds --include-partial-messages to every attempt (4.5 S009e)' {
        $m = @(Get-Content $env:FAKE_LOG | Where-Object { $_ }); ($m.Count -ge 2) -and (@($m -match 'partial=1').Count -eq $m.Count) } { Get-Content $env:FAKE_LOG }
    Check "3 attempt end: S001 with a committed FAILED entry ends failed and escalates (rc=$($r.Code))" {
        $x = ArchRows esc2; ($r.Code -eq 0) -and (($x.outcome -join ' ') -ceq 'handoff done') -and (($x.end -join ' ') -ceq 'failed ticked') -and $x[0].escalate_to -and
        -not ($x[0].PSObject.Properties.Name -contains 'entry_status') } { ArchRows esc2 | ConvertTo-Json -Compress; LogTail }
  }
  'limits' {
    BaseRepo -Ready
    # 3. safety cap, soft limit
    Program slow; [void](Invoke-KitScript loopster/new_program.ps1 slow (Join-Path $T 'slow.md') -NoStart)
    $env:LOOPSTER_CLAUDE_BIN = Join-Path $T 'bin/slow_claude.py'; $env:ITERATION_TIMEOUT = '2s'; $env:STALL_LIMIT = '1'; $env:MAX_ITERATIONS = '2'
    [void](Invoke-KitScript loopster/runner.ps1)
    $env:LOOPSTER_CLAUDE_BIN = $fixed.LOOPSTER_CLAUDE_BIN; $env:ITERATION_TIMEOUT = $null; $env:STALL_LIMIT = $null; $env:MAX_ITERATIONS = $null
    Check '3 a session over the safety cap is killed' { (Get-Content -Raw loopster/loopster.log) -match 'hit the 2s limit' }
    # leave the slow program behind: archive it by finishing its steps with the normal stand-in
    [void](Invoke-KitScript loopster/runner.ps1)
    Check '3 the killed attempt ends safety-cap in its metrics record (kit 4.5 end)' {
        $d = @(Get-ChildItem loopster/archive -Directory -Filter '*-slow')[0].FullName
        @(Get-Content (Join-Path $d 'metrics.jsonl') | Where-Object { $_ } | ForEach-Object { $_ | ConvertFrom-Json } | Where-Object { $_.outcome -ceq 'killed' -and $_.end -ceq 'safety-cap' }).Count -ge 1 }
    Program soft; [void](Invoke-KitScript loopster/new_program.ps1 soft (Join-Path $T 'soft.md') -NoStart)
    $env:FAKE_SLEEP = '3'; $env:SOFT_LIMIT = '1s'; $env:ITERATION_TIMEOUT = '60s'
    $r = Invoke-KitScript loopster/runner.ps1
    $env:FAKE_SLEEP = $null; $env:SOFT_LIMIT = $null; $env:ITERATION_TIMEOUT = $null
    $log = Get-Content -Raw loopster/loopster.log
    Check "3 a session past the soft limit is not killed and finishes (rc=$($r.Code))" { ($r.Code -eq 0) -and ($log -match 'still running after 1s; letting it finish') -and ($log -notmatch 'hit the 60s limit') }
    Check '3 every finished step logs progress with a percentage' { $log -match 'step done: S00[12] \[soft\] .* [0-9]+/[0-9]+ steps \([0-9]+%\)' }
  }
  'fullcap' {
    $env:LOOPSTER_PARALLEL = '1'   # file order on the main tree (4.13: the default is auto)
    # kit 4.12.1 (S003, FULL-TEST-CAP.md 7; the twin of selftest.sh section fullcap): an attempt whose
    # tests level is full gets LOOPSTER_FULL_TEST_TIMEOUT as its safety cap (only when longer than ITERATION_TIMEOUT);
    # the relative cap leaves it alone; every other attempt keeps ITERATION_TIMEOUT. Values: ITERATION_TIMEOUT=2s,
    # LOOPSTER_FULL_TEST_TIMEOUT=10s. The stand-in sleeps FC_SLEEP s on the first attempt of each step only (a retry
    # after a kill finishes at once), records "<id> <n> <level> <cap line>", then finishes the step (serial: the normal
    # stand-in; parallel: a commit and the handoff file).
    BaseRepo -Ready
    @'
import json, os, re, runpy, subprocess, sys, time
DN = subprocess.DEVNULL
d = os.environ["FC_DIR"]
par = os.environ.get("LOOPSTER_PARALLEL_WORKER") == "1"
if par:
    sid = os.environ["LOOPSTER_STEP_ID"]
else:
    sid = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]*)\*\*", open(os.path.join("loopster", "TASKS.md"), encoding="utf-8").read()).group(1)
nf = os.path.join(d, "n-" + sid)
n = (int(open(nf).read()) if os.path.exists(nf) else 0) + 1
open(nf, "w").write(str(n))
cap = ""
if par:
    wd = os.path.join(os.environ["LOOPSTER_WORKTREE"], "..", "..", ".state", "workers")
    for w in os.listdir(wd):
        fp = os.path.join(wd, w)
        if not re.fullmatch(r"w[0-9]+", w): continue
        ls = open(fp, encoding="utf-8").read().splitlines()
        if "step=" + sid in ls: cap = ([x for x in ls if x.startswith("cap=")] or [""])[0]
else:
    cap = ([x for x in open(os.path.join("loopster", ".state", "current"), encoding="utf-8").read().splitlines() if x.startswith("cap=")] or [""])[0]
with open(os.path.join(d, "args"), "a", encoding="utf-8", newline="\n") as f:
    f.write("%s %d %s %s\n" % (sid, n, os.environ.get("LOOPSTER_TESTS_LEVEL", ""), cap))
if n == 1:
    time.sleep(float(os.environ.get("FC_SLEEP") or 0))
if not par:
    sys.argv = [os.environ["FC_FAKE"]] + sys.argv[1:]
    runpy.run_path(os.environ["FC_FAKE"], run_name="__main__"); sys.exit(0)
if sys.stdin is not None and not sys.stdin.isatty():
    sys.stdin.read()
open("out-%s.txt" % sid, "w").write(sid + "\n")
subprocess.run(["git", "add", "out-%s.txt" % sid], stdout=DN, check=True)
subprocess.run(["git", "commit", "-qm", "feat: %s [%s]" % (sid, sid)], stdout=DN, check=True)
os.makedirs(os.path.join("loopster", ".state", "handoff"), exist_ok=True)
with open(os.path.join("loopster", ".state", "handoff", sid + ".md"), "w", encoding="utf-8", newline="\n") as f:
    f.write("status: DONE\nmarker: STEP_DONE %s\n--- progress\n### %s — DONE — 2026-12-13 10:12 UTC\n- Did: out-%s.txt\n- Verified: true\n- Commit: see git log\n- Handoff: none\n" % (sid, sid, sid))
print(json.dumps({"type": "system", "subtype": "init", "session_id": "sess-fc"}))
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "result": "STEP_DONE %s" % sid,
                  "session_id": "sess-fc", "total_cost_usd": 0.01, "usage": {"input_tokens": 1, "output_tokens": 2}}))
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/fc_claude.py') -Encoding utf8NoBOM
    $md = [char]0xB7
    $script:fcLog = ''
    function FcRun { # <name> <step lines> <env hashtable>: program <name> with these steps, the runner with the stand-in
        param([string]$Name, [string]$Steps, [hashtable]$Vars)
        $fd = Join-Path $T "$Name.fc"; New-Item -ItemType Directory -Path $fd -Force | Out-Null
        [System.IO.File]::WriteAllText((Join-Path $T "$Name.md"), "# Loop tasks - $Name`n`n## Context loading`n- none`n`n## T1`n`n$Steps`n")
        [void](Invoke-KitScript loopster/new_program.ps1 $Name (Join-Path $T "$Name.md") -NoStart)
        $n0 = LogLines
        $e = @{ LOOPSTER_CLAUDE_BIN = (Join-Path $T 'bin/fc_claude.py'); FC_FAKE = (Join-Path $T 'bin/fake_claude.py'); FC_DIR = $fd; FC_SLEEP = '5'
            LOOPSTER_TESTS = 'changed'; ITERATION_TIMEOUT = '2s' }
        foreach ($k in $Vars.Keys) { $e[$k] = $Vars[$k] }
        foreach ($k in $e.Keys) { [Environment]::SetEnvironmentVariable($k, $e[$k]) }
        $r = Invoke-KitScript loopster/runner.ps1
        foreach ($k in $e.Keys) { [Environment]::SetEnvironmentVariable($k, $null) }
        $env:LOOPSTER_CLAUDE_BIN = $fixed.LOOPSTER_CLAUDE_BIN
        $script:fcLog = (@(Get-Content -LiteralPath loopster/loopster.log | Select-Object -Skip $n0) -join "`n")
        return $r.Code
    }
    function FcArgs { param([string]$Name) @(Get-Content -LiteralPath (Join-Path $T "$Name.fc/args") -ErrorAction SilentlyContinue | Where-Object { $_ }) }
    # 1. a {tests:full} step runs past ITERATION_TIMEOUT and finishes under the full-test cap
    $rc = FcRun fc1 '- [ ] **S001** {rung:opus-high tests:full} Full test. Verify: true' @{ LOOPSTER_FULL_TEST_TIMEOUT = '10s' }
    $l = $script:fcLog
    Check "fullcap: a full-test step runs past the 2s cap and finishes under its 10s cap, one attempt, cap=10s in the state file (rc=$rc)" {
        ($rc -eq 0) -and $l.Contains('full-test step S001: safety cap 10s (LOOPSTER_FULL_TEST_TIMEOUT)') -and -not $l.Contains('hit the') -and ((FcArgs fc1) -join '|') -ceq 'S001 1 full cap=10s'
    } { $l; FcArgs fc1 }
    Check 'fullcap: the start line names the full-test cap' { $l.Contains('safety cap=2s, full-test cap=10s') } { $l }
    # 2. an ordinary step keeps ITERATION_TIMEOUT: killed at 2s, the kill line unchanged, then done on the retry
    $rc = FcRun fc2 '- [ ] **S001** {rung:opus-high} Ordinary. Verify: true' @{ LOOPSTER_FULL_TEST_TIMEOUT = '10s' }
    $l = $script:fcLog
    Check "fullcap: an ordinary step is killed at the 2s cap, the kill line unchanged (rc=$rc)" {
        ($rc -eq 0) -and $l.Contains('hit the 2s limit (safety cap; session killed)') -and -not $l.Contains('full-test step') -and @(FcArgs fc2)[0] -ceq 'S001 1 changed cap=2s'
    } { $l; FcArgs fc2 }
    # 3. the setting empty: a full-test step is killed at ITERATION_TIMEOUT as before
    $rc = FcRun fc3 '- [ ] **S001** {rung:opus-high tests:full} Full test. Verify: true' @{}
    $l = $script:fcLog
    Check "fullcap: without the setting a full-test step is killed at the 2s cap, no full-test line (rc=$rc)" {
        ($rc -eq 0) -and $l.Contains('hit the 2s limit (safety cap; session killed)') -and -not $l.Contains('full-test')
    } { $l }
    # 4. a full-test step past its own cap is killed, and the kill line names the full-test cap
    $rc = FcRun fc4 '- [ ] **S001** {rung:opus-high tests:full} Full test. Verify: true' @{ LOOPSTER_FULL_TEST_TIMEOUT = '4s'; FC_SLEEP = '9' }
    $l = $script:fcLog
    Check "fullcap: a full-test step past its 4s cap is killed, the line names the full-test cap (rc=$rc)" {
        ($rc -eq 0) -and $l.Contains('hit the 4s limit (safety cap LOOPSTER_FULL_TEST_TIMEOUT; session killed)')
    } { $l }
    # 5. the relative cap leaves a full-test attempt alone (est 1s, floor 1s; an ordinary step would be killed by it)
    $rc = FcRun fc5 '- [ ] **S001** {rung:opus-high tests:full est:1s} Full test. Verify: true' @{ LOOPSTER_FULL_TEST_TIMEOUT = '10s'; LOOPSTER_RELATIVE_CAP = '1'; LOOPSTER_RELATIVE_CAP_FLOOR = '1s' }
    $l = $script:fcLog
    Check "fullcap: the relative cap does not stop a full-test attempt (rc=$rc)" {
        ($rc -eq 0) -and ($l -notmatch 'relative cap .*reached|hit the') -and (@(FcArgs fc5).Count -eq 1)
    } { $l; FcArgs fc5 }
    # 6. parallel: each dispatch resolves its own cap; the full one finishes, the other is killed at 2s
    $rc = FcRun fc6 "- [ ] **S001** {rung:opus-high tests:full par} Full test. Verify: true`n- [ ] **S002** {rung:opus-high par} Ordinary. Verify: true" @{ LOOPSTER_FULL_TEST_TIMEOUT = '10s'; LOOPSTER_PARALLEL = '2' }
    $l = $script:fcLog; $a = @(FcArgs fc6)
    Check "fullcap: parallel: the full-test worker finishes under 10s, the other is killed at 2s, each worker file names its cap (rc=$rc)" {
        ($rc -eq 0) -and $l.Contains("full-test step S001: safety cap 10s (LOOPSTER_FULL_TEST_TIMEOUT) $md worker=w") -and
        ($l -match "hit the 2s limit \(safety cap; session killed\) after .* $md worker=w") -and ([regex]::Matches($l, 'hit the').Count -eq 1) -and
        ($a -ccontains 'S001 1 full cap=10s') -and ($a -ccontains 'S002 1 changed cap=2s')
    } { $l; $a }
  }
  'stop' {
    BaseRepo -Ready
    # 3. graceful stop
    Program halt; [void](Invoke-KitScript loopster/new_program.ps1 halt (Join-Path $T 'halt.md') -NoStart)
    $n0 = LogLines
    # the step must outlast a fresh pwsh running start.ps1 -Stop (2-3 s on a busy machine), or the flag lands in step 2
    $env:FAKE_SLEEP = '8'; [void](DetachRunner); $env:FAKE_SLEEP = $null
    [void](WaitActive $true); [void](WaitIteration $n0)
    [void](Invoke-KitScript loopster/start.ps1 -Stop)
    [void](Invoke-KitScript loopster/waitpid.ps1 runner 90)
    Check '3 graceful stop finishes the current step, then stops' { ((Get-Content -Raw loopster/loopster.log) -match 'stop requested by stop flag: stopping after the finished step') -and ((Ticked) -eq 1) -and (IsClean) } {
        "ticked: $(Ticked)"; 'git status --short:'; git status --short; LogTail; 'runner.log tail:'; Get-Content -LiteralPath loopster/runner.log -ErrorAction SilentlyContinue | Select-Object -Last 10 }

    # 3a. the stop flag persists until a hand-run start.ps1 clears it
    $SF = Join-Path (git rev-parse --absolute-git-dir) 'loop-stop'
    Check '3a the runner leaves the stop flag set' { Test-Path -LiteralPath $SF }
    $r = Invoke-KitScript loopster/runner.ps1
    Check "3a a runner started with the flag set exits 7 before any worker runs (rc=$($r.Code))" { ($r.Code -eq 7) -and ((Ticked) -eq 1) -and (Test-Path -LiteralPath $SF) } {
        "ticked: $(Ticked) flag: $(Test-Path -LiteralPath $SF)"; 'runner output:'; $r.Out; LogTail }
    Check '3a start.ps1 -Status prints stop flag: set' { (Invoke-KitScript loopster/start.ps1 -Status).Out -match '(?m)^stop flag: set\r?$' }
    Check '3a start.ps1 -Stop with no runner active says so' { ((Invoke-KitScript loopster/start.ps1 -Stop).Out -match 'stop flag set: no runner active') -and (Test-Path -LiteralPath $SF) }
    $env:LOOPSTER_FROM_WATCHDOG = '1'; $o = (Invoke-KitScript loopster/start.ps1).Out; $env:LOOPSTER_FROM_WATCHDOG = $null
    Check '3a start.ps1 from the watchdog keeps the flag and starts nothing' { ($o -match 'stop flag set') -and (Test-Path -LiteralPath $SF) -and ((Lib (Join-Path $PWD 'loopster') 'loop_runner_active') -ne 'True') }
    $env:FAKE_SLEEP = '1'; $o = (Invoke-KitScript loopster/start.ps1).Out; $env:FAKE_SLEEP = $null
    Check '3a start.ps1 clears the flag and starts a runner' { ($o -match 'Loopster started') -and -not (Test-Path -LiteralPath $SF) }
    [void](WaitActive $false)
    # start.ps1 hands its environment to the runner through loopster/.state/start-env, which runner.ps1 reads first:
    # drop it so the hand-run runners below use this process's environment.
    Remove-Item -LiteralPath loopster/.state/start-env -Force -ErrorAction SilentlyContinue
    Check '3a the started runner finishes the queued work' { -not ((Get-Content loopster/TASKS.md -ErrorAction SilentlyContinue) -match '^- \[ \]') -and -not @(Get-ChildItem loopster/queue -Filter *.md -File -ErrorAction SilentlyContinue).Count }

  }
  'detach' {
    BaseRepo -Ready
    # 3b. detach.ps1 records the real job; waitpid.ps1 124 while it runs; Note lines do not disturb the runner
    [void](Invoke-KitScript loopster/detach.ps1 probe $Python -c 'import time; time.sleep(6)')
    $ppid_ = [int]((Get-Content -Raw loopster/probe.pid).Trim() -split '\s+')[0]
    Check '3b detach.ps1 pid file names a running job' { $null -ne (Get-Process -Id $ppid_ -ErrorAction SilentlyContinue) }
    Check '3b waitpid.ps1 reports a still-running job with 124' { (Invoke-KitScript loopster/waitpid.ps1 probe 1).Code -eq 124 }
    [System.IO.File]::WriteAllText((Join-Path $T 'notes.md'), "# Loop tasks - notes`n`n## Context loading`n- none`n- Note from S000: applies to all steps`n`n## T1`n`n- [ ] **S001** one. Verify: true`n  - Note from S000: do it differently`n- [ ] **S002** two. Verify: true`n")
    Check '3b new_program.ps1 accepts steps carrying Note lines' { (Invoke-KitScript loopster/new_program.ps1 notes (Join-Path $T 'notes.md') -NoStart).Code -eq 0 }
    $r = Invoke-KitScript loopster/runner.ps1
    Check "3b runner completes a program whose steps carry Note lines (rc=$($r.Code))" { $r.Code -eq 0 }
    Check '3b Note lines are kept in the archived program' { @(Get-ChildItem loopster/archive -Directory -Filter '*-notes' | ForEach-Object { Get-Content -Raw (Join-Path $_.FullName 'TASKS.md') }) -match '  - Note from S000: do it differently' }

    # 5. metrics line per attempt and the status table on what the PowerShell runner wrote
    Check '5 one metrics line per attempt, archived with the program (program, step, rung, outcome)' {
        $mf = @(Get-ChildItem loopster/archive -Directory -Filter '*-notes')[0].FullName
        $rows = @(Get-Content (Join-Path $mf 'metrics.jsonl') | Where-Object { $_ } | ForEach-Object { $_ | ConvertFrom-Json })
        $done = @($rows | Where-Object { $_.program -eq 'notes' -and $_.outcome -eq 'done' -and $_.rung -and $_.tokens_source -eq 'result' })
        ($rows.Count -eq $done.Count) -and ((@($done.step) -join ' ') -match 'S001 S002$')
    }
    Check '5 every metrics line the PowerShell runner wrote carries the reading and working fields (4.2 S044)' {
        $mf = @(Get-ChildItem loopster/archive -Directory -Filter '*-notes')[0].FullName
        $rows = @(Get-Content (Join-Path $mf 'metrics.jsonl') | Where-Object { $_ } | ForEach-Object { $_ | ConvertFrom-Json })
        ($rows.Count -gt 0) -and (@($rows | Where-Object { $_.rw_source -in @('transcript', 'stream', 'none') -and ($_.PSObject.Properties.Name -contains 'read_secs') }).Count -eq $rows.Count)
    }
    Check "5 work view: each attempt's stream kept gzipped with a summary; the archive carries activity.json (committed) (4.5 S008)" {
        $mf = @(Get-ChildItem loopster/archive -Directory -Filter '*-notes')[0].FullName
        $aj = Join-Path $mf 'activity.json'
        $okFiles = @('S001', 'S002' | Where-Object { (Test-Path "loopster/.state/activity/notes/$_-a1.jsonl.gz") -and (Test-Path "loopster/.state/activity/notes/$_-a1.json") }).Count -eq 2
        $sum = if (Test-Path 'loopster/.state/activity/notes/S001-a1.json') { Get-Content -Raw 'loopster/.state/activity/notes/S001-a1.json' | ConvertFrom-Json } else { $null }
        $arc = if (Test-Path $aj) { Get-Content -Raw $aj | ConvertFrom-Json } else { $null }
        $null = git ls-files --error-unmatch -- $aj 2>&1; $tracked = ($LASTEXITCODE -eq 0)
        $okFiles -and $sum -and ($sum.step -eq 'S001') -and ($sum.attempt -eq 1) -and ($sum.program -eq 'notes') -and $arc -and
            ($arc.program -eq 'notes') -and ((@($arc.attempts | ForEach-Object { $_.step }) -join ' ') -eq 'S001 S002') -and $tracked
    }
    Check '5 status.py prints the table for a ps1-run loop' { $s = & $Python -B loopster/status.py 2>&1 | Out-String; ($LASTEXITCODE -eq 0) -and ($s -match '\|') }

  }
  'faults' {
    BaseRepo -Ready
    # 3g. claude missing: the runner refuses to start with a clear message
    $env:LOOPSTER_CLAUDE_BIN = Join-Path $T 'bin/no-such-claude'
    Program miss; [void](Invoke-KitScript loopster/new_program.ps1 miss (Join-Path $T 'miss.md') -NoStart)
    $r = Invoke-KitScript loopster/runner.ps1
    $env:LOOPSTER_CLAUDE_BIN = $fixed.LOOPSTER_CLAUDE_BIN
    Check "3g a missing claude stops the runner with a message (rc=$($r.Code))" { ($r.Code -ne 0) -and ((Get-Content -Raw loopster/loopster.log) -match 'no-such-claude not found on PATH') }

  }
  'blocked' {
    $env:LOOPSTER_PARALLEL = '1'   # file order on the main tree (4.13: the default is auto)
    # kit 4.2 (S011, FEATURES 14.2-14.4; the twins of selftest.sh section blocked): S001 faults (LOOPSTER_ENV_FAULT, then a
    # failing probe), S002 after:S001, S003 independent. LOOPSTER_BLOCK_AFTER=5s: S001 is blocked, its own file parked on
    # loopster/parked/S001, S003 runs (skip ahead) before S001 and S002; the re-check after S003 unblocks S001 and its
    # parked file comes back. LOOPSTER_BLOCK_AFTER=0: the 4.1 order and no engine state. A connection fault, a usage limit
    # and the step's own WAITING job never block it. Only S001 and S002: the loop waits on blocked S001 until its probe
    # passes. The connection check reads a fresh "ok" (or "down") from its cache: no test opens a real connection.
    BaseRepo -Ready
    # Stand-in: does LOOPSTER_STEP_ID (else the first open step). S001 by BK_MODE: fault (default) = while BK_FLAG is
    # missing (BK_GATE=pass: never) writes an attempt file and an ENV_FAULT entry with the probe BK_PROBE; limit = a
    # usage limit on its first run; waiting = a WAITING handoff (after 2 s) on its first BK_WAIT_RUNS runs. S001 copies a
    # restored attempt file to <BK_ORDER>.restored and commits it. S003 creates BK_FLAG. BK_S3=incomplete: S003's first
    # run writes s3-work.txt and an INCOMPLETE handoff; its next run copies a restored s3-work.txt to <BK_ORDER>.s3restored
    # and commits it. S001 and S003 save the tree and the resume note they start with (<BK_ORDER>.s1tree, .s1note, ...).
    # No gate reads the wall clock of the test (a loaded machine starts the runner late): the probes count their runs
    # or read blocked.json.
    @'
import json, os, re, shutil, subprocess, sys, time
DN = subprocess.DEVNULL
prompt = sys.stdin.read() if sys.stdin is not None and not sys.stdin.isatty() else ""
def out(text, err=False):
    print(json.dumps({"type": "result", "subtype": "error" if err else "success", "is_error": err, "num_turns": 1, "result": text,
                      "session_id": "sess-bk", "total_cost_usd": 0.01, "usage": {"input_tokens": 1, "output_tokens": 2}}))
    sys.stdout.flush()
def git(*a):
    subprocess.run(["git"] + list(a), stdout=DN, check=True)
tp, pp = os.path.join("loopster", "TASKS.md"), os.path.join("loopster", "PROGRESS.md")
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]*)\*\*", open(tp, encoding="utf-8").read())
step = os.environ.get("LOOPSTER_STEP_ID") or (m.group(1) if m else "-")
order = os.environ["BK_ORDER"]
open(order, "a").write(step + "\n")
if ("Skip-ahead: this session does step %s; steps S001 are set aside (blocked)" % step) in prompt:
    open(order + ".skip", "a").write(step + "\n")
def note(text, msg):
    with open(pp, "a", encoding="utf-8", newline="\n") as f:
        f.write(text)
    git("add", pp); git("commit", "-qm", msg, "--", pp)
def save(sfx):
    with open(order + sfx + "tree", "w") as f:
        subprocess.run(["git", "status", "--short"], stdout=f, check=True)
    if os.path.exists(os.path.join("loopster", ".state", "resume-note")):
        shutil.copy(os.path.join("loopster", ".state", "resume-note"), order + sfx + "note")
if step == "S001":
    mode = os.environ.get("BK_MODE") or "fault"
    if mode == "limit":
        if not os.path.exists(order + ".lim"):
            open(order + ".lim", "w").close(); out("You've hit your usage limit", True); sys.exit(1)
    elif mode == "waiting":
        if open(order).read().split().count("S001") <= int(os.environ["BK_WAIT_RUNS"]):
            time.sleep(2)
            note("\n### S001 — WAITING — now\n- Did: build running\n", "chore(loopster): waiting S001"); out("STEP_WAITING S001"); sys.exit(0)
    else:
        if os.environ.get("BK_GATE") != "pass" and not os.path.exists(os.environ["BK_FLAG"]):
            open("s1-work.txt", "w").write("half work\n")
            note("\n### S001 — ENV_FAULT — now\n- Error: database down\n- Probe: `%s`\n" % os.environ["BK_PROBE"], "chore(loopster): env fault S001")
            out("LOOPSTER_ENV_FAULT"); sys.exit(0)
    save(".s1")
    if os.path.exists("s1-work.txt"):
        open(order + ".restored", "w").write(open("s1-work.txt").read()); git("add", "s1-work.txt")
if step == "S003" and os.environ.get("BK_RESOLVE"):
    subprocess.run([sys.executable, "-B", "loopster/controls.py", "--loop-dir", "loopster", "request", "resolve", "--step", "S001",
                    "--reason", "db is back", "--actor", "selftest", "--no-apply"], stdout=subprocess.DEVNULL)
if step == "S003":
    open(os.environ["BK_FLAG"], "w").close()
if step == "S003" and os.environ.get("BK_S3") == "incomplete":
    if not os.path.exists(order + ".s3inc"):
        open(order + ".s3inc", "w").close(); open("s3-work.txt", "w").write("s3 half\n"); time.sleep(2)
        note("\n### S003 — INCOMPLETE — now\n- Did: half\n", "chore(loopster): handoff S003"); out("STEP_INCOMPLETE S003"); sys.exit(0)
    save(".s3")
    if os.path.exists("s3-work.txt"):
        open(order + ".s3restored", "w").write(open("s3-work.txt").read()); git("add", "s3-work.txt")
s = open(tp, encoding="utf-8", newline="").read()
open(tp, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \] \*\*%s\*\*" % step, "- [x] **%s**" % step, s, count=1))
with open(pp, "a", encoding="utf-8", newline="\n") as f:
    f.write("\n### %s — DONE — now\n- Did: stand-in\n" % step)
paths = [tp, pp] + (["s1-work.txt"] if step == "S001" and os.path.exists("s1-work.txt") else []) + \
    (["s3-work.txt"] if step == "S003" and os.path.exists("s3-work.txt") else [])
git("add", *paths); git("commit", "-qm", "feat: %s [%s]" % (step, step), "--", *paths)
out("STEP_DONE " + step)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/bk_claude.py') -Encoding utf8NoBOM
    # probe of cases B and C: <counter> <flag> <n>: fails n-1 times, then passes and creates BK_FLAG
    @'
import os, sys
p, f, k = sys.argv[1], sys.argv[2], int(sys.argv[3])
n = (int(open(p).read()) if os.path.exists(p) else 0) + 1
open(p, "w").write(str(n))
if n >= k:
    open(f, "w").close()
sys.exit(0 if n >= k else 1)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/bk_probe.py') -Encoding utf8NoBOM
    # probe of case W: <blocked.json> <flag>: passes (and creates BK_FLAG) once S001 is blocked and one re-check failed
    @'
import json, sys
try:
    e = [b for b in json.load(open(sys.argv[1])).get("blocked") or [] if b.get("step") == "S001"]
except Exception:
    e = []
ok = bool(e) and int(e[0].get("checks") or 0) >= 1
if ok:
    open(sys.argv[2], "w").close()
sys.exit(0 if ok else 1)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/bk_wprobe.py') -Encoding utf8NoBOM
    $Tf = $T -replace '\\', '/'; $PyF = $Python -replace '\\', '/'
    $em = [char]0x2014; $md = [char]0xB7
    $env:LOOPSTER_CLAUDE_BIN = Join-Path $T 'bin/bk_claude.py'
    $env:BK_ORDER = "$Tf/bk.order"; $env:BK_FLAG = "$Tf/bk.flag"; $env:ENV_BACKOFF_MAX = '1s'; $env:LOOPSTER_CONN_MAX_AGE = '86400'
    function BkProg { # <slug> [2]: the 3-step program (2: only S001 and S002); s1-work.txt committed by an earlier case goes
        param([string]$Name, [int]$Steps = 3)
        $txt = "# Loop tasks - $Name`n`n## Context loading`n- none`n`n## T1`n`n- [ ] **S001** {rung:opus-high par} One. Verify: true`n- [ ] **S002** {rung:opus-high after:S001} Two. Verify: true`n"
        if ($Steps -eq 3) { $txt += "- [ ] **S003** {rung:opus-high par} Three. Verify: true`n" }
        [System.IO.File]::WriteAllText((Join-Path $T "$Name.md"), $txt)
        if (git ls-files s1-work.txt) { git rm -q s1-work.txt; git commit -qm 'rm s1-work' -- s1-work.txt | Out-Null }
        if (git ls-files s3-work.txt) { git rm -q s3-work.txt; git commit -qm 'rm s3-work' -- s3-work.txt | Out-Null }
        [void](Invoke-KitScript loopster/new_program.ps1 $Name (Join-Path $T "$Name.md") -NoStart)
        Remove-Item -Path "$T/bk.order*", "$T/bk.flag", "$T/bk.pn", 'loopster/.state/blocked.json', 'loopster/.state/connection.json' -Force -ErrorAction SilentlyContinue
    }
    function BkConn { param([string]$Result = '"ok": true, "kind": "connection", "checks": []')
        [void][System.IO.Directory]::CreateDirectory((Join-Path $PWD 'loopster/.state'))
        [System.IO.File]::WriteAllText((Join-Path $PWD 'loopster/.state/connection.json'), "{`"at`": $([DateTimeOffset]::UtcNow.ToUnixTimeSeconds()), `"result`": {$Result}}`n")
    }
    function BkRun { # <env hashtable>: the runner in a fresh pwsh with these variables, at most 180 s; its exit code (-1 = killed)
        param([hashtable]$E)
        foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, [string]$E[$k]) }
        $p = Start-Process -FilePath $Pwsh -ArgumentList "-NoProfile -NonInteractive -File `"$(Join-Path $PWD 'loopster/runner.ps1')`"" -RedirectStandardOutput (Join-Path $T 'bk.out') -NoNewWindow -PassThru
        $null = $p.Handle
        $code = if ($p.WaitForExit(180000)) { $p.ExitCode } else { try { $p.Kill($true) } catch { }; -1 }
        foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $null) }
        return $code
    }
    function BkLog { param([int]$From) @(Get-Content -LiteralPath loopster/loopster.log | Select-Object -Skip $From) }
    function BkOrder { param([string]$Sfx = '') if (Test-Path -LiteralPath "$T/bk.order$Sfx") { (@(Get-Content -LiteralPath "$T/bk.order$Sfx") -join ' ') } else { '' } }
    function BkArch { param([string]$Name) $d = @(Get-ChildItem loopster/archive -Directory -Filter "*-$Name" -ErrorAction SilentlyContinue); if ($d.Count) { $d[0].FullName } else { Join-Path $PWD 'loopster' } }
    function BkRows { param([string]$Name, [string]$Step) @(Get-Content (Join-Path (BkArch $Name) 'metrics.jsonl') -ErrorAction SilentlyContinue | Where-Object { $_ } | ForEach-Object { $_ | ConvertFrom-Json } | Where-Object { -not ($_.PSObject.Properties.Name -contains 'kind') -and $_.step -eq $Step }) }
    function BkHas { param($Rows, [string]$K) @($Rows | Where-Object { $_.PSObject.Properties.Name -contains $K -and "$($_.$K)" -eq '1' }).Count -gt 0 }
    function BkMatch { param([string[]]$L, [string]$Re) @($L | Where-Object { $_ -cmatch $Re }).Count }
    function BkFirst { param([string[]]$L, [string]$Re) for ($i = 0; $i -lt $L.Count; $i++) { if ($L[$i] -cmatch $Re) { return $i } }; return -1 }
    function BkSect { param([string[]]$L, [string]$From, [string]$To) # resume-note lines between the two headings
        $in = $false; @(foreach ($l in $L) { if ($l.StartsWith($To)) { $in = $false }; if ($in) { $l }; if ($l.StartsWith($From)) { $in = $true } }) }
    function BkBlockedEmpty { (Get-Content -Raw -LiteralPath loopster/.state/blocked.json -ErrorAction SilentlyContinue) -match '"blocked": *\[\]' }

    # A: LOOPSTER_BLOCK_AFTER=5s, the probe passes only once S003 has run
    BkProg bka; BkConn; $n0 = LogLines
    $rc = BkRun @{ LOOPSTER_BLOCK_AFTER = '5s'; BK_PROBE = "test -f $Tf/bk.flag" }; $L = BkLog $n0
    Check "blocked: S003 runs before S001 and S002 (skip ahead), then S001, then S002 (rc=$rc)" { ($rc -eq 0) -and ((BkOrder) -ceq 'S001 S003 S001 S002') } { "order: $(BkOrder)"; $L }
    Check 'blocked: the log has blocked:, skip ahead: and unblocked: lines in that order' {
        $a = BkFirst $L "blocked: S001 $em probe: test -f .* exited 1; waited 1 min \(LOOPSTER_BLOCK_AFTER=5s\); parked 1 files on loopster/parked/S001$"
        $b = BkFirst $L '^\[[^]]*\] skip ahead: S003 \(S001 blocked; held up: S002\)$'
        $c = BkFirst $L "unblocked: S001 $em probe passed; runs next"
        ($a -ge 0) -and ($b -gt $a) -and ($c -gt $b) } { $L }
    Check "blocked: the parked attempt file comes back on S001's return, is committed with it, the branch goes" {
        ((Get-Content -Raw -LiteralPath "$T/bk.order.restored") -ceq "half work`n") -and (BkMatch $L "unpark: S001 $em restored 1 files from loopster/parked/S001$") -and
        (BkMatch $L 'parked branch loopster/parked/S001 removed \(step done\)$') -and -not (git branch --list 'loopster/parked/S001') -and
        (@(git log --format=%s -- s1-work.txt) -ccontains 'feat: S001 [S001]') } { $L; git branch --list 'loopster/*' }
    $pa = Join-Path (BkArch bka) 'PROGRESS.md'; $pl = @(Get-Content -LiteralPath $pa -ErrorAction SilentlyContinue); $subj = @(git log --format=%s)
    Check "blocked: UNBLOCKED entry committed; the returning attempt's metrics (returned, unparked); step done names S001 next, not S002" {
        (BkMatch $pl "^### S001 $em UNBLOCKED $em ") -and ($pl -ccontains '- Handoff: runs next; parked files come back first') -and ($subj -ccontains 'chore(loopster): unblocked S001') -and
        (BkHas (BkRows bka S001) 'returned') -and (BkHas (BkRows bka S001) 'unparked') -and (BkMatch $L 'step done: S003 .*; next: S001$') -and -not (BkMatch $L 'waiting on blocked') } { BkRows bka S001 | ConvertTo-Json -Compress; $L }
    Check 'blocked: BLOCKED entry and owner-queue line committed by the runner' {
        $oq = Get-Content -Raw -LiteralPath loopster/OWNER_QUEUE.md
        (BkMatch $pl "^### S001 $em BLOCKED $em ") -and ($pl -ccontains '- Parked: 1 files on branch loopster/parked/S001 (s1-work.txt)') -and
        ($pl -ccontains '- Held up: S002 (they depend on it); next: S003 (skip ahead)') -and $oq.Contains("bka S001 blocked $md owner: fix probe: test -f") -and
        $oq.Contains('its work is on branch loopster/parked/S001') -and ($subj -ccontains 'chore(loopster): blocked S001') } { $pl; Get-Content -LiteralPath loopster/OWNER_QUEUE.md }
    Check 'blocked: the skip-ahead worker got LOOPSTER_STEP_ID and the prompt line; metrics and blocked.json' {
        ((BkOrder '.skip') -ceq 'S003') -and (BkHas (BkRows bka S003) 'skip_ahead') -and (BkBlockedEmpty) } { "skip: $(BkOrder '.skip')"; BkRows bka S003 | ConvertTo-Json -Compress; Get-Content -LiteralPath loopster/.state/blocked.json }
    Check 'blocked: working tree clean after the run' { IsClean } { git status --short }

    # B: LOOPSTER_BLOCK_AFTER=0: 4.1 - S001 waits on its probe (passes on the 3rd run), no engine call, no new lines
    BkProg bkb; $n0 = LogLines
    $rc = BkRun @{ LOOPSTER_BLOCK_AFTER = '0'; BK_PROBE = "`"$PyF`" `"$Tf/bin/bk_probe.py`" `"$Tf/bk.pn`" `"$Tf/bk.flag`" 3" }; $L = BkLog $n0
    Check "blocked off (0): the 4.1 order S001 S001 S002 S003, probe waits, no blocked/skip/connection lines (rc=$rc)" {
        ($rc -eq 0) -and ((BkOrder) -ceq 'S001 S001 S002 S003') -and ((BkMatch $L 'environment fault \(probe') -eq 2) -and
        -not (BkMatch $L 'blocked:|skip ahead|unblocked|connection:|same fault') -and -not (Test-Path loopster/.state/blocked.json) -and
        -not (Test-Path loopster/.state/connection.json) -and -not (Test-Path -LiteralPath "$T/bk.order.skip") } { "order: $(BkOrder)"; $L }

    # W: S001 and S002 only: S001 is blocked, nothing is ready, the loop waits on it (re-checks with back-off) until the
    # probe passes, then S001 (its parked file back) and S002 run
    BkProg bkw 2; BkConn; $n0 = LogLines; $bj = (Join-Path $PWD 'loopster/.state/blocked.json') -replace '\\', '/'
    $rc = BkRun @{ LOOPSTER_BLOCK_AFTER = '5s'; BK_PROBE = "`"$PyF`" `"$Tf/bin/bk_wprobe.py`" `"$bj`" `"$Tf/bk.flag`"" }; $L = BkLog $n0
    Check "waiting on blocked: order S001 S001 S002; wait, failed re-check, unblock and unpark lines (rc=$rc)" {
        ($rc -eq 0) -and ((BkOrder) -ceq 'S001 S001 S002') -and (BkMatch $L 'waiting on blocked: S001 \(held up: 1\); next check in 1 min \(until [0-9]{2}:[0-9]{2} UTC\)$') -and
        (BkMatch $L "blocked check: S001 $em still failing \(probe .*bk_wprobe\.py.* exited 1\)$") -and (BkMatch $L "unblocked: S001 $em probe passed; runs next$") -and
        (BkMatch $L "unpark: S001 $em restored 1 files") -and ((Get-Content -Raw -LiteralPath "$T/bk.order.restored") -ceq "half work`n") -and -not (Test-Path loopster/.state/wait) } { "order: $(BkOrder)"; $L }
    Check 'waiting on blocked: owner-queue line once, committed; the program waited (not archived) until S001 was done' {
        $q = "Loopster waits on blocked steps $md bkw S001 $md owner: fix them, then retry now or mark resolved, or defer them $md meanwhile: nothing runs; held up: 1 steps"
        (@(Get-Content -LiteralPath loopster/OWNER_QUEUE.md | Where-Object { $_.Contains($q) }).Count -eq 1) -and (@(git log --format=%s) -ccontains 'chore(loopster): waiting on blocked S001') -and
        ((BkFirst $L 'unblocked: S001') -ge 0) -and ((BkFirst $L 'unblocked: S001') -lt (BkFirst $L 'archived')) -and (IsClean) } { Get-Content -LiteralPath loopster/OWNER_QUEUE.md; $L; git status --short }

    # C: the connection is down: the clock does not run, S001 is never blocked (no skip); 4.1 order once the probe passes
    # (on its 8th run: the waits add up to more than LOOPSTER_BLOCK_AFTER)
    BkProg bkc; BkConn '"ok": false, "kind": "connection", "checks": [{"host": "api.example.test", "check": "dns", "ok": false, "ms": 0, "error": "no route"}]'
    $n0 = LogLines
    $rc = BkRun @{ LOOPSTER_BLOCK_AFTER = '5s'; BK_PROBE = "`"$PyF`" `"$Tf/bin/bk_probe.py`" `"$Tf/bk.pn`" `"$Tf/bk.flag`" 8" }; $L = BkLog $n0
    Check "connection down: no block, no skip; S001 S001 S002 S003; one connection: down line (rc=$rc)" {
        ($rc -eq 0) -and ((BkOrder) -ceq 'S001 S001 S002 S003') -and ((BkMatch $L 'connection: down \(api\.example\.test dns: no route\); Loopster waits, no step is blocked') -eq 1) -and
        -not (BkMatch $L 'blocked:|skip ahead|unblocked') } { "order: $(BkOrder)"; $L }

    # L: a usage limit wait (6 s here) is longer than LOOPSTER_BLOCK_AFTER and never blocks
    BkProg bkl; BkConn; $n0 = LogLines
    $rc = BkRun @{ LOOPSTER_BLOCK_AFTER = '5s'; BK_MODE = 'limit'; LIMIT_FALLBACK_WAIT = '6s' }; $L = BkLog $n0
    Check "usage limit: no block, no skip; S001 S001 S002 S003 (rc=$rc)" {
        ($rc -eq 0) -and ((BkOrder) -ceq 'S001 S001 S002 S003') -and (BkMatch $L 'account usage limit reached') -and -not (BkMatch $L 'blocked:|skip ahead|unblocked') } { "order: $(BkOrder)"; $L }
    Check 'usage limit: the attempt records end limit, then ticked (kit 4.5 end)' { ((BkRows bkl S001).end -join ' ') -ceq 'limit ticked' } { BkRows bkl S001 | ConvertTo-Json -Compress }

    # J: the step's own WAITING job for longer than LOOPSTER_BLOCK_AFTER: it is progressing, never blocked
    BkProg bkj; BkConn; $n0 = LogLines
    $rc = BkRun @{ LOOPSTER_BLOCK_AFTER = '5s'; BK_MODE = 'waiting'; BK_WAIT_RUNS = '4' }; $L = BkLog $n0
    Check "own WAITING job: no block, no skip; S001 until done, then S002 S003 (rc=$rc)" {
        ($rc -eq 0) -and ((BkOrder) -ceq 'S001 S001 S001 S001 S001 S002 S003') -and -not (BkMatch $L 'blocked:|skip ahead|unblocked') } { "order: $(BkOrder)"; $L }

    # Z: LOOPSTER_BLOCK_AFTER set to 0 while S001 is blocked: it is unblocked at once and the 4.1 order runs
    BkProg bkz
    & $Python -B loopster/engine/blocked.py mark --step S001 --kind owner --reason 'set aside' --state loopster/.state/blocked.json --program bkz | Out-Null
    $n0 = LogLines
    $rc = BkRun @{ LOOPSTER_BLOCK_AFTER = '0'; BK_GATE = 'pass' }; $L = BkLog $n0
    Check "LOOPSTER_BLOCK_AFTER=0 with a blocked step: unblocked (LOOPSTER_BLOCK_AFTER=0), then S001 S002 S003 (rc=$rc)" {
        ($rc -eq 0) -and ((BkOrder) -ceq 'S001 S002 S003') -and (BkMatch $L "unblocked: S001 $em LOOPSTER_BLOCK_AFTER=0; runs next$") -and (BkBlockedEmpty) } { "order: $(BkOrder)"; $L }

    # H (S013a/S013b): S003 (skip ahead) ends INCOMPLETE with a new file while S001 is blocked; S001's probe then passes:
    # S003's half-work is set aside on loopster/parked/S003 (kind switch), S001 starts on a clean tree with nothing "dirty
    # before the step", S003 later gets its file back. Metrics: env_fault rows carry fault_scope and block_secs (none at 0, case B).
    BkProg bkh; BkConn; $n0 = LogLines
    $rc = BkRun @{ LOOPSTER_BLOCK_AFTER = '5s'; BK_PROBE = "test -f $Tf/bk.flag"; BK_S3 = 'incomplete' }; $L = BkLog $n0
    Check "switch: order S001 S003 S001 S002 S003; S003's half-work set aside before S001 runs (rc=$rc)" {
        $u = BkFirst $L "unblocked: S001 $em "; $s = BkFirst $L "set aside: S003 $em 1 files parked on loopster/parked/S003 \(S001 runs first\)$"; $p = BkFirst $L "unpark: S001 $em "
        ($rc -eq 0) -and ((BkOrder) -ceq 'S001 S003 S001 S002 S003') -and ($u -ge 0) -and ($s -gt $u) -and ($p -gt $s) } { "order: $(BkOrder)"; $L }
    Check 'switch: S001 starts with only its own restored file; nothing dirty before the step' {
        $nt = @(Get-Content -LiteralPath "$T/bk.order.s1note" -ErrorAction SilentlyContinue)
        ((BkOrder '.s1tree') -ceq '?? s1-work.txt') -and ($nt.Count -gt 0) -and (@(BkSect $nt 'dirty before the step' 'dirty now').Count -eq 0) -and
        (@(BkSect $nt 'attempt files' 'foreign') -ccontains '?? s1-work.txt') } { "tree: $(BkOrder '.s1tree')"; Get-Content -LiteralPath "$T/bk.order.s1note" -ErrorAction SilentlyContinue }
    Check 'switch: S003 gets its file back (resume note says why), commits it; branch removed' {
        $nt = @(Get-Content -LiteralPath "$T/bk.order.s3note" -ErrorAction SilentlyContinue)
        ("$(Get-Content -Raw -LiteralPath "$T/bk.order.s3restored" -ErrorAction SilentlyContinue)".TrimEnd() -ceq 's3 half') -and ((BkOrder '.s3tree') -ceq '?? s3-work.txt') -and
        ($nt -ccontains 'reason=parked work restored from loopster/parked/S003 (the step was set aside: switch: set aside: S001 runs first)') -and
        (@(BkSect $nt 'dirty before the step' 'dirty now').Count -eq 0) -and (BkMatch $L "unpark: S003 $em restored 1 files from loopster/parked/S003$") -and
        (@(git log --format=%s -- s3-work.txt) -ccontains 'feat: S003 [S003]') -and -not (git branch --list 'loopster/parked/S003') } { $L; Get-Content -LiteralPath "$T/bk.order.s3note" -ErrorAction SilentlyContinue }
    Check 'env_fault rows: fault_scope=step and block_secs at 5s; neither at LOOPSTER_BLOCK_AFTER=0' {
        $h = @(BkRows bkh S001 | Where-Object { "$($_.outcome)" -ceq 'env_fault' }); $b = @(BkRows bkb S001 | Where-Object { "$($_.outcome)" -ceq 'env_fault' })
        (@($h | Where-Object { "$($_.fault_scope)" -ceq 'step' -and "$($_.block_secs)" -match '^[1-9][0-9]*$' }).Count -ge 1) -and ($b.Count -ge 1) -and
        -not ("$(Get-Content -Raw -LiteralPath (Join-Path (BkArch bkb) 'metrics.jsonl') -ErrorAction SilentlyContinue)" -match 'fault_scope|block_secs') } { BkRows bkh S001 | ConvertTo-Json -Compress; BkRows bkb S001 | ConvertTo-Json -Compress }

    # O (S016, 14.7): the owner's skip of S001 (queued before the start) sets it aside at once (kind owner, nothing to
    # park), S003 runs (skip ahead); S003 queues the owner's resolve of S001, which the runner applies next: S001, S002.
    BkProg bko; BkConn; $n0 = LogLines
    $bkOld = $env:LOOPSTER_BLOCK_AFTER; $env:LOOPSTER_BLOCK_AFTER = '5m'   # an earlier case's 0 would refuse the skip
    & $Python -B loopster/controls.py --loop-dir loopster request skip --step S001 --reason 'needs the owner' --actor selftest --no-apply *> "$T/bko.req"
    $env:LOOPSTER_BLOCK_AFTER = $bkOld
    $rc = BkRun @{ LOOPSTER_BLOCK_AFTER = '5m'; BK_GATE = 'pass'; BK_RESOLVE = '1' }; $L = BkLog $n0
    Check "owner skip + resolve: S003 S001 S002; blocked (owner), skip ahead, unblocked (owner resolved) in order (rc=$rc)" {
        $b = BkFirst $L "blocked: S001 $em owner: needs the owner; set aside by selftest \(skip\); nothing to park$"; $k = BkFirst $L 'skip ahead: S003 \(S001 blocked; held up: S002\)'; $u = BkFirst $L "unblocked: S001 $em owner resolved: db is back; runs next$"
        ($rc -eq 0) -and ((BkOrder) -ceq 'S003 S001 S002') -and ($b -ge 0) -and ($k -gt $b) -and ($u -gt $k) } { "order: $(BkOrder)"; Get-Content -LiteralPath "$T/bko.req" -ErrorAction SilentlyContinue; $L }
    Check 'owner skip + resolve: BLOCKED (owner) and UNBLOCKED entries committed, audit lines applied, tree clean' {
        $pg = @(Get-Content -LiteralPath (Join-Path (BkArch bko) 'PROGRESS.md') -ErrorAction SilentlyContinue)
        ($pg -ccontains '- Did: owner set the step aside (skip, by selftest): needs the owner') -and ($pg -ccontains '- Did: owner resolved: db is back') -and
        (@(Get-Content -LiteralPath loopster/.state/controls.log | Where-Object { $_ -match '"kind": "apply"' }).Count -ge 2) -and
        -not (Test-Path -LiteralPath loopster/.state/problem-actions) -and -not (git status --short) } { $pg; $L }

    # P (S013c/S013d, 14.5 LOOPSTER_PARALLEL > 1): S001 par faults in its worktree (half-work s1-work.txt, ENV_FAULT handoff with a
    # probe that passes once S003 is done), S002 after:S001, S003 par waits until blocked.json lists S001 (no wall-clock gate).
    # S001's clock runs during the dispatch hold; at 5 s it is blocked with no parking (worktree and branch loopster/S001 kept),
    # S003 finishes, the re-check after it unblocks S001, which gets the next slot in its kept worktree (its half-work still
    # there), then S002 runs.
    @'
import json, os, shutil, subprocess, sys, time
DN = subprocess.DEVNULL
prompt = sys.stdin.read() if sys.stdin is not None and not sys.stdin.isatty() else ""
def out(text):
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "result": text,
                      "session_id": "sess-bkp", "total_cost_usd": 0.01, "usage": {"input_tokens": 1, "output_tokens": 2}}))
    sys.stdout.flush()
def git(*a):
    subprocess.run(["git"] + list(a), stdout=DN, check=True)
step, order, main, flag = os.environ["LOOPSTER_STEP_ID"], os.environ["BK_ORDER"], os.environ["BK_MAIN"], os.environ["BK_FLAG"]
open(order, "a").write(step + "\n")
wt = os.path.join(main, "loopster", ".worktrees", step)
open(order + ".cwd", "a").write("%s %s\n" % (step, "wt" if os.path.isdir(wt) and os.path.samefile(os.getcwd(), wt) else os.getcwd()))
hd = os.path.join("loopster", ".state", "handoff"); os.makedirs(hd, exist_ok=True)
def handoff(text):
    with open(os.path.join(hd, step + ".md"), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
if step == "S001" and not os.path.exists(flag):
    open("s1-work.txt", "w").write("half work\n")
    handoff("status: ENV_FAULT\nmarker: LOOPSTER_ENV_FAULT\n--- progress\n### S001 \u2014 ENV_FAULT \u2014 now\n- Error: database down\n- Probe: `test -f %s`\n--- probe\ntest -f %s\n" % (flag, flag))
    out("LOOPSTER_ENV_FAULT"); sys.exit(0)
if step == "S003":
    bj = os.path.join(main, "loopster", ".state", "blocked.json")
    for _ in range(240):
        try:
            if any(b.get("step") == "S001" for b in json.load(open(bj)).get("blocked") or []):
                break
        except Exception:
            pass
        time.sleep(0.5)
    if os.path.exists(bj):
        shutil.copy(bj, order + ".bj")
    if os.path.isdir(os.path.join(main, "loopster", ".worktrees", "S001")) and \
            subprocess.run(["git", "-C", main, "show-ref", "--verify", "--quiet", "refs/heads/loopster/S001"]).returncode == 0:
        open(order + ".kept", "w").close()
    open(flag, "w").close()
paths = ["out-%s.txt" % step]
open(paths[0], "w").write(step + "\n")
if step == "S001" and os.path.exists("s1-work.txt"):
    shutil.copy("s1-work.txt", order + ".restored"); paths.append("s1-work.txt")
git("add", *paths); git("commit", "-qm", "feat: %s [%s]" % (step, step), "--", *paths)
handoff("status: DONE\nmarker: STEP_DONE %s\n--- progress\n### %s \u2014 DONE \u2014 now\n- Did: stand-in\n" % (step, step))
out("STEP_DONE " + step)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/bkpar_claude.py') -Encoding utf8NoBOM
    BkProg bkp; BkConn; $n0 = LogLines
    $rc = BkRun @{ LOOPSTER_PARALLEL = '2'; LOOPSTER_BLOCK_AFTER = '5s'; BK_MAIN = (Get-Location).Path; LOOPSTER_CLAUDE_BIN = (Join-Path $T 'bin/bkpar_claude.py') }; $L = BkLog $n0
    Check "parallel blocked: S001 and S003 run, S001 is blocked (work kept in its worktree), returns first, then S002 (rc=$rc)" {
        $seq = @(foreach ($x in $L) { if ($x -cmatch "^\[[^]]*\] (dispatch: S00[12]|blocked: S001 $em|step done: S003|unblocked: S001 $em)") { $Matches[1] -replace " $em$", '' } }) -join ','
        ($rc -eq 0) -and ((BkOrder) -cmatch '^(S001 S003|S003 S001) S001 S002$') -and
        (BkMatch $L "blocked: S001 $em worker: worker reported LOOPSTER_ENV_FAULT, see the handoff; waited 1 min \(LOOPSTER_BLOCK_AFTER=5s\); work kept in worktree loopster/\.worktrees/S001$") -and
        (BkMatch $L "unblocked: S001 $em probe passed; runs next$") -and ($seq -ceq 'dispatch: S001,blocked: S001,step done: S003,unblocked: S001,dispatch: S001,dispatch: S002') } { "order: $(BkOrder)"; $L }
    Check 'parallel blocked: no parking; worktree and branch loopster/S001 kept while blocked (blocked.json names it); S001 ran again in it with its half-work' {
        $bj = "$(Get-Content -Raw -LiteralPath "$T/bk.order.bj" -ErrorAction SilentlyContinue)"
        (Test-Path -LiteralPath "$T/bk.order.kept") -and ($bj -match '"worktree": *"loopster/\.worktrees/S001"') -and -not ($bj -match '"ref"') -and
        ("$(Get-Content -Raw -LiteralPath "$T/bk.order.restored" -ErrorAction SilentlyContinue)".TrimEnd() -ceq 'half work') -and
        (@(Get-Content -LiteralPath "$T/bk.order.cwd" | Where-Object { $_ -ceq 'S001 wt' }).Count -eq 2) -and -not (git for-each-ref refs/heads/loopster/parked/) -and
        (@(git log --format=%s -- s1-work.txt) -ccontains 'feat: S001 [S001]') } { $bj; Get-Content -LiteralPath "$T/bk.order.cwd" -ErrorAction SilentlyContinue; $L }
    Check 'parallel blocked: BLOCKED entry, owner-queue line, runner commit; metrics (fault_scope, returned); worktrees gone, tree clean' {
        $pl = @(Get-Content -LiteralPath (Join-Path (BkArch bkp) 'PROGRESS.md') -ErrorAction SilentlyContinue); $subj = @(git log --format=%s); $rs = @(BkRows bkp S001)
        (BkMatch $pl "^### S001 $em BLOCKED $em ") -and ($pl -ccontains '- Parked: work kept in worktree loopster/.worktrees/S001 (branch loopster/S001)') -and
        (Get-Content -Raw -LiteralPath loopster/OWNER_QUEUE.md).Contains("bkp S001 blocked $md owner: fix worker: worker reported LOOPSTER_ENV_FAULT, see the handoff, then retry now") -and
        ($subj -ccontains 'chore(loopster): blocked S001') -and ($subj -ccontains 'chore(loopster): unblocked S001') -and
        (@($rs | Where-Object { "$($_.outcome)" -ceq 'env_fault' -and "$($_.fault_scope)" -ceq 'step' }).Count -ge 1) -and
        (BkHas @($rs | Where-Object { "$($_.outcome)" -ceq 'done' }) 'returned') -and -not (Test-Path -LiteralPath loopster/.worktrees/S001) -and
        -not (git branch --list 'loopster/S001') -and (IsClean) } { $pl; $rs | ConvertTo-Json -Compress; git status --short }
    Check 'blocked: working tree clean after every case' { IsClean } { git status --short }
    $env:LOOPSTER_CLAUDE_BIN = $fixed.LOOPSTER_CLAUDE_BIN
    foreach ($k in 'BK_ORDER', 'BK_FLAG', 'ENV_BACKOFF_MAX', 'LOOPSTER_CONN_MAX_AGE') { [Environment]::SetEnvironmentVariable($k, $null) }
  }
  'skipahead' {
    $env:LOOPSTER_PARALLEL = '1'   # file order on the main tree (4.13: the default is auto)
    # kit 4.2 (S012, FEATURES 14.2-14.5; the twin of selftest.sh section skipahead): skip-ahead end to end on a 6-step
    # program. S001 (top of a diamond S001 -> S002, S003 -> S004) faults with a probe that passes only once S006 has run;
    # S005 -> S006 is an independent branch. LOOPSTER_BLOCK_AFTER=5s: S001 is blocked and its two attempt files parked, S005
    # and S006 run (skip ahead), the re-check after S006 unblocks S001, its files come back, then S002, S003, S004. An
    # owner's dirty tracked file and untracked file never move. A recording stand-in for loopster/engine/notify.py.
    BaseRepo -Ready
    [System.IO.File]::WriteAllText((Join-Path $PWD 'app.txt'), "app v1`n"); [System.IO.File]::WriteAllText((Join-Path $PWD 'notes.txt'), "notes v1`n")
    git add app.txt notes.txt; git commit -qm app -- app.txt notes.txt | Out-Null
    $txt = "# Loop tasks - sad`n`n## Context loading`n- none`n`n## T1`n`n- [ ] **S001** {rung:opus-high par} Top. Verify: true`n- [ ] **S002** {rung:opus-high after:S001} Left. Verify: true`n" +
        "- [ ] **S003** {rung:opus-high after:S001} Right. Verify: true`n- [ ] **S004** {rung:opus-high after:S002,S003} Bottom. Verify: true`n" +
        "- [ ] **S005** {rung:opus-high par} Branch. Verify: true`n- [ ] **S006** {rung:opus-high after:S005} Branch end. Verify: true`n"
    [System.IO.File]::WriteAllText((Join-Path $T 'sad.md'), $txt)
    [void](Invoke-KitScript loopster/new_program.ps1 sad (Join-Path $T 'sad.md') -NoStart)
    # Stand-in (prompt on stdin): does LOOPSTER_STEP_ID. S001 while SA_FLAG is missing: writes s1-work.txt and changes
    # app.txt, then an ENV_FAULT entry with the probe; once it passes it records and commits both files. S005 records
    # the tree, blocked.json, the parked branch (parking.py list, its diff and contents). S006 creates the flag.
    @'
import json, os, re, shutil, subprocess, sys
DN = subprocess.DEVNULL
prompt = sys.stdin.read() if sys.stdin is not None and not sys.stdin.isatty() else ""
def out(text):
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "result": text,
                      "session_id": "sess-sa", "total_cost_usd": 0.01, "usage": {"input_tokens": 1, "output_tokens": 2}}))
    sys.stdout.flush()
def git(*a):
    subprocess.run(["git"] + list(a), stdout=DN, check=True)
def capture(path, *cmd):
    r = subprocess.run(list(cmd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    open(path, "wb").write(r.stdout.replace(b"\r\n", b"\n"))
tp, pp = os.path.join("loopster", "TASKS.md"), os.path.join("loopster", "PROGRESS.md")
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]*)\*\*", open(tp, encoding="utf-8").read())
step = os.environ.get("LOOPSTER_STEP_ID") or (m.group(1) if m else "-")
sa, flag = os.environ["SA"], os.environ["SA_FLAG"]
open(sa, "a").write(step + "\n")
if ("Skip-ahead: this session does step %s; steps S001 are set aside (blocked)" % step) in prompt:
    open(sa + ".skip", "a").write(step + "\n")
files = []
if step == "S001":
    if not os.path.exists(flag):
        open("s1-work.txt", "w", newline="\n").write("half work\n"); open("app.txt", "w", newline="\n").write("app v2\n")
        with open(pp, "a", encoding="utf-8", newline="\n") as f:
            f.write("\n### S001 — ENV_FAULT — now\n- Error: database down\n- Probe: `%s`\n" % os.environ["SA_PROBE"])
        git("add", pp); git("commit", "-qm", "chore(loopster): env fault S001", "--", pp)
        out("LOOPSTER_ENV_FAULT"); sys.exit(0)
    open(sa + ".restored", "w").write(open("s1-work.txt").read() + open("app.txt").read())
    capture(sa + ".st1", "git", "status", "--short"); files = ["s1-work.txt", "app.txt"]; git("add", *files)
if step == "S005":
    capture(sa + ".st5", "git", "status", "--short"); shutil.copy(os.path.join("loopster", ".state", "blocked.json"), sa + ".bj")
    capture(sa + ".pl", sys.executable, "-B", os.path.join("loopster", "engine", "parking.py"), "list", "--json")
    capture(sa + ".pd", "git", "diff", "--name-only", "loopster/parked/S001^", "loopster/parked/S001")
    capture(sa + ".pk", "git", "show", "loopster/parked/S001:s1-work.txt", "loopster/parked/S001:app.txt")
if step == "S006":
    open(flag, "w").close()
s = open(tp, encoding="utf-8", newline="").read()
open(tp, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \] \*\*%s\*\*" % step, "- [x] **%s**" % step, s, count=1))
with open(pp, "a", encoding="utf-8", newline="\n") as f:
    f.write("\n### %s — DONE — now\n- Did: stand-in\n" % step)
paths = [tp, pp] + files
git("add", *paths); git("commit", "-qm", "feat: %s [%s]" % (step, step), "--", *paths)
out("STEP_DONE " + step)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/sa_claude.py') -Encoding utf8NoBOM
    @'
import json, sys
mode, path = sys.argv[1], sys.argv[2]
if mode == "bj":  # blocked.json while S005 ran
    d = json.load(open(path, encoding="utf-8")); b = d["blocked"]
    assert d["program"] == "sad" and len(b) == 1, d
    b = b[0]; p = b["parked"]
    assert (b["step"], b["kind"], b["by"], b["probe"]) == ("S001", "probe", "runner", "test -f " + sys.argv[3]), b
    assert b["held_up"] == ["S002", "S003", "S004"], b["held_up"]
    assert p["ref"] == "loopster/parked/S001" and sorted(p["files"]) == ["app.txt", "s1-work.txt"], p
    assert b["since"] >= b["clock_started"] and b["waited"] >= 5, b
elif mode == "end":  # blocked.json after the run
    d = json.load(open(path, encoding="utf-8"))
    assert d["blocked"] == [] and d["clocks"] == {} and d["history"]["S001"]["blocks"] == 1, d
elif mode == "pl":  # parking.py list --json while S005 ran
    rows = json.load(open(path, encoding="utf-8"))["parked"]
    assert [(r["branch"], sorted(r["files"]), r["state"]) for r in rows] == [("loopster/parked/S001", ["app.txt", "s1-work.txt"], "parked")], rows
elif mode == "metrics":
    rows = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    att = [r for r in rows if r.get("step")]
    one = lambda v: str(v) == "1"
    for s in ("S005", "S006"):
        r = [x for x in att if x["step"] == s]
        assert len(r) == 1 and one(r[0].get("skip_ahead")) and r[0].get("blocked_by") == "S001", r
    for s in ("S002", "S003", "S004"):
        assert all("skip_ahead" not in x and "returned" not in x for x in att if x["step"] == s), s
    ret = [x for x in att if x["step"] == "S001" and one(x.get("returned"))]
    assert len(ret) == 1 and str(ret[0].get("unparked")) == "2" and int(ret[0].get("blocked_secs")) > 0, ret
    assert "parked_conflict" not in ret[0], ret
else:
    sys.exit("unknown mode")
'@ | Set-Content -LiteralPath (Join-Path $T 'sa_check.py') -Encoding utf8NoBOM
    function SaPy { param([string[]]$A) $o = & $Python -B (Join-Path $T 'sa_check.py') @A 2>&1; if ($LASTEXITCODE -ne 0) { $script:SaErr = ($o | Out-String) }; $LASTEXITCODE -eq 0 }
    function SaText { param([string]$Sfx) if (Test-Path -LiteralPath "$T/sa.order$Sfx") { (@(Get-Content -LiteralPath "$T/sa.order$Sfx") -join ' ') } else { '' } }
    $Tf = $T -replace '\\', '/'; $em = [char]0x2014; $md = [char]0xB7; $script:SaErr = ''
    # the owner's own changes, dirty before every step: a modified tracked file and an untracked file
    [System.IO.File]::AppendAllText((Join-Path $PWD 'notes.txt'), "owner edit`n"); [System.IO.File]::WriteAllText((Join-Path $PWD 'owner-draft.txt'), "owner draft`n")
    $st0 = @(git status --short)
    $nf = Join-Path $PWD 'loopster/engine/notify.py'; $keep = [System.IO.File]::ReadAllText($nf)
    "import os, sys`nwith open(os.environ[`"SA_NOTIFY`"], `"a`") as f:`n    f.write(`" `".join(sys.argv[1:]) + `"\n`")`n" | Set-Content -LiteralPath $nf -Encoding utf8NoBOM -NoNewline
    $calls = Join-Path $T 'sa.notify'; [System.IO.File]::WriteAllText($calls, '')
    [void][System.IO.Directory]::CreateDirectory((Join-Path $PWD 'loopster/.state'))
    [System.IO.File]::WriteAllText((Join-Path $PWD 'loopster/.state/connection.json'), "{`"at`": $([DateTimeOffset]::UtcNow.ToUnixTimeSeconds()), `"result`": {`"ok`": true, `"kind`": `"connection`", `"checks`": []}}`n")
    $n0 = LogLines
    $E = @{ SA = "$Tf/sa.order"; SA_FLAG = "$Tf/sa.flag"; SA_PROBE = "test -f $Tf/sa.flag"; SA_NOTIFY = $calls; LOOPSTER_CLAUDE_BIN = (Join-Path $T 'bin/sa_claude.py')
        ENV_BACKOFF_MAX = '1s'; LOOPSTER_CONN_MAX_AGE = '86400'; LOOPSTER_BLOCK_AFTER = '5s'; LOOPSTER_NOTIFY = 'on' }
    foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, [string]$E[$k]) }
    $p = Start-Process -FilePath $Pwsh -ArgumentList "-NoProfile -NonInteractive -File `"$(Join-Path $PWD 'loopster/runner.ps1')`"" -RedirectStandardOutput (Join-Path $T 'sa.out') -NoNewWindow -PassThru
    $null = $p.Handle
    $rc = if ($p.WaitForExit(240000)) { $p.ExitCode } else { try { $p.Kill($true) } catch { }; -1 }
    $L = @(Get-Content -LiteralPath loopster/loopster.log | Select-Object -Skip $n0)
    for ($i = 0; $i -lt 50; $i++) { if ((Get-Content -Raw -LiteralPath $calls) -match '--event unblocked') { break }; Start-Sleep -Milliseconds 200 }
    foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $null) }
    $env:LOOPSTER_CLAUDE_BIN = $fixed.LOOPSTER_CLAUDE_BIN
    [System.IO.File]::WriteAllText($nf, $keep)
    $d = @(Get-ChildItem loopster/archive -Directory -Filter '*-sad' -ErrorAction SilentlyContinue); $A = if ($d.Count) { $d[0].FullName } else { Join-Path $PWD 'loopster' }
    Check "skip ahead: order S001 S005 S006 S001 S002 S003 S004; S005 and S006 got the skip-ahead prompt (rc=$rc)" {
        ($rc -eq 0) -and ((SaText '') -ceq 'S001 S005 S006 S001 S002 S003 S004') -and ((SaText '.skip') -ceq 'S005 S006') } { "order: $(SaText ''); skip: $(SaText '.skip')"; $L }
    Check 'skip ahead: log lines blocked, skip ahead S005, failed re-check (after S005; one before it is optional, timing), skip ahead S006, unblocked, unpark, branch removed, in order' {
        $keys = @($L | ForEach-Object { if ($_ -cmatch "^\[[^]]*\] (blocked: S001 $em|skip ahead: S00[56]|blocked check: S001|unblocked: S001|unpark: S001|parked branch loopster/parked/S001)") { $Matches[1] } })
        $o = ($keys -join '|') -replace "^blocked: S001 $em\|blocked check: S001\|", "blocked: S001 $em|"
        ($o -ceq "blocked: S001 $em|skip ahead: S005|blocked check: S001|skip ahead: S006|unblocked: S001|unpark: S001|parked branch loopster/parked/S001") -and
        (@($L | Where-Object { $_ -cmatch "blocked: S001 $em probe: test -f .* exited 1; waited 1 min \(LOOPSTER_BLOCK_AFTER=5s\); parked 2 files on loopster/parked/S001$" }).Count -eq 1) -and
        (@($L | Where-Object { $_ -cmatch 'skip ahead: S005 \(S001 blocked; held up: S002, S003, S004\)$' }).Count -eq 1) -and
        (@($L | Where-Object { $_ -cmatch 'skip ahead: S006 \(S001 blocked; held up: S002, S003, S004\)$' }).Count -eq 1) -and
        (@($L | Where-Object { $_ -cmatch "blocked check: S001 $em still failing \(probe test -f .* exited 1\)$" }).Count -ge 1) -and
        (@($L | Where-Object { $_ -cmatch "unblocked: S001 $em probe passed; runs next$" }).Count -eq 1) -and
        (@($L | Where-Object { $_ -cmatch "unpark: S001 $em restored 2 files from loopster/parked/S001$" }).Count -eq 1) -and
        (@($L | Where-Object { $_ -cmatch 'parked branch loopster/parked/S001 removed \(step done\)$' }).Count -eq 1) -and
        -not @($L | Where-Object { $_ -cmatch 'waiting on blocked|park failed|unpark conflict|same fault' }).Count } { $L | Where-Object { $_ -match 'blocked|skip ahead|unpark|parked branch' } }
    Check 'skip ahead: while S005 ran, loopster/parked/S001 held exactly the 2 attempt files, they were gone from the tree, blocked.json had S001' {
        (SaPy @('pl', "$T/sa.order.pl")) -and ((@(Get-Content -LiteralPath "$T/sa.order.pd" | Sort-Object) -join ' ') -ceq 'app.txt s1-work.txt') -and
        ((SaText '.pk') -ceq 'half work app v2') -and -not ((Get-Content -Raw -LiteralPath "$T/sa.order.st5") -match 's1-work.txt|app.txt') -and
        (SaPy @('bj', "$T/sa.order.bj", "$Tf/sa.flag")) } { $script:SaErr; Get-Content -LiteralPath "$T/sa.order.bj", "$T/sa.order.pl", "$T/sa.order.st5" -ErrorAction SilentlyContinue }
    Check "skip ahead: S001's parked files came back on its return and are committed with it; the branch is gone; blocked.json is empty" {
        $c = git log --format=%h --grep='^feat: S001 \[S001\]$'
        ((SaText '.restored') -ceq 'half work app v2') -and (@(Get-Content -LiteralPath "$T/sa.order.st1") -ccontains ' M app.txt') -and (@(Get-Content -LiteralPath "$T/sa.order.st1") -ccontains '?? s1-work.txt') -and
        $c -and ((git show "${c}:s1-work.txt") -ceq 'half work') -and ((git show "${c}:app.txt") -ceq 'app v2') -and -not (git for-each-ref refs/heads/loopster/parked) -and
        (SaPy @('end', 'loopster/.state/blocked.json')) } { $script:SaErr; Get-Content -LiteralPath "$T/sa.order.restored", "$T/sa.order.st1", loopster/.state/blocked.json -ErrorAction SilentlyContinue }
    Check 'skip ahead: BLOCKED and UNBLOCKED entries, runner commits, one owner-queue line naming the parked branch' {
        $pl = @(Get-Content -LiteralPath (Join-Path $A 'PROGRESS.md')); $subj = @(git log --format=%s); $oq = @(Get-Content -LiteralPath loopster/OWNER_QUEUE.md)
        (@($pl -cmatch "^### S001 $em BLOCKED $em ").Count -eq 1) -and ($pl -ccontains '- Parked: 2 files on branch loopster/parked/S001 (app.txt, s1-work.txt)') -and
        ($pl -ccontains '- Held up: S002, S003, S004 (they depend on it); next: S005 (skip ahead)') -and (@($pl -cmatch "^### S001 $em UNBLOCKED $em ").Count -eq 1) -and
        ($pl -ccontains '- Did: probe passed') -and ($subj -ccontains 'chore(loopster): blocked S001') -and ($subj -ccontains 'chore(loopster): unblocked S001') -and
        (@($oq | Where-Object { $_.Contains("sad S001 blocked $md owner: fix probe: test -f") }).Count -eq 1) -and
        (@($oq | Where-Object { $_.Contains('meanwhile: steps that do not depend on it run; held up: S002, S003, S004; its work is on branch loopster/parked/S001') }).Count -eq 1) -and
        -not @($oq | Where-Object { $_.Contains('waits on blocked steps') }).Count } { Get-Content -LiteralPath (Join-Path $A 'PROGRESS.md') | Select-Object -Last 25; Get-Content -LiteralPath loopster/OWNER_QUEUE.md }
    Check "skip ahead: metrics: S005 and S006 skip_ahead=1 blocked_by=S001; S001's return returned=1 unparked=2 blocked_secs>0" {
        SaPy @('metrics', (Join-Path $A 'metrics.jsonl')) } { $script:SaErr }
    Check 'skip ahead: notify events blocked S001, skip_ahead S005 and S006, unblocked S001' {
        $c = Get-Content -Raw -LiteralPath $calls
        ($c -cmatch '(?m)emit --event blocked --program sad --step S001 --detail S001 probe; held up: 3\r?$') -and
        ($c -cmatch '(?m)emit --event skip_ahead --program sad --step S005 --detail S005; blocked: S001; held up: 3\r?$') -and
        ($c -cmatch '(?m)emit --event skip_ahead --program sad --step S006 --detail S006; blocked: S001; held up: 3\r?$') -and
        ($c -cmatch '(?m)emit --event unblocked --program sad --step S001 --detail S001; probe passed\r?$') -and -not $c.Contains('--event waiting_blocked') } { Get-Content -LiteralPath $calls }
    Check "skip ahead: no foreign file moved: the owner's notes.txt and owner-draft.txt keep content and status, never parked" {
        $st5 = @(Get-Content -LiteralPath "$T/sa.order.st5")
        ((@(git status --short) -join "`n") -ceq ($st0 -join "`n")) -and ([System.IO.File]::ReadAllText((Join-Path $PWD 'notes.txt')).Replace("`r", '') -ceq "notes v1`nowner edit`n") -and
        ([System.IO.File]::ReadAllText((Join-Path $PWD 'owner-draft.txt')).Replace("`r", '') -ceq "owner draft`n") -and ($st5 -ccontains ' M notes.txt') -and ($st5 -ccontains '?? owner-draft.txt') -and
        -not ((Get-Content -Raw -LiteralPath "$T/sa.order.pd") -match 'notes.txt|owner-draft') -and ((@(git log --format=%s -- notes.txt) -join ' ') -ceq 'app') -and
        -not (git log --all --format=%h -- owner-draft.txt) } { git status --short; $st0 }
  }
  'owneraction' {
    $env:LOOPSTER_PARALLEL = '1'   # file order on the main tree (4.13: the default is auto)
    # kit 4.7 (S005, OWNER-UX 6d.1; the twin of selftest.sh section owneraction): S001 reports an ENV_FAULT with
    # `Kind: owner` and a probe: set aside at once (LOOPSTER_BLOCK_AFTER=1h, so no clock could have done it), its attempt
    # file parked, S002 (after:S001) held up, S003 and S004 run. The probe passes only after S004 has run and one
    # re-check has failed: the loop holds with `waiting for owner:`, re-probes, then S001 runs next, then S002.
    BaseRepo -Ready
    $txt = "# Loop tasks - oad`n`n## Context loading`n- none`n`n## T1`n`n- [ ] **S001** {rung:opus-high par} Needs the widget. Verify: true`n- [ ] **S002** {rung:opus-high after:S001} Uses it. Verify: true`n" +
        "- [ ] **S003** {rung:opus-high par} Other. Verify: true`n- [ ] **S004** {rung:opus-high after:S003} Other end. Verify: true`n"
    [System.IO.File]::WriteAllText((Join-Path $T 'oad.md'), $txt)
    [void](Invoke-KitScript loopster/new_program.ps1 oad (Join-Path $T 'oad.md') -NoStart)
    $Tf = $T -replace '\\', '/'; $em = [char]0x2014; $md = [char]0xB7
    # the probe: fails until S004 has run, then fails once more (the re-check after S004), then passes
    [System.IO.File]::WriteAllText((Join-Path $T 'oa-probe.sh'), "[ -f `"$Tf/oa.flag`" ] || exit 1`n[ -f `"$Tf/oa.flag.seen`" ] && exit 0`n: >`"$Tf/oa.flag.seen`"; exit 1`n")
    @'
import json, os, re, shutil, subprocess, sys
DN = subprocess.DEVNULL
if sys.stdin is not None and not sys.stdin.isatty():
    sys.stdin.read()
def out(text):
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "result": text,
                      "session_id": "sess-oa", "total_cost_usd": 0.01, "usage": {"input_tokens": 1, "output_tokens": 2}}))
    sys.stdout.flush()
def git(*a):
    subprocess.run(["git"] + list(a), stdout=DN, check=True)
tp, pp = os.path.join("loopster", "TASKS.md"), os.path.join("loopster", "PROGRESS.md")
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]*)\*\*", open(tp, encoding="utf-8").read())
step = os.environ.get("LOOPSTER_STEP_ID") or (m.group(1) if m else "-")
oa = os.environ["OA"]
open(oa, "a").write(step + "\n")
files = []
if step == "S001":
    if not os.path.exists(oa + ".first"):
        open(oa + ".first", "w").close(); open("s1-work.txt", "w", newline="\n").write("half work\n")
        with open(pp, "a", encoding="utf-8", newline="\n") as f:
            f.write("\n### S001 — ENV_FAULT — now\n- Error: widget missing\n- Kind: owner — install the widget: sudo apt install widget\n"
                    "- Fault scope: step\n- Probe: `%s`\n" % os.environ["OA_PROBE"])
        git("add", pp); git("commit", "-qm", "chore(loopster): env fault S001", "--", pp)
        out("LOOPSTER_ENV_FAULT"); sys.exit(0)
    open(oa + ".restored", "w").write(open("s1-work.txt").read())
    files = ["s1-work.txt"]; git("add", *files)
if step == "S003":
    shutil.copy(os.path.join("loopster", ".state", "blocked.json"), oa + ".bj")
if step == "S004":
    open(os.environ["OA_FLAG"], "w").close()
s = open(tp, encoding="utf-8", newline="").read()
open(tp, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \] \*\*%s\*\*" % step, "- [x] **%s**" % step, s, count=1))
with open(pp, "a", encoding="utf-8", newline="\n") as f:
    f.write("\n### %s — DONE — now\n- Did: stand-in\n" % step)
paths = [tp, pp] + files
git("add", *paths); git("commit", "-qm", "feat: %s [%s]" % (step, step), "--", *paths)
out("STEP_DONE " + step)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/oa_claude.py') -Encoding utf8NoBOM
    @'
import json, sys
mode, path = sys.argv[1], sys.argv[2]
if mode == "bj":  # blocked.json while S003 ran
    b = json.load(open(path, encoding="utf-8"))["blocked"]
    assert len(b) == 1, b
    b = b[0]
    assert (b["step"], b["kind"], b["reason"], b["waited"]) == ("S001", "owner_action", "owner:install the widget: sudo apt install widget", 0), b
    assert b["probe"] == sys.argv[3] and b["held_up"] == ["S002"] and b["parked"]["files"] == ["s1-work.txt"], b
elif mode == "metrics":
    att = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    s1 = [r for r in att if r.get("step") == "S001"]
    assert [r.get("outcome") for r in s1] == ["env_fault", "done"], s1
    assert s1[0].get("env_kind") == "owner_action" and s1[0].get("fault_scope") == "step", s1[0]
    assert str(s1[1].get("returned")) == "1" and str(s1[1].get("unparked")) == "1", s1[1]
else:
    sys.exit("unknown mode")
'@ | Set-Content -LiteralPath (Join-Path $T 'oa_check.py') -Encoding utf8NoBOM
    $script:OaErr = ''
    function OaPy { param([string[]]$A) $o = & $Python -B (Join-Path $T 'oa_check.py') @A 2>&1; if ($LASTEXITCODE -ne 0) { $script:OaErr = ($o | Out-String) }; $LASTEXITCODE -eq 0 }
    function OaText { param([string]$Sfx) if (Test-Path -LiteralPath "$T/oa.order$Sfx") { (@(Get-Content -LiteralPath "$T/oa.order$Sfx") -join ' ') } else { '' } }
    $nf = Join-Path $PWD 'loopster/engine/notify.py'; $keep = [System.IO.File]::ReadAllText($nf)
    "import os, sys`nwith open(os.environ[`"OA_NOTIFY`"], `"a`") as f:`n    f.write(`" `".join(sys.argv[1:]) + `"\n`")`n" | Set-Content -LiteralPath $nf -Encoding utf8NoBOM -NoNewline
    $calls = Join-Path $T 'oa.notify'; [System.IO.File]::WriteAllText($calls, '')
    [void][System.IO.Directory]::CreateDirectory((Join-Path $PWD 'loopster/.state'))
    [System.IO.File]::WriteAllText((Join-Path $PWD 'loopster/.state/connection.json'), "{`"at`": $([DateTimeOffset]::UtcNow.ToUnixTimeSeconds()), `"result`": {`"ok`": true, `"kind`": `"connection`", `"checks`": []}}`n")
    $n0 = LogLines
    $probe = "sh $Tf/oa-probe.sh"
    $E = @{ OA = "$Tf/oa.order"; OA_FLAG = "$Tf/oa.flag"; OA_PROBE = $probe; OA_NOTIFY = $calls; LOOPSTER_CLAUDE_BIN = (Join-Path $T 'bin/oa_claude.py')
        ENV_BACKOFF_MAX = '1s'; LOOPSTER_CONN_MAX_AGE = '86400'; LOOPSTER_BLOCK_AFTER = '1h'; LOOPSTER_NOTIFY = 'on' }
    foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, [string]$E[$k]) }
    $p = Start-Process -FilePath $Pwsh -ArgumentList "-NoProfile -NonInteractive -File `"$(Join-Path $PWD 'loopster/runner.ps1')`"" -RedirectStandardOutput (Join-Path $T 'oa.out') -NoNewWindow -PassThru
    $null = $p.Handle
    $rc = if ($p.WaitForExit(240000)) { $p.ExitCode } else { try { $p.Kill($true) } catch { }; -1 }
    $L = @(Get-Content -LiteralPath loopster/loopster.log | Select-Object -Skip $n0)
    for ($i = 0; $i -lt 50; $i++) { if ((Get-Content -Raw -LiteralPath $calls) -match '--event owner_action') { break }; Start-Sleep -Milliseconds 200 }
    foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $null) }
    $env:LOOPSTER_CLAUDE_BIN = $fixed.LOOPSTER_CLAUDE_BIN
    [System.IO.File]::WriteAllText($nf, $keep)
    $d = @(Get-ChildItem loopster/archive -Directory -Filter '*-oad' -ErrorAction SilentlyContinue); $A = if ($d.Count) { $d[0].FullName } else { Join-Path $PWD 'loopster' }
    Check "owner action: order S001 S003 S004 S001 S002; the parked step ran next once its probe passed (rc=$rc)" {
        ($rc -eq 0) -and ((OaText '') -ceq 'S001 S003 S004 S001 S002') -and ((OaText '.restored') -ceq 'half work') } { "order: $(OaText '')"; $L }
    Check 'owner action: set aside at once (no back-off wait, no clock), skip ahead, waiting for owner, unblocked, unpark, in order' {
        $keys = @($L | ForEach-Object { if ($_ -cmatch "^\[[^]]*\] (blocked: S001|skip ahead: S003|waiting for owner: S001|unblocked: S001|unpark: S001)") { $Matches[1] } })
        (($keys -join '|') -ceq 'blocked: S001|skip ahead: S003|waiting for owner: S001|unblocked: S001|unpark: S001') -and
        (@($L | Where-Object { $_ -cmatch "blocked: S001 $em owner action: install the widget: sudo apt install widget; set aside at once \(Kind: owner\); parked 1 files on loopster/parked/S001$" }).Count -eq 1) -and
        (@($L | Where-Object { $_ -cmatch 'skip ahead: S003 \(S001 blocked; held up: S002\)$' }).Count -eq 1) -and
        (@($L | Where-Object { $_ -cmatch "blocked check: S001 $em still failing \(waits for the owner; probe sh .* exited 1\)$" }).Count -ge 1) -and
        (@($L | Where-Object { $_ -cmatch 'waiting for owner: S001 \(install the widget: sudo apt install widget\)$' }).Count -eq 1) -and
        (@($L | Where-Object { $_ -cmatch "unblocked: S001 $em probe passed; runs next$" }).Count -eq 1) -and
        (@($L | Where-Object { $_ -cmatch "unpark: S001 $em restored 1 files from loopster/parked/S001$" }).Count -eq 1) -and
        -not @($L | Where-Object { $_ -cmatch 'environment fault \(worker|park failed|same fault' }).Count } { $L | Where-Object { $_ -match 'blocked|skip ahead|owner|unpark|fault' } }
    Check 'owner action: blocked.json while S003 ran: kind owner_action, reason owner:<what>, the entry''s probe, held up S002, 1 parked file' {
        OaPy @('bj', "$T/oa.order.bj", $probe) } { $script:OaErr; Get-Content -LiteralPath "$T/oa.order.bj" -ErrorAction SilentlyContinue }
    Check 'owner action: BLOCKED entry says set aside at once; owner-queue line names the action and the probe; notify owner_action (not blocked)' {
        $pl = @(Get-Content -LiteralPath (Join-Path $A 'PROGRESS.md')); $oq = @(Get-Content -LiteralPath loopster/OWNER_QUEUE.md); $c = Get-Content -Raw -LiteralPath $calls
        ($pl -ccontains '- Did: runner set the step aside at once: the worker reported an action only the owner can take (Kind: owner): install the widget: sudo apt install widget') -and
        ($pl -ccontains '- Held up: S002 (they depend on it); next: S003 (skip ahead)') -and
        (@($oq | Where-Object { $_.Contains("oad S001 owner action $md owner: install the widget: sudo apt install widget (Loopster runs it again by itself once ``sh ") }).Count -eq 1) -and
        ($c -cmatch '(?m)emit --event owner_action --program oad --step S001 --detail S001 owner action; held up: 1\r?$') -and -not $c.Contains('--event blocked ') } {
        Get-Content -LiteralPath (Join-Path $A 'PROGRESS.md') | Select-Object -Last 25; Get-Content -LiteralPath loopster/OWNER_QUEUE.md; Get-Content -LiteralPath $calls }
    Check 'owner action: metrics: S001 env_fault env_kind=owner_action fault_scope=step, then its return done returned=1 unparked=1' {
        OaPy @('metrics', (Join-Path $A 'metrics.jsonl')) } { $script:OaErr }
    # -- LOOPSTER_PARALLEL=2 (review S009, 4.7 S009b; the twin of the selftest.sh case): S001 and S003 (par) run on
    # workers. S001's handoff is ENV_FAULT with `- Kind: owner — …` and its probe only in the `--- probe` section, half
    # work left in its worktree: par_finish sets it aside at once (kind owner_action, worktree kept, no clock), S002
    # (after:S001) is held, S003 runs on. S003 waits for the block, snapshots blocked.json and the kept worktree, then
    # makes the probe pass. After S003 the re-check unblocks S001: it returns on its kept worktree and finishes, then S002.
    @'
import json, os, re, shutil, subprocess, sys, time
DN = subprocess.DEVNULL
if sys.stdin is not None and not sys.stdin.isatty():
    sys.stdin.read()
def out(text):
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "result": text,
                      "session_id": "sess-op", "total_cost_usd": 0.01, "usage": {"input_tokens": 1, "output_tokens": 2}}))
    sys.stdout.flush()
def git(*a):
    subprocess.run(["git"] + list(a), stdout=DN, check=True)
tp, pp = os.path.join("loopster", "TASKS.md"), os.path.join("loopster", "PROGRESS.md")
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]*)\*\*", open(tp, encoding="utf-8").read())
step = os.environ.get("LOOPSTER_STEP_ID") or (m.group(1) if m else "-")
op, main = os.environ["OP"], os.environ["OP_MAIN"]
open(op, "a").write(step + "\n")
if os.environ.get("LOOPSTER_PARALLEL_WORKER") == "1":
    wt = os.path.join(main, "loopster", ".worktrees", step)
    open(op + ".wt", "a").write("%s %s\n" % (step, "wt" if os.path.isdir(wt) and os.path.samefile(os.getcwd(), wt) else os.getcwd()))
    hd = os.path.join("loopster", ".state", "handoff"); os.makedirs(hd, exist_ok=True)
    def handoff(text):
        with open(os.path.join(hd, step + ".md"), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    if step == "S001" and not os.path.exists(op + ".first"):
        open(op + ".first", "w").close(); open("s1-work.txt", "w", newline="\n").write("half work\n")
        handoff("status: ENV_FAULT\nmarker: LOOPSTER_ENV_FAULT\n--- progress\n### S001 — ENV_FAULT — 2026-12-07 10:00 UTC\n- Did: nothing yet\n"
                "- Error: widget missing\n- Kind: owner — install the widget: sudo apt install widget\n- Fault scope: step\n--- probe\n%s\n" % os.environ["OP_PROBE"])
        out("LOOPSTER_ENV_FAULT"); sys.exit(0)
    files = ["out-%s.txt" % step]
    open(files[0], "w").write(step + "\n")
    if step == "S001":
        open(op + ".restored", "w").write(open("s1-work.txt").read() if os.path.exists("s1-work.txt") else "")
        files.append("s1-work.txt")
    if step == "S003":
        bj = os.path.join(main, "loopster", ".state", "blocked.json")
        for _ in range(150):
            try:
                if '"owner_action"' in open(bj, encoding="utf-8").read():
                    break
            except OSError:
                pass
            time.sleep(0.2)
        if os.path.exists(bj):
            shutil.copy(bj, op + ".bj")
        kw = os.path.join(main, "loopster", ".worktrees", "S001", "s1-work.txt")
        open(op + ".kept", "w").write(open(kw).read() if os.path.exists(kw) else "")
        open(os.environ["OP_FLAG"], "w").close()
    git("add", *files); git("commit", "-qm", "feat: %s [%s]" % (step, step), "--", *files)
    handoff("status: DONE\nmarker: STEP_DONE %s\n--- progress\n### %s — DONE — 2026-12-07 10:00 UTC\n- Did: stand-in\n- Verified: true\n"
            "- Commit: see git log\n- Handoff: none\n" % (step, step))
else:
    s = open(tp, encoding="utf-8", newline="").read()
    open(tp, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \] \*\*%s\*\*" % step, "- [x] **%s**" % step, s, count=1))
    with open(pp, "a", encoding="utf-8", newline="\n") as f:
        f.write("\n### %s — DONE — now\n- Did: stand-in\n" % step)
    git("add", tp, pp); git("commit", "-qm", "feat: %s [%s]" % (step, step), "--", tp, pp)
out("STEP_DONE " + step)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/op_claude.py') -Encoding utf8NoBOM
    @'
import json, sys
mode, path = sys.argv[1], sys.argv[2]
if mode == "bj":  # blocked.json while S003 ran
    b = json.load(open(path, encoding="utf-8"))["blocked"]
    assert len(b) == 1, b
    b = b[0]
    assert (b["step"], b["kind"], b["reason"], b["waited"]) == ("S001", "owner_action", "owner:install the widget: sudo apt install widget", 0), b
    assert b["probe"] == sys.argv[3] and b["held_up"] == ["S002"], b
    assert b["parked"] == {"worktree": "loopster/.worktrees/S001"}, b
elif mode == "metrics":
    att = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    s1 = [r for r in att if r.get("step") == "S001"]
    assert [r.get("outcome") for r in s1] == ["env_fault", "done"], s1
    assert s1[0].get("env_kind") == "owner_action" and s1[0].get("fault_scope") == "step", s1[0]
    assert s1[0].get("worker") in ("w1", "w2") and s1[0].get("worktree") is True, s1[0]
    assert str(s1[1].get("returned")) == "1" and s1[1].get("worker") in ("w1", "w2") and s1[1].get("merge") == "ff", s1[1]
else:
    sys.exit("unknown mode")
'@ | Set-Content -LiteralPath (Join-Path $T 'op_check.py') -Encoding utf8NoBOM
    function OpPy { param([string[]]$A) $o = & $Python -B (Join-Path $T 'op_check.py') @A 2>&1; if ($LASTEXITCODE -ne 0) { $script:OaErr = ($o | Out-String) }; $LASTEXITCODE -eq 0 }
    function OpText { param([string]$Sfx) if (Test-Path -LiteralPath "$T/op.order$Sfx") { (@(Get-Content -LiteralPath "$T/op.order$Sfx") -join ' ') } else { '' } }
    $txt = "# Loop tasks - opp`n`n## Context loading`n- none`n`n## T1`n`n- [ ] **S001** {rung:opus-high par} Needs the widget. Verify: true`n" +
        "- [ ] **S002** {rung:opus-high after:S001} Uses it. Verify: true`n- [ ] **S003** {rung:opus-high par} Other. Verify: true`n"
    [System.IO.File]::WriteAllText((Join-Path $T 'opp.md'), $txt)
    [void](Invoke-KitScript loopster/new_program.ps1 opp (Join-Path $T 'opp.md') -NoStart)
    [System.IO.File]::WriteAllText((Join-Path $T 'op-probe.sh'), "[ -f `"$Tf/op.flag`" ]`n")
    "import os, sys`nwith open(os.environ[`"OA_NOTIFY`"], `"a`") as f:`n    f.write(`" `".join(sys.argv[1:]) + `"\n`")`n" | Set-Content -LiteralPath $nf -Encoding utf8NoBOM -NoNewline
    $calls = Join-Path $T 'op.notify'; [System.IO.File]::WriteAllText($calls, '')
    [System.IO.File]::WriteAllText((Join-Path $PWD 'loopster/.state/connection.json'), "{`"at`": $([DateTimeOffset]::UtcNow.ToUnixTimeSeconds()), `"result`": {`"ok`": true, `"kind`": `"connection`", `"checks`": []}}`n")
    $n0 = LogLines
    $probe = "sh $Tf/op-probe.sh"
    $E = @{ OP = "$Tf/op.order"; OP_MAIN = (Get-Location).Path; OP_FLAG = "$Tf/op.flag"; OP_PROBE = $probe; OA_NOTIFY = $calls
        LOOPSTER_CLAUDE_BIN = (Join-Path $T 'bin/op_claude.py'); LOOPSTER_PARALLEL = '2'; ENV_BACKOFF_MAX = '1s'; LOOPSTER_CONN_MAX_AGE = '86400'; LOOPSTER_BLOCK_AFTER = '1h'; LOOPSTER_NOTIFY = 'on' }
    foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, [string]$E[$k]) }
    $p = Start-Process -FilePath $Pwsh -ArgumentList "-NoProfile -NonInteractive -File `"$(Join-Path $PWD 'loopster/runner.ps1')`"" -RedirectStandardOutput (Join-Path $T 'op.out') -NoNewWindow -PassThru
    $null = $p.Handle
    $rc = if ($p.WaitForExit(240000)) { $p.ExitCode } else { try { $p.Kill($true) } catch { }; -1 }
    $L = @(Get-Content -LiteralPath loopster/loopster.log | Select-Object -Skip $n0)
    for ($i = 0; $i -lt 50; $i++) { if ((Get-Content -Raw -LiteralPath $calls) -match '--event unblocked') { break }; Start-Sleep -Milliseconds 200 }
    foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $null) }
    $env:LOOPSTER_CLAUDE_BIN = $fixed.LOOPSTER_CLAUDE_BIN
    [System.IO.File]::WriteAllText($nf, $keep)
    $d = @(Get-ChildItem loopster/archive -Directory -Filter '*-opp' -ErrorAction SilentlyContinue); $A = if ($d.Count) { $d[0].FullName } else { Join-Path $PWD 'loopster' }
    Check "owner action, parallel: S001 and S003 on workers, S001 returns on its kept worktree with its half work, then S002 (rc=$rc)" {
        $o = @(if (Test-Path -LiteralPath "$T/op.order") { Get-Content -LiteralPath "$T/op.order" })
        ($rc -eq 0) -and ((@($o | Select-Object -First 2 | Sort-Object) -join ' ') -ceq 'S001 S003') -and ((@($o | Select-Object -Skip 2) -join ' ') -ceq 'S001 S002') -and
        (@(Get-Content -LiteralPath "$T/op.order.wt" -ErrorAction SilentlyContinue | Where-Object { $_ -ceq 'S001 wt' }).Count -eq 2) -and
        ((OpText '.restored') -ceq 'half work') -and ((OpText '.kept') -ceq 'half work') } { "order: $(OpText '')"; "wt: $(OpText '.wt')"; $L }
    Check 'owner action, parallel: set aside at once with the worktree kept (no clock, no dispatch hold), unblocked by the probe, dispatched again, in order' {
        $keys = @($L | ForEach-Object { if ($_ -cmatch "^\[[^]]*\] (blocked: S001|step done: S003|unblocked|dispatch: S00[12])") { $Matches[1] } })
        (($keys -join '|') -ceq 'dispatch: S001|blocked: S001|step done: S003|unblocked|dispatch: S001|dispatch: S002') -and
        (@($L | Where-Object { $_ -cmatch "blocked: S001 $em owner action: install the widget: sudo apt install widget; set aside at once \(Kind: owner\); work kept in worktree loopster/\.worktrees/S001$" }).Count -eq 1) -and
        (@($L | Where-Object { $_ -cmatch "unblocked: S001 $em probe passed; runs next$" }).Count -eq 1) -and
        -not @($L | Where-Object { $_ -cmatch 'environment fault \(worker|park failed|no new dispatch' }).Count } { "keys: $(@($L | ForEach-Object { if ($_ -cmatch '^\[[^]]*\] (blocked: S001|step done: S003|unblocked|dispatch: S00[12])') { $Matches[1] } }) -join '|')"; $L | Where-Object { $_ -match 'blocked|dispatch|owner|fault|step done' } }
    Check 'owner action, parallel: blocked.json while S003 ran: kind owner_action, the handoff''s probe, held up S002, the worktree kept' {
        OpPy @('bj', "$T/op.order.bj", $probe) } { $script:OaErr; Get-Content -LiteralPath "$T/op.order.bj" -ErrorAction SilentlyContinue }
    Check 'owner action, parallel: BLOCKED entry and owner-queue line; notify owner_action (not blocked); metrics env_fault owner_action then done returned=1; clean end' {
        $pl = @(Get-Content -LiteralPath (Join-Path $A 'PROGRESS.md')); $oq = @(Get-Content -LiteralPath loopster/OWNER_QUEUE.md); $c = Get-Content -Raw -LiteralPath $calls
        ($pl -ccontains '- Did: runner set the step aside at once: the worker reported an action only the owner can take (Kind: owner): install the widget: sudo apt install widget') -and
        ($pl -ccontains '- Parked: work kept in worktree loopster/.worktrees/S001 (branch loopster/S001)') -and
        (@($oq | Where-Object { $_.Contains("opp S001 owner action $md owner: install the widget: sudo apt install widget") }).Count -eq 1) -and
        $c.Contains('emit --event owner_action --program opp --step S001 ') -and -not $c.Contains('--event blocked ') -and
        (OpPy @('metrics', (Join-Path $A 'metrics.jsonl'))) -and ((Get-Content -Raw -LiteralPath (Join-Path $A 'TASKS.md')) -cmatch '(?m)^- \[x\] \*\*S002\*\*') -and
        -not @(Get-ChildItem -LiteralPath loopster/.worktrees -Force -ErrorAction SilentlyContinue).Count -and -not (git branch --list 'loopster/*') -and (IsClean) } {
        $script:OaErr; Get-Content -LiteralPath (Join-Path $A 'PROGRESS.md') | Select-Object -Last 25; Get-Content -LiteralPath loopster/OWNER_QUEUE.md; Get-Content -LiteralPath $calls; git status --short; git branch --list 'loopster/*' }
  }
  'needs' {
    $env:LOOPSTER_PARALLEL = '1'   # file order on the main tree (4.13: the default is auto)
    # kit 4.7 (S006, OWNER-UX 6d.2; the twin of selftest.sh section needs): S001 needs file:widget.txt, which is
    # missing: blocked before any session (kind needs, nothing parked), S002 (after:S001) held up, S003 runs and
    # provides the file; the re-check runs the needs check, S001 runs, then S002. S001 gets exactly one session.
    BaseRepo -Ready
    $txt = "# Loop tasks - ndp`n`n## Context loading`n- none`n`n## T1`n`n- [ ] **S001** {rung:opus-high par needs:file:widget.txt} Needs the widget. Verify: true`n" +
        "- [ ] **S002** {rung:opus-high after:S001} Uses it. Verify: true`n- [ ] **S003** {rung:opus-high par} Provides it. Verify: true`n"
    [System.IO.File]::WriteAllText((Join-Path $T 'ndp.md'), $txt)
    $np = "$((Invoke-KitScript loopster/new_program.ps1 ndp (Join-Path $T 'ndp.md') -NoStart).Out)"
    $Tf = $T -replace '\\', '/'; $em = [char]0x2014; $md = [char]0xB7
    @'
import json, os, re, shutil, subprocess, sys
DN = subprocess.DEVNULL
if sys.stdin is not None and not sys.stdin.isatty():
    sys.stdin.read()
def git(*a):
    subprocess.run(["git"] + list(a), stdout=DN, check=True)
tp, pp = os.path.join("loopster", "TASKS.md"), os.path.join("loopster", "PROGRESS.md")
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]*)\*\*", open(tp, encoding="utf-8").read())
step = os.environ.get("LOOPSTER_STEP_ID") or (m.group(1) if m else "-")
nd = os.environ["ND"]
open(nd, "a").write(step + "\n")
files = []
if step == "S003":
    shutil.copy(os.path.join("loopster", ".state", "blocked.json"), nd + ".bj")
    open("widget.txt", "w", newline="\n").write("widget\n"); files = ["widget.txt"]; git("add", *files)
s = open(tp, encoding="utf-8", newline="").read()
open(tp, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \] \*\*%s\*\*" % step, "- [x] **%s**" % step, s, count=1))
with open(pp, "a", encoding="utf-8", newline="\n") as f:
    f.write("\n### %s — DONE — now\n- Did: stand-in\n" % step)
paths = [tp, pp] + files
git("add", *paths); git("commit", "-qm", "feat: %s [%s]" % (step, step), "--", *paths)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "result": "STEP_DONE " + step,
                  "session_id": "sess-nd", "total_cost_usd": 0.01, "usage": {"input_tokens": 1, "output_tokens": 2}}))
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/nd_claude.py') -Encoding utf8NoBOM
    $nf = Join-Path $PWD 'loopster/engine/notify.py'; $keep = [System.IO.File]::ReadAllText($nf)
    "import os, sys`nwith open(os.environ[`"ND_NOTIFY`"], `"a`") as f:`n    f.write(`" `".join(sys.argv[1:]) + `"\n`")`n" | Set-Content -LiteralPath $nf -Encoding utf8NoBOM -NoNewline
    $calls = Join-Path $T 'nd.notify'; [System.IO.File]::WriteAllText($calls, '')
    [void][System.IO.Directory]::CreateDirectory((Join-Path $PWD 'loopster/.state'))
    [System.IO.File]::WriteAllText((Join-Path $PWD 'loopster/.state/connection.json'), "{`"at`": $([DateTimeOffset]::UtcNow.ToUnixTimeSeconds()), `"result`": {`"ok`": true, `"kind`": `"connection`", `"checks`": []}}`n")
    $n0 = LogLines
    $E = @{ ND = "$Tf/nd.order"; ND_NOTIFY = $calls; LOOPSTER_CLAUDE_BIN = (Join-Path $T 'bin/nd_claude.py')
        ENV_BACKOFF_MAX = '1s'; LOOPSTER_CONN_MAX_AGE = '86400'; LOOPSTER_BLOCK_AFTER = '1h'; LOOPSTER_NOTIFY = 'on' }
    foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, [string]$E[$k]) }
    $p = Start-Process -FilePath $Pwsh -ArgumentList "-NoProfile -NonInteractive -File `"$(Join-Path $PWD 'loopster/runner.ps1')`"" -RedirectStandardOutput (Join-Path $T 'nd.out') -NoNewWindow -PassThru
    $null = $p.Handle
    $rc = if ($p.WaitForExit(240000)) { $p.ExitCode } else { try { $p.Kill($true) } catch { }; -1 }
    $L = @(Get-Content -LiteralPath loopster/loopster.log | Select-Object -Skip $n0)
    foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $null) }
    $env:LOOPSTER_CLAUDE_BIN = $fixed.LOOPSTER_CLAUDE_BIN
    [System.IO.File]::WriteAllText($nf, $keep)
    $d = @(Get-ChildItem loopster/archive -Directory -Filter '*-ndp' -ErrorAction SilentlyContinue); $A = if ($d.Count) { $d[0].FullName } else { Join-Path $PWD 'loopster' }
    $order = if (Test-Path -LiteralPath "$T/nd.order") { (@(Get-Content -LiteralPath "$T/nd.order") -join ' ') } else { '' }
    Check 'needs: plan checker lists the step''s needs at install' { $np.Contains('plan_lint: note S001: needs: file:widget.txt') } { $np }
    Check "needs: order S003 S001 S002 (no session for S001 while unmet; rc=$rc)" { ($rc -eq 0) -and ($order -ceq 'S003 S001 S002') } { "order: $order"; $L }
    Check 'needs: blocked before any session, skip ahead, unblocked by the needs check, in order' {
        $keys = @($L | ForEach-Object { if ($_ -cmatch "^\[[^]]*\] (blocked: S001|skip ahead: S003|unblocked: S001)") { $Matches[1] } })
        (($keys -join '|') -ceq 'blocked: S001|skip ahead: S003|unblocked: S001') -and
        (@($L | Where-Object { $_ -cmatch "blocked: S001 $em needs: file:widget.txt: widget.txt is missing $em fix: provide widget.txt; set aside before any session; nothing to park$" }).Count -eq 1) -and
        (@($L | Where-Object { $_ -cmatch 'skip ahead: S003 \(S001 blocked; held up: S002\)$' }).Count -eq 1) -and
        (@($L | Where-Object { $_ -cmatch "unblocked: S001 $em needs met; runs next$" }).Count -eq 1) } { $L | Where-Object { $_ -match 'blocked|skip ahead|needs|fault' } }
    Check 'needs: blocked.json while S003 ran: kind needs, the needs check as probe, held up S002, nothing parked' {
        $b = @((Get-Content -Raw -LiteralPath "$T/nd.order.bj" -ErrorAction SilentlyContinue | ConvertFrom-Json).blocked)
        ($b.Count -eq 1) -and ($b[0].step -ceq 'S001') -and ($b[0].kind -ceq 'needs') -and $b[0].reason.StartsWith('needs:file:widget.txt: widget.txt is missing') -and
        ($b[0].probe -ceq 'python3 -B loopster/engine/needs.py check --tasks loopster/TASKS.md --step S001') -and ((@($b[0].held_up) -join ',') -ceq 'S002') -and -not $b[0].parked } {
        Get-Content -LiteralPath "$T/nd.order.bj" -ErrorAction SilentlyContinue }
    Check 'needs: BLOCKED entry, owner-queue line with the fix, notify owner_action' {
        $pl = @(Get-Content -LiteralPath (Join-Path $A 'PROGRESS.md')); $oq = @(Get-Content -LiteralPath loopster/OWNER_QUEUE.md); $c = Get-Content -Raw -LiteralPath $calls
        ($pl -ccontains "- Did: runner set the step aside before starting it: its needs: prerequisites are missing: file:widget.txt: widget.txt is missing $em fix: provide widget.txt") -and
        (@($oq | Where-Object { $_.Contains("ndp S001 needs $md owner: provide file:widget.txt: widget.txt is missing $em fix: provide widget.txt (Loopster runs it by itself once ") }).Count -eq 1) -and
        ($c -cmatch '(?m)emit --event owner_action --program ndp --step S001 ') } {
        Get-Content -LiteralPath (Join-Path $A 'PROGRESS.md') | Select-Object -Last 25; Get-Content -LiteralPath loopster/OWNER_QUEUE.md; Get-Content -LiteralPath $calls }
  }
  'tests' {
    # kit 4.7 (S008, OWNER-UX 6n; the twin of selftest.sh section tests): four steps, one per level, LOOPSTER_TESTS=fast:
    # S001 (no tag) fast from LOOPSTER_TESTS, S002 {tests:off} from the tag, S003 {tests:smart} but `changed` from an
    # owner override (S008a, 6n.1), S004 (a review step) full from LOOPSTER_TESTS_AT_REVIEW. The stand-in claude records
    # the prompt's "Tests for this step:" line (stdin), LOOPSTER_TESTS_LEVEL and the current file's tests= line; the
    # metrics lines carry tests= and tests_from=.
    BaseRepo -Ready
    $txt = "# Loop tasks - tlp`n`n## Context loading`n- none`n`n## T1`n`n- [ ] **S001** {rung:opus-high} Plain. Verify: true`n" +
        "- [ ] **S002** {rung:opus-high tests:off} Label. Verify: true`n- [ ] **S003** {rung:opus-high tests:smart} Code. Verify: true`n" +
        "- [ ] **S004** {rung:opus-high} T1 review: read the diff. May insert follow-up steps. Verify: true`n"
    [System.IO.File]::WriteAllText((Join-Path $T 'tlp.md'), $txt)
    $np = "$((Invoke-KitScript loopster/new_program.ps1 tlp (Join-Path $T 'tlp.md') -NoStart).Out)"
    $ov = & $Python -B loopster/controls.py --loop-dir loopster override set --program tlp --target S003 --tests changed 2>&1 | Out-String
    $Tf = $T -replace '\\', '/'
    @'
import json, os, re, subprocess, sys
DN = subprocess.DEVNULL
prompt = sys.stdin.read() if sys.stdin is not None and not sys.stdin.isatty() else ""
def git(*a):
    subprocess.run(["git"] + list(a), stdout=DN, check=True)
tp, pp = os.path.join("loopster", "TASKS.md"), os.path.join("loopster", "PROGRESS.md")
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]*)\*\*", open(tp, encoding="utf-8").read())
step = m.group(1) if m else "-"
lines = re.findall(r"(?m)^Tests for this step: [a-z]* \(set by [A-Za-z_0-9:]*\)", prompt)
cur = [x for x in open(os.path.join("loopster", ".state", "current"), encoding="utf-8").read().splitlines() if x.startswith("tests=")]
with open(os.environ["TL"], "a", encoding="utf-8", newline="\n") as f:
    f.write("%s|%s|%s|%d|%s\n" % (step, lines[0] if lines else "", os.environ.get("LOOPSTER_TESTS_LEVEL", ""), len(lines), cur[0] if cur else ""))
s = open(tp, encoding="utf-8", newline="").read()
open(tp, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \] \*\*%s\*\*" % step, "- [x] **%s**" % step, s, count=1))
with open(pp, "a", encoding="utf-8", newline="\n") as f:
    f.write("\n### %s — DONE — now\n- Did: stand-in\n" % step)
git("add", tp, pp); git("commit", "-qm", "feat: %s [%s]" % (step, step), "--", tp, pp)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "result": "STEP_DONE " + step,
                  "session_id": "sess-tl", "total_cost_usd": 0.01, "usage": {"input_tokens": 1, "output_tokens": 2}}))
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/tl_claude.py') -Encoding utf8NoBOM
    $E = @{ TL = "$Tf/tl.out"; LOOPSTER_CLAUDE_BIN = (Join-Path $T 'bin/tl_claude.py'); LOOPSTER_TESTS = 'fast' }
    foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, [string]$E[$k]) }
    $p = Start-Process -FilePath $Pwsh -ArgumentList "-NoProfile -NonInteractive -File `"$(Join-Path $PWD 'loopster/runner.ps1')`"" -RedirectStandardOutput (Join-Path $T 'tl.stdout') -NoNewWindow -PassThru
    $null = $p.Handle
    $rc = if ($p.WaitForExit(240000)) { $p.ExitCode } else { try { $p.Kill($true) } catch { }; -1 }
    foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $null) }
    $env:LOOPSTER_CLAUDE_BIN = $fixed.LOOPSTER_CLAUDE_BIN
    $got = if (Test-Path -LiteralPath "$T/tl.out") { @(Get-Content -LiteralPath "$T/tl.out") -join "`n" } else { '' }
    $want = "S001|Tests for this step: fast (set by LOOPSTER_TESTS)|fast|1|tests=fast`nS002|Tests for this step: off (set by tag)|off|1|tests=off`n" +
        "S003|Tests for this step: changed (set by override:S003)|changed|1|tests=changed`nS004|Tests for this step: full (set by LOOPSTER_TESTS_AT_REVIEW)|full|1|tests=full"
    Check 'tests: the plan checker accepts {tests:off} and {tests:smart}' { -not $np.Contains('plan_lint: error') } { $np }
    Check "tests: each step's prompt line, LOOPSTER_TESTS_LEVEL and current file: fast from LOOPSTER_TESTS, off from the tag, changed from an override over the tag, full at review (rc=$rc)" { ($rc -eq 0) -and ($got -ceq $want) } { $got; $np; $ov }
    $mc = @'
import glob, json, sys
r = {x.get("step"): x for f in glob.glob("loopster/archive/*-tlp/metrics.jsonl") + glob.glob("loopster/metrics.jsonl") for x in map(json.loads, filter(str.strip, open(f, encoding="utf-8")))}
ok = (r["S003"].get("tests"), r["S003"].get("tests_from")) == ("changed", "override:S003") and (r["S001"].get("tests"), r["S001"].get("tests_from")) == ("fast", "LOOPSTER_TESTS")
print("ok" if ok else json.dumps([r.get("S001"), r.get("S003")]))
'@
    $mo = "$(& $Python -B -c $mc 2>&1)".Trim()
    Check 'tests: the metrics lines record the level and its source (tests, tests_from)' { $mo -ceq 'ok' } { $mo }
    # Scheduled full test (4.7 S008b, OWNER-UX 6n.1 item 5): LOOPSTER_TESTS_FINAL=program puts S002ft before the release
    # topic of the installed program; build inserts one into a program queued while the queue is empty and none into
    # the next; a program that already has one gets no second.
    $ftq = "# Loop tasks - ftq`n`n## Context loading`n- none`n`n## T1`n`n- [ ] **S001** {rung:opus-high} One. Verify: true`n"
    [System.IO.File]::WriteAllText((Join-Path $T 'ftp.md'), "# Loop tasks - ftp`n`n## Context loading`n- none`n`n## T1`n`n" +
        "- [ ] **S001** {rung:opus-high} One. Verify: true`n- [ ] **S002** {rung:opus-high} Two. Verify: true`n`n" +
        "## T2 - Release`n`n- [ ] **S003** {rung:opus-high} Ship. Verify: true`n")
    [System.IO.File]::WriteAllText((Join-Path $T 'ftq.md'), $ftq)
    [System.IO.File]::WriteAllText((Join-Path $T 'fts.md'), $ftq + "- [ ] **S001ft** {rung:opus-high} Full test. Verify: true`n")
    $ftOut = ''
    foreach ($run in @(@('ftp', 'ftp', 'program', 'opus-xhigh'), @('ftq', 'ftq', 'build', ''), @('ftr', 'ftq', 'build', ''), @('fts', 'fts', 'program', ''))) {
        $env:LOOPSTER_TESTS_FINAL = $run[2]; $env:LOOPSTER_TESTS_FINAL_RUNG = $run[3]
        $ftOut += "$((Invoke-KitScript loopster/new_program.ps1 $run[0] (Join-Path $T "$($run[1]).md") -NoStart).Out)"
    }
    $env:LOOPSTER_TESTS_FINAL = $null; $env:LOOPSTER_TESTS_FINAL_RUNG = $null
    $tk = [System.IO.File]::ReadAllText((Join-Path $PWD 'loopster/TASKS.md'))
    $ids = @([regex]::Matches($tk, '(?m)^(?:- \[ \] \*\*(S[0-9a-z]+)\*\*|## (T2) )') | ForEach-Object { if ($_.Groups[1].Success) { $_.Groups[1].Value } else { $_.Groups[2].Value } }) -join ' '
    Check 'tests: LOOPSTER_TESTS_FINAL=program puts S002ft on its rung before the release topic' {
        ($ids -ceq 'S001 S002 S002ft T2 S003') -and $tk.Contains('**S002ft** {rung:opus-xhigh ') } { $ids; $ftOut }
    $qt = { param($n) [System.IO.File]::ReadAllText(@(Get-ChildItem -LiteralPath loopster/queue -Filter "*-$n.md")[0].FullName) }
    Check 'tests: LOOPSTER_TESTS_FINAL=build: one full test in the program queued while the queue is empty, none in the next, no second in a program that has one' {
        ([regex]::Matches((& $qt 'ftq'), '\*\*S001ft\*\*').Count -eq 1) -and -not (& $qt 'ftr').Contains('ft**') -and
        ([regex]::Matches((& $qt 'fts'), 'ft\*\*').Count -eq 1) } { $ftOut; Get-ChildItem -LiteralPath loopster/queue -Name }
  }
  'signin' {
    # kit 4.7 (S007, OWNER-UX 6d.3; the twin of selftest.sh section signin): a stand-in claude whose `auth status`
    # prints an expiry warning (2 days): one `sign-in expiring:` log line, one committed owner-queue line, one
    # signin_expiring event, loopster/.state/signin.json; a second program run the same day does not check again.
    BaseRepo -Ready
    $Tf = $T -replace '\\', '/'
    @'
import json, os, re, subprocess, sys
DN = subprocess.DEVNULL
if sys.argv[1:3] == ["auth", "status"]:
    open(os.environ["SI"] + ".auth", "a").write("auth\n")
    print("Logged in. Warning: your sign-in expires in 2 days"); sys.exit(0)
if sys.stdin is not None and not sys.stdin.isatty():
    sys.stdin.read()
def git(*a):
    subprocess.run(["git"] + list(a), stdout=DN, check=True)
tp, pp = os.path.join("loopster", "TASKS.md"), os.path.join("loopster", "PROGRESS.md")
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]*)\*\*", open(tp, encoding="utf-8").read())
step = m.group(1) if m else "-"
s = open(tp, encoding="utf-8", newline="").read()
open(tp, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \] \*\*%s\*\*" % step, "- [x] **%s**" % step, s, count=1))
with open(pp, "a", encoding="utf-8", newline="\n") as f:
    f.write("\n### %s — DONE — now\n- Did: stand-in\n" % step)
git("add", tp, pp); git("commit", "-qm", "feat: %s [%s]" % (step, step), "--", tp, pp)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "result": "STEP_DONE " + step,
                  "session_id": "sess-si", "total_cost_usd": 0.01, "usage": {"input_tokens": 1, "output_tokens": 2}}))
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/si_claude.py') -Encoding utf8NoBOM
    $nf = Join-Path $PWD 'loopster/engine/notify.py'; $keep = [System.IO.File]::ReadAllText($nf)
    "import os, sys`nwith open(os.environ[`"SI_NOTIFY`"], `"a`") as f:`n    f.write(`" `".join(sys.argv[1:]) + `"\n`")`n" | Set-Content -LiteralPath $nf -Encoding utf8NoBOM -NoNewline
    $calls = Join-Path $T 'si.notify'; [System.IO.File]::WriteAllText($calls, '')
    $n0 = LogLines
    $E = @{ SI = "$Tf/si"; SI_NOTIFY = $calls; LOOPSTER_CLAUDE_BIN = (Join-Path $T 'bin/si_claude.py'); SIGNIN_CHECK = '1'; LOOPSTER_NOTIFY = 'on' }
    foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, [string]$E[$k]) }
    foreach ($prog in @('sia', 'sib')) {
        [System.IO.File]::WriteAllText((Join-Path $T "$prog.md"), "# Loop tasks - $prog`n`n## Context loading`n- none`n`n## T1`n`n- [ ] **S001** {rung:opus-high} One. Verify: true`n")
        $null = Invoke-KitScript loopster/new_program.ps1 $prog (Join-Path $T "$prog.md") -NoStart
        $p = Start-Process -FilePath $Pwsh -ArgumentList "-NoProfile -NonInteractive -File `"$(Join-Path $PWD 'loopster/runner.ps1')`"" -RedirectStandardOutput (Join-Path $T "si-$prog.out") -NoNewWindow -PassThru
        $null = $p.Handle
        if (-not $p.WaitForExit(240000)) { try { $p.Kill($true) } catch { } }
    }
    $L = @(Get-Content -LiteralPath loopster/loopster.log | Select-Object -Skip $n0)
    foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $null) }
    $env:LOOPSTER_CLAUDE_BIN = $fixed.LOOPSTER_CLAUDE_BIN; $env:SIGNIN_CHECK = '0'
    [System.IO.File]::WriteAllText($nf, $keep)
    Check 'signin: log line names the expiry and claude setup-token, once' {
        @($L | Where-Object { $_ -cmatch 'sign-in expiring: Claude Code sign-in expires .* \(in 2 days\); run claude setup-token' }).Count -eq 1 } { $L }
    Check 'signin: one committed owner-queue line, tree clean' {
        $oq = @(Get-Content -LiteralPath loopster/OWNER_QUEUE.md -ErrorAction SilentlyContinue)
        (@($oq | Where-Object { $_ -cmatch 'Claude Code sign-in expires .* sia sign-in . owner: run `claude setup-token`' }).Count -eq 1) -and
        (@(git log --format=%s) -ccontains 'chore(loopster): sign-in expiring') -and -not "$(git status --short)" } { Get-Content -LiteralPath loopster/OWNER_QUEUE.md -ErrorAction SilentlyContinue; git status --short }
    Check 'signin: signin_expiring event sent once; state file; claude auth status ran once in two runs' {
        $c = Get-Content -Raw -LiteralPath $calls
        (([regex]::Matches($c, '--event signin_expiring')).Count -eq 1) -and
        ((Get-Content -Raw -LiteralPath loopster/.state/signin.json) -cmatch '"status": "expiring"') -and
        (@(Get-Content -LiteralPath "$T/si.auth").Count -eq 1) } { Get-Content -LiteralPath $calls; Get-Content -LiteralPath "$T/si.auth" -ErrorAction SilentlyContinue }
  }
  'health' {
    # kit 4.11 (the twin of selftest.sh section health): one program of four steps.
    # S001 ends on the stop flag (no marker); S002 is killed mid-step (the marker stays: stopped unexpectedly); the next
    # start logs and notifies it once and ends on the flag; a stale marker by hand is cleared by start.ps1 -Stop; S003-S004
    # run to nothing left (no marker, still one event). notify.py is a stand-in that logs its arguments.
    BaseRepo -Ready
    @'
import os, shutil, subprocess, sys
try:
    shutil.copyfile(os.path.join("loopster", ".state", "runner-alive"), os.environ["HE_ALIVE"])
except OSError:
    pass
if os.environ.get("HE_STOP"):
    gd = subprocess.run(["git", "rev-parse", "--absolute-git-dir"], capture_output=True, text=True).stdout.strip()
    open(os.path.join(gd, "loop-stop"), "w").close()
sys.exit(subprocess.run([sys.executable, os.environ["HE_FAKE"]] + sys.argv[1:]).returncode)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/he_claude.py') -Encoding utf8NoBOM
    $nf = Join-Path $PWD 'loopster/engine/notify.py'; $keep = [System.IO.File]::ReadAllText($nf)
    "import os, sys`nwith open(os.environ[`"HE_NOTIFY`"], `"a`") as f:`n    f.write(`" `".join(sys.argv[1:]) + `"\n`")`n" | Set-Content -LiteralPath $nf -Encoding utf8NoBOM -NoNewline
    $calls = Join-Path $T 'he.notify'; [System.IO.File]::WriteAllText($calls, '')
    $alive = Join-Path $T 'he.alive'; $AF = Join-Path $PWD 'loopster/.state/runner-alive'
    $E = @{ HE_FAKE = $fixed.LOOPSTER_CLAUDE_BIN; HE_ALIVE = $alive; HE_NOTIFY = $calls; LOOPSTER_CLAUDE_BIN = (Join-Path $T 'bin/he_claude.py'); LOOPSTER_NOTIFY = 'on'; LOOPSTER_BOOT_ID = 'he-boot-1' }
    foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, [string]$E[$k]) }
    $txt = "# Loop tasks - hea`n`n## Context loading`n- none`n`n## T1`n`n"
    foreach ($i in 1..4) { $txt += "- [ ] **S00$i** {rung:opus-high} Step $i. Verify: true`n" }
    [System.IO.File]::WriteAllText((Join-Path $T 'hea.md'), $txt)
    $null = Invoke-KitScript loopster/new_program.ps1 hea (Join-Path $T 'hea.md') -NoStart
    $SF = Join-Path (git rev-parse --absolute-git-dir) 'loop-stop'
    $HeState = { (& $Python -B loopster/engine/health.py runner --loop loopster --json 2>$null | Out-String).Trim() }
    # 1. the stop flag: exit 7, no marker
    $env:HE_STOP = '1'; $r = Invoke-KitScript loopster/runner.ps1; $env:HE_STOP = $null
    Check "health: a stop-flag exit (rc=$($r.Code)) leaves no marker and no alert" { ($r.Code -eq 7) -and -not (Test-Path -LiteralPath $AF) -and ((& $HeState) -eq 'null') } { $r.Out; LogTail }
    Check 'health: the marker while the runner works holds pid, boot, started and kit' {
        $m = Get-Content -Raw -LiteralPath $alive
        ($m -cmatch '(?m)^pid=[0-9]') -and ($m -cmatch '(?m)^boot=he-boot-1\r?$') -and ($m -cmatch '(?m)^started=[0-9]') -and ($m -cmatch '(?m)^kit=') -and ($m -cnotmatch '(?m)^ended=') } { Get-Content -LiteralPath $alive }
    Remove-Item -LiteralPath $SF -Force -ErrorAction SilentlyContinue
    # 2. killed mid-step: the marker stays
    Remove-Item -LiteralPath $alive -Force -ErrorAction SilentlyContinue
    $env:FAKE_SLEEP = '60'
    $p = Start-Process -FilePath $Pwsh -ArgumentList "-NoProfile -NonInteractive -File `"$(Join-Path $PWD 'loopster/runner.ps1')`"" -RedirectStandardOutput (Join-Path $T 'he-run.out') -NoNewWindow -PassThru
    $null = $p.Handle; $env:FAKE_SLEEP = $null
    for ($i = 0; $i -lt 240 -and -not (Test-Path -LiteralPath $alive); $i++) { Start-Sleep -Milliseconds 250 }
    try { $p.Kill($true) } catch { }; [void]$p.WaitForExit(30000)
    Start-Sleep -Milliseconds 500
    $st = & $HeState
    Check 'health: a killed runner leaves its marker: stopped unexpectedly, cause gone' {
        (Test-Path -LiteralPath $AF) -and ($st -match '"cause": "gone"') -and
        ((& $Python -B loopster/engine/health.py runner --loop loopster 2>&1 | Out-String) -match 'Runner: stopped unexpectedly at .*\(it was killed or crashed\)') } { $st; Get-Content -LiteralPath $AF -ErrorAction SilentlyContinue }
    Check 'health: the same marker read on another boot says the computer restarted' {
        $env:LOOPSTER_BOOT_ID = 'he-boot-2'; $o = & $HeState; $env:LOOPSTER_BOOT_ID = 'he-boot-1'; $o -match '"cause": "reboot"' }
    Check 'health: lib.ps1 alive_cause gives the same phrase' { (Lib (Join-Path $PWD 'loopster') "alive_cause '$AF'") -ceq 'it was killed or crashed' }
    # 3. the next start: one log line, one event, a fresh marker that the flag exit removes
    Remove-Item -LiteralPath $alive -Force -ErrorAction SilentlyContinue
    $n0 = LogLines
    $env:HE_STOP = '1'; $r = Invoke-KitScript loopster/runner.ps1; $env:HE_STOP = $null
    $L = @(Get-Content -LiteralPath loopster/loopster.log | Select-Object -Skip $n0)
    Check "health: the next start logs the unexpected stop once (rc=$($r.Code))" {
        @($L | Where-Object { $_ -cmatch 'health: the runner stopped unexpectedly \(last seen .*; it was killed or crashed\); started again' }).Count -eq 1 } { $L }
    Check 'health: one stopped_unexpectedly event with its detail' {
        for ($i = 0; $i -lt 40; $i++) { if ((Get-Content -Raw -LiteralPath $calls) -match 'stopped_unexpectedly') { break }; Start-Sleep -Milliseconds 250 }
        $c = Get-Content -Raw -LiteralPath $calls
        ([regex]::Matches($c, '--event stopped_unexpectedly').Count -eq 1) -and ($c -match '--detail runner stopped at .*: it was killed or crashed; started again') } { Get-Content -LiteralPath $calls }
    Check 'health: the new run wrote a fresh marker (its own pid, no exit lines), and its flag exit removed it' {
        $m = Get-Content -Raw -LiteralPath $alive -ErrorAction SilentlyContinue
        ($m -cmatch '(?m)^pid=[0-9]') -and ($m -cnotmatch '(?m)^(ended|why)=') -and -not (Test-Path -LiteralPath $AF) -and ((& $HeState) -eq 'null') } { $m; Get-Content -LiteralPath $AF -ErrorAction SilentlyContinue }
    # 4. start.ps1 -Stop with no runner clears a stale marker
    Remove-Item -LiteralPath $SF -Force -ErrorAction SilentlyContinue
    [System.IO.File]::WriteAllText($AF, "pid=999999`nboot=he-boot-1`nstarted=1`nkit=x`nended=2`nexit=1`nwhy=error`n")
    $o = (Invoke-KitScript loopster/start.ps1 -Stop).Out
    Check 'health: start.ps1 -Stop with no runner clears a stale marker and says so' {
        -not (Test-Path -LiteralPath $AF) -and ($o -match 'the unexpected stop at .* is cleared: the runner stays stopped, as you asked') } { $o }
    Remove-Item -LiteralPath $SF -Force -ErrorAction SilentlyContinue
    # 4b. MAX_ITERATIONS (exit 3) is an asked-for end: no marker (S003 runs, then the cap ends the run)
    $env:MAX_ITERATIONS = '1'; $r = Invoke-KitScript loopster/runner.ps1; $env:MAX_ITERATIONS = $null
    Check "health: a MAX_ITERATIONS exit (rc=$($r.Code)) leaves no marker and no alert" {
        ($r.Code -eq 3) -and -not (Test-Path -LiteralPath $AF) -and ((& $HeState) -eq 'null') } { $r.Out; LogTail; Get-Content -LiteralPath $AF -ErrorAction SilentlyContinue }
    # 5. nothing left: exit 0 removes the marker; no second event
    $r = Invoke-KitScript loopster/runner.ps1
    Check "health: nothing left (rc=$($r.Code)) leaves no marker; still one event in all" {
        ($r.Code -eq 0) -and -not (Test-Path -LiteralPath $AF) -and ([regex]::Matches((Get-Content -Raw -LiteralPath $calls), 'stopped_unexpectedly').Count -eq 1) } { $r.Out; LogTail; Get-Content -LiteralPath $calls }
    [System.IO.File]::WriteAllText($nf, $keep)
    foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $null) }
    foreach ($k in $fixed.Keys) { [Environment]::SetEnvironmentVariable($k, $fixed[$k]) }
  }
  'pitfalls' {
    # kit 4.7 (S016, FEATURES 18.1 "The runner"; the twin of selftest.sh section pitfalls): three earlier attempts
    # (metrics lines + transcripts in a stand-in Claude config folder) failed on `pytest: command not found` and passed
    # with `python3 -m pytest`. One repository, three programs: LOOPSTER_PITFALLS=off gives no miner call; a facts.md with
    # someone else's uncommitted change is left alone; once it is clean the runner learns the pitfall and commits
    # facts.md and the owner queue (log line, pitfall_learned event, tree clean).
    BaseRepo -Ready
    & $Python -B loopster/engine/knowledge.py skeleton --repo . *> $null
    git add loopster/knowledge; git commit -qm knowledge -- loopster/knowledge
    @'
import datetime, json, os, sys, time
repo, cfg = sys.argv[1], sys.argv[2]
os.makedirs(os.path.join(cfg, "projects", "p"), exist_ok=True)
iso = lambda t: datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
t = int(time.time()) - 3600
for n, step in enumerate(("S101", "S102", "S103"), 1):
    sid, start, rows = f"pit-{n}", t, []
    rows.append({"type": "user", "timestamp": iso(t), "message": {"role": "user", "content": "go"}})
    for i, (cmd, err) in enumerate([("pytest -q tests/", "Exit code 127\n/bin/bash: line 1: pytest: command not found"),
                                    ("python3 -m pytest -q tests/", None)]):
        t += 2
        rows.append({"type": "assistant", "timestamp": iso(t), "message": {"id": f"m{n}{i}", "role": "assistant",
                     "content": [{"type": "tool_use", "id": f"t{n}{i}", "name": "Bash", "input": {"command": cmd}}]}})
        res = {"type": "tool_result", "tool_use_id": f"t{n}{i}", "content": err or "ok"}
        if err:
            res["is_error"] = True
        rows.append({"type": "user", "timestamp": iso(t + 1), "message": {"role": "user", "content": [res]}})
    with open(os.path.join(cfg, "projects", "p", sid + ".jsonl"), "w") as f:
        f.write("".join(json.dumps(r) + "\n" for r in rows))
    with open(os.path.join(repo, "loopster", "metrics.jsonl"), "a") as f:
        f.write(json.dumps({"program": "pit-old", "step": step, "attempt": 1, "started": start, "ended": t + 5,
                            "outcome": "done", "session_id": sid}) + "\n")
    t += 60
'@ | Set-Content -LiteralPath (Join-Path $T 'pit_seed.py') -Encoding utf8NoBOM
    $cfg = Join-Path $T 'pit.cfg'
    & $Python -B (Join-Path $T 'pit_seed.py') . $cfg
    @'
import json, os, re, subprocess, sys
DN = subprocess.DEVNULL
if sys.stdin is not None and not sys.stdin.isatty():
    sys.stdin.read()
def git(*a):
    subprocess.run(["git"] + list(a), stdout=DN, check=True)
tp, pp = os.path.join("loopster", "TASKS.md"), os.path.join("loopster", "PROGRESS.md")
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]*)\*\*", open(tp, encoding="utf-8").read())
step = m.group(1) if m else "-"
s = open(tp, encoding="utf-8", newline="").read()
open(tp, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \] \*\*%s\*\*" % step, "- [x] **%s**" % step, s, count=1))
with open(pp, "a", encoding="utf-8", newline="\n") as f:
    f.write("\n### %s — DONE — now\n- Did: stand-in\n" % step)
git("add", tp, pp); git("commit", "-qm", "feat: %s [%s]" % (step, step), "--", tp, pp)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "result": "STEP_DONE " + step,
                  "session_id": "sess-pit", "total_cost_usd": 0.01, "usage": {"input_tokens": 1, "output_tokens": 2}}))
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/pit_claude.py') -Encoding utf8NoBOM
    $nf = Join-Path $PWD 'loopster/engine/notify.py'; $keep = [System.IO.File]::ReadAllText($nf)
    $calls = Join-Path $T 'pit.notify'; [System.IO.File]::WriteAllText($calls, '')
    $E = @{ CLAUDE_CONFIG_DIR = $cfg; PIT_NOTIFY = $calls; LOOPSTER_CLAUDE_BIN = (Join-Path $T 'bin/pit_claude.py'); LOOPSTER_NOTIFY = 'on' }
    function PitRun { param([string]$Prog, [string]$Pitfalls = '')
        [System.IO.File]::WriteAllText((Join-Path $T "$Prog.md"), "# Loop tasks - $Prog`n`n## Context loading`n- none`n`n## T1`n`n- [ ] **S001** {rung:opus-high} One. Verify: true`n")
        $null = Invoke-KitScript loopster/new_program.ps1 $Prog (Join-Path $T "$Prog.md") -NoStart
        "import os, sys`nwith open(os.environ[`"PIT_NOTIFY`"], `"a`") as f:`n    f.write(`" `".join(sys.argv[1:]) + `"\n`")`n" | Set-Content -LiteralPath $nf -Encoding utf8NoBOM -NoNewline
        foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, [string]$E[$k]) }
        $env:LOOPSTER_PITFALLS = $(if ($Pitfalls) { $Pitfalls } else { $null })
        $n0 = LogLines
        $p = Start-Process -FilePath $Pwsh -ArgumentList "-NoProfile -NonInteractive -File `"$(Join-Path $PWD 'loopster/runner.ps1')`"" -RedirectStandardOutput (Join-Path $T "pit-$Prog.out") -NoNewWindow -PassThru
        $null = $p.Handle
        if (-not $p.WaitForExit(240000)) { try { $p.Kill($true) } catch { } }
        foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $null) }
        $env:LOOPSTER_PITFALLS = $null; $env:LOOPSTER_CLAUDE_BIN = $fixed.LOOPSTER_CLAUDE_BIN
        [System.IO.File]::WriteAllText($nf, $keep)
        return @(Get-Content -LiteralPath loopster/loopster.log | Select-Object -Skip $n0)
    }
    $L = PitRun 'pitoff' 'off'
    Check 'pitfalls: LOOPSTER_PITFALLS=off gives no call: no pitfall line, no state file, facts.md unchanged' {
        (@($L | Where-Object { $_ -cmatch 'pitfall' }).Count -eq 0) -and -not (Test-Path -LiteralPath loopster/.state/pitfalls.json) -and
        ([System.IO.File]::ReadAllText((Join-Path $PWD 'loopster/knowledge/facts.md')) -cnotmatch 'k-pitfalls') -and
        (@($L | Where-Object { $_ -cmatch 'step done: S001' }).Count -eq 1) } { $L }
    $fp = Join-Path $PWD 'loopster/knowledge/facts.md'
    [System.IO.File]::AppendAllText($fp, "`nsomeone else`n"); $dirty = [System.IO.File]::ReadAllText($fp)
    $L = PitRun 'pitdirty'
    Check 'pitfalls: a dirty facts.md is not touched or committed; one log line says so' {
        ([System.IO.File]::ReadAllText($fp) -ceq $dirty) -and
        (@($L | Where-Object { $_ -cmatch 'pitfalls: facts\.md has uncommitted changes; not written' }).Count -eq 1) -and
        (@($L | Where-Object { $_ -cmatch 'pitfall learned' }).Count -eq 0) -and
        (@(git log --format=%s | Where-Object { $_ -cmatch 'pitfall' }).Count -eq 0) -and ("$(git status --short)" -ceq ' M loopster/knowledge/facts.md') } { $L; git status --short }
    git checkout -q -- loopster/knowledge/facts.md
    $L = PitRun 'piton'
    Check 'pitfalls: log line `pitfall learned: <anchor> — <title> (3 confirmations: …)`' {
        @($L | Where-Object { $_ -cmatch 'pitfall learned: k-pit-[0-9a-f]{8} — `pytest` not found → `python3 -m pytest` \(3 confirmations: pit-old S101/1, pit-old S102/1, pit-old S103/1\)' }).Count -eq 1 } { $L }
    Check 'pitfalls: one runner commit of facts.md and the owner queue, tree clean' {
        $c = @(git log --format='%H %s' | Where-Object { $_ -cmatch '^[0-9a-f]+ chore\(loopster\): pitfall learned k-pit-[0-9a-f]{8} \[S001\]$' })
        $files = if ($c.Count -eq 1) { (@(git diff-tree --no-commit-id --name-only -r $c[0].Split(' ')[0]) | Sort-Object -CaseSensitive) -join ' ' } else { '' }
        $facts = [System.IO.File]::ReadAllText($fp)
        ($c.Count -eq 1) -and (($files -ceq 'loopster/OWNER_QUEUE.md loopster/knowledge/facts.md') -or ($files -ceq 'loopster/knowledge/facts.md loopster/OWNER_QUEUE.md')) -and
        $facts.Contains('{#k-pitfalls}') -and $facts.Contains('- Do instead: `python3 -m pytest`.') -and
        (@(Get-Content -LiteralPath loopster/OWNER_QUEUE.md | Where-Object { $_ -cmatch 'pitfall learned: `pytest` not found → `python3 -m pytest` · piton S001 · owner: keep it, or drop it with loopster pitfalls drop k-pit-' }).Count -eq 1) -and
        -not "$(git status --short)" } { git status --short; git log -4 --format=%s; Get-Content -LiteralPath loopster/OWNER_QUEUE.md }
    Check 'pitfalls: pitfall_learned event sent; the owner-queue line is not sent again as owner_queue' {
        $c = Get-Content -Raw -LiteralPath $calls
        (([regex]::Matches($c, '--event pitfall_learned')).Count -eq 1) -and -not $c.Contains('--event owner_queue') } { Get-Content -LiteralPath $calls }
  }
  'guard' {
    # kit 4.7 (S017, FEATURES 18.2; the twin of selftest.sh section guard): the in-session loop guard in
    # runner.ps1. The stand-in claude records its argv, environment (LOOPSTER_GUARD_* and LOOPSTER_STEP_ID), settings file
    # and prompt (stdin); with GD_LOOP=1 its first attempt runs the registered guard hook (pwsh and the script parsed
    # from the PostToolUseFailure command) four times with the same failed Bash call, copies the guard state, outlives
    # two watchdog polls and ends without progress; every other attempt does the step. One repository, one program
    # per run (gd: looping, gdlean: lean, gdoff/gdtb: LOOPSTER_GUARD=0 without and with the turn budget).
    BaseRepo -Ready
    @'
import json, os, re, shutil, subprocess, sys, time
DN = subprocess.DEVNULL
gd = os.environ["GD"]
prompt = sys.stdin.read() if sys.stdin is not None and not sys.stdin.isatty() else ""
p = lambda name: os.path.join(gd, name)
n = (int(open(p("n")).read()) if os.path.exists(p("n")) else 0) + 1
open(p("n"), "w").write(str(n))
a = sys.argv[1:]
open(p("args.%d" % n), "w", encoding="utf-8").write(json.dumps(a))
if "--settings" in a:
    shutil.copy(a[a.index("--settings") + 1], p("set.%d" % n))
open(p("prompt.%d" % n), "w", encoding="utf-8", newline="\n").write(prompt)
env = sorted("%s=%s" % (k, v) for k, v in os.environ.items() if k.startswith("LOOPSTER_GUARD_") or k == "LOOPSTER_STEP_ID")
open(p("env.%d" % n), "w", encoding="utf-8", newline="\n").write("".join(x + "\n" for x in env))
def result(text):
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "result": text,
                      "session_id": "sess-gd-%d" % n, "total_cost_usd": 0.01, "usage": {"input_tokens": 1, "output_tokens": 2}}))
tp, pp = os.path.join("loopster", "TASKS.md"), os.path.join("loopster", "PROGRESS.md")
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]*)\*\*", open(tp, encoding="utf-8").read())
step = m.group(1) if m else "-"
if os.environ.get("GD_LOOP") == "1" and n == 1:
    hooks = json.load(open(p("set.1"), encoding="utf-8"))["hooks"] if os.path.exists(p("set.1")) else {}
    cmd = hooks["PostToolUseFailure"][0]["hooks"][0]["command"] if "PostToolUseFailure" in hooks else ""
    m = re.fullmatch(r"& '((?:[^']|'')*)' -NoProfile -NonInteractive -ExecutionPolicy Bypass -File '((?:[^']|'')*)'", cmd)
    if m:
        exe, script = (g.replace("''", "'") for g in m.groups())
        inp = json.dumps({"hook_event_name": "PostToolUseFailure", "tool_name": "Bash", "tool_input": {"command": "pytest -q tests"},
                          "error": "Exit code 127\n/bin/bash: line 1: pytest: command not found"})
        with open(p("hook.out"), "a", encoding="utf-8", newline="\n") as f:
            for i in range(4):
                r = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", script],
                                   input=inp, capture_output=True, text=True, encoding="utf-8")
                f.write(r.stdout if r.stdout.endswith("\n") or not r.stdout else r.stdout + "\n")
        st = os.environ.get("LOOPSTER_GUARD_STATE", "")
        if st and os.path.exists(st):
            shutil.copy(st, p("state.1"))
    time.sleep(5)
    result("no progress")
    sys.exit(0)
def git(*a):
    subprocess.run(["git"] + list(a), stdout=DN, check=True)
s = open(tp, encoding="utf-8", newline="").read()
open(tp, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \] \*\*%s\*\*" % step, "- [x] **%s**" % step, s, count=1))
with open(pp, "a", encoding="utf-8", newline="\n") as f:
    f.write("\n### %s — DONE — now\n- Did: stand-in\n" % step)
git("add", tp, pp); git("commit", "-qm", "feat: %s [%s]" % (step, step), "--", tp, pp)
result("STEP_DONE " + step)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/gd_claude.py') -Encoding utf8NoBOM
    $nf = Join-Path $PWD 'loopster/engine/notify.py'; $keep = [System.IO.File]::ReadAllText($nf)
    $gst = Join-Path $PWD 'loopster/.state/guard.json'
    # GdRun <program> <variables>: one program of one step, one runner run with a recording notify.py; returns the new log lines
    function GdRun { param([string]$Prog, [hashtable]$Vars)
        $gd = Join-Path $T "gd/$Prog"; New-Item -ItemType Directory -Path $gd -Force | Out-Null
        [System.IO.File]::WriteAllText((Join-Path $T "$Prog.md"), "# Loop tasks - $Prog`n`n## Context loading`n- none`n`n## T1`n`n- [ ] **S001** {rung:sonnet-high} One. Verify: true`n")
        $null = Invoke-KitScript loopster/new_program.ps1 $Prog (Join-Path $T "$Prog.md") -NoStart
        "import os, sys`nwith open(os.environ[`"GD`"] + `"/notify`", `"a`") as f:`n    f.write(`" `".join(sys.argv[1:]) + `"\n`")`n" | Set-Content -LiteralPath $nf -Encoding utf8NoBOM -NoNewline
        $E = @{ GD = $gd; LOOPSTER_CLAUDE_BIN = (Join-Path $T 'bin/gd_claude.py'); LOOPSTER_NOTIFY = 'on' }
        foreach ($k in $Vars.Keys) { $E[$k] = $Vars[$k] }
        foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, [string]$E[$k]) }
        $n0 = LogLines
        $p = Start-Process -FilePath $Pwsh -ArgumentList "-NoProfile -NonInteractive -File `"$(Join-Path $PWD 'loopster/runner.ps1')`"" -RedirectStandardOutput (Join-Path $T "gd-$Prog.out") -NoNewWindow -PassThru
        $null = $p.Handle
        if (-not $p.WaitForExit(240000)) { try { $p.Kill($true) } catch { } }
        foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $(if ($fixed.ContainsKey($k)) { $fixed[$k] } else { $null })) }
        [System.IO.File]::WriteAllText($nf, $keep)
        return @(Get-Content -LiteralPath loopster/loopster.log | Select-Object -Skip $n0)
    }
    function GdFile { param([string]$Prog, [string]$Name) $f = Join-Path $T "gd/$Prog/$Name"; if ([System.IO.File]::Exists($f)) { [System.IO.File]::ReadAllText($f) } else { '' } }
    # GdPy <program> <python assertions over d (hooks of set.1), env (lines of env.1), rows (S001 metrics lines)>: 'ok' or the error
    function GdPy { param([string]$Prog, [string]$Expr)
        $code = @'
import glob, json, os, sys
gd, prog = sys.argv[1], sys.argv[2]
rd = lambda n: open(os.path.join(gd, n), encoding="utf-8").read() if os.path.exists(os.path.join(gd, n)) else ""
d = json.loads(rd("set.1") or "{}").get("hooks", {})
env = {k: v for k, v in (x.split("=", 1) for x in rd("env.1").splitlines() if x) if v}   # .NET on Unix passes a removed variable as empty
rows = [json.loads(l) for f in glob.glob("loopster/archive/*-%s/metrics.jsonl" % prog) for l in open(f, encoding="utf-8") if l.strip()]
rows = [r for r in rows if r.get("step") == "S001" and not r.get("kind")]
cmds = lambda ev: [h.get("command", "") for e in d.get(ev, []) for h in e.get("hooks", [])]
shells = lambda ev: [h.get("shell") for e in d.get(ev, []) for h in e.get("hooks", [])]
try:
    assert (EXPR), (d, env, rows)
    print("ok")
except Exception as e:
    print("%s: %s" % (type(e).__name__, e))
'@
        return "$(& $Python -B -c $code.Replace('EXPR', $Expr) (Join-Path $T "gd/$Prog") $Prog 2>&1)".Trim()
    }
    # 1. A looping first attempt (defaults: 3 repeats, 1 nudge, stop off; turn budget on), then a retry that does the step.
    $L = GdRun 'gd' @{ GD_LOOP = '1'; LOOPSTER_TURN_BUDGET = '50' }
    $o = GdPy 'gd' "sorted(d) == ['PostToolUse', 'PostToolUseFailure'] and len(cmds('PostToolUse')) == 2 and cmds('PostToolUse')[0].endswith(`"turn_budget.ps1'`") and cmds('PostToolUse')[1].endswith(`"guard.ps1'`") and cmds('PostToolUseFailure') == cmds('PostToolUse')[1:] and set(shells('PostToolUse') + shells('PostToolUseFailure')) == {'powershell'}"
    Check 'guard: the worker settings hold the turn-budget and guard hooks on PostToolUse and the guard hook on PostToolUseFailure, all shell powershell' { $o -ceq 'ok' } { $o }
    $o = GdPy 'gd' "sorted(env) == ['LOOPSTER_GUARD_NUDGES', 'LOOPSTER_GUARD_PY', 'LOOPSTER_GUARD_REPEATS', 'LOOPSTER_GUARD_STATE', 'LOOPSTER_GUARD_STOP', 'LOOPSTER_STEP_ID'] and (env['LOOPSTER_GUARD_NUDGES'], env['LOOPSTER_GUARD_REPEATS'], env['LOOPSTER_GUARD_STOP'], env['LOOPSTER_STEP_ID']) == ('1', '3', 'off', 'S001') and env['LOOPSTER_GUARD_STATE'].replace(os.sep, '/').endswith('/loopster/.state/guard.json') and env['LOOPSTER_GUARD_PY']"
    Check 'guard: the worker gets LOOPSTER_GUARD_STATE=<loop>/.state/guard.json, LOOPSTER_GUARD_REPEATS=3, LOOPSTER_GUARD_NUDGES=1, LOOPSTER_GUARD_STOP=off, LOOPSTER_GUARD_PY, LOOPSTER_STEP_ID' { $o -ceq 'ok' } { $o; GdFile 'gd' 'env.1' }
    $ho = GdFile 'gd' 'hook.out'
    Check 'guard: four identical failures get exactly one redirect note (additionalContext on PostToolUseFailure)' {
        ([regex]::Matches($ho, 'REPEAT GUARD: you are repeating yourself: the command .pytest -q tests. failed the same way \(3 times\)').Count -eq 1) -and
        ([regex]::Matches($ho, 'hookEventName.: .PostToolUseFailure').Count -eq 1) } { $ho; LogTail }
    $calls = GdFile 'gd' 'notify'
    Check 'guard: log line `repeat guard: S001 repeating (repeat: pytest, 4 times; 1 redirect)` once; the looping event sent without the command' {
        (@($L | Where-Object { $_ -cmatch 'repeat guard: S001 repeating \(repeat: pytest, 4 times; 1 redirect\)$' }).Count -eq 1) -and
        ([regex]::Matches($calls, '--event looping').Count -eq 1) -and -not $calls.Contains('pytest -q tests') } { $L; $calls }
    $o = GdPy 'gd' "len(rows) == 2 and rows[0].get('guard_nudges') == 1 and rows[0].get('guard_trigger') == 'repeat' and rows[0].get('guard_looping') == 1 and 'guard_stop' not in rows[0] and not [k for k in rows[1] if k.startswith('guard_')]"
    Check "guard: attempt 1's metrics line has guard_nudges 1, guard_trigger repeat, guard_looping 1; the retry's has no guard field" { $o -ceq 'ok' } { $o }
    Check "guard: the retry's prompt says the previous attempt was repeating (repeat guard: repeat on pytest); the first prompt does not" {
        (GdFile 'gd' 'prompt.2').Contains('The previous attempt of this step was repeating (repeat guard: repeat on pytest): do not repeat it; read its PROGRESS entry and take a different approach.') -and
        -not (GdFile 'gd' 'prompt.1').Contains('previous attempt of this step was repeating') -and (@($L | Where-Object { $_ -cmatch 'step done: S001' }).Count -eq 1) } { $L }
    $st1 = GdFile 'gd' 'state.1'
    Check 'guard: the state file was written and holds no command text or error text' { $st1 -and -not $st1.Contains('pytest -q') -and -not $st1.Contains('command not found') } { $st1 }
    # 2. Lean workers get both hooks in the one settings file lean_settings.py writes.
    $L = GdRun 'gdlean' @{ LOOPSTER_WORKER_LEAN = '1'; LOOPSTER_TURN_BUDGET = '50' }
    $o = GdPy 'gdlean' "len(cmds('PostToolUse')) == 2 and cmds('PostToolUse')[1].endswith(`"guard.ps1'`") and cmds('PostToolUseFailure') == cmds('PostToolUse')[1:] and set(shells('PostToolUse') + shells('PostToolUseFailure')) == {'powershell'}"
    Check "guard: a lean worker's settings file holds both hooks (turn budget + guard on PostToolUse, guard on PostToolUseFailure)" { $o -ceq 'ok' } { $o; $L }
    # 3. LOOPSTER_GUARD=0 = the 4.6 worker: with the turn budget, its settings file only (no PostToolUseFailure); without
    # it, no --settings at all; no guard variable, log line, metrics field or state file.
    Remove-Item -LiteralPath $gst -Force -ErrorAction SilentlyContinue
    $L = GdRun 'gdoff' @{ LOOPSTER_GUARD = '0'; GD_LOOP = '1' }
    $o = GdPy 'gdoff' "'--settings' not in json.loads(rd('args.1')) and not env and not rows[0].get('guard_looping') and not [k for r in rows for k in r if k.startswith('guard_')]"
    Check 'guard: LOOPSTER_GUARD=0 with no turn budget keeps the 4.6 argv (no --settings) and env (no LOOPSTER_GUARD_*, no LOOPSTER_STEP_ID), no guard field' { $o -ceq 'ok' } { $o }
    Check 'guard: LOOPSTER_GUARD=0 writes no loop guard line and no state file' {
        (@($L | Where-Object { $_ -cmatch 'repeat guard' }).Count -eq 0) -and -not [System.IO.File]::Exists($gst) -and (@($L | Where-Object { $_ -cmatch 'step done: S001' }).Count -eq 1) } { $L }
    $L = GdRun 'gdtb' @{ LOOPSTER_GUARD = '0'; LOOPSTER_TURN_BUDGET = '50' }
    $o = GdPy 'gdtb' "sorted(d) == ['PostToolUse'] and len(cmds('PostToolUse')) == 1 and cmds('PostToolUse')[0].endswith(`"turn_budget.ps1'`") and sorted(env) == ['LOOPSTER_STEP_ID']"
    Check 'guard: LOOPSTER_GUARD=0 with the turn budget writes the 4.6 settings (the turn-budget hook only) and no LOOPSTER_GUARD_* variable' { $o -ceq 'ok' } { $o; $L }
  }
  'guardpit' {
    # kit 4.7 (S019, FEATURES 18.3 "End to end"; the twin of selftest.sh section guardpit): learned pitfalls and the
    # loop guard end to end in runner.ps1. The same Python stand-in worker as the bash section feeds the registered
    # guard hook (pwsh and the script parsed from its settings file) recorded tool calls and writes Claude Code
    # transcripts into a stand-in config folder; a marker string is planted in every command, error, tool output and
    # message it writes. One repository with knowledge files, three programs: gxloop (attempt 1 fails `pytest` four
    # times, reads `loop-kit problems --json` and the web's /api/problems while live, ends without progress), gxstop
    # (LOOPSTER_GUARD_STOP=on: fails until the hook answers continue:false), gxpit (a red-green cycle through the hook;
    # S001-S003 fail on `pytest: command not found` and pass with `python3 -m pytest`, S004 runs `pytest` fine).
    BaseRepo -Ready
    & $Python -B loopster/engine/knowledge.py skeleton --repo . *> $null
    git add loopster/knowledge; git commit -qm knowledge -- loopster/knowledge
    @'
import datetime, json, os, re, subprocess, sys, time, urllib.request
gx, mode, MARK = os.environ["GX"], os.environ.get("GX_MODE", ""), os.environ["GX_MARK"]
if os.environ.get("GX_STDIN") == "1":
    sys.stdin.read()
p = lambda name: os.path.join(gx, name)
n = (int(open(p("n")).read()) if os.path.exists(p("n")) else 0) + 1
open(p("n"), "w").write(str(n))
a = sys.argv[1:]
open(p("args.%d" % n), "w", encoding="utf-8").write(json.dumps(a))
hooks = json.load(open(a[a.index("--settings") + 1], encoding="utf-8")).get("hooks", {}) if "--settings" in a else {}
tp, pp = os.path.join("loopster", "TASKS.md"), os.path.join("loopster", "PROGRESS.md")
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]*)\*\*", open(tp, encoding="utf-8").read())
step = m.group(1) if m else "-"
sid = "gx-%s-%d" % (mode, n)
FAIL = "pytest -q tests/ --rootdir=" + MARK
ERR = "Exit code 127\n/bin/bash: line 1: pytest: command not found\n" + MARK

def hook(ev, tool, inp, **kw):
    cmd = next((h.get("command", "") for e in hooks.get(ev, []) for h in e.get("hooks", [])
                if "guard" in h.get("command", "")), "")
    if not cmd:
        return ""
    data = json.dumps(dict(kw, hook_event_name=ev, session_id=sid, cwd=os.getcwd(), tool_name=tool, tool_input=inp))
    ps = re.fullmatch(r"& '((?:[^']|'')*)' -NoProfile -NonInteractive -ExecutionPolicy Bypass -File '((?:[^']|'')*)'", cmd)
    if ps:
        exe, script = (g.replace("''", "'") for g in ps.groups())
        argv, sh = [exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", script], False
    else:
        argv, sh = cmd, True
    out = subprocess.run(argv, shell=sh, input=data, capture_output=True, text=True, encoding="utf-8").stdout.strip()
    with open(p("hook.out"), "a", encoding="utf-8", newline="\n") as f:
        f.write("%d %s %s\n" % (n, ev, out.replace("\n", " ")))
    return out

def fail():
    return hook("PostToolUseFailure", "Bash", {"command": FAIL}, error=ERR, is_interrupt=False, tool_use_id="t")

def wait_log(text, secs=30):
    end = time.time() + secs
    while time.time() < end:
        if os.path.exists("loopster/loopster.log") and text in open("loopster/loopster.log", encoding="utf-8").read():
            return True
        time.sleep(0.2)
    return False

def web_problems():
    state = p("webstate.%d" % n)
    os.makedirs(state, exist_ok=True)
    srv = subprocess.Popen([sys.executable, "-B", os.path.join(os.environ["GX_KIT"], "web", "server.py"), "--port", "0",
                            "--root", os.getcwd(), "--pid-file", os.path.join(state, "pid")],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=dict(os.environ, LOOPSTER_WEB_STATE=state))
    try:
        end, port = time.time() + 30, 0
        while not port and time.time() < end and srv.poll() is None:
            try:
                port = int(open(os.path.join(state, "pid")).read().split()[1])
            except (OSError, IndexError, ValueError):
                time.sleep(0.1)
        get = lambda path: urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=20).read().decode("utf-8")
        root = os.path.realpath(os.getcwd())
        pid = [x["id"] for x in json.loads(get("/api/platforms")) if os.path.realpath(x["root"]) == root][0]
        return get("/api/problems?p=%s" % pid)
    except Exception as e:  # noqa: BLE001 — the check reports it
        return json.dumps({"error": str(e)})
    finally:
        srv.terminate()
        try:
            srv.wait(10)
        except subprocess.TimeoutExpired:
            srv.kill()

def transcript(calls):
    cfg = os.environ.get("CLAUDE_CONFIG_DIR", "")
    if not cfg:
        return
    os.makedirs(os.path.join(cfg, "projects", "p"), exist_ok=True)
    iso = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    rows = [{"type": "user", "timestamp": iso(), "message": {"role": "user", "content": "do it " + MARK}},
            {"type": "assistant", "timestamp": iso(), "message": {"id": "m0", "role": "assistant",
                                                                  "content": [{"type": "text", "text": "thinking " + MARK}]}}]
    for i, (cmd, err) in enumerate(calls):
        rows.append({"type": "assistant", "timestamp": iso(), "message": {"id": "m%d" % (i + 1), "role": "assistant",
                     "content": [{"type": "tool_use", "id": "t%d" % i, "name": "Bash", "input": {"command": cmd}}]}})
        res = {"type": "tool_result", "tool_use_id": "t%d" % i, "content": err or ("1 passed " + MARK)}
        if err:
            res["is_error"] = True
        rows.append({"type": "user", "timestamp": iso(), "message": {"role": "user", "content": [res]}})
        time.sleep(0.05)
    with open(os.path.join(cfg, "projects", "p", sid + ".jsonl"), "w", encoding="utf-8", newline="\n") as f:
        f.write("".join(json.dumps(r) + "\n" for r in rows))

def result(text):
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "result": text,
                      "session_id": sid, "total_cost_usd": 0.01, "usage": {"input_tokens": 1, "output_tokens": 2}}))
    sys.stdout.flush()

if mode == "looping" and n == 1:
    for i in range(4):
        fail()
    wait_log("repeat guard: %s repeating" % step)
    r = subprocess.run([sys.executable, "-B", os.path.join(os.environ["GX_KIT"], "engine", "cli.py"), "problems", "--json"],
                       capture_output=True, text=True, encoding="utf-8")
    open(p("problems.json"), "w", encoding="utf-8").write(r.stdout)
    open(p("web.json"), "w", encoding="utf-8").write(web_problems())
    result("no progress")
    sys.exit(0)
if mode == "stop" and n == 1:
    for i in range(1, 13):
        if '"continue": false' in fail():
            open(p("ended_at"), "w").write(str(i))
            break
    wait_log("repeat guard: %s ending the attempt" % step)
    result("stopped")
    sys.exit(0)
if mode == "pit":
    if n == 1:   # a red-green cycle: run, fail, change, run, fail, change, run, fail, change, run, pass
        f = os.path.join(os.getcwd(), "src", "calc.py")
        for i in range(3):
            hook("PostToolUseFailure", "Bash", {"command": "python3 -m pytest -q tests/test_calc.py"},
                 error="Exit code 1\nFAILED tests/test_calc.py::test_add - assert 3 == 4\n" + MARK, is_interrupt=False)
            hook("PostToolUse", "Edit", {"file_path": f, "old_string": "x = %d # %s" % (i, MARK), "new_string": "x = %d # %s" % (i + 1, MARK)},
                 tool_response={"filePath": f})
        hook("PostToolUse", "Bash", {"command": "python3 -m pytest -q tests/test_calc.py"},
             tool_response={"stdout": "1 passed " + MARK, "stderr": "", "interrupted": False})
    if step == "S004":
        transcript([("pytest -q tests/", None)])
    else:
        transcript([("pytest -q tests/", ERR), ("python3 -m pytest -q tests/", None)])

def git(*args):
    subprocess.run(["git"] + list(args), stdout=subprocess.DEVNULL, check=True)
s = open(tp, encoding="utf-8", newline="").read()
open(tp, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \] \*\*%s\*\*" % step, "- [x] **%s**" % step, s, count=1))
with open(pp, "a", encoding="utf-8", newline="\n") as f:
    f.write("\n### %s — DONE — now\n- Did: stand-in\n" % step)
git("add", tp, pp)
git("commit", "-qm", "feat: %s [%s]" % (step, step), "--", tp, pp)
result("STEP_DONE " + step)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/gx_claude.py') -Encoding utf8NoBOM
    $mark = 'PLANTED-MARK-5f2c9e'
    $nf = Join-Path $PWD 'loopster/engine/notify.py'; $keep = [System.IO.File]::ReadAllText($nf)
    # GxRun <program> <mode> <steps> <variables>: one program, one runner run with a recording notify.py; returns the new log lines
    function GxRun { param([string]$Prog, [string]$Mode, [int]$Steps, [hashtable]$Vars = @{})
        $gx = Join-Path $T "gx/$Prog"; New-Item -ItemType Directory -Path $gx -Force | Out-Null
        $lines = @(1..$Steps | ForEach-Object { "- [ ] **S00$_** {rung:sonnet-high} Step $_. Verify: true" })
        [System.IO.File]::WriteAllText((Join-Path $T "$Prog.md"), "# Loop tasks - $Prog`n`n## Context loading`n- none`n`n## T1`n`n" + ($lines -join "`n") + "`n")
        $null = Invoke-KitScript loopster/new_program.ps1 $Prog (Join-Path $T "$Prog.md") -NoStart
        "import os, sys`nwith open(os.environ[`"GX`"] + `"/notify`", `"a`") as f:`n    f.write(`" `".join(sys.argv[1:]) + `"\n`")`n" | Set-Content -LiteralPath $nf -Encoding utf8NoBOM -NoNewline
        $E = @{ GX = $gx; GX_MODE = $Mode; GX_MARK = $mark; GX_KIT = $Kit; GX_STDIN = '1'; CLAUDE_CONFIG_DIR = (Join-Path $gx 'cfg')
                LOOPSTER_CLAUDE_BIN = (Join-Path $T 'bin/gx_claude.py'); LOOPSTER_NOTIFY = 'on' }
        foreach ($k in $Vars.Keys) { $E[$k] = $Vars[$k] }
        foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, [string]$E[$k]) }
        $n0 = LogLines
        $p = Start-Process -FilePath $Pwsh -ArgumentList "-NoProfile -NonInteractive -File `"$(Join-Path $PWD 'loopster/runner.ps1')`"" -RedirectStandardOutput (Join-Path $T "gx-$Prog.out") -NoNewWindow -PassThru
        $null = $p.Handle
        if (-not $p.WaitForExit(300000)) { try { $p.Kill($true) } catch { } }
        foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $(if ($fixed.ContainsKey($k)) { $fixed[$k] } else { $null })) }
        [System.IO.File]::WriteAllText($nf, $keep)
        return @(Get-Content -LiteralPath loopster/loopster.log | Select-Object -Skip $n0)
    }
    function GxFile { param([string]$Prog, [string]$Name) $f = Join-Path $T "gx/$Prog/$Name"; if ([System.IO.File]::Exists($f)) { [System.IO.File]::ReadAllText($f) } else { '' } }
    # GxPy <program> <python condition over prob (loop-kit problems), web (/api/problems), rows (S001 metrics lines), hook (hook.out lines)>: 'ok' or the error
    function GxPy { param([string]$Prog, [string]$Expr)
        $code = @'
import glob, json, os, sys
gx, prog = sys.argv[1], sys.argv[2]
rd = lambda n: open(os.path.join(gx, n), encoding="utf-8").read() if os.path.exists(os.path.join(gx, n)) else ""
ld = lambda s: json.loads(s) if s.strip() else {}
prob, web = ld(rd("problems.json")), ld(rd("web.json"))
one = lambda d, i: [x for x in d.get("problems", []) if x.get("id") == i]
rows = [json.loads(l) for f in glob.glob("loopster/archive/*-%s/metrics.jsonl" % prog) for l in open(f, encoding="utf-8") if l.strip()]
rows = [r for r in rows if r.get("step") == "S001" and not r.get("kind")]
hook = rd("hook.out").splitlines()
try:
    assert (EXPR), (hook, rows)
    print("ok")
except Exception as e:
    print("%s: %s" % (type(e).__name__, e))
'@
        return "$(& $Python -B -c $code.Replace('EXPR', $Expr) (Join-Path $T "gx/$Prog") $Prog 2>&1)".Trim()
    }
    # 1. A looping attempt (defaults: 3 repeats, 1 nudge, stop off): one redirect; looping in loop-kit problems and the web.
    $L = GxRun 'gxloop' 'looping' 1
    $o = GxPy 'gxloop' "len(hook) == 4 and sum('REPEAT GUARD: you are repeating yourself' in h for h in hook) == 1 and not [h for h in hook if 'REPEAT GUARD STOP' in h or 'continue' in h]"
    Check 'guardpit: four identical failed runs get exactly one redirect note and no stop note' { $o -ceq 'ok' } { $o }
    $o = GxPy 'gxloop' "[x.get('severity') for x in one(prob, 'looping:S001')] == ['amber']"
    Check 'guardpit: the live attempt shows as looping in `loop-kit problems --json` (looping:S001, amber)' { $o -ceq 'ok' } { $o; GxFile 'gxloop' 'problems.json' }
    $o = GxPy 'gxloop' "len(one(web, 'looping:S001')) == 1"
    Check 'guardpit: and in the web (/api/problems of server.py on a free port)' { $o -ceq 'ok' } { $o; GxFile 'gxloop' 'web.json' }
    Check 'guardpit: one looping log line; the retry does the step' {
        (@($L | Where-Object { $_ -cmatch 'repeat guard: S001 repeating \(repeat: pytest, 4 times; 1 redirect\)$' }).Count -eq 1) -and
        (@($L | Where-Object { $_ -cmatch 'step done: S001' }).Count -eq 1) } { $L }
    # 2. LOOPSTER_GUARD_STOP=on: the stop note at the 4th failure, the end at the 5th; the runner escalates the retry.
    $L = GxRun 'gxstop' 'stop' 1 @{ LOOPSTER_GUARD_STOP = 'on' }
    $o = GxPy 'gxstop' "rd('ended_at') == '5' and len(hook) == 5 and 'REPEAT GUARD: you are repeating' in hook[2] and 'REPEAT GUARD STOP' in hook[3] and '`"continue`": false' in hook[4] and 'repeat guard: repeat' in hook[4]"
    Check 'guardpit: with LOOPSTER_GUARD_STOP=on the hook ends the session at the 5th of 12 planned calls (redirect, stop note, continue:false)' { $o -ceq 'ok' } { $o; GxFile 'gxstop' 'hook.out' }
    $esc = @($L | ForEach-Object { if ($_ -cmatch 'step S001 not finished on sonnet-high; next attempt escalates to ([a-z0-9-]+)\.$') { $Matches[1] } })
    Check "guardpit: the runner logs the end, escalates (sonnet-high → $($esc -join ',')) and the retry runs on the stronger rung" {
        $m, $e = if ($esc.Count -eq 1) { $esc[0] -split '-(?=[^-]+$)' } else { '', '' }
        (@($L | Where-Object { $_ -cmatch 'repeat guard: S001 ending the attempt \(repeat\)' }).Count -eq 1) -and ($esc.Count -eq 1) -and ($esc[0] -cne 'sonnet-high') -and
        (GxFile 'gxstop' 'args.2').Contains("`"--model`", `"$m`", `"--effort`", `"$e`"") -and (@($L | Where-Object { $_ -cmatch 'step done: S001' }).Count -eq 1) } { $L; GxFile 'gxstop' 'args.2' }
    $o = GxPy 'gxstop' "len(rows) == 2 and rows[0].get('guard_stop') == 'ended' and rows[0].get('guard_looping') == 1 and rows[0].get('outcome') != 'done'"
    Check "guardpit: attempt 1's metrics line: guard_stop ended, guard_looping 1, not done" { $o -ceq 'ok' } { $o }
    # 3. Pitfalls: S001-S003 learn `pytest` not found → `python3 -m pytest`, S004 (pytest runs) drops it; a red-green cycle fires nothing.
    $L = GxRun 'gxpit' 'pit' 4
    $ho = @((GxFile 'gxpit' 'hook.out') -split "`n" | Where-Object { $_ })
    Check 'guardpit: a red-green cycle (fail, edit, fail, edit, fail, edit, pass) gets no hook output and no guard line or field' {
        ($ho.Count -eq 7) -and (@($ho | Where-Object { $_ -cnotmatch '^1 Post[A-Za-z]* *$' }).Count -eq 0) -and
        (@($L | Where-Object { $_ -cmatch 'repeat guard' }).Count -eq 0) -and
        -not (@(Get-ChildItem -Path loopster/archive -Filter metrics.jsonl -Recurse | Where-Object { $_.DirectoryName -like '*-gxpit' } | Select-String -SimpleMatch 'guard_').Count) } { $ho; $L }
    $fp = Join-Path $PWD 'loopster/knowledge/facts.md'
    $learned = @($L | Where-Object { $_ -cmatch 'pitfall learned: ' })
    Check 'guardpit: three attempts learn one pitfall (3 confirmations: gxpit S001/1, S002/1, S003/1), committed in facts.md' {
        $c = @(git log --format=%H --grep='pitfall learned k-pit-')
        ($learned.Count -eq 1) -and ($learned[0] -cmatch 'pitfall learned: k-pit-[0-9a-f]{8} — `pytest` not found → `python3 -m pytest` \(3 confirmations: gxpit S001/1, gxpit S002/1, gxpit S003/1\)') -and
        ($c.Count -eq 1) -and (@(git show "$($c[0]):loopster/knowledge/facts.md" | Where-Object { $_ -cmatch '^Learned:' }).Count -eq 1) } { $L; git log -12 --format=%s }
    Check 'guardpit: the fourth attempt contradicts it: `pitfall dropped: … (contradicted by gxpit S004/1)`, facts.md without it, committed, tree clean' {
        $a = if ($learned.Count -eq 1 -and $learned[0] -cmatch 'pitfall learned: (k-pit-[0-9a-f]+) ') { $Matches[1] } else { 'none' }
        $facts = [System.IO.File]::ReadAllText($fp)
        (@($L | Where-Object { $_.Contains("pitfall dropped: $a — ") -and $_.Contains('(contradicted by gxpit S004/1)') }).Count -eq 1) -and
        -not $facts.Contains($a) -and ($facts -cnotmatch '(?m)^Learned:') -and (@(git log --format=%s | Where-Object { $_.Contains("pitfall dropped $a") }).Count -eq 1) -and
        (@(& $Python -B loopster/engine/knowledge.py check 2>&1 | Where-Object { "$_" -match 'pit' }).Count -eq 0) -and -not "$(git status --short)" } { $L; git status --short; git log -12 --format=%s }
    # 4. Privacy: the marker planted in commands, errors, outputs, edits and messages is stored nowhere: not in the loop
    # (state, metrics, log, knowledge, owner queue, archives), its git history, the notifications or the views.
    Check 'guardpit: the planted marker appears in no loop file, commit, notification, problems or web answer' {
        $views = foreach ($f in 'gxloop/problems.json', 'gxloop/web.json', 'gxloop/notify', 'gxstop/notify') { GxFile ($f -split '/')[0] ($f -split '/')[1] }
        (GxFile 'gxpit' 'cfg/projects/p/gx-pit-1.jsonl').Contains($mark) -and
        (@(Get-ChildItem -LiteralPath loopster -Recurse -File | Select-String -SimpleMatch $mark -List).Count -eq 0) -and
        -not ("$(git log -p --all)").Contains($mark) -and -not ($views -join "`n").Contains($mark) } {
        Get-ChildItem -LiteralPath loopster -Recurse -File | Select-String -SimpleMatch $mark -List | Select-Object -First 5 | ForEach-Object { $_.Path } }
  }
  'gates' {
    $env:LOOPSTER_PARALLEL = '1'   # file order on the main tree (4.13: the default is auto)
    # kit 4.7 (S002, OWNER-UX 6.4; the twin of selftest.sh section gates): stage gates in runner.ps1 with a stand-in
    # claude, one program per strategy in the same repository. Each program: S001, the gate S002 (Q1 affects S003),
    # S003, S004 (independent), S005 (barrier); no session ever runs S002. wait-then-default: a helper moves the default
    # time to the past once the runner waits (wait kind gate); wait: a helper answers with gates.py answer; continue:
    # S004 runs as a skip-ahead step and answers the gate. new_program.ps1 refuses gate steps on a loop older than 4.7.
    BaseRepo -Ready
    @'
import json, os, re, subprocess, sys
DN = subprocess.DEVNULL
prompt = sys.stdin.read() if sys.stdin is not None and not sys.stdin.isatty() else ""
tp, pp = os.path.join("loopster", "TASKS.md"), os.path.join("loopster", "PROGRESS.md")
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]*)\*\*", open(tp, encoding="utf-8").read())
step = os.environ.get("LOOPSTER_STEP_ID") or (m.group(1) if m else "-")
gt = os.environ["GT"]
open(gt, "a").write(step + "\n")
if ("Skip-ahead: this session does step %s; steps S003, S005 wait for answers at stage gate S002 and are not yours." % step) in prompt:
    open(gt + ".skip", "a").write(step + "\n")
if step == "S004" and os.environ.get("GT_ANSWER"):
    subprocess.run([sys.executable, "-B", os.path.join("loopster", "engine", "gates.py"), "answer", "--tasks", tp, "--step", "S002",
                    "Q1=2", "--source", "chat"], stdout=DN, stderr=DN)
s = open(tp, encoding="utf-8", newline="").read()
if step == "S003":
    open(gt + ".s3", "w", encoding="utf-8").write(s.split("**S003**", 1)[1].split("\n- [", 1)[0])
open(tp, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \] \*\*%s\*\*" % step, "- [x] **%s**" % step, s, count=1))
with open(pp, "a", encoding="utf-8", newline="\n") as f:
    f.write("\n### %s — DONE — now\n- Did: stand-in\n" % step)
subprocess.run(["git", "add", tp, pp], stdout=DN, check=True)
subprocess.run(["git", "commit", "-qm", "feat: %s [%s]" % (step, step), "--", tp, pp], stdout=DN, check=True)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "result": "STEP_DONE " + step,
                  "session_id": "sess-gt", "total_cost_usd": 0.01, "usage": {"input_tokens": 1, "output_tokens": 2}}))
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/gt_claude.py') -Encoding utf8NoBOM
    @'
import json, os, subprocess, sys, time
mode, out = sys.argv[1], sys.argv[2]
st, wf = os.path.join("loopster", ".state", "gates", "S002.json"), os.path.join("loopster", ".state", "wait")
end = time.time() + 90
w = ""
while time.time() < end:
    try:
        w = open(wf, encoding="utf-8").read()
    except OSError:
        w = ""
    if os.path.exists(st) and "kind=gate" in w:
        break
    time.sleep(0.2)
open(out, "w", encoding="utf-8").write(w)
if mode == "default":
    d = json.load(open(st, encoding="utf-8")); d["default_at"] = int(time.time()) - 1
    with open(st + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f)
    os.replace(st + ".tmp", st)
elif mode == "answer":
    subprocess.run([sys.executable, "-B", os.path.join("loopster", "engine", "gates.py"), "answer", "--tasks", os.path.join("loopster", "TASKS.md"),
                    "--step", "S002", "Q1=2", "--source", "cli"], check=False)
'@ | Set-Content -LiteralPath (Join-Path $T 'gt_help.py') -Encoding utf8NoBOM
    $em = [char]0x2014; $md = [char]0xB7; $Tf = $T -replace '\\', '/'
    [System.IO.File]::WriteAllText((Join-Path $PWD 'loopster/KIT_VERSION'), "4.7.0`n"); git commit -qm kit -- loopster/KIT_VERSION | Out-Null
    function GtProg { param([string]$Slug, [string]$Strategy)
        $txt = "# Loop tasks - $Slug`n`nGate strategy: $Strategy`nGate timeout: 1h`n`n## Context loading`n- none`n`n## T1`n`n- [ ] **S001** {rung:opus-high} First. Verify: true`n" +
            "- [ ] **S002** {gate} Stage gate for T1.`n  - Q1: Which database? | options: SQLite (recommended) / PostgreSQL | affects: S003`n" +
            "- [ ] **S003** {rung:opus-high after:S001} Store. Verify: true`n- [ ] **S004** {rung:opus-high after:S001} Independent. Verify: true`n- [ ] **S005** {rung:opus-high} Record. Verify: true`n"
        $f = Join-Path $T "$Slug.md"; [System.IO.File]::WriteAllText($f, $txt); return $f
    }
    function GtRun { param([string]$Slug, [string]$Strategy, [string]$Help, [hashtable]$Extra = @{})
        $r = Invoke-KitScript loopster/new_program.ps1 $Slug (GtProg $Slug $Strategy) -NoStart
        $script:GtNp = "$($r.Out)"
        $n0 = LogLines; $hp = $null
        if ($Help) { $hp = Start-Process -FilePath $Python -ArgumentList @('-B', (Join-Path $T 'gt_help.py'), $Help, "$Tf/$Slug.wait") -WorkingDirectory $PWD -NoNewWindow -PassThru }
        $E = @{ GT = "$Tf/$Slug.order"; LOOPSTER_CLAUDE_BIN = (Join-Path $T 'bin/gt_claude.py') } + $Extra
        foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, [string]$E[$k]) }
        $p = Start-Process -FilePath $Pwsh -ArgumentList "-NoProfile -NonInteractive -File `"$(Join-Path $PWD 'loopster/runner.ps1')`"" -RedirectStandardOutput (Join-Path $T "$Slug.out") -NoNewWindow -PassThru
        $null = $p.Handle
        $script:GtRc = if ($p.WaitForExit(240000)) { $p.ExitCode } else { try { $p.Kill($true) } catch { }; -1 }
        if ($hp) { [void]$hp.WaitForExit(30000) }
        foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $null) }
        $env:LOOPSTER_CLAUDE_BIN = $fixed.LOOPSTER_CLAUDE_BIN
        $script:GtL = @(Get-Content -LiteralPath loopster/loopster.log | Select-Object -Skip $n0)
        $d = @(Get-ChildItem loopster/archive -Directory -Filter "*-$Slug" -ErrorAction SilentlyContinue); $script:GtA = if ($d.Count) { $d[0].FullName } else { Join-Path $PWD 'loopster' }
    }
    function GtText { param([string]$P) if (Test-Path -LiteralPath $P) { (@(Get-Content -LiteralPath $P) -join ' ') } else { '' } }
    function GtHas { param([string]$Re) @($script:GtL | Where-Object { $_ -cmatch $Re }).Count -eq 1 }
    # -- new_program.ps1 refuses gates on an older loop
    [System.IO.File]::WriteAllText((Join-Path $PWD 'loopster/KIT_VERSION'), "4.6.0`n")
    $r = Invoke-KitScript loopster/new_program.ps1 gtold (GtProg 'gtold' 'wait') -NoStart
    git checkout -q -- loopster/KIT_VERSION
    Check 'gates: new_program.ps1 refuses gate steps on a loop older than 4.7 (exit 65)' {
        ($r.Code -eq 65) -and ("$($r.Out)" -match 'need Loopster kit 4\.7 or newer; this project''s Loopster has 4\.6\.0') -and -not (Test-Path -LiteralPath loopster/TASKS.md) } { $r.Code; $r.Out }
    # -- wait-then-default (with a recording stand-in for loopster/engine/notify.py)
    $nf = Join-Path $PWD 'loopster/engine/notify.py'; $keep = [System.IO.File]::ReadAllText($nf)
    "import os, sys`nwith open(os.environ[`"GT_NOTIFY`"], `"a`") as f:`n    f.write(`" `".join(sys.argv[1:]) + `"\n`")`n" | Set-Content -LiteralPath $nf -Encoding utf8NoBOM -NoNewline
    $calls = Join-Path $T 'gt.notify'; [System.IO.File]::WriteAllText($calls, '')
    GtRun 'gtd' 'wait-then-default' 'default' @{ GT_NOTIFY = $calls; LOOPSTER_NOTIFY = 'on' }
    for ($i = 0; $i -lt 50; $i++) { if ((Get-Content -Raw -LiteralPath $calls) -match '--event gate_default') { break }; Start-Sleep -Milliseconds 200 }
    [System.IO.File]::WriteAllText($nf, $keep)
    Check "gates: wait-then-default: no session for S002, order S001 S003 S004 S005; the runner waited with kind=gate (rc=$GtRc)" {
        ($GtRc -eq 0) -and ((GtText "$T/gtd.order") -ceq 'S001 S003 S004 S005') -and ((Get-Content -Raw -LiteralPath "$T/gtd.wait") -cmatch '(?m)^kind=gate\r?$') -and
        ((Get-Content -Raw -LiteralPath "$T/gtd.wait") -cmatch '(?m)^reason=waiting for answers to stage gate S002\r?$') } { $GtNp; $GtL; GtText "$T/gtd.order" }
    Check 'gates: wait-then-default: log gate open / gate default taken, commits, note under S003, owner-queue lines, metrics kind=gate' {
        $q = [System.IO.File]::ReadAllText((Join-Path $PWD 'loopster/OWNER_QUEUE.md'))
        (GtHas "gate open: S002 $em 1 question \(wait-then-default; default at [0-9]{2}:[0-9]{2} UTC\); affects S003$") -and (GtHas "gate default taken: S002 $em after 1h; Q1=SQLite$") -and
        (@(git log --format=%s) -ccontains 'chore(loopster): gate S002 open') -and (@(git log --format=%s) -ccontains 'chore(loopster): gate S002 default taken') -and
        ((Get-Content -Raw -LiteralPath "$T/gtd.order.s3") -cmatch '(?m)^  - Note from owner \(gate S002, default taken after 1h\): Which database\? = SQLite\r?$') -and
        $q.Contains("stage gate S002 (T1): 1 question $md gtd S002") -and $q.Contains("Which database? = SQLite (default after 1h) $md gtd S002") -and
        ((Get-Content -Raw -LiteralPath "$GtA/PROGRESS.md") -cmatch "(?m)^### S002 $em DONE $em ") -and ((Get-Content -Raw -LiteralPath "$GtA/metrics.jsonl") -match '"kind": "gate"') -and (IsClean) } { $GtL; Get-Content -LiteralPath loopster/OWNER_QUEUE.md; git status --short }
    Check 'gates: wait-then-default: notify events gate_open and gate_default' {
        $c = Get-Content -Raw -LiteralPath $calls
        ($c -cmatch '(?m)emit --event gate_open --program gtd --step S002 --until [0-9]+ --detail 1 question\r?$') -and ($c -cmatch '(?m)emit --event gate_default --program gtd --step S002 --detail Q1=SQLite\r?$') } { Get-Content -LiteralPath $calls }
    # -- wait
    GtRun 'gtw' 'wait' 'answer'
    Check "gates: wait: held with kind=gate and no default time until answered; gate answered line, commit, note; order S001 S003 S004 S005 (rc=$GtRc)" {
        $w = Get-Content -Raw -LiteralPath "$T/gtw.wait"
        ($GtRc -eq 0) -and ((GtText "$T/gtw.order") -ceq 'S001 S003 S004 S005') -and ($w -cmatch '(?m)^kind=gate\r?$') -and ($w -cmatch '(?m)^until=0\r?$') -and
        (GtHas "gate open: S002 $em 1 question \(wait\); affects S003$") -and (GtHas "gate answered: S002 $em Q1=PostgreSQL \(by cli\)$") -and
        (@(git log --format=%s) -ccontains 'chore(loopster): gate S002 answered') -and
        ((Get-Content -Raw -LiteralPath "$T/gtw.order.s3") -cmatch '(?m)^  - Note from owner \(gate S002\): Which database\? = PostgreSQL\r?$') -and (IsClean) } { $GtNp; $GtL; Get-Content -LiteralPath "$T/gtw.wait" -ErrorAction SilentlyContinue }
    # -- continue
    GtRun 'gtc' 'continue' '' @{ GT_ANSWER = '1' }
    Check "gates: continue: S004 runs as skip-ahead with the gate clause while S003, S005 are held; the answer is applied, then S003, S005 (rc=$GtRc)" {
        ($GtRc -eq 0) -and ((GtText "$T/gtc.order") -ceq 'S001 S004 S003 S005') -and ((GtText "$T/gtc.order.skip") -ceq 'S004') -and
        (GtHas "gate open: S002 $em 1 question \(continue\); affects S003$") -and (GtHas 'gate held: S003, S005 wait for S002 \(continue\); next: S004$') -and
        (GtHas "gate answered: S002 $em Q1=PostgreSQL \(by chat\)$") -and -not @($GtL | Where-Object { $_ -match 'nothing else to run' }).Count -and
        ((Get-Content -Raw -LiteralPath "$T/gtc.order.s3") -cmatch '(?m)^  - Note from owner \(gate S002\): Which database\? = PostgreSQL\r?$') -and
        ([System.IO.File]::ReadAllText((Join-Path $PWD 'loopster/OWNER_QUEUE.md')).Contains('meanwhile: steps that do not need the answers run; held: S003, S005')) -and (IsClean) } { $GtNp; $GtL; GtText "$T/gtc.order" }
    # -- continue at LOOPSTER_PARALLEL=2 (review S009, 4.7 S009b; the twin of the selftest.sh case): S001 and S003 (par)
    # run on workers while the gate S002 is open; S004 (par, its only affected step) is held. The gate never gets a
    # worker. Once both have finished and the runner waits (kind gate), a helper answers with `controls.py gate answer`;
    # then S004 runs, with the note.
    @'
import json, os, re, subprocess, sys, time
DN = subprocess.DEVNULL
if sys.stdin is not None and not sys.stdin.isatty():
    sys.stdin.read()
tp, pp = os.path.join("loopster", "TASKS.md"), os.path.join("loopster", "PROGRESS.md")
s = open(tp, encoding="utf-8", newline="").read()
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]*)\*\*", s)
step = os.environ.get("LOOPSTER_STEP_ID") or (m.group(1) if m else "-")
gp, main = os.environ["GP"], os.environ["GP_MAIN"]
open(gp, "a").write(step + "\n")
if step == "S004":
    open(gp + ".s4", "w", encoding="utf-8").write(s.split("**S004**", 1)[1].split("\n- [", 1)[0])
def git(*a):
    subprocess.run(["git"] + list(a), stdout=DN, check=True)
if os.environ.get("LOOPSTER_PARALLEL_WORKER") == "1":
    wt = os.path.join(main, "loopster", ".worktrees", step)
    open(gp + ".wt", "a").write("%s %s\n" % (step, "wt" if os.path.isdir(wt) and os.path.samefile(os.getcwd(), wt) else os.getcwd()))
    time.sleep(2)
    f = "out-%s.txt" % step
    open(f, "w").write(step + "\n"); git("add", f); git("commit", "-qm", "feat: %s [%s]" % (step, step), "--", f)
    hd = os.path.join("loopster", ".state", "handoff"); os.makedirs(hd, exist_ok=True)
    with open(os.path.join(hd, step + ".md"), "w", encoding="utf-8", newline="\n") as h:
        h.write("status: DONE\nmarker: STEP_DONE %s\n--- progress\n### %s — DONE — 2026-12-07 10:00 UTC\n- Did: stand-in\n- Verified: true\n"
                "- Commit: see git log\n- Handoff: none\n" % (step, step))
else:
    open(tp, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \] \*\*%s\*\*" % step, "- [x] **%s**" % step, s, count=1))
    with open(pp, "a", encoding="utf-8", newline="\n") as h:
        h.write("\n### %s — DONE — now\n- Did: stand-in\n" % step)
    git("add", tp, pp); git("commit", "-qm", "feat: %s [%s]" % (step, step), "--", tp, pp)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "result": "STEP_DONE " + step,
                  "session_id": "sess-gp", "total_cost_usd": 0.01, "usage": {"input_tokens": 1, "output_tokens": 2}}))
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/gp_claude.py') -Encoding utf8NoBOM
    @'
import os, subprocess, sys, time
order, out = sys.argv[1], sys.argv[2]
end = time.time() + 90
w, o = "", []
while time.time() < end:
    try:
        w, o = open(os.path.join("loopster", ".state", "wait"), encoding="utf-8").read(), open(order).read().split()
    except OSError:
        w, o = "", []
    if "kind=gate" in w and "S001" in o and "S003" in o:
        break
    time.sleep(0.2)
open(out, "w", encoding="utf-8").write(" ".join(o) + "\n" + w)
with open(out + ".ans", "w", encoding="utf-8") as f:
    subprocess.run([sys.executable, "-B", os.path.join("loopster", "controls.py"), "gate", "answer", "S002", "Q1=2"], stdout=f, stderr=subprocess.STDOUT, check=False)
'@ | Set-Content -LiteralPath (Join-Path $T 'gp_help.py') -Encoding utf8NoBOM
    $txt = "# Loop tasks - gp`n`nGate strategy: continue`nGate timeout: 1h`n`n## Context loading`n- none`n`n## T1`n`n- [ ] **S001** {rung:opus-high par} One. Verify: true`n" +
        "- [ ] **S002** {gate} Stage gate for T1.`n  - Q1: Which database? | options: SQLite (recommended) / PostgreSQL | affects: S004`n" +
        "- [ ] **S003** {rung:opus-high par} Independent. Verify: true`n- [ ] **S004** {rung:opus-high par} Store. Verify: true`n"
    [System.IO.File]::WriteAllText((Join-Path $T 'gp.md'), $txt)
    $r = Invoke-KitScript loopster/new_program.ps1 gp (Join-Path $T 'gp.md') -NoStart; $GtNp = "$($r.Out)"
    $n0 = LogLines
    $hp = Start-Process -FilePath $Python -ArgumentList @('-B', (Join-Path $T 'gp_help.py'), "$Tf/gp.order", "$Tf/gp.snap") -WorkingDirectory $PWD -NoNewWindow -PassThru
    $E = @{ GP = "$Tf/gp.order"; GP_MAIN = (Get-Location).Path; LOOPSTER_PARALLEL = '2'; LOOPSTER_CLAUDE_BIN = (Join-Path $T 'bin/gp_claude.py') }
    foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, [string]$E[$k]) }
    $p = Start-Process -FilePath $Pwsh -ArgumentList "-NoProfile -NonInteractive -File `"$(Join-Path $PWD 'loopster/runner.ps1')`"" -RedirectStandardOutput (Join-Path $T 'gp.out') -NoNewWindow -PassThru
    $null = $p.Handle
    $GtRc = if ($p.WaitForExit(240000)) { $p.ExitCode } else { try { $p.Kill($true) } catch { }; -1 }
    [void]$hp.WaitForExit(30000)
    foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $null) }
    $env:LOOPSTER_CLAUDE_BIN = $fixed.LOOPSTER_CLAUDE_BIN
    $script:GtL = @(Get-Content -LiteralPath loopster/loopster.log | Select-Object -Skip $n0)
    $d = @(Get-ChildItem loopster/archive -Directory -Filter '*-gp' -ErrorAction SilentlyContinue); $GtA = if ($d.Count) { $d[0].FullName } else { Join-Path $PWD 'loopster' }
    Check "gates: parallel continue: S001 and S003 on workers while the gate is open, S004 held until the answer, then run; the gate never dispatched (rc=$GtRc)" {
        $snap = @(Get-Content -LiteralPath "$T/gp.snap" -ErrorAction SilentlyContinue); $wt = @(Get-Content -LiteralPath "$T/gp.order.wt" -ErrorAction SilentlyContinue)
        ($GtRc -eq 0) -and ($snap.Count -ge 2) -and ((@($snap[0] -split ' ' | Sort-Object) -join ' ') -ceq 'S001 S003') -and ($snap -ccontains 'kind=gate') -and
        ((@(Get-Content -LiteralPath "$T/gp.order" | Select-Object -Skip 2) -join ' ') -ceq 'S004') -and ($wt -ccontains 'S001 wt') -and ($wt -ccontains 'S003 wt') -and
        (@($GtL | Where-Object { $_ -cmatch 'dispatch: S001 → w[12] ' }).Count -eq 1) -and (@($GtL | Where-Object { $_ -cmatch 'dispatch: S003 → w[12] ' }).Count -eq 1) -and
        -not @($GtL | Where-Object { $_ -cmatch 'dispatch: S002' }).Count } { $GtNp; $GtL; GtText "$T/gp.order"; GtText "$T/gp.snap"; GtText "$T/gp.order.wt" }
    Check 'gates: parallel continue: gate open, answered by controls.py gate answer, the note under S004, S004 dispatched after the answer; clean tree' {
        $keys = @($GtL | ForEach-Object { if ($_ -cmatch '^\[[^]]*\] (gate open|gate answered|dispatch: S00[0-9])') { $Matches[1] } }) -join '|'
        (GtHas "gate open: S002 $em 1 question \(continue\); affects S004$") -and (GtHas "gate answered: S002 $em Q1=PostgreSQL \(by cli\)$") -and
        ($keys -ceq 'gate open|dispatch: S001|dispatch: S003|gate answered|dispatch: S004' -or $keys -ceq 'gate open|dispatch: S003|dispatch: S001|gate answered|dispatch: S004') -and
        ((GtText "$T/gp.snap.ans") -match 'gate-answer S002') -and (@(git log --format=%s) -ccontains 'chore(loopster): gate S002 answered') -and
        ((Get-Content -Raw -LiteralPath "$T/gp.order.s4") -cmatch '(?m)^  - Note from owner \(gate S002\): Which database\? = PostgreSQL\r?$') -and
        ((Get-Content -Raw -LiteralPath (Join-Path $GtA 'TASKS.md')) -cmatch '(?m)^- \[x\] \*\*S004\*\*') -and (IsClean) } {
        "keys: $(@($GtL | ForEach-Object { if ($_ -cmatch '^\[[^]]*\] (gate open|gate answered|dispatch: S00[0-9])') { $Matches[1] } }) -join '|')"; $GtL; GtText "$T/gp.snap.ans"; GtText "$T/gp.order.s4"; git status --short }
  }
  'heavy' {
    # kit 4.13 (S007, CAPACITY.md 5; the twin of selftest.sh section heavy, without the scope)
    BaseRepo; $hv = Join-Path $App 'loopster/heavy.ps1'; $jobs = Join-Path $T 'capacity/jobs'
    # HvStart <heavy.ps1> <words>: started in its own pwsh; HvEnd: input given, finished -> Code, Out, Err
    function HvStart { param([string]$File, [string[]]$Words)
        $i = [System.Diagnostics.ProcessStartInfo]::new($Pwsh)
        foreach ($x in @('-NoProfile', '-NonInteractive', '-File', $File) + $Words) { $i.ArgumentList.Add($x) }
        $i.UseShellExecute = $false; $i.RedirectStandardInput = $true; $i.RedirectStandardOutput = $true; $i.RedirectStandardError = $true; $i.WorkingDirectory = $PWD.Path
        $p = [System.Diagnostics.Process]::Start($i)
        return [pscustomobject]@{ P = $p; O = $p.StandardOutput.ReadToEndAsync(); E = $p.StandardError.ReadToEndAsync() }
    }
    function HvEnd { param($H, [string]$Text = '')
        try { $H.P.StandardInput.Write($Text); $H.P.StandardInput.Close() } catch { }
        if (-not $H.P.WaitForExit(90000)) { $H.P.Kill($true) }
        $script:ev = [pscustomobject]@{ Code = $H.P.ExitCode; Out = $H.O.Result -replace '\r', ''; Err = $H.E.Result -replace '\r', '' }
        return $script:ev
    }
    function Hv { HvEnd (HvStart $hv @($args)) }
    function WaitFor { param([scriptblock]$B) for ($i = 0; $i -lt 200; $i++) { if (& $B) { return $true }; Start-Sleep -Milliseconds 100 }; return $false }
    function JobCount { @(Get-ChildItem -LiteralPath $jobs -File -ErrorAction SilentlyContinue).Count }
    $say = { $script:ev | Format-List | Out-String }
    $hold = Join-Path $T 'bin/hold.py'   # runs until the file <name>.go exists, at most 60 s
    [System.IO.File]::WriteAllText($hold, "import os, sys, time`nn = sys.argv[1]`nopen(n + '.up', 'w').close()`nfor _ in range(600):`n    if os.path.exists(n + '.go'): break`n    time.sleep(0.1)`n")
    function HvHold { param([string]$Name, [string[]]$Words) $h = HvStart $hv ($Words + @($Python, $hold, (Join-Path $T $Name))); [void](WaitFor { Test-Path (Join-Path $T "$Name.up") }); return $h }
    function HvFree { param([string]$Name, $H) New-Item -ItemType File -Path (Join-Path $T "$Name.go") -Force | Out-Null; HvEnd $H }
    $touch = "import sys; open(sys.argv[1], 'w').close()"; $no = Join-Path $T 'no'; $yes = Join-Path $T 'yes'
    $argPy = Join-Path $T 'bin/args.py'; [System.IO.File]::WriteAllText($argPy, "import sys`nprint('|'.join(sys.argv[1:]))`n")
    $odd = @('-foo:bar', '-x:', '--', '$HOME', 'a  b', '', 'say "hi"', '-w', 'a,b'); $oddOut = ($odd -join '|') + "`n"

    $r = HvEnd (HvStart $hv @('shared', $Python, '-c', "import sys; sys.stdout.write(sys.stdin.read()); sys.stderr.write('err')")) 'in'
    Check 'heavy: input and output pass through' { $r.Code -eq 0 -and $r.Out -ceq 'in' -and $r.Err -ceq 'err' } $say
    Check 'heavy: exit codes: 0, 3, not found 127, wrong usage 64' {
        (Hv solo $Python -c 'pass').Code -eq 0 -and (Hv shared $Python -c 'raise SystemExit(3)').Code -eq 3 -and
        (Hv shared no-such-command-here).Code -eq 127 -and (Hv both $Python).Code -eq 64 -and (Hv).Code -eq 64 } $say
    if (-not $IsWindows) { Check 'heavy: a job ended by a signal gives 143' { (Hv shared sh -c 'kill -TERM $$').Code -eq 143 } $say }
    Check 'heavy: every argument arrives as it was written' { (Hv shared $Python $argPy @odd).Out -ceq $oddOut } $say
    $ps = Join-Path $T 'bin/job.ps1'; [System.IO.File]::WriteAllText($ps, "`"`$(`$args -join '|')`"`nexit 5`n")
    Check 'heavy: a .ps1 command runs with pwsh' { $r = Hv -w 60 shared $ps one 'two  three'; $r.Code -eq 5 -and $r.Out -ceq "one|two  three`n" } $say
    $low = if ($IsWindows) { 'import ctypes; k = ctypes.windll.kernel32; k.GetCurrentProcess.restype = ctypes.c_void_p; k.GetPriorityClass.argtypes = [ctypes.c_void_p]; print(k.GetPriorityClass(k.GetCurrentProcess()) == 0x4000)' } else { 'import os; print(os.nice(0) >= 10)' }
    Check 'heavy: a shared job runs at low processor priority' { (Hv shared $Python -c $low).Out.Trim() -ceq 'True' } $say
    $r = (& $Pwsh -NoProfile -NonInteractive -Command "`$a = & '$hv' shared '$Python' '$argPy' -foo:bar '--' 'a  b'; `"<`$a> `$LASTEXITCODE`"" 2>&1 | Out-String).Trim()
    Check "heavy: called inside a PowerShell session its output can be kept ($r)" { $r -ceq '<-foo:bar|--|a  b> 0' }

    # a computer with room for one: the second waits, then starts
    CapUse 8 1.6 15474 9200
    $a = HvHold 'a' @('--name', 'first', 'shared'); $r = Hv -w 1 shared $Python -c $touch $no
    Check "heavy: no room within -w gives 75 and starts nothing (rc=$($r.Code))" {
        $r.Code -eq 75 -and -not (Test-Path $no) -and $r.Err -ceq "heavy: waiting for room: memory allows no more (1 heavy job running)`nheavy: no room after 1 s: memory allows no more. Nothing was started.`n" } $say
    $b = HvStart $hv @('shared', $Python, '-c', $touch, $yes)
    $w = WaitFor { @(Get-Content -Path (Join-Path $jobs '*') -ErrorAction SilentlyContinue) -ccontains 'state=waiting' }; $early = Test-Path $yes
    [void](HvFree 'a' $a); $r = HvEnd $b
    Check 'heavy: the second job waits and starts after the first' { $w -and -not $early -and $r.Code -eq 0 -and (Test-Path $yes) } $say

    # solo: one per project, two projects together; a worktree has the turn of its main checkout
    CapUse 32 3.0 131072 110000
    $two = Join-Path $T 'two/app'; NewRepo $two; [void](Invoke-KitScript (Join-Path $Here 'install.ps1') $two)
    $wt = Join-Path $T 'wt'; git worktree add -q $wt *> $null
    $a = HvHold 'b' @('solo'); $r1 = Hv -w 1 solo $Python -c 'pass'; $r2 = Hv -w 0 shared $Python -c 'pass'
    $r3 = HvEnd (HvStart (Join-Path $two 'loopster/heavy.ps1') @('-w', '0', 'solo', $Python, '-c', 'pass'))
    $r4 = HvEnd (HvStart (Join-Path $wt 'loopster/heavy.ps1') @('-w', '0', 'solo', $Python, '-c', 'pass')); [void](HvFree 'b' $a)
    $r5 = HvEnd (HvStart (Join-Path $wt 'loopster/heavy.ps1') @('-w', '0', 'solo', $Python, '-c', 'pass'))
    Check "heavy: one solo job per project ($($r1.Code)), a shared job beside it ($($r2.Code)), another project's solo beside it ($($r3.Code))" {
        $r1.Code -eq 75 -and $r2.Code -eq 0 -and $r3.Code -eq 0 -and $r1.Err.StartsWith("heavy: waiting for its turn: another solo job of this project is running`n") } { $r1.Err; $r2.Err; $r3.Err }
    Check "heavy: a worktree shares the turn of its main checkout (held $($r4.Code), free $($r5.Code))" { $r4.Code -eq 75 -and $r5.Code -eq 0 -and -not (Test-Path (Join-Path $wt 'loopster/.state/heavy.lock')) } { $r4.Err; $r5.Err }

    # nested calls run at once, on a computer with room for one
    CapUse 8 1.0 15474 3300
    foreach ($o in 'shared', 'solo') {
        $r = @(foreach ($i in 'shared', 'solo') { $x = Hv $o $hv -w 0 $i $Python -c 'print(7)'; "$($x.Code) $($x.Out.Trim()) $($x.Err)".Trim() }) -join ', '
        Check "heavy: a shared and a solo call inside a $o job run at once ($r)" { $r -ceq '0 7, 0 7' }
    }
    CapUse 32 3.0 131072 110000

    # a process the job leaves behind
    $left = Join-Path $T 'bin/left.py'
    [System.IO.File]::WriteAllText($left, "import subprocess, sys`nd = subprocess.DEVNULL`np = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], stdin=d, stdout=d, stderr=d)`nprint(p.pid)`n")
    function HvLeft { $l = [int](Hv solo $Python $left).Out.Trim(); $alive = [bool](Get-Process -Id $l -ErrorAction SilentlyContinue); $r = Hv -w 0 solo $Python -c 'pass'; Stop-Process -Id $l -Force -ErrorAction SilentlyContinue; $alive -and $r.Code -eq 0 }
    Check 'heavy: a process the job leaves behind does not hold the turn' { HvLeft } $say

    # without Python (the one that is set does not exist): one at a time, shared and solo alike; a nested call still runs
    $env:LOOPSTER_PYTHON = Join-Path $T 'no-python'
    Check 'heavy: without Python the exit code and the arguments pass through' {
        $r = Hv shared $Python $argPy @odd; $r.Out -ceq $oddOut -and $r.Code -eq 0 -and (Hv solo $Python -c 'raise SystemExit(3)').Code -eq 3 -and
        (Hv shared no-such-command-here).Code -eq 127 -and (Hv both $Python).Code -eq 64 -and (Hv -w x solo $Python).Code -eq 64 } $say
    Check 'heavy: without Python a shared job runs at low processor priority' { (Hv shared $Python -c $low).Out.Trim() -ceq 'True' } $say
    Check 'heavy: without Python a call inside a heavy job runs at once' { $r = Hv solo $hv -w 0 shared $Python -c 'print(7)'; $r.Code -eq 0 -and $r.Out.Trim() -ceq '7' -and -not $r.Err } $say
    $a = HvHold 'n' @('shared'); $r = Hv -w 1 shared $Python -c $touch $no
    $b = HvStart $hv @('solo', $Python, '-c', 'pass'); Start-Sleep -Seconds 1; $early = $b.P.HasExited; [void](HvFree 'n' $a); $r2 = HvEnd $b
    Check "heavy: without Python one heavy job at a time (rc=$($r.Code), then $($r2.Code))" {
        $r.Code -eq 75 -and -not (Test-Path $no) -and -not $early -and $r2.Code -eq 0 -and
        $r.Err -ceq "heavy: Python is missing, so heavy jobs run one at a time`nheavy: no room after 1 s: another heavy job of this project is running. Nothing was started.`n" } { $r.Err; $r2.Err }
    Check 'heavy: without Python a process the job leaves behind does not hold the turn' { HvLeft } $say
    $r = (& $Pwsh -NoProfile -NonInteractive -Command "`$env:LOOPSTER_HEAVY_JOB = 'old'; & '$hv' solo '$Python' -c 'raise SystemExit(4)'; `"`$LASTEXITCODE `$env:LOOPSTER_HEAVY_JOB`"" 2>&1 | Out-String).Trim()
    Check "heavy: without Python the calling session stays as it was ($r)" { $r -ceq '4 old' }
    $env:LOOPSTER_PYTHON = $Python
    Check 'heavy: no job stays registered, no turn stays taken, and the tree is clean' { (JobCount) -eq 0 -and -not (Test-Path loopster/.state/heavy.turn) -and (IsClean) } { Get-ChildItem $jobs; git status --short }
  }
  'fit' {
    # As many steps at once as fit on this computer (4.13 S008, CAPACITY.md 4; the twin of selftest.sh section fit).
    # Stand-in worker: "+ <id>" and "- <id>" in $FIT_LOG around its work (a step on the main tree: "main <id>"). With
    # $FIT_GO set it works until the file $FIT_GO or $FIT_GO.<id> exists (or 240 s), then $FIT_SECS more.
    BaseRepo -Ready; $ready = $App
    @'
import json, os, re, subprocess, sys, time
DN = subprocess.DEVNULL
if sys.stdin is not None and not sys.stdin.isatty():
    sys.stdin.read()
def say(text):
    with open(os.environ["FIT_LOG"], "a", newline="\n") as f:
        f.write(text + "\n")
def out(text):
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "result": text,
                      "session_id": "sess-fit", "total_cost_usd": 0.01, "usage": {"input_tokens": 1, "output_tokens": 2}}))
    sys.stdout.flush()
def commit(paths, msg):
    subprocess.run(["git", "add", "--"] + paths, stdout=DN, check=True)
    subprocess.run(["git", "commit", "-qm", msg], stdout=DN, check=True)
if os.environ.get("LOOPSTER_PARALLEL_WORKER") != "1":
    p = os.path.join("loopster", "TASKS.md")
    s = open(p, encoding="utf-8", newline="").read()
    say("main " + re.search(r"(?m)^- \[ \] \*\*(S[0-9]+)", s).group(1))
    open(p, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \]", "- [x]", s, count=1))
    commit([p], "step")
    out("STEP_DONE")
    sys.exit(0)
sid = os.environ["LOOPSTER_STEP_ID"]; go = os.environ.get("FIT_GO")
say("+ " + sid)
t0 = time.time()
while go and not os.path.exists(go) and not os.path.exists(go + "." + sid) and time.time() - t0 < 240:
    time.sleep(0.2)
time.sleep(float(os.environ.get("FIT_SECS") or 0))
open("out-%s.txt" % sid, "w").write(sid + "\n")
commit(["out-%s.txt" % sid], "feat: %s [%s]" % (sid, sid))
os.makedirs(os.path.join("loopster", ".state", "handoff"), exist_ok=True)
with open(os.path.join("loopster", ".state", "handoff", sid + ".md"), "w", encoding="utf-8", newline="\n") as f:
    f.write("status: DONE\nmarker: STEP_DONE %s\n--- progress\n### %s \u2014 DONE \u2014 2026-12-05 10:12 UTC\n- Did: out-%s.txt\n- Verified: true\n- Commit: see git log\n- Handoff: none\n" % (sid, sid, sid))
say("- " + sid)
out("STEP_DONE " + sid)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/fit_claude.py') -Encoding utf8NoBOM
    $env:LOOPSTER_CLAUDE_BIN = Join-Path $T 'bin/fit_claude.py'
    $jobs = Join-Path $T 'capacity/jobs'; $em = [char]0x2014
    function FitRepo { # <name> <tag of step 1> <tag of step 2> ...: a copy of the installed repository with one step per tag
        $n = $args[0]; $i = 0
        $txt = "# Loop tasks - $n`n`n## Context loading`n- none`n`n## T1`n`n"
        foreach ($tag in @($args | Select-Object -Skip 1)) { $i++; $txt += "- [ ] **S$($i.ToString('000'))** {rung:sonnet-high est:1m $tag} Work. Verify: true`n" }
        [System.IO.File]::WriteAllText((Join-Path $T "$n.md"), $txt)
        $d = Join-Path $T "$n/app"; New-Item -ItemType Directory -Path (Split-Path $d) | Out-Null; Copy-Item -LiteralPath $ready -Destination $d -Recurse -Force; Set-Location $d
        [void](Invoke-KitScript loopster/new_program.ps1 $n (Join-Path $T "$n.md") -NoStart)
        $env:FIT_LOG = Join-Path $T "$n.fit"; [System.IO.File]::WriteAllText($env:FIT_LOG, '')
    }
    function FitStart { param([hashtable]$E = @{}) # the runner, with these variables; FitEnd waits for it
        foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, [string]$E[$k]) }
        $p = Start-Process -FilePath $Pwsh -ArgumentList "-NoProfile -NonInteractive -File `"$(Join-Path $PWD 'loopster/runner.ps1')`"" -RedirectStandardOutput (Join-Path $T 'fit.out') -NoNewWindow -PassThru
        $null = $p.Handle
        foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $(if ($fixed.ContainsKey($k)) { $fixed[$k] } else { $null })) }
        return $p
    }
    function FitEnd { param($P) if ($P.WaitForExit(400000)) { return $P.ExitCode }; try { $P.Kill($true) } catch { }; return -1 }
    function FitRun { param([hashtable]$E = @{}) return (FitEnd (FitStart $E)) }
    function FitWait { param([int]$Secs, [scriptblock]$B) for ($i = 0; $i -lt $Secs * 4; $i++) { if (& $B) { return $true }; Start-Sleep -Milliseconds 250 }; return $false }
    function FitLog { @(Get-Content -LiteralPath $env:FIT_LOG -ErrorAction SilentlyContinue | Where-Object { $_ }) }
    function FitHas { param([string]$Text) return ((FitLog) -ccontains $Text) }
    function FitStarted { param([int]$N) return (@((FitLog) -cmatch '^\+').Count -ge $N) }
    function FitMost { $n = 0; $m = 0; foreach ($l in (FitLog)) { if ($l[0] -eq '+') { $n++; if ($n -gt $m) { $m = $n } } elseif ($l[0] -eq '-') { $n-- } }; return $m }   # the most workers at one time
    function FitDone { param([int]$N) return (@(Get-Content -Path loopster/archive/*/TASKS.md -ErrorAction SilentlyContinue | Where-Object { $_ -cmatch '^- \[x\]' }).Count -eq $N -and (IsClean)) }
    function FitEmpty { return (-not @(Get-ChildItem -LiteralPath $jobs -ErrorAction SilentlyContinue).Count) }
    function FitText { return [string](Get-Content -Raw loopster/loopster.log -ErrorAction SilentlyContinue) }
    function FitLines { return (@([regex]::Matches((FitText), '(parallel steps run; |no more steps start for now: |room again: )[^\r\n]*') | ForEach-Object { $_.Value }) -join '|') }
    function FitGo { param([string]$Name) [System.IO.File]::WriteAllText((Join-Path $T $Name), '') }
    $say = { (FitLog) -join ' '; FitLines; git status --short; Get-Content -LiteralPath (Join-Path $T 'fit.out') -Tail 5 -ErrorAction SilentlyContinue; LogTail }
    $p12 = @('par') * 12

    # a large computer: all 12 ready steps at the same time (no fixed 8), each registered with its own process
    FitRepo fl @p12
    $p = FitStart @{ FIT_GO = (Join-Path $T 'fl.go') }
    $up = FitWait 200 { FitStarted 12 }
    Start-Sleep -Seconds 4   # each worker's host names its process
    $jt = @(Get-Content -Path (Join-Path $jobs '*') -ErrorAction SilentlyContinue)
    $nj = @($jt -cmatch '^kind=worker').Count; $np = @($jt -cmatch '^pid=' | Sort-Object -Unique).Count
    FitGo 'fl.go'; $rc = FitEnd $p
    Check "fit: 12 ready steps run at the same time on a large computer, each in the register ($(FitMost) at once, $nj jobs, $np processes, rc=$rc)" { $rc -eq 0 -and $up -and $nj -eq 12 -and $np -eq 12 } $say
    Check "fit: the log says how many fit, once: $(FitLines)" { (FitLines) -ceq 'parallel steps run; automatic: 148 fit now, then the processors are busy' } $say
    Check 'fit: all 12 done and merged, the register is empty, the metrics hold whole numbers' {
        $w = @(Get-Content -Path loopster/archive/*/metrics.jsonl | Where-Object { $_.Contains('"worker"') })
        (FitDone 12) -and (FitEmpty) -and $w.Count -eq 12 -and -not @($w | Where-Object { $_ -cnotmatch '"parallel": ?([2-9]|[1-9][0-9]+)[,}]' }).Count } $say

    # room for three, for one, and figures that cannot be read
    CapUse 8 1.0 15474 4700
    $p8 = @('par') * 8; FitRepo f3 @p8
    $p = FitStart @{ FIT_GO = (Join-Path $T 'f3.go'); FIT_SECS = '3' }
    [void](FitWait 100 { FitStarted 3 }); Start-Sleep -Seconds 8; FitGo 'f3.go'; $rc = FitEnd $p
    Check "fit: room for three: never more than 3 at once, all 8 done ($(FitMost) at once, rc=$rc; $(FitLines))" {
        $rc -eq 0 -and (FitMost) -eq 3 -and (FitDone 8) -and (FitEmpty) -and (FitLines) -ceq 'parallel steps run; automatic: 3 fit now, then memory allows no more' } $say
    CapUse 8 1.0 15474 3300
    FitRepo f1 par par par; $rc = FitRun @{ FIT_SECS = '7' }
    function FitOne { param([string]$Why) return ($rc -eq 0 -and (FitMost) -eq 1 -and (FitDone 3) -and (FitEmpty) -and (FitLines) -ceq "parallel steps run; automatic: $Why") }
    Check "fit: a full computer runs one step at a time ($(FitMost) at once, rc=$rc; $(FitLines))" { FitOne 'one at a time for now: memory allows no more' } $say
    [System.IO.File]::WriteAllText((Join-Path $T 'figures.json'), "{}`n")
    FitRepo f0 par par par; $rc = FitRun @{ FIT_SECS = '7' }
    Check "fit: figures that cannot be read: one at a time ($(FitMost) at once, rc=$rc; $(FitLines))" { FitOne "this computer's figures cannot be read, so one at a time" } $say
    # a computer that has no answer at all (capacity.py fails) counts as one whose figures cannot be read
    FitRepo fx par par; [System.IO.File]::WriteAllText((Join-Path $PWD 'loopster/engine/capacity.py'), "import sys`nsys.exit(4)`n"); git commit -qm broken -- loopster/engine/capacity.py
    $rc = FitRun @{ FIT_SECS = '7' }
    Check "fit: without an answer about room: one at a time ($(FitMost) at once, rc=$rc)" { $rc -eq 0 -and (FitMost) -eq 1 -and (FitDone 2) } $say

    # the figures get worse while steps run: nobody is stopped and nothing starts; better again: the rest starts
    CapUse 32 3.0 131072 110000
    FitRepo fs par par after:S001 after:S001 after:S001
    $p = FitStart @{ FIT_GO = (Join-Path $T 'fs.go') }
    [void](FitWait 100 { FitStarted 2 }); CapUse 8 1.0 15474 3300; FitGo 'fs.go.S001'
    [void](FitWait 100 { (FitText).Contains('no more steps start for now') }); Start-Sleep -Seconds 8
    $held = (FitLog) -join ' '
    CapUse 32 3.0 131072 110000; [void](FitWait 100 { FitStarted 5 }); FitGo 'fs.go'; $rc = FitEnd $p
    Check "fit: worse figures stop no worker and start none ($held)" { $held -ceq '+ S001 + S002 - S001' } $say
    Check "fit: one log line per change; with room again the rest runs (rc=$rc; $(FitLines))" {
        $rc -eq 0 -and (FitDone 5) -and (FitEmpty) -and -not (FitText).Contains('killed') -and
        (FitLines) -ceq 'parallel steps run; automatic: 148 fit now, then the processors are busy|no more steps start for now: memory allows no more (1 running)|room again: steps start as they become ready (1 running)' } $say

    # auto with steps that follow each other: the main tree, as at 1; the same two logs, apart from times and commits
    function FitPlain { param([string]$Name) # the log without times, commits, names and process numbers
        foreach ($l in @(Get-Content -LiteralPath loopster/loopster.log)) {
            $l = $l -creplace '^\[[^\]]*\] ', '' -creplace [regex]::Escape((Join-Path $T $Name)), 'R' -creplace 'archive/[0-9]+-[0-9]+-', 'archive/N-' -creplace '[0-9]+s', 'Ns' -creplace '\b[0-9a-f]{7,40}\b', 'SHA' -creplace 'pid [0-9]+', 'pid N' -creplace "\b$Name\b", 'P'
            if ($l -cnotmatch '^(Running|ok)') { $l }
        }
    }
    function FitMain { return ($rc -eq 0 -and ((FitLog) -join ' ') -ceq 'main S001 main S002 main S003' -and (FitDone 3) -and (FitEmpty) -and -not (Test-Path loopster/.worktrees) -and -not (FitLines)) }
    FitRepo fc par after:S001 after:S002; $rc = FitRun; $logC = @(FitPlain fc)
    Check "fit: in auto a chain of steps runs on the main tree, without a worktree or a line about room (rc=$rc)" { FitMain } $say
    FitRepo fo par par par; $rc = FitRun @{ LOOPSTER_PARALLEL = '1' }; $logO = @(FitPlain fo)
    Check "fit: at 1 independent steps run one by one on the main tree (rc=$rc)" { FitMain } $say
    Check 'fit: a chain in auto writes the same log as at 1' { ($logC -join "`n") -ceq ($logO -join "`n") } { Compare-Object $logC $logO | Out-String }

    # a number above 8 is a limit, not a wish
    FitRepo fn @p12
    $p = FitStart @{ FIT_GO = (Join-Path $T 'fn.go'); LOOPSTER_PARALLEL = '10' }
    [void](FitWait 200 { FitStarted 10 }); Start-Sleep -Seconds 7; $most = FitMost; FitGo 'fn.go'; $rc = FitEnd $p
    Check "fit: a number above 8 works and is the most ($most at once, rc=$rc; $(FitLines))" {
        $rc -eq 0 -and $most -eq 10 -and (FitDone 12) -and (FitEmpty) -and (FitLines) -ceq 'parallel steps run; at most 10 at once: 10 fit now, then your setting allows no more' } $say

    # the runner is killed while three steps run. The next one ends the workers it left (and the process that waits for
    # each), frees their places and finishes the program: S001 is done already and is merged, not run again
    FitRepo fk par par par
    $p = FitStart @{ FIT_GO = (Join-Path $T 'fk.go') }
    [void](FitWait 100 { FitStarted 3 }); Start-Sleep -Seconds 4; $p.Kill(); [void]$p.WaitForExit(10000)   # with a time: its workers still hold the output open
    $left = @(Get-ChildItem -LiteralPath $jobs).Count; FitGo 'fk.go.S001'; [void](FitWait 30 { FitHas '- S001' }); Start-Sleep -Seconds 1
    $rc = FitRun
    Check "fit: after a killed runner the next one ends its workers, merges what was done and finishes ($left jobs left by the kill, rc=$rc)" {
        $orph = [regex]::Matches((FitText), 'killed orphan worker').Count   # on Windows they end with their host process, unlogged
        $here = Join-Path $T 'fk'
        $rc -eq 0 -and $left -eq 3 -and (FitDone 3) -and (FitEmpty) -and ($IsWindows -or $orph -eq 2) -and (FitText).Contains('recover: S001 merged') -and
        @((FitLog) -cmatch 'S001').Count -eq 2 -and -not @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $c = "$($_.CommandLine)"; $c.Contains($here) -or $c.Contains('fit_claude') }).Count } $say
    # the same with one step left, already done in its worktree: merged, not run again
    FitRepo fr par after:S001
    $w = (& $Python -B loopster/engine/worktrees.py create --repo . --step S001 | Out-String).Trim()
    Set-Content -LiteralPath (Join-Path $w 'out-S001.txt') -Value 'S001'; git -C $w add out-S001.txt; git -C $w commit -qm 'feat: S001 [S001]'
    New-Item -ItemType Directory -Path (Join-Path $w 'loopster/.state/handoff') -Force | Out-Null
    [System.IO.File]::WriteAllText((Join-Path $w 'loopster/.state/handoff/S001.md'), "status: DONE`nmarker: STEP_DONE S001`n--- progress`n### S001 $em DONE $em 2026-12-05 10:12 UTC`n- Did: out-S001.txt`n- Verified: true`n- Commit: see git log`n- Handoff: none`n")
    $rc = FitRun
    Check "fit: in auto a step finished before a crash is merged, not run again, also when it is the only one ready (rc=$rc)" {
        $rc -eq 0 -and (FitText).Contains('recover: S001 merged') -and ((FitLog) -join ' ') -ceq 'main S002' -and (FitDone 2) } $say

    # no disk space for a worktree: the steps go on one by one on the main tree
    [System.IO.File]::WriteAllText((Join-Path $T 'figures.json'), "{`"cpus`": 32, `"load1`": 3.0, `"mem_total_mb`": 131072, `"mem_free_mb`": 110000, `"disk_free_mb`": 100}`n")
    FitRepo fd par par; $rc = FitRun @{ LOOPSTER_MIN_FREE_MB = '200' }
    Check "fit: without disk space for a copy the steps run on the main tree (rc=$rc; $(FitLines))" {
        $rc -eq 0 -and ((FitLog) -join ' ') -ceq 'main S001 main S002' -and (FitDone 2) -and (FitEmpty) -and (FitLines) -ceq 'no more steps start for now: disk space allows no more (0 running)' } $say
    CapUse 32 3.0 131072 110000

    # a step begun on the main tree is finished there before others run beside each other; parked work comes back there too
    FitRepo fb par par par; [System.IO.File]::WriteAllText((Join-Path $PWD 'loopster/.state/baseline.dirty'), "# program=fb step=S001`n# started=1`n"); $rc = FitRun
    Check "fit: a step begun on the main tree is finished there first (rc=$rc)" { $rc -eq 0 -and @(FitLog)[0] -ceq 'main S001' -and (FitHas '+ S002') -and (FitHas '+ S003') -and (FitDone 3) } $say
    FitRepo fp par par par; git branch loopster/parked/S002; $rc = FitRun
    Check "fit: a step with parked work runs on the main tree, the others beside each other (rc=$rc)" {
        $rc -eq 0 -and (FitHas 'main S002') -and -not (FitHas '+ S002') -and (FitHas '+ S001') -and (FitHas '+ S003') -and (FitDone 3) } $say

    # the machine policy wins when it is stricter, and counts the steps of every project
    $pol = Join-Path $T 'fit-policy.json'; [System.IO.File]::WriteAllText($pol, "{`"version`": 1, `"max_active_workers`": 2}`n")
    $cap = Join-Path $ready 'loopster/engine/capacity.py'
    $other = Start-Process -FilePath $Python -ArgumentList '-c "import time; time.sleep(300)"' -NoNewWindow -PassThru
    $ids = @(foreach ($i in 1, 2) { (@(& $Python -B $cap take --repo $ready --step "S90$i" --pid $other.Id --always) -cmatch '^id=')[0].Substring(3) })
    FitRepo fq par par par par
    $p = FitStart @{ FIT_SECS = '10'; LOOPSTER_POLICY = $pol }
    $wf = Join-Path $PWD 'loopster/.state/wait'
    $said = FitWait 100 { $x = @(Get-Content -LiteralPath $wf -ErrorAction SilentlyContinue); ($x -ccontains 'reason=the machine policy allows no more') -and ($x -ccontains 'kind=slot') }
    Start-Sleep -Seconds 6; $held = (FitLog) -join ' '
    foreach ($i in $ids) { [void](& $Python -B $cap done --repo $ready --job $i) }; $other.Kill(); $rc = FitEnd $p
    Check "fit: the machine policy counts other projects' steps and wins: waits, then at most 2 ($(FitMost) at once, rc=$rc; $(FitLines))" {
        $rc -eq 0 -and $said -and -not $held -and (FitMost) -eq 2 -and (FitDone 4) -and (FitEmpty) -and -not (Test-Path -LiteralPath $wf) } $say
    [System.IO.File]::WriteAllText($pol, "{`"version`": 1, `"max_active_workers`": 1}`n")
    FitRepo fw par par; $rc = FitRun @{ LOOPSTER_POLICY = $pol }
    Check "fit: in auto a policy of one step for the whole computer needs no separate copies (rc=$rc)" { $rc -eq 0 -and ((FitLog) -join ' ') -ceq 'main S001 main S002' -and (FitDone 2) -and (FitEmpty) } $say
    foreach ($k in 'FIT_LOG', 'FIT_GO', 'FIT_SECS') { [Environment]::SetEnvironmentVariable($k, $null) }
    Set-Location $App
  }
  'brief' {
    # kit 4.2 (S030, FEATURES 15.2-15.3; the twin of selftest.sh section brief). Program bp (brief, two topics) is
    # installed by new_program.ps1 -Brief and bq (brief) queued behind it. S001 of bp changes loopster/RULES.md, so S002
    # runs with a stale brief (report, log, metrics). bq is promoted with its brief, both are archived with theirs.
    # Then bn (no brief) and bo (brief) run with LOOPSTER_BRIEF=0: no paragraph, no environment; bn no field, bo off.
    BaseRepo -Ready
    $em = [char]0x2014; $script:BfErr = ''
    $env:CLAUDE_CONFIG_DIR = Join-Path $T 'bf-home'; [void][System.IO.Directory]::CreateDirectory($env:CLAUDE_CONFIG_DIR)
    [System.IO.File]::WriteAllText((Join-Path $env:CLAUDE_CONFIG_DIR 'CLAUDE.md'), "# Owner`n`n- a private line`n`n<!-- loop-kit:begin -->`n## Loop`n`n- Workers follow loopster/PROMPT.md and never ask.`n<!-- loop-kit:end -->`n")
    function BfSteps { param([string]$Name, [string[]]$Lines)
        [System.IO.File]::WriteAllText((Join-Path $T "$Name.md"), "# Loop tasks - $Name`n`nProgram: brief self-test.`n`n## Context loading`n- none`n" + (@($Lines | ForEach-Object { "$_`n" }) -join '')) }
    function BfBrief { param([string]$Name)   # the skeleton with every TODO filled
        $bf = Join-Path $T "$Name-brief.md"
        & $Python -B loopster/engine/brief.py skeleton (Join-Path $T "$Name.md") --slug $Name --repo . --out $bf 2>&1 | Out-Null
        $o = foreach ($l in ([System.IO.File]::ReadAllText($bf) -split "`n")) {
            if ($l.StartsWith('- `') -and $l.EndsWith(': TODO')) { $l.Substring(0, $l.Length - 4) + 'not needed by this demo program' }
            else { $l.Replace("$em TODO", "$em ``a``: what the topic does there") } }
        [System.IO.File]::WriteAllText($bf, ($o -join "`n")) }
    function BfPy { param([string[]]$A) $o = & $Python -B (Join-Path $T 'bf_check.py') @A 2>&1; if ($LASTEXITCODE -ne 0) { $script:BfErr = ($o | Out-String) }; $LASTEXITCODE -eq 0 }
    function BfText { param([string]$Sfx) $p = Join-Path $T "bf.$Sfx"; if (Test-Path -LiteralPath $p) { [System.IO.File]::ReadAllText($p).Replace("`r", '').TrimEnd("`n") } else { '<none>' } }
    function BfRun { param([hashtable]$E, [string]$OutName)
        foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, [string]$E[$k]) }
        $p = Start-Process -FilePath $Pwsh -ArgumentList "-NoProfile -NonInteractive -File `"$(Join-Path $PWD 'loopster/runner.ps1')`"" -RedirectStandardOutput (Join-Path $T $OutName) -NoNewWindow -PassThru
        $null = $p.Handle
        $rc = if ($p.WaitForExit(240000)) { $p.ExitCode } else { try { $p.Kill($true) } catch { }; -1 }
        foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $null) }
        $env:LOOPSTER_CLAUDE_BIN = $fixed.LOOPSTER_CLAUDE_BIN
        return $rc }
    function BfArch { param([string]$Slug) $d = @(Get-ChildItem loopster/archive -Directory -Filter "*-$Slug" -ErrorAction SilentlyContinue); if ($d.Count) { $d[0].FullName } else { Join-Path $T 'none' } }
    BfSteps bp @('', '## T1 - First', '', '- [ ] **S001** {rung:opus-high} One. Verify: true', '', '## T2 - Second', '', '- [ ] **S002** {rung:opus-high} Two. Verify: true')
    BfSteps bq @('', '## T1 - Only', '', '- [ ] **S001** {rung:opus-high} Q one. Verify: true')
    BfBrief bp; BfBrief bq
    [System.IO.File]::WriteAllText((Join-Path $T 'bad-brief.md'), [System.IO.File]::ReadAllText((Join-Path $T 'bp-brief.md')) + "`nTODO fill this`n")
    Check 'brief: the filled skeletons pass brief.py check' {
        & $Python -B loopster/engine/brief.py check (Join-Path $T 'bp-brief.md') --steps (Join-Path $T 'bp.md') 2>&1 | Out-Null; $a = $LASTEXITCODE
        & $Python -B loopster/engine/brief.py check (Join-Path $T 'bq-brief.md') --steps (Join-Path $T 'bq.md') 2>&1 | Out-Null
        ($a -eq 0) -and ($LASTEXITCODE -eq 0) } { & $Python -B loopster/engine/brief.py check (Join-Path $T 'bp-brief.md') --steps (Join-Path $T 'bp.md') 2>&1 }
    $r1 = Invoke-KitScript loopster/new_program.ps1 -Check (Join-Path $T 'bp.md') -Brief (Join-Path $T 'bad-brief.md')
    $r2 = Invoke-KitScript loopster/new_program.ps1 bx (Join-Path $T 'bp.md') -NoStart -Brief (Join-Path $T 'bp-brief.md')
    $r3 = Invoke-KitScript loopster/new_program.ps1 -Check (Join-Path $T 'bp.md') --brief (Join-Path $T 'bp-brief.md')
    Check 'brief: -Check with a failing brief exits 65, a brief titled for another slug exits 65, nothing installed; -Check with a good one says ok' {
        ($r1.Code -eq 65) -and ($r1.Out -match 'brief check found errors') -and ($r2.Code -eq 65) -and ($r2.Out -match 'does not name the program bx') -and
        ($r3.Code -eq 0) -and ($r3.Out -match '(?m)^ok: ') -and -not (Test-Path loopster/TASKS.md) -and -not (Test-Path loopster/briefs) -and -not (Test-Path loopster/queue/briefs) } { $r1.Out; $r2.Out; $r3.Out }
    [void](Invoke-KitScript loopster/new_program.ps1 bp (Join-Path $T 'bp.md') -NoStart -Brief (Join-Path $T 'bp-brief.md'))
    [void](Invoke-KitScript loopster/new_program.ps1 bq (Join-Path $T 'bq.md') -Brief (Join-Path $T 'bq-brief.md') -NoStart)
    Check "brief: installed: loopster/briefs/bp.md in the start commit, Brief: line after the title (no Spec / plan line) in the header, snapshots written; bq's brief queued by slug" {
        $tl = @(Get-Content -LiteralPath loopster/TASKS.md)
        ((git log -1 --format=%s -- loopster/briefs/bp.md) -ceq 'chore(loopster): start program bp') -and
        ([System.IO.File]::ReadAllText((Join-Path $PWD 'loopster/briefs/bp.md')) -ceq [System.IO.File]::ReadAllText((Join-Path $T 'bp-brief.md'))) -and
        ($tl[2] -ceq '# Loop tasks - bp') -and ($tl[3] -ceq 'Brief: `loopster/briefs/bp.md` (compiled view; loopster/RULES.md, CLAUDE.md and the spec stay the source of truth)') -and
        (@($tl -cmatch '^Brief: ').Count -eq 1) -and (Test-Path loopster/.state/brief-snap/bp/rules.txt) -and
        ([System.IO.File]::ReadAllText((Join-Path $PWD 'loopster/queue/briefs/bq.md')) -ceq [System.IO.File]::ReadAllText((Join-Path $T 'bq-brief.md'))) -and (@(Get-ChildItem loopster/queue -Filter '*.md' -File).Count -eq 1) } { Get-Content loopster/TASKS.md -TotalCount 6; Get-ChildItem -Recurse loopster/.state/brief-snap, loopster/queue -Name }
    @'
import json, os, re, shutil, subprocess, sys
DN = subprocess.DEVNULL
prompt = sys.stdin.read() if sys.stdin is not None and not sys.stdin.isatty() else ""
tp, pp, rp = os.path.join("loopster", "TASKS.md"), os.path.join("loopster", "PROGRESS.md"), os.path.join("loopster", "RULES.md")
t = open(tp, encoding="utf-8").read()
step = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]*)\*\*", t).group(1); prog = re.search(r"(?m)^<!-- program: (.*) -->$", t).group(1)
o = os.path.join(os.environ["BF"], "bf.%s.%s" % (prog, step))
want = "Brief mode: this program has a brief (loopster/briefs/%s.md). In procedure step 2, run `python3 -B loopster/engine/brief.py topic <step id>`" % prog
open(o + ".prompt", "w").write("yes" if want in prompt else "no")
open(o + ".any", "w").write("yes" if "instead of reading loopster/RULES.md and the TASKS header" in prompt else "no")  # the runner paragraph, not PROMPT.md's section
e = os.environ
open(o + ".env", "w").write("%s|%s|%d" % (e.get("LOOPSTER_BRIEF_FILE", "unset"), e.get("LOOPSTER_BRIEF_TOPIC", "unset"), len([k for k in e if k.startswith("LOOPSTER_BRIEF_")])))
open(o + ".know", "w").write(e.get("LOOPSTER_KNOWLEDGE", "unset"))
open(o + ".inh", "w").write("%s|%s|%s" % (e.get("LOOP_STEP_ID", "unset"), e.get("LOOP_BRIEF_FILE", "unset"), e.get("LOOPSTER_STEP_ID", "unset")))
if os.path.exists(os.path.join("loopster", ".state", "brief-stale")):
    shutil.copy(os.path.join("loopster", ".state", "brief-stale"), o + ".stale")
if os.path.exists(os.path.join("loopster", "briefs", prog + ".md")):
    r = subprocess.run([sys.executable, "-B", os.path.join("loopster", "engine", "brief.py"), "topic", step], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    open(o + ".topic", "wb").write(r.stdout.replace(b"\r\n", b"\n"))
files = []
if (prog, step) == ("bp", "S001"):
    with open(rp, "a", encoding="utf-8", newline="\n") as f:
        f.write("\n- A rule added by S001.\n")
    files = [rp]
if (prog, step) == ("bk", "S001"):
    with open("app.py", "a", encoding="utf-8", newline="\n") as f:
        f.write("def two():\n    return 2\n")
    files = ["app.py"]
s = open(tp, encoding="utf-8", newline="").read()
open(tp, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \] \*\*%s\*\*" % step, "- [x] **%s**" % step, s, count=1))
with open(pp, "a", encoding="utf-8", newline="\n") as f:
    f.write("\n### %s — DONE — now\n- Did: stand-in\n" % step)
paths = [tp, pp] + files
subprocess.run(["git", "add"] + paths, stdout=DN, check=True); subprocess.run(["git", "commit", "-qm", "feat: %s [%s]" % (step, step), "--"] + paths, stdout=DN, check=True)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "result": "STEP_DONE " + step,
                  "session_id": "sess-bf", "total_cost_usd": 0.01, "usage": {"input_tokens": 1, "output_tokens": 2}}))
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/bf_claude.py') -Encoding utf8NoBOM
    @'
import json, sys
rows = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8") if l.strip()]
att = [(r["step"], r.get("brief", "-")) for r in rows if r.get("step")]
want = [tuple(x.split(":")) for x in sys.argv[2:]]
assert att == want, (att, want)
'@ | Set-Content -LiteralPath (Join-Path $T 'bf_check.py') -Encoding utf8NoBOM
    $n0 = LogLines
    $rc = BfRun @{ BF = $T; LOOPSTER_CLAUDE_BIN = (Join-Path $T 'bin/bf_claude.py') } 'bf.out'
    $L = @(Get-Content -LiteralPath loopster/loopster.log | Select-Object -Skip $n0)
    $AP = BfArch bp; $AQ = BfArch bq
    Check "brief: workers got the Brief mode paragraph and LOOPSTER_BRIEF_FILE/LOOPSTER_BRIEF_TOPIC of their topic (rc=$rc)" {
        ($rc -eq 0) -and ("$(BfText 'bp.S001.prompt') $(BfText 'bp.S002.prompt') $(BfText 'bq.S001.prompt')" -ceq 'yes yes yes') -and
        ((BfText 'bp.S001.env') -ceq 'loopster/briefs/bp.md|T1|2') -and ((BfText 'bp.S002.env') -ceq 'loopster/briefs/bp.md|T2|2') -and ((BfText 'bq.S001.env') -ceq 'loopster/briefs/bq.md|T1|2') } { BfText 'bp.S001.env'; BfText 'bp.S002.env'; $L }
    Check 'brief: S001 fresh (no report); S002 saw the stale report with the added RULES line, and brief.py topic gave its T2 section and the report' {
        $st = @((BfText 'bp.S002.stale') -split "`n"); $tp = BfText 'bp.S002.topic'
        ((BfText 'bp.S001.stale') -ceq '<none>') -and ($st[0] -cmatch '^Brief stale: 1 of ') -and ($st -ccontains '- rules (loopster/RULES.md, whole): changed') -and ($st -ccontains '  + - A rule added by S001.') -and
        ($tp -cmatch '(?m)^## Topic T2') -and -not ($tp -cmatch '(?m)^## Topic T1') -and ($tp -cmatch '(?m)^Brief stale: 1 of ') -and ((BfText 'bp.S001.topic') -cmatch '(?m)^## Topic T1') } { BfText 'bp.S002.stale'; BfText 'bp.S002.topic' }
    Check 'brief: log: brief: stale S002 (rules) once for bp and once for bq, nothing else about briefs' {
        (@($L -cmatch 'brief: ').Count -eq 2) -and (@($L -cmatch '\] brief: stale S002 \(rules\)$').Count -eq 1) -and (@($L -cmatch '\] brief: stale S001 \(rules\)$').Count -eq 1) } { $L }
    Check "brief: metrics brief=on, stale, stale; bq's brief moved to loopster/briefs/ in its start commit; both archived with brief.md; snapshots gone" {
        $sc = git log --format=%h --grep='^chore(loopster): start program bq$'
        (BfPy @((Join-Path $AP 'metrics.jsonl'), 'S001:on', 'S002:stale')) -and (BfPy @((Join-Path $AQ 'metrics.jsonl'), 'S001:stale')) -and
        (@(git show --name-only --format= $sc) -ccontains 'loopster/briefs/bq.md') -and
        ([System.IO.File]::ReadAllText((Join-Path $AP 'brief.md')) -ceq [System.IO.File]::ReadAllText((Join-Path $T 'bp-brief.md'))) -and
        ([System.IO.File]::ReadAllText((Join-Path $AQ 'brief.md')) -ceq [System.IO.File]::ReadAllText((Join-Path $T 'bq-brief.md'))) -and
        -not (git ls-files loopster/briefs) -and -not (Test-Path loopster/queue/briefs/bq.md) -and (git ls-files (Join-Path $AP 'brief.md')) -and
        -not (Test-Path loopster/.state/brief-snap/bp) -and -not (Test-Path loopster/.state/brief-snap/bq) -and -not (Test-Path loopster/.state/brief-stale) -and (IsClean) } { $script:BfErr; git status --short; $L }
    BfSteps bn @('', '## T1 - N', '', '- [ ] **S001** {rung:opus-high} N one. Verify: true')
    BfSteps bo @('', '## T1 - O', '', '- [ ] **S001** {rung:opus-high} O one. Verify: true')
    BfBrief bo
    [void](Invoke-KitScript loopster/new_program.ps1 bn (Join-Path $T 'bn.md') -NoStart)
    [void](Invoke-KitScript loopster/new_program.ps1 bo (Join-Path $T 'bo.md') -NoStart -Brief (Join-Path $T 'bo-brief.md'))
    $n0 = LogLines
    # started as if inside a worker session (4.12 S015a): the runner drops a worker's own per-step variables, both names
    # (the worker then gets the runner's own LOOPSTER_STEP_ID under its old name LOOP_STEP_ID too, RENAME 5)
    $rc = BfRun @{ BF = $T; LOOPSTER_CLAUDE_BIN = (Join-Path $T 'bin/bf_claude.py'); LOOPSTER_BRIEF = '0'; LOOPSTER_BRIEF_FILE = '/x'; LOOPSTER_BRIEF_TOPIC = 'T9'; LOOP_BRIEF_FILE = '/y'
        LOOP_STEP_ID = 'S9'; LOOPSTER_TESTS_LEVEL = 'full'; LOOPSTER_GUARD_STATE = '/g'; LOOPSTER_TURN_STATE = '/t'; LOOPSTER_PARALLEL_WORKER = '1'; LOOPSTER_WORKTREE = '/w' } 'bf2.out'
    $L = @(Get-Content -LiteralPath loopster/loopster.log | Select-Object -Skip $n0)
    $AN = BfArch bn; $AO = BfArch bo
    Check "brief: a runner started with a worker's LOOPSTER_BRIEF_FILE=/x LOOP_STEP_ID=S9 (and the other per-step variables) gives its stub worker neither (rc=$rc)" {
        ($rc -eq 0) -and ((BfText 'bn.S001.inh') -ceq 'S001|unset|S001') -and ((BfText 'bo.S001.inh') -ceq 'S001|unset|S001') } { BfText 'bn.S001.inh'; BfText 'bo.S001.inh'; BfText 'bn.S001.env'; BfText 'bo.S001.env' }
    Check "brief: no brief: no paragraph, no LOOPSTER_BRIEF_* variable, no brief field, no Brief line; LOOPSTER_BRIEF=0: none either, brief=off; no brief log line (rc=$rc)" {
        ($rc -eq 0) -and ("$(BfText 'bn.S001.any') $(BfText 'bo.S001.any')" -ceq 'no no') -and ((BfText 'bn.S001.env') -ceq 'unset|unset|0') -and ((BfText 'bo.S001.env') -ceq 'unset|unset|0') -and
        (BfPy @((Join-Path $AN 'metrics.jsonl'), 'S001:-')) -and (BfPy @((Join-Path $AO 'metrics.jsonl'), 'S001:off')) -and -not (@(Get-Content (Join-Path $AN 'TASKS.md')) -cmatch '^Brief:') -and
        -not (Test-Path (Join-Path $AN 'brief.md')) -and (Test-Path (Join-Path $AO 'brief.md')) -and -not @($L -cmatch 'brief').Count } { $script:BfErr; $L }
    # Knowledge files (4.2 S037, FEATURES 16.4-16.5). The project gets loopster/knowledge/map.md with an entry for app.py
    # (stamped, committed). Program bk's brief points its topic to map.md#k-app-py; bk S001 changes app.py, so S002 gets
    # the Knowledge stale block (the brief's own sources are fresh), the log names the anchor, metrics say stale, and
    # brief.py topic inlines the section; the worker has no LOOPSTER_KNOWLEDGE. bl (same pointer, entry still stale) runs
    # with LOOPSTER_KNOWLEDGE=0 in models.conf: -no-knowledge, no report, brief=on, the worker gets LOOPSTER_KNOWLEDGE=0, no block.
    # A kit re-install, new_program and the archive leave loopster/knowledge/ as it was.
    [System.IO.File]::WriteAllText((Join-Path $PWD 'app.py'), "def one():`n    return 1`n")
    [void][System.IO.Directory]::CreateDirectory((Join-Path $PWD 'loopster/knowledge'))
    $km = ('<!-- loop-{0}: 1 -->' -f 'knowledge') + "`n# Knowledge map: app`n`n## Code {#k-code}`n`nThe code.`n`n### ``app.py`` $em the app {#k-app-py}`n`nSources: ``app.py`` @000000000000`n`n- For: the demo app.`n"
    [System.IO.File]::WriteAllText((Join-Path $PWD 'loopster/knowledge/map.md'), $km)
    & $Python -B loopster/engine/knowledge.py stamp --all 2>&1 | Out-Null
    git add app.py loopster/knowledge/map.md; git commit -qm knowledge -- app.py loopster/knowledge/map.md
    $kmap = [System.IO.File]::ReadAllText((Join-Path $PWD 'loopster/knowledge/map.md'))
    function BkPoint { param([string]$Name)   # a knowledge pointer line under the first topic's ### Files
        $bf = Join-Path $T "$Name-brief.md"; $tl = [System.Collections.Generic.List[string]]([System.IO.File]::ReadAllText($bf) -split "`n")
        $i0 = 0; while (-not $tl[$i0].StartsWith('## Topic ')) { $i0++ }
        $tl.Insert($tl.IndexOf('### Files', $i0) + 2, "- knowledge: map.md#k-app-py $em the app this topic changes")
        [System.IO.File]::WriteAllText($bf, ($tl -join "`n")) }
    BfSteps bk @('', '## T1 - K', '', '- [ ] **S001** {rung:opus-high} K one. Verify: true', '- [ ] **S002** {rung:opus-high} K two. Verify: true')
    BfSteps bl @('', '## T1 - L', '', '- [ ] **S001** {rung:opus-high} L one. Verify: true')
    BfBrief bk; BfBrief bl; BkPoint bk; BkPoint bl
    Check 'knowledge: briefs with a knowledge pointer pass brief.py check' {
        & $Python -B loopster/engine/brief.py check (Join-Path $T 'bk-brief.md') --steps (Join-Path $T 'bk.md') 2>&1 | Out-Null; $a = $LASTEXITCODE
        & $Python -B loopster/engine/brief.py check (Join-Path $T 'bl-brief.md') --steps (Join-Path $T 'bl.md') 2>&1 | Out-Null
        ($a -eq 0) -and ($LASTEXITCODE -eq 0) } { & $Python -B loopster/engine/brief.py check (Join-Path $T 'bk-brief.md') --steps (Join-Path $T 'bk.md') 2>&1 }
    [void](Invoke-KitScript loopster/new_program.ps1 bk (Join-Path $T 'bk.md') -NoStart -Brief (Join-Path $T 'bk-brief.md'))
    $n0 = LogLines
    $rc = BfRun @{ BF = $T; LOOPSTER_CLAUDE_BIN = (Join-Path $T 'bin/bf_claude.py') } 'bf3.out'
    $L = @(Get-Content -LiteralPath loopster/loopster.log | Select-Object -Skip $n0)
    $AK = BfArch bk
    Check "knowledge: S001 fresh; S002's report has only the Knowledge stale block for map.md#k-app-py; brief.py topic inlined the section; no LOOPSTER_KNOWLEDGE for the worker (rc=$rc)" {
        $st = @((BfText 'bk.S002.stale') -split "`n"); $tp = @((BfText 'bk.S002.topic') -split "`n")
        ($rc -eq 0) -and ((BfText 'bk.S001.stale') -ceq '<none>') -and ($st[0] -ceq 'Knowledge stale: 1 of 1 sections this step reads have changed sources.') -and
        ($st -ccontains '- map.md#k-app-py: app.py changed') -and -not ($st -cmatch '^Brief stale') -and
        ($tp -ccontains '## Knowledge (inlined from loopster/knowledge/)') -and ($tp -ccontains '<!-- map.md#k-app-py -->') -and (@($tp -cmatch 'the demo app').Count -gt 0) -and
        ("$(BfText 'bk.S001.know') $(BfText 'bk.S002.know')" -ceq 'unset unset') } { BfText 'bk.S002.stale'; BfText 'bk.S002.topic'; BfText 'bk.S002.know'; $L }
    Check 'knowledge: log brief: stale S002 (map.md#k-app-py) once, nothing else about briefs; metrics brief=on, stale' {
        (@($L -cmatch 'brief: ').Count -eq 1) -and (@($L -cmatch '\] brief: stale S002 \(map\.md#k-app-py\)$').Count -eq 1) -and
        (BfPy @((Join-Path $AK 'metrics.jsonl'), 'S001:on', 'S002:stale')) } { $script:BfErr; $L }
    [void](Invoke-KitScript loopster/new_program.ps1 bl (Join-Path $T 'bl.md') -NoStart -Brief (Join-Path $T 'bl-brief.md'))
    [System.IO.File]::AppendAllText((Join-Path $PWD 'loopster/models.conf'), "LOOPSTER_KNOWLEDGE=0`n"); git commit -qm 'knowledge off' -- loopster/models.conf   # not in the environment: the runner passes it
    $rc = BfRun @{ BF = $T; LOOPSTER_CLAUDE_BIN = (Join-Path $T 'bin/bf_claude.py') } 'bf4.out'
    $AL = BfArch bl
    Check "knowledge: LOOPSTER_KNOWLEDGE=0: no report, brief=on, the worker got LOOPSTER_KNOWLEDGE=0 and no inlined block (rc=$rc)" {
        $tp = BfText 'bl.S001.topic'
        ($rc -eq 0) -and ((BfText 'bl.S001.stale') -ceq '<none>') -and (BfPy @((Join-Path $AL 'metrics.jsonl'), 'S001:on')) -and ((BfText 'bl.S001.know') -ceq '0') -and
        -not ($tp -cmatch '(?m)^## Knowledge') -and $tp.Contains('- knowledge: map.md#k-app-py') } { $script:BfErr; BfText 'bl.S001.know'; $tp }
    $ri = Invoke-KitScript (Join-Path $Here 'install.ps1') $App
    Check "knowledge: a kit re-install, new_program and two archives left loopster/knowledge/ as it was: same bytes, one commit, not ignored (rc=$($ri.Code))" {
        ($ri.Code -eq 0) -and ([System.IO.File]::ReadAllText((Join-Path $PWD 'loopster/knowledge/map.md')) -ceq $kmap) -and
        ((@(Get-ChildItem -Force loopster/knowledge -Name) -join ',') -ceq 'map.md') -and ((@(git log --format=%s -- loopster/knowledge) -join ',') -ceq 'knowledge') -and
        -not (git status --short -- loopster/knowledge) -and -not (git check-ignore loopster/knowledge/map.md) -and
        -not ((Test-Path .gitignore) -and (Select-String -LiteralPath .gitignore -Pattern knowledge -Quiet)) } { $ri.Out; git log --format=%s -- loopster/knowledge; git status --short }
    Remove-Item Env:CLAUDE_CONFIG_DIR -ErrorAction SilentlyContinue
  }
  'parallel' {
    # 5c. kit 4.1 parallel mode in runner.ps1 (S005, FEATURES 5.5-5.7; the twins of selftest.sh section parallel):
    # with LOOPSTER_PARALLEL=2 two `par` steps run at once, each in its worktree, told its step and worktree in the prompt
    # and the environment; the runner records each handoff in a `chore(loopster): record <id> [<id>]` commit, logs
    # `dispatch:` and ` . worker=w<n>` lines and writes the worker fields into metrics; a barrier then runs alone.
    @'
import json, os, re, subprocess, sys, time
DN = subprocess.DEVNULL
prompt = sys.stdin.read() if sys.stdin is not None and not sys.stdin.isatty() else ""
log = os.environ["FAKE_ARGS"]
def out(text):
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "result": text,
                      "session_id": "sess-par", "total_cost_usd": 0.01, "usage": {"input_tokens": 1, "output_tokens": 2}}))
    sys.stdout.flush()
def commit(paths, msg):
    subprocess.run(["git", "add", "--"] + paths, stdout=DN, check=True)
    subprocess.run(["git", "commit", "-qm", msg], stdout=DN, check=True)
if os.environ.get("LOOPSTER_PARALLEL_WORKER") != "1":
    p = os.path.join("loopster", "TASKS.md")
    s = open(p, encoding="utf-8", newline="").read()
    m = re.search(r"(?m)^- \[ \] \*\*(S[0-9]+)", s)
    with open(log, "a") as f:
        f.write("serial %s\n" % (m.group(1) if m else "-"))
    secs = os.environ.get("FAKE_SECS_" + (m.group(1) if m else "-")) or os.environ.get("FAKE_STEP_SECS")
    if secs:
        time.sleep(float(secs))
    s = re.sub(r"(?m)^- \[ \]", "- [x]", s, count=1)
    open(p, "w", encoding="utf-8", newline="").write(s)
    commit([p], "step")
    out("STEP_DONE")
    sys.exit(0)
sid = os.environ["LOOPSTER_STEP_ID"]; wt = os.environ["LOOPSTER_WORKTREE"]
same = os.path.realpath(os.getcwd()) == os.path.realpath(wt)
told = "Parallel mode" in prompt and ("step %s " % sid) in prompt and wt in prompt
with open(log, "a") as f:
    f.write("%s start %d same=%d tail=%s prompt=%d\n" % (sid, int(time.time()), same, os.path.basename(os.path.dirname(os.path.realpath(wt))) + "/" + os.path.basename(wt), told))
if sid == os.environ.get("FAKE_LIMIT") and not os.path.exists(os.environ["FAKE_LIMIT_DONE"]):
    open(os.environ["FAKE_LIMIT_DONE"], "w").close()
    print(json.dumps({"type": "result", "subtype": "error", "is_error": True, "num_turns": 1, "result": "You've hit your limit",
                      "session_id": "sess-par", "total_cost_usd": 0, "usage": {"input_tokens": 1, "output_tokens": 1}}))
    sys.exit(1)
if sid == os.environ.get("FAKE_SLOW") and not os.path.exists(os.environ["FAKE_SLOW_DONE"]):
    open(os.environ["FAKE_SLOW_DONE"], "w").close(); time.sleep(30)
time.sleep(float(os.environ.get("FAKE_SECS_" + sid) or os.environ.get("FAKE_STEP_SECS") or 2))
if sid == os.environ.get("FAKE_LATE"):
    time.sleep(3)
if os.environ.get("FAKE_SHARED"):
    open("shared.txt", "w").write(sid + "\n"); subprocess.run(["git", "add", "shared.txt"], stdout=DN, check=True)
if sid == os.environ.get("FAKE_TASKS_EDIT"):
    open(os.path.join("loopster", "TASKS.md"), "a", encoding="utf-8").write("- [ ] **S099** sneaked in\n")
    subprocess.run(["git", "add", "loopster/TASKS.md"], stdout=DN, check=True)
open("out-%s.txt" % sid, "w").write(sid + "\n")
commit(["out-%s.txt" % sid], "feat: %s [%s]" % (sid, sid))
os.makedirs(os.path.join("loopster", ".state", "handoff"), exist_ok=True)
with open(os.path.join("loopster", ".state", "handoff", sid + ".md"), "w", encoding="utf-8", newline="\n") as f:
    f.write("status: DONE\nmarker: STEP_DONE %s\n--- progress\n### %s \u2014 DONE \u2014 2026-12-05 10:12 UTC\n- Did: out-%s.txt\n- Verified: true\n- Commit: see git log\n- Handoff: none\n" % (sid, sid, sid))
out("STEP_DONE %s" % sid)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/par_claude.py') -Encoding utf8NoBOM
    $env:LOOPSTER_CLAUDE_BIN = Join-Path $T 'bin/par_claude.py'; $env:FAKE_ARGS = Join-Path $T 'par-args.log'
    $md = [char]0xB7; $em = [char]0x2014
    function ParRepo { # <dir> <program> [<S002 Verify: clause>]: an installed repository with two `par` steps and a barrier, the program installed
        param([string]$Dir, [string]$Name, [string]$V2 = 'true')
        NewRepo $Dir; [void](Invoke-KitScript (Join-Path $Here 'install.ps1') $Dir); Set-Location $Dir
        $rules = [System.IO.File]::ReadAllText((Join-Path $Dir 'loopster/RULES.md')) -replace '(?m)^.*PROJECT-SPECIFICS-PENDING.*\r?\n', ''
        [System.IO.File]::WriteAllText((Join-Path $Dir 'loopster/RULES.md'), $rules); git commit -qm rules -- loopster/RULES.md
        $txt = "# Loop tasks - $Name`n`n## Context loading`n- none`n`n## T1`n`n- [ ] **S001** {rung:sonnet-high est:1m par} One. Verify: true`n- [ ] **S002** {rung:sonnet-high est:1m par} Two. Verify: $V2`n- [ ] **S003** {rung:sonnet-high est:1m} Three. Verify: true`n"
        [System.IO.File]::WriteAllText((Join-Path $T "$Name.md"), $txt)
        [void](Invoke-KitScript loopster/new_program.ps1 $Name (Join-Path $T "$Name.md") -NoStart)
        Set-Content -LiteralPath $env:FAKE_ARGS -Value $null
    }
    function ParArch { param([string]$Name) $d = @(Get-ChildItem loopster/archive -Directory -Filter "*-$Name" -ErrorAction SilentlyContinue); if ($d.Count) { $d[0].FullName } else { Join-Path $PWD 'loopster' } }
    function Rows { param([string]$Name) @(Get-Content (Join-Path (ParArch $Name) 'metrics.jsonl') -ErrorAction SilentlyContinue | Where-Object { $_ } | ForEach-Object { $_ | ConvertFrom-Json } | Where-Object { -not ($_.PSObject.Properties.Name -contains 'kind') }) }
    function Has { param($Row, [string]$K) $Row.PSObject.Properties.Name -contains $K }
    function FakeArgs { @(Get-Content -LiteralPath $env:FAKE_ARGS -ErrorAction SilentlyContinue | Where-Object { $_ }) }
    function Log { Get-Content -Raw loopster/loopster.log }

    ParRepo (Join-Path $T 'par/app') par
    $env:LOOPSTER_PARALLEL = '2'; $r = Invoke-KitScript loopster/runner.ps1; $env:LOOPSTER_PARALLEL = $null
    $l = Log; $a = FakeArgs
    Check "parallel: two par steps dispatched to two workers, then the barrier alone (rc=$($r.Code))" {
        ($r.Code -eq 0) -and $l.Contains("dispatch: S001 $([char]0x2192) w1 (sonnet-high)") -and $l.Contains("dispatch: S002 $([char]0x2192) w2 (sonnet-high)") -and -not $l.Contains('dispatch: S003') -and ($a -ccontains 'serial S003')
    } { $r.Out; FakeArgs; LogTail }
    Check 'parallel: each worker ran in its worktree, told its step and worktree in the prompt' {
        (@($a -cmatch '^S001 start \d+ same=1 tail=\.worktrees/S001 prompt=1$').Count -eq 1) -and (@($a -cmatch '^S002 start \d+ same=1 tail=\.worktrees/S002 prompt=1$').Count -eq 1)
    } { FakeArgs }
    $rows = Rows par
    Check 'parallel: the two attempts overlapped and carry worker, parallel, worktree and merge in metrics' {
        $p = @($rows | Where-Object { $_.step -in 'S001', 'S002' }); $s3 = @($rows | Where-Object { $_.step -eq 'S003' })
        (@($rows | Where-Object { $_.outcome -eq 'done' }).Count -eq 3) -and ($p.Count -eq 2) -and ($p[0].started -lt $p[1].ended) -and ($p[1].started -lt $p[0].ended) -and
        ((@($p | ForEach-Object { $_.worker } | Sort-Object) -join ',') -eq 'w1,w2') -and
        (@($p | Where-Object { $_.parallel -eq 2 -and $_.worktree -eq $true -and $_.merge -eq 'ff' }).Count -eq 2) -and -not @($s3 | Where-Object { Has $_ 'worker' }).Count
    } { Get-Content (Join-Path (ParArch par) 'metrics.jsonl') }
    Check 'parallel: the runner records each handoff in its own commit; the code landed; worktrees and branches gone' {
        (@(git log --format=%s | Where-Object { $_ -cmatch '^chore\(loopster\): record S00[12] \[S00[12]\]$' }).Count -eq 2) -and (Test-Path out-S001.txt) -and (Test-Path out-S002.txt) -and
        ((Get-Content -Raw (Join-Path (ParArch par) 'PROGRESS.md')).Contains("### S001 $em DONE $em ")) -and ((Get-Content (Join-Path (ParArch par) 'TASKS.md')) -match '^- \[x\] \*\*S002\*\*') -and
        -not (git branch --list 'loopster/*') -and -not @(Get-ChildItem loopster/.worktrees -Force -ErrorAction SilentlyContinue).Count -and (IsClean) -and -not @(Get-ChildItem loopster/.state/workers -Force -ErrorAction SilentlyContinue).Count
    } { git status --short; git branch --list; LogTail }
    Check 'parallel: attempt lines carry the worker suffix; the barrier''s lines do not' {
        ($l -match "step done: S001 \[par\] $em .* $md worker=w1\r?\n") -and ($l -match "step done: S002 \[par\] $em .* $md worker=w2\r?\n") -and ($l -match 'step done: S003 ') -and ($l -notmatch 'step done: S003 [^\n]*worker=')
    } { LogTail }

    # per-worker safety cap: S002's first attempt sleeps past a 6 s cap and is killed; S001 finishes meanwhile; S002 runs again
    ParRepo (Join-Path $T 'pcap/app') pcap
    $env:LOOPSTER_PARALLEL = '2'; $env:ITERATION_TIMEOUT = '6s'; $env:FAKE_SLOW = 'S002'; $env:FAKE_SLOW_DONE = Join-Path $T 'pcap.slow'
    $r = Invoke-KitScript loopster/runner.ps1
    $env:LOOPSTER_PARALLEL = $null; $env:ITERATION_TIMEOUT = $null; $env:FAKE_SLOW = $null
    $l = Log; $a = FakeArgs
    Check "parallel: the safety cap kills one worker only; its step runs again and finishes (rc=$($r.Code))" {
        ($r.Code -eq 0) -and ($l -match "hit the 6s limit \(safety cap; session killed\) after .* $md worker=w2\r?\n") -and ($l -match "step done: S001 .* $md worker=w1\r?\n") -and
        (@($a -cmatch '^S002 start').Count -eq 2) -and ((Get-Content (Join-Path (ParArch pcap) 'TASKS.md')) -match '^- \[x\] \*\*S003\*\*')
    } { $r.Out; FakeArgs; LogTail }
    Check 'parallel: the killed attempt is recorded for its worker' {
        $s2 = @(Rows pcap | Where-Object { $_.step -eq 'S002' })
        @($s2 | Where-Object { $_.outcome -eq 'killed' -and $_.worker -eq 'w2' }).Count -and ($s2[-1].outcome -eq 'done')
    } { Get-Content (Join-Path (ParArch pcap) 'metrics.jsonl') }

    # LOOPSTER_PARALLEL=1: par tags ignored, 3.x order, no new line, field or file
    ParRepo (Join-Path $T 'pser/app') pser
    $env:LOOPSTER_PARALLEL = '1'; $r = Invoke-KitScript loopster/runner.ps1; $env:LOOPSTER_PARALLEL = $null
    $l = Log
    Check "parallel: LOOPSTER_PARALLEL=1 runs par steps in 3.x order with no dispatch, worker suffix, field or worktree (rc=$($r.Code))" {
        ($r.Code -eq 0) -and ((FakeArgs) -join ' ') -ceq 'serial S001 serial S002 serial S003' -and ($l -notmatch 'dispatch:|worker=|record S00|parallel steps run|no more steps|room again') -and
        -not (Get-Content -Raw (Join-Path (ParArch pser) 'metrics.jsonl')).Contains('"worker"') -and -not (Test-Path loopster/.worktrees) -and -not (Test-Path loopster/.state/workers)
    } { $r.Out; FakeArgs; LogTail }

    # merge-back (FEATURES 5.5): a forced conflict (both steps write shared.txt; S002 lands second) aborts S002's rebase,
    # logs `merge conflict:`, keeps loopster/conflict/S002, adds the runner's note in its own commit and re-runs S002 alone
    ParRepo (Join-Path $T 'pconf/app') pconf
    $env:LOOPSTER_PARALLEL = '2'; $env:FAKE_SHARED = '1'; $env:FAKE_LATE = 'S002'
    $r = Invoke-KitScript loopster/runner.ps1
    $env:LOOPSTER_PARALLEL = $null; $env:FAKE_SHARED = $null; $env:FAKE_LATE = $null
    $l = Log; $a = FakeArgs; $ft = @(Get-Content (Join-Path (ParArch pconf) 'TASKS.md'))
    Check "parallel: a forced conflict aborts the merge, logs it and re-runs the step alone on the main tree (rc=$($r.Code))" {
        ($r.Code -eq 0) -and ($l -match "merge: S001 fast-forwarded \(.*\) $md worker=w1\r?\n") -and $l.Contains("merge conflict: S002 $em shared.txt; re-queued to run alone $md worker=w2") -and
        ($a -ccontains 'serial S002') -and ($ft -match '^- \[x\] \*\*S002\*\*') -and ($ft -match '^- \[x\] \*\*S003\*\*')
    } { $r.Out; FakeArgs; LogTail }
    Check 'parallel: the conflict note sits under the step in its own runner commit; work kept on loopster/conflict/<id>' {
        $i = [array]::FindIndex([string[]]$ft, [Predicate[string]] { param($x) $x -match '^- \[x\] \*\*S002\*\*' })
        ($i -ge 0) -and ($ft[$i + 1] -ceq '  - Note from runner: merge conflict with shared.txt; re-run alone on the main tree (earlier work on branch loopster/conflict/S002)') -and
        (@(git log --format=%s) -ccontains 'chore(loopster): merge conflict S002 [S002]') -and ((git show loopster/conflict/S002:shared.txt) -ceq 'S002') -and
        ((@(git branch --list 'loopster/*') -replace '[ *]', '') -join ',') -ceq 'loopster/conflict/S002' -and -not @(Get-ChildItem loopster/.worktrees -Force -ErrorAction SilentlyContinue).Count -and (IsClean)
    } { $ft; git branch --list; git status --short }
    Check 'parallel: the conflict is recorded as merge_conflict for its worker, not as a failed attempt' {
        $rs = Rows pconf; $s2 = @($rs | Where-Object { $_.step -eq 'S002' })
        ($s2.Count -eq 2) -and ($s2[0].outcome -eq 'merge_conflict') -and ($s2[0].worker -eq 'w2') -and ($s2[0].merge -eq 'conflict') -and ($s2[1].outcome -eq 'done') -and -not (Has $s2[1] 'worker') -and
        -not @($rs | Where-Object { $_.outcome -in 'handoff', 'no_progress' }).Count
    } { Get-Content (Join-Path (ParArch pconf) 'metrics.jsonl') }

    # a worker whose branch edits loopster/TASKS.md is refused as a conflict: the main tree never gets the edit
    ParRepo (Join-Path $T 'ptask/app') ptask
    $env:LOOPSTER_PARALLEL = '2'; $env:FAKE_TASKS_EDIT = 'S001'
    $r = Invoke-KitScript loopster/runner.ps1
    $env:LOOPSTER_PARALLEL = $null; $env:FAKE_TASKS_EDIT = $null
    $l = Log
    Check "parallel: a branch that edits loopster/TASKS.md is treated as a conflict and the step re-run alone (rc=$($r.Code))" {
        ($r.Code -eq 0) -and $l.Contains("merge conflict: S001 $em loopster/TASKS.md; re-queued to run alone $md worker=w1") -and $l.Contains('merge: S002 fast-forwarded') -and
        ((FakeArgs) -ccontains 'serial S001') -and -not (Get-Content -Raw (Join-Path (ParArch ptask) 'TASKS.md')).Contains('S099') -and ((Get-Content (Join-Path (ParArch ptask) 'TASKS.md')) -match '^- \[x\] \*\*S003\*\*')
    } { $r.Out; FakeArgs; LogTail }

    # crash recovery and verification (5.3, 5.5 step 3): a worktree left with a DONE handoff merges back when the runner
    # starts, without a new attempt; with LOOPSTER_VERIFY=commands each DONE branch is verified in its rebased worktree;
    # S002's check fails once: reopened in a runner commit, not merged, work kept on loopster/stale/S002-<epoch>.
    $vf = (Join-Path $T 'prec.v') -replace '\\', '/'
    ParRepo (Join-Path $T 'prec/app') prec "``$Python -c `"import os,sys; p='$vf'; e=os.path.exists(p); open(p,'a').close(); sys.exit(0 if e else 1)`"``"
    $w = (& $Python -B loopster/engine/worktrees.py create --repo . --step S001 | Out-String).Trim()
    Set-Content -LiteralPath (Join-Path $w 'out-S001.txt') -Value 'S001'; git -C $w add out-S001.txt; git -C $w commit -qm 'feat: S001 [S001]'
    New-Item -ItemType Directory -Path (Join-Path $w 'loopster/.state/handoff') -Force | Out-Null
    [System.IO.File]::WriteAllText((Join-Path $w 'loopster/.state/handoff/S001.md'), "status: DONE`nmarker: STEP_DONE S001`n--- progress`n### S001 $em DONE $em 2026-12-05 10:12 UTC`n- Did: out-S001.txt`n- Verified: true`n- Commit: see git log`n- Handoff: none`n")
    $env:LOOPSTER_PARALLEL = '2'; $env:LOOPSTER_VERIFY = 'commands'
    $r = Invoke-KitScript loopster/runner.ps1
    $env:LOOPSTER_PARALLEL = $null; $env:LOOPSTER_VERIFY = $null
    $l = Log; $a = FakeArgs
    Check "parallel: a DONE worktree left by a crash merges back at start, recorded, without a new attempt (rc=$($r.Code))" {
        ($r.Code -eq 0) -and $l.Contains('recover: S001 merged after a restart; recorded') -and -not @($a -cmatch '^S001 start').Count -and (Test-Path out-S001.txt) -and
        (@(git log --format=%s) -ccontains 'chore(loopster): record S001 [S001]') -and (Get-Content -Raw (Join-Path (ParArch prec) 'PROGRESS.md')).Contains("### S001 $em DONE $em ")
    } { $r.Out; FakeArgs; LogTail }
    Check 'parallel: a failed check in the rebased worktree reopens the step unmerged; the retry passes and merges' {
        ($l -match "verify failed: S002 $em .*; reopened, not merged \(work kept on branch loopster/stale/S002-[0-9]+\) $md worker=w1\r?\n") -and ($l -match "verify passed: S002 $em 1 checks, .* $md worker=w1\r?\n") -and
        (@($a -cmatch '^S002 start').Count -eq 2) -and (@(git log --format=%s) -ccontains 'chore(loopster): verifier reopened S002 [S002]') -and [bool](git branch --list 'loopster/stale/S002-*') -and
        (Get-Content -Raw (Join-Path (ParArch prec) 'PROGRESS.md')).Contains("### S002 $em FAILED $em ") -and ((Get-Content (Join-Path (ParArch prec) 'TASKS.md')) -match '^- \[x\] \*\*S003\*\*') -and (IsClean)
    } { FakeArgs; git status --short; LogTail }
    Check 'parallel: the verify_failed attempt is counted for its worker with the verify fields' {
        $s2 = @(Rows prec | Where-Object { $_.step -eq 'S002' })
        ((@($s2 | ForEach-Object { "$($_.outcome)/$($_.worker)/$($_.verify)" }) -join ' ') -ceq 'verify_failed/w1/fail done/w1/pass')
    } { Get-Content (Join-Path (ParArch prec) 'metrics.jsonl') }

    # dispatch hold (S012a): a worker's usage limit holds new dispatch for LIMIT_FALLBACK_WAIT (20 s here); with no
    # worker running, par_run waits inside its own loop (1 s ticks, no engine calls) instead of returning to the main
    # loop, which re-ran crash recovery, controls, the gate and the scheduler every round. A sitecustomize hook on
    # PYTHONPATH (every interpreter LOOPSTER_PYTHON names loads it, on every OS) logs the `worktrees.py recover` and
    # `create` calls: between S002's two dispatches at most 2 recover calls (dozens before). The step runs again
    # after the hold, and the stop flag ends a long hold at once.
    $hook = Join-Path $T 'pyhook'; New-Item -ItemType Directory -Path $hook -Force | Out-Null
    @'
import os, sys
a = sys.argv
if a and os.path.basename(a[0]) == "worktrees.py" and len(a) > 1 and a[1] in ("recover", "create") and os.environ.get("PY_CALLS"):
    with open(os.environ["PY_CALLS"], "a") as f:
        f.write(("recover" if a[1] == "recover" else "create " + " ".join(a[2:])) + "\n")
'@ | Set-Content -LiteralPath (Join-Path $hook 'sitecustomize.py') -Encoding utf8NoBOM
    $calls = Join-Path $T 'phold.calls'
    ParRepo (Join-Path $T 'phold/app') phold
    $env:LOOPSTER_PARALLEL = '2'; $env:LIMIT_FALLBACK_WAIT = '20s'; $env:FAKE_LIMIT = 'S002'; $env:FAKE_LIMIT_DONE = Join-Path $T 'phold.lim'
    $env:PYTHONPATH = $hook; $env:PY_CALLS = $calls
    $t0 = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds(); $r = Invoke-KitScript loopster/runner.ps1; $thd = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - $t0
    $env:PYTHONPATH = $null; $env:PY_CALLS = $null; $env:LIMIT_FALLBACK_WAIT = $null
    $l = Log; $a = FakeArgs; $cl = @(Get-Content -LiteralPath $calls -ErrorAction SilentlyContinue)
    $n = 0; $hrc = 0; foreach ($c in $cl) { if ($c -cmatch '^create .*--step S002') { $n++ } elseif ($n -eq 1 -and $c -ceq 'recover') { $hrc++ } }
    Check "parallel: a usage-limit hold with no worker running waits inside par_run: $hrc recover calls during the hold (at most 2)" {
        (@($cl -cmatch '^create .*--step S002').Count -eq 2) -and ($hrc -le 2)
    } { $cl; LogTail }
    Check "parallel: after the hold the limited step runs again and the program finishes (rc=$($r.Code), ${thd}s)" {
        ($r.Code -eq 0) -and ($thd -ge 19) -and ($l -match "account usage limit reached; waiting 1 min \(until .*\), then retrying step S002 \(no new dispatch meanwhile\)\. $md worker=w2\r?\n") -and
        (@($a -cmatch '^S002 start').Count -eq 2) -and ((Get-Content (Join-Path (ParArch phold) 'TASKS.md')) -match '^- \[x\] \*\*S003\*\*')
    } { $r.Out; FakeArgs; LogTail }
    ParRepo (Join-Path $T 'phst/app') phst
    $env:LIMIT_FALLBACK_WAIT = '10m'; $env:FAKE_LIMIT_DONE = Join-Path $T 'phst.lim'
    $p = Start-Process -FilePath $Pwsh -ArgumentList '-NoProfile -NonInteractive -File loopster/runner.ps1' -RedirectStandardOutput (Join-Path $T 'phst.out') -NoNewWindow -PassThru
    $env:LOOPSTER_PARALLEL = $null; $env:LIMIT_FALLBACK_WAIT = $null; $env:FAKE_LIMIT = $null; $env:FAKE_LIMIT_DONE = $null
    for ($i = 0; $i -lt 90 -and -not ((Get-Content -Raw loopster/loopster.log -ErrorAction SilentlyContinue) -match 'account usage limit reached'); $i++) { Start-Sleep -Seconds 1 }
    Start-Sleep -Seconds 3
    $t0 = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds(); [System.IO.File]::WriteAllBytes((Join-Path (git rev-parse --absolute-git-dir) 'loop-stop'), [byte[]]@())
    $done = $p.WaitForExit(60000); $ths = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - $t0
    if (-not $done) { $p.Kill() }
    Check "parallel: the stop flag ends a dispatch hold at once (rc=$($p.ExitCode), ${ths}s)" {
        $done -and ($p.ExitCode -eq 7) -and ($ths -le 5) -and (@(FakeArgs | Where-Object { $_ -cmatch '^S002 start' }).Count -eq 1)
    } { Get-Content -LiteralPath (Join-Path $T 'phst.out') -ErrorAction SilentlyContinue; FakeArgs; LogTail }

    # integration (S007, FEATURES 5.9): a diamond program (S001 -> S002 || S003 -> S004, written with `after:` as the
    # loop-program skill writes it) runs with LOOPSTER_PARALLEL=2 faster than the same program serially (on both paths the
    # stub's base and join steps take 1 s, the two middle steps 40 s each: the gain must outweigh the worktree, merge and
    # record overhead of parallel mode, about 25 s here with its -ParWorker host processes), and with a forced conflict
    # between the two middle steps it still finishes: the later one is re-run alone on the main tree, then the join.
    function DiaRepo { # <dir> <program>: an installed repository holding the diamond program
        param([string]$Dir, [string]$Name)
        NewRepo $Dir; [void](Invoke-KitScript (Join-Path $Here 'install.ps1') $Dir); Set-Location $Dir
        $rules = [System.IO.File]::ReadAllText((Join-Path $Dir 'loopster/RULES.md')) -replace '(?m)^.*PROJECT-SPECIFICS-PENDING.*\r?\n', ''
        [System.IO.File]::WriteAllText((Join-Path $Dir 'loopster/RULES.md'), $rules); git commit -qm rules -- loopster/RULES.md
        $txt = "# Loop tasks - $Name`n`n## Context loading`n- none`n`n## T1`n`n- [ ] **S001** {rung:sonnet-high est:1m} Base. Files: base.txt. Verify: true`n- [ ] **S002** {rung:sonnet-high est:1m after:S001} Left. Files: left.txt. Verify: true`n- [ ] **S003** {rung:sonnet-high est:1m after:S001} Right. Files: right.txt. Verify: true`n- [ ] **S004** {rung:sonnet-high est:1m after:S002,S003} Join and record. Files: join.txt. Verify: true`n"
        [System.IO.File]::WriteAllText((Join-Path $T "$Name.md"), $txt)
        [void](Invoke-KitScript loopster/new_program.ps1 $Name (Join-Path $T "$Name.md") -NoStart)
        Set-Content -LiteralPath $env:FAKE_ARGS -Value $null
    }
    function LineOf { param([string[]]$Lines, [string]$Text) for ($i = 0; $i -lt $Lines.Count; $i++) { if ($Lines[$i].Contains($Text)) { return $i } }; -1 }
    $env:FAKE_STEP_SECS = '1'; $env:FAKE_SECS_S002 = '40'; $env:FAKE_SECS_S003 = '40'
    DiaRepo (Join-Path $T 'dser/app') dser; $env:LOOPSTER_PARALLEL = '1'
    $sw = [System.Diagnostics.Stopwatch]::StartNew(); $r = Invoke-KitScript loopster/runner.ps1; $ts = [int]$sw.Elapsed.TotalSeconds
    $a = FakeArgs
    Check "integration: the diamond runs serially in file order at LOOPSTER_PARALLEL=1 (rc=$($r.Code), ${ts}s)" {
        ($r.Code -eq 0) -and (($a -join ' ') -ceq 'serial S001 serial S002 serial S003 serial S004')
    } { $r.Out; FakeArgs; LogTail }
    DiaRepo (Join-Path $T 'dpar/app') dpar
    $env:LOOPSTER_PARALLEL = '2'
    $sw = [System.Diagnostics.Stopwatch]::StartNew(); $r = Invoke-KitScript loopster/runner.ps1; $tp = [int]$sw.Elapsed.TotalSeconds
    $env:LOOPSTER_PARALLEL = $null; $env:FAKE_STEP_SECS = $null; $env:FAKE_SECS_S002 = $null; $env:FAKE_SECS_S003 = $null
    $ll = @(Get-Content loopster/loopster.log); $a = FakeArgs; $dt = @(Get-Content (Join-Path (ParArch dpar) 'TASKS.md'))
    Check "integration: with LOOPSTER_PARALLEL=2 the base runs alone, the two middle steps on two workers, the join after both merged (rc=$($r.Code))" {
        $j = LineOf $ll 'dispatch: S004 '; $m2 = LineOf $ll 'merge: S002 fast-forwarded'; $m3 = LineOf $ll 'merge: S003 fast-forwarded'
        ($r.Code -eq 0) -and ($a -ccontains 'serial S001') -and ((LineOf $ll "dispatch: S002 $([char]0x2192) w1 (sonnet-high)") -ge 0) -and ((LineOf $ll "dispatch: S003 $([char]0x2192) w2 (sonnet-high)") -ge 0) -and
        ((LineOf $ll 'dispatch: S001') -lt 0) -and ($m2 -ge 0) -and ($m3 -ge 0) -and ($j -gt $m2) -and ($j -gt $m3) -and (@($dt -match '^- \[x\]').Count -eq 4) -and
        (Test-Path out-S002.txt) -and (Test-Path out-S003.txt) -and (Test-Path out-S004.txt) -and (IsClean) -and -not @(git branch --list 'loopster/*').Count
    } { $r.Out; FakeArgs; LogTail }
    Check "integration: the middle steps overlapped and the diamond finished faster than serial (${tp}s < ${ts}s)" {
        $p = @(Rows dpar | Where-Object { $_.step -in 'S002', 'S003' })
        ($tp -lt $ts) -and ($p.Count -eq 2) -and ($p[0].started -lt $p[1].ended) -and ($p[1].started -lt $p[0].ended)
    } { Get-Content (Join-Path (ParArch dpar) 'metrics.jsonl') }
    DiaRepo (Join-Path $T 'dconf/app') dconf
    $env:LOOPSTER_PARALLEL = '2'; $env:FAKE_SHARED = '1'; $env:FAKE_LATE = 'S003'
    $r = Invoke-KitScript loopster/runner.ps1
    $env:LOOPSTER_PARALLEL = $null; $env:FAKE_SHARED = $null; $env:FAKE_LATE = $null
    $l = Log; $a = FakeArgs; $ct = @(Get-Content (Join-Path (ParArch dconf) 'TASKS.md'))
    Check "integration: a forced conflict in the diamond is recovered: the later middle step re-runs alone, then the join (rc=$($r.Code))" {
        $seq = @($a | Where-Object { $_ -cmatch '^(serial|S004 start)' } | ForEach-Object { ($_ -split ' ')[0..1] -join ' ' }) -join ' '
        $i = [array]::FindIndex([string[]]$ct, [Predicate[string]] { param($x) $x -match '^- \[x\] \*\*S003\*\*' })
        ($r.Code -eq 0) -and ($l -match "merge: S002 fast-forwarded \(.*\) $md worker=w1\r?\n") -and $l.Contains("merge conflict: S003 $em shared.txt; re-queued to run alone $md worker=w2") -and
        ($seq -ceq 'serial S001 serial S003 S004 start') -and (@($ct -match '^- \[x\]').Count -eq 4) -and ($i -ge 0) -and $ct[$i + 1].Contains('Note from runner: merge conflict with shared.txt') -and (IsClean)
    } { $r.Out; FakeArgs; LogTail }
    Check 'integration: the conflict is a merge_conflict outcome, not a failed attempt; every step ends done' {
        $rs = Rows dconf
        ((@($rs | Where-Object { $_.step -eq 'S003' } | ForEach-Object { $_.outcome }) -join ' ') -ceq 'merge_conflict done') -and
        -not @('S001', 'S002', 'S003', 'S004' | Where-Object { $s = $_; @($rs | Where-Object { $_.step -eq $s })[-1].outcome -ne 'done' }).Count -and
        -not @($rs | Where-Object { $_.outcome -in 'handoff', 'no_progress' }).Count
    } { Get-Content (Join-Path (ParArch dconf) 'metrics.jsonl') }
    $env:LOOPSTER_CLAUDE_BIN = $fixed.LOOPSTER_CLAUDE_BIN; $env:FAKE_ARGS = $null
  }
  'agents' {
    # 5d. kit 4.1 other agents in runner.ps1 (S011, FEATURES 6.4-6.7; the twins of selftest.sh section agents): a stub
    # custom agent in <kit home>/agents.conf. With LOOPSTER_LIMIT_FALLBACK set, a Claude usage limit sends the next eligible
    # step to the fallback agent (verification forced to commands, `limit fallback:` logged, ` . agent=stub` on `step
    # done:`); a pinned step waits for Claude; a failed fallback attempt writes fallback-skip and the step runs on its
    # planned Claude rung after the wait (no escalation). A mixed ladder escalates from the stub agent's rung to a Claude
    # rung. Empty LOOPSTER_LIMIT_FALLBACK: 3.x.
    @'
import os, re, subprocess, sys
DN = subprocess.DEVNULL
if sys.argv[1:2] == ["--version"]:
    print("stub-agent 1.0"); sys.exit(0)
p = os.path.join("loopster", "TASKS.md")
s = open(p, encoding="utf-8", newline="").read()
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]+)\*\*", s); sid = m.group(1) if m else "-"
try:
    told = "STEP_DONE" in open(sys.argv[1], encoding="utf-8").read()
except OSError:
    told = False
with open(os.environ["FAKE_ARGS"], "a") as f:
    f.write("stub %s %s %s\n" % (sid, sys.argv[2], "prompt" if told else "noprompt"))
if sid == os.environ.get("FAKE_AGENT_FAIL"):
    print("STEP_INCOMPLETE %s" % sid); sys.exit(0)
open(p, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \]", "- [x]", s, count=1))
subprocess.run(["git", "add", p], stdout=DN, check=True)
subprocess.run(["git", "commit", "-qm", "step %s [%s]" % (sid, sid)], stdout=DN, check=True)
print("STEP_DONE %s" % sid)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/stub_agent.py') -Encoding utf8NoBOM
    @'
import os, re, subprocess, sys
DN = subprocess.DEVNULL
if sys.stdin is not None and not sys.stdin.isatty():
    sys.stdin.read()
nf = os.environ["FAKE_N"]
n = (int(open(nf).read()) if os.path.exists(nf) else 0) + 1
open(nf, "w").write(str(n))
p = os.path.join("loopster", "TASKS.md")
s = open(p, encoding="utf-8", newline="").read()
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]+)\*\*", s); sid = m.group(1) if m else "-"
a = sys.argv[1:]
mo = a[a.index("--model") + 1] if "--model" in a else "-"
ef = a[a.index("--effort") + 1] if "--effort" in a else "-"
with open(os.environ["FAKE_ARGS"], "a") as f:
    f.write("claude %s %s-%s\n" % (sid, mo, ef))
if str(n) in os.environ.get("FAKE_LIMIT_AT", "").split():
    print("You've hit your usage limit"); sys.stdout.flush(); sys.exit(1)
open(p, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \]", "- [x]", s, count=1))
subprocess.run(["git", "add", p], stdout=DN, check=True)
subprocess.run(["git", "commit", "-qm", "step %s [%s]" % (sid, sid)], stdout=DN, check=True)
print("STEP_DONE %s" % sid)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/ag_claude.py') -Encoding utf8NoBOM
    $kh = $env:LOOPSTER_HOME; New-Item -ItemType Directory -Path $kh -Force | Out-Null
    $py = $Python -replace '\\', '/'; $st = (Join-Path $T 'bin/stub_agent.py') -replace '\\', '/'
    [System.IO.File]::WriteAllText((Join-Path $kh 'agents.conf'), "[stub]`ntype    = custom`ncommand = '$py' '$st' {prompt_file} {model}`nversion = '$py' '$st' --version`n")
    $env:LOOPSTER_CLAUDE_BIN = Join-Path $T 'bin/ag_claude.py'; $env:FAKE_ARGS = Join-Path $T 'ag-args.log'; $env:FAKE_N = Join-Path $T 'ag.n'
    $md = [char]0xB7
    BaseRepo -Ready
    function AgArch { param([string]$Name) $d = @(Get-ChildItem loopster/archive -Directory -Filter "*-$Name" -ErrorAction SilentlyContinue); if ($d.Count) { $d[-1].FullName } else { Join-Path $PWD 'loopster' } }
    function AgRows { param([string]$Name) @(Get-Content (Join-Path (AgArch $Name) 'metrics.jsonl') -ErrorAction SilentlyContinue | Where-Object { $_ } | ForEach-Object { $_ | ConvertFrom-Json } | Where-Object { -not ($_.PSObject.Properties.Name -contains 'kind') }) }
    function AgHas { param($Row, [string]$K) $Row.PSObject.Properties.Name -contains $K }
    function AgArgs { @(Get-Content -LiteralPath $env:FAKE_ARGS -ErrorAction SilentlyContinue | Where-Object { $_ }) }
    function AgRun { # <program> <steps text> <env hashtable>: installs the program, runs the runner, returns @{Code; Log}
        param([string]$Name, [string]$Steps, [hashtable]$E = @{})
        [System.IO.File]::WriteAllText((Join-Path $T "$Name.md"), "# Loop tasks - $Name`n`n## Context loading`n- none`n`n## T1`n`n$Steps")
        [void](Invoke-KitScript loopster/new_program.ps1 $Name (Join-Path $T "$Name.md") -NoStart)
        Set-Content -LiteralPath $env:FAKE_ARGS -Value $null; Remove-Item -LiteralPath $env:FAKE_N -Force -ErrorAction SilentlyContinue
        $n0 = LogLines
        $E['STALL_LIMIT'] = '9'; foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $E[$k]) }
        $r = Invoke-KitScript loopster/runner.ps1
        foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $null) }
        return [pscustomobject]@{ Code = $r.Code; Out = $r.Out; Log = ((@(Get-Content loopster/loopster.log | Select-Object -Skip $n0)) -join "`n") }
    }
    $steps = "- [ ] **S001** {rung:sonnet-medium est:1m tok:1k} Cheap. Verify: ``true`` exits 0.`n- [ ] **S002** {rung:sonnet-medium pin est:1m tok:1k} Pinned. Verify: ``true`` exits 0.`n- [ ] **S003** {rung:sonnet-medium est:1m tok:1k} Fails on the fallback. Verify: ``true`` exits 0.`n"
    $r = AgRun agfb $steps @{ LOOPSTER_LIMIT_FALLBACK = 'stub:m1'; FAKE_LIMIT_AT = '1 3'; FAKE_AGENT_FAIL = 'S003'; LIMIT_FALLBACK_WAIT = '12s' }
    $l = $r.Log; $a = AgArgs
    Check "limit fallback: the program finishes (rc=$($r.Code))" { $r.Code -eq 0 } { $r.Out; $l }
    Check "limit fallback: Claude's limit sends S001 to the stub agent with the prompt file; S002 (pinned) and S003's retry wait for Claude on the planned rung" {
        ((@($a | ForEach-Object { ($_ -split ' ')[0..1] -join ' ' }) -join ' ') -ceq 'claude S001 stub S001 claude S002 claude S003 stub S003 claude S003') -and
        ($a -ccontains 'stub S001 m1 prompt') -and (@($a -cmatch '^claude S00\d sonnet-medium$').Count -eq 4)
    } { $a; $l }
    Check 'limit fallback: log lines (limit fallback:, step done ... agent=stub, the 3.x wait line for the pinned step, one try for S003)' {
        $l.Contains('limit fallback: S001 on stub:m1 while Claude waits (until ') -and ($l -cmatch "(?m)^.*step done: S001 .* $md agent=stub$") -and -not $l.Contains('limit fallback: S002 on') -and
        ($l -cmatch 'account usage limit reached; waiting 1 min \(until .*\), then retrying step S002 \(wait 1\)\.') -and
        $l.Contains("limit fallback: S003 not finished on stub:m1; it waits for Claude (one try) $md agent=stub") -and
        ([regex]::Matches($l, 'limit fallback: S003 on').Count -eq 1) -and -not $l.Contains('escalates')
    } { $l }
    Check 'limit fallback: metrics carry agent and fallback; the forced verification passed; the failed fallback is not counted' {
        $rs = AgRows agfb
        $sig = @($rs | ForEach-Object { "$($_.step)/$($_.outcome)/$(if (AgHas $_ 'agent') { $_.agent } else { '-' })/$(if (AgHas $_ 'fallback') { $_.fallback } else { '-' })" }) -join ' '
        ($sig -ceq 'S001/limit/claude/- S001/done/stub/True S002/done/claude/- S003/limit/claude/- S003/fallback_failed/stub/True S003/done/claude/-') -and
        ($rs[1].verify -eq 'pass') -and ($rs[-1].attempt -eq 1) -and ($rs[1].model -eq 'm1') -and ($rs[1].cost_source -eq 'none')
    } { Get-Content (Join-Path (AgArch agfb) 'metrics.jsonl') }
    Check 'limit fallback: fallback-skip cleared once the step is done; tree clean' { -not (Test-Path loopster/.state/fallback-skip/S003) -and (IsClean) } { git status --short }
    # default LOOPSTER_LIMIT_FALLBACK="": a Claude limit is waited out as in 3.x, the stub agent never runs
    $r = AgRun agoff "- [ ] **S001** {rung:sonnet-medium est:1m tok:1k} Cheap. Verify: ``true`` exits 0.`n" @{ FAKE_LIMIT_AT = '1'; LIMIT_FALLBACK_WAIT = '1s' }
    $l = $r.Log; $a = AgArgs
    Check "limit fallback off (default): Claude's limit is waited out, no fallback line, no agent (rc=$($r.Code))" {
        ($r.Code -eq 0) -and (($a -join ' ') -ceq 'claude S001 sonnet-medium claude S001 sonnet-medium') -and $l.Contains('account usage limit reached; waiting 1 min') -and
        ($l -notmatch 'limit fallback|agent=') -and -not (Test-Path loopster/.state/fallback-skip) -and -not (Test-Path loopster/.state/agents)
    } { $r.Out; $a; $l }
    # mixed ladder: a step tagged with the stub agent's rung escalates to the next (Claude) rung
    $keep = [System.IO.File]::ReadAllText((Join-Path $PWD 'loopster/models.conf'))
    [System.IO.File]::AppendAllText((Join-Path $PWD 'loopster/models.conf'), "LOOPSTER_LADDER=`"stub:m1 sonnet-medium opus-high opus-xhigh`"`nLOOPSTER_DEFAULT_RUNG=`"sonnet-medium`"`n")
    $r = AgRun agmix "- [ ] **S001** {rung:stub:m1 est:1m tok:1k} On the stub. Verify: ``true`` exits 0.`n" @{ FAKE_AGENT_FAIL = 'S001' }
    $l = $r.Log; $a = AgArgs
    Check "mixed ladder: the stub agent's rung runs first and escalates to sonnet-medium (rc=$($r.Code))" {
        ($r.Code -eq 0) -and (($a -join ' ') -ceq 'stub S001 m1 prompt claude S001 sonnet-medium') -and -not $l.Contains('rung policy: controls.py rung failed') -and
        $l.Contains('not finished on stub:m1; next attempt escalates to sonnet-medium') -and (Get-Content -Raw (Join-Path (AgArch agmix) 'metrics.jsonl')).Contains('"rung":"stub:m1"')
    } { $r.Out; $a; $l }
    [System.IO.File]::WriteAllText((Join-Path $PWD 'loopster/models.conf'), $keep)
    # 4.8 S006 (FEATURES 20.5): a fake qwen behind an agents.conf section of type qwen (OpenAI-compatible mode): the runner
    # starts it with --auth-type openai, OPENAI_BASE_URL / OPENAI_MODEL and the section's key_env copied into
    # OPENAI_API_KEY in the worker only; the Claude-style stream-json gives agent, provider and tokens; no key in a file.
    @'
import json, os, re, subprocess, sys
DN = subprocess.DEVNULL
if sys.argv[1:2] == ["--version"]:
    print("0.29.6"); sys.exit(0)
told = "STEP_DONE" in sys.stdin.read()
p = os.path.join("loopster", "TASKS.md")
s = open(p, encoding="utf-8", newline="").read()
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]+)\*\*", s); sid = m.group(1) if m else "-"
k = os.environ.get("OPENAI_API_KEY", "")
with open(os.environ["FAKE_ARGS"], "a") as f:
    f.write("qwen %s %s %s url=%s model=%s key=%s\n" % (sid, " ".join(sys.argv[1:]), "prompt" if told else "noprompt",
            os.environ.get("OPENAI_BASE_URL", ""), os.environ.get("OPENAI_MODEL", ""),
            "copied" if k and k == os.environ.get("QW_TEST_KEY") else "none"))
open(p, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \]", "- [x]", s, count=1))
subprocess.run(["git", "add", p], stdout=DN, check=True)
subprocess.run(["git", "commit", "-qm", "step %s [%s]" % (sid, sid)], stdout=DN, check=True)
for o in ({"type": "system", "subtype": "init", "session_id": "q-1", "model": "deepseek-chat"},
          {"type": "assistant", "session_id": "q-1", "message": {"model": "deepseek-chat", "content": [{"type": "text", "text": "STEP_DONE " + sid}]}},
          {"type": "result", "subtype": "success", "session_id": "q-1", "is_error": False, "num_turns": 2, "result": "STEP_DONE " + sid,
           "usage": {"input_tokens": 1200, "output_tokens": 300, "cache_read_input_tokens": 200, "total_tokens": 1500}}):
    print(json.dumps(o))
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/fake_qwen.py') -Encoding utf8NoBOM
    $fq = (Join-Path $T 'bin/fake_qwen.py') -replace '\\', '/'
    [System.IO.File]::AppendAllText((Join-Path $kh 'agents.conf'), "[dsq]`ntype     = qwen`nprovider = deepseek`ncommand  = '$py' '$fq'`nbase_url = https://api.deepseek.com`nkey_env  = QW_TEST_KEY`n")
    [System.IO.File]::AppendAllText((Join-Path $PWD 'loopster/models.conf'), "LOOPSTER_LADDER=`"dsq:deepseek-chat sonnet-medium opus-high opus-xhigh`"`nLOOPSTER_DEFAULT_RUNG=`"sonnet-medium`"`n")
    $r = AgRun agqw "- [ ] **S001** {rung:dsq:deepseek-chat est:1m tok:1k} On Qwen Code. Verify: ``true`` exits 0.`n" @{ QW_TEST_KEY = 'sk-SENTINEL-qwen-91b4' }  # gitleaks:allow (synthetic sentinel)
    [System.IO.File]::WriteAllText((Join-Path $PWD 'loopster/models.conf'), $keep)
    $l = $r.Log; $a = AgArgs
    Check "qwen agent: a type qwen section runs the fake qwen with --auth-type openai, base URL, model and the copied key; the step is done (rc=$($r.Code))" {
        ($r.Code -eq 0) -and (($a -join ' ') -ceq 'qwen S001 -o stream-json --approval-mode yolo --auth-type openai -m deepseek-chat -p Follow the Loopster worker instructions given on standard input. prompt url=https://api.deepseek.com model=deepseek-chat key=copied')
    } { $r.Out; $a; $l }
    Check 'qwen agent: the metrics line has agent dsq, provider deepseek, model deepseek-chat and the stream''s 1500 tokens; the key is in no file' {
        $x = @(AgRows agqw)[-1]
        ($x.agent -ceq 'dsq') -and ($x.provider -ceq 'deepseek') -and ($x.model -ceq 'deepseek-chat') -and ($x.outcome -ceq 'done') -and ($x.tokens_total -eq 1500) -and
        -not (@(Get-ChildItem -Recurse -File -Force -Path @('.', $kh) -ErrorAction SilentlyContinue | Select-String -SimpleMatch 'sk-SENTINEL-qwen-91b4' -List -ErrorAction SilentlyContinue).Count)
    } { Get-Content (Join-Path (AgArch agqw) 'metrics.jsonl'); $l }
    $env:LOOPSTER_CLAUDE_BIN = $fixed.LOOPSTER_CLAUDE_BIN; $env:FAKE_ARGS = $null; $env:FAKE_N = $null
  }
  'billing' {
    $env:LOOPSTER_PARALLEL = '1'   # file order on the main tree (4.13: the default is auto)
    # 4.11 S019 (the twin of selftest.sh section billing): a stub custom agent rung (mixed ladder). S001 on it prints
    # OpenRouter's documented 402 "Insufficient credits" text and exits 1: runner.ps1 sets S001 aside at once as an owner
    # action ("top up credits for stub"), one owner-queue line, no escalation, no failed attempt, no usage-limit wait.
    # S002 (skip ahead) fails on the stub with a text no pattern knows: a masked sample is kept in
    # loopster/.state/agent-errors/stub.txt, the step escalates to Claude, and Claude's attempt sets the stop flag.
    @'
import os, re, sys
if sys.argv[1:2] == ["--version"]:
    print("bl-stub 1.0"); sys.exit(0)
s = open(os.path.join("loopster", "TASKS.md"), encoding="utf-8").read()
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]+)\*\*", s)
sid = os.environ.get("LOOPSTER_STEP_ID") or (m.group(1) if m else "-")
with open(os.environ["FAKE_ARGS"], "a") as f:
    f.write("stub %s\n" % sid)
if sid == "S001":
    print('API Error: 402 {"error":{"code":402,"message":"Insufficient credits. Add more using https://openrouter.ai/settings/credits"}}')
else:
    print("frobnicator exploded: widget 7 (key sk-or-v1-SENTINELbl4e2a90c1d7)")  # gitleaks:allow (synthetic sentinel)
sys.stdout.flush(); sys.exit(1)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/bl_stub.py') -Encoding utf8NoBOM
    @'
import os, re, subprocess, sys
DN = subprocess.DEVNULL
if sys.stdin is not None and not sys.stdin.isatty():
    sys.stdin.read()
p = os.path.join("loopster", "TASKS.md")
s = open(p, encoding="utf-8", newline="").read()
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]+)\*\*", s)
sid = os.environ.get("LOOPSTER_STEP_ID") or (m.group(1) if m else "-")
with open(os.environ["FAKE_ARGS"], "a") as f:
    f.write("claude %s\n" % sid)
open(p, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \] \*\*%s\*\*" % sid, "- [x] **%s**" % sid, s, count=1))
subprocess.run(["git", "add", p], stdout=DN, check=True)
subprocess.run(["git", "commit", "-qm", "step %s [%s]" % (sid, sid), "--", p], stdout=DN, check=True)
gd = subprocess.run(["git", "rev-parse", "--absolute-git-dir"], stdout=subprocess.PIPE, text=True, check=True).stdout.strip()
open(os.path.join(gd, "loop-stop"), "w").close()
print("STEP_DONE %s" % sid)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/bl_claude.py') -Encoding utf8NoBOM
    $kh = $env:LOOPSTER_HOME; New-Item -ItemType Directory -Path $kh -Force | Out-Null
    $py = $Python -replace '\\', '/'; $st = (Join-Path $T 'bin/bl_stub.py') -replace '\\', '/'
    [System.IO.File]::WriteAllText((Join-Path $kh 'agents.conf'), "[stub]`ntype    = custom`ncommand = '$py' '$st' {prompt_file} {model}`nversion = '$py' '$st' --version`n")
    $env:FAKE_ARGS = Join-Path $T 'bl-args.log'; Set-Content -LiteralPath $env:FAKE_ARGS -Value $null
    $em = [char]0x2014; $md = [char]0xB7
    BaseRepo -Ready
    [System.IO.File]::AppendAllText((Join-Path $PWD 'loopster/models.conf'), "LOOPSTER_LADDER=`"stub:m1 sonnet-medium opus-high opus-xhigh`"`nLOOPSTER_DEFAULT_RUNG=`"sonnet-medium`"`n")
    git commit -qm ladder -- loopster/models.conf *> $null
    [System.IO.File]::WriteAllText((Join-Path $T 'blp.md'), "# Loop tasks - blp`n`n## Context loading`n- none`n`n## T1`n`n- [ ] **S001** {rung:stub:m1 par est:1m tok:1k} Out of credits. Verify: ``true`` exits 0.`n- [ ] **S002** {rung:stub:m1 par est:1m tok:1k} Odd failure. Verify: ``true`` exits 0.`n")
    [void](Invoke-KitScript loopster/new_program.ps1 blp (Join-Path $T 'blp.md') -NoStart)
    $n0 = LogLines
    $E = @{ LOOPSTER_BLOCK_AFTER = '1h'; LOOPSTER_CLAUDE_BIN = (Join-Path $T 'bin/bl_claude.py'); STALL_LIMIT = '9' }
    foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, [string]$E[$k]) }
    $r = Invoke-KitScript loopster/runner.ps1
    foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $null) }
    $l = (@(Get-Content loopster/loopster.log | Select-Object -Skip $n0)) -join "`n"
    $a = @(Get-Content -LiteralPath $env:FAKE_ARGS -ErrorAction SilentlyContinue | Where-Object { $_ })
    $tk = [System.IO.File]::ReadAllText((Join-Path $PWD 'loopster/TASKS.md'))
    Check "billing: the stub ran S001 once, then S002 on the stub and on Claude (skip ahead); the runner stopped on the flag (rc=$($r.Code))" {
        (($a -join ' ') -ceq 'stub S001 stub S002 claude S002') -and ($tk -cmatch '(?m)^- \[ \] \*\*S001\*\*') -and ($tk -cmatch '(?m)^- \[x\] \*\*S002\*\*')
    } { $r.Out; $a; $l }
    Check 'billing: S001 is set aside at once as an owner action (top up credits for stub), not escalated, not waited out as a limit' {
        $l.Contains('agent: stub is out of credits or its billing is off (openrouter); this is an owner action') -and
        $l.Contains("blocked: S001 $em owner action: top up credits for stub (openrouter account); set aside at once") -and
        -not ($l -cmatch 'S001.*escalates') -and -not ($l -cmatch 'usage limit|environment fault') -and
        $l.Contains('not finished on stub:m1; next attempt escalates to sonnet-medium')
    } { $l }
    Check 'billing: the BLOCKED entry and log line say the agent is out of credits, not that the worker reported it' {
        $pl = @(Get-Content -LiteralPath loopster/PROGRESS.md -ErrorAction SilentlyContinue)
        ($pl -ccontains '- Did: runner set the step aside at once: stub is out of credits or its billing is off (openrouter); only the owner can fix it: top up credits for stub (openrouter account)') -and
        -not (($pl -join "`n").Contains('worker reported an action')) -and
        $l.Contains("blocked: S001 $em owner action: top up credits for stub (openrouter account); set aside at once (out of credits)")
    } { Get-Content -LiteralPath loopster/PROGRESS.md -ErrorAction SilentlyContinue; $l }
    Check 'billing: exactly one owner-queue line for S001 (owner action: top up credits for stub)' {
        $q = @(Get-Content -LiteralPath loopster/OWNER_QUEUE.md -ErrorAction SilentlyContinue)
        (@($q | Where-Object { $_.Contains("blp S001 owner action $md owner: top up credits for stub (openrouter account), then retry now") }).Count -eq 1) -and
        (@($q | Where-Object { $_.Contains('S001') }).Count -eq 1)
    } { Get-Content -LiteralPath loopster/OWNER_QUEUE.md -ErrorAction SilentlyContinue }
    Check "billing: S001's attempt is an owner-action fault, never a failed attempt" {
        $d = @(Get-ChildItem loopster/archive -Directory -Filter '*-blp' -ErrorAction SilentlyContinue)
        $mf = if ($d.Count) { Join-Path $d[-1].FullName 'metrics.jsonl' } else { 'loopster/metrics.jsonl' }
        $rs = @(Get-Content -LiteralPath $mf | Where-Object { $_ } | ForEach-Object { $_ | ConvertFrom-Json } | Where-Object { ($_.PSObject.Properties.Name -contains 'step') -and $_.step -eq 'S001' })
        ($rs.Count -eq 1) -and ($rs[0].outcome -eq 'env_fault') -and ($rs[0].env_kind -eq 'owner_action')
    } { Get-Content -LiteralPath loopster/metrics.jsonl -ErrorAction SilentlyContinue }
    Check 'billing: the unrecognised failure of S002 is kept once, masked; the 402 of S001 is not a sample' {
        $f = 'loopster/.state/agent-errors/stub.txt'; $c = [System.IO.File]::ReadAllText((Join-Path $PWD $f))
        $c.Contains('frobnicator exploded') -and -not $c.Contains('sk-or-v1-SENTINELbl4e2a90c1d7') -and -not $c.Contains('Insufficient credits') -and
        $l.Contains('agent error kept: stub') -and (@(Get-ChildItem loopster/.state/agent-errors).Count -eq 1)
    } { $l }
    Remove-Item -LiteralPath (Join-Path (git rev-parse --absolute-git-dir) 'loop-stop') -Force -ErrorAction SilentlyContinue
  }
  'vendors' {
    $env:LOOPSTER_PARALLEL = '1'   # file order on the main tree (4.13: the default is auto)
    # 4.8 S022 (FEATURES 21.3-21.4; the twin of selftest.sh section vendors): a fake Claude and a fake local agent `stub`
    # (agents.conf, cost = local, caps = browser) behind a tier map with stub second in t2 and t4. Under
    # LOOPSTER_VENDOR_POLICY=switch-first: S001 (tier:t2 vendors:stub) starts on stub:m1 (vendor switch, not allowed: vendors);
    # S002 (caps:images) fits no candidate: blocked at once, owner-queue line, probe `tiers.py can-run`; S003 (Claude,
    # after:S001: skip ahead) adds images to stub, the probe passes and S002 runs on stub; S004 fails on Claude and its
    # retry switches to stub:m2; S005 meets Claude's usage limit and the chain sends it to stub:m2. Then the golden run:
    # no tiers.conf, default policy, rung tags: the same rungs, escalation and log lines as 4.7.
    @'
import os, re, subprocess, sys
DN = subprocess.DEVNULL
if sys.argv[1:2] == ["--version"]:
    print("vd-stub 1.0"); sys.exit(0)
p = os.path.join("loopster", "TASKS.md")
s = open(p, encoding="utf-8", newline="").read()
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]+)\*\*", s)
sid = os.environ.get("LOOPSTER_STEP_ID") or (m.group(1) if m else "-")
vd = os.environ["VD"]
with open(vd, "a") as f:
    f.write("stub %s %s\n" % (sid, sys.argv[2]))
if sid in os.environ.get("VD_SFAIL", "").split() and not os.path.exists(vd + ".s" + sid):
    open(vd + ".s" + sid, "w").close(); print("STEP_INCOMPLETE %s" % sid); sys.exit(0)
open(p, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \] \*\*%s\*\*" % sid, "- [x] **%s**" % sid, s, count=1))
subprocess.run(["git", "add", p], stdout=DN, check=True)
subprocess.run(["git", "commit", "-qm", "feat: %s [%s]" % (sid, sid)], stdout=DN, check=True)
print("STEP_DONE %s" % sid)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/vd_stub.py') -Encoding utf8NoBOM
    @'
import os, re, subprocess, sys
DN = subprocess.DEVNULL
prompt = sys.stdin.read() if sys.stdin is not None and not sys.stdin.isatty() else ""
p = os.path.join("loopster", "TASKS.md")
s = open(p, encoding="utf-8", newline="").read()
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]+)\*\*", s)
sk = re.search(r"this session does step (S[0-9a-z]+)", prompt)
sid = os.environ.get("LOOPSTER_STEP_ID") or (sk.group(1) if sk else (m.group(1) if m else "-"))
a = sys.argv[1:]
mo = a[a.index("--model") + 1] if "--model" in a else "-"
ef = a[a.index("--effort") + 1] if "--effort" in a else "-"
vd = os.environ["VD"]
with open(vd, "a") as f:
    f.write("claude %s %s %s\n" % (sid, mo, ef))
if sid in os.environ.get("VD_FAIL", "").split() and not os.path.exists(vd + "." + sid):
    open(vd + "." + sid, "w").close(); print("STEP_INCOMPLETE %s" % sid); sys.exit(0)
if sid in os.environ.get("VD_LIMIT", "").split() and not os.path.exists(vd + ".l" + sid):
    open(vd + ".l" + sid, "w").close(); print("You've hit your usage limit"); sys.stdout.flush(); sys.exit(1)
if sid == "S003":
    c = os.path.join(os.environ["LOOPSTER_HOME"], "agents.conf")
    t = open(c, encoding="utf-8").read().replace("caps    = browser\n", "caps    = browser images\n")
    open(c, "w", encoding="utf-8", newline="").write(t)
open(p, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \] \*\*%s\*\*" % sid, "- [x] **%s**" % sid, s, count=1))
subprocess.run(["git", "add", p], stdout=DN, check=True)
subprocess.run(["git", "commit", "-qm", "feat: %s [%s]" % (sid, sid)], stdout=DN, check=True)
print("STEP_DONE %s" % sid)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/vd_claude.py') -Encoding utf8NoBOM
    $kh = $env:LOOPSTER_HOME; New-Item -ItemType Directory -Path $kh -Force | Out-Null
    $py = $Python -replace '\\', '/'; $st = (Join-Path $T 'bin/vd_stub.py') -replace '\\', '/'
    [System.IO.File]::WriteAllText((Join-Path $kh 'agents.conf'), "[stub]`ntype    = custom`ncommand = '$py' '$st' {prompt_file} {model}`nversion = '$py' '$st' --version`ncost    = local`ncaps    = browser`n")
    $env:LOOPSTER_CLAUDE_BIN = Join-Path $T 'bin/vd_claude.py'; $env:VD = Join-Path $T 'vd.args'
    $md = [char]0xB7; $ar = [char]0x2192; $em = [char]0x2014
    BaseRepo -Ready
    function VdArch { param([string]$Name) $d = @(Get-ChildItem loopster/archive -Directory -Filter "*-$Name" -ErrorAction SilentlyContinue); if ($d.Count) { $d[-1].FullName } else { Join-Path $PWD 'loopster' } }
    function VdRows { param([string]$Name) @(Get-Content (Join-Path (VdArch $Name) 'metrics.jsonl') -ErrorAction SilentlyContinue | Where-Object { $_ } | ForEach-Object { $_ | ConvertFrom-Json } | Where-Object { -not ($_.PSObject.Properties.Name -contains 'kind') -or $_.kind -ceq 'attempt' }) }
    function VdGet { param($Row, [string]$K, [string]$D = '-') if ($Row.PSObject.Properties.Name -contains $K -and $null -ne $Row.$K) { "$($Row.$K)" } else { $D } }
    function VdArgs { (@(Get-Content -LiteralPath $env:VD -ErrorAction SilentlyContinue | Where-Object { $_ }) -join ' ') }
    function VdRun { # <program> <steps text> <env hashtable>: installs the program, runs the runner, returns @{Code; Out; Log}
        param([string]$Name, [string]$Steps, [hashtable]$E = @{})
        [System.IO.File]::WriteAllText((Join-Path $T "$Name.md"), "# Loop tasks - $Name`n`n## Context loading`n- none`n`n## T1`n`n$Steps")
        # plan_lint E13 refuses caps:images while no candidate declares it: declare it for the plan check only, the run sees `browser`
        $ac = Join-Path $kh 'agents.conf'; $ab = [System.IO.File]::ReadAllText($ac)
        [System.IO.File]::WriteAllText($ac, $ab.Replace("caps    = browser`n", "caps    = browser images`n"))
        [void](Invoke-KitScript loopster/new_program.ps1 $Name (Join-Path $T "$Name.md") -NoStart)
        [System.IO.File]::WriteAllText($ac, $ab)
        Set-Content -LiteralPath $env:VD -Value $null
        $n0 = LogLines
        $E['STALL_LIMIT'] = '9'; foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $E[$k]) }
        $r = Invoke-KitScript loopster/runner.ps1
        foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $null) }
        return [pscustomobject]@{ Code = $r.Code; Out = $r.Out; Log = ((@(Get-Content loopster/loopster.log | Select-Object -Skip $n0)) -join "`n") }
    }
    [System.IO.File]::WriteAllText((Join-Path $PWD 'loopster/tiers.conf'), "t2 = claude:sonnet-medium stub:m1`nt4 = claude:opus-medium stub:m2`n")
    git add loopster/tiers.conf; git commit -qm tiers -- loopster/tiers.conf
    $steps = "- [ ] **S001** {tier:t2 vendors:stub est:1m tok:1k} Local. Verify: ``true`` exits 0.`n" +
        "- [ ] **S002** {tier:t2 vendors:stub caps:images est:1m tok:1k after:S001} Images. Verify: ``true`` exits 0.`n" +
        "- [ ] **S003** {rung:sonnet-medium est:1m tok:1k after:S001} Claude. Verify: ``true`` exits 0.`n" +
        "- [ ] **S004** {tier:t4 est:1m tok:1k after:S003} Fails once. Verify: ``true`` exits 0.`n" +
        "- [ ] **S005** {tier:t4 est:1m tok:1k after:S004} Limit. Verify: ``true`` exits 0.`n"
    $r = VdRun vdp $steps @{ LOOPSTER_VENDOR_POLICY = 'switch-first'; VD_FAIL = 'S004'; VD_LIMIT = 'S005'; LIMIT_FALLBACK_WAIT = '12s'; LOOPSTER_BLOCK_AFTER = '1h'; ENV_BACKOFF_MAX = '1s' }
    $l = $r.Log; $a = VdArgs
    Check "vendors: the program finishes (rc=$($r.Code))" { $r.Code -eq 0 } { $r.Out; $l }
    Check 'vendors: attempts land on stub:m1, Claude, stub:m1 after the probe, Claude then stub:m2 (switch-first), Claude then stub:m2 (limit chain)' {
        $a -ceq 'stub S001 m1 claude S003 sonnet medium stub S002 m1 claude S004 opus medium stub S004 m2 claude S005 opus medium stub S005 m2'
    } { $a; $l }
    Check 'vendors: log lines (vendor switch with its reason, fits no candidate, step done ... agent=stub ... tier=t2)' {
        $l.Contains("vendor switch: S001 sonnet-medium $ar stub:m1 (not allowed: vendors)") -and $l.Contains('vendor: S002 fits no candidate (vendors:stub caps:images)') -and
        $l.Contains("vendor switch: S004 opus-medium $ar stub:m2 (retry, switch-first)") -and $l.Contains("vendor switch: S005 opus-medium $ar stub:m2 (usage limit)") -and
        ($l -cmatch "(?m)^.*step done: S001 .* $md agent=stub $md tier=t2$") -and ($l -cmatch '(?m)^.*step done: S003 .*[0-9]$')
    } { $l }
    Check 'vendors switch-first: the not-finished line points at the vendor switch, never at a rung the retry does not use (S016b)' {
        $l.Contains('step S004 not finished on opus-medium; next attempt: see vendor switch.') -and -not ($l -cmatch 'S004 not finished.*escalates to')
    } { $l }
    $oq = [System.IO.File]::ReadAllText((Join-Path $PWD 'loopster/OWNER_QUEUE.md'))
    $pg = [System.IO.File]::ReadAllText((Join-Path (VdArch vdp) 'PROGRESS.md'))
    Check 'vendors: S002 blocked as an owner action with the can-run probe and an owner-queue line' {
        $pg.Contains("S002 $em BLOCKED") -and $oq.Contains("S002 fits no candidate (vendors:stub caps:images): add a candidate to loopster/tiers.conf") -and $oq.Contains('tiers.py can-run S002')
    } { $oq; $l }
    Check 'vendors: metrics record agent, rung and tier per attempt; the rung-tagged step has no tier' {
        $sig = @(VdRows vdp | ForEach-Object { "$($_.step)/$(VdGet $_ 'agent' 'claude')/$($_.rung)/$(VdGet $_ 'tier')/$($_.outcome)" }) -join ' '
        $sig -ceq 'S001/stub/stub:m1/t2/done S003/claude/sonnet-medium/-/done S002/stub/stub:m1/t2/done S004/claude/opus-medium/t4/no_progress S004/stub/stub:m2/t4/done S005/claude/opus-medium/t4/limit S005/stub/stub:m2/t4/done'
    } { @(VdRows vdp | ForEach-Object { "$($_.step)/$(VdGet $_ 'agent' 'claude')/$($_.rung)/$(VdGet $_ 'tier')/$($_.outcome)" }) }
    Check 'vendors: tree clean' { IsClean } { git status --short }
    # the golden run: no tiers.conf, default policy, a rung tag that fails once and a t4 tag: exactly the 4.7 rungs and lines
    git rm -q loopster/tiers.conf; git commit -qm 'no tiers' -- loopster/tiers.conf
    $r = VdRun vdg ("- [ ] **S001** {rung:sonnet-xhigh est:1m tok:1k} Fails once. Verify: ``true`` exits 0.`n" +
        "- [ ] **S002** {tier:t4 est:1m tok:1k} Tier. Verify: ``true`` exits 0.`n") @{ VD_FAIL = 'S001' }
    $l = $r.Log; $a = VdArgs
    Check "vendors golden: the default map and policy escalate as 4.7 (sonnet-xhigh $ar opus-medium), the t4 step runs opus-medium, no vendor line (rc=$($r.Code))" {
        ($r.Code -eq 0) -and ($a -ceq 'claude S001 sonnet xhigh claude S001 opus medium claude S002 opus medium') -and
        $l.Contains('step S001 not finished on sonnet-xhigh; next attempt escalates to opus-medium.') -and -not $l.Contains('vendor') -and
        ($l -cmatch '(?m)^.*step done: S001 .*[0-9]$') -and ($l -cmatch "(?m)^.*step done: S002 .* $md tier=t4$")
    } { $r.Out; $a; $l }
    Check "vendors golden: rung-tagged attempts carry no tier field; the t4 step's line has tier t4" {
        (@(VdRows vdg | ForEach-Object { "$($_.step)/$($_.rung)/$(VdGet $_ 'tier')" }) -join ' ') -ceq 'S001/sonnet-xhigh/- S001/opus-medium/- S002/opus-medium/t4'
    } { Get-Content (Join-Path (VdArch vdg) 'metrics.jsonl') }
    # the rung trial across vendors (4.8 S016a, 21.5): LOOPSTER_RUNG_TRIAL=all with LOOPSTER_RUNG_TRIAL_VENDORS=1 runs the shifted
    # arm on the tier's stub candidate (trial: "vendor"); S002 fails there and retries on the tier's first candidate (no
    # escalation); the pinned review step stays on Claude. Then LOOPSTER_RUNG_TRIAL_VENDORS=0: the 4.7 shift one rung down.
    [System.IO.File]::WriteAllText((Join-Path $PWD 'loopster/tiers.conf'), "t4 = claude:opus-medium stub:m2`n")
    git add loopster/tiers.conf; git commit -qm tiers -- loopster/tiers.conf
    $r = VdRun vdt ("- [ ] **S001** {tier:t4 est:1m tok:1k} Vendor trial. Verify: ``true`` exits 0.`n" +
        "- [ ] **S002** {tier:t4 est:1m tok:1k} Fails on stub. Verify: ``true`` exits 0.`n" +
        "- [ ] **S003** {tier:t4 est:1m tok:1k} Review. Verify: ``true`` exits 0.`n") @{ LOOPSTER_RUNG_TRIAL = 'all'; LOOPSTER_RUNG_TRIAL_VENDORS = '1'; VD_SFAIL = 'S002' }
    $l = $r.Log; $a = VdArgs; $tr = [System.IO.File]::ReadAllText((Join-Path $PWD 'loopster/.state/trial'))
    Check "vendors trial: shifted steps run on stub:m2, the failed trial retries on opus-medium, the pinned step on Claude (rc=$($r.Code))" {
        ($r.Code -eq 0) -and ($a -ceq 'stub S001 m2 stub S002 m2 claude S002 opus medium claude S003 opus medium') -and
        ($l -cmatch '(?m)^.*trial: S001 vendor opus-medium -> stub:m2$') -and $l.Contains("vendor switch: S002 stub:m2 $ar opus-medium (rung trial failed)") -and
        ($tr -cmatch '(?m)^vdt S001 shifted opus-medium stub:m2 t4$') -and ($tr -cmatch '(?m)^vdt S003 pinned opus-medium$')
    } { $r.Out; $a; $l; $tr }
    Check 'vendors trial: metrics carry trial vendor on the trial attempts only, trial_arm and tier' {
        (@(VdRows vdt | ForEach-Object { "$($_.step)/$($_.rung)/$(VdGet $_ 'trial')/$(VdGet $_ 'trial_arm')/$(VdGet $_ 'tier')" }) -join ' ') -ceq
            'S001/stub:m2/vendor/shifted/t4 S002/stub:m2/vendor/shifted/t4 S002/opus-medium/-/shifted/t4 S003/opus-medium/-/pinned/t4'
    } { Get-Content (Join-Path (VdArch vdt) 'metrics.jsonl') }
    $r = VdRun vdt0 "- [ ] **S001** {tier:t4 est:1m tok:1k} Shift. Verify: ``true`` exits 0.`n" @{ LOOPSTER_RUNG_TRIAL = 'all'; LOOPSTER_RUNG_TRIAL_VENDORS = '0' }
    $l = $r.Log; $a = VdArgs; $tr = [System.IO.File]::ReadAllText((Join-Path $PWD 'loopster/.state/trial'))
    Check "vendors trial off: LOOPSTER_RUNG_TRIAL_VENDORS=0 keeps the 4.7 shift one rung down on Claude (rc=$($r.Code))" {
        ($r.Code -eq 0) -and ($a -ceq 'claude S001 sonnet xhigh') -and ($l -cmatch '(?m)^.*trial: S001 shifted opus-medium -> sonnet-xhigh$') -and
        -not $l.Contains('vendor') -and ($tr -cmatch '(?m)^vdt0 S001 shifted opus-medium$')
    } { $r.Out; $a; $l; $tr }
    # 4.8 S016b: the usage-limit chain keeps 6.5 guard 3: S001 (prose-only Verify:) meets Claude's limit and waits for
    # Claude (no switch to stub:m2); S002 runs on a Qwen Code agent `qw` whose effort a system settings file refuses: the
    # adapter's note is logged as `effort: S002 ...`; and the switch-first not-finished line of the first run.
    @'
import os, re, subprocess, sys
DN = subprocess.DEVNULL
if sys.argv[1:2] == ["--version"]:
    print("0.29.6"); sys.exit(0)
sys.stdin.read()
p = os.path.join("loopster", "TASKS.md")
s = open(p, encoding="utf-8", newline="").read()
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]+)\*\*", s)
sid = os.environ.get("LOOPSTER_STEP_ID") or (m.group(1) if m else "-")
with open(os.environ["VD"], "a") as f:
    f.write("qwen %s\n" % sid)
open(p, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \] \*\*%s\*\*" % sid, "- [x] **%s**" % sid, s, count=1))
subprocess.run(["git", "add", p], stdout=DN, check=True)
subprocess.run(["git", "commit", "-qm", "feat: %s [%s]" % (sid, sid)], stdout=DN, check=True)
print('{"type":"system","subtype":"init","session_id":"q-1","model":"m3"}')
print('{"type":"result","subtype":"success","session_id":"q-1","is_error":false,"num_turns":1,"result":"STEP_DONE %s","usage":{"input_tokens":10,"output_tokens":5,"total_tokens":15}}' % sid)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/vd_qwen.py') -Encoding utf8NoBOM
    $qw = (Join-Path $T 'bin/vd_qwen.py') -replace '\\', '/'
    [System.IO.File]::AppendAllText((Join-Path $kh 'agents.conf'), "`n[qw]`ntype    = qwen`ncommand = '$py' '$qw'`n")
    [System.IO.File]::WriteAllText((Join-Path $PWD 'loopster/tiers.conf'), "t4 = claude:opus-medium stub:m2 qw:m3-high`n")
    git add loopster/tiers.conf; git commit -qm tiers -- loopster/tiers.conf
    $r = VdRun vdx ("- [ ] **S001** {tier:t4 est:1m tok:1k} Prose. Verify: the page reads well.`n" +
        "- [ ] **S002** {tier:t4 vendors:qw est:1m tok:1k after:S001} Qwen. Verify: ``true`` exits 0.`n") @{ VD_LIMIT = 'S001'; LIMIT_FALLBACK_WAIT = '5s'; QWEN_CODE_SYSTEM_SETTINGS_PATH = (Join-Path $T 'qw-system.json') }
    $l = $r.Log; $a = VdArgs
    Check "vendors guard 3: a prose-only Verify: waits for Claude in the usage limit, no chain attempt (rc=$($r.Code))" {
        ($r.Code -eq 0) -and ($a -ceq 'claude S001 opus medium claude S001 opus medium qwen S002') -and
        ($l -cmatch '(?m)^.*vendor: S001 waits for Claude in the usage limit \(its Verify: clause has no command check\)$') -and -not $l.Contains('vendor switch: S001')
    } { $r.Out; $a; $l }
    Check 'vendors effort: the adapter''s note is logged as an effort: line for the step' {
        $l -cmatch '(?m)^.*effort: S002 qw:m3 not applied \(a system settings file exists\)$'
    } { $l }
    $env:LOOPSTER_CLAUDE_BIN = $fixed.LOOPSTER_CLAUDE_BIN; $env:VD = $null
  }
  'providers' {
    # 4.8 S007 (FEATURES 20.1-20.5; the twin of selftest.sh section providers): one scratch program of four steps, each on
    # another agent: Claude (the stand-in, reported cost), Codex (account cx-team, its key_env copied into CODEX_API_KEY),
    # Gemini (an unpriced model, account gm-home whose folder goes into GEMINI_CLI_HOME) and Qwen Code (a type qwen section
    # for DeepSeek with its own key_env). Every metrics line has provider, model, model_id, effort, agent, account and
    # actor = the program's Queued-by:; costs per provider ("n/a" = null for the unpriced model); status.py --json,
    # people.py and /api/snapshot carry them; no sentinel key value is in any file, log or page.
    @'
import json, os, re, subprocess, sys
DN = subprocess.DEVNULL
kind = sys.argv[1]
if sys.argv[2:3] == ["--version"]:
    print(kind + " 9.9.9"); sys.exit(0)
told = "STEP_DONE" in sys.stdin.read()
p = os.path.join("loopster", "TASKS.md")
s = open(p, encoding="utf-8", newline="").read()
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]+)\*\*", s); sid = m.group(1) if m else "-"
same = lambda a, b: "copied" if os.environ.get(a) and os.environ.get(a) == os.environ.get(b) else "none"
k = {"codex": same("CODEX_API_KEY", "PV_CX"), "qwen": same("OPENAI_API_KEY", "PV_QW"),
     "gemini": "home=" + os.path.basename(os.environ.get("GEMINI_CLI_HOME", "none").rstrip("/\\"))}[kind]
with open(os.environ["FAKE_ARGS"], "a") as f:
    f.write("%s %s %s %s\n" % (kind, sid, "prompt" if told else "noprompt", k))
open(p, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \]", "- [x]", s, count=1))
subprocess.run(["git", "add", p], stdout=DN, check=True)
subprocess.run(["git", "commit", "-qm", "step %s [%s]" % (sid, sid)], stdout=DN, check=True)
done = "STEP_DONE " + sid
out = {"codex": [{"type": "thread.started", "thread_id": "th-1"}, {"type": "turn.started"},
                 {"type": "item.completed", "item": {"id": "i1", "type": "agent_message", "text": done}},
                 {"type": "turn.completed", "usage": {"input_tokens": 1000, "cached_input_tokens": 200, "output_tokens": 100, "reasoning_output_tokens": 10}}],
       "gemini": [{"type": "init", "session_id": "g-1", "model": "gemini-9-exp"},
                  {"type": "message", "role": "assistant", "content": done, "delta": True},
                  {"type": "result", "status": "success", "stats": {"total_tokens": 900, "input_tokens": 800, "output_tokens": 100, "cached": 0, "input": 800,
                   "duration_ms": 10, "tool_calls": 0, "models": {"gemini-9-exp": {"total_tokens": 900, "input_tokens": 800, "output_tokens": 100, "cached": 0, "input": 800}}}}],
       "qwen": [{"type": "system", "subtype": "init", "session_id": "q-1", "model": "deepseek-chat"},
                {"type": "assistant", "session_id": "q-1", "message": {"model": "deepseek-chat", "content": [{"type": "text", "text": done}]}},
                {"type": "result", "subtype": "success", "session_id": "q-1", "is_error": False, "num_turns": 2, "result": done,
                 "usage": {"input_tokens": 1200, "output_tokens": 300, "cache_read_input_tokens": 200, "total_tokens": 1500}}]}[kind]
for o in out:
    print(json.dumps(o))
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/pv_agent.py') -Encoding utf8NoBOM
    # the checks' reader: cost per provider through engine/prices.cost_of, and the web (a test server on a free port, its
    # token read at run time and never printed): /api/snapshot saved, every page and answer searched for the sentinel
    @'
import json, os, subprocess, sys, time, urllib.request
kit, what = sys.argv[1], sys.argv[2]
sys.path.insert(0, os.path.join(kit, "engine"))
if what == "cost":
    import prices
    rows = [json.loads(l) for l in open(sys.argv[3]) if l.strip()]
    rows = [r for r in rows if not r.get("kind")]
    for r in rows:
        c = prices.cost_of(r)
        print(r["step"], r["provider"], c["source"], "none" if c["usd"] is None else ("%.6f" % c["usd"]), c["price_date"] or "-")
    print("sum", prices.sum_costs(rows)["text"])
    sys.exit(0)
state, out = sys.argv[3], sys.argv[4]
os.makedirs(state, exist_ok=True)
srv = subprocess.Popen([sys.executable, "-B", os.path.join(kit, "web", "server.py"), "--port", "0", "--root", os.getcwd(),
                        "--pid-file", os.path.join(state, "pid")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       env=dict(os.environ, LOOPSTER_WEB_STATE=state))
try:
    end, port = time.time() + 30, 0
    while not port and time.time() < end and srv.poll() is None:
        try:
            port = int(open(os.path.join(state, "pid")).read().split()[1])
        except (OSError, IndexError, ValueError):
            time.sleep(0.1)
    tok = open(os.path.join(state, "token")).read().strip()
    get = lambda path: urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%d%s" % (port, path),
                                              headers={"X-Loop-Token": tok}), timeout=20).read().decode("utf-8")
    root = os.path.realpath(os.getcwd())
    pid = [x["id"] for x in json.loads(get("/api/platforms")) if os.path.realpath(x["root"]) == root][0]
    pages = {p: get(p) for p in ("/", "/sessions", "/api/platforms", "/api/snapshot?p=" + pid, "/api/log?p=" + pid,
                                 "/api/tree?p=" + pid, "/api/accounts", "/api/sessions")}
    open(out, "w").write(pages["/api/snapshot?p=" + pid])
    print("pages", len(pages), "sentinel", sum(1 for v in pages.values() if "SENTINEL" in v))
except Exception as e:  # noqa: BLE001 - the check reports it
    print("error", e)
finally:
    srv.terminate()
    try:
        srv.wait(10)
    except subprocess.TimeoutExpired:
        srv.kill()
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/pv_read.py') -Encoding utf8NoBOM
    $kh = $env:LOOPSTER_HOME; $gh = Join-Path $T 'gemhome'; New-Item -ItemType Directory -Path $kh, $gh -Force | Out-Null
    $py = $Python -replace '\\', '/'; $pa = (Join-Path $T 'bin/pv_agent.py') -replace '\\', '/'; $rd = Join-Path $T 'bin/pv_read.py'
    [System.IO.File]::WriteAllText((Join-Path $kh 'agents.conf'), "[codex]`ntype    = codex`ncommand = '$py' '$pa' codex`n`n[gemini]`ntype    = gemini`ncommand = '$py' '$pa' gemini`n`n[dsq]`ntype     = qwen`nprovider = deepseek`ncommand  = '$py' '$pa' qwen`nbase_url = https://api.deepseek.com`nkey_env  = PV_QW`n")
    [System.IO.File]::WriteAllText((Join-Path $kh 'accounts.conf'), "[cx-team]`nagent   = codex`nkey_env = PV_CX`n`n[gm-home]`nagent      = gemini`nconfig_dir = $($gh -replace '\\', '/')`n")
    # owner-only, as the runner requires of accounts.conf (POSIX chmod 600, Windows icacls): os_compat.owner_only
    & $Python -B -c "import sys; sys.path.insert(0, sys.argv[1]); import os_compat; sys.exit(0 if all(os_compat.owner_only(f) for f in sys.argv[2:]) else 1)" $Kit (Join-Path $kh 'agents.conf') (Join-Path $kh 'accounts.conf')
    $keyCx = 'sk-SENTINEL-pv-codex-5d1a'; $keyQw = 'sk-SENTINEL-pv-qwen-3f7b'  # gitleaks:allow (synthetic sentinel)
    $env:FAKE_ARGS = Join-Path $T 'pv-args.log'
    BaseRepo -Ready
    [System.IO.File]::AppendAllText((Join-Path $PWD 'loopster/models.conf'), "LOOPSTER_LADDER=`"sonnet-medium codex:gpt-5-codex-medium gemini:gemini-9-exp dsq:deepseek-chat opus-high`"`nLOOPSTER_DEFAULT_RUNG=`"sonnet-medium`"`n")
    git commit -qm ladder -- loopster/models.conf
    [System.IO.File]::WriteAllText((Join-Path $T 'pvmix.md'), "# Loop tasks - pvmix`n`n## Context loading`n- none`n`n## T1`n`n" +
        "- [ ] **S001** {rung:sonnet-medium est:1m tok:1k} On Claude. Verify: ``true`` exits 0.`n- [ ] **S002** {rung:codex:gpt-5-codex-medium est:1m tok:1k} On Codex. Verify: ``true`` exits 0.`n" +
        "- [ ] **S003** {rung:gemini:gemini-9-exp est:1m tok:1k} On Gemini. Verify: ``true`` exits 0.`n- [ ] **S004** {rung:dsq:deepseek-chat est:1m tok:1k} On Qwen Code. Verify: ``true`` exits 0.`n")
    $env:LOOPSTER_CONTROLS_ACTOR = 'pv-owner'; [void](Invoke-KitScript loopster/new_program.ps1 pvmix (Join-Path $T 'pvmix.md') -NoStart); $env:LOOPSTER_CONTROLS_ACTOR = $null
    Set-Content -LiteralPath $env:FAKE_ARGS -Value $null
    $E = @{ LOOPSTER_ACCOUNTS = 'codex=cx-team gemini=gm-home'; PV_CX = $keyCx; PV_QW = $keyQw; STALL_LIMIT = '9' }
    foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $E[$k]) }
    $r = Invoke-KitScript loopster/runner.ps1
    foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $null) }
    $arch = @(Get-ChildItem loopster/archive -Directory -Filter '*-pvmix' -ErrorAction SilentlyContinue)
    $pvm = if ($arch.Count) { Join-Path $arch[-1].FullName 'metrics.jsonl' } else { Join-Path $PWD 'loopster/metrics.jsonl' }
    $all = @(Get-Content -LiteralPath $pvm -ErrorAction SilentlyContinue | Where-Object { $_ } | ForEach-Object { $_ | ConvertFrom-Json })
    $rows = @($all | Where-Object { -not ($_.PSObject.Properties.Name -contains 'kind') })
    $a = @(Get-Content -LiteralPath $env:FAKE_ARGS -ErrorAction SilentlyContinue | Where-Object { $_ })
    Check "providers: the four-agent program finishes, each step on its own agent (rc=$($r.Code))" {
        ($r.Code -eq 0) -and $arch.Count -and ((Get-Content -Raw (Join-Path $arch[-1].FullName 'TASKS.md')) -cmatch '(?m)^Queued-by: pv-owner\r?$') -and
        (($a -join '|') -ceq 'codex S002 prompt copied|gemini S003 prompt home=gemhome|qwen S004 prompt copied')
    } { $r.Out; $a; Get-Content loopster/loopster.log -Tail 25 }
    Check 'providers: every metrics line has agent, provider, model, model_id, effort, account and actor (Queued-by)' {
        $keys = 'agent', 'provider', 'model', 'model_id', 'effort', 'account', 'actor'
        $okKeys = @($all | Where-Object { $n = $_.PSObject.Properties.Name; @($keys | Where-Object { $n -notcontains $_ }).Count -eq 0 -and $_.actor -ceq 'pv-owner' }).Count -eq $all.Count
        $sig = @($rows | ForEach-Object { "$($_.step)/$($_.agent)/$($_.provider)/$($_.model)/$(if ($null -eq $_.effort) { 'null' } else { $_.effort })/$($_.account)" }) -join ' '
        $okKeys -and ($rows.Count -eq 4) -and ($rows[2].model_id -ceq 'gemini-9-exp') -and
        ($sig -ceq 'S001/claude/claude/sonnet/medium/default S002/codex/openai/gpt-5-codex/medium/cx-team S003/gemini/google/gemini-9-exp/null/gm-home S004/dsq/deepseek/deepseek-chat/null/default')
    } { Get-Content -LiteralPath $pvm }
    $cost = @(& $Python -B $rd $Kit cost $pvm 2>&1)
    Check 'providers: cost per provider (Claude reported, Codex and DeepSeek priced with a price date, Gemini n/a, sum partial *)' {
        ($cost -ccontains 'S001 claude reported 0.010000 -') -and @($cost -cmatch '^S002 openai priced 0\.00\d+ \d{4}-\d\d-\d\d$').Count -and
        ($cost -ccontains 'S003 google none none -') -and @($cost -cmatch '^S004 deepseek priced 0\.000\d+ \d{4}-').Count -and @($cost -cmatch '^sum \$0\.01\d*\*$').Count
    } { $cost }
    $env:PV_CX = $keyCx; $le = @(& $Python -B loopster/engine/accounts.py launch-env --agent codex --choice 'codex=cx-team' 2>&1); $lrc = $LASTEXITCODE; $env:PV_CX = $null
    Check "providers: accounts launch-env gives env_from CODEX_API_KEY PV_CX (a name), never the value (rc=$lrc)" {
        ($lrc -eq 0) -and ($le -ccontains 'account=cx-team') -and ($le -ccontains 'env_from CODEX_API_KEY PV_CX') -and -not (($le -join ' ').Contains('SENTINEL'))
    } { $le }
    $stj = (& $Python -B loopster/status.py --json 2>&1 | Out-String)
    Check "providers: status.py --json carries each rung's agent and cost (Gemini null = n/a; the total counts the priced ones)" {
        $d = $stj | ConvertFrom-Json; $g = $d.rungs
        ($g.'sonnet-medium'.agent -ceq 'claude') -and ([math]::Abs($g.'sonnet-medium'.cost - 0.01) -lt 1e-9) -and ($g.'codex:gpt-5-codex-medium'.agent -ceq 'codex') -and
        ($g.'codex:gpt-5-codex-medium'.cost -gt 0) -and ($null -eq $g.'gemini:gemini-9-exp'.cost) -and ($g.'dsq:deepseek-chat'.agent -ceq 'dsq') -and
        ($g.'dsq:deepseek-chat'.cost -gt 0) -and ($d.cost_all -gt 0.01)
    } { $stj }
    # 4.8 S014 (FEATURES 19.4): the Done by provider / account / person rows; rungs carry provider, model, effort
    Check 'providers: status.py --json has provider, account and person rows (claude reported, openai and deepseek priced, google n/a; cx-team, gm-home; pv-owner 4)' {
        $d = $stj | ConvertFrom-Json; $pv = @{}; foreach ($r in $d.providers) { $pv[$r.provider] = $r.cost_usd }
        $ac = @($d.accounts | ForEach-Object { $_.label }); $pp = @($d.people | Where-Object { $_.actor -ceq 'pv-owner' })
        $g = $d.rungs.'codex:gpt-5-codex-medium'
        ([math]::Abs($pv['claude'] - 0.01) -lt 1e-9) -and ($pv['openai'] -gt 0) -and ($pv['deepseek'] -gt 0) -and ($null -eq $pv['google']) -and
        ($pv.ContainsKey('google')) -and ($ac -ccontains 'default') -and ($ac -ccontains 'cx-team') -and ($ac -ccontains 'gm-home') -and
        ($pp.Count -eq 1) -and ($pp[0].attempts -eq 4) -and ($g.provider -ceq 'openai') -and ($g.model -ceq 'gpt-5-codex') -and ($g.effort -ceq 'medium')
    } { $stj }
    $ppl = (& $Python -B loopster/engine/people.py --loop loopster --json 2>&1 | Out-String)
    Check 'providers: people.py lists pv-owner with the program''s four attempts' {
        $d = $ppl | ConvertFrom-Json; $rs = if ($d -is [array]) { $d } elseif ($d.PSObject.Properties.Name -contains 'people') { $d.people } else { $d.rows }
        $p = @($rs | Where-Object { $_.actor -ceq 'pv-owner' }); ($p.Count -eq 1) -and ($p[0].attempts -eq 4)
    } { $ppl }
    $snapf = Join-Path $T 'pv.snap.json'; $web = @(& $Python -B $rd $Kit web (Join-Path $T 'pvweb') $snapf 2>&1)
    Check "providers: /api/snapshot's token panel costs every provider through the one cost definition (= status.py cost_all) and names the Gemini and DeepSeek models; no page or API answer has a key value" {
        $t = (Get-Content -Raw -LiteralPath $snapf | ConvertFrom-Json).tokens; $st = $stj | ConvertFrom-Json
        $m = @{}; foreach ($x in $t.models) { $m[$x[0]] = $x[1] }
        ($web -ccontains 'pages 8 sentinel 0') -and ([math]::Abs($t.cost - $st.cost_all) -lt 1e-9) -and ($t.cost -gt 0.01) -and ($t.cost -lt 0.02) -and
        ($t.sessions -eq 4) -and ($m['gemini-9-exp'] -eq 900) -and ($m['deepseek-chat'] -eq 1500)
    } { $web; Get-Content -LiteralPath $snapf -ErrorAction SilentlyContinue | Select-Object -First 1 }
    # 4.8 S013 (FEATURES 19.3): the snapshot's providers, models, accounts and people rows (one aggregate with /api/overview)
    Check 'providers: /api/snapshot carries the project''s providers, models, accounts and people rows (one attempt per provider, four for pv-owner)' {
        $sn = Get-Content -Raw -LiteralPath $snapf | ConvertFrom-Json
        $pv = @{}; foreach ($x in $sn.providers) { $pv[$x.provider] = $x.attempts }
        $po = @($sn.people | Where-Object { $_.actor -ceq 'pv-owner' }); $ac = @($sn.accounts | ForEach-Object { $_.label })
        ($pv.Count -eq 4) -and ($pv['claude'] -eq 1) -and ($pv['openai'] -eq 1) -and ($pv['google'] -eq 1) -and ($pv['deepseek'] -eq 1) -and
        (@($sn.models).Count -eq 4) -and ($po.Count -eq 1) -and ($po[0].attempts -eq 4) -and ($ac -ccontains 'cx-team') -and ($ac -ccontains 'gm-home')
    } { Get-Content -LiteralPath $snapf -ErrorAction SilentlyContinue | Select-Object -First 1 }
    Check 'providers: no key value in any file under the scratch platform, the kit home, the web state or the run''s output' {
        -not (@(Get-ChildItem -Recurse -File -Force -Path @('.', $kh, (Join-Path $T 'pvweb')) -ErrorAction SilentlyContinue | Select-String -SimpleMatch 'SENTINEL' -List -ErrorAction SilentlyContinue).Count) -and
        -not $r.Out.Contains('SENTINEL') -and -not (($a -join ' ').Contains('SENTINEL')) -and (IsClean)
    } { @(Get-ChildItem -Recurse -File -Force -Path @('.', $kh) -ErrorAction SilentlyContinue | Select-String -SimpleMatch 'SENTINEL' -List -ErrorAction SilentlyContinue | ForEach-Object Path); git status --short }
    $env:FAKE_ARGS = $null
  }
  'notify' {
    # 5e. kit 4.1 notifications in runner.ps1 (S015, FEATURES 7.4, 7.10; the twins of selftest.sh section notify): a
    # fake loopster/engine/notify.py records its argv, then sleeps 120 s. With LOOPSTER_NOTIFY=on the runner starts it detached
    # and never waits; step_done, program_done, all_done and runner_stopped reach it. LOOPSTER_NOTIFY off: never called.
    @'
import os, re, subprocess, sys
DN = subprocess.DEVNULL
if sys.stdin is not None and not sys.stdin.isatty():
    sys.stdin.read()
p = os.path.join("loopster", "TASKS.md")
s = open(p, encoding="utf-8", newline="").read()
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]+)\*\*", s); sid = m.group(1) if m else "-"
open(p, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \]", "- [x]", s, count=1))
subprocess.run(["git", "add", p], stdout=DN, check=True)
subprocess.run(["git", "commit", "-qm", "step %s [%s]" % (sid, sid)], stdout=DN, check=True)
print("STEP_DONE %s" % sid)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/nt_claude.py') -Encoding utf8NoBOM
    BaseRepo -Ready
    $nf = Join-Path $PWD 'loopster/engine/notify.py'; $keep = [System.IO.File]::ReadAllText($nf)
    @'
import os, sys, time
with open(os.environ["FAKE_NOTIFY"], "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\n")
time.sleep(120)
'@ | Set-Content -LiteralPath $nf -Encoding utf8NoBOM
    $env:LOOPSTER_CLAUDE_BIN = Join-Path $T 'bin/nt_claude.py'; $env:FAKE_NOTIFY = Join-Path $T 'notify.calls'
    function NtCalls { (@(Get-Content -LiteralPath $env:FAKE_NOTIFY -ErrorAction SilentlyContinue) -join "`n") }
    function NtWait { param([string]$Pat) for ($i = 0; $i -lt 50; $i++) { if ((NtCalls).Contains($Pat)) { return }; Start-Sleep -Milliseconds 200 } }
    function NtRun { # <program> <env hashtable>: a two-step program; returns @{Code; Out; Secs}
        param([string]$Name, [hashtable]$E = @{})
        [System.IO.File]::WriteAllText((Join-Path $T "$Name.md"), "# Loop tasks - $Name`n`n## Context loading`n- none`n`n## T1`n`n- [ ] **S001** {rung:sonnet-medium est:1m tok:1k} One. Verify: ``true`` exits 0.`n- [ ] **S002** {rung:sonnet-medium est:1m tok:1k} Two. Verify: ``true`` exits 0.`n")
        [void](Invoke-KitScript loopster/new_program.ps1 $Name (Join-Path $T "$Name.md") -NoStart)
        Set-Content -LiteralPath $env:FAKE_NOTIFY -Value $null
        $E['PAUSE_SECONDS'] = '0'; foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $E[$k]) }
        $t0 = [DateTime]::UtcNow
        $r = Invoke-KitScript loopster/runner.ps1
        $secs = [int]([DateTime]::UtcNow - $t0).TotalSeconds
        foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $null) }
        return [pscustomobject]@{ Code = $r.Code; Out = $r.Out; Secs = $secs }
    }
    $r = NtRun nton @{ LOOPSTER_NOTIFY = 'on' }
    NtWait 'emit --event all_done'; $c = NtCalls
    Check "notify on: a notifier that sleeps 120 s does not delay the runner (rc=$($r.Code), $($r.Secs)s)" { ($r.Code -eq 0) -and ($r.Secs -lt 60) } { $r.Out }
    Check 'notify on: step_done for S001 and S002, program_done and all_done reach notify.py; no runner_stopped' {
        ($c -cmatch '(?m)--loop .*/loopster emit --event step_done --program nton --step S001$') -and ($c -cmatch '(?m)emit --event step_done --program nton --step S002$') -and
        ($c -cmatch '(?m)emit --event program_done --program nton$') -and $c.Contains('emit --event all_done') -and -not $c.Contains('runner_stopped')
    } { $c }
    $r = NtRun ntstop @{ LOOPSTER_NOTIFY = 'on'; MAX_ITERATIONS = '1' }
    NtWait 'emit --event runner_stopped'; $c = NtCalls
    Check "notify on: a runner that stops early (MAX_ITERATIONS) sends runner_stopped, not all_done (rc=$($r.Code))" {
        ($r.Code -eq 3) -and $c.Contains('emit --event runner_stopped --program ntstop') -and -not $c.Contains('all_done')
    } { $r.Out; $c }
    [void](Invoke-KitScript loopster/runner.ps1)   # finish ntstop, notifications off
    $r = NtRun ntoff
    Start-Sleep -Seconds 1; $c = NtCalls
    Check "notify off (default): notify.py is never called (rc=$($r.Code))" { ($r.Code -eq 0) -and -not $c } { $r.Out; $c }
    [System.IO.File]::WriteAllText($nf, $keep)
    Check 'notify: the tree is clean again' { -not (git status --short) } { git status --short }
    $env:LOOPSTER_CLAUDE_BIN = $fixed.LOOPSTER_CLAUDE_BIN; $env:FAKE_NOTIFY = $null
  }
  'schedule' {
    # 5f. kit 4.1 scheduled controls in runner.ps1 (S033, FEATURES 12.6; the twins of selftest.sh section schedule):
    # stop-after-step fires right after its tick (the `schedule fired:` line follows `step done:`; exit 7, stop flag
    # set); pause-after-step holds the next step until released (reason schedule <rule id>); status --steps shows
    # the next scheduled action.
    @'
import os, re, subprocess, sys
DN = subprocess.DEVNULL
if sys.stdin is not None and not sys.stdin.isatty():
    sys.stdin.read()
p = os.path.join("loopster", "TASKS.md")
s = open(p, encoding="utf-8", newline="").read()
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]+)\*\*", s); sid = m.group(1) if m else "-"
open(p, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \]", "- [x]", s, count=1))
subprocess.run(["git", "add", p], stdout=DN, check=True)
subprocess.run(["git", "commit", "-qm", "step %s [%s]" % (sid, sid)], stdout=DN, check=True)
print("STEP_DONE %s" % sid)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/sc_claude.py') -Encoding utf8NoBOM
    BaseRepo -Ready
    $env:LOOPSTER_CLAUDE_BIN = Join-Path $T 'bin/sc_claude.py'; $env:PAUSE_SECONDS = '0'
    function ScProgram { param([string]$Name)
        [System.IO.File]::WriteAllText((Join-Path $T "$Name.md"), "# Loop tasks - $Name`n`n## Context loading`n- none`n`n## T1`n`n- [ ] **S001** {rung:sonnet-medium est:1m tok:1k} One. Verify: ``true`` exits 0.`n- [ ] **S002** {rung:sonnet-medium est:1m tok:1k} Two. Verify: ``true`` exits 0.`n")
        [void](Invoke-KitScript loopster/new_program.ps1 $Name (Join-Path $T "$Name.md") -NoStart)
    }
    function ScLog { @(Get-Content -LiteralPath loopster/loopster.log) -replace '^\[[^\]]*\] ', '' }
    function ScAfterDone { param([string]$Sid) $l = @(ScLog); for ($i = $l.Count - 2; $i -ge 0; $i--) { if ($l[$i].StartsWith("step done: $Sid ")) { return $l[$i + 1] } }; return '' }   # the latest
    $SF = Join-Path (git rev-parse --absolute-git-dir) 'loop-stop'
    ScProgram sc1
    $add = & $Python -B loopster/controls.py schedule add stop-after-step S001 2>&1 | Out-String; $arc = $LASTEXITCODE
    $steps = & $Python -B loopster/status.py --steps 2>&1 | Out-String
    Remove-Item -LiteralPath $SF -Force -ErrorAction SilentlyContinue
    $r = Invoke-KitScript loopster/runner.ps1
    $tasks = [System.IO.File]::ReadAllText((Join-Path $PWD 'loopster/TASKS.md'))
    Check "schedule: stop-after-step S001 fires right after its tick; the runner exits 7 and the stop flag stays (rc=$arc/$($r.Code))" {
        ($arc -eq 0) -and ($r.Code -eq 7) -and ($tasks -cmatch '(?m)^- \[x\] \*\*S001\*\*') -and ($tasks -cmatch '(?m)^- \[ \] \*\*S002\*\*') -and
        [System.IO.File]::Exists($SF) -and ((ScAfterDone S001) -cmatch '^schedule fired: stop-after-step S001 \(r[0-9a-f]{8}\)$')
    } { $add; $r.Out; ScLog }
    Check 'schedule: status --steps showed the next scheduled action' { $steps.Contains('Next scheduled:** stop after S001') } { $steps }
    Remove-Item -LiteralPath $SF -Force -ErrorAction SilentlyContinue
    [void](Invoke-KitScript loopster/runner.ps1)   # finish sc1
    ScProgram sc2
    $add = & $Python -B loopster/controls.py schedule add pause-after-step S001 2>&1 | Out-String; $arc = $LASTEXITCODE
    # a background job copies the hold once the rule wrote it, then releases it (the runner below waits until then)
    $job = Start-Job -ArgumentList $PWD.Path, $Python, (Join-Path $T 'sc2.hold') -ScriptBlock {
        param($App, $Py, $Copy)
        Set-Location -LiteralPath $App
        $h = Join-Path $App 'loopster/.state/owner_hold'
        for ($i = 0; $i -lt 600 -and -not [System.IO.File]::Exists($h); $i++) { Start-Sleep -Milliseconds 200 }
        Start-Sleep -Seconds 1
        Copy-Item -LiteralPath $h -Destination $Copy -ErrorAction SilentlyContinue
        & $Py -B loopster/controls.py release *> $null
        Remove-Item -LiteralPath $h -Force -ErrorAction SilentlyContinue
    }
    $r = Invoke-KitScript loopster/runner.ps1
    [void](Wait-Job $job -Timeout 30); Remove-Job $job -Force
    $hold = (@(Get-Content -LiteralPath (Join-Path $T 'sc2.hold') -ErrorAction SilentlyContinue) -join "`n")
    $log = (ScLog) -join "`n"
    Check "schedule: pause-after-step S001 holds the next step (reason schedule <rule id>) until released (rc=$arc/$($r.Code))" {
        ($arc -eq 0) -and ($r.Code -eq 0) -and ($hold -cmatch '(?m)^reason=schedule r[0-9a-f]{8}$') -and
        ((ScAfterDone S001) -cmatch '^schedule fired: pause-after-step S001 \(r[0-9a-f]{8}\)$') -and
        ($log -cmatch 'owner hold \(schedule r[0-9a-f]{8}\) until released') -and $log.Contains('archived program sc2')
    } { $add; $hold; $r.Out; $log }
    Check 'schedule: the tree is clean' { -not (git status --short) } { git status --short }
    $env:LOOPSTER_CLAUDE_BIN = $fixed.LOOPSTER_CLAUDE_BIN; $env:PAUSE_SECONDS = $null
  }
  't3' {
    # 5g. kit 4.1 T3 machine commands through loop-kit.ps1 (S041, FEATURES 12): accounts, sessions, cloud, schedule,
    # scheduler, chat answer on a fixture platform (kit home, web state and boot task in the temp dir; no claude, so
    # no session or worker starts). Windows: the scheduler starts as a hidden background process and stops, boot on
    # registers the logon task (LOOPSTER_SCHTASKS_FAKE), and the new machine files are owner-only (icacls).
    BaseRepo -Ready
    $LK = Join-Path $Kit 'bin/loop-kit.ps1'
    $env:LOOPSTER_CLAUDE_BIN = Join-Path $T 'bin/no-claude'; $env:LOOPSTER_WEB_STATE = Join-Path $T 'web-state'
    Program t3
    [void](Invoke-KitScript loopster/new_program.ps1 t3 (Join-Path $T 't3.md') -NoStart)
    $acct = Join-Path $T 'acct-work'; New-Item -ItemType Directory -Path $acct -Force | Out-Null
    $r = Invoke-KitScript $LK accounts add work $acct
    $l = Invoke-KitScript $LK accounts list
    $conf = Join-Path $env:LOOPSTER_HOME 'accounts.conf'
    Check "t3: accounts add and list (rc=$($r.Code)/$($l.Code))" { ($r.Code -eq 0) -and ($l.Code -eq 0) -and $l.Out.Contains('work') -and [System.IO.File]::Exists($conf) } { $r.Out; $l.Out }
    $r = Invoke-KitScript $LK sessions --json
    $j = $null; try { $j = $r.Out | ConvertFrom-Json } catch { }
    Check "t3: sessions --json lists both accounts, claude missing is an account error (rc=$($r.Code))" {
        ($r.Code -eq 0) -and $j -and (@($j.accounts.label) -join ',') -eq 'default,work' -and (@($j.accounts | Where-Object { $_.error }).Count -eq 2)
    } { $r.Out }
    $r = Invoke-KitScript $LK cloud list
    Check "t3: cloud list with nothing registered (rc=$($r.Code))" { ($r.Code -eq 0) -and $r.Out.Contains('No cloud session registered') } { $r.Out }
    $a = Invoke-KitScript $LK schedule add pause-after-step S001 --project $App
    $l = Invoke-KitScript $LK schedule list --project $App --json
    $rid = ''; try { $rid = @(($l.Out | ConvertFrom-Json).rules)[0].id } catch { }
    $c = if ($rid) { Invoke-KitScript $LK schedule cancel $rid --project $App } else { [pscustomobject]@{ Code = -1; Out = 'no rule id' } }
    $l2 = Invoke-KitScript $LK schedule list --project $App --json
    $left = -1; try { $left = @(($l2.Out | ConvertFrom-Json).rules).Count } catch { }
    Check "t3: schedule add, list, cancel (rc=$($a.Code)/$($l.Code)/$($c.Code), left $left)" {
        ($a.Code -eq 0) -and ($rid -cmatch '^r[0-9a-f]{8}$') -and ($c.Code -eq 0) -and ($left -eq 0)
    } { $a.Out; $l.Out; $c.Out; $l2.Out }
    $sd = Join-Path $env:LOOPSTER_HOME 'scheduler'
    Check 't3: schedule add listed the platform for the machine scheduler' { [System.IO.File]::Exists((Join-Path $sd 'platforms')) -and ([System.IO.File]::ReadAllText((Join-Path $sd 'platforms'))).Contains((Split-Path -Leaf $App)) } { Get-ChildItem -LiteralPath $sd -Force -ErrorAction SilentlyContinue }
    $r = Invoke-KitScript $LK scheduler status
    Check "t3: scheduler status while stopped (rc=$($r.Code))" { ($r.Code -eq 0) -and $r.Out.Contains('not running') } { $r.Out }
    $t = Invoke-KitScript $LK chat targets --project $App
    $s = Invoke-KitScript $LK chat send --project $App 'hello from the self-test'
    $g = Invoke-KitScript $LK chat log --project $App
    $chatlog = Join-Path $App 'loopster/.state/chat.jsonl'
    Check "t3: chat targets, send a note to the next step, log (rc=$($t.Code)/$($s.Code)/$($g.Code))" {
        ($t.Code -eq 0) -and $t.Out.Contains('note') -and ($s.Code -eq 0) -and ($g.Code -eq 0) -and $g.Out.Contains('hello from the self-test') -and [System.IO.File]::Exists($chatlog)
    } { $t.Out; $s.Out; $g.Out }
    $cd = Join-Path $env:LOOPSTER_WEB_STATE 'channels'
    $o = & $Python -B -c "import sys; sys.path.insert(0, sys.argv[1]); import channels; print(channels._dir())" (Join-Path $Kit 'engine') 2>&1 | Out-String
    Check "t3: the channel folder is made (rc=$LASTEXITCODE)" { [System.IO.Directory]::Exists($cd) } { $o }
    if ($IsWindows) {
        function OwnerOnly { param([string]$P) # protected ACL, every rule for the current user (icacls /inheritance:r /grant:r)
            $acl = Get-Acl -LiteralPath $P
            $ids = @($acl.Access | ForEach-Object { $_.IdentityReference.Value })
            return $acl.AreAccessRulesProtected -and $ids.Count -gt 0 -and -not @($ids | Where-Object { $_ -notmatch ('(^|\\)' + [regex]::Escape($env:USERNAME) + '$') }).Count
        }
        foreach ($p in $conf, $sd, $chatlog, $cd) {
            Check "t3: owner-only ACL on $(Split-Path -Leaf $p)" { OwnerOnly $p } { icacls $p }
        }
        $r = Invoke-KitScript $LK scheduler boot on
        $b = Invoke-KitScript $LK scheduler boot off
        Check "t3: scheduler boot on and off register and remove the logon task (fake, rc=$($r.Code)/$($b.Code))" { ($r.Code -eq 0) -and ($b.Code -eq 0) } { $r.Out; $b.Out; Get-ChildItem -LiteralPath $env:LOOPSTER_SCHTASKS_FAKE -ErrorAction SilentlyContinue }
        $r = Invoke-KitScript $LK scheduler start
        $up = $false; for ($i = 0; $i -lt 40 -and -not $up; $i++) { $st = Invoke-KitScript $LK scheduler status; $up = $st.Out.Contains('Machine scheduler: running'); if (-not $up) { Start-Sleep -Milliseconds 250 } }
        $x = Invoke-KitScript $LK scheduler stop
        $down = $false; for ($i = 0; $i -lt 40 -and -not $down; $i++) { $st2 = Invoke-KitScript $LK scheduler status; $down = $st2.Out.Contains('not running'); if (-not $down) { Start-Sleep -Milliseconds 250 } }
        Check "t3: scheduler starts as a background process and stops (rc=$($r.Code)/$($x.Code))" {
            ($r.Code -eq 0) -and $up -and ($x.Code -eq 0) -and $down
        } { $r.Out; $st.Out; $x.Out; $st2.Out; Get-Content -LiteralPath (Join-Path $sd 'scheduler.log') -ErrorAction SilentlyContinue | Select-Object -Last 10 }
    } else {
        Skip 't3-acl' 'icacls, the background scheduler and the logon task are Windows-only (Linux/macOS: selftest.sh and kit/web/tests)'
    }
    Check 't3: the tree is clean' { -not (git status --short) } { git status --short }
    $env:LOOPSTER_CLAUDE_BIN = $fixed.LOOPSTER_CLAUDE_BIN; $env:LOOPSTER_WEB_STATE = $null
  }
  'tokens' {
    # 5h. kit 4.1 scoped tokens (S053, FEATURES 13): loop-kit.ps1 token create, list, revoke on the temp kit home, and
    # server.py on a free port reading the same tokens.json: the scoped token answers 200 on GET /api/token/me
    # until it is revoked, then 401 "token revoked". Only hashes on disk; tokens.json owner-only (Windows: icacls,
    # inheritance removed, one grant to the current user; elsewhere 0600); tokens.log names cli:<user>.
    $LK = Join-Path $Kit 'bin/loop-kit.ps1'
    $kh = $env:LOOPSTER_HOME; New-Item -ItemType Directory -Path $kh -Force | Out-Null
    $roots = Join-Path $T 'tk-roots'; New-Item -ItemType Directory -Path $roots -Force | Out-Null
    $env:LOOPSTER_WEB_STATE = Join-Path $T 'tk-state'; $env:LOOPSTER_WEB_ROOTS = $roots   # LOOPSTER_CONFIG, LOOPSTER_HOME: temp (fixed)
    $tj = Join-Path $kh 'tokens.json'; $tl = Join-Path $env:LOOPSTER_WEB_STATE 'tokens.log'
    $c = Invoke-KitScript $LK token create --label selftest --preset viewer --expires 7d --json
    $tid = ''; $tsec = ''
    try { $j = ($c.Out.Substring($c.Out.IndexOf('{')) | ConvertFrom-Json); $tid = [string]$j.token.id; $tsec = [string]$j.secret } catch { }
    Check "tokens: create prints the id and the secret once (rc=$($c.Code))" { ($c.Code -eq 0) -and ($tid -cmatch '^t[0-9a-f]{8}$') -and $tsec.StartsWith("lt1.$tid.") } { $c.Out -replace 'lt1\.[A-Za-z0-9_.-]+', 'lt1.<secret>' }
    $raw = if ([System.IO.File]::Exists($tj)) { [System.IO.File]::ReadAllText($tj) } else { '' }
    Check 'tokens: tokens.json holds the hash, never the secret' { $raw.Contains('sha256:') -and $tsec -and -not $raw.Contains($tsec) } { if ($raw) { 'tokens.json present' } else { 'tokens.json missing' } }
    if ($IsWindows) {
        $acl = Get-Acl -LiteralPath $tj
        $ids = @($acl.Access | ForEach-Object { $_.IdentityReference.Value })
        Check 'tokens: owner-only ACL on tokens.json (icacls)' {
            $acl.AreAccessRulesProtected -and $ids.Count -gt 0 -and -not @($ids | Where-Object { $_ -notmatch ('(^|\\)' + [regex]::Escape($env:USERNAME) + '$') }).Count
        } { icacls $tj }
    } else {
        Check 'tokens: tokens.json is 0600' { (Get-Item -LiteralPath $tj).UnixMode -eq '-rw-------' } { (Get-Item -LiteralPath $tj).UnixMode }
    }
    $l = Invoke-KitScript $LK token list
    $row = @($l.Out -split "`r?`n" | Where-Object { $_ -match "^$tid " })
    Check "tokens: list shows the token active (rc=$($l.Code))" { ($l.Code -eq 0) -and $row.Count -eq 1 -and $row[0].Contains('selftest') -and $row[0].Contains('active') } { $l.Out }
    $me = Join-Path $T 'tk-me.py'
    [System.IO.File]::WriteAllText($me, @'
import json, os, sys, urllib.request, urllib.error
req = urllib.request.Request(sys.argv[1] + "/api/token/me", headers={"X-Loop-Token": os.environ["TK_SECRET"]})
try:
    with urllib.request.urlopen(req, timeout=20) as r: print(r.status, json.load(r).get("id", ""))
except urllib.error.HTTPError as e: print(e.code, e.read().decode("utf-8", "replace").replace("\n", " "))
except Exception as e: print("ERR %s" % type(e).__name__)
'@)
    $sock = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0); $sock.Start()
    $port = $sock.LocalEndpoint.Port; $sock.Stop()
    $wo = Join-Path $T 'tk-web.out'; $we = Join-Path $T 'tk-web.err'; $env:PYTHONUNBUFFERED = '1'
    $web = Start-Process -FilePath $Python -ArgumentList "-B `"$(Join-Path $Kit 'web/server.py')`" --port $port" -RedirectStandardOutput $wo -RedirectStandardError $we -NoNewWindow -PassThru
    $up = $false; for ($i = 0; $i -lt 60 -and -not $up; $i++) {
        $up = [System.IO.File]::Exists($wo) -and ([System.IO.File]::ReadAllText($wo)).Contains('loopster web: http'); if (-not $up) { Start-Sleep -Milliseconds 250 } }
    $url = "http://127.0.0.1:$port"; $env:TK_SECRET = $tsec
    $m1 = (& $Python -I $me $url 2>&1 | Out-String).Trim()
    Check "tokens: the test server accepts the scoped token ($m1)" { $up -and ($m1 -ceq "200 $tid") } { Get-Content -LiteralPath $wo, $we -ErrorAction SilentlyContinue | Select-Object -Last 10 }
    $r = Invoke-KitScript $LK token revoke $tid
    $m2 = (& $Python -I $me $url 2>&1 | Out-String).Trim()
    Check "tokens: revoke, then the same server refuses it at once with 401 token revoked (rc=$($r.Code); $m2)" {
        ($r.Code -eq 0) -and $r.Out.Contains("revoked $tid") -and $m2.StartsWith('401 ') -and $m2.Contains('token revoked')
    } { $r.Out }
    $env:TK_SECRET = $null
    $l2 = Invoke-KitScript $LK token list
    $log = if ([System.IO.File]::Exists($tl)) { [System.IO.File]::ReadAllText($tl) } else { '' }
    Check 'tokens: list shows it revoked; tokens.log has create and revoke by cli:<user>, no secret' {
        @($l2.Out -split "`r?`n" | Where-Object { ($_ -match "^$tid ") -and $_.Contains('revoked') }).Count -eq 1 -and
        ($log -match " create $tid selftest .* by cli:") -and ($log -match " revoke $tid by cli:") -and -not $log.Contains('lt1.')
    } { $l2.Out; $log }
    if (-not $web.HasExited) { $web.Kill($true) }
    $gone = $web.WaitForExit(10000)
    Check 'tokens: the test server stopped (no leftover process)' { $gone } { "pid $($web.Id)" }
    $env:LOOPSTER_WEB_STATE = $null; $env:LOOPSTER_WEB_ROOTS = $null; $env:PYTHONUNBUFFERED = $null
  }
  'adopt' {
    # 4.10 S006 (FEATURES 22.9): the bash section adopt, case for case. Every other section runs with
    # LOOPSTER_ADOPT=off (the $fixed environment); here it is on, the default.
    $env:LOOPSTER_ADOPT = 'on'; $env:LOOPSTER_TEMPLATES_DIR = Join-Path $Kit 'templates'
    $env:LOOPSTER_CLAUDE_BIN = Join-Path $T 'bin/ad_claude.py'; $env:AD_ORDER = Join-Path $T 'ad.order'
@'
import json, os, re, subprocess, sys
DN = subprocess.DEVNULL
if sys.stdin is not None and not sys.stdin.isatty():
    sys.stdin.read()
p = os.path.join("loopster", "TASKS.md")
s = open(p, encoding="utf-8", newline="").read()
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]*)\*\*", s)
pm = re.search(r"(?m)^<!-- program: (.*) -->\r?$", s)
step, prog = m.group(1), (pm.group(1) if pm else "")
with open(os.environ["AD_ORDER"], "a", encoding="utf-8", newline="\n") as f:
    f.write("%s:%s\n" % (prog, step))
files = []
if prog + ":" + step == "knowledge-files:S001":
    os.makedirs(os.path.join("loopster", "knowledge"), exist_ok=True)
    for n in ("map", "facts", "contracts"):
        open(os.path.join("loopster", "knowledge", n + ".md"), "w", encoding="utf-8", newline="\n").write("# %s\n" % n)
    files = ["loopster/knowledge"]
s = s[:m.start()] + "- [x]" + s[m.start() + 5:]
open(p, "w", encoding="utf-8", newline="").write(s)
with open(os.path.join("loopster", "PROGRESS.md"), "a", encoding="utf-8", newline="\n") as f:
    f.write("\n### %s — DONE — now\n- Did: stand-in\n" % step)
subprocess.run(["git", "add", p, "loopster/PROGRESS.md"] + files, stdout=DN, check=True)
subprocess.run(["git", "commit", "-qm", "feat: %s [%s]" % (step, step)], stdout=DN, check=True)
text = "STEP_DONE %s" % step if re.search(r"(?m)^- \[ \]", s) else "ALL_TASKS_COMPLETE"
print(json.dumps({"type": "system", "subtype": "init", "session_id": "sess-ad"}))
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "result": text,
                  "session_id": "sess-ad", "total_cost_usd": 0.01, "usage": {"input_tokens": 1, "output_tokens": 2}}))
'@ | Set-Content -LiteralPath $env:LOOPSTER_CLAUDE_BIN -Encoding utf8NoBOM
    function AdTxt { param([string]$P) if ($P -and -not [System.IO.Path]::IsPathRooted($P)) { $P = Join-Path $PWD $P }   # .NET paths are relative to the process, not to Set-Location
        if ($P -and [System.IO.File]::Exists($P)) { [System.IO.File]::ReadAllText($P) -replace "`r`n", "`n" } else { $null } }
    function AdProg { param([string]$File, [string]$Title, [int]$N, [string]$Topic = 'T1 — Work')
        $sb = [System.Text.StringBuilder]::new("# Loop tasks — $Title`n`nProgram: adopt self-test.`n`n## Context loading`n- none`n`n## $Topic`n`n")
        for ($i = 1; $i -le $N; $i++) { [void]$sb.Append(('- [ ] **S{0:d3}** {{rung:opus-high}} Step {1}. Verify: true' -f $i, $i) + "`n") }
        [System.IO.File]::WriteAllText($File, $sb.ToString())
    }
    function AdQueue { param([string]$Name, [string]$Slug, [string]$Src)   # a queued file written by hand
        [void][System.IO.Directory]::CreateDirectory((Join-Path $PWD 'loopster/queue'))
        [System.IO.File]::WriteAllText((Join-Path $PWD "loopster/queue/$Name"), "<!-- program: $Slug -->`n" + (AdTxt $Src))
    }
    function AdRepo { param([string]$Dir, [bool]$Code, [switch]$Keep)
        NewRepo $Dir
        if ($Code) { [System.IO.File]::WriteAllText((Join-Path $Dir 'app.py'), "def one():`n    return 1`n"); git -C $Dir add app.py; git -C $Dir commit -qm app }
        [void](Invoke-KitScript (Join-Path $Here 'install.ps1') $Dir); Set-Location $Dir
        if (-not $Keep) {
            $rules = [System.IO.File]::ReadAllText((Join-Path $Dir 'loopster/RULES.md')) -replace '(?m)^.*PROJECT-SPECIFICS-PENDING.*\r?\n', ''
            [System.IO.File]::WriteAllText((Join-Path $Dir 'loopster/RULES.md'), $rules); git commit -qm rules -- loopster/RULES.md
        }
    }
    function AdKnow { [void][System.IO.Directory]::CreateDirectory((Join-Path $PWD 'loopster/knowledge'))
        foreach ($n in 'map', 'facts', 'contracts') { [System.IO.File]::WriteAllText((Join-Path $PWD "loopster/knowledge/$n.md"), "# $n`n") }
        git add loopster/knowledge; git commit -qm knowledge }
    function AdEnv { param([hashtable]$E, [scriptblock]$B)   # runs B with these environment variables, then restores them
        $old = @{}; foreach ($k in $E.Keys) { $old[$k] = [Environment]::GetEnvironmentVariable($k); [Environment]::SetEnvironmentVariable($k, $E[$k]) }
        try { & $B } finally { foreach ($k in $old.Keys) { [Environment]::SetEnvironmentVariable($k, $old[$k]) } }
    }
    function AdRun { param([hashtable]$E = @{})   # the runner until nothing is left; returns @{ Code; Lines (adopt and started lines) }
        $n0 = LogLines; [System.IO.File]::WriteAllText($env:AD_ORDER, '')
        $r = AdEnv $E { Invoke-KitScript loopster/runner.ps1 }
        $new = @(Get-Content -LiteralPath loopster/loopster.log -ErrorAction SilentlyContinue | Select-Object -Skip $n0)
        $lines = @($new | Where-Object { $_ -cmatch '\] (adopt: |started program )' } | ForEach-Object { $_ -creplace '^\[[^\]]*\] ', '' })
        return [pscustomobject]@{ Code = $r.Code; Lines = $lines; Log = $new }
    }
    function AdSeq { param([string]$P, [int]$N) for ($i = 1; $i -le $N; $i++) { '{0}:S{1:d3}' -f $P, $i } }
    function AdOrder { @(Get-Content -LiteralPath $env:AD_ORDER -ErrorAction SilentlyContinue) }
    function AdArch { param([string]$Slug) $d = @(Get-ChildItem -LiteralPath loopster/archive -Directory -Filter "*-$Slug" -ErrorAction SilentlyContinue | Sort-Object Name); if ($d.Count) { Join-Path $d[0].FullName 'TASKS.md' } else { '' } }
    function AdTicked { param([string]$P) (AdTxt $P) -creplace '(?m)^- \[ \]', '- [x]' }
    function AdStart { param([string]$Slug) $h = @(git log --format=%h --grep="^chore(loopster): start program $Slug`$")
        if (-not $h.Count) { return '' }; (git show "$($h[0]):loopster/TASKS.md" | Out-String) -replace "`r`n", "`n" }
    function AdSame { param($A, $B) (@($A) -join "`n") -ceq (@($B) -join "`n") }

    # (1) An older project: no knowledge files, an active program, big (12 open steps) and small (4) queued.
    AdRepo (Join-Path $T 'ad/a') $true
    AdProg (Join-Path $T 'act.md') act 10; AdProg (Join-Path $T 'big.md') big 12; AdProg (Join-Path $T 'small.md') small 4
    AdEnv @{ LOOPSTER_ADOPT = 'off' } { [void](Invoke-KitScript loopster/new_program.ps1 act (Join-Path $T 'act.md') -NoStart) }
    [void](Invoke-KitScript loopster/new_program.ps1 big (Join-Path $T 'big.md') -NoStart); [void](Invoke-KitScript loopster/new_program.ps1 small (Join-Path $T 'small.md') -NoStart)
    $actBefore = AdTxt loopster/TASKS.md; $bigQueued = (Get-ChildItem loopster/queue -Filter '*-big.md')[0].FullName; Copy-Item $bigQueued (Join-Path $T 'ad-big.queued')
    $ra = AdRun
    $wantA = @((AdSeq act 10) + (AdSeq knowledge-files 6) + @('big:S000b') + (AdSeq big 12) + (AdSeq small 4))
    $linesA = @('adopt: knowledge files first (missing: map.md, facts.md, contracts.md)', 'started program knowledge-files (6 steps)',
        'adopt: brief step S000b for big (12 open steps)', 'started program big (13 steps)', 'adopt: no brief step for small (4 open steps < 10)', 'started program small (4 steps)')
    Check "adopt: older project: the active program runs unedited, then knowledge-files, then big with S000b, then small; log lines as 22.6 (rc=$($ra.Code))" {
        ($ra.Code -eq 0) -and (AdSame (AdOrder) $wantA) -and (AdSame $ra.Lines $linesA) } { $ra.Lines; 'order:'; AdOrder | Select-Object -First 12; $ra.Log | Select-Object -Last 15 }
    Check 'adopt: older project: act''s TASKS unchanged; knowledge-files started and archived; big''s start commit holds the brief-step line once, before S001; queue empty, tree clean' {
        $line = (& $Python -B loopster/engine/adopt.py brief-step big --repo . | Out-String).Trim()
        $bs = AdStart big; $bl = @($bs -split "`n")
        $i1 = [array]::IndexOf($bl, @($bl -cmatch '^- \[ \] \*\*S001\*\*')[0])
        [void](& $Python -B loopster/engine/adopt.py brief-step big --repo . --insert (Join-Path $T 'ad-big.queued'))
        (($actBefore -creplace '(?m)^- \[ \]', '- [x]') -ceq (AdTxt (AdArch act))) -and
        @(git log --format=%h --grep='^chore(loopster): start program knowledge-files$').Count -and (AdArch knowledge-files) -and
        -not (Test-Path -LiteralPath loopster/.state/adopt-knowledge.md) -and -not @(Get-ChildItem loopster/queue -Filter '*.md' -File -ErrorAction SilentlyContinue).Count -and (IsClean) -and
        (@($bl -cmatch '\*\*S000b\*\*').Count -eq 1) -and ($i1 -gt 0) -and ($bl[$i1 - 1] -ceq $line) -and
        ((AdTicked (Join-Path $T 'ad-big.queued')) -ceq (AdTxt (AdArch big)))
    } { AdStart big | Select-Object -First 1; git status --short }

    # (2) LOOPSTER_ADOPT=off: the same project behaves as 4.9 (no adopt.py call, no log line, the queued bytes installed).
    AdRepo (Join-Path $T 'ad/b') $true
    $mark = Join-Path $T 'ad-py.log'
    [System.IO.File]::WriteAllText((Join-Path $PWD 'loopster/engine/adopt.py'), "import sys`nopen(r'$mark', 'a').write('called\n')`nsys.exit(4)`n")
    AdEnv @{ LOOPSTER_ADOPT = 'off' } {
        foreach ($p in 'act', 'big', 'small') { [void](Invoke-KitScript loopster/new_program.ps1 $p (Join-Path $T "$p.md") -NoStart) } }
    Copy-Item (Get-ChildItem loopster/queue -Filter '*-big.md')[0].FullName (Join-Path $T 'ad-bigoff.queued'); Copy-Item (Get-ChildItem loopster/queue -Filter '*-small.md')[0].FullName (Join-Path $T 'ad-smalloff.queued')
    $rb = AdRun @{ LOOPSTER_ADOPT = 'off' }
    Check "adopt: off: no adopt.py call, no adopt log line, no bootstrap; the queued files run byte for byte as 4.9 (rc=$($rb.Code))" {
        ($rb.Code -eq 0) -and (AdSame (AdOrder) @((AdSeq act 10) + (AdSeq big 12) + (AdSeq small 4))) -and -not @($rb.Log -match 'adopt').Count -and
        -not (Test-Path -LiteralPath $mark) -and ((AdTicked (Join-Path $T 'ad-bigoff.queued')) -ceq (AdTxt (AdArch big))) -and
        ((AdTicked (Join-Path $T 'ad-smalloff.queued')) -ceq (AdTxt (AdArch small))) -and -not (AdArch knowledge-files) -and -not (Test-Path -LiteralPath loopster/OWNER_QUEUE.md)
    } { $rb.Log | Select-Object -Last 15; if (Test-Path $mark) { 'adopt.py was called' } }

    # (3) new_program, no active program, no runner: adoption work -> queued, then adopted at the runner start, in the
    # order S000, S000r, S000b (PROJECT-SPECIFICS-PENDING kept, plan review on).
    AdRepo (Join-Path $T 'ad/c') $true -Keep; AdKnow
    $rc3 = AdEnv @{ LOOPSTER_PLAN_REVIEW = 'on' } { Invoke-KitScript loopster/new_program.ps1 big (Join-Path $T 'big.md') -NoStart }
    Check 'adopt: new_program with no runner queues a program adoption will change and says why' {
        ($rc3.Out -cmatch '(?m)^queued: .*[\\/]loopster[\\/]queue[\\/][0-9]{14}-big\.md \(Loopster adopts it when the runner starts it: brief step S000b\)\r?$') -and -not (Test-Path -LiteralPath loopster/TASKS.md) } { $rc3.Out }
    $rc = AdRun @{ MAX_ITERATIONS = '1' }
    Check 'adopt: the runner start adopts it: S000, S000r, S000b, then the program''s steps' {
        $ids = @((AdStart big) -split "`n" | Where-Object { $_ -cmatch '^- \[ \] \*\*S[0-9a-z]*\*\*' } | Select-Object -First 4 | ForEach-Object { ($_ -creplace '^- \[ \] \*\*(S[0-9a-z]*)\*\*.*$', '$1') })
        (($ids -join ' ') -ceq 'S000 S000r S000b S001') -and ($rc.Lines -ccontains 'adopt: brief step S000b for big (13 open steps)') -and (@((AdStart big) -split "`n" -cmatch '\*\*S000b\*\*').Count -eq 1)
    } { $rc.Lines; (AdStart big) -split "`n" | Where-Object { $_ -like '- `[*' } | Select-Object -First 5 }

    # (4) Knowledge present: small installs directly; queued behind it: qb (a queued brief), pre (S000b already in the
    # queued file: a second promotion) and small2 (with LOOPSTER_ADOPT_BRIEF_MIN=0).
    AdRepo (Join-Path $T 'ad/d') $true; AdKnow
    $rd0 = Invoke-KitScript loopster/new_program.ps1 small (Join-Path $T 'small.md') -NoStart
    Check 'adopt: new_program with nothing to adopt installs directly, as 4.9' {
        ($rd0.Out -cmatch '(?m)^installed as loopster/TASKS.md \(4 steps\)\r?$') -and -not ((AdTxt loopster/TASKS.md).Contains('S000b')) } { $rd0.Out }
    AdProg (Join-Path $T 'qb.md') qb 2; AdProg (Join-Path $T 'pre.md') pre 2; AdProg (Join-Path $T 'small2.md') small2 4
    AdQueue '20200101000001-qb.md' qb (Join-Path $T 'qb.md'); [void][System.IO.Directory]::CreateDirectory((Join-Path $PWD 'loopster/queue/briefs'))
    [System.IO.File]::WriteAllText((Join-Path $PWD 'loopster/queue/briefs/qb.md'), "# Brief: qb`n")
    AdQueue '20200101000002-pre.md' pre (Join-Path $T 'pre.md')
    [void](& $Python -B loopster/engine/adopt.py brief-step pre --repo . --insert loopster/queue/20200101000002-pre.md)
    [void](Invoke-KitScript loopster/new_program.ps1 small2 (Join-Path $T 'small2.md') -NoStart)
    $rd = AdRun @{ LOOPSTER_ADOPT_BRIEF_MIN = '0' }
    Check "adopt: a queued brief installs as 4.9 (no S000b); a file already holding S000b gets no second one; BRIEF_MIN=0 gives a 4-step program S000b (rc=$($rd.Code))" {
        $qbh = @(git log --format=%h --grep='^chore(loopster): start program qb$')
        ($rd.Code -eq 0) -and (AdSame $rd.Lines @('started program qb (2 steps)', 'started program pre (3 steps)', 'adopt: brief step S000b for small2 (4 open steps)', 'started program small2 (5 steps)')) -and
        (@((AdStart pre) -split "`n" -cmatch '\*\*S000b\*\*').Count -eq 1) -and -not ((AdStart qb).Contains('S000b')) -and $qbh.Count -and
        (@(git show --name-only --format= $qbh[0]) -ccontains 'loopster/briefs/qb.md')
    } { $rd.Lines; $rd.Log | Select-Object -Last 10 }

    # (5) knowledge-files ran before and files are still missing: no second bootstrap, the log line at each start, one
    # owner-queue line (in the start commit); then adopt.py exiting 4: skipped once, the program starts as 4.9.
    AdRepo (Join-Path $T 'ad/e') $true
    [void][System.IO.Directory]::CreateDirectory((Join-Path $PWD 'loopster/archive/20260101-0000-knowledge-files'))
    [System.IO.File]::WriteAllText((Join-Path $PWD 'loopster/archive/20260101-0000-knowledge-files/TASKS.md'), "x`n"); git add loopster/archive; git commit -qm 'old bootstrap'
    AdProg (Join-Path $T 'e1.md') e1 2; AdProg (Join-Path $T 'e2.md') e2 2
    AdQueue '20200101000001-e1.md' e1 (Join-Path $T 'e1.md'); AdQueue '20200101000002-e2.md' e2 (Join-Path $T 'e2.md')
    $re = AdRun
    $m5 = 'adopt: knowledge files still missing after knowledge-files (missing: map.md, facts.md, contracts.md); not run again'
    Check "adopt: bootstrap ran before: not run again, the log line at each start, one owner-queue line committed with the start (rc=$($re.Code))" {
        $oq = @(Get-Content -LiteralPath loopster/OWNER_QUEUE.md -ErrorAction SilentlyContinue)
        ($re.Code -eq 0) -and (AdSame $re.Lines @($m5, 'adopt: no brief step for e1 (2 open steps < 10)', 'started program e1 (2 steps)', $m5, 'adopt: no brief step for e2 (2 open steps < 10)', 'started program e2 (2 steps)')) -and
        (@($oq | Where-Object { $_.Contains('· knowledge files still missing after the knowledge-files program (missing: map.md, facts.md, contracts.md) · e1 adopt · owner: build them by hand') }).Count -eq 1) -and
        (@($oq | Where-Object { $_.Contains('knowledge files still missing') }).Count -eq 1) -and ((git log -1 --format=%s -- loopster/OWNER_QUEUE.md) -ceq 'chore(loopster): start program e1') -and (IsClean)
    } { $re.Lines; Get-Content -LiteralPath loopster/OWNER_QUEUE.md -ErrorAction SilentlyContinue; git status --short }
    [System.IO.File]::WriteAllText((Join-Path $PWD 'loopster/engine/adopt.py'), "import sys`nsys.exit(4)`n")
    AdProg (Join-Path $T 'e3.md') e3 12; AdQueue '20200101000003-e3.md' e3 (Join-Path $T 'e3.md')
    $re2 = AdRun
    Check "adopt: adopt.py exit 4: adopt: skipped once, the program starts as 4.9 (rc=$($re2.Code))" {
        ($re2.Code -eq 0) -and (AdSame $re2.Lines @('adopt: skipped for e3 (adopt.py exit 4)', 'started program e3 (12 steps)')) -and -not ((AdTxt (AdArch e3)).Contains('S000b')) } { $re2.Lines }

    # (6) An empty project (nothing to map) and a program with its own Knowledge files topic.
    AdRepo (Join-Path $T 'ad/g') $false
    $rg = Invoke-KitScript loopster/new_program.ps1 big (Join-Path $T 'big.md') -NoStart
    AdProg (Join-Path $T 'kt.md') kt 15 'T1 — Knowledge files'
    $rg2 = Invoke-KitScript loopster/new_program.ps1 kt (Join-Path $T 'kt.md') -NoStart
    Check 'adopt: empty project: no bootstrap (nothing-to-map), big still gets its brief step; a program with its own Knowledge files topic installs directly (no bootstrap, no S000b)' {
        $qf = (Get-ChildItem loopster/queue -Filter '*-big.md')[0].FullName
        ($rg.Out -cmatch '(?m)\(Loopster adopts it when the runner starts it: brief step S000b\)\r?$') -and
        (@(& $Python -B loopster/engine/adopt.py plan --repo . --program-file $qf) -ccontains 'knowledge: not needed (nothing-to-map)') -and
        ($rg2.Out -cmatch '(?m)^installed as loopster/TASKS.md \(15 steps\)\r?$') -and -not ((AdTxt loopster/TASKS.md).Contains('S000b')) -and -not (Test-Path -LiteralPath loopster/knowledge)
    } { $rg.Out; $rg2.Out }
    # (7) Upgrade notice (22.7): install over an existing loop prints it and changes nothing else (TASKS, RULES,
    # PROGRESS, queue); a fresh install and LOOPSTER_ADOPT=off print none.
    AdRepo (Join-Path $T 'ad/h') $true
    [void](AdEnv @{ LOOPSTER_ADOPT = 'off' } { Invoke-KitScript loopster/new_program.ps1 act (Join-Path $T 'act.md') -NoStart })
    [void](Invoke-KitScript loopster/new_program.ps1 big (Join-Path $T 'big.md') -NoStart)
    function AdSum { (@('loopster/TASKS.md', 'loopster/RULES.md', 'loopster/PROGRESS.md') + @(Get-ChildItem loopster/queue -Filter '*.md' | ForEach-Object { $_.FullName }) | ForEach-Object { AdTxt $_ }) -join "`n" }
    $h0 = AdSum; $rh = Invoke-KitScript (Join-Path $Here 'install.ps1') $PWD.Path; $h1 = AdSum
    $rh2 = AdEnv @{ LOOPSTER_ADOPT = 'off' } { Invoke-KitScript (Join-Path $Here 'install.ps1') $PWD.Path }
    $hdir = $PWD.Path; NewRepo (Join-Path $T 'ad/h3'); $rh3 = Invoke-KitScript (Join-Path $Here 'install.ps1') (Join-Path $T 'ad/h3'); Set-Location $hdir
    Check 'adopt: install over an existing loop prints the read-only notice; TASKS, RULES, PROGRESS and the queue unchanged; none when off or fresh' {
        ($rh.Out -cmatch '(?m)^Adoption \(Loopster 4\.10, LOOPSTER_ADOPT=on\): at the next program start\r?$') -and
        ($rh.Out.Contains('- knowledge files: missing map.md, facts.md, contracts.md; a generated program "knowledge-files" runs first')) -and
        ($rh.Out -cmatch '(?m)^The active program is not changed\. Details: loopster adopt plan\.') -and ($h0 -ceq $h1) -and
        -not (Test-Path -LiteralPath loopster/knowledge) -and -not $rh2.Out.Contains('Adoption') -and -not $rh3.Out.Contains('Adoption')
    } { $rh.Out; $rh2.Out; $rh3.Out }
    foreach ($k in 'LOOPSTER_TEMPLATES_DIR', 'AD_ORDER') { [Environment]::SetEnvironmentVariable($k, $null) }
    $env:LOOPSTER_ADOPT = 'off'; $env:LOOPSTER_CLAUDE_BIN = Join-Path $T 'bin/fake_claude.py'
  }
  }
  [Console]::Out.WriteLine("#section-end $Section")
}
catch { Fail "selftest aborted: $($_.Exception.Message) (line $($_.InvocationInfo.ScriptLineNumber))" }
finally {
    Set-Location ([System.IO.Path]::GetTempPath())
    foreach ($n in 'runner', 'probe') {
        $pf = Join-Path $App "loopster/$n.pid"
        if (Test-Path -LiteralPath $pf) { $p = Get-Process -Id ([int]((Get-Content -Raw $pf).Trim() -split '\s+')[0]) -ErrorAction SilentlyContinue; if ($p) { $p.Kill($true) } }
    }
    if ($env:SELFTEST_KEEP) { [Console]::Out.WriteLine("kept: $T") } else { Remove-Item -LiteralPath $T -Recurse -Force -ErrorAction SilentlyContinue }
}
exit $script:fails
