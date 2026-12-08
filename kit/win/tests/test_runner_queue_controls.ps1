# Tests for kit/win/runner.ps1 part 3 (S019): program archive and queue advance (archive layout identical
# to runner.sh's), stop after a program, the 3.7 controls: owner requests applied between attempts, owner
# hold, run windows, budget guards, machine policy and slots, the attempt watchdog (owner kill retry / stop /
# defer, relative cap, token cap) and the upgrade hand-over at a step boundary. Where bash exists, the same
# fixture and scenario also run under runner.sh and the masked log lines and metrics outcomes must agree.
# Runs after both (file order). Helpers: test_run_loop.ps1 (New-RunFixture, Set-StubScenario, Invoke-Runner, Get-LogMessages, Get-Archive)
# and test_runner_outcomes.ps1 (Invoke-Both, Get-Metrics, Assert-Line).

function Get-ArchiveLayout {
    # every file under loopster/archive (stamp masked) with a hash of its masked text, plus the commit subjects
    param([string]$Root)
    $arc = Join-Path $Root 'loopster/archive'
    $rows = foreach ($f in @(Get-ChildItem -Recurse -File $arc | Sort-Object FullName)) {
        $rel = [System.IO.Path]::GetRelativePath($arc, $f.FullName).Replace('\', '/')
        $rel = [regex]::Replace($rel, '^\d{8}-\d{4}-', 'STAMP-')
        $t = [System.IO.File]::ReadAllText($f.FullName)
        if ($f.Name -eq 'metrics.jsonl') { $t = (@($t.Trim() -split "`n") | ForEach-Object { (($_ | ConvertFrom-Json).PSObject.Properties.Name | Sort-Object) -join ',' }) -join "`n" }
        else { $t = [regex]::Replace($t, '\d+', '9') }
        "$rel $($t.Length) $([regex]::Matches($t, "`n").Count)"
    }
    $subj = (git -C $Root log --format=%s) -join ' | '
    return (@($rows) -join "`n") + "`n" + [regex]::Replace($subj, '\d+', '9')
}
function Wait-Kind {
    # true when loopster/.state/wait shows <kind>
    param([string]$Root, [string]$Kind)
    $w = Join-Path $Root 'loopster/.state/wait'
    return (Test-Path $w) -and ([System.IO.File]::ReadAllText($w) -match "(?m)^kind=$Kind$")
}
function Set-StopFlag { param([string]$Root) [System.IO.File]::WriteAllBytes((Join-Path $Root '.git/loop-stop'), [byte[]]@()) }
$script:OwnerKillOnce = {
    # writes .state/owner_kill once for the running attempt (mode from <base>/kill-mode)
    param($r)
    $base = Split-Path -Parent $r
    $cur = Join-Path $r 'loopster/.state/current'
    if ((Test-Path "$base/kill-sent") -or -not (Test-Path $cur)) { return }
    $c = [System.IO.File]::ReadAllText($cur)
    if ($c -notmatch '(?m)^worker_pid=') { return }
    $started = [regex]::Match($c, '(?m)^started=(\d+)').Groups[1].Value
    $step = [regex]::Match($c, '(?m)^step=(\S+)').Groups[1].Value
    $mode = [System.IO.File]::ReadAllText("$base/kill-mode").Trim()
    [System.IO.File]::WriteAllText((Join-Path $r 'loopster/.state/owner_kill'), "program=fix-prog`nstep=$step`nstarted=$started`nmode=$mode`nby=tester`n")
    [System.IO.File]::WriteAllText("$base/kill-sent", '1')
}

Test-Case 'runner controls: queue advance archives each program with the same layout as runner.sh' {
    $prep = {
        param($r)
        $q = Join-Path $r 'loopster/queue'; New-Item -ItemType Directory -Force $q | Out-Null
        [System.IO.File]::WriteAllText((Join-Path $q '001-second.md'), "<!-- program: second -->`n# Loop tasks - second`n`n## T1 - x`n`n- [ ] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: true`n")
    }
    $x = Invoke-Both 'cq queue' -Steps "- [ ] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: true`n" -Prep $prep -Attempts @(
        @{ tick = $true; marker = 'STEP_DONE {step}' }, @{ tick = $true; marker = 'STEP_DONE {step}' })
    Assert-Line $x.Msgs '^archived program fix-prog -> loopster/archive/\d{8}-\d{4}-fix-prog$' 'first archive'
    Assert-Line $x.Msgs '^started program second \(1 steps\)$' 'queued program started'
    Assert-Line $x.Msgs '^archived program second -> loopster/archive/\d{8}-\d{4}-second$' 'second archive'
    Assert-Equal 2 @(Get-Archive $x.Root).Count 'two archives'
    Assert-True (-not (Test-Path (Join-Path $x.Root 'loopster/queue/001-second.md'))) 'queue entry consumed'
    if ($script:HaveBashRun) { Assert-Equal (Get-ArchiveLayout $script:LastBashRoot) (Get-ArchiveLayout $x.Root) 'archive layout and commits: bash vs ps1' }
}

Test-Case 'runner controls: stop after program archives it, leaves the queue and exits 7' {
    $prep = {
        param($r)
        $q = Join-Path $r 'loopster/queue'; New-Item -ItemType Directory -Force $q | Out-Null
        [System.IO.File]::WriteAllText((Join-Path $q '001-second.md'), "<!-- program: second -->`n# Loop tasks - second`n`n## T1 - x`n`n- [ ] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: true`n")
        New-Item -ItemType Directory -Force (Join-Path $r 'loopster/.state') | Out-Null
        [System.IO.File]::WriteAllText((Join-Path $r 'loopster/.state/owner_stop_after_program'), "program=current`n")
    }
    $x = Invoke-Both 'cq stopafter' -Steps "- [ ] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: true`n" -Prep $prep -Code 7 -Attempts @(
        @{ tick = $true; marker = 'STEP_DONE {step}' })
    Assert-Line $x.Msgs '^stop after program fix-prog: archived; owner asked to stop after it \(the next queued' 'stop-after line'
    Assert-True (Test-Path (Join-Path $x.Root 'loopster/queue/001-second.md')) 'queued program left for the next start'
    if ($script:HaveBashRun) { Assert-Equal (Get-ArchiveLayout $script:LastBashRoot) (Get-ArchiveLayout $x.Root) 'archive layout: bash vs ps1' }
}

Test-Case 'runner controls: an owner request is applied between attempts and logged' {
    $prep = {
        param($r)
        $py = Get-TestPython
        $q = Invoke-Native $py @('-B', (Join-Path $r 'loopster/controls.py'), '--loop-dir', (Join-Path $r 'loopster'), 'request', 'note', '--step', 'S002', '--text', 'from the owner', '--no-apply') -WorkingDirectory $r
        Assert-Equal 0 $q.Code "request: $($q.Err)"
    }
    $x = Invoke-Both 'cq request' -Prep $prep -Attempts @(@{ tick = $true; marker = 'STEP_DONE {step}' }, @{ tick = $true; marker = 'STEP_DONE {step}' })
    Assert-Line $x.Msgs '^controls: ' 'controls apply line'
    $t = [System.IO.File]::ReadAllText((Join-Path (Get-Archive $x.Root)[0].FullName 'TASKS.md'))
    Assert-Match 'from the owner' $t 'note written under S002'
    Assert-Equal 0 @(Get-ChildItem (Join-Path $x.Root 'loopster/.state/requests') -Filter '*.json' -File -ErrorAction SilentlyContinue).Count 'request consumed'
}

Test-Case 'runner controls: an owner hold waits, then expires and the step runs' {
    $prep = {
        param($r)
        New-Item -ItemType Directory -Force (Join-Path $r 'loopster/.state') | Out-Null
        # 8 s: the runner must still find the hold when it starts on a busy machine (run.ps1 -Jobs); with 3 s it had expired
        $u = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() + 8
        [System.IO.File]::WriteAllText((Join-Path $r 'loopster/.state/owner_hold'), "until=$u`nreason=lunch`n")
    }
    $x = Invoke-Both 'cq hold' -Prep $prep -Attempts @(@{ tick = $true; marker = 'STEP_DONE {step}' }, @{ tick = $true; marker = 'STEP_DONE {step}' })
    Assert-Line $x.Msgs '^owner hold \(lunch\) until \d{4}-\d\d-\d\d \d\d:\d\d UTC$' 'hold line'
    Assert-Line $x.Msgs '^owner hold expired \(.* UTC\); removed$' 'expired line'
    Assert-True (-not (Test-Path (Join-Path $x.Root 'loopster/.state/wait'))) 'wait state cleared'
}

Test-Case 'runner controls: outside the run window the runner waits (wait file kind=window) until stopped' {
    $t = [DateTime]::UtcNow.AddHours(6); $h = "$($t.ToString('HH:mm'))-$($t.AddMinutes(1).ToString('HH:mm'))"
    $x = Invoke-Both 'cq window' -Env @{ LOOPSTER_RUN_WINDOWS = "daily $h"; LOOPSTER_RUN_TZ = 'UTC' } -Code 7 -Attempts @(@{ tick = $true }) -During {
        param($r) if (Wait-Kind $r 'window') { Set-StopFlag $r } }
    Assert-Line $x.Msgs "^outside run window, next start \d{4}-\d\d-\d\d \d\d:\d\d UTC \(windows daily $h, zone UTC\)$" 'window line'
    Assert-True (-not (Test-Path "$($x.Scen).args")) 'no worker started'
}

Test-Case 'runner controls: bad run windows fail open with one log line' {
    $x = Invoke-Both 'cq badwin' -Env @{ LOOPSTER_RUN_WINDOWS = 'garbage' } -Attempts @(@{ tick = $true; marker = 'STEP_DONE {step}' }, @{ tick = $true; marker = 'STEP_DONE {step}' })
    Assert-Equal 1 @($x.Msgs | Where-Object { $_ -like 'run windows ignored: *' -or $_ -like 'controls: *garbage*' }).Count 'one line'
    Assert-Equal 2 @(Get-Metrics $x.Root | Where-Object { $_.outcome -eq 'done' }).Count 'both steps ran'
}

Test-Case 'runner controls: a program token budget trips the guard (owner-queue line) and waits' {
    $x = Invoke-Both 'cq budget' -Env @{ LOOPSTER_PROGRAM_TOKEN_BUDGET = '5' } -Code 7 -Attempts @(@{ tick = $true; marker = 'STEP_DONE {step}' }, @{ tick = $true }) -During {
        param($r) if ((Wait-Kind $r 'budget') -or (Wait-Kind $r 'guard')) { Set-StopFlag $r } }
    Assert-Line $x.Msgs '^guard: program token budget 5 reached .*; waiting until the owner raises or clears LOOPSTER_PROGRAM_TOKEN_BUDGET$' 'guard line'
    Assert-Match 'owner: raise or clear LOOPSTER_PROGRAM_TOKEN_BUDGET' ([System.IO.File]::ReadAllText((Join-Path $x.Root 'loopster/OWNER_QUEUE.md'))) 'owner-queue line'
    Assert-Equal 'chore(loopster): guard LOOPSTER_PROGRAM_TOKEN_BUDGET tripped' (git -C $x.Root log -1 --format=%s) 'committed'
    Assert-Equal 1 @(Get-Metrics $x.Root).Count 'S002 never started'
}

Test-Case 'runner controls: the machine policy slot is waited for, taken and released' {
    $script:SlotHold = $null
    $prep = {
        param($r)
        $base = Split-Path -Parent $r
        [System.IO.File]::WriteAllText("$base/policy.json", '{"max_active_workers": 1}')
        $script:SlotHold = Lock-LoopFile "$base/slots/slot-0.lock" 0
    }
    $during = { param($r) if ($script:SlotHold -and (Wait-Kind $r 'slot')) { $script:SlotHold.Dispose(); $script:SlotHold = $null } }
    $root = New-RunFixture 'cq slot'
    & $prep $root
    $base = Split-Path -Parent $root
    $r = Invoke-Runner $root (Set-StubScenario $root @(@{ tick = $true; marker = 'STEP_DONE {step}' }, @{ tick = $true; marker = 'STEP_DONE {step}' })) @{ LOOPSTER_POLICY = "$base/policy.json" } -During $during
    if ($script:SlotHold) { $script:SlotHold.Dispose() }
    Assert-Equal 0 $r.Code "runner exit: $($r.Err)"
    $msgs = @(Get-LogMessages $root)
    Assert-Line $msgs '^machine policy: max_active_workers=1, rank 0 \(.+\), plan_guard weekly=0 5h=0 \(.*policy\.json\)$' 'policy line'
    Assert-Line $msgs '^waiting for a machine slot \(1 of 1 busy\); rank 0 in the machine policy$' 'slot wait line'
    Assert-Line $msgs '^machine slot 0 of 1 taken after waiting \d+s$' 'taken after waiting'
    Assert-Equal 2 @($msgs | Where-Object { $_ -eq 'machine slot 0 released' }).Count 'released after each attempt'
    if ($script:HaveBashRun) {
        $b = New-RunFixture 'cq slot'
        & $prep $b
        $bb = Split-Path -Parent $b
        $rb = Invoke-Runner $b (Set-StubScenario $b @(@{ tick = $true; marker = 'STEP_DONE {step}' }, @{ tick = $true; marker = 'STEP_DONE {step}' })) @{ LOOPSTER_POLICY = "$bb/policy.json" } -Bash -During $during
        if ($script:SlotHold) { $script:SlotHold.Dispose(); $script:SlotHold = $null }
        Assert-Equal 0 $rb.Code "bash exit: $($rb.Err)"
        Assert-Equal ((Get-MaskedLog $b) -join "`n") ((Get-MaskedLog $root) -join "`n") 'log messages: bash vs ps1'
    }
}

Test-Case 'runner controls: owner kill retry runs the step again on the same rung, not counted' {
    $prep = { param($r) [System.IO.File]::WriteAllText("$(Split-Path -Parent $r)/kill-mode", 'retry') }
    $x = Invoke-Both 'cq kretry' -Prep $prep -During $script:OwnerKillOnce -Attempts @(
        @{ sleep = 30; tick = $true }, @{ tick = $true; marker = 'STEP_DONE {step}' }, @{ tick = $true; marker = 'STEP_DONE {step}' })
    Assert-Line $x.Msgs '^attempt watchdog: owner kill \(mode retry, by tester\); killing step S001 \(worker \d+ and its processes\)$' 'watchdog line'
    Assert-Line $x.Msgs '^iteration 1: worker killed by the attempt watchdog \(owner_kill retry\) after \d+s\.$' 'iteration line'
    Assert-Line $x.Msgs '^owner kill \(mode retry\): step S001 runs again on sonnet-high \(not counted\)\.$' 'retry line'
    Assert-Equal 'S001:owner_kill S001:done S002:done' ((Get-Metrics $x.Root | ForEach-Object { "$($_.step):$($_.outcome)" }) -join ' ') 'outcomes'
}

Test-Case 'runner controls: owner kill stop sets the stop flag and exits 7; defer defers the step' {
    $prep = { param($r) [System.IO.File]::WriteAllText("$(Split-Path -Parent $r)/kill-mode", 'stop') }
    $x = Invoke-Both 'cq kstop' -Prep $prep -During $script:OwnerKillOnce -Code 7 -Attempts @(@{ sleep = 30; tick = $true })
    Assert-Line $x.Msgs '^owner kill \(mode stop\): step S001 not counted; stop flag set' 'stop line'
    Assert-True (Test-Path (Join-Path $x.Root '.git/loop-stop')) 'stop flag'
    $prep = { param($r) [System.IO.File]::WriteAllText("$(Split-Path -Parent $r)/kill-mode", 'defer') }
    # par: S002 does not depend on S001, so deferring S001 (kit 4.2: with its graph dependents) leaves S002 to run
    $two = "- [ ] **S001** {rung:sonnet-high est:5m tok:1M par} one. Verify: true`n- [ ] **S002** {rung:opus-high est:9m tok:2M par} two. Verify: true`n"
    $x = Invoke-Both 'cq kdefer' -Steps $two -Prep $prep -During $script:OwnerKillOnce -Attempts @(@{ sleep = 30; tick = $true }, @{ tick = $true; marker = 'STEP_DONE {step}' })
    Assert-Match '(?m)^- \[~\] \*\*S001\*\*' ([System.IO.File]::ReadAllText((Join-Path (Get-Archive $x.Root)[0].FullName 'TASKS.md'))) 'S001 deferred'
    Assert-Equal 'S001:owner_kill S002:done' ((Get-Metrics $x.Root | ForEach-Object { "$($_.step):$($_.outcome)" }) -join ' ') 'outcomes'
}

Test-Case 'runner controls: the relative cap and the token cap kill the attempt and count it' {
    $x = Invoke-Both 'cq relcap' -Env @{ LOOPSTER_RELATIVE_CAP = '0.01'; LOOPSTER_RELATIVE_CAP_FLOOR = '1s'; MAX_ITERATIONS = '1' } -Code 3 -Attempts @(@{ sleep = 30; tick = $true })
    Assert-Line $x.Msgs "^attempt watchdog: relative cap 3s reached \(0\.01 $([char]0xD7) est 300s, floor 1s\); killing step S001" 'relative cap line'
    Assert-Line $x.Msgs '^step S001 not finished on sonnet-high; next attempt escalates to sonnet-xhigh\.$' 'counted'
    Assert-Equal 'relative_cap' (Get-Metrics $x.Root)[0].outcome
    $x = Invoke-Both 'cq tokcap' -Env @{ LOOPSTER_STEP_TOKEN_CAP = '0.00001'; LOOPSTER_TOKEN_CAP_EVERY = '1'; MAX_ITERATIONS = '1' } -Code 3 -Attempts @(@{ sleep = 30; tick = $true })
    Assert-Line $x.Msgs '^attempt watchdog: token cap 10 reached \(\d+ tokens so far\); killing step S001' 'token cap line'
    Assert-Equal 'token_cap' (Get-Metrics $x.Root)[0].outcome
}

Test-Case 'runner controls: an upgrade request hands over to the helper at a step boundary (exit 9)' {
    $root = New-RunFixture 'cq upgrade'
    $base = Split-Path -Parent $root
    New-Item -ItemType Directory -Force (Join-Path $root 'loopster/.state'), "$base/kit-home" | Out-Null
    [System.IO.File]::WriteAllText((Join-Path $root 'loopster/.state/owner_upgrade'), "at=step`n")
    $scen = Set-StubScenario $root @(@{ tick = $true })
    $r = Invoke-Runner $root $scen @{ MAX_ITERATIONS = '1' }
    Assert-Equal 3 $r.Code "no helper: carries on ($($r.Err))"
    Assert-Line @(Get-LogMessages $root) '^upgrade requested at step boundary, but loopster/upgrade_helper\.ps1 is missing; request removed \(run .*install\.ps1 by hand while the runner is stopped\)$' 'missing helper line'
    [System.IO.File]::WriteAllText((Join-Path $root 'loopster/.state/owner_upgrade'), "at=step`n")
    [System.IO.File]::WriteAllText((Join-Path $root 'loopster/upgrade_helper.ps1'), "param(`$Repo, `$RunnerPid)`n[System.IO.File]::WriteAllText('$base/helper-ran', `"`$Repo `$RunnerPid`")`n")
    [System.IO.File]::WriteAllText((Join-Path $root 'loopster/KIT_VERSION'), "3.9.0`n")
    [System.IO.File]::WriteAllText("$base/kit-home/VERSION", "4.0.0`n")
    $r = Invoke-Runner $root $scen
    Assert-Equal 9 $r.Code "upgrade exit ($($r.Err))"
    $msgs = @(Get-LogMessages $root)
    Assert-Line $msgs '^upgrade requested at step boundary: 3\.9\.0 -> 4\.0\.0; handing over to the upgrade helper$' 'hand-over line'
    Assert-Line $msgs '^upgrade: runner exits \(code 9\) for the upgrade; the helper restarts it$' 'exit line'
    $pend = [System.IO.File]::ReadAllText((Join-Path $root 'loopster/.state/upgrade-pending'))
    Assert-Match '(?m)^from=3\.9\.0$' $pend; Assert-Match '(?m)^to=4\.0\.0$' $pend; Assert-Match '(?m)^at=step$' $pend
    Assert-True (-not (Test-Path (Join-Path $root 'loopster/.state/owner_upgrade'))) 'request removed'
    $deadline = [DateTime]::UtcNow.AddSeconds(20)
    while (-not (Test-Path "$base/helper-ran") -and [DateTime]::UtcNow -lt $deadline) { Start-Sleep -Milliseconds 200 }
    Assert-Match ([regex]::Escape($root) + ' \d+$') ([System.IO.File]::ReadAllText("$base/helper-ran")) 'helper ran detached with repo and runner pid'
}
