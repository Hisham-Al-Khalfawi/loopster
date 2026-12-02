#Requires -Version 7.2
# Self-test of the PowerShell loop kit with a stand-in for `claude` (no model calls, nothing outside a temp dir).
# The counterpart of selftest.sh (kit 4.0, WINDOWS.md 6). ASCII only.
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
    f.write("push_rc=%d model=%s effort=%s\n" % (rc, m, e))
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
    $env:FAKE_SLEEP = '3'; [void](DetachRunner); $env:FAKE_SLEEP = $null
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
