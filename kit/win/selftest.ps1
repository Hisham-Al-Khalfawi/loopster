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
#   2    validation, S000, queue, run, archive, push guard       -> 2 (new_program.ps1, run_loop.ps1)
#   3    one runner per repo, escalation, stuck, caps, stop       -> 3 (lock exit 5, escalation, safety cap,
#                                                                   soft limit, graceful stop); stuck/defer and
#                                                                   LOOP_BLOCKED: kit/win/tests (outcomes)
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
#   3j/3k/3k2  runner-commit marker, tick detection               -> kit/win/tests (run_loop part 1/2 tests)
#   3l-3o, 3q-3t, 5b, 5c, calibration, quality, trial tables      -> skipped: shared Python/text, OS-independent;
#                                                                   covered by selftest.sh and the unittests
#   3p   turn budget hook                                         -> kit/win/tests (test_start.ps1, turn_budget)
#   3u, 6  web dashboard and server                               -> skipped: Python, kit/web/tests (S013)
#   4    platform segregation (same name, other path)            -> 4 (runner_name / path_hash)
#   5    model ladder, metrics, escalation, status table          -> 5 (metrics line, status.py table)
#   5a*  turn budget launch/outcome, rung trial, lean keys, MCP   -> kit/win/tests (run_loop part 2 tests);
#                                                                   lean mode: not ported yet (WINDOWS 3.6)
#   5    kit 4.0 machine config parsed, never run, env wins      -> 5cfg (lib.ps1 loop_config_get)
#   5c parallel  parallel steps in worktrees, merge-back        -> parallel (run_loop.ps1 par_*, S005)
#   5d agents    other agents as rungs, limit fallback          -> agents (run_loop.ps1 agent_*, fallback_ok, S011)
#   5e notify    notification hooks, asynchronous, off = no call -> notify (run_loop.ps1 notify_*, S015)
#   5f schedule  scheduled controls fired by the runner          -> schedule (run_loop.ps1 schedule_due, S033)
#   5g t3        T3 commands, owner-only ACLs, Windows scheduler -> t3 (loop-kit.ps1, loop_os.private_dir, S041)
#   5h tokens    token CLI, a revoked token refused by a server  -> tokens (loop-kit.ps1 token, tokens.json ACL, S053)
#   blocked      block clock, parking, skip ahead, return         -> blocked (run_loop.ps1 block_*, 4.2 S011)
#   skipahead    skip-ahead integration: diamond, branch, parking -> skipahead (run_loop.ps1 block_*, 4.2 S012)
#   brief        program briefs: -Brief, stale check, archive    -> brief (run_loop.ps1 brief_*, lib.ps1, 4.2 S030;
#                knowledge pointers, LOOP_KNOWLEDGE, installers leave loop/knowledge/ alone: S037)
param([switch]$List, [string[]]$Only = @(), [string[]]$Skip = @(), [string]$Jobs = '1', [switch]$Changed,
    [string]$Range = '', [string]$Section = '')
Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Continue'

$Sections = [ordered]@{
    install  = 'install refuses a non-repo, installs, idempotent, controls, platform segregation, machine config (1, 1b, 4, 5cfg)'
    programs = 'validation, S000, queue, run, archive, push guard (2)'
    runner   = 'one runner per repo, waitpid, escalation (3)'
    limits   = 'safety cap, soft limit, progress line (3)'
    stop     = 'graceful stop, the stop flag persists until start clears it (3, 3a)'
    detach   = 'detach and waitpid, Note lines, metrics line, status table (3b, 5)'
    faults   = 'claude missing (3g)'
    blocked  = 'block clock, parking, skip ahead, return and waiting on blocked in run_loop.ps1 (4.2 S011)'
    skipahead = 'skip-ahead integration on a 6-step program: diamond, independent branch (4.2 S012)'
    brief    = 'program briefs: new_program -Brief, stale check, prompt and environment, metrics, promotion, archive; knowledge pointers, LOOP_KNOWLEDGE (4.2 S030, S037)'
    parallel = 'parallel steps in worktrees: dispatch, handoff records, per-worker caps, merge-back, conflicts, crash recovery (5c parallel)'
    agents   = 'other agents as rungs: mixed ladder, LOOP_LIMIT_FALLBACK while Claude waits (5d agents)'
    notify   = 'notification hooks: asynchronous emit, events, LOOP_NOTIFY=off makes no call (5e notify)'
    schedule = 'scheduled controls in the runner: stop and pause after a step (5f schedule)'
    t3       = 'loop-kit.ps1 accounts, sessions, cloud, schedule, scheduler, chat; owner-only ACLs on their machine files (5g t3)'
    tokens   = 'loop-kit.ps1 token create, list, revoke; owner-only tokens.json; a revoked token refused by a test server (5h tokens)'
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
function LogTail { if (Test-Path -LiteralPath loop/loop.log) { 'loop.log tail:'; Get-Content -LiteralPath loop/loop.log | Select-Object -Last 15 } else { 'no loop/loop.log' } }
function Skip { param([string]$Id, [string]$Why) [Console]::Out.WriteLine("SKIP  $Id - $Why") }

foreach ($f in 'install.ps1', 'run_loop.ps1', 'lib.ps1', 'start.ps1', 'new_program.ps1', 'detach.ps1', 'waitpid.ps1') {
    if (-not [System.IO.File]::Exists((Join-Path $Here $f))) { [Console]::Out.WriteLine("selftest: $f missing beside selftest.ps1"); exit 1 }
}
$Python = $null
foreach ($n in 'python3', 'python') {
    foreach ($c in @(Get-Command $n -CommandType Application -ErrorAction SilentlyContinue)) {
        if (-not $Python -and $c.Source -notmatch '\\WindowsApps\\') { $Python = $c.Source }
    }
}
if ($env:LOOP_PYTHON) { $Python = $env:LOOP_PYTHON }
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
    Skip '3c 3d 3e 3f 3h 3j 3k 3p 5a' 'run_loop/start/install outcomes: kit/win/tests/run.ps1 (bash parity included)'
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
    if ($k -match '^(LOOP_|SOFT_LIMIT$|ITERATION_TIMEOUT$|PAUSE_SECONDS$|MAX_ITERATIONS$|STALL_LIMIT$|LIMIT_|FABLE_FALLBACK_WAIT$|ENV_BACKOFF_MAX$|REPO_ROOT$|CLAUDE_CODE_|FAKE_)') {
        [Environment]::SetEnvironmentVariable($k, $null)
    }
}
$fixed = @{
    LOOP_CLAUDE_BIN = (Join-Path $T 'bin/fake_claude.py'); FAKE_LOG = (Join-Path $T 'fake.log'); PAUSE_SECONDS = '0'
    LOOP_POLICY = (Join-Path $T 'no-policy.json'); LOOP_CONFIG = (Join-Path $T 'no-config.env'); LOOP_KIT_HOME = (Join-Path $T 'kit-home')
    LOOP_SCHTASKS_FAKE = (Join-Path $T 'tasks'); LOOP_CRONTAB_BIN = (Join-Path $T 'no-crontab'); LOOP_TURN_BUDGET = '0'
    LOOP_BOOT_ID = 'selftest-boot'; LOOP_PYTHON = $Python; PYTHONDONTWRITEBYTECODE = '1'
}
foreach ($k in $fixed.Keys) { [Environment]::SetEnvironmentVariable($k, $fixed[$k]) }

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
        sid = re.search(r"(?m)^- \[ \] \*\*(\w+)\*\*", open(os.path.join("loop", "TASKS.md"), encoding="utf-8").read()).group(1)
        with open(os.path.join("loop", "PROGRESS.md"), "a", encoding="utf-8", newline="\n") as f:
            f.write("\n### %s \u2014 %s \u2014 2026-11-29 00:00 UTC\n- Why: stand-in handoff\n" % (sid, st))
        subprocess.run(["git", "add", "loop/PROGRESS.md"], stdout=DN, check=True)
        subprocess.run(["git", "commit", "-qm", "chore(loop): handoff"], stdout=DN, check=True)
    out("STEP_INCOMPLETE"); sys.exit(0)
p = os.path.join("loop", "TASKS.md")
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
# DetachRunner: loop/detach.ps1 runner <a run_loop.ps1 with this test's environment>. On Windows detach.ps1 starts
# through CIM (Win32_Process.Create), whose process gets the WMI service's environment, not ours: no
# LOOP_CLAUDE_BIN, FAKE_*, PAUSE_SECONDS or CI PATH. So the runner goes through envrun.ps1, which imports
# them from a KEY=value file first (same idea as loop/.state/start-env, which carries no FAKE_*).
function DetachRunner {
    $sb = [System.Text.StringBuilder]::new()
    foreach ($k in @([Environment]::GetEnvironmentVariables().Keys | Sort-Object)) {
        if ($k -cnotmatch '^(PATH|Path|LOOP_.*|FAKE_.*|STUB_.*|PAUSE_SECONDS|SOFT_LIMIT|ITERATION_TIMEOUT|MAX_ITERATIONS|STALL_LIMIT|PYTHONDONTWRITEBYTECODE|PYTHONUTF8)$') { continue }
        $v = [Environment]::GetEnvironmentVariable($k); if ($v -match "[`r`n]") { continue }
        [void]$sb.Append("$k=$v`n")
    }
    $ef = Join-Path $T 'runner-env'; [System.IO.File]::WriteAllText($ef, $sb.ToString())
    return (Invoke-KitScript loop/detach.ps1 runner $Pwsh -NoProfile -NonInteractive -File (Join-Path $T 'bin/envrun.ps1') $ef (Join-Path $PWD 'loop/run_loop.ps1'))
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
        $rules = [System.IO.File]::ReadAllText((Join-Path $App 'loop/RULES.md')) -replace '(?m)^.*PROJECT-SPECIFICS-PENDING.*\r?\n', ''
        [System.IO.File]::WriteAllText((Join-Path $App 'loop/RULES.md'), $rules); git commit -qm rules -- loop/RULES.md
    }
}
function Ticked { (@(Get-Content -LiteralPath 'loop/TASKS.md') -match '^- \[x\]').Count }
function IsClean { -not (git status --short) }
function WaitActive { param([bool]$Want) for ($i = 0; $i -lt 60; $i++) { if (((Lib (Join-Path $PWD 'loop') 'loop_runner_active') -eq 'True') -eq $Want) { return $true }; Start-Sleep -Milliseconds 500 }; return $false }
# the runner has started a step: a stop flag or a second runner that lands before the first step tests nothing (CI race)
function LogLines { if (Test-Path -LiteralPath loop/loop.log) { @(Get-Content -LiteralPath loop/loop.log).Count } else { 0 } }
function WaitIteration { param([int]$From) for ($i = 0; $i -lt 80; $i++) { if (@(Get-Content -LiteralPath loop/loop.log -ErrorAction SilentlyContinue | Select-Object -Skip $From | Where-Object { $_ -match '--- iteration ' }).Count) { return $true }; Start-Sleep -Milliseconds 250 }; return $false }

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
        (git -C $App ls-tree HEAD loop/run_loop.sh loop/status.py) -match '^100755 ' -and -not (git -C $App diff --cached --name-only) } {
        'ls-tree HEAD:'; git -C $App ls-tree HEAD loop/run_loop.sh loop/status.py; 'ls-files -s:'; git -C $App ls-files -s loop/run_loop.sh loop/status.py; 'staged:'; git -C $App diff --cached --name-status }
    Check '1 rules start with project specifics pending' { (Get-Content -Raw (Join-Path $App 'loop/RULES.md')) -match 'PROJECT-SPECIFICS-PENDING' }

    # 1b. controls.py, KIT_VERSION and the ps1 set installed and committed; overlay and queue folders ignored;
    # start.ps1 -Controls lists the keys with their source.
    Set-Location $App
    $vf = if ([System.IO.File]::Exists((Join-Path $Kit 'VERSION'))) { Join-Path $Kit 'VERSION' } else { Join-Path $Kit '../VERSION' }
    $kv = (Get-Content -Raw $vf).Trim()
    Check '1b install ships controls.py, KIT_VERSION and the ps1 runner, committed' {
        git ls-files --error-unmatch loop/controls.py loop/KIT_VERSION loop/run_loop.ps1 loop/lib.ps1 loop/start.ps1 *> $null
        ($LASTEXITCODE -eq 0) -and ((Get-Content -Raw loop/KIT_VERSION).Trim() -eq $kv) -and (IsClean)
    } {
        "VERSION '$kv' KIT_VERSION '$((Get-Content -Raw loop/KIT_VERSION -ErrorAction SilentlyContinue))'"; 'ls-files loop/:'; git ls-files loop/ | Select-Object -First 30
        'git status --short:'; git status --short; 'git diff --stat:'; git diff --stat }
    Check '1b install ships the agent adapters (loop/engine/agents/), committed, cli.py runs and leaves the tree clean' {
        git ls-files --error-unmatch loop/engine/agents/__init__.py loop/engine/agents/base.py loop/engine/agents/claude.py loop/engine/agents/cli.py loop/engine/agents/codex.py loop/engine/agents/gemini.py loop/engine/agents/custom.py loop/engine/fallback.py loop/engine/notify.py *> $null
        $ok = $LASTEXITCODE -eq 0
        $j = (& $Python loop/engine/agents/cli.py rung codex:gpt-6.2-sol-high --json | Out-String) | ConvertFrom-Json
        $ok -and ($j.agent -eq 'codex') -and ($j.model -eq 'gpt-6.2-sol') -and ($j.effort -eq 'high') -and (IsClean)
    } { 'git status --short:'; git status --short; git ls-files loop/engine }
    Check '1b install ignores the overlay and the queue folders' {
        git check-ignore -q loop/.state/controls.json; $a = $LASTEXITCODE; git check-ignore -q loop/queue/held/x.md; ($a -eq 0) -and ($LASTEXITCODE -eq 0)
    }
    $env:PAUSE_SECONDS = $null; $c = (Invoke-KitScript loop/start.ps1 -Controls).Out; $env:PAUSE_SECONDS = '0'
    Check '1b start.ps1 -Controls lists the keys with source default' { ($c -match '(?m)^MAX_ITERATIONS +default ') -and ($c -match '(?m)^PAUSE_SECONDS +default ') }

    # 4. platform segregation: same folder name, different paths -> different runners
    $B = Join-Path $T 'b/app'; NewRepo $B; [void](Invoke-KitScript (Join-Path $Here 'install.ps1') $B)
    $na = Lib (Join-Path $App 'loop') 'runner_name'; $nb = Lib (Join-Path $B 'loop') 'runner_name'
    Check "4 same folder name, different paths: different runner names ($na / $nb)" { $na -and $nb -and ($na -ne $nb) -and ($na -match '^loop-app-[0-9a-f]{6}$') }

    # 5cfg. kit 4.0 machine config: parsed, never run; the environment wins over the file
    $cfg = Join-Path $T 'config.env'; $pw = Join-Path $T 'pwned'
    [System.IO.File]::WriteAllText($cfg, "# comment`nLOOP_SELFTEST_A=`$(New-Item '$pw')`nLOOP_SELFTEST_B=`"file b`"`nLOOP_SELFTEST_C=file`n")
    $env:LOOP_CONFIG = $cfg; $env:LOOP_SELFTEST_C = 'env'
    $v = Lib (Join-Path $App 'loop') "(loop_config_get LOOP_SELFTEST_A) + '|' + (loop_config_get LOOP_SELFTEST_B) + '|' + (loop_config_get LOOP_SELFTEST_C) + '|' + (loop_config_get LOOP_SELFTEST_D dflt)"
    $env:LOOP_CONFIG = $fixed.LOOP_CONFIG; $env:LOOP_SELFTEST_C = $null
    Check "5cfg config values are read as text, quotes stripped, env wins, default last ($v)" { $v -ceq "`$(New-Item '$pw')|file b|env|dflt" }
    Check '5cfg nothing in the config file was run' { -not (Test-Path -LiteralPath $pw) }
  }
  'programs' {
    BaseRepo
    # 2. validation, S000 insertion, queueing, running, archive, push guard
    [System.IO.File]::WriteAllText((Join-Path $T 'bad.md'), "## Context loading`n- [ ] **S001** no verify clause`n")
    Check '2 new_program.ps1 rejects a step without Verify' { (Invoke-KitScript loop/new_program.ps1 bad (Join-Path $T 'bad.md') -NoStart).Code -ne 0 }
    Program alpha '- format: `- [ ] **S000** {rung:opus-medium} What to do. Verify: true`'; Program beta
    Check '2 new_program.ps1 installs the first program' { (Invoke-KitScript loop/new_program.ps1 alpha (Join-Path $T 'alpha.md') -NoStart).Code -eq 0 }
    Check '2 first program gets S000, even with a step-format example in its header' { (Get-Content loop/TASKS.md) -match '^- \[ \] \*\*S000\*\*' }
    Check '2 second program is queued' { (Invoke-KitScript loop/new_program.ps1 beta (Join-Path $T 'beta.md') -NoStart).Out -match 'queued' }
    $r = Invoke-KitScript loop/run_loop.ps1
    Check "2 runner exits 0 when everything is done (rc=$($r.Code))" { $r.Code -eq 0 }
    Check '2 both programs archived' { @(Get-ChildItem loop/archive -Directory).Count -eq 2 }
    Check '2 queued program started automatically' { (Get-Content -Raw loop/loop.log) -match 'started program beta' }
    Check '2 push was refused while the loop ran' { $l = Get-Content -Raw $env:FAKE_LOG; ($l -match 'push_rc=[1-9]') -and ($l -notmatch 'push_rc=0') }
    Check '2 push setting restored after the run' { -not (git config --get remote.origin.pushurl) }
    Check '2 working tree clean after the run' { IsClean }

  }
  'runner' {
    BaseRepo -Ready
    # 3. one runner per repo (exit 5), waitpid, escalation, safety cap, soft limit, graceful stop
    Program gamma; [void](Invoke-KitScript loop/new_program.ps1 gamma (Join-Path $T 'gamma.md') -NoStart)
    $n0 = LogLines
    $env:FAKE_SLEEP = '4'; [void](DetachRunner); $env:FAKE_SLEEP = $null
    [void](WaitActive $true); [void](WaitIteration $n0)
    Check '3 a second runner in the same repo is refused (exit 5)' { $script:ev = Invoke-KitScript loop/run_loop.ps1; $script:ev.Code -eq 5 } {
        "second runner rc=$($script:ev.Code) output:"; $script:ev.Out; "first runner active: $(Lib (Join-Path $PWD 'loop') 'loop_runner_active')"; LogTail; 'runner.log tail:'; Get-Content -LiteralPath loop/runner.log -ErrorAction SilentlyContinue | Select-Object -Last 10 }
    Check '3 waitpid.ps1 sees the runner finish' { (Invoke-KitScript loop/waitpid.ps1 runner 90).Code -eq 0 }
    Program esc; [void](Invoke-KitScript loop/new_program.ps1 esc (Join-Path $T 'esc.md') -NoStart)
    Set-Content -LiteralPath $env:FAKE_LOG -Value $null
    $env:FAKE_ONCE = Join-Path $T 'esc-once'; $r = Invoke-KitScript loop/run_loop.ps1; $env:FAKE_ONCE = $null
    Check "3 a handoff escalates the next attempt one rung, the program finishes (rc=$($r.Code))" {
        $m = @(Get-Content $env:FAKE_LOG | Where-Object { $_ })
        ($r.Code -eq 0) -and ((Get-Content -Raw loop/loop.log) -match 'not finished on \S+; next attempt escalates to') -and ($m.Count -ge 2) -and (($m[0] -replace 'push_rc=\d+ ') -ne ($m[1] -replace 'push_rc=\d+ '))
    }
    # kit 4.5: each attempt record says why it ended (`end`) and where the next attempt escalates (`escalate_to`)
    function ArchRows { param([string]$Name) $d = @(Get-ChildItem loop/archive -Directory -Filter "*-$Name")[0].FullName
        @(Get-Content (Join-Path $d 'metrics.jsonl') | Where-Object { $_ } | ForEach-Object { $_ | ConvertFrom-Json } | Where-Object { -not ($_.PSObject.Properties.Name -contains 'kind') -and $_.step -ceq 'S001' }) }
    Check '3 attempt end: S001 with no commit ends no-progress with its escalation target, then ticked' {
        $x = ArchRows esc; (($x.end -join ' ') -ceq 'no-progress ticked') -and $x[0].escalate_to -and -not ($x[1].PSObject.Properties.Name -contains 'escalate_to') } { ArchRows esc | ConvertTo-Json -Compress }
    Check '3 Live screen: no partial messages by default (LOOP_LIVE_PARTIAL=off) (4.5 S009e)' {
        $m = @(Get-Content $env:FAKE_LOG | Where-Object { $_ }); ($m.Count -ge 2) -and -not ($m -match 'partial=1') } { Get-Content $env:FAKE_LOG }
    Program esc2; [void](Invoke-KitScript loop/new_program.ps1 esc2 (Join-Path $T 'esc.md') -NoStart)
    Set-Content -LiteralPath $env:FAKE_LOG -Value $null
    $env:FAKE_ONCE = Join-Path $T 'esc2-once'; $env:FAKE_ONCE_STATUS = 'FAILED'; $env:LOOP_LIVE_PARTIAL = 'on'
    $r = Invoke-KitScript loop/run_loop.ps1; $env:FAKE_ONCE = $null; $env:FAKE_ONCE_STATUS = $null; $env:LOOP_LIVE_PARTIAL = $null
    Check '3 Live screen: LOOP_LIVE_PARTIAL=on adds --include-partial-messages to every attempt (4.5 S009e)' {
        $m = @(Get-Content $env:FAKE_LOG | Where-Object { $_ }); ($m.Count -ge 2) -and (@($m -match 'partial=1').Count -eq $m.Count) } { Get-Content $env:FAKE_LOG }
    Check "3 attempt end: S001 with a committed FAILED entry ends failed and escalates (rc=$($r.Code))" {
        $x = ArchRows esc2; ($r.Code -eq 0) -and (($x.outcome -join ' ') -ceq 'handoff done') -and (($x.end -join ' ') -ceq 'failed ticked') -and $x[0].escalate_to -and
        -not ($x[0].PSObject.Properties.Name -contains 'entry_status') } { ArchRows esc2 | ConvertTo-Json -Compress; LogTail }
  }
  'limits' {
    BaseRepo -Ready
    # 3. safety cap, soft limit
    Program slow; [void](Invoke-KitScript loop/new_program.ps1 slow (Join-Path $T 'slow.md') -NoStart)
    $env:LOOP_CLAUDE_BIN = Join-Path $T 'bin/slow_claude.py'; $env:ITERATION_TIMEOUT = '2s'; $env:STALL_LIMIT = '1'; $env:MAX_ITERATIONS = '2'
    [void](Invoke-KitScript loop/run_loop.ps1)
    $env:LOOP_CLAUDE_BIN = $fixed.LOOP_CLAUDE_BIN; $env:ITERATION_TIMEOUT = $null; $env:STALL_LIMIT = $null; $env:MAX_ITERATIONS = $null
    Check '3 a session over the safety cap is killed' { (Get-Content -Raw loop/loop.log) -match 'hit the 2s limit' }
    # leave the slow program behind: archive it by finishing its steps with the normal stand-in
    [void](Invoke-KitScript loop/run_loop.ps1)
    Check '3 the killed attempt ends safety-cap in its metrics record (kit 4.5 end)' {
        $d = @(Get-ChildItem loop/archive -Directory -Filter '*-slow')[0].FullName
        @(Get-Content (Join-Path $d 'metrics.jsonl') | Where-Object { $_ } | ForEach-Object { $_ | ConvertFrom-Json } | Where-Object { $_.outcome -ceq 'killed' -and $_.end -ceq 'safety-cap' }).Count -ge 1 }
    Program soft; [void](Invoke-KitScript loop/new_program.ps1 soft (Join-Path $T 'soft.md') -NoStart)
    $env:FAKE_SLEEP = '3'; $env:SOFT_LIMIT = '1s'; $env:ITERATION_TIMEOUT = '60s'
    $r = Invoke-KitScript loop/run_loop.ps1
    $env:FAKE_SLEEP = $null; $env:SOFT_LIMIT = $null; $env:ITERATION_TIMEOUT = $null
    $log = Get-Content -Raw loop/loop.log
    Check "3 a session past the soft limit is not killed and finishes (rc=$($r.Code))" { ($r.Code -eq 0) -and ($log -match 'still running after 1s; letting it finish') -and ($log -notmatch 'hit the 60s limit') }
    Check '3 every finished step logs progress with a percentage' { $log -match 'step done: S00[12] \[soft\] .* [0-9]+/[0-9]+ steps \([0-9]+%\)' }
  }
  'stop' {
    BaseRepo -Ready
    # 3. graceful stop
    Program halt; [void](Invoke-KitScript loop/new_program.ps1 halt (Join-Path $T 'halt.md') -NoStart)
    $n0 = LogLines
    # the step must outlast a fresh pwsh running start.ps1 -Stop (2-3 s on a busy machine), or the flag lands in step 2
    $env:FAKE_SLEEP = '8'; [void](DetachRunner); $env:FAKE_SLEEP = $null
    [void](WaitActive $true); [void](WaitIteration $n0)
    [void](Invoke-KitScript loop/start.ps1 -Stop)
    [void](Invoke-KitScript loop/waitpid.ps1 runner 90)
    Check '3 graceful stop finishes the current step, then stops' { ((Get-Content -Raw loop/loop.log) -match 'stop requested by stop flag: stopping after the finished step') -and ((Ticked) -eq 1) -and (IsClean) } {
        "ticked: $(Ticked)"; 'git status --short:'; git status --short; LogTail; 'runner.log tail:'; Get-Content -LiteralPath loop/runner.log -ErrorAction SilentlyContinue | Select-Object -Last 10 }

    # 3a. the stop flag persists until a hand-run start.ps1 clears it
    $SF = Join-Path (git rev-parse --absolute-git-dir) 'loop-stop'
    Check '3a the runner leaves the stop flag set' { Test-Path -LiteralPath $SF }
    $r = Invoke-KitScript loop/run_loop.ps1
    Check "3a a runner started with the flag set exits 7 before any worker runs (rc=$($r.Code))" { ($r.Code -eq 7) -and ((Ticked) -eq 1) -and (Test-Path -LiteralPath $SF) } {
        "ticked: $(Ticked) flag: $(Test-Path -LiteralPath $SF)"; 'runner output:'; $r.Out; LogTail }
    Check '3a start.ps1 -Status prints stop flag: set' { (Invoke-KitScript loop/start.ps1 -Status).Out -match '(?m)^stop flag: set\r?$' }
    Check '3a start.ps1 -Stop with no runner active says so' { ((Invoke-KitScript loop/start.ps1 -Stop).Out -match 'stop flag set: no runner active') -and (Test-Path -LiteralPath $SF) }
    $env:LOOP_FROM_WATCHDOG = '1'; $o = (Invoke-KitScript loop/start.ps1).Out; $env:LOOP_FROM_WATCHDOG = $null
    Check '3a start.ps1 from the watchdog keeps the flag and starts nothing' { ($o -match 'stop flag set') -and (Test-Path -LiteralPath $SF) -and ((Lib (Join-Path $PWD 'loop') 'loop_runner_active') -ne 'True') }
    $env:FAKE_SLEEP = '1'; $o = (Invoke-KitScript loop/start.ps1).Out; $env:FAKE_SLEEP = $null
    Check '3a start.ps1 clears the flag and starts a runner' { ($o -match 'loop started') -and -not (Test-Path -LiteralPath $SF) }
    [void](WaitActive $false)
    # start.ps1 hands its environment to the runner through loop/.state/start-env, which run_loop.ps1 reads first:
    # drop it so the hand-run runners below use this process's environment.
    Remove-Item -LiteralPath loop/.state/start-env -Force -ErrorAction SilentlyContinue
    Check '3a the started runner finishes the queued work' { -not ((Get-Content loop/TASKS.md -ErrorAction SilentlyContinue) -match '^- \[ \]') -and -not @(Get-ChildItem loop/queue -Filter *.md -File -ErrorAction SilentlyContinue).Count }

  }
  'detach' {
    BaseRepo -Ready
    # 3b. detach.ps1 records the real job; waitpid.ps1 124 while it runs; Note lines do not disturb the runner
    [void](Invoke-KitScript loop/detach.ps1 probe $Python -c 'import time; time.sleep(6)')
    $ppid_ = [int]((Get-Content -Raw loop/probe.pid).Trim() -split '\s+')[0]
    Check '3b detach.ps1 pid file names a running job' { $null -ne (Get-Process -Id $ppid_ -ErrorAction SilentlyContinue) }
    Check '3b waitpid.ps1 reports a still-running job with 124' { (Invoke-KitScript loop/waitpid.ps1 probe 1).Code -eq 124 }
    [System.IO.File]::WriteAllText((Join-Path $T 'notes.md'), "# Loop tasks - notes`n`n## Context loading`n- none`n- Note from S000: applies to all steps`n`n## T1`n`n- [ ] **S001** one. Verify: true`n  - Note from S000: do it differently`n- [ ] **S002** two. Verify: true`n")
    Check '3b new_program.ps1 accepts steps carrying Note lines' { (Invoke-KitScript loop/new_program.ps1 notes (Join-Path $T 'notes.md') -NoStart).Code -eq 0 }
    $r = Invoke-KitScript loop/run_loop.ps1
    Check "3b runner completes a program whose steps carry Note lines (rc=$($r.Code))" { $r.Code -eq 0 }
    Check '3b Note lines are kept in the archived program' { @(Get-ChildItem loop/archive -Directory -Filter '*-notes' | ForEach-Object { Get-Content -Raw (Join-Path $_.FullName 'TASKS.md') }) -match '  - Note from S000: do it differently' }

    # 5. metrics line per attempt and the status table on what the PowerShell runner wrote
    Check '5 one metrics line per attempt, archived with the program (program, step, rung, outcome)' {
        $mf = @(Get-ChildItem loop/archive -Directory -Filter '*-notes')[0].FullName
        $rows = @(Get-Content (Join-Path $mf 'metrics.jsonl') | Where-Object { $_ } | ForEach-Object { $_ | ConvertFrom-Json })
        $done = @($rows | Where-Object { $_.program -eq 'notes' -and $_.outcome -eq 'done' -and $_.rung -and $_.tokens_source -eq 'result' })
        ($rows.Count -eq $done.Count) -and ((@($done.step) -join ' ') -match 'S001 S002$')
    }
    Check '5 every metrics line the PowerShell runner wrote carries the reading and working fields (4.2 S044)' {
        $mf = @(Get-ChildItem loop/archive -Directory -Filter '*-notes')[0].FullName
        $rows = @(Get-Content (Join-Path $mf 'metrics.jsonl') | Where-Object { $_ } | ForEach-Object { $_ | ConvertFrom-Json })
        ($rows.Count -gt 0) -and (@($rows | Where-Object { $_.rw_source -in @('transcript', 'stream', 'none') -and ($_.PSObject.Properties.Name -contains 'read_secs') }).Count -eq $rows.Count)
    }
    Check "5 work view: each attempt's stream kept gzipped with a summary; the archive carries activity.json (committed) (4.5 S008)" {
        $mf = @(Get-ChildItem loop/archive -Directory -Filter '*-notes')[0].FullName
        $aj = Join-Path $mf 'activity.json'
        $okFiles = @('S001', 'S002' | Where-Object { (Test-Path "loop/.state/activity/notes/$_-a1.jsonl.gz") -and (Test-Path "loop/.state/activity/notes/$_-a1.json") }).Count -eq 2
        $sum = if (Test-Path 'loop/.state/activity/notes/S001-a1.json') { Get-Content -Raw 'loop/.state/activity/notes/S001-a1.json' | ConvertFrom-Json } else { $null }
        $arc = if (Test-Path $aj) { Get-Content -Raw $aj | ConvertFrom-Json } else { $null }
        $null = git ls-files --error-unmatch -- $aj 2>&1; $tracked = ($LASTEXITCODE -eq 0)
        $okFiles -and $sum -and ($sum.step -eq 'S001') -and ($sum.attempt -eq 1) -and ($sum.program -eq 'notes') -and $arc -and
            ($arc.program -eq 'notes') -and ((@($arc.attempts | ForEach-Object { $_.step }) -join ' ') -eq 'S001 S002') -and $tracked
    }
    Check '5 status.py prints the table for a ps1-run loop' { $s = & $Python -B loop/status.py 2>&1 | Out-String; ($LASTEXITCODE -eq 0) -and ($s -match '\|') }

  }
  'faults' {
    BaseRepo -Ready
    # 3g. claude missing: the runner refuses to start with a clear message
    $env:LOOP_CLAUDE_BIN = Join-Path $T 'bin/no-such-claude'
    Program miss; [void](Invoke-KitScript loop/new_program.ps1 miss (Join-Path $T 'miss.md') -NoStart)
    $r = Invoke-KitScript loop/run_loop.ps1
    $env:LOOP_CLAUDE_BIN = $fixed.LOOP_CLAUDE_BIN
    Check "3g a missing claude stops the runner with a message (rc=$($r.Code))" { ($r.Code -ne 0) -and ((Get-Content -Raw loop/loop.log) -match 'no-such-claude not found on PATH') }

  }
  'blocked' {
    # kit 4.2 (S011, FEATURES 14.2-14.4; the twins of selftest.sh section blocked): S001 faults (LOOP_ENV_FAULT, then a
    # failing probe), S002 after:S001, S003 independent. LOOP_BLOCK_AFTER=5s: S001 is blocked, its own file parked on
    # loop/parked/S001, S003 runs (skip ahead) before S001 and S002; the re-check after S003 unblocks S001 and its
    # parked file comes back. LOOP_BLOCK_AFTER=0: the 4.1 order and no engine state. A connection fault, a usage limit
    # and the step's own WAITING job never block it. Only S001 and S002: the loop waits on blocked S001 until its probe
    # passes. The connection check reads a fresh "ok" (or "down") from its cache: no test opens a real connection.
    BaseRepo -Ready
    # Stand-in: does LOOP_STEP_ID (else the first open step). S001 by BK_MODE: fault (default) = while BK_FLAG is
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
tp, pp = os.path.join("loop", "TASKS.md"), os.path.join("loop", "PROGRESS.md")
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]*)\*\*", open(tp, encoding="utf-8").read())
step = os.environ.get("LOOP_STEP_ID") or (m.group(1) if m else "-")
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
    if os.path.exists(os.path.join("loop", ".state", "resume-note")):
        shutil.copy(os.path.join("loop", ".state", "resume-note"), order + sfx + "note")
if step == "S001":
    mode = os.environ.get("BK_MODE") or "fault"
    if mode == "limit":
        if not os.path.exists(order + ".lim"):
            open(order + ".lim", "w").close(); out("You've hit your usage limit", True); sys.exit(1)
    elif mode == "waiting":
        if open(order).read().split().count("S001") <= int(os.environ["BK_WAIT_RUNS"]):
            time.sleep(2)
            note("\n### S001 — WAITING — now\n- Did: build running\n", "chore(loop): waiting S001"); out("STEP_WAITING S001"); sys.exit(0)
    else:
        if os.environ.get("BK_GATE") != "pass" and not os.path.exists(os.environ["BK_FLAG"]):
            open("s1-work.txt", "w").write("half work\n")
            note("\n### S001 — ENV_FAULT — now\n- Error: database down\n- Probe: `%s`\n" % os.environ["BK_PROBE"], "chore(loop): env fault S001")
            out("LOOP_ENV_FAULT"); sys.exit(0)
    save(".s1")
    if os.path.exists("s1-work.txt"):
        open(order + ".restored", "w").write(open("s1-work.txt").read()); git("add", "s1-work.txt")
if step == "S003" and os.environ.get("BK_RESOLVE"):
    subprocess.run([sys.executable, "-B", "loop/controls.py", "--loop-dir", "loop", "request", "resolve", "--step", "S001",
                    "--reason", "db is back", "--actor", "selftest", "--no-apply"], stdout=subprocess.DEVNULL)
if step == "S003":
    open(os.environ["BK_FLAG"], "w").close()
if step == "S003" and os.environ.get("BK_S3") == "incomplete":
    if not os.path.exists(order + ".s3inc"):
        open(order + ".s3inc", "w").close(); open("s3-work.txt", "w").write("s3 half\n"); time.sleep(2)
        note("\n### S003 — INCOMPLETE — now\n- Did: half\n", "chore(loop): handoff S003"); out("STEP_INCOMPLETE S003"); sys.exit(0)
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
    $env:LOOP_CLAUDE_BIN = Join-Path $T 'bin/bk_claude.py'
    $env:BK_ORDER = "$Tf/bk.order"; $env:BK_FLAG = "$Tf/bk.flag"; $env:ENV_BACKOFF_MAX = '1s'; $env:LOOP_CONN_MAX_AGE = '86400'
    function BkProg { # <slug> [2]: the 3-step program (2: only S001 and S002); s1-work.txt committed by an earlier case goes
        param([string]$Name, [int]$Steps = 3)
        $txt = "# Loop tasks - $Name`n`n## Context loading`n- none`n`n## T1`n`n- [ ] **S001** {rung:opus-high par} One. Verify: true`n- [ ] **S002** {rung:opus-high after:S001} Two. Verify: true`n"
        if ($Steps -eq 3) { $txt += "- [ ] **S003** {rung:opus-high par} Three. Verify: true`n" }
        [System.IO.File]::WriteAllText((Join-Path $T "$Name.md"), $txt)
        if (git ls-files s1-work.txt) { git rm -q s1-work.txt; git commit -qm 'rm s1-work' -- s1-work.txt | Out-Null }
        if (git ls-files s3-work.txt) { git rm -q s3-work.txt; git commit -qm 'rm s3-work' -- s3-work.txt | Out-Null }
        [void](Invoke-KitScript loop/new_program.ps1 $Name (Join-Path $T "$Name.md") -NoStart)
        Remove-Item -Path "$T/bk.order*", "$T/bk.flag", "$T/bk.pn", 'loop/.state/blocked.json', 'loop/.state/connection.json' -Force -ErrorAction SilentlyContinue
    }
    function BkConn { param([string]$Result = '"ok": true, "kind": "connection", "checks": []')
        [void][System.IO.Directory]::CreateDirectory((Join-Path $PWD 'loop/.state'))
        [System.IO.File]::WriteAllText((Join-Path $PWD 'loop/.state/connection.json'), "{`"at`": $([DateTimeOffset]::UtcNow.ToUnixTimeSeconds()), `"result`": {$Result}}`n")
    }
    function BkRun { # <env hashtable>: the runner in a fresh pwsh with these variables, at most 180 s; its exit code (-1 = killed)
        param([hashtable]$E)
        foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, [string]$E[$k]) }
        $p = Start-Process -FilePath $Pwsh -ArgumentList "-NoProfile -NonInteractive -File `"$(Join-Path $PWD 'loop/run_loop.ps1')`"" -RedirectStandardOutput (Join-Path $T 'bk.out') -NoNewWindow -PassThru
        $null = $p.Handle
        $code = if ($p.WaitForExit(180000)) { $p.ExitCode } else { try { $p.Kill($true) } catch { }; -1 }
        foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $null) }
        return $code
    }
    function BkLog { param([int]$From) @(Get-Content -LiteralPath loop/loop.log | Select-Object -Skip $From) }
    function BkOrder { param([string]$Sfx = '') if (Test-Path -LiteralPath "$T/bk.order$Sfx") { (@(Get-Content -LiteralPath "$T/bk.order$Sfx") -join ' ') } else { '' } }
    function BkArch { param([string]$Name) $d = @(Get-ChildItem loop/archive -Directory -Filter "*-$Name" -ErrorAction SilentlyContinue); if ($d.Count) { $d[0].FullName } else { Join-Path $PWD 'loop' } }
    function BkRows { param([string]$Name, [string]$Step) @(Get-Content (Join-Path (BkArch $Name) 'metrics.jsonl') -ErrorAction SilentlyContinue | Where-Object { $_ } | ForEach-Object { $_ | ConvertFrom-Json } | Where-Object { -not ($_.PSObject.Properties.Name -contains 'kind') -and $_.step -eq $Step }) }
    function BkHas { param($Rows, [string]$K) @($Rows | Where-Object { $_.PSObject.Properties.Name -contains $K -and "$($_.$K)" -eq '1' }).Count -gt 0 }
    function BkMatch { param([string[]]$L, [string]$Re) @($L | Where-Object { $_ -cmatch $Re }).Count }
    function BkFirst { param([string[]]$L, [string]$Re) for ($i = 0; $i -lt $L.Count; $i++) { if ($L[$i] -cmatch $Re) { return $i } }; return -1 }
    function BkSect { param([string[]]$L, [string]$From, [string]$To) # resume-note lines between the two headings
        $in = $false; @(foreach ($l in $L) { if ($l.StartsWith($To)) { $in = $false }; if ($in) { $l }; if ($l.StartsWith($From)) { $in = $true } }) }
    function BkBlockedEmpty { (Get-Content -Raw -LiteralPath loop/.state/blocked.json -ErrorAction SilentlyContinue) -match '"blocked": *\[\]' }

    # A: LOOP_BLOCK_AFTER=5s, the probe passes only once S003 has run
    BkProg bka; BkConn; $n0 = LogLines
    $rc = BkRun @{ LOOP_BLOCK_AFTER = '5s'; BK_PROBE = "test -f $Tf/bk.flag" }; $L = BkLog $n0
    Check "blocked: S003 runs before S001 and S002 (skip ahead), then S001, then S002 (rc=$rc)" { ($rc -eq 0) -and ((BkOrder) -ceq 'S001 S003 S001 S002') } { "order: $(BkOrder)"; $L }
    Check 'blocked: the log has blocked:, skip ahead: and unblocked: lines in that order' {
        $a = BkFirst $L "blocked: S001 $em probe: test -f .* exited 1; waited 1 min \(LOOP_BLOCK_AFTER=5s\); parked 1 files on loop/parked/S001$"
        $b = BkFirst $L '^\[[^]]*\] skip ahead: S003 \(S001 blocked; held up: S002\)$'
        $c = BkFirst $L "unblocked: S001 $em probe passed; runs next"
        ($a -ge 0) -and ($b -gt $a) -and ($c -gt $b) } { $L }
    Check "blocked: the parked attempt file comes back on S001's return, is committed with it, the branch goes" {
        ((Get-Content -Raw -LiteralPath "$T/bk.order.restored") -ceq "half work`n") -and (BkMatch $L "unpark: S001 $em restored 1 files from loop/parked/S001$") -and
        (BkMatch $L 'parked branch loop/parked/S001 removed \(step done\)$') -and -not (git branch --list 'loop/parked/S001') -and
        (@(git log --format=%s -- s1-work.txt) -ccontains 'feat: S001 [S001]') } { $L; git branch --list 'loop/*' }
    $pa = Join-Path (BkArch bka) 'PROGRESS.md'; $pl = @(Get-Content -LiteralPath $pa -ErrorAction SilentlyContinue); $subj = @(git log --format=%s)
    Check "blocked: UNBLOCKED entry committed; the returning attempt's metrics (returned, unparked); step done names S001 next, not S002" {
        (BkMatch $pl "^### S001 $em UNBLOCKED $em ") -and ($pl -ccontains '- Handoff: runs next; parked files come back first') -and ($subj -ccontains 'chore(loop): unblocked S001') -and
        (BkHas (BkRows bka S001) 'returned') -and (BkHas (BkRows bka S001) 'unparked') -and (BkMatch $L 'step done: S003 .*; next: S001$') -and -not (BkMatch $L 'waiting on blocked') } { BkRows bka S001 | ConvertTo-Json -Compress; $L }
    Check 'blocked: BLOCKED entry and owner-queue line committed by the runner' {
        $oq = Get-Content -Raw -LiteralPath loop/OWNER_QUEUE.md
        (BkMatch $pl "^### S001 $em BLOCKED $em ") -and ($pl -ccontains '- Parked: 1 files on branch loop/parked/S001 (s1-work.txt)') -and
        ($pl -ccontains '- Held up: S002 (they depend on it); next: S003 (skip ahead)') -and $oq.Contains("bka S001 blocked $md owner: fix probe: test -f") -and
        $oq.Contains('its work is on branch loop/parked/S001') -and ($subj -ccontains 'chore(loop): blocked S001') } { $pl; Get-Content -LiteralPath loop/OWNER_QUEUE.md }
    Check 'blocked: the skip-ahead worker got LOOP_STEP_ID and the prompt line; metrics and blocked.json' {
        ((BkOrder '.skip') -ceq 'S003') -and (BkHas (BkRows bka S003) 'skip_ahead') -and (BkBlockedEmpty) } { "skip: $(BkOrder '.skip')"; BkRows bka S003 | ConvertTo-Json -Compress; Get-Content -LiteralPath loop/.state/blocked.json }
    Check 'blocked: working tree clean after the run' { IsClean } { git status --short }

    # B: LOOP_BLOCK_AFTER=0: 4.1 - S001 waits on its probe (passes on the 3rd run), no engine call, no new lines
    BkProg bkb; $n0 = LogLines
    $rc = BkRun @{ LOOP_BLOCK_AFTER = '0'; BK_PROBE = "`"$PyF`" `"$Tf/bin/bk_probe.py`" `"$Tf/bk.pn`" `"$Tf/bk.flag`" 3" }; $L = BkLog $n0
    Check "blocked off (0): the 4.1 order S001 S001 S002 S003, probe waits, no blocked/skip/connection lines (rc=$rc)" {
        ($rc -eq 0) -and ((BkOrder) -ceq 'S001 S001 S002 S003') -and ((BkMatch $L 'environment fault \(probe') -eq 2) -and
        -not (BkMatch $L 'blocked:|skip ahead|unblocked|connection:|same fault') -and -not (Test-Path loop/.state/blocked.json) -and
        -not (Test-Path loop/.state/connection.json) -and -not (Test-Path -LiteralPath "$T/bk.order.skip") } { "order: $(BkOrder)"; $L }

    # W: S001 and S002 only: S001 is blocked, nothing is ready, the loop waits on it (re-checks with back-off) until the
    # probe passes, then S001 (its parked file back) and S002 run
    BkProg bkw 2; BkConn; $n0 = LogLines; $bj = (Join-Path $PWD 'loop/.state/blocked.json') -replace '\\', '/'
    $rc = BkRun @{ LOOP_BLOCK_AFTER = '5s'; BK_PROBE = "`"$PyF`" `"$Tf/bin/bk_wprobe.py`" `"$bj`" `"$Tf/bk.flag`"" }; $L = BkLog $n0
    Check "waiting on blocked: order S001 S001 S002; wait, failed re-check, unblock and unpark lines (rc=$rc)" {
        ($rc -eq 0) -and ((BkOrder) -ceq 'S001 S001 S002') -and (BkMatch $L 'waiting on blocked: S001 \(held up: 1\); next check in 1 min \(until [0-9]{2}:[0-9]{2} UTC\)$') -and
        (BkMatch $L "blocked check: S001 $em still failing \(probe .*bk_wprobe\.py.* exited 1\)$") -and (BkMatch $L "unblocked: S001 $em probe passed; runs next$") -and
        (BkMatch $L "unpark: S001 $em restored 1 files") -and ((Get-Content -Raw -LiteralPath "$T/bk.order.restored") -ceq "half work`n") -and -not (Test-Path loop/.state/wait) } { "order: $(BkOrder)"; $L }
    Check 'waiting on blocked: owner-queue line once, committed; the program waited (not archived) until S001 was done' {
        $q = "the loop waits on blocked steps $md bkw S001 $md owner: fix them, then retry now or mark resolved, or defer them $md meanwhile: nothing runs; held up: 1 steps"
        (@(Get-Content -LiteralPath loop/OWNER_QUEUE.md | Where-Object { $_.Contains($q) }).Count -eq 1) -and (@(git log --format=%s) -ccontains 'chore(loop): waiting on blocked S001') -and
        ((BkFirst $L 'unblocked: S001') -ge 0) -and ((BkFirst $L 'unblocked: S001') -lt (BkFirst $L 'archived')) -and (IsClean) } { Get-Content -LiteralPath loop/OWNER_QUEUE.md; $L; git status --short }

    # C: the connection is down: the clock does not run, S001 is never blocked (no skip); 4.1 order once the probe passes
    # (on its 8th run: the waits add up to more than LOOP_BLOCK_AFTER)
    BkProg bkc; BkConn '"ok": false, "kind": "connection", "checks": [{"host": "api.example.test", "check": "dns", "ok": false, "ms": 0, "error": "no route"}]'
    $n0 = LogLines
    $rc = BkRun @{ LOOP_BLOCK_AFTER = '5s'; BK_PROBE = "`"$PyF`" `"$Tf/bin/bk_probe.py`" `"$Tf/bk.pn`" `"$Tf/bk.flag`" 8" }; $L = BkLog $n0
    Check "connection down: no block, no skip; S001 S001 S002 S003; one connection: down line (rc=$rc)" {
        ($rc -eq 0) -and ((BkOrder) -ceq 'S001 S001 S002 S003') -and ((BkMatch $L 'connection: down \(api\.example\.test dns: no route\); the loop waits, no step is blocked') -eq 1) -and
        -not (BkMatch $L 'blocked:|skip ahead|unblocked') } { "order: $(BkOrder)"; $L }

    # L: a usage limit wait (6 s here) is longer than LOOP_BLOCK_AFTER and never blocks
    BkProg bkl; BkConn; $n0 = LogLines
    $rc = BkRun @{ LOOP_BLOCK_AFTER = '5s'; BK_MODE = 'limit'; LIMIT_FALLBACK_WAIT = '6s' }; $L = BkLog $n0
    Check "usage limit: no block, no skip; S001 S001 S002 S003 (rc=$rc)" {
        ($rc -eq 0) -and ((BkOrder) -ceq 'S001 S001 S002 S003') -and (BkMatch $L 'account usage limit reached') -and -not (BkMatch $L 'blocked:|skip ahead|unblocked') } { "order: $(BkOrder)"; $L }
    Check 'usage limit: the attempt records end limit, then ticked (kit 4.5 end)' { ((BkRows bkl S001).end -join ' ') -ceq 'limit ticked' } { BkRows bkl S001 | ConvertTo-Json -Compress }

    # J: the step's own WAITING job for longer than LOOP_BLOCK_AFTER: it is progressing, never blocked
    BkProg bkj; BkConn; $n0 = LogLines
    $rc = BkRun @{ LOOP_BLOCK_AFTER = '5s'; BK_MODE = 'waiting'; BK_WAIT_RUNS = '4' }; $L = BkLog $n0
    Check "own WAITING job: no block, no skip; S001 until done, then S002 S003 (rc=$rc)" {
        ($rc -eq 0) -and ((BkOrder) -ceq 'S001 S001 S001 S001 S001 S002 S003') -and -not (BkMatch $L 'blocked:|skip ahead|unblocked') } { "order: $(BkOrder)"; $L }

    # Z: LOOP_BLOCK_AFTER set to 0 while S001 is blocked: it is unblocked at once and the 4.1 order runs
    BkProg bkz
    & $Python -B loop/engine/blocked.py mark --step S001 --kind owner --reason 'set aside' --state loop/.state/blocked.json --program bkz | Out-Null
    $n0 = LogLines
    $rc = BkRun @{ LOOP_BLOCK_AFTER = '0'; BK_GATE = 'pass' }; $L = BkLog $n0
    Check "LOOP_BLOCK_AFTER=0 with a blocked step: unblocked (LOOP_BLOCK_AFTER=0), then S001 S002 S003 (rc=$rc)" {
        ($rc -eq 0) -and ((BkOrder) -ceq 'S001 S002 S003') -and (BkMatch $L "unblocked: S001 $em LOOP_BLOCK_AFTER=0; runs next$") -and (BkBlockedEmpty) } { "order: $(BkOrder)"; $L }

    # H (S013a/S013b): S003 (skip ahead) ends INCOMPLETE with a new file while S001 is blocked; S001's probe then passes:
    # S003's half-work is set aside on loop/parked/S003 (kind switch), S001 starts on a clean tree with nothing "dirty
    # before the step", S003 later gets its file back. Metrics: env_fault rows carry fault_scope and block_secs (none at 0, case B).
    BkProg bkh; BkConn; $n0 = LogLines
    $rc = BkRun @{ LOOP_BLOCK_AFTER = '5s'; BK_PROBE = "test -f $Tf/bk.flag"; BK_S3 = 'incomplete' }; $L = BkLog $n0
    Check "switch: order S001 S003 S001 S002 S003; S003's half-work set aside before S001 runs (rc=$rc)" {
        $u = BkFirst $L "unblocked: S001 $em "; $s = BkFirst $L "set aside: S003 $em 1 files parked on loop/parked/S003 \(S001 runs first\)$"; $p = BkFirst $L "unpark: S001 $em "
        ($rc -eq 0) -and ((BkOrder) -ceq 'S001 S003 S001 S002 S003') -and ($u -ge 0) -and ($s -gt $u) -and ($p -gt $s) } { "order: $(BkOrder)"; $L }
    Check 'switch: S001 starts with only its own restored file; nothing dirty before the step' {
        $nt = @(Get-Content -LiteralPath "$T/bk.order.s1note" -ErrorAction SilentlyContinue)
        ((BkOrder '.s1tree') -ceq '?? s1-work.txt') -and ($nt.Count -gt 0) -and (@(BkSect $nt 'dirty before the step' 'dirty now').Count -eq 0) -and
        (@(BkSect $nt 'attempt files' 'foreign') -ccontains '?? s1-work.txt') } { "tree: $(BkOrder '.s1tree')"; Get-Content -LiteralPath "$T/bk.order.s1note" -ErrorAction SilentlyContinue }
    Check 'switch: S003 gets its file back (resume note says why), commits it; branch removed' {
        $nt = @(Get-Content -LiteralPath "$T/bk.order.s3note" -ErrorAction SilentlyContinue)
        ("$(Get-Content -Raw -LiteralPath "$T/bk.order.s3restored" -ErrorAction SilentlyContinue)".TrimEnd() -ceq 's3 half') -and ((BkOrder '.s3tree') -ceq '?? s3-work.txt') -and
        ($nt -ccontains 'reason=parked work restored from loop/parked/S003 (the step was set aside: switch: set aside: S001 runs first)') -and
        (@(BkSect $nt 'dirty before the step' 'dirty now').Count -eq 0) -and (BkMatch $L "unpark: S003 $em restored 1 files from loop/parked/S003$") -and
        (@(git log --format=%s -- s3-work.txt) -ccontains 'feat: S003 [S003]') -and -not (git branch --list 'loop/parked/S003') } { $L; Get-Content -LiteralPath "$T/bk.order.s3note" -ErrorAction SilentlyContinue }
    Check 'env_fault rows: fault_scope=step and block_secs at 5s; neither at LOOP_BLOCK_AFTER=0' {
        $h = @(BkRows bkh S001 | Where-Object { "$($_.outcome)" -ceq 'env_fault' }); $b = @(BkRows bkb S001 | Where-Object { "$($_.outcome)" -ceq 'env_fault' })
        (@($h | Where-Object { "$($_.fault_scope)" -ceq 'step' -and "$($_.block_secs)" -match '^[1-9][0-9]*$' }).Count -ge 1) -and ($b.Count -ge 1) -and
        -not ("$(Get-Content -Raw -LiteralPath (Join-Path (BkArch bkb) 'metrics.jsonl') -ErrorAction SilentlyContinue)" -match 'fault_scope|block_secs') } { BkRows bkh S001 | ConvertTo-Json -Compress; BkRows bkb S001 | ConvertTo-Json -Compress }

    # O (S016, 14.7): the owner's skip of S001 (queued before the start) sets it aside at once (kind owner, nothing to
    # park), S003 runs (skip ahead); S003 queues the owner's resolve of S001, which the runner applies next: S001, S002.
    BkProg bko; BkConn; $n0 = LogLines
    $bkOld = $env:LOOP_BLOCK_AFTER; $env:LOOP_BLOCK_AFTER = '5m'   # an earlier case's 0 would refuse the skip
    & $Python -B loop/controls.py --loop-dir loop request skip --step S001 --reason 'needs the owner' --actor selftest --no-apply *> "$T/bko.req"
    $env:LOOP_BLOCK_AFTER = $bkOld
    $rc = BkRun @{ LOOP_BLOCK_AFTER = '5m'; BK_GATE = 'pass'; BK_RESOLVE = '1' }; $L = BkLog $n0
    Check "owner skip + resolve: S003 S001 S002; blocked (owner), skip ahead, unblocked (owner resolved) in order (rc=$rc)" {
        $b = BkFirst $L "blocked: S001 $em owner: needs the owner; set aside by selftest \(skip\); nothing to park$"; $k = BkFirst $L 'skip ahead: S003 \(S001 blocked; held up: S002\)'; $u = BkFirst $L "unblocked: S001 $em owner resolved: db is back; runs next$"
        ($rc -eq 0) -and ((BkOrder) -ceq 'S003 S001 S002') -and ($b -ge 0) -and ($k -gt $b) -and ($u -gt $k) } { "order: $(BkOrder)"; Get-Content -LiteralPath "$T/bko.req" -ErrorAction SilentlyContinue; $L }
    Check 'owner skip + resolve: BLOCKED (owner) and UNBLOCKED entries committed, audit lines applied, tree clean' {
        $pg = @(Get-Content -LiteralPath (Join-Path (BkArch bko) 'PROGRESS.md') -ErrorAction SilentlyContinue)
        ($pg -ccontains '- Did: owner set the step aside (skip, by selftest): needs the owner') -and ($pg -ccontains '- Did: owner resolved: db is back') -and
        (@(Get-Content -LiteralPath loop/.state/controls.log | Where-Object { $_ -match '"kind": "apply"' }).Count -ge 2) -and
        -not (Test-Path -LiteralPath loop/.state/problem-actions) -and -not (git status --short) } { $pg; $L }

    # P (S013c/S013d, 14.5 LOOP_PARALLEL > 1): S001 par faults in its worktree (half-work s1-work.txt, ENV_FAULT handoff with a
    # probe that passes once S003 is done), S002 after:S001, S003 par waits until blocked.json lists S001 (no wall-clock gate).
    # S001's clock runs during the dispatch hold; at 5 s it is blocked with no parking (worktree and branch loop/S001 kept),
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
step, order, main, flag = os.environ["LOOP_STEP_ID"], os.environ["BK_ORDER"], os.environ["BK_MAIN"], os.environ["BK_FLAG"]
open(order, "a").write(step + "\n")
wt = os.path.join(main, "loop", ".worktrees", step)
open(order + ".cwd", "a").write("%s %s\n" % (step, "wt" if os.path.isdir(wt) and os.path.samefile(os.getcwd(), wt) else os.getcwd()))
hd = os.path.join("loop", ".state", "handoff"); os.makedirs(hd, exist_ok=True)
def handoff(text):
    with open(os.path.join(hd, step + ".md"), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
if step == "S001" and not os.path.exists(flag):
    open("s1-work.txt", "w").write("half work\n")
    handoff("status: ENV_FAULT\nmarker: LOOP_ENV_FAULT\n--- progress\n### S001 \u2014 ENV_FAULT \u2014 now\n- Error: database down\n- Probe: `test -f %s`\n--- probe\ntest -f %s\n" % (flag, flag))
    out("LOOP_ENV_FAULT"); sys.exit(0)
if step == "S003":
    bj = os.path.join(main, "loop", ".state", "blocked.json")
    for _ in range(240):
        try:
            if any(b.get("step") == "S001" for b in json.load(open(bj)).get("blocked") or []):
                break
        except Exception:
            pass
        time.sleep(0.5)
    if os.path.exists(bj):
        shutil.copy(bj, order + ".bj")
    if os.path.isdir(os.path.join(main, "loop", ".worktrees", "S001")) and \
            subprocess.run(["git", "-C", main, "show-ref", "--verify", "--quiet", "refs/heads/loop/S001"]).returncode == 0:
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
    $rc = BkRun @{ LOOP_PARALLEL = '2'; LOOP_BLOCK_AFTER = '5s'; BK_MAIN = (Get-Location).Path; LOOP_CLAUDE_BIN = (Join-Path $T 'bin/bkpar_claude.py') }; $L = BkLog $n0
    Check "parallel blocked: S001 and S003 run, S001 is blocked (work kept in its worktree), returns first, then S002 (rc=$rc)" {
        $seq = @(foreach ($x in $L) { if ($x -cmatch "^\[[^]]*\] (dispatch: S00[12]|blocked: S001 $em|step done: S003|unblocked: S001 $em)") { $Matches[1] -replace " $em$", '' } }) -join ','
        ($rc -eq 0) -and ((BkOrder) -cmatch '^(S001 S003|S003 S001) S001 S002$') -and
        (BkMatch $L "blocked: S001 $em worker: worker reported LOOP_ENV_FAULT, see the handoff; waited 1 min \(LOOP_BLOCK_AFTER=5s\); work kept in worktree loop/\.worktrees/S001$") -and
        (BkMatch $L "unblocked: S001 $em probe passed; runs next$") -and ($seq -ceq 'dispatch: S001,blocked: S001,step done: S003,unblocked: S001,dispatch: S001,dispatch: S002') } { "order: $(BkOrder)"; $L }
    Check 'parallel blocked: no parking; worktree and branch loop/S001 kept while blocked (blocked.json names it); S001 ran again in it with its half-work' {
        $bj = "$(Get-Content -Raw -LiteralPath "$T/bk.order.bj" -ErrorAction SilentlyContinue)"
        (Test-Path -LiteralPath "$T/bk.order.kept") -and ($bj -match '"worktree": *"loop/\.worktrees/S001"') -and -not ($bj -match '"ref"') -and
        ("$(Get-Content -Raw -LiteralPath "$T/bk.order.restored" -ErrorAction SilentlyContinue)".TrimEnd() -ceq 'half work') -and
        (@(Get-Content -LiteralPath "$T/bk.order.cwd" | Where-Object { $_ -ceq 'S001 wt' }).Count -eq 2) -and -not (git for-each-ref refs/heads/loop/parked/) -and
        (@(git log --format=%s -- s1-work.txt) -ccontains 'feat: S001 [S001]') } { $bj; Get-Content -LiteralPath "$T/bk.order.cwd" -ErrorAction SilentlyContinue; $L }
    Check 'parallel blocked: BLOCKED entry, owner-queue line, runner commit; metrics (fault_scope, returned); worktrees gone, tree clean' {
        $pl = @(Get-Content -LiteralPath (Join-Path (BkArch bkp) 'PROGRESS.md') -ErrorAction SilentlyContinue); $subj = @(git log --format=%s); $rs = @(BkRows bkp S001)
        (BkMatch $pl "^### S001 $em BLOCKED $em ") -and ($pl -ccontains '- Parked: work kept in worktree loop/.worktrees/S001 (branch loop/S001)') -and
        (Get-Content -Raw -LiteralPath loop/OWNER_QUEUE.md).Contains("bkp S001 blocked $md owner: fix worker: worker reported LOOP_ENV_FAULT, see the handoff, then retry now") -and
        ($subj -ccontains 'chore(loop): blocked S001') -and ($subj -ccontains 'chore(loop): unblocked S001') -and
        (@($rs | Where-Object { "$($_.outcome)" -ceq 'env_fault' -and "$($_.fault_scope)" -ceq 'step' }).Count -ge 1) -and
        (BkHas @($rs | Where-Object { "$($_.outcome)" -ceq 'done' }) 'returned') -and -not (Test-Path -LiteralPath loop/.worktrees/S001) -and
        -not (git branch --list 'loop/S001') -and (IsClean) } { $pl; $rs | ConvertTo-Json -Compress; git status --short }
    Check 'blocked: working tree clean after every case' { IsClean } { git status --short }
    $env:LOOP_CLAUDE_BIN = $fixed.LOOP_CLAUDE_BIN
    foreach ($k in 'BK_ORDER', 'BK_FLAG', 'ENV_BACKOFF_MAX', 'LOOP_CONN_MAX_AGE') { [Environment]::SetEnvironmentVariable($k, $null) }
  }
  'skipahead' {
    # kit 4.2 (S012, FEATURES 14.2-14.5; the twin of selftest.sh section skipahead): skip-ahead end to end on a 6-step
    # program. S001 (top of a diamond S001 -> S002, S003 -> S004) faults with a probe that passes only once S006 has run;
    # S005 -> S006 is an independent branch. LOOP_BLOCK_AFTER=5s: S001 is blocked and its two attempt files parked, S005
    # and S006 run (skip ahead), the re-check after S006 unblocks S001, its files come back, then S002, S003, S004. An
    # owner's dirty tracked file and untracked file never move. A recording stand-in for loop/engine/notify.py.
    BaseRepo -Ready
    [System.IO.File]::WriteAllText((Join-Path $PWD 'app.txt'), "app v1`n"); [System.IO.File]::WriteAllText((Join-Path $PWD 'notes.txt'), "notes v1`n")
    git add app.txt notes.txt; git commit -qm app -- app.txt notes.txt | Out-Null
    $txt = "# Loop tasks - sad`n`n## Context loading`n- none`n`n## T1`n`n- [ ] **S001** {rung:opus-high par} Top. Verify: true`n- [ ] **S002** {rung:opus-high after:S001} Left. Verify: true`n" +
        "- [ ] **S003** {rung:opus-high after:S001} Right. Verify: true`n- [ ] **S004** {rung:opus-high after:S002,S003} Bottom. Verify: true`n" +
        "- [ ] **S005** {rung:opus-high par} Branch. Verify: true`n- [ ] **S006** {rung:opus-high after:S005} Branch end. Verify: true`n"
    [System.IO.File]::WriteAllText((Join-Path $T 'sad.md'), $txt)
    [void](Invoke-KitScript loop/new_program.ps1 sad (Join-Path $T 'sad.md') -NoStart)
    # Stand-in (prompt on stdin): does LOOP_STEP_ID. S001 while SA_FLAG is missing: writes s1-work.txt and changes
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
tp, pp = os.path.join("loop", "TASKS.md"), os.path.join("loop", "PROGRESS.md")
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]*)\*\*", open(tp, encoding="utf-8").read())
step = os.environ.get("LOOP_STEP_ID") or (m.group(1) if m else "-")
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
        git("add", pp); git("commit", "-qm", "chore(loop): env fault S001", "--", pp)
        out("LOOP_ENV_FAULT"); sys.exit(0)
    open(sa + ".restored", "w").write(open("s1-work.txt").read() + open("app.txt").read())
    capture(sa + ".st1", "git", "status", "--short"); files = ["s1-work.txt", "app.txt"]; git("add", *files)
if step == "S005":
    capture(sa + ".st5", "git", "status", "--short"); shutil.copy(os.path.join("loop", ".state", "blocked.json"), sa + ".bj")
    capture(sa + ".pl", sys.executable, "-B", os.path.join("loop", "engine", "parking.py"), "list", "--json")
    capture(sa + ".pd", "git", "diff", "--name-only", "loop/parked/S001^", "loop/parked/S001")
    capture(sa + ".pk", "git", "show", "loop/parked/S001:s1-work.txt", "loop/parked/S001:app.txt")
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
    assert p["ref"] == "loop/parked/S001" and sorted(p["files"]) == ["app.txt", "s1-work.txt"], p
    assert b["since"] >= b["clock_started"] and b["waited"] >= 5, b
elif mode == "end":  # blocked.json after the run
    d = json.load(open(path, encoding="utf-8"))
    assert d["blocked"] == [] and d["clocks"] == {} and d["history"]["S001"]["blocks"] == 1, d
elif mode == "pl":  # parking.py list --json while S005 ran
    rows = json.load(open(path, encoding="utf-8"))["parked"]
    assert [(r["branch"], sorted(r["files"]), r["state"]) for r in rows] == [("loop/parked/S001", ["app.txt", "s1-work.txt"], "parked")], rows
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
    $nf = Join-Path $PWD 'loop/engine/notify.py'; $keep = [System.IO.File]::ReadAllText($nf)
    "import os, sys`nwith open(os.environ[`"SA_NOTIFY`"], `"a`") as f:`n    f.write(`" `".join(sys.argv[1:]) + `"\n`")`n" | Set-Content -LiteralPath $nf -Encoding utf8NoBOM -NoNewline
    $calls = Join-Path $T 'sa.notify'; [System.IO.File]::WriteAllText($calls, '')
    [void][System.IO.Directory]::CreateDirectory((Join-Path $PWD 'loop/.state'))
    [System.IO.File]::WriteAllText((Join-Path $PWD 'loop/.state/connection.json'), "{`"at`": $([DateTimeOffset]::UtcNow.ToUnixTimeSeconds()), `"result`": {`"ok`": true, `"kind`": `"connection`", `"checks`": []}}`n")
    $n0 = LogLines
    $E = @{ SA = "$Tf/sa.order"; SA_FLAG = "$Tf/sa.flag"; SA_PROBE = "test -f $Tf/sa.flag"; SA_NOTIFY = $calls; LOOP_CLAUDE_BIN = (Join-Path $T 'bin/sa_claude.py')
        ENV_BACKOFF_MAX = '1s'; LOOP_CONN_MAX_AGE = '86400'; LOOP_BLOCK_AFTER = '5s'; LOOP_NOTIFY = 'on' }
    foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, [string]$E[$k]) }
    $p = Start-Process -FilePath $Pwsh -ArgumentList "-NoProfile -NonInteractive -File `"$(Join-Path $PWD 'loop/run_loop.ps1')`"" -RedirectStandardOutput (Join-Path $T 'sa.out') -NoNewWindow -PassThru
    $null = $p.Handle
    $rc = if ($p.WaitForExit(240000)) { $p.ExitCode } else { try { $p.Kill($true) } catch { }; -1 }
    $L = @(Get-Content -LiteralPath loop/loop.log | Select-Object -Skip $n0)
    for ($i = 0; $i -lt 50; $i++) { if ((Get-Content -Raw -LiteralPath $calls) -match '--event unblocked') { break }; Start-Sleep -Milliseconds 200 }
    foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $null) }
    $env:LOOP_CLAUDE_BIN = $fixed.LOOP_CLAUDE_BIN
    [System.IO.File]::WriteAllText($nf, $keep)
    $d = @(Get-ChildItem loop/archive -Directory -Filter '*-sad' -ErrorAction SilentlyContinue); $A = if ($d.Count) { $d[0].FullName } else { Join-Path $PWD 'loop' }
    Check "skip ahead: order S001 S005 S006 S001 S002 S003 S004; S005 and S006 got the skip-ahead prompt (rc=$rc)" {
        ($rc -eq 0) -and ((SaText '') -ceq 'S001 S005 S006 S001 S002 S003 S004') -and ((SaText '.skip') -ceq 'S005 S006') } { "order: $(SaText ''); skip: $(SaText '.skip')"; $L }
    Check 'skip ahead: log lines blocked, skip ahead S005, failed re-check (after S005; one before it is optional, timing), skip ahead S006, unblocked, unpark, branch removed, in order' {
        $keys = @($L | ForEach-Object { if ($_ -cmatch "^\[[^]]*\] (blocked: S001 $em|skip ahead: S00[56]|blocked check: S001|unblocked: S001|unpark: S001|parked branch loop/parked/S001)") { $Matches[1] } })
        $o = ($keys -join '|') -replace "^blocked: S001 $em\|blocked check: S001\|", "blocked: S001 $em|"
        ($o -ceq "blocked: S001 $em|skip ahead: S005|blocked check: S001|skip ahead: S006|unblocked: S001|unpark: S001|parked branch loop/parked/S001") -and
        (@($L | Where-Object { $_ -cmatch "blocked: S001 $em probe: test -f .* exited 1; waited 1 min \(LOOP_BLOCK_AFTER=5s\); parked 2 files on loop/parked/S001$" }).Count -eq 1) -and
        (@($L | Where-Object { $_ -cmatch 'skip ahead: S005 \(S001 blocked; held up: S002, S003, S004\)$' }).Count -eq 1) -and
        (@($L | Where-Object { $_ -cmatch 'skip ahead: S006 \(S001 blocked; held up: S002, S003, S004\)$' }).Count -eq 1) -and
        (@($L | Where-Object { $_ -cmatch "blocked check: S001 $em still failing \(probe test -f .* exited 1\)$" }).Count -ge 1) -and
        (@($L | Where-Object { $_ -cmatch "unblocked: S001 $em probe passed; runs next$" }).Count -eq 1) -and
        (@($L | Where-Object { $_ -cmatch "unpark: S001 $em restored 2 files from loop/parked/S001$" }).Count -eq 1) -and
        (@($L | Where-Object { $_ -cmatch 'parked branch loop/parked/S001 removed \(step done\)$' }).Count -eq 1) -and
        -not @($L | Where-Object { $_ -cmatch 'waiting on blocked|park failed|unpark conflict|same fault' }).Count } { $L | Where-Object { $_ -match 'blocked|skip ahead|unpark|parked branch' } }
    Check 'skip ahead: while S005 ran, loop/parked/S001 held exactly the 2 attempt files, they were gone from the tree, blocked.json had S001' {
        (SaPy @('pl', "$T/sa.order.pl")) -and ((@(Get-Content -LiteralPath "$T/sa.order.pd" | Sort-Object) -join ' ') -ceq 'app.txt s1-work.txt') -and
        ((SaText '.pk') -ceq 'half work app v2') -and -not ((Get-Content -Raw -LiteralPath "$T/sa.order.st5") -match 's1-work.txt|app.txt') -and
        (SaPy @('bj', "$T/sa.order.bj", "$Tf/sa.flag")) } { $script:SaErr; Get-Content -LiteralPath "$T/sa.order.bj", "$T/sa.order.pl", "$T/sa.order.st5" -ErrorAction SilentlyContinue }
    Check "skip ahead: S001's parked files came back on its return and are committed with it; the branch is gone; blocked.json is empty" {
        $c = git log --format=%h --grep='^feat: S001 \[S001\]$'
        ((SaText '.restored') -ceq 'half work app v2') -and (@(Get-Content -LiteralPath "$T/sa.order.st1") -ccontains ' M app.txt') -and (@(Get-Content -LiteralPath "$T/sa.order.st1") -ccontains '?? s1-work.txt') -and
        $c -and ((git show "${c}:s1-work.txt") -ceq 'half work') -and ((git show "${c}:app.txt") -ceq 'app v2') -and -not (git for-each-ref refs/heads/loop/parked) -and
        (SaPy @('end', 'loop/.state/blocked.json')) } { $script:SaErr; Get-Content -LiteralPath "$T/sa.order.restored", "$T/sa.order.st1", loop/.state/blocked.json -ErrorAction SilentlyContinue }
    Check 'skip ahead: BLOCKED and UNBLOCKED entries, runner commits, one owner-queue line naming the parked branch' {
        $pl = @(Get-Content -LiteralPath (Join-Path $A 'PROGRESS.md')); $subj = @(git log --format=%s); $oq = @(Get-Content -LiteralPath loop/OWNER_QUEUE.md)
        (@($pl -cmatch "^### S001 $em BLOCKED $em ").Count -eq 1) -and ($pl -ccontains '- Parked: 2 files on branch loop/parked/S001 (app.txt, s1-work.txt)') -and
        ($pl -ccontains '- Held up: S002, S003, S004 (they depend on it); next: S005 (skip ahead)') -and (@($pl -cmatch "^### S001 $em UNBLOCKED $em ").Count -eq 1) -and
        ($pl -ccontains '- Did: probe passed') -and ($subj -ccontains 'chore(loop): blocked S001') -and ($subj -ccontains 'chore(loop): unblocked S001') -and
        (@($oq | Where-Object { $_.Contains("sad S001 blocked $md owner: fix probe: test -f") }).Count -eq 1) -and
        (@($oq | Where-Object { $_.Contains('meanwhile: steps that do not depend on it run; held up: S002, S003, S004; its work is on branch loop/parked/S001') }).Count -eq 1) -and
        -not @($oq | Where-Object { $_.Contains('waits on blocked steps') }).Count } { Get-Content -LiteralPath (Join-Path $A 'PROGRESS.md') | Select-Object -Last 25; Get-Content -LiteralPath loop/OWNER_QUEUE.md }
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
  'brief' {
    # kit 4.2 (S030, FEATURES 15.2-15.3; the twin of selftest.sh section brief). Program bp (brief, two topics) is
    # installed by new_program.ps1 -Brief and bq (brief) queued behind it. S001 of bp changes loop/RULES.md, so S002
    # runs with a stale brief (report, log, metrics). bq is promoted with its brief, both are archived with theirs.
    # Then bn (no brief) and bo (brief) run with LOOP_BRIEF=0: no paragraph, no environment; bn no field, bo off.
    BaseRepo -Ready
    $em = [char]0x2014; $script:BfErr = ''
    $env:CLAUDE_CONFIG_DIR = Join-Path $T 'bf-home'; [void][System.IO.Directory]::CreateDirectory($env:CLAUDE_CONFIG_DIR)
    [System.IO.File]::WriteAllText((Join-Path $env:CLAUDE_CONFIG_DIR 'CLAUDE.md'), "# Owner`n`n- a private line`n`n<!-- loop-kit:begin -->`n## Loop`n`n- Workers follow loop/PROMPT.md and never ask.`n<!-- loop-kit:end -->`n")
    function BfSteps { param([string]$Name, [string[]]$Lines)
        [System.IO.File]::WriteAllText((Join-Path $T "$Name.md"), "# Loop tasks - $Name`n`nProgram: brief self-test.`n`n## Context loading`n- none`n" + (@($Lines | ForEach-Object { "$_`n" }) -join '')) }
    function BfBrief { param([string]$Name)   # the skeleton with every TODO filled
        $bf = Join-Path $T "$Name-brief.md"
        & $Python -B loop/engine/brief.py skeleton (Join-Path $T "$Name.md") --slug $Name --repo . --out $bf 2>&1 | Out-Null
        $o = foreach ($l in ([System.IO.File]::ReadAllText($bf) -split "`n")) {
            if ($l.StartsWith('- `') -and $l.EndsWith(': TODO')) { $l.Substring(0, $l.Length - 4) + 'not needed by this demo program' }
            else { $l.Replace("$em TODO", "$em ``a``: what the topic does there") } }
        [System.IO.File]::WriteAllText($bf, ($o -join "`n")) }
    function BfPy { param([string[]]$A) $o = & $Python -B (Join-Path $T 'bf_check.py') @A 2>&1; if ($LASTEXITCODE -ne 0) { $script:BfErr = ($o | Out-String) }; $LASTEXITCODE -eq 0 }
    function BfText { param([string]$Sfx) $p = Join-Path $T "bf.$Sfx"; if (Test-Path -LiteralPath $p) { [System.IO.File]::ReadAllText($p).Replace("`r", '').TrimEnd("`n") } else { '<none>' } }
    function BfRun { param([hashtable]$E, [string]$OutName)
        foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, [string]$E[$k]) }
        $p = Start-Process -FilePath $Pwsh -ArgumentList "-NoProfile -NonInteractive -File `"$(Join-Path $PWD 'loop/run_loop.ps1')`"" -RedirectStandardOutput (Join-Path $T $OutName) -NoNewWindow -PassThru
        $null = $p.Handle
        $rc = if ($p.WaitForExit(240000)) { $p.ExitCode } else { try { $p.Kill($true) } catch { }; -1 }
        foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $null) }
        $env:LOOP_CLAUDE_BIN = $fixed.LOOP_CLAUDE_BIN
        return $rc }
    function BfArch { param([string]$Slug) $d = @(Get-ChildItem loop/archive -Directory -Filter "*-$Slug" -ErrorAction SilentlyContinue); if ($d.Count) { $d[0].FullName } else { Join-Path $T 'none' } }
    BfSteps bp @('', '## T1 - First', '', '- [ ] **S001** {rung:opus-high} One. Verify: true', '', '## T2 - Second', '', '- [ ] **S002** {rung:opus-high} Two. Verify: true')
    BfSteps bq @('', '## T1 - Only', '', '- [ ] **S001** {rung:opus-high} Q one. Verify: true')
    BfBrief bp; BfBrief bq
    [System.IO.File]::WriteAllText((Join-Path $T 'bad-brief.md'), [System.IO.File]::ReadAllText((Join-Path $T 'bp-brief.md')) + "`nTODO fill this`n")
    Check 'brief: the filled skeletons pass brief.py check' {
        & $Python -B loop/engine/brief.py check (Join-Path $T 'bp-brief.md') --steps (Join-Path $T 'bp.md') 2>&1 | Out-Null; $a = $LASTEXITCODE
        & $Python -B loop/engine/brief.py check (Join-Path $T 'bq-brief.md') --steps (Join-Path $T 'bq.md') 2>&1 | Out-Null
        ($a -eq 0) -and ($LASTEXITCODE -eq 0) } { & $Python -B loop/engine/brief.py check (Join-Path $T 'bp-brief.md') --steps (Join-Path $T 'bp.md') 2>&1 }
    $r1 = Invoke-KitScript loop/new_program.ps1 -Check (Join-Path $T 'bp.md') -Brief (Join-Path $T 'bad-brief.md')
    $r2 = Invoke-KitScript loop/new_program.ps1 bx (Join-Path $T 'bp.md') -NoStart -Brief (Join-Path $T 'bp-brief.md')
    $r3 = Invoke-KitScript loop/new_program.ps1 -Check (Join-Path $T 'bp.md') --brief (Join-Path $T 'bp-brief.md')
    Check 'brief: -Check with a failing brief exits 65, a brief titled for another slug exits 65, nothing installed; -Check with a good one says ok' {
        ($r1.Code -eq 65) -and ($r1.Out -match 'brief check found errors') -and ($r2.Code -eq 65) -and ($r2.Out -match 'does not name the program bx') -and
        ($r3.Code -eq 0) -and ($r3.Out -match '(?m)^ok: ') -and -not (Test-Path loop/TASKS.md) -and -not (Test-Path loop/briefs) -and -not (Test-Path loop/queue/briefs) } { $r1.Out; $r2.Out; $r3.Out }
    [void](Invoke-KitScript loop/new_program.ps1 bp (Join-Path $T 'bp.md') -NoStart -Brief (Join-Path $T 'bp-brief.md'))
    [void](Invoke-KitScript loop/new_program.ps1 bq (Join-Path $T 'bq.md') -Brief (Join-Path $T 'bq-brief.md') -NoStart)
    Check "brief: installed: loop/briefs/bp.md in the start commit, Brief: line after the title (no Spec / plan line) in the header, snapshots written; bq's brief queued by slug" {
        $tl = @(Get-Content -LiteralPath loop/TASKS.md)
        ((git log -1 --format=%s -- loop/briefs/bp.md) -ceq 'chore(loop): start program bp') -and
        ([System.IO.File]::ReadAllText((Join-Path $PWD 'loop/briefs/bp.md')) -ceq [System.IO.File]::ReadAllText((Join-Path $T 'bp-brief.md'))) -and
        ($tl[1] -ceq '# Loop tasks - bp') -and ($tl[2] -ceq 'Brief: `loop/briefs/bp.md` (compiled view; loop/RULES.md, CLAUDE.md and the spec stay the source of truth)') -and
        (@($tl -cmatch '^Brief: ').Count -eq 1) -and (Test-Path loop/.state/brief-snap/bp/rules.txt) -and
        ([System.IO.File]::ReadAllText((Join-Path $PWD 'loop/queue/briefs/bq.md')) -ceq [System.IO.File]::ReadAllText((Join-Path $T 'bq-brief.md'))) -and (@(Get-ChildItem loop/queue -Filter '*.md' -File).Count -eq 1) } { Get-Content loop/TASKS.md -TotalCount 6; Get-ChildItem -Recurse loop/.state/brief-snap, loop/queue -Name }
    @'
import json, os, re, shutil, subprocess, sys
DN = subprocess.DEVNULL
prompt = sys.stdin.read() if sys.stdin is not None and not sys.stdin.isatty() else ""
tp, pp, rp = os.path.join("loop", "TASKS.md"), os.path.join("loop", "PROGRESS.md"), os.path.join("loop", "RULES.md")
t = open(tp, encoding="utf-8").read()
step = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]*)\*\*", t).group(1); prog = re.search(r"(?m)^<!-- program: (.*) -->$", t).group(1)
o = os.path.join(os.environ["BF"], "bf.%s.%s" % (prog, step))
want = "Brief mode: this program has a brief (loop/briefs/%s.md). In procedure step 2, run `python3 -B loop/engine/brief.py topic <step id>`" % prog
open(o + ".prompt", "w").write("yes" if want in prompt else "no")
open(o + ".any", "w").write("yes" if "instead of reading loop/RULES.md and the TASKS header" in prompt else "no")  # the runner paragraph, not PROMPT.md's section
e = os.environ
open(o + ".env", "w").write("%s|%s|%d" % (e.get("LOOP_BRIEF_FILE", "unset"), e.get("LOOP_BRIEF_TOPIC", "unset"), len([k for k in e if k.startswith("LOOP_BRIEF_")])))
open(o + ".know", "w").write(e.get("LOOP_KNOWLEDGE", "unset"))
if os.path.exists(os.path.join("loop", ".state", "brief-stale")):
    shutil.copy(os.path.join("loop", ".state", "brief-stale"), o + ".stale")
if os.path.exists(os.path.join("loop", "briefs", prog + ".md")):
    r = subprocess.run([sys.executable, "-B", os.path.join("loop", "engine", "brief.py"), "topic", step], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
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
    $rc = BfRun @{ BF = $T; LOOP_CLAUDE_BIN = (Join-Path $T 'bin/bf_claude.py') } 'bf.out'
    $L = @(Get-Content -LiteralPath loop/loop.log | Select-Object -Skip $n0)
    $AP = BfArch bp; $AQ = BfArch bq
    Check "brief: workers got the Brief mode paragraph and LOOP_BRIEF_FILE/LOOP_BRIEF_TOPIC of their topic (rc=$rc)" {
        ($rc -eq 0) -and ("$(BfText 'bp.S001.prompt') $(BfText 'bp.S002.prompt') $(BfText 'bq.S001.prompt')" -ceq 'yes yes yes') -and
        ((BfText 'bp.S001.env') -ceq 'loop/briefs/bp.md|T1|2') -and ((BfText 'bp.S002.env') -ceq 'loop/briefs/bp.md|T2|2') -and ((BfText 'bq.S001.env') -ceq 'loop/briefs/bq.md|T1|2') } { BfText 'bp.S001.env'; BfText 'bp.S002.env'; $L }
    Check 'brief: S001 fresh (no report); S002 saw the stale report with the added RULES line, and brief.py topic gave its T2 section and the report' {
        $st = @((BfText 'bp.S002.stale') -split "`n"); $tp = BfText 'bp.S002.topic'
        ((BfText 'bp.S001.stale') -ceq '<none>') -and ($st[0] -cmatch '^Brief stale: 1 of ') -and ($st -ccontains '- rules (loop/RULES.md, whole): changed') -and ($st -ccontains '  + - A rule added by S001.') -and
        ($tp -cmatch '(?m)^## Topic T2') -and -not ($tp -cmatch '(?m)^## Topic T1') -and ($tp -cmatch '(?m)^Brief stale: 1 of ') -and ((BfText 'bp.S001.topic') -cmatch '(?m)^## Topic T1') } { BfText 'bp.S002.stale'; BfText 'bp.S002.topic' }
    Check 'brief: log: brief: stale S002 (rules) once for bp and once for bq, nothing else about briefs' {
        (@($L -cmatch 'brief: ').Count -eq 2) -and (@($L -cmatch '\] brief: stale S002 \(rules\)$').Count -eq 1) -and (@($L -cmatch '\] brief: stale S001 \(rules\)$').Count -eq 1) } { $L }
    Check "brief: metrics brief=on, stale, stale; bq's brief moved to loop/briefs/ in its start commit; both archived with brief.md; snapshots gone" {
        $sc = git log --format=%h --grep='^chore(loop): start program bq$'
        (BfPy @((Join-Path $AP 'metrics.jsonl'), 'S001:on', 'S002:stale')) -and (BfPy @((Join-Path $AQ 'metrics.jsonl'), 'S001:stale')) -and
        (@(git show --name-only --format= $sc) -ccontains 'loop/briefs/bq.md') -and
        ([System.IO.File]::ReadAllText((Join-Path $AP 'brief.md')) -ceq [System.IO.File]::ReadAllText((Join-Path $T 'bp-brief.md'))) -and
        ([System.IO.File]::ReadAllText((Join-Path $AQ 'brief.md')) -ceq [System.IO.File]::ReadAllText((Join-Path $T 'bq-brief.md'))) -and
        -not (git ls-files loop/briefs) -and -not (Test-Path loop/queue/briefs/bq.md) -and (git ls-files (Join-Path $AP 'brief.md')) -and
        -not (Test-Path loop/.state/brief-snap/bp) -and -not (Test-Path loop/.state/brief-snap/bq) -and -not (Test-Path loop/.state/brief-stale) -and (IsClean) } { $script:BfErr; git status --short; $L }
    BfSteps bn @('', '## T1 - N', '', '- [ ] **S001** {rung:opus-high} N one. Verify: true')
    BfSteps bo @('', '## T1 - O', '', '- [ ] **S001** {rung:opus-high} O one. Verify: true')
    BfBrief bo
    [void](Invoke-KitScript loop/new_program.ps1 bn (Join-Path $T 'bn.md') -NoStart)
    [void](Invoke-KitScript loop/new_program.ps1 bo (Join-Path $T 'bo.md') -NoStart -Brief (Join-Path $T 'bo-brief.md'))
    $n0 = LogLines
    $rc = BfRun @{ BF = $T; LOOP_CLAUDE_BIN = (Join-Path $T 'bin/bf_claude.py'); LOOP_BRIEF = '0' } 'bf2.out'
    $L = @(Get-Content -LiteralPath loop/loop.log | Select-Object -Skip $n0)
    $AN = BfArch bn; $AO = BfArch bo
    Check "brief: no brief: no paragraph, no LOOP_BRIEF_* variable, no brief field, no Brief line; LOOP_BRIEF=0: none either, brief=off; no brief log line (rc=$rc)" {
        ($rc -eq 0) -and ("$(BfText 'bn.S001.any') $(BfText 'bo.S001.any')" -ceq 'no no') -and ((BfText 'bn.S001.env') -ceq 'unset|unset|0') -and ((BfText 'bo.S001.env') -ceq 'unset|unset|0') -and
        (BfPy @((Join-Path $AN 'metrics.jsonl'), 'S001:-')) -and (BfPy @((Join-Path $AO 'metrics.jsonl'), 'S001:off')) -and -not (@(Get-Content (Join-Path $AN 'TASKS.md')) -cmatch '^Brief:') -and
        -not (Test-Path (Join-Path $AN 'brief.md')) -and (Test-Path (Join-Path $AO 'brief.md')) -and -not @($L -cmatch 'brief').Count } { $script:BfErr; $L }
    # Knowledge files (4.2 S037, FEATURES 16.4-16.5). The project gets loop/knowledge/map.md with an entry for app.py
    # (stamped, committed). Program bk's brief points its topic to map.md#k-app-py; bk S001 changes app.py, so S002 gets
    # the Knowledge stale block (the brief's own sources are fresh), the log names the anchor, metrics say stale, and
    # brief.py topic inlines the section; the worker has no LOOP_KNOWLEDGE. bl (same pointer, entry still stale) runs
    # with LOOP_KNOWLEDGE=0 in models.conf: -no-knowledge, no report, brief=on, the worker gets LOOP_KNOWLEDGE=0, no block.
    # A kit re-install, new_program and the archive leave loop/knowledge/ as it was.
    [System.IO.File]::WriteAllText((Join-Path $PWD 'app.py'), "def one():`n    return 1`n")
    [void][System.IO.Directory]::CreateDirectory((Join-Path $PWD 'loop/knowledge'))
    $km = ('<!-- loop-{0}: 1 -->' -f 'knowledge') + "`n# Knowledge map: app`n`n## Code {#k-code}`n`nThe code.`n`n### ``app.py`` $em the app {#k-app-py}`n`nSources: ``app.py`` @000000000000`n`n- For: the demo app.`n"
    [System.IO.File]::WriteAllText((Join-Path $PWD 'loop/knowledge/map.md'), $km)
    & $Python -B loop/engine/knowledge.py stamp --all 2>&1 | Out-Null
    git add app.py loop/knowledge/map.md; git commit -qm knowledge -- app.py loop/knowledge/map.md
    $kmap = [System.IO.File]::ReadAllText((Join-Path $PWD 'loop/knowledge/map.md'))
    function BkPoint { param([string]$Name)   # a knowledge pointer line under the first topic's ### Files
        $bf = Join-Path $T "$Name-brief.md"; $tl = [System.Collections.Generic.List[string]]([System.IO.File]::ReadAllText($bf) -split "`n")
        $i0 = 0; while (-not $tl[$i0].StartsWith('## Topic ')) { $i0++ }
        $tl.Insert($tl.IndexOf('### Files', $i0) + 2, "- knowledge: map.md#k-app-py $em the app this topic changes")
        [System.IO.File]::WriteAllText($bf, ($tl -join "`n")) }
    BfSteps bk @('', '## T1 - K', '', '- [ ] **S001** {rung:opus-high} K one. Verify: true', '- [ ] **S002** {rung:opus-high} K two. Verify: true')
    BfSteps bl @('', '## T1 - L', '', '- [ ] **S001** {rung:opus-high} L one. Verify: true')
    BfBrief bk; BfBrief bl; BkPoint bk; BkPoint bl
    Check 'knowledge: briefs with a knowledge pointer pass brief.py check' {
        & $Python -B loop/engine/brief.py check (Join-Path $T 'bk-brief.md') --steps (Join-Path $T 'bk.md') 2>&1 | Out-Null; $a = $LASTEXITCODE
        & $Python -B loop/engine/brief.py check (Join-Path $T 'bl-brief.md') --steps (Join-Path $T 'bl.md') 2>&1 | Out-Null
        ($a -eq 0) -and ($LASTEXITCODE -eq 0) } { & $Python -B loop/engine/brief.py check (Join-Path $T 'bk-brief.md') --steps (Join-Path $T 'bk.md') 2>&1 }
    [void](Invoke-KitScript loop/new_program.ps1 bk (Join-Path $T 'bk.md') -NoStart -Brief (Join-Path $T 'bk-brief.md'))
    $n0 = LogLines
    $rc = BfRun @{ BF = $T; LOOP_CLAUDE_BIN = (Join-Path $T 'bin/bf_claude.py') } 'bf3.out'
    $L = @(Get-Content -LiteralPath loop/loop.log | Select-Object -Skip $n0)
    $AK = BfArch bk
    Check "knowledge: S001 fresh; S002's report has only the Knowledge stale block for map.md#k-app-py; brief.py topic inlined the section; no LOOP_KNOWLEDGE for the worker (rc=$rc)" {
        $st = @((BfText 'bk.S002.stale') -split "`n"); $tp = @((BfText 'bk.S002.topic') -split "`n")
        ($rc -eq 0) -and ((BfText 'bk.S001.stale') -ceq '<none>') -and ($st[0] -ceq 'Knowledge stale: 1 of 1 sections this step reads have changed sources.') -and
        ($st -ccontains '- map.md#k-app-py: app.py changed') -and -not ($st -cmatch '^Brief stale') -and
        ($tp -ccontains '## Knowledge (inlined from loop/knowledge/)') -and ($tp -ccontains '<!-- map.md#k-app-py -->') -and (@($tp -cmatch 'the demo app').Count -gt 0) -and
        ("$(BfText 'bk.S001.know') $(BfText 'bk.S002.know')" -ceq 'unset unset') } { BfText 'bk.S002.stale'; BfText 'bk.S002.topic'; BfText 'bk.S002.know'; $L }
    Check 'knowledge: log brief: stale S002 (map.md#k-app-py) once, nothing else about briefs; metrics brief=on, stale' {
        (@($L -cmatch 'brief: ').Count -eq 1) -and (@($L -cmatch '\] brief: stale S002 \(map\.md#k-app-py\)$').Count -eq 1) -and
        (BfPy @((Join-Path $AK 'metrics.jsonl'), 'S001:on', 'S002:stale')) } { $script:BfErr; $L }
    [void](Invoke-KitScript loop/new_program.ps1 bl (Join-Path $T 'bl.md') -NoStart -Brief (Join-Path $T 'bl-brief.md'))
    [System.IO.File]::AppendAllText((Join-Path $PWD 'loop/models.conf'), "LOOP_KNOWLEDGE=0`n"); git commit -qm 'knowledge off' -- loop/models.conf   # not in the environment: the runner passes it
    $rc = BfRun @{ BF = $T; LOOP_CLAUDE_BIN = (Join-Path $T 'bin/bf_claude.py') } 'bf4.out'
    $AL = BfArch bl
    Check "knowledge: LOOP_KNOWLEDGE=0: no report, brief=on, the worker got LOOP_KNOWLEDGE=0 and no inlined block (rc=$rc)" {
        $tp = BfText 'bl.S001.topic'
        ($rc -eq 0) -and ((BfText 'bl.S001.stale') -ceq '<none>') -and (BfPy @((Join-Path $AL 'metrics.jsonl'), 'S001:on')) -and ((BfText 'bl.S001.know') -ceq '0') -and
        -not ($tp -cmatch '(?m)^## Knowledge') -and $tp.Contains('- knowledge: map.md#k-app-py') } { $script:BfErr; BfText 'bl.S001.know'; $tp }
    $ri = Invoke-KitScript (Join-Path $Here 'install.ps1') $App
    Check "knowledge: a kit re-install, new_program and two archives left loop/knowledge/ as it was: same bytes, one commit, not ignored (rc=$($ri.Code))" {
        ($ri.Code -eq 0) -and ([System.IO.File]::ReadAllText((Join-Path $PWD 'loop/knowledge/map.md')) -ceq $kmap) -and
        ((@(Get-ChildItem -Force loop/knowledge -Name) -join ',') -ceq 'map.md') -and ((@(git log --format=%s -- loop/knowledge) -join ',') -ceq 'knowledge') -and
        -not (git status --short -- loop/knowledge) -and -not (git check-ignore loop/knowledge/map.md) -and
        -not ((Test-Path .gitignore) -and (Select-String -LiteralPath .gitignore -Pattern knowledge -Quiet)) } { $ri.Out; git log --format=%s -- loop/knowledge; git status --short }
    Remove-Item Env:CLAUDE_CONFIG_DIR -ErrorAction SilentlyContinue
  }
  'parallel' {
    # 5c. kit 4.1 parallel mode in run_loop.ps1 (S005, FEATURES 5.5-5.7; the twins of selftest.sh section parallel):
    # with LOOP_PARALLEL=2 two `par` steps run at once, each in its worktree, told its step and worktree in the prompt
    # and the environment; the runner records each handoff in a `chore(loop): record <id> [<id>]` commit, logs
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
if os.environ.get("LOOP_PARALLEL_WORKER") != "1":
    p = os.path.join("loop", "TASKS.md")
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
sid = os.environ["LOOP_STEP_ID"]; wt = os.environ["LOOP_WORKTREE"]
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
    open(os.path.join("loop", "TASKS.md"), "a", encoding="utf-8").write("- [ ] **S099** sneaked in\n")
    subprocess.run(["git", "add", "loop/TASKS.md"], stdout=DN, check=True)
open("out-%s.txt" % sid, "w").write(sid + "\n")
commit(["out-%s.txt" % sid], "feat: %s [%s]" % (sid, sid))
os.makedirs(os.path.join("loop", ".state", "handoff"), exist_ok=True)
with open(os.path.join("loop", ".state", "handoff", sid + ".md"), "w", encoding="utf-8", newline="\n") as f:
    f.write("status: DONE\nmarker: STEP_DONE %s\n--- progress\n### %s \u2014 DONE \u2014 2026-12-05 10:12 UTC\n- Did: out-%s.txt\n- Verified: true\n- Commit: see git log\n- Handoff: none\n" % (sid, sid, sid))
out("STEP_DONE %s" % sid)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/par_claude.py') -Encoding utf8NoBOM
    $env:LOOP_CLAUDE_BIN = Join-Path $T 'bin/par_claude.py'; $env:FAKE_ARGS = Join-Path $T 'par-args.log'
    $md = [char]0xB7; $em = [char]0x2014
    function ParRepo { # <dir> <program> [<S002 Verify: clause>]: an installed repository with two `par` steps and a barrier, the program installed
        param([string]$Dir, [string]$Name, [string]$V2 = 'true')
        NewRepo $Dir; [void](Invoke-KitScript (Join-Path $Here 'install.ps1') $Dir); Set-Location $Dir
        $rules = [System.IO.File]::ReadAllText((Join-Path $Dir 'loop/RULES.md')) -replace '(?m)^.*PROJECT-SPECIFICS-PENDING.*\r?\n', ''
        [System.IO.File]::WriteAllText((Join-Path $Dir 'loop/RULES.md'), $rules); git commit -qm rules -- loop/RULES.md
        $txt = "# Loop tasks - $Name`n`n## Context loading`n- none`n`n## T1`n`n- [ ] **S001** {rung:sonnet-high est:1m par} One. Verify: true`n- [ ] **S002** {rung:sonnet-high est:1m par} Two. Verify: $V2`n- [ ] **S003** {rung:sonnet-high est:1m} Three. Verify: true`n"
        [System.IO.File]::WriteAllText((Join-Path $T "$Name.md"), $txt)
        [void](Invoke-KitScript loop/new_program.ps1 $Name (Join-Path $T "$Name.md") -NoStart)
        Set-Content -LiteralPath $env:FAKE_ARGS -Value $null
    }
    function ParArch { param([string]$Name) $d = @(Get-ChildItem loop/archive -Directory -Filter "*-$Name" -ErrorAction SilentlyContinue); if ($d.Count) { $d[0].FullName } else { Join-Path $PWD 'loop' } }
    function Rows { param([string]$Name) @(Get-Content (Join-Path (ParArch $Name) 'metrics.jsonl') -ErrorAction SilentlyContinue | Where-Object { $_ } | ForEach-Object { $_ | ConvertFrom-Json } | Where-Object { -not ($_.PSObject.Properties.Name -contains 'kind') }) }
    function Has { param($Row, [string]$K) $Row.PSObject.Properties.Name -contains $K }
    function FakeArgs { @(Get-Content -LiteralPath $env:FAKE_ARGS -ErrorAction SilentlyContinue | Where-Object { $_ }) }
    function Log { Get-Content -Raw loop/loop.log }

    ParRepo (Join-Path $T 'par/app') par
    $env:LOOP_PARALLEL = '2'; $r = Invoke-KitScript loop/run_loop.ps1; $env:LOOP_PARALLEL = $null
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
        (@(git log --format=%s | Where-Object { $_ -cmatch '^chore\(loop\): record S00[12] \[S00[12]\]$' }).Count -eq 2) -and (Test-Path out-S001.txt) -and (Test-Path out-S002.txt) -and
        ((Get-Content -Raw (Join-Path (ParArch par) 'PROGRESS.md')).Contains("### S001 $em DONE $em ")) -and ((Get-Content (Join-Path (ParArch par) 'TASKS.md')) -match '^- \[x\] \*\*S002\*\*') -and
        -not (git branch --list 'loop/*') -and -not @(Get-ChildItem loop/.worktrees -Force -ErrorAction SilentlyContinue).Count -and (IsClean) -and -not @(Get-ChildItem loop/.state/workers -Force -ErrorAction SilentlyContinue).Count
    } { git status --short; git branch --list; LogTail }
    Check 'parallel: attempt lines carry the worker suffix; the barrier''s lines do not' {
        ($l -match "step done: S001 \[par\] $em .* $md worker=w1\r?\n") -and ($l -match "step done: S002 \[par\] $em .* $md worker=w2\r?\n") -and ($l -match 'step done: S003 ') -and ($l -notmatch 'step done: S003 [^\n]*worker=')
    } { LogTail }

    # per-worker safety cap: S002's first attempt sleeps past a 6 s cap and is killed; S001 finishes meanwhile; S002 runs again
    ParRepo (Join-Path $T 'pcap/app') pcap
    $env:LOOP_PARALLEL = '2'; $env:ITERATION_TIMEOUT = '6s'; $env:FAKE_SLOW = 'S002'; $env:FAKE_SLOW_DONE = Join-Path $T 'pcap.slow'
    $r = Invoke-KitScript loop/run_loop.ps1
    $env:LOOP_PARALLEL = $null; $env:ITERATION_TIMEOUT = $null; $env:FAKE_SLOW = $null
    $l = Log; $a = FakeArgs
    Check "parallel: the safety cap kills one worker only; its step runs again and finishes (rc=$($r.Code))" {
        ($r.Code -eq 0) -and ($l -match "hit the 6s limit \(safety cap; session killed\) after .* $md worker=w2\r?\n") -and ($l -match "step done: S001 .* $md worker=w1\r?\n") -and
        (@($a -cmatch '^S002 start').Count -eq 2) -and ((Get-Content (Join-Path (ParArch pcap) 'TASKS.md')) -match '^- \[x\] \*\*S003\*\*')
    } { $r.Out; FakeArgs; LogTail }
    Check 'parallel: the killed attempt is recorded for its worker' {
        $s2 = @(Rows pcap | Where-Object { $_.step -eq 'S002' })
        @($s2 | Where-Object { $_.outcome -eq 'killed' -and $_.worker -eq 'w2' }).Count -and ($s2[-1].outcome -eq 'done')
    } { Get-Content (Join-Path (ParArch pcap) 'metrics.jsonl') }

    # default LOOP_PARALLEL=1: par tags ignored, 3.x order, no new line, field or file
    ParRepo (Join-Path $T 'pser/app') pser
    $r = Invoke-KitScript loop/run_loop.ps1
    $l = Log
    Check "parallel: LOOP_PARALLEL=1 runs par steps in 3.x order with no dispatch, worker suffix, field or worktree (rc=$($r.Code))" {
        ($r.Code -eq 0) -and ((FakeArgs) -join ' ') -ceq 'serial S001 serial S002 serial S003' -and ($l -notmatch 'dispatch:|worker=|record S00') -and
        -not (Get-Content -Raw (Join-Path (ParArch pser) 'metrics.jsonl')).Contains('"worker"') -and -not (Test-Path loop/.worktrees) -and -not (Test-Path loop/.state/workers)
    } { $r.Out; FakeArgs; LogTail }

    # merge-back (FEATURES 5.5): a forced conflict (both steps write shared.txt; S002 lands second) aborts S002's rebase,
    # logs `merge conflict:`, keeps loop/conflict/S002, adds the runner's note in its own commit and re-runs S002 alone
    ParRepo (Join-Path $T 'pconf/app') pconf
    $env:LOOP_PARALLEL = '2'; $env:FAKE_SHARED = '1'; $env:FAKE_LATE = 'S002'
    $r = Invoke-KitScript loop/run_loop.ps1
    $env:LOOP_PARALLEL = $null; $env:FAKE_SHARED = $null; $env:FAKE_LATE = $null
    $l = Log; $a = FakeArgs; $ft = @(Get-Content (Join-Path (ParArch pconf) 'TASKS.md'))
    Check "parallel: a forced conflict aborts the merge, logs it and re-runs the step alone on the main tree (rc=$($r.Code))" {
        ($r.Code -eq 0) -and ($l -match "merge: S001 fast-forwarded \(.*\) $md worker=w1\r?\n") -and $l.Contains("merge conflict: S002 $em shared.txt; re-queued to run alone $md worker=w2") -and
        ($a -ccontains 'serial S002') -and ($ft -match '^- \[x\] \*\*S002\*\*') -and ($ft -match '^- \[x\] \*\*S003\*\*')
    } { $r.Out; FakeArgs; LogTail }
    Check 'parallel: the conflict note sits under the step in its own runner commit; work kept on loop/conflict/<id>' {
        $i = [array]::FindIndex([string[]]$ft, [Predicate[string]] { param($x) $x -match '^- \[x\] \*\*S002\*\*' })
        ($i -ge 0) -and ($ft[$i + 1] -ceq '  - Note from runner: merge conflict with shared.txt; re-run alone on the main tree (earlier work on branch loop/conflict/S002)') -and
        (@(git log --format=%s) -ccontains 'chore(loop): merge conflict S002 [S002]') -and ((git show loop/conflict/S002:shared.txt) -ceq 'S002') -and
        ((@(git branch --list 'loop/*') -replace '[ *]', '') -join ',') -ceq 'loop/conflict/S002' -and -not @(Get-ChildItem loop/.worktrees -Force -ErrorAction SilentlyContinue).Count -and (IsClean)
    } { $ft; git branch --list; git status --short }
    Check 'parallel: the conflict is recorded as merge_conflict for its worker, not as a failed attempt' {
        $rs = Rows pconf; $s2 = @($rs | Where-Object { $_.step -eq 'S002' })
        ($s2.Count -eq 2) -and ($s2[0].outcome -eq 'merge_conflict') -and ($s2[0].worker -eq 'w2') -and ($s2[0].merge -eq 'conflict') -and ($s2[1].outcome -eq 'done') -and -not (Has $s2[1] 'worker') -and
        -not @($rs | Where-Object { $_.outcome -in 'handoff', 'no_progress' }).Count
    } { Get-Content (Join-Path (ParArch pconf) 'metrics.jsonl') }

    # a worker whose branch edits loop/TASKS.md is refused as a conflict: the main tree never gets the edit
    ParRepo (Join-Path $T 'ptask/app') ptask
    $env:LOOP_PARALLEL = '2'; $env:FAKE_TASKS_EDIT = 'S001'
    $r = Invoke-KitScript loop/run_loop.ps1
    $env:LOOP_PARALLEL = $null; $env:FAKE_TASKS_EDIT = $null
    $l = Log
    Check "parallel: a branch that edits loop/TASKS.md is treated as a conflict and the step re-run alone (rc=$($r.Code))" {
        ($r.Code -eq 0) -and $l.Contains("merge conflict: S001 $em loop/TASKS.md; re-queued to run alone $md worker=w1") -and $l.Contains('merge: S002 fast-forwarded') -and
        ((FakeArgs) -ccontains 'serial S001') -and -not (Get-Content -Raw (Join-Path (ParArch ptask) 'TASKS.md')).Contains('S099') -and ((Get-Content (Join-Path (ParArch ptask) 'TASKS.md')) -match '^- \[x\] \*\*S003\*\*')
    } { $r.Out; FakeArgs; LogTail }

    # crash recovery and verification (5.3, 5.5 step 3): a worktree left with a DONE handoff merges back when the runner
    # starts, without a new attempt; with LOOP_VERIFY=commands each DONE branch is verified in its rebased worktree;
    # S002's check fails once: reopened in a runner commit, not merged, work kept on loop/stale/S002-<epoch>.
    $vf = (Join-Path $T 'prec.v') -replace '\\', '/'
    ParRepo (Join-Path $T 'prec/app') prec "``$Python -c `"import os,sys; p='$vf'; e=os.path.exists(p); open(p,'a').close(); sys.exit(0 if e else 1)`"``"
    $w = (& $Python -B loop/engine/worktrees.py create --repo . --step S001 | Out-String).Trim()
    Set-Content -LiteralPath (Join-Path $w 'out-S001.txt') -Value 'S001'; git -C $w add out-S001.txt; git -C $w commit -qm 'feat: S001 [S001]'
    New-Item -ItemType Directory -Path (Join-Path $w 'loop/.state/handoff') -Force | Out-Null
    [System.IO.File]::WriteAllText((Join-Path $w 'loop/.state/handoff/S001.md'), "status: DONE`nmarker: STEP_DONE S001`n--- progress`n### S001 $em DONE $em 2026-12-05 10:12 UTC`n- Did: out-S001.txt`n- Verified: true`n- Commit: see git log`n- Handoff: none`n")
    $env:LOOP_PARALLEL = '2'; $env:LOOP_VERIFY = 'commands'
    $r = Invoke-KitScript loop/run_loop.ps1
    $env:LOOP_PARALLEL = $null; $env:LOOP_VERIFY = $null
    $l = Log; $a = FakeArgs
    Check "parallel: a DONE worktree left by a crash merges back at start, recorded, without a new attempt (rc=$($r.Code))" {
        ($r.Code -eq 0) -and $l.Contains('recover: S001 merged after a restart; recorded') -and -not @($a -cmatch '^S001 start').Count -and (Test-Path out-S001.txt) -and
        (@(git log --format=%s) -ccontains 'chore(loop): record S001 [S001]') -and (Get-Content -Raw (Join-Path (ParArch prec) 'PROGRESS.md')).Contains("### S001 $em DONE $em ")
    } { $r.Out; FakeArgs; LogTail }
    Check 'parallel: a failed check in the rebased worktree reopens the step unmerged; the retry passes and merges' {
        ($l -match "verify failed: S002 $em .*; reopened, not merged \(work kept on branch loop/stale/S002-[0-9]+\) $md worker=w1\r?\n") -and ($l -match "verify passed: S002 $em 1 checks, .* $md worker=w1\r?\n") -and
        (@($a -cmatch '^S002 start').Count -eq 2) -and (@(git log --format=%s) -ccontains 'chore(loop): verifier reopened S002 [S002]') -and [bool](git branch --list 'loop/stale/S002-*') -and
        (Get-Content -Raw (Join-Path (ParArch prec) 'PROGRESS.md')).Contains("### S002 $em FAILED $em ") -and ((Get-Content (Join-Path (ParArch prec) 'TASKS.md')) -match '^- \[x\] \*\*S003\*\*') -and (IsClean)
    } { FakeArgs; git status --short; LogTail }
    Check 'parallel: the verify_failed attempt is counted for its worker with the verify fields' {
        $s2 = @(Rows prec | Where-Object { $_.step -eq 'S002' })
        ((@($s2 | ForEach-Object { "$($_.outcome)/$($_.worker)/$($_.verify)" }) -join ' ') -ceq 'verify_failed/w1/fail done/w1/pass')
    } { Get-Content (Join-Path (ParArch prec) 'metrics.jsonl') }

    # dispatch hold (S012a): a worker's usage limit holds new dispatch for LIMIT_FALLBACK_WAIT (20 s here); with no
    # worker running, par_run waits inside its own loop (1 s ticks, no engine calls) instead of returning to the main
    # loop, which re-ran crash recovery, controls, the gate and the scheduler every round. A sitecustomize hook on
    # PYTHONPATH (every interpreter LOOP_PYTHON names loads it, on every OS) logs the `worktrees.py recover` and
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
    $env:LOOP_PARALLEL = '2'; $env:LIMIT_FALLBACK_WAIT = '20s'; $env:FAKE_LIMIT = 'S002'; $env:FAKE_LIMIT_DONE = Join-Path $T 'phold.lim'
    $env:PYTHONPATH = $hook; $env:PY_CALLS = $calls
    $t0 = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds(); $r = Invoke-KitScript loop/run_loop.ps1; $thd = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - $t0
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
    $p = Start-Process -FilePath $Pwsh -ArgumentList '-NoProfile -NonInteractive -File loop/run_loop.ps1' -RedirectStandardOutput (Join-Path $T 'phst.out') -NoNewWindow -PassThru
    $env:LOOP_PARALLEL = $null; $env:LIMIT_FALLBACK_WAIT = $null; $env:FAKE_LIMIT = $null; $env:FAKE_LIMIT_DONE = $null
    for ($i = 0; $i -lt 90 -and -not ((Get-Content -Raw loop/loop.log -ErrorAction SilentlyContinue) -match 'account usage limit reached'); $i++) { Start-Sleep -Seconds 1 }
    Start-Sleep -Seconds 3
    $t0 = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds(); [System.IO.File]::WriteAllBytes((Join-Path (git rev-parse --absolute-git-dir) 'loop-stop'), [byte[]]@())
    $done = $p.WaitForExit(60000); $ths = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - $t0
    if (-not $done) { $p.Kill() }
    Check "parallel: the stop flag ends a dispatch hold at once (rc=$($p.ExitCode), ${ths}s)" {
        $done -and ($p.ExitCode -eq 7) -and ($ths -le 5) -and (@(FakeArgs | Where-Object { $_ -cmatch '^S002 start' }).Count -eq 1)
    } { Get-Content -LiteralPath (Join-Path $T 'phst.out') -ErrorAction SilentlyContinue; FakeArgs; LogTail }

    # integration (S007, FEATURES 5.9): a diamond program (S001 -> S002 || S003 -> S004, written with `after:` as the
    # loop-program skill writes it) runs with LOOP_PARALLEL=2 faster than the same program serially (on both paths the
    # stub's base and join steps take 1 s, the two middle steps 40 s each: the gain must outweigh the worktree, merge and
    # record overhead of parallel mode, about 25 s here with its -ParWorker host processes), and with a forced conflict
    # between the two middle steps it still finishes: the later one is re-run alone on the main tree, then the join.
    function DiaRepo { # <dir> <program>: an installed repository holding the diamond program
        param([string]$Dir, [string]$Name)
        NewRepo $Dir; [void](Invoke-KitScript (Join-Path $Here 'install.ps1') $Dir); Set-Location $Dir
        $rules = [System.IO.File]::ReadAllText((Join-Path $Dir 'loop/RULES.md')) -replace '(?m)^.*PROJECT-SPECIFICS-PENDING.*\r?\n', ''
        [System.IO.File]::WriteAllText((Join-Path $Dir 'loop/RULES.md'), $rules); git commit -qm rules -- loop/RULES.md
        $txt = "# Loop tasks - $Name`n`n## Context loading`n- none`n`n## T1`n`n- [ ] **S001** {rung:sonnet-high est:1m} Base. Files: base.txt. Verify: true`n- [ ] **S002** {rung:sonnet-high est:1m after:S001} Left. Files: left.txt. Verify: true`n- [ ] **S003** {rung:sonnet-high est:1m after:S001} Right. Files: right.txt. Verify: true`n- [ ] **S004** {rung:sonnet-high est:1m after:S002,S003} Join and record. Files: join.txt. Verify: true`n"
        [System.IO.File]::WriteAllText((Join-Path $T "$Name.md"), $txt)
        [void](Invoke-KitScript loop/new_program.ps1 $Name (Join-Path $T "$Name.md") -NoStart)
        Set-Content -LiteralPath $env:FAKE_ARGS -Value $null
    }
    function LineOf { param([string[]]$Lines, [string]$Text) for ($i = 0; $i -lt $Lines.Count; $i++) { if ($Lines[$i].Contains($Text)) { return $i } }; -1 }
    $env:FAKE_STEP_SECS = '1'; $env:FAKE_SECS_S002 = '40'; $env:FAKE_SECS_S003 = '40'
    DiaRepo (Join-Path $T 'dser/app') dser
    $sw = [System.Diagnostics.Stopwatch]::StartNew(); $r = Invoke-KitScript loop/run_loop.ps1; $ts = [int]$sw.Elapsed.TotalSeconds
    $a = FakeArgs
    Check "integration: the diamond runs serially in file order at LOOP_PARALLEL=1 (rc=$($r.Code), ${ts}s)" {
        ($r.Code -eq 0) -and (($a -join ' ') -ceq 'serial S001 serial S002 serial S003 serial S004')
    } { $r.Out; FakeArgs; LogTail }
    DiaRepo (Join-Path $T 'dpar/app') dpar
    $env:LOOP_PARALLEL = '2'
    $sw = [System.Diagnostics.Stopwatch]::StartNew(); $r = Invoke-KitScript loop/run_loop.ps1; $tp = [int]$sw.Elapsed.TotalSeconds
    $env:LOOP_PARALLEL = $null; $env:FAKE_STEP_SECS = $null; $env:FAKE_SECS_S002 = $null; $env:FAKE_SECS_S003 = $null
    $ll = @(Get-Content loop/loop.log); $a = FakeArgs; $dt = @(Get-Content (Join-Path (ParArch dpar) 'TASKS.md'))
    Check "integration: with LOOP_PARALLEL=2 the base runs alone, the two middle steps on two workers, the join after both merged (rc=$($r.Code))" {
        $j = LineOf $ll 'dispatch: S004 '; $m2 = LineOf $ll 'merge: S002 fast-forwarded'; $m3 = LineOf $ll 'merge: S003 fast-forwarded'
        ($r.Code -eq 0) -and ($a -ccontains 'serial S001') -and ((LineOf $ll "dispatch: S002 $([char]0x2192) w1 (sonnet-high)") -ge 0) -and ((LineOf $ll "dispatch: S003 $([char]0x2192) w2 (sonnet-high)") -ge 0) -and
        ((LineOf $ll 'dispatch: S001') -lt 0) -and ($m2 -ge 0) -and ($m3 -ge 0) -and ($j -gt $m2) -and ($j -gt $m3) -and (@($dt -match '^- \[x\]').Count -eq 4) -and
        (Test-Path out-S002.txt) -and (Test-Path out-S003.txt) -and (Test-Path out-S004.txt) -and (IsClean) -and -not @(git branch --list 'loop/*').Count
    } { $r.Out; FakeArgs; LogTail }
    Check "integration: the middle steps overlapped and the diamond finished faster than serial (${tp}s < ${ts}s)" {
        $p = @(Rows dpar | Where-Object { $_.step -in 'S002', 'S003' })
        ($tp -lt $ts) -and ($p.Count -eq 2) -and ($p[0].started -lt $p[1].ended) -and ($p[1].started -lt $p[0].ended)
    } { Get-Content (Join-Path (ParArch dpar) 'metrics.jsonl') }
    DiaRepo (Join-Path $T 'dconf/app') dconf
    $env:LOOP_PARALLEL = '2'; $env:FAKE_SHARED = '1'; $env:FAKE_LATE = 'S003'
    $r = Invoke-KitScript loop/run_loop.ps1
    $env:LOOP_PARALLEL = $null; $env:FAKE_SHARED = $null; $env:FAKE_LATE = $null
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
    $env:LOOP_CLAUDE_BIN = $fixed.LOOP_CLAUDE_BIN; $env:FAKE_ARGS = $null
  }
  'agents' {
    # 5d. kit 4.1 other agents in run_loop.ps1 (S011, FEATURES 6.4-6.7; the twins of selftest.sh section agents): a stub
    # custom agent in <kit home>/agents.conf. With LOOP_LIMIT_FALLBACK set, a Claude usage limit sends the next eligible
    # step to the fallback agent (verification forced to commands, `limit fallback:` logged, ` . agent=stub` on `step
    # done:`); a pinned step waits for Claude; a failed fallback attempt writes fallback-skip and the step runs on its
    # planned Claude rung after the wait (no escalation). A mixed ladder escalates from the stub agent's rung to a Claude
    # rung. Empty LOOP_LIMIT_FALLBACK: 3.x.
    @'
import os, re, subprocess, sys
DN = subprocess.DEVNULL
if sys.argv[1:2] == ["--version"]:
    print("stub-agent 1.0"); sys.exit(0)
p = os.path.join("loop", "TASKS.md")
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
p = os.path.join("loop", "TASKS.md")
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
    $kh = $env:LOOP_KIT_HOME; New-Item -ItemType Directory -Path $kh -Force | Out-Null
    $py = $Python -replace '\\', '/'; $st = (Join-Path $T 'bin/stub_agent.py') -replace '\\', '/'
    [System.IO.File]::WriteAllText((Join-Path $kh 'agents.conf'), "[stub]`ntype    = custom`ncommand = '$py' '$st' {prompt_file} {model}`nversion = '$py' '$st' --version`n")
    $env:LOOP_CLAUDE_BIN = Join-Path $T 'bin/ag_claude.py'; $env:FAKE_ARGS = Join-Path $T 'ag-args.log'; $env:FAKE_N = Join-Path $T 'ag.n'
    $md = [char]0xB7
    BaseRepo -Ready
    function AgArch { param([string]$Name) $d = @(Get-ChildItem loop/archive -Directory -Filter "*-$Name" -ErrorAction SilentlyContinue); if ($d.Count) { $d[-1].FullName } else { Join-Path $PWD 'loop' } }
    function AgRows { param([string]$Name) @(Get-Content (Join-Path (AgArch $Name) 'metrics.jsonl') -ErrorAction SilentlyContinue | Where-Object { $_ } | ForEach-Object { $_ | ConvertFrom-Json } | Where-Object { -not ($_.PSObject.Properties.Name -contains 'kind') }) }
    function AgHas { param($Row, [string]$K) $Row.PSObject.Properties.Name -contains $K }
    function AgArgs { @(Get-Content -LiteralPath $env:FAKE_ARGS -ErrorAction SilentlyContinue | Where-Object { $_ }) }
    function AgRun { # <program> <steps text> <env hashtable>: installs the program, runs the runner, returns @{Code; Log}
        param([string]$Name, [string]$Steps, [hashtable]$E = @{})
        [System.IO.File]::WriteAllText((Join-Path $T "$Name.md"), "# Loop tasks - $Name`n`n## Context loading`n- none`n`n## T1`n`n$Steps")
        [void](Invoke-KitScript loop/new_program.ps1 $Name (Join-Path $T "$Name.md") -NoStart)
        Set-Content -LiteralPath $env:FAKE_ARGS -Value $null; Remove-Item -LiteralPath $env:FAKE_N -Force -ErrorAction SilentlyContinue
        $n0 = LogLines
        $E['STALL_LIMIT'] = '9'; foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $E[$k]) }
        $r = Invoke-KitScript loop/run_loop.ps1
        foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $null) }
        return [pscustomobject]@{ Code = $r.Code; Out = $r.Out; Log = ((@(Get-Content loop/loop.log | Select-Object -Skip $n0)) -join "`n") }
    }
    $steps = "- [ ] **S001** {rung:sonnet-medium est:1m tok:1k} Cheap. Verify: ``true`` exits 0.`n- [ ] **S002** {rung:sonnet-medium pin est:1m tok:1k} Pinned. Verify: ``true`` exits 0.`n- [ ] **S003** {rung:sonnet-medium est:1m tok:1k} Fails on the fallback. Verify: ``true`` exits 0.`n"
    $r = AgRun agfb $steps @{ LOOP_LIMIT_FALLBACK = 'stub:m1'; FAKE_LIMIT_AT = '1 3'; FAKE_AGENT_FAIL = 'S003'; LIMIT_FALLBACK_WAIT = '12s' }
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
        ($sig -ceq 'S001/limit/-/- S001/done/stub/True S002/done/-/- S003/limit/-/- S003/fallback_failed/stub/True S003/done/-/-') -and
        ($rs[1].verify -eq 'pass') -and ($rs[-1].attempt -eq 1) -and ($rs[1].model -eq 'm1') -and ($rs[1].cost_source -eq 'none')
    } { Get-Content (Join-Path (AgArch agfb) 'metrics.jsonl') }
    Check 'limit fallback: fallback-skip cleared once the step is done; tree clean' { -not (Test-Path loop/.state/fallback-skip/S003) -and (IsClean) } { git status --short }
    # default LOOP_LIMIT_FALLBACK="": a Claude limit is waited out as in 3.x, the stub agent never runs
    $r = AgRun agoff "- [ ] **S001** {rung:sonnet-medium est:1m tok:1k} Cheap. Verify: ``true`` exits 0.`n" @{ FAKE_LIMIT_AT = '1'; LIMIT_FALLBACK_WAIT = '1s' }
    $l = $r.Log; $a = AgArgs
    Check "limit fallback off (default): Claude's limit is waited out, no fallback line, no agent (rc=$($r.Code))" {
        ($r.Code -eq 0) -and (($a -join ' ') -ceq 'claude S001 sonnet-medium claude S001 sonnet-medium') -and $l.Contains('account usage limit reached; waiting 1 min') -and
        ($l -notmatch 'limit fallback|agent=') -and -not (Test-Path loop/.state/fallback-skip) -and -not (Test-Path loop/.state/agents)
    } { $r.Out; $a; $l }
    # mixed ladder: a step tagged with the stub agent's rung escalates to the next (Claude) rung
    $keep = [System.IO.File]::ReadAllText((Join-Path $PWD 'loop/models.conf'))
    [System.IO.File]::AppendAllText((Join-Path $PWD 'loop/models.conf'), "LOOP_LADDER=`"stub:m1 sonnet-medium opus-high opus-xhigh`"`nLOOP_DEFAULT_RUNG=`"sonnet-medium`"`n")
    $r = AgRun agmix "- [ ] **S001** {rung:stub:m1 est:1m tok:1k} On the stub. Verify: ``true`` exits 0.`n" @{ FAKE_AGENT_FAIL = 'S001' }
    $l = $r.Log; $a = AgArgs
    Check "mixed ladder: the stub agent's rung runs first and escalates to sonnet-medium (rc=$($r.Code))" {
        ($r.Code -eq 0) -and (($a -join ' ') -ceq 'stub S001 m1 prompt claude S001 sonnet-medium') -and -not $l.Contains('rung policy: controls.py rung failed') -and
        $l.Contains('not finished on stub:m1; next attempt escalates to sonnet-medium') -and (Get-Content -Raw (Join-Path (AgArch agmix) 'metrics.jsonl')).Contains('"rung":"stub:m1"')
    } { $r.Out; $a; $l }
    [System.IO.File]::WriteAllText((Join-Path $PWD 'loop/models.conf'), $keep)
    $env:LOOP_CLAUDE_BIN = $fixed.LOOP_CLAUDE_BIN; $env:FAKE_ARGS = $null; $env:FAKE_N = $null
  }
  'notify' {
    # 5e. kit 4.1 notifications in run_loop.ps1 (S015, FEATURES 7.4, 7.10; the twins of selftest.sh section notify): a
    # fake loop/engine/notify.py records its argv, then sleeps 120 s. With LOOP_NOTIFY=on the runner starts it detached
    # and never waits; step_done, program_done, all_done and runner_stopped reach it. LOOP_NOTIFY off: never called.
    @'
import os, re, subprocess, sys
DN = subprocess.DEVNULL
if sys.stdin is not None and not sys.stdin.isatty():
    sys.stdin.read()
p = os.path.join("loop", "TASKS.md")
s = open(p, encoding="utf-8", newline="").read()
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]+)\*\*", s); sid = m.group(1) if m else "-"
open(p, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \]", "- [x]", s, count=1))
subprocess.run(["git", "add", p], stdout=DN, check=True)
subprocess.run(["git", "commit", "-qm", "step %s [%s]" % (sid, sid)], stdout=DN, check=True)
print("STEP_DONE %s" % sid)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/nt_claude.py') -Encoding utf8NoBOM
    BaseRepo -Ready
    $nf = Join-Path $PWD 'loop/engine/notify.py'; $keep = [System.IO.File]::ReadAllText($nf)
    @'
import os, sys, time
with open(os.environ["FAKE_NOTIFY"], "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\n")
time.sleep(120)
'@ | Set-Content -LiteralPath $nf -Encoding utf8NoBOM
    $env:LOOP_CLAUDE_BIN = Join-Path $T 'bin/nt_claude.py'; $env:FAKE_NOTIFY = Join-Path $T 'notify.calls'
    function NtCalls { (@(Get-Content -LiteralPath $env:FAKE_NOTIFY -ErrorAction SilentlyContinue) -join "`n") }
    function NtWait { param([string]$Pat) for ($i = 0; $i -lt 50; $i++) { if ((NtCalls).Contains($Pat)) { return }; Start-Sleep -Milliseconds 200 } }
    function NtRun { # <program> <env hashtable>: a two-step program; returns @{Code; Out; Secs}
        param([string]$Name, [hashtable]$E = @{})
        [System.IO.File]::WriteAllText((Join-Path $T "$Name.md"), "# Loop tasks - $Name`n`n## Context loading`n- none`n`n## T1`n`n- [ ] **S001** {rung:sonnet-medium est:1m tok:1k} One. Verify: ``true`` exits 0.`n- [ ] **S002** {rung:sonnet-medium est:1m tok:1k} Two. Verify: ``true`` exits 0.`n")
        [void](Invoke-KitScript loop/new_program.ps1 $Name (Join-Path $T "$Name.md") -NoStart)
        Set-Content -LiteralPath $env:FAKE_NOTIFY -Value $null
        $E['PAUSE_SECONDS'] = '0'; foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $E[$k]) }
        $t0 = [DateTime]::UtcNow
        $r = Invoke-KitScript loop/run_loop.ps1
        $secs = [int]([DateTime]::UtcNow - $t0).TotalSeconds
        foreach ($k in $E.Keys) { [Environment]::SetEnvironmentVariable($k, $null) }
        return [pscustomobject]@{ Code = $r.Code; Out = $r.Out; Secs = $secs }
    }
    $r = NtRun nton @{ LOOP_NOTIFY = 'on' }
    NtWait 'emit --event all_done'; $c = NtCalls
    Check "notify on: a notifier that sleeps 120 s does not delay the runner (rc=$($r.Code), $($r.Secs)s)" { ($r.Code -eq 0) -and ($r.Secs -lt 60) } { $r.Out }
    Check 'notify on: step_done for S001 and S002, program_done and all_done reach notify.py; no runner_stopped' {
        ($c -cmatch '(?m)--loop .*loop emit --event step_done --program nton --step S001$') -and ($c -cmatch '(?m)emit --event step_done --program nton --step S002$') -and
        ($c -cmatch '(?m)emit --event program_done --program nton$') -and $c.Contains('emit --event all_done') -and -not $c.Contains('runner_stopped')
    } { $c }
    $r = NtRun ntstop @{ LOOP_NOTIFY = 'on'; MAX_ITERATIONS = '1' }
    NtWait 'emit --event runner_stopped'; $c = NtCalls
    Check "notify on: a runner that stops early (MAX_ITERATIONS) sends runner_stopped, not all_done (rc=$($r.Code))" {
        ($r.Code -eq 3) -and $c.Contains('emit --event runner_stopped --program ntstop') -and -not $c.Contains('all_done')
    } { $r.Out; $c }
    [void](Invoke-KitScript loop/run_loop.ps1)   # finish ntstop, notifications off
    $r = NtRun ntoff
    Start-Sleep -Seconds 1; $c = NtCalls
    Check "notify off (default): notify.py is never called (rc=$($r.Code))" { ($r.Code -eq 0) -and -not $c } { $r.Out; $c }
    [System.IO.File]::WriteAllText($nf, $keep)
    Check 'notify: the tree is clean again' { -not (git status --short) } { git status --short }
    $env:LOOP_CLAUDE_BIN = $fixed.LOOP_CLAUDE_BIN; $env:FAKE_NOTIFY = $null
  }
  'schedule' {
    # 5f. kit 4.1 scheduled controls in run_loop.ps1 (S033, FEATURES 12.6; the twins of selftest.sh section schedule):
    # stop-after-step fires right after its tick (the `schedule fired:` line follows `step done:`; exit 7, stop flag
    # set); pause-after-step holds the next step until released (reason schedule <rule id>); status --steps shows
    # the next scheduled action.
    @'
import os, re, subprocess, sys
DN = subprocess.DEVNULL
if sys.stdin is not None and not sys.stdin.isatty():
    sys.stdin.read()
p = os.path.join("loop", "TASKS.md")
s = open(p, encoding="utf-8", newline="").read()
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]+)\*\*", s); sid = m.group(1) if m else "-"
open(p, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \]", "- [x]", s, count=1))
subprocess.run(["git", "add", p], stdout=DN, check=True)
subprocess.run(["git", "commit", "-qm", "step %s [%s]" % (sid, sid)], stdout=DN, check=True)
print("STEP_DONE %s" % sid)
'@ | Set-Content -LiteralPath (Join-Path $T 'bin/sc_claude.py') -Encoding utf8NoBOM
    BaseRepo -Ready
    $env:LOOP_CLAUDE_BIN = Join-Path $T 'bin/sc_claude.py'; $env:PAUSE_SECONDS = '0'
    function ScProgram { param([string]$Name)
        [System.IO.File]::WriteAllText((Join-Path $T "$Name.md"), "# Loop tasks - $Name`n`n## Context loading`n- none`n`n## T1`n`n- [ ] **S001** {rung:sonnet-medium est:1m tok:1k} One. Verify: ``true`` exits 0.`n- [ ] **S002** {rung:sonnet-medium est:1m tok:1k} Two. Verify: ``true`` exits 0.`n")
        [void](Invoke-KitScript loop/new_program.ps1 $Name (Join-Path $T "$Name.md") -NoStart)
    }
    function ScLog { @(Get-Content -LiteralPath loop/loop.log) -replace '^\[[^\]]*\] ', '' }
    function ScAfterDone { param([string]$Sid) $l = @(ScLog); for ($i = $l.Count - 2; $i -ge 0; $i--) { if ($l[$i].StartsWith("step done: $Sid ")) { return $l[$i + 1] } }; return '' }   # the latest
    $SF = Join-Path (git rev-parse --absolute-git-dir) 'loop-stop'
    ScProgram sc1
    $add = & $Python -B loop/controls.py schedule add stop-after-step S001 2>&1 | Out-String; $arc = $LASTEXITCODE
    $steps = & $Python -B loop/status.py --steps 2>&1 | Out-String
    Remove-Item -LiteralPath $SF -Force -ErrorAction SilentlyContinue
    $r = Invoke-KitScript loop/run_loop.ps1
    $tasks = [System.IO.File]::ReadAllText((Join-Path $PWD 'loop/TASKS.md'))
    Check "schedule: stop-after-step S001 fires right after its tick; the runner exits 7 and the stop flag stays (rc=$arc/$($r.Code))" {
        ($arc -eq 0) -and ($r.Code -eq 7) -and ($tasks -cmatch '(?m)^- \[x\] \*\*S001\*\*') -and ($tasks -cmatch '(?m)^- \[ \] \*\*S002\*\*') -and
        [System.IO.File]::Exists($SF) -and ((ScAfterDone S001) -cmatch '^schedule fired: stop-after-step S001 \(r[0-9a-f]{8}\)$')
    } { $add; $r.Out; ScLog }
    Check 'schedule: status --steps showed the next scheduled action' { $steps.Contains('Next scheduled:** stop after S001') } { $steps }
    Remove-Item -LiteralPath $SF -Force -ErrorAction SilentlyContinue
    [void](Invoke-KitScript loop/run_loop.ps1)   # finish sc1
    ScProgram sc2
    $add = & $Python -B loop/controls.py schedule add pause-after-step S001 2>&1 | Out-String; $arc = $LASTEXITCODE
    # a background job copies the hold once the rule wrote it, then releases it (the runner below waits until then)
    $job = Start-Job -ArgumentList $PWD.Path, $Python, (Join-Path $T 'sc2.hold') -ScriptBlock {
        param($App, $Py, $Copy)
        Set-Location -LiteralPath $App
        $h = Join-Path $App 'loop/.state/owner_hold'
        for ($i = 0; $i -lt 600 -and -not [System.IO.File]::Exists($h); $i++) { Start-Sleep -Milliseconds 200 }
        Start-Sleep -Seconds 1
        Copy-Item -LiteralPath $h -Destination $Copy -ErrorAction SilentlyContinue
        & $Py -B loop/controls.py release *> $null
        Remove-Item -LiteralPath $h -Force -ErrorAction SilentlyContinue
    }
    $r = Invoke-KitScript loop/run_loop.ps1
    [void](Wait-Job $job -Timeout 30); Remove-Job $job -Force
    $hold = (@(Get-Content -LiteralPath (Join-Path $T 'sc2.hold') -ErrorAction SilentlyContinue) -join "`n")
    $log = (ScLog) -join "`n"
    Check "schedule: pause-after-step S001 holds the next step (reason schedule <rule id>) until released (rc=$arc/$($r.Code))" {
        ($arc -eq 0) -and ($r.Code -eq 0) -and ($hold -cmatch '(?m)^reason=schedule r[0-9a-f]{8}$') -and
        ((ScAfterDone S001) -cmatch '^schedule fired: pause-after-step S001 \(r[0-9a-f]{8}\)$') -and
        ($log -cmatch 'owner hold \(schedule r[0-9a-f]{8}\) until released') -and $log.Contains('archived program sc2')
    } { $add; $hold; $r.Out; $log }
    Check 'schedule: the tree is clean' { -not (git status --short) } { git status --short }
    $env:LOOP_CLAUDE_BIN = $fixed.LOOP_CLAUDE_BIN; $env:PAUSE_SECONDS = $null
  }
  't3' {
    # 5g. kit 4.1 T3 machine commands through loop-kit.ps1 (S041, FEATURES 12): accounts, sessions, cloud, schedule,
    # scheduler, chat answer on a fixture platform (kit home, web state and boot task in the temp dir; no claude, so
    # no session or worker starts). Windows: the scheduler starts as a hidden background process and stops, boot on
    # registers the logon task (LOOP_SCHTASKS_FAKE), and the new machine files are owner-only (icacls).
    BaseRepo -Ready
    $LK = Join-Path $Kit 'bin/loop-kit.ps1'
    $env:LOOP_CLAUDE_BIN = Join-Path $T 'bin/no-claude'; $env:LOOP_WEB_STATE = Join-Path $T 'web-state'
    Program t3
    [void](Invoke-KitScript loop/new_program.ps1 t3 (Join-Path $T 't3.md') -NoStart)
    $acct = Join-Path $T 'acct-work'; New-Item -ItemType Directory -Path $acct -Force | Out-Null
    $r = Invoke-KitScript $LK accounts add work $acct
    $l = Invoke-KitScript $LK accounts list
    $conf = Join-Path $env:LOOP_KIT_HOME 'accounts.conf'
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
    $sd = Join-Path $env:LOOP_KIT_HOME 'scheduler'
    Check 't3: schedule add listed the platform for the machine scheduler' { [System.IO.File]::Exists((Join-Path $sd 'platforms')) -and ([System.IO.File]::ReadAllText((Join-Path $sd 'platforms'))).Contains((Split-Path -Leaf $App)) } { Get-ChildItem -LiteralPath $sd -Force -ErrorAction SilentlyContinue }
    $r = Invoke-KitScript $LK scheduler status
    Check "t3: scheduler status while stopped (rc=$($r.Code))" { ($r.Code -eq 0) -and $r.Out.Contains('not running') } { $r.Out }
    $t = Invoke-KitScript $LK chat targets --project $App
    $s = Invoke-KitScript $LK chat send --project $App 'hello from the self-test'
    $g = Invoke-KitScript $LK chat log --project $App
    $chatlog = Join-Path $App 'loop/.state/chat.jsonl'
    Check "t3: chat targets, send a note to the next step, log (rc=$($t.Code)/$($s.Code)/$($g.Code))" {
        ($t.Code -eq 0) -and $t.Out.Contains('note') -and ($s.Code -eq 0) -and ($g.Code -eq 0) -and $g.Out.Contains('hello from the self-test') -and [System.IO.File]::Exists($chatlog)
    } { $t.Out; $s.Out; $g.Out }
    $cd = Join-Path $env:LOOP_WEB_STATE 'channels'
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
        Check "t3: scheduler boot on and off register and remove the logon task (fake, rc=$($r.Code)/$($b.Code))" { ($r.Code -eq 0) -and ($b.Code -eq 0) } { $r.Out; $b.Out; Get-ChildItem -LiteralPath $env:LOOP_SCHTASKS_FAKE -ErrorAction SilentlyContinue }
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
    $env:LOOP_CLAUDE_BIN = $fixed.LOOP_CLAUDE_BIN; $env:LOOP_WEB_STATE = $null
  }
  'tokens' {
    # 5h. kit 4.1 scoped tokens (S053, FEATURES 13): loop-kit.ps1 token create, list, revoke on the temp kit home, and
    # loop_web.py on a free port reading the same tokens.json: the scoped token answers 200 on GET /api/token/me
    # until it is revoked, then 401 "token revoked". Only hashes on disk; tokens.json owner-only (Windows: icacls,
    # inheritance removed, one grant to the current user; elsewhere 0600); tokens.log names cli:<user>.
    $LK = Join-Path $Kit 'bin/loop-kit.ps1'
    $kh = $env:LOOP_KIT_HOME; New-Item -ItemType Directory -Path $kh -Force | Out-Null
    $roots = Join-Path $T 'tk-roots'; New-Item -ItemType Directory -Path $roots -Force | Out-Null
    $env:LOOP_WEB_STATE = Join-Path $T 'tk-state'; $env:LOOP_WEB_ROOTS = $roots   # LOOP_CONFIG, LOOP_KIT_HOME: temp (fixed)
    $tj = Join-Path $kh 'tokens.json'; $tl = Join-Path $env:LOOP_WEB_STATE 'tokens.log'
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
    $web = Start-Process -FilePath $Python -ArgumentList "-B `"$(Join-Path $Kit 'web/loop_web.py')`" --port $port" -RedirectStandardOutput $wo -RedirectStandardError $we -NoNewWindow -PassThru
    $up = $false; for ($i = 0; $i -lt 60 -and -not $up; $i++) {
        $up = [System.IO.File]::Exists($wo) -and ([System.IO.File]::ReadAllText($wo)).Contains('loop web: http'); if (-not $up) { Start-Sleep -Milliseconds 250 } }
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
    $env:LOOP_WEB_STATE = $null; $env:LOOP_WEB_ROOTS = $null; $env:PYTHONUNBUFFERED = $null
  }
  }
  [Console]::Out.WriteLine("#section-end $Section")
}
catch { Fail "selftest aborted: $($_.Exception.Message) (line $($_.InvocationInfo.ScriptLineNumber))" }
finally {
    Set-Location ([System.IO.Path]::GetTempPath())
    foreach ($n in 'runner', 'probe') {
        $pf = Join-Path $App "loop/$n.pid"
        if (Test-Path -LiteralPath $pf) { $p = Get-Process -Id ([int]((Get-Content -Raw $pf).Trim() -split '\s+')[0]) -ErrorAction SilentlyContinue; if ($p) { $p.Kill($true) } }
    }
    if ($env:SELFTEST_KEEP) { [Console]::Out.WriteLine("kept: $T") } else { Remove-Item -LiteralPath $T -Recurse -Force -ErrorAction SilentlyContinue }
}
exit $script:fails
