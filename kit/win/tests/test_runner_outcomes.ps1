# Tests for kit/win/runner.ps1 part 2 (S018): outcomes and recovery. One test per outcome: handoff and
# escalation (with the resume note for the retry), WAITING, CONTINUE and the turn budget, Fable fallback,
# usage-limit waits, environment-fault back-off, stuck step -> diagnose step -> defer (with the owner-queue
# line), interrupted-step resume (with an interrupted runner commit). Where bash exists, the same fixture and
# scenario also run under runner.sh and the log templates and metrics outcomes must agree.
# Helpers New-RunFixture, Set-StubScenario, Invoke-Runner, Get-LogMessages, Get-Archive: test_run_loop.ps1.

function Get-Metrics {
    param([string]$Root)
    # the archived program's lines first, then loopster/metrics.jsonl (attempts after the archive)
    $files = @(@(Get-Archive $Root) | ForEach-Object { Join-Path $_.FullName 'metrics.jsonl' }) + @(Join-Path $Root 'loopster/metrics.jsonl')
    return @($files | Where-Object { Test-Path $_ } | ForEach-Object { [System.IO.File]::ReadAllLines($_) } | Where-Object { $_ } | ForEach-Object { $_ | ConvertFrom-Json })
}
function Get-MaskedLog {
    param([string]$Root)
    # the platform id's path hash and commit hashes differ between two fixtures
    @(Get-LogMessages $Root) | ForEach-Object { [regex]::Replace([regex]::Replace($_.Replace((Split-Path -Parent $Root), '<base>'), '\b(?=[0-9a-f]*[0-9])[0-9a-f]{4,}\b', 'H'), '\d+', '9') } |
        Where-Object { $_ -notmatch '^=== Loopster start:' }
}
function Invoke-Both {
    # Runs the ps1 runner on a fresh fixture; where bash exists also runner.sh on an identical one, and
    # compares the masked log messages and the metrics outcomes. Returns the ps1 fixture root and result.
    param([string]$Name, [string]$Steps = '', [object[]]$Attempts, [hashtable]$Env = @{}, [scriptblock]$Prep = $null, [int]$Code = 0, [scriptblock]$During = $null)
    $a = New-RunFixture $Name 'fix-prog' $Steps
    if ($Prep) { & $Prep $a }
    $sa = Set-StubScenario $a $Attempts
    $ra = Invoke-Runner $a $sa $Env -During $During
    Assert-Equal $Code $ra.Code "ps1 runner exit (stderr: $($ra.Err)) log: $((Get-LogMessages $a) -join ' | ')"
    if ($script:HaveBashRun) {
        $b = New-RunFixture $Name 'fix-prog' $Steps
        if ($Prep) { & $Prep $b }
        $sb = Set-StubScenario $b $Attempts
        $rb = Invoke-Runner $b $sb $Env -Bash -During $During
        Assert-Equal $Code $rb.Code "bash runner exit (stderr: $($rb.Err))"
        Assert-Equal ((Get-MaskedLog $b) -join "`n") ((Get-MaskedLog $a) -join "`n") 'log messages: bash vs ps1'
        Assert-Equal ((Get-Metrics $b | ForEach-Object { "$($_.step):$($_.outcome):$($_.rung)" }) -join ' ') ((Get-Metrics $a | ForEach-Object { "$($_.step):$($_.outcome):$($_.rung)" }) -join ' ') 'metrics outcomes: bash vs ps1'
        $script:LastBashRoot = $b
    }
    return [pscustomobject]@{ Root = $a; Scen = $sa; R = $ra; Msgs = @(Get-LogMessages $a) }
}
function Assert-Line {
    param([string[]]$Msgs, [string]$Re, [string]$What)
    Assert-True (@($Msgs | Where-Object { $_ -cmatch $Re }).Count -ge 1) "$What ($Re) in: $($Msgs -join ' | ')"
}
function Get-TaskLines { param([string]$Path) return @([System.IO.File]::ReadAllLines($Path)) }

Test-Case 'runner outcome: a handoff escalates; the retry gets a resume note with the attempt files' {
    $x = Invoke-Both 'oc handoff' -Attempts @(
        @{ progress = 'INCOMPLETE'; commit = $true; write = @{ 'half.txt' = "half`n" } },
        @{ save_note = $true; tick = $true; marker = 'STEP_DONE {step}' })
    Assert-True ($x.Msgs -contains 'step S001 not finished on sonnet-high; next attempt escalates to sonnet-xhigh.') 'escalation line'
    Assert-True ($x.Msgs -contains '--- iteration 2 [fix-prog]: step S001 (2 unchecked) on sonnet-xhigh, attempt 2 ---') 'retry one rung up'
    Assert-Equal 'S001:handoff S001:done S002:done' ((Get-Metrics $x.Root | ForEach-Object { "$($_.step):$($_.outcome)" }) -join ' ') 'metrics outcomes'
    $note = [System.IO.File]::ReadAllText("$($x.Scen).notes")
    Assert-Match '(?m)^step=S001$' $note 'note step'
    Assert-Match '(?m)^reason=an earlier attempt of this step left changes$' $note 'note reason'
    Assert-Match '(?s)attempt files \(dirty now, not dirty before;[^\n]*\n\?\? half\.txt\nforeign files changed' $note 'attempt files list half.txt'
}

Test-Case 'runner outcome: WAITING keeps the rung and is not counted' {
    $x = Invoke-Both 'oc waiting' -Attempts @(@{ progress = 'WAITING'; commit = $true }) -Env @{ MAX_ITERATIONS = '1' } -Code 3
    Assert-Equal 'fix-prog S001 0 - 0 1 0' ([System.IO.File]::ReadAllText((Join-Path $x.Root 'loopster/.state/attempts')).Trim()) 'a wait, nothing counted'
    Assert-True (-not @($x.Msgs | Where-Object { $_ -like '*escalates*' }).Count) 'no escalation'
    Assert-Equal 'waiting' (Get-Metrics $x.Root)[0].outcome
    $scen = Set-StubScenario $x.Root @(@{ tick = $true; marker = 'STEP_DONE {step}' })
    $r = Invoke-Runner $x.Root $scen @{ MAX_ITERATIONS = '1' }
    Assert-Equal 3 $r.Code 'second run'
    Assert-True (@(Get-LogMessages $x.Root) -contains '--- iteration 1 [fix-prog]: step S001 (2 unchecked) on sonnet-high, attempt 1 ---') 'same rung after the wait'
}

Test-Case 'runner outcome: a told CONTINUE gets a fresh session on the same rung; over the limit or untold it counts' {
    $x = Invoke-Both 'oc continue' -Env @{ LOOPSTER_MAX_CONTINUES = '1'; MAX_ITERATIONS = '4' } -Code 3 -Attempts @(
        @{ turn_budget = "told=1`nturns=12`n"; progress = 'CONTINUE'; commit = $true; marker = 'STEP_CONTINUE {step}' },
        @{ turn_budget = "told=1`nturns=12`n"; progress = 'CONTINUE'; commit = $true; marker = 'STEP_CONTINUE {step}' },
        @{ turn_budget = "told=0`n"; progress = 'CONTINUE'; commit = $true; marker = 'STEP_CONTINUE {step}' },
        @{ tick = $true; marker = 'STEP_DONE {step}' })
    Assert-True ($x.Msgs -contains "continue: S001 after 3 turns $([char]0x2014) fresh session on sonnet-high") 'continue line'
    Assert-True ($x.Msgs -contains '--- iteration 2 [fix-prog]: step S001 (2 unchecked) on sonnet-high, attempt 1 ---') 'same rung, not counted'
    Assert-True ($x.Msgs -contains 'continue: S001 limit LOOPSTER_MAX_CONTINUES=1 reached; counted as INCOMPLETE') 'limit line'
    Assert-True ($x.Msgs -contains 'continue: S001 claimed without a turn-budget message; counted as INCOMPLETE') 'untold line'
    Assert-True ($x.Msgs -contains '--- iteration 4 [fix-prog]: step S001 (2 unchecked) on opus-medium, attempt 3 ---') 'two counted attempts escalate twice'
    $m = @(Get-Metrics $x.Root)
    Assert-Equal 'continue handoff handoff done' (($m | ForEach-Object { $_.outcome }) -join ' ') 'outcomes'
    Assert-Equal '3' "$($m[0].turns)" 'turns recorded'
    Assert-Equal '0 1 1 1' (($m | ForEach-Object { $_.continues }) -join ' ') 'continues before each attempt'
}

Test-Case 'runner outcome: Fable at its usage limit resumes the same session on the fallback rung at once' {
    $steps = "- [ ] **S001** {rung:fable-high est:5m tok:1M} one. Verify: true`n- [ ] **S002** {rung:opus-high est:9m tok:2M} two. Verify: true`n"
    $x = Invoke-Both 'oc fable' -Steps $steps -Attempts @(
        @{ is_error = $true; exit = 1; session_id = 'sess-fable'; stdout_tail = "You've hit your usage limit $([char]0xB7) resets 3pm (UTC)" },
        @{ tick = $true; marker = 'STEP_DONE {step}' })
    Assert-Line $x.Msgs '^Fable usage limit reached at step S001; continuing the same session on opus-xhigh now \(Fable skipped for \d+ min\)\.$' 'fable line'
    $mins = [int]([regex]::Match(($x.Msgs -join "`n"), 'Fable skipped for (\d+) min').Groups[1].Value)
    Assert-True ($mins -ge 1 -and $mins -le 1441) "skip minutes from the reset time ($mins)"
    Assert-True ($x.Msgs -contains '--- iteration 1 [fix-prog]: step S001 (2 unchecked) on opus-xhigh, attempt 1, resumed ---') 'resumed on the fallback'
    $args2 = @([System.IO.File]::ReadAllLines("$($x.Scen).args"))[1]
    Assert-Match '<--resume><sess-fable>' $args2 'same session'
    Assert-Match '<--model><opus><--effort><xhigh>' $args2 'fallback rung'
    $until = [long]([System.IO.File]::ReadAllText((Join-Path $x.Root 'loopster/.state/fable-blocked-until')).Trim())
    Assert-True ($until -gt [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()) 'Fable blocked until its reset'
    Assert-Equal 'limit_fable done done' ((Get-Metrics $x.Root | ForEach-Object { $_.outcome }) -join ' ')
}

Test-Case 'runner outcome: an account usage limit waits and retries; past LIMIT_MAX_WAITS the runner stops (exit 6)' {
    $root = New-RunFixture 'oc limit'
    $scen = Set-StubScenario $root @(@{ is_error = $true; exit = 1; stdout_tail = 'Claude usage limit reached.' })
    $r = Invoke-Runner $root $scen @{ LIMIT_FALLBACK_WAIT = '1s'; LIMIT_MAX_WAITS = '1' }
    Assert-Equal 6 $r.Code "exit (stderr: $($r.Err))"
    $msgs = @(Get-LogMessages $root)
    Assert-Line $msgs '^account usage limit reached; waiting 1 min \(until \d\d:\d\d UTC\), then retrying step S001 \(wait 1/1\)\.$' 'wait line'
    Assert-Equal 'usage limit still in force after 1 waits; stopping.' $msgs[-1]
    Assert-Equal 2 @($msgs | Where-Object { $_ -eq '--- iteration 1 [fix-prog]: step S001 (2 unchecked) on sonnet-high, attempt 1 ---' }).Count 'not counted, same rung'
    $m = @(Get-Metrics $root)
    Assert-Equal 'limit limit' (($m | ForEach-Object { $_.outcome }) -join ' ')
    Assert-Equal '1' "$($m[0].wait_secs)" 'wait_secs'
    Assert-True (-not (Test-Path (Join-Path $root 'loopster/.state/wait'))) 'wait state cleared'
    Assert-True (-not (Test-Path (Join-Path $root 'loopster/.state/attempts'))) 'nothing counted'
}

Test-Case 'runner outcome: environment faults back off and retry on the same rung (worker, probe, API)' {
    $probe = 'test -f .git/probe-ok || { touch .git/probe-ok; exit 1; }'
    $x = Invoke-Both 'oc env' -Env @{ ENV_BACKOFF_MAX = '1s' } -Attempts @(
        @{ progress = 'ENV_FAULT'; probe = $probe; commit = $true; marker = 'LOOPSTER_ENV_FAULT' },
        @{ is_error = $true; exit = 1; stdout_tail = 'API Error: 529 {"type":"overloaded_error"}' },
        @{ tick = $true; marker = 'STEP_DONE {step}' })
    Assert-Line $x.Msgs '^environment fault \(worker: worker reported LOOPSTER_ENV_FAULT, see loopster/PROGRESS\.md\); waiting 1 min \(until \d\d:\d\d UTC\), then retrying step S001 on sonnet-high \(wait 1\)\.$' 'worker fault'
    Assert-True ($x.Msgs -contains "environment fault (probe: $probe exited 1); waiting 1 min (until $([regex]::Match(($x.Msgs -join "`n"), 'probe: .*until (\d\d:\d\d UTC)').Groups[1].Value)), then retrying step S001 on sonnet-high (wait 2).") 'probe fault'
    Assert-True ($x.Msgs -contains "environment probe passed for step S001: $probe") 'probe passed'
    Assert-Line $x.Msgs '^environment fault \(api: API Error: 529 \{"type":"overloaded_error"\} \); waiting 1 min .* \(wait 3\)\.$' 'api fault'
    Assert-Equal 3 @($x.Msgs | Where-Object { $_ -eq '--- iteration 1 [fix-prog]: step S001 (2 unchecked) on sonnet-high, attempt 1 ---' }).Count 'never counted or escalated'
    $m = @(Get-Metrics $x.Root)
    Assert-Equal 'env_fault:worker env_fault:api done done' (($m | ForEach-Object { "$($_.outcome)$(if ($_.PSObject.Properties.Name -contains 'env_kind') { ':' + $_.env_kind })" }) -join ' ')
}

Test-Case 'runner outcome: a stuck step gets a diagnose step; a stuck diagnosis defers it and its dependents' {
    # kit 4.2 (FEATURES 14.1): S002 depends on S001 through the old Dependents line, S003 on S002 through the
    # graph (after:S002), so both are deferred; S004 (par) depends on nothing and runs.
    $steps = "- [ ] **S001** {rung:sonnet-high est:5m tok:1M par} one. Verify: true`n  - Dependents: S002`n" +
        "- [ ] **S002** {rung:opus-high est:9m tok:2M par} two. Verify: true`n- [ ] **S003** {rung:sonnet-high est:5m tok:1M after:S002} three. Verify: true`n" +
        "- [ ] **S004** {rung:sonnet-high est:5m tok:1M par} four. Verify: true`n"
    $x = Invoke-Both 'oc stuck' -Steps $steps -Attempts @(@{ marker = 'LOOPSTER_STUCK' }, @{ marker = 'LOOPSTER_STUCK' }, @{ tick = $true; marker = 'STEP_DONE {step}' })
    Assert-True ($x.Msgs -contains 'step S001 stuck (worker printed LOOPSTER_STUCK); inserted S001dx before it') 'diagnose inserted'
    Assert-Line $x.Msgs '^--- iteration 2 \[fix-prog\]: step S001dx \(5 unchecked\) on [a-z]+-[a-z]+, attempt 1 ---$' 'diagnose step runs next'
    Assert-True ($x.Msgs -contains 'step S001 stuck (worker printed LOOPSTER_STUCK): diagnosis S001dx stuck') 'defer reason'
    Assert-True ($x.Msgs -contains 'deferred: S001 S001dx S002 S003') 'deferred list'
    $subj = @(git -C $x.Root log --format=%s)
    Assert-True ($subj -contains 'chore(loopster): diagnose S001') 'diagnose commit'
    Assert-True ($subj -contains 'chore(loopster): defer S001') 'defer commit'
    $t = Get-TaskLines (Join-Path (Get-Archive $x.Root)[0].FullName 'TASKS.md')
    $today = [DateTime]::UtcNow.ToString('yyyy-MM-dd')
    $i = [array]::IndexOf($t, ($t | Where-Object { $_ -like '- `[~`] `*`*S001dx`*`* *' }))
    Assert-True ($i -ge 0) 'S001dx deferred'
    Assert-Equal "  - Deferred ${today}: diagnosis S001dx stuck" $t[$i + 1] 'deferred line under S001dx'
    $j = [array]::IndexOf($t, ($t | Where-Object { $_ -like '- `[~`] `*`*S001`*`* *' }))
    Assert-Equal '  - Dependents: S002' $t[$j + 1]
    Assert-Equal "  - Deferred ${today}: diagnosis S001dx stuck" $t[$j + 2] 'deferred line after the notes'
    Assert-True ($t -contains "  - Deferred ${today}: depends on deferred S001") 'dependent deferred'
    $k = [array]::IndexOf($t, ($t | Where-Object { $_ -like '- `[~`] `*`*S003`*`* *' }))
    Assert-Equal "  - Deferred ${today}: depends on deferred S001" $t[$k + 1] 'graph dependent S003 deferred'
    Assert-True (@($t | Where-Object { $_ -like '- `[x`] `*`*S004`*`* *' }).Count -eq 1) 'runner moved on to S004'
    $q = Get-TaskLines (Join-Path $x.Root 'loopster/OWNER_QUEUE.md')
    Assert-Equal '# Owner queue' $q[0]
    Assert-Equal "- $today $([char]0xB7) one. Verify: true $([char]0xB7) fix-prog S001 $([char]0xB7) owner: review the deferred step, its diagnosis S001dx and dependents S002 S003 $([char]0xB7) meanwhile: 0/5 steps of fix-prog completed; the runner moved on" $q[-1] 'owner-queue line'
    Assert-Equal 'clean' $(if ($null -eq (git -C $x.Root status --porcelain)) { 'clean' } else { 'dirty' }) 'tree clean'
}

Test-Case 'runner outcome: an interrupted attempt resumes on its rung; a second interruption counts' {
    $prep1 = {
        param($root)
        $st = Join-Path $root 'loopster/.state'; New-Item -ItemType Directory -Force $st | Out-Null
        $t0 = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - 100
        [System.IO.File]::WriteAllText("$st/current", "program=fix-prog`nstep=S001`nrung=sonnet-xhigh`nbase_rung=sonnet-high`nattempt=2`nresumed=0`nstarted=$t0`nboot_id=other-boot`nplanned_rung=sonnet-xhigh`ntrial_arm=off`n")
        [System.IO.File]::WriteAllText("$st/current.dirty", '')
        [System.IO.File]::WriteAllText("$root/half.txt", "half`n")
        [System.IO.File]::WriteAllText("$root/loopster/OWNER_QUEUE.md", "# Owner queue`nx`n")
        [System.IO.File]::WriteAllText("$st/runner-commit", "msg=chore(loopster): defer S009`npath=loopster/OWNER_QUEUE.md`n")
    }
    $x = Invoke-Both 'oc resume' -Prep $prep1 -Env @{ MAX_ITERATIONS = '1' } -Code 3 -Attempts @(@{ save_note = $true; tick = $true; marker = 'STEP_DONE {step}' })
    Assert-True ($x.Msgs -contains 'completed an interrupted runner commit (chore(loopster): defer S009): loopster/OWNER_QUEUE.md') 'runner commit completed'
    Assert-True (@(git -C $x.Root log --format=%s) -contains 'chore(loopster): complete interrupted runner commit (chore(loopster): defer S009)') 'commit subject'
    Assert-Line $x.Msgs '^resuming step S001 \(interrupted at \d{4}-\d\d-\d\d \d\d:\d\d UTC\)$' 'resume line'
    Assert-True ($x.Msgs -contains '--- iteration 1 [fix-prog]: step S001 (2 unchecked) on sonnet-xhigh, attempt 1 ---') 'resumed on its rung, not counted'
    $note = [System.IO.File]::ReadAllText("$($x.Scen).notes")
    Assert-Match '(?m)^reason=interrupted \(the runner or the machine stopped during the attempt\)$' $note 'note reason'
    Assert-Match '(?m)^rung=sonnet-xhigh$' $note 'note rung'
    Assert-Match '(?s)attempt files \([^\n]*\n\?\? half\.txt\n' $note 'attempt files'

    $prep2 = {
        param($root)
        & $prep1 $root
        Remove-Item "$root/loopster/.state/runner-commit", "$root/loopster/OWNER_QUEUE.md"
        [System.IO.File]::WriteAllText("$root/loopster/.state/interrupts", "fix-prog S001 1`n")
    }
    $y = Invoke-Both 'oc resume2' -Prep $prep2 -Env @{ MAX_ITERATIONS = '1' } -Code 3 -Attempts @(@{ tick = $true; marker = 'STEP_DONE {step}' })
    Assert-True ($y.Msgs -contains 'step S001 interrupted 2 times: this interruption counts as a failed attempt; next attempt escalates to opus-medium.') 'second interruption counted'
    Assert-True ($y.Msgs -contains '--- iteration 1 [fix-prog]: step S001 (2 unchecked) on opus-medium, attempt 2 ---') 'escalated retry'
    Assert-Equal 'interrupted done' ((Get-Metrics $y.Root | ForEach-Object { $_.outcome }) -join ' ')
}

Test-Case 'runner outcome: the rung trial shifts a step one rung down and records its arm' {
    $x = Invoke-Both 'oc trial' -Env @{ LOOPSTER_RUNG_TRIAL = 'all' } -Attempts @(@{ tick = $true; marker = 'STEP_DONE {step}' })
    Assert-True ($x.Msgs -contains 'trial: S001 shifted sonnet-high -> sonnet-medium') 'trial line'
    Assert-True ($x.Msgs -contains '--- iteration 1 [fix-prog]: step S001 (2 unchecked) on sonnet-medium, attempt 1 ---') 'runs one rung down'
    Assert-Equal 'shifted:sonnet-high shifted:opus-high' ((Get-Metrics $x.Root | ForEach-Object { "$($_.trial_arm):$($_.tag_rung)" }) -join ' ') 'arm and tag rung recorded'
}
