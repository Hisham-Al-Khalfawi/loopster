# Tests for kit/win start.ps1, new_program.ps1, detach.ps1, waitpid.ps1 and turn_budget.ps1 (S020). Uses
# New-RunFixture / Set-StubScenario from test_run_loop.ps1 (dot-sourced before this file). Parity with the bash
# scripts runs where bash exists (not on Windows).

function Add-WinScripts {
    param([string]$Root, [switch]$Bash)
    foreach ($f in 'start.ps1', 'new_program.ps1', 'detach.ps1', 'waitpid.ps1', 'turn_budget.ps1') { Copy-Item (Join-Path $script:WinDir $f) (Join-Path $Root "loopster/$f") }
    if ($Bash) { foreach ($f in 'start.sh', 'new_program.sh', 'detach.sh', 'waitpid.sh', 'turn_budget.sh') { Copy-Item (Join-Path $script:KitDir $f) (Join-Path $Root "loopster/$f") } }
    git -C $Root add -A loopster; git -C $Root commit -q -m 'add scripts'
}

function Invoke-LoopScript {
    # Runs loopster/<script> (a .ps1 with pwsh, a .sh with bash) in the fixture with the clean loop environment
    # Invoke-Runner uses; output to files (a started runner inherits the handles). -Stdin: text for stdin.
    param([string]$Root, [string]$Script, [string[]]$Arguments = @(), [hashtable]$Env = @{}, [string]$Scenario = '', [string]$Stdin = $null, [int]$TimeoutSec = 90)
    $base = Split-Path -Parent $Root
    $id = [guid]::NewGuid().ToString('N').Substring(0, 8)
    $outF = Join-Path $base "s-$id.out"; $errF = Join-Path $base "s-$id.err"; $inF = Join-Path $base "s-$id.in"
    [System.IO.File]::WriteAllText($inF, $(if ($null -ne $Stdin) { $Stdin } else { '' }))
    $path = Join-Path $Root "loopster/$Script"
    $psi = [System.Diagnostics.ProcessStartInfo]::new('/bin/sh')
    if ($Script.EndsWith('.ps1')) { $exe = $script:PwshExe; $pre = @('-NoProfile', '-NonInteractive', '-File', $path) } else { $exe = 'bash'; $pre = @($path) }
    if ($IsWindows) {
        $psi = [System.Diagnostics.ProcessStartInfo]::new($exe)
        foreach ($x in @($pre + $Arguments)) { $psi.ArgumentList.Add($x) }
        $psi.RedirectStandardOutput = $true; $psi.RedirectStandardError = $true; $psi.RedirectStandardInput = $true
    }
    else {
        foreach ($x in @('-c', 'in="$1"; out="$2"; err="$3"; shift 3; exec "$@" <"$in" >"$out" 2>"$err"', 'sh', $inF, $outF, $errF, $exe) + $pre + $Arguments) { $psi.ArgumentList.Add($x) }
    }
    $psi.UseShellExecute = $false; $psi.WorkingDirectory = $Root
    foreach ($k in @($psi.Environment.Keys)) {
        if ($k -match '^(LOOPSTER_|SOFT_LIMIT$|ITERATION_TIMEOUT$|PAUSE_SECONDS$|MAX_ITERATIONS$|STALL_LIMIT$|LIMIT_|FABLE_FALLBACK_WAIT$|ENV_BACKOFF_MAX$|REPO_ROOT$|CLAUDE_CODE_)') { [void]$psi.Environment.Remove($k) }
    }
    $defaults = @{
        LOOPSTER_CLAUDE_BIN = $script:StubClaude; STUB_CLAUDE_SCENARIO = $Scenario; PAUSE_SECONDS = '0'
        LOOPSTER_POLICY = "$base/no-policy.json"; LOOPSTER_CONFIG = "$base/no-config.env"; LOOPSTER_HOME = "$base/kit-home"
        LOOPSTER_TURN_BUDGET = '0'; LOOPSTER_BOOT_ID = 'boot-test'; PYTHONDONTWRITEBYTECODE = '1'
        LOOPSTER_ADOPT = 'off'   # kit 4.10 (FEATURES 22): adoption off, so every case keeps its 4.9 programs and log
    }
    foreach ($k in $defaults.Keys) { $psi.Environment[$k] = $defaults[$k] }
    foreach ($k in $Env.Keys) { if ($null -eq $Env[$k]) { [void]$psi.Environment.Remove($k) } else { $psi.Environment[$k] = [string]$Env[$k] } }
    $p = [System.Diagnostics.Process]::Start($psi)
    if ($IsWindows) {
        $p.StandardInput.Write($(if ($null -ne $Stdin) { $Stdin } else { '' })); $p.StandardInput.Close()
        $o = $p.StandardOutput.ReadToEndAsync(); $e = $p.StandardError.ReadToEndAsync()
    }
    if (-not $p.WaitForExit($TimeoutSec * 1000)) { $p.Kill($true); throw "$Script did not finish in $TimeoutSec s" }
    $p.WaitForExit()
    if ($IsWindows) { return [pscustomobject]@{ Code = $p.ExitCode; Out = $o.Result; Err = $e.Result } }
    return [pscustomobject]@{ Code = $p.ExitCode; Out = [System.IO.File]::ReadAllText($outF); Err = [System.IO.File]::ReadAllText($errF) }
}

function Wait-Until {
    param([scriptblock]$Cond, [int]$Seconds = 30, [string]$What = 'condition')
    $end = [DateTime]::UtcNow.AddSeconds($Seconds)
    while (-not (& $Cond)) { if ([DateTime]::UtcNow -ge $end) { throw "timed out waiting for $What" }; Start-Sleep -Milliseconds 250 }
}
function Test-LockHeld {
    param([string]$Root)
    $f = Join-Path $Root 'loopster/.lock'
    if (-not [System.IO.File]::Exists($f)) { return $false }
    $h = Lock-LoopFile $f 0
    if ($null -eq $h) { return $true }
    $h.Dispose(); return $false
}

Test-Case 'start.ps1: start -> status -> stop on a fixture' {
    $root = New-RunFixture 'start one'
    Add-WinScripts $root
    # S001 must still run when -Stop lands: Windows runners spend seconds on the status call before it
    $scen = Set-StubScenario $root @(@{ sleep = 15; tick = $true; marker = 'STEP_DONE {step}' })
    $r = Invoke-LoopScript $root 'start.ps1' -Scenario $scen
    try {
        Assert-Equal 0 $r.Code "start exit (stderr: $($r.Err))"
        $lines = @($r.Out -split "`n" | ForEach-Object { $_.TrimEnd("`r") })
        Assert-Equal 'Loopster started.' $lines[0]
        Assert-True ($lines -contains 'runner: active') "runner active in: $($r.Out)"
        Assert-True ($lines -contains 'stop flag: not set') 'stop flag line'
        $env1 = [System.IO.File]::ReadAllText((Join-Path $root 'loopster/.state/start-env'))
        Assert-Match '(?m)^LOOPSTER_CLAUDE_BIN=.*stub_claude\.py$' $env1 'start-env carries the settings'
        Assert-Match '(?mi)^PATH=' $env1 'start-env carries PATH'  # Windows spells it Path
        # a second start finds the runner
        $r2 = Invoke-LoopScript $root 'start.ps1' -Scenario $scen
        Assert-Equal 0 $r2.Code
        Assert-Match "^Loopster already running $([char]0x2014) queued programs will be picked up automatically\.`n" $r2.Out 'already running'
        Wait-Until { (Test-Path (Join-Path $root 'loopster/.state/current')) } 30 'the first attempt'
        $s = Invoke-LoopScript $root 'start.ps1' @('-Status')
        Assert-Equal 0 $s.Code
        $sl = @($s.Out -split "`n" | ForEach-Object { $_.TrimEnd("`r") })
        Assert-Equal 'runner: active' $sl[0]
        Assert-True ($sl -contains "program: fix-prog $([char]0x2014) 2 unchecked step(s); next: S001") "program line in: $($s.Out)"
        Assert-True ($sl -contains 'progress: 0/2 steps (0%)') 'progress line'
        Assert-True (@($sl | Where-Object { $_ -match '^current: S001 on sonnet-high, attempt 1, started 0 min ago$' }).Count -eq 1) "current line in: $($s.Out)"
        Assert-True (@($sl | Where-Object { $_ -match "^watch: Get-Content -Wait -Tail 40 '.*loopster[/\\]loopster\.log'$" }).Count -eq 1) 'watch line'
        Assert-True ($sl -contains 'turn budget: off') 'turn budget line'
        $st = Invoke-LoopScript $root 'start.ps1' @('-Stop')
        Assert-Equal 0 $st.Code
        Assert-Equal 'stop requested: the runner stops after the current step; it stays stopped until loopster/start.ps1' $st.Out.Trim()
        Wait-Until { -not (Test-LockHeld $root) } 60 'the runner to stop'
        $msgs = @(Get-LogMessages $root)
        Assert-True ($msgs -contains 'stop requested by stop flag: stopping after the finished step; loopster/start.sh clears the flag.') "stop line in: $($msgs -join ' | ')"
        Assert-True (@($msgs | Where-Object { $_ -match '^step done: S001 ' }).Count -eq 1) 'the running step finished'
        $s2 = Invoke-LoopScript $root 'start.ps1' @('-Status')
        $sl2 = @($s2.Out -split "`n" | ForEach-Object { $_.TrimEnd("`r") })
        Assert-Equal 'runner: not running' $sl2[0]
        Assert-Equal 'stop flag: set' $sl2[1]
        Assert-True (-not ($sl2 -match '^watch: ')) 'no watch line without a runner'
        # -Steps goes to status.py
        $sp = Invoke-LoopScript $root 'start.ps1' @('-Steps')
        Assert-Equal 0 $sp.Code "steps: $($sp.Err)"
        Assert-Match 'S002' $sp.Out 'steps view names the next step'
    }
    finally {
        Invoke-LoopScript $root 'start.ps1' @('-Stop') | Out-Null
        Wait-Until { -not (Test-LockHeld $root) } 60 'the runner to stop (cleanup)'
    }
}

Test-Case 'start.ps1: -Status matches start.sh --status without a runner' {
    if (-not $script:HaveBashRun) { Write-Host '     (skipped: no bash)'; return }
    $root = New-RunFixture 'status parity' -Steps ("- [x] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: true`n" +
        "- [~] **S002** {rung:sonnet-high est:5m tok:1M} two. Verify: true`n- [ ] **S003** {rung:opus-high est:9m tok:2M} three. Verify: true`n")
    Add-WinScripts $root -Bash
    [System.IO.File]::WriteAllText((Join-Path $root 'loopster/models.conf'), "LOOPSTER_TURN_BUDGET=30`nLOOPSTER_MAX_CONTINUES=2`nLOOPSTER_WORKER_LEAN=1`nLOOPSTER_WORKER_MCP=`"a b`"`nLOOPSTER_WORKER_HOOKS=0`nLOOPSTER_RUNG_TRIAL=alternate`nLOOPSTER_OWNER_QUEUE=loopster/OQ.md`n")
    [System.IO.File]::WriteAllText((Join-Path $root 'loopster/OQ.md'), "# q`n- one`n- two`n")
    New-Item -ItemType Directory -Force (Join-Path $root 'loopster/.state'), (Join-Path $root 'loopster/queue') | Out-Null
    [System.IO.File]::WriteAllText((Join-Path $root 'loopster/.state/current'), "program=fix-prog`nstep=S003`nrung=opus-high`nattempt=1`n")
    [System.IO.File]::WriteAllText((Join-Path $root 'loopster/.state/trial'), "fix-prog S001 shifted opus-high`nfix-prog S002 control opus-high`nfix-prog S003 shifted opus-high`n")
    [System.IO.File]::WriteAllText((Join-Path $root 'loopster/queue/20260101000000-next.md'), "x`n")
    $b = Invoke-LoopScript $root 'start.sh' @('--status')
    $p = Invoke-LoopScript $root 'start.ps1' @('-Status')
    Assert-Equal 0 $p.Code "ps1 stderr: $($p.Err)"
    $mask = { param($t) ($t -replace "`r", '') -replace '(?m)^stop flag: .*\n', '' }
    Assert-Equal (& $mask $b.Out) (& $mask $p.Out) 'status lines'
    Assert-Match '(?m)^interrupted: S003 \(resumes on the next start\)$' $p.Out 'interrupted line'
    Assert-Match '(?m)^deferred: 1 \(S002\)$' $p.Out 'deferred line'
    Assert-Match '(?m)^owner queue: 2 line\(s\)$' $p.Out 'owner queue line'
}

Test-Case 'start.ps1: -Status reads lean worker from the controls overlay (4.2 S015)' {
    $root = New-RunFixture 'status overlay'
    Add-WinScripts $root -Bash:$script:HaveBashRun
    $r = Invoke-Native (Get-TestPython) @('-B', (Join-Path $root 'loopster/controls.py'), '--loop-dir', (Join-Path $root 'loopster'), 'set', 'LOOPSTER_WORKER_LEAN', '1')
    Assert-Equal 0 $r.Code "controls set: $($r.Err)"
    $p = Invoke-LoopScript $root 'start.ps1' @('-Status')
    Assert-Match '(?m)^lean worker: on \(' $p.Out 'lean worker line (ps1)'
    if ($script:HaveBashRun) {
        $b = Invoke-LoopScript $root 'start.sh' @('--status')
        Assert-Match '(?m)^lean worker: on \(' $b.Out 'lean worker line (sh)'
    }
}

Test-Case 'new_program.ps1: validation messages and exit codes match new_program.sh' {
    $root = New-RunFixture 'np check'
    Add-WinScripts $root -Bash:$script:HaveBashRun
    $base = Split-Path -Parent $root
    $hdr = "# P`n`n## Context loading`n- x`n`n## T1`n`n"
    $cases = [ordered]@{
        ok        = $hdr + "- [ ] **S001** {rung:sonnet-high} a. Verify: true`n- [ ] **S002** b. Verify: true`n"
        nohdr     = "# P`n- [ ] **S001** a. Verify: true`n"
        nosteps   = $hdr + "- [x] **S001** a. Verify: true`n"
        dup       = $hdr + "- [ ] **S001** a. Verify: true`n- [x] **S001** b. Verify: true`n- [ ] **S002** c. Verify: true`n- [ ] **S002** d. Verify: true`n"
        noverify  = $hdr + "- [ ] **S001** a.`n- [ ] **S002** b. Verify: x`n- [ ] **S003** c.`n"
        badrung   = $hdr + "- [ ] **S001** {rung:opus-max} a. Verify: true`n- [ ] **S002** {rung:gpt-high} b. Verify: true`n"
    }
    $want = @{ ok = 0; nohdr = 65; nosteps = 65; dup = 65; noverify = 65; badrung = 65 }
    foreach ($k in $cases.Keys) {
        $f = Join-Path $base "$k.md"; [System.IO.File]::WriteAllText($f, $cases[$k])
        $p = Invoke-LoopScript $root 'new_program.ps1' @('-Check', $f)
        Assert-Equal $want[$k] $p.Code "$k exit (stderr: $($p.Err))"
        if ($script:HaveBashRun) {
            $b = Invoke-LoopScript $root 'new_program.sh' @('--check', $f)
            Assert-Equal $b.Code $p.Code "$k exit vs bash"
            Assert-Equal $b.Out $p.Out "$k stdout vs bash"
            Assert-Equal ($b.Err -replace 'new_program\.sh', 'X') ($p.Err -replace 'new_program\.ps1', 'X') "$k stderr vs bash"
        }
    }
    Assert-Equal 65 (Invoke-LoopScript $root 'new_program.ps1' @('Bad_Slug', (Join-Path $base 'ok.md'))).Code 'bad slug'
    Assert-Equal 66 (Invoke-LoopScript $root 'new_program.ps1' @('good', (Join-Path $base 'none.md'))).Code 'missing file'
    Assert-Equal 64 (Invoke-LoopScript $root 'new_program.ps1' @('only-one')).Code 'usage'
}

Test-Case 'new_program.ps1: installs when idle, queues behind an active program' {
    $root = New-RunFixture 'np install' -Steps "- [x] **S001** {rung:sonnet-high} done. Verify: true`n"
    Add-WinScripts $root
    $base = Split-Path -Parent $root
    $f = Join-Path $base 'p.md'
    [System.IO.File]::WriteAllText($f, "<!-- program: old -->`n# P`n`n## Context loading`n- x`n`n## T1`n`n- [ ] **S001** {rung:sonnet-high} a. Verify: true`n- [ ] **S002** {rung:opus-high} b. Verify: true`n")
    $r = Invoke-LoopScript $root 'new_program.ps1' @('new-prog', $f, '-NoStart')
    Assert-Equal 0 $r.Code "install (stderr: $($r.Err))"
    Assert-Equal 'installed as loopster/TASKS.md (2 steps)' $r.Out.Trim()
    $t = @([System.IO.File]::ReadAllLines((Join-Path $root 'loopster/TASKS.md')))
    Assert-Equal '<!-- program: new-prog -->' $t[0]
    Assert-Equal 0 @($t | Where-Object { $_ -eq '<!-- program: old -->' }).Count 'old slug line dropped'
    $subj = @(git -C $root log --format=%s -2)
    Assert-Equal 'chore(loopster): start program new-prog' $subj[0]
    Assert-Equal 'chore(loopster): archive finished program fix-prog' $subj[1]
    Assert-Equal '' ((git -C $root status --short) -join "`n") 'tree clean after install'
    $r2 = Invoke-LoopScript $root 'new_program.ps1' @('second-prog', $f, '-NoStart')
    Assert-Equal 0 $r2.Code
    Assert-Match '^queued: .*[/\\]loopster[/\\]queue[/\\]\d{14}-second-prog\.md \(starts after new-prog and 0 other queued program\(s\)\)$' $r2.Out.Trim()
    Assert-Match 'queued program second-prog \(2 steps\) behind new-prog' ([System.IO.File]::ReadAllText((Join-Path $root 'loopster/loopster.log'))) 'log line'
    # stop flag set: -NoStart absent still does not start
    Invoke-LoopScript $root 'start.ps1' @('-Stop') | Out-Null
    $r3 = Invoke-LoopScript $root 'new_program.ps1' @('third-prog', $f)
    Assert-Equal 0 $r3.Code
    Assert-Match '(?m)^stop flag set: run loopster/start\.ps1 to resume$' $r3.Out
    Assert-True (-not (Test-LockHeld $root)) 'nothing started'
}

Test-Case 'new_program.ps1: LOOPSTER_PLAN_REVIEW=on inserts S000r once; off leaves the file as 3.x (S032)' {
    $root = New-RunFixture 'np review' -Steps "- [x] **S001** {rung:sonnet-high} done. Verify: true`n"
    Copy-Item (Join-Path $script:KitDir 'engine/plan_review.py') (Join-Path $root 'loopster/engine/plan_review.py')
    Add-WinScripts $root
    $base = Split-Path -Parent $root
    $f = Join-Path $base 'p.md'
    $body = "# P`n`n## Context loading`n- x`n`n## T1`n`n- [ ] **S001** {rung:sonnet-high} a. Verify: true`n"
    [System.IO.File]::WriteAllText($f, $body)
    $r = Invoke-LoopScript $root 'new_program.ps1' @('off-prog', $f, '-NoStart') -Env @{ LOOPSTER_CONTROLS_ACTOR = 'np-tester' }
    Assert-Equal 0 $r.Code "off install (stderr: $($r.Err))"
    # 3.x file plus the Queued-by: line new_program.ps1 stamps on line 2 since 4.8 (FEATURES 20.4).
    Assert-Equal ("<!-- program: off-prog -->`nQueued-by: np-tester`n" + $body) ([System.IO.File]::ReadAllText((Join-Path $root 'loopster/TASKS.md'))) 'off: 3.x file'
    $r2 = Invoke-LoopScript $root 'new_program.ps1' @('on-prog', $f, '-NoStart') -Env @{ LOOPSTER_PLAN_REVIEW = 'on'; LOOPSTER_PLAN_REVIEW_RUNG = 'opus-xhigh' }
    Assert-Equal 0 $r2.Code "on queue (stderr: $($r2.Err))"
    $q = @(Get-ChildItem -LiteralPath (Join-Path $root 'loopster/queue') -Filter '*-on-prog.md' -File)
    Assert-Equal 1 $q.Count 'queued file'
    $t = [System.IO.File]::ReadAllText($q[0].FullName)
    Assert-Equal 1 ([regex]::Matches($t, '(?m)^## T0 ').Count) 'one T0 section'
    Assert-Equal 1 ([regex]::Matches($t, '\*\*S000r\*\* \{rung:opus-xhigh est:10m tok:2\.2M\}').Count) 'one S000r on the rung'
    Assert-True ($t.IndexOf('**S000r**') -lt $t.IndexOf('**S001**')) 'S000r before S001'
    # A program that already has S000r is left alone.
    [System.IO.File]::WriteAllText($f, $t)
    $r3 = Invoke-LoopScript $root 'new_program.ps1' @('again-prog', $f, '-NoStart') -Env @{ LOOPSTER_PLAN_REVIEW = 'on' }
    Assert-Equal 0 $r3.Code "again (stderr: $($r3.Err))"
    $q3 = @(Get-ChildItem -LiteralPath (Join-Path $root 'loopster/queue') -Filter '*-again-prog.md' -File)
    Assert-Equal 1 ([regex]::Matches([System.IO.File]::ReadAllText($q3[0].FullName), '\*\*S000r\*\*').Count) 'still one S000r'
}

Test-Case 'start.ps1 -Undo / start.sh --undo: revert a done step, refuse an open one (S034)' {
    $shells = @(@{ S = 'start.ps1'; A = { param($id, $f) @('-Undo', $id) + $(if ($f) { @('-Force') } else { @() }) } })
    if ($script:HaveBashRun) { $shells += @{ S = 'start.sh'; A = { param($id, $f) @('--undo', $id) + $(if ($f) { @('--force') } else { @() }) } } }
    foreach ($sh in $shells) {
        $root = New-RunFixture "undo $($sh.S)"
        Add-WinScripts $root -Bash:($sh.S -eq 'start.sh')
        [System.IO.File]::WriteAllText((Join-Path $root 'code.txt'), "one`n")
        $tp = Join-Path $root 'loopster/TASKS.md'
        [System.IO.File]::WriteAllText($tp, ([System.IO.File]::ReadAllText($tp) -replace '- \[ \] \*\*S001\*\*', '- [x] **S001**'))
        git -C $root add code.txt loopster/TASKS.md; git -C $root commit -q -m 'feat(x): one [S001]'
        $r = Invoke-LoopScript $root $sh.S (& $sh.A 'S002' $false)
        Assert-Equal 3 $r.Code "$($sh.S) open step refused (out: $($r.Out) err: $($r.Err))"
        $r = Invoke-LoopScript $root $sh.S ((& $sh.A 'S001' $true) + @('--reason', 'redo'))
        Assert-Equal 0 $r.Code "$($sh.S) undo (out: $($r.Out) err: $($r.Err))"
        Assert-True (-not (Test-Path (Join-Path $root 'code.txt'))) "$($sh.S): code reverted"
        Assert-Match '(?m)^- \[ \] \*\*S001\*\*' ([System.IO.File]::ReadAllText($tp)) "$($sh.S): S001 unticked"
        Assert-Equal 'chore(loopster): owner undo S001 via cli' (git -C $root log -1 --format=%s).Trim() "$($sh.S): commit"
    }
}

Test-Case 'detach.ps1 + waitpid.ps1: detached job, pid file, log, exit codes' {
    $root = New-RunFixture 'detach one'
    Add-WinScripts $root
    $py = Get-TestPython
    $r = Invoke-LoopScript $root 'detach.ps1' @('job', $py, '-c', 'import sys,time; print("out line", flush=True); print("err line", file=sys.stderr, flush=True); time.sleep(4); print("done arg=" + sys.argv[1])', 'a b')
    Assert-Equal 0 $r.Code "detach (stderr: $($r.Err))"
    Assert-Match '^started job \(pid \d+\); log .*[/\\]loopster[/\\]job\.log$' $r.Out.Trim()
    Assert-Match '^\d+ \d+$' ([System.IO.File]::ReadAllText((Join-Path $root 'loopster/job.pid')).Trim()) 'pid file: pid and creation time'
    $w1 = Invoke-LoopScript $root 'waitpid.ps1' @('job', '1')
    Assert-Equal 124 $w1.Code 'still running'
    Assert-Match '^job \(pid \d+\) still running after 1s$' $w1.Out.Trim()
    $w2 = Invoke-LoopScript $root 'waitpid.ps1' @('job', '60')
    Assert-Equal 0 $w2.Code 'finished'
    Assert-Match '^job \(pid \d+\) finished; see .*job\.log$' $w2.Out.Trim()
    $log = [System.IO.File]::ReadAllText((Join-Path $root 'loopster/job.log'))
    Assert-Match '(?m)^out line$' $log; Assert-Match '(?m)^err line$' $log; Assert-Match '(?m)^done arg=a b$' $log
    Assert-Equal 2 (Invoke-LoopScript $root 'waitpid.ps1' @('nojob')).Code 'no pid file'
    Assert-Equal 64 (Invoke-LoopScript $root 'detach.ps1' @('only')).Code 'usage'
    # a reused pid (creation time differs) counts as finished
    [System.IO.File]::WriteAllText((Join-Path $root 'loopster/old.pid'), "$PID 12345`n")
    Assert-Equal 0 (Invoke-LoopScript $root 'waitpid.ps1' @('old', '5')).Code 'pid reuse'
}

Test-Case 'turn_budget.ps1: counts turns, tells once, same output as turn_budget.sh' {
    $root = New-RunFixture 'tb one'
    Add-WinScripts $root -Bash:$script:HaveBashRun
    $base = Split-Path -Parent $root
    $tr = Join-Path $base 'tr.jsonl'
    [System.IO.File]::WriteAllText($tr, ('{"message":{"id":"msg_A1"}}' + "`n" + '{"x":1,"id":"msg_A1"}' + "`n" + '{"id":"msg_B2"}' + "`n" + '{"id":"msg_C_3"}' + "`n"))
    $in = '{"session_id":"s","transcript_path":"' + ($tr -replace '\\', '\\') + '","hook_event_name":"PostToolUse"}'
    foreach ($kind in @('ps1') + $(if ($script:HaveBashRun) { @('sh') } else { @() })) {
        $state = Join-Path $base "state-$kind"
        $envs = @{ LOOPSTER_TURN_BUDGET = '3'; LOOPSTER_TURN_STATE = $state; LOOPSTER_STEP_ID = 'S0"07' }
        $low = Invoke-LoopScript $root "turn_budget.$kind" -Env (@{ LOOPSTER_TURN_BUDGET = '4'; LOOPSTER_TURN_STATE = $state; LOOPSTER_STEP_ID = 'S007' }) -Stdin $in
        Assert-Equal 0 $low.Code; Assert-Equal '' $low.Out "$kind below budget"
        Assert-Equal "turns=3`n" ([System.IO.File]::ReadAllText($state)) "$kind state below budget"
        $hit = Invoke-LoopScript $root "turn_budget.$kind" -Env $envs -Stdin $in
        Assert-Equal 0 $hit.Code
        $j = $hit.Out | ConvertFrom-Json
        Assert-Equal 'PostToolUse' $j.hookSpecificOutput.hookEventName
        Set-Variable -Name "msg_$kind" -Value $j.hookSpecificOutput.additionalContext
        Assert-Match '^LOOP TURN BUDGET: this session has used 3 turns \(budget 3\)\.' $j.hookSpecificOutput.additionalContext
        Assert-Match 'STEP_CONTINUE S0"07' $j.hookSpecificOutput.additionalContext
        Assert-Equal "turns=3`ntold=1`n" ([System.IO.File]::ReadAllText($state)) "$kind state told"
        $again = Invoke-LoopScript $root "turn_budget.$kind" -Env $envs -Stdin $in
        Assert-Equal '' $again.Out "$kind tells once"
        Assert-Equal "turns=3`ntold=1`n" ([System.IO.File]::ReadAllText($state)) "$kind state keeps told"
        $bad = Invoke-LoopScript $root "turn_budget.$kind" -Env $envs -Stdin 'not json'
        Assert-Equal 0 $bad.Code; Assert-Equal '' $bad.Out "$kind bad input is silent"
    }
    if ($script:HaveBashRun) { Assert-Equal $msg_sh $msg_ps1 'same message as bash' }
}

Test-Case 'runner.ps1: a hand-run runner keeps its own environment; loopster/.state/start-env is read only with -StartEnv' {
    $root = New-RunFixture 'startenv' 'env-prog'
    $state = Join-Path $root 'loopster/.state'
    New-Item -ItemType Directory -Force $state | Out-Null
    # what start.ps1 left behind from an earlier start with another claude
    [System.IO.File]::WriteAllText((Join-Path $state 'start-env'), "LOOPSTER_CLAUDE_BIN=$root/no-such-claude`nMAX_ITERATIONS=1`n")
    $r = Invoke-Runner $root (Set-StubScenario $root @(@{ tick = $true; marker = 'STEP_DONE {step}' }))
    Assert-Equal 0 $r.Code "hand-run runner: own LOOPSTER_CLAUDE_BIN and MAX_ITERATIONS (log: $((Get-LogMessages $root) -join ' | '))"
    Assert-Equal 1 @(Get-Archive $root).Count 'program ran to the end'
    Assert-Match 'LOOPSTER_CLAUDE_BIN=' ([System.IO.File]::ReadAllText((Join-Path $state 'start-env'))) 'the file is kept for start.ps1 / watchdog.ps1'
}
