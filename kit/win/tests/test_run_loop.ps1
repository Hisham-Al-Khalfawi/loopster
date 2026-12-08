# Tests for kit/win/runner.ps1 part 1 (S017): main loop, step selection, worker launch (prompt on stdin,
# model and effort, stream-json capture), soft limit, safety-cap tree kill, step done, one metrics line per
# attempt, program archive at the end. The runner runs as its own pwsh process on a fixture repository with
# the stub claude. Parity with kit/runner.sh (status.py table, metrics keys) runs where bash exists.
$script:KitDir = Split-Path -Parent $script:WinDir
$script:HaveBashRun = [bool](Get-Command bash -CommandType Application -ErrorAction SilentlyContinue) -and -not $IsWindows
$script:PwshExe = (Get-Process -Id $PID).Path

function New-RunFixture {
    # A git repository (with a bare remote) whose loopster/ holds the installed kit files (flat, as install.sh
    # copies them) and a two-step program. Returns the repository root as git prints it.
    param([string]$Name = 'repo', [string]$Slug = 'fix-prog', [string]$Steps = '')
    $base = New-TestDir
    $root = Join-Path $base $Name
    $loop = Join-Path $root 'loopster'
    New-Item -ItemType Directory -Path $loop -Force | Out-Null
    Push-Location $root
    try {
        git init -q .; git config user.email t@example.invalid; git config user.name t
        git init -q --bare (Join-Path $base 'remote.git')
        git remote add origin (Join-Path $base 'remote.git')
        foreach ($f in 'lib.sh', 'runner.sh', 'status.py', 'metrics.py', 'os_compat.py', 'config.py', 'controls.py', 'lean_settings.py', 'PROMPT.md', 'PROGRESS.template.md') {
            Copy-Item (Join-Path $script:KitDir $f) (Join-Path $loop $f)
        }
        foreach ($f in 'lib.ps1', 'runner.ps1', 'turn_budget.ps1') { Copy-Item (Join-Path $script:WinDir $f) (Join-Path $loop $f) }
        New-Item -ItemType Directory -Path (Join-Path $loop 'engine') -Force | Out-Null
        foreach ($f in '__init__.py', 'common.py', 'sandbox.py', 'verify.py', 'deps.py', 'gates.py') { Copy-Item (Join-Path $script:KitDir "engine/$f") (Join-Path $loop "engine/$f") }
        Copy-Item (Join-Path $script:KitDir 'VERIFY_PROMPT.md') (Join-Path $loop 'VERIFY_PROMPT.md')
        if (-not $Steps) {
            $Steps = "- [ ] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: true`n" +
                "- [ ] **S002** {rung:opus-high est:9m tok:2M} two. Verify: true`n"
        }
        $tasks = "<!-- program: $Slug -->`n# Loop tasks - fixture`n`n## Context loading`n- none`n`n## T1 - test`n`n" + $Steps
        [System.IO.File]::WriteAllText((Join-Path $loop 'TASKS.md'), $tasks)
        Copy-Item (Join-Path $loop 'PROGRESS.template.md') (Join-Path $loop 'PROGRESS.md')
        [System.IO.File]::WriteAllText((Join-Path $root '.gitignore'), "/loopster/*.log`n/loopster/*.pid`n/loopster/.lock`n/loopster/.pushguard`n/loopster/queue/`n/loopster/metrics.jsonl`n/loopster/.state/`n/loopster/__pycache__/`n")
        # as install.sh/install.ps1 do: loop files stay LF under core.autocrlf=true (Windows runners), so git prints no CRLF warning into the worker output
        [System.IO.File]::WriteAllText((Join-Path $root '.gitattributes'), "# loopster: Loopster files are LF on every OS`nloopster/** text eol=lf`n")
        git add -A .; git commit -q -m init
    } finally { Pop-Location }
    return (git -C $root rev-parse --show-toplevel).Trim()
}

function Set-StubScenario {
    param([string]$Root, [object[]]$Attempts)
    $scen = Join-Path (Split-Path -Parent $Root) 'scen.json'
    [System.IO.File]::WriteAllText($scen, (@{ attempts = $Attempts } | ConvertTo-Json -Depth 6))
    return $scen
}

function Invoke-Runner {
    # Runs <root>/loopster/runner.ps1 (or runner.sh with -Bash) with a clean loop environment: the worker
    # keys of the session running these tests are removed, machine files point into the fixture's folder.
    # -During: a script block run with the root every 200 ms while the runner runs (owner actions in tests).
    param([string]$Root, [string]$Scenario, [hashtable]$Env = @{}, [switch]$Bash, [int]$TimeoutSec = 120, [scriptblock]$During = $null)
    $base = Split-Path -Parent $Root
    $outF = Join-Path $base 'runner.out'; $errF = Join-Path $base 'runner.err'
    if ($Bash) {
        # output to files: runner.sh leaves its soft-limit `sleep` behind, which would hold a pipe open
        $psi = [System.Diagnostics.ProcessStartInfo]::new('bash')
        foreach ($a in '-c', 'exec bash "$0" </dev/null >"$1" 2>"$2"', "$Root/loopster/runner.sh", $outF, $errF) { $psi.ArgumentList.Add($a) }
    }
    else {
        $psi = [System.Diagnostics.ProcessStartInfo]::new($script:PwshExe)
        foreach ($a in '-NoProfile', '-NonInteractive', '-File', (Join-Path $Root 'loopster/runner.ps1')) { $psi.ArgumentList.Add($a) }
    }
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.WorkingDirectory = $Root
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
    $o = $p.StandardOutput.ReadToEndAsync(); $e = $p.StandardError.ReadToEndAsync()
    $deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSec)
    while (-not $p.WaitForExit(200)) {
        if ([DateTime]::UtcNow -ge $deadline) { $p.Kill($true); throw "runner did not finish in $TimeoutSec s" }
        if ($During) { & $During $Root }
    }
    $p.WaitForExit()
    if ($Bash) { return [pscustomobject]@{ Code = $p.ExitCode; Out = [System.IO.File]::ReadAllText($outF); Err = [System.IO.File]::ReadAllText($errF) } }
    return [pscustomobject]@{ Code = $p.ExitCode; Out = $o.Result; Err = $e.Result }
}

function Get-LogMessages {
    # loopster.log lines without the time stamp; worker output blocks skipped.
    param([string]$Root)
    $in = $false
    foreach ($l in [System.IO.File]::ReadAllLines((Join-Path $Root 'loopster/loopster.log'))) {
        if ($l.StartsWith('----- worker output')) { $in = $true; continue }
        if ($l -eq '----- end worker output -----') { $in = $false; continue }
        if (-not $in -and $l -match '^\[\d{4}-\d\d-\d\d \d\d:\d\d:\d\d UTC\] (.*)$') { $Matches[1] }
    }
}

function Get-Archive {
    param([string]$Root)
    return @(Get-ChildItem -Directory (Join-Path $Root 'loopster/archive') -ErrorAction SilentlyContinue)
}

function Get-StatusShape {
    # status.py output with what legitimately differs between two runs masked: temp paths, numbers, times.
    param([string]$Root)
    $py = Get-TestPython
    $r = Invoke-Native $py @('-B', (Join-Path $Root 'loopster/status.py')) -WorkingDirectory $Root
    Assert-Equal 0 $r.Code "status.py: $($r.Err)"
    $t = $r.Out.Replace((Split-Path -Parent $Root), '<base>')
    $t = [regex]::Replace($t, '[0-9]+', '9')
    $t = [regex]::Replace($t, '9(\.9)?(9)?(s|m|h|k|M)?\b', '9')
    return $t
}

Test-Case 'runner: a two-step program runs to the end with the stub' {
    $root = New-RunFixture 'run one'
    # the worker's stdin: loopster/PROMPT.md and the tests-level line every attempt gets since kit 4.7 (runner.ps1 tests_apply)
    $want = Join-Path (Split-Path -Parent $root) 'want-prompt.md'
    $pm = [System.IO.File]::ReadAllText((Join-Path $root 'loopster/PROMPT.md')).TrimEnd("`n", "`r")
    [System.IO.File]::WriteAllText($want, $pm + "`n`nTests for this step: smart (set by LOOPSTER_TESTS). loopster/PROMPT.md " + [char]0xA7 + " `"Tests level`" says what each level runs.`n", [System.Text.UTF8Encoding]::new($false))
    $scen = Set-StubScenario $root @(@{ expect_stdin = $want; tick = $true; marker = 'STEP_DONE {step}' })
    $r = Invoke-Runner $root $scen
    Assert-Equal 0 $r.Code "runner exit (stderr: $($r.Err))"
    $msgs = @(Get-LogMessages $root)
    Assert-Match '^=== Loopster start: repo=.*run one soft limit=15m, safety cap=60m \((job object|taskkill|process tree kill)\) push disabled while running; model ladder on, default opus-medium; metrics on ===$' $msgs[0] 'loop start line'
    Assert-True ($msgs -contains 'active program: fix-prog') 'active program line'
    Assert-True ($msgs -contains '--- iteration 1 [fix-prog]: step S001 (2 unchecked) on sonnet-high, attempt 1 ---') 'iteration 1 line'
    Assert-True ($msgs -contains '--- iteration 2 [fix-prog]: step S002 (1 unchecked) on opus-high, attempt 1 ---') "iteration 2 line: $(($msgs | Where-Object { $_ -match 'iteration' }) -join ' | ')"
    Assert-True (@($msgs | Where-Object { $_ -match '^iteration 1 finished in \d+s\.$' }).Count -eq 1) 'iteration 1 finished'
    Assert-True (@($msgs | Where-Object { $_ -match '^step done: S001 \[fix-prog\] \u2014 1/2 steps \(50%\), \d+s; next: S002$' }).Count -eq 1) "step done S001 in: $($msgs -join ' | ')"
    Assert-True (@($msgs | Where-Object { $_ -match '^step done: S002 \[fix-prog\] \u2014 2/2 steps \(100%\), \d+s; next: $' }).Count -eq 1) 'step done S002'
    Assert-True (@($msgs | Where-Object { $_ -match '^archived program fix-prog -> loopster/archive/\d{8}-\d{4}-fix-prog$' }).Count -eq 1) 'archived line'
    Assert-Equal 'No unchecked steps and no queued program. Stopping.' $msgs[-2]
    Assert-Equal '=== Loopster end ===' $msgs[-1]
    # worker launch: prompt on stdin (the stub checked it byte for byte), arguments as runner.sh gives them
    $args1 = @([System.IO.File]::ReadAllLines("$scen.args"))
    Assert-Equal 2 $args1.Count 'two worker launches'
    Assert-Equal '<-p><--dangerously-skip-permissions><--output-format><stream-json><--verbose><--model><sonnet><--effort><high>' $args1[0]
    Assert-Equal '<-p><--dangerously-skip-permissions><--output-format><stream-json><--verbose><--model><opus><--effort><high>' $args1[1]
    # the worker output block holds the extracted result text
    $log = [System.IO.File]::ReadAllText((Join-Path $root 'loopster/loopster.log'))
    Assert-Match '(?m)^----- worker output \(iteration 1, exit 0, \d+s\) -----\ndid it\nSTEP_DONE S001\n----- end worker output -----$' $log 'worker output block'
    # archive, commits, metrics (one line per attempt, moved into the archive)
    $arc = @(Get-Archive $root)
    Assert-Equal 1 $arc.Count 'one archive folder'
    Assert-True (-not (Test-Path (Join-Path $root 'loopster/TASKS.md'))) 'TASKS.md moved'
    Assert-Equal 2 @((Get-Content (Join-Path $arc[0].FullName 'TASKS.md')) | Where-Object { $_ -like '- `[x`] *' }).Count 'both ticked'
    $m = @([System.IO.File]::ReadAllLines((Join-Path $arc[0].FullName 'metrics.jsonl')) | ForEach-Object { $_ | ConvertFrom-Json })
    Assert-Equal 2 $m.Count 'two metrics lines'
    Assert-Equal 'S001 done sonnet high 1 0 fix-prog' "$($m[0].step) $($m[0].outcome) $($m[0].model) $($m[0].effort) $($m[0].attempt) $($m[0].rc) $($m[0].program)"
    Assert-Equal 'S002 done opus high' "$($m[1].step) $($m[1].outcome) $($m[1].model) $($m[1].effort)"
    Assert-Equal 100 $m[0].tokens.total 'tokens from the stream-json result'
    $subj = @(git -C $root log --format=%s)
    Assert-Equal 'chore(loopster): archive finished program fix-prog' $subj[0]
    Assert-Equal 'clean' $(if ((git -C $root status --porcelain) -eq $null) { 'clean' } else { 'dirty' }) 'tree clean after the run'
    # lock, pid file and push guard released; no attempt left recorded
    Assert-True (-not (Test-Path (Join-Path $root 'loopster/.state/current'))) '.state/current removed'
    Assert-True (-not (Test-Path (Join-Path $root 'loopster/.state/runner.pid'))) 'runner.pid removed'
    Assert-True (-not (Test-Path (Join-Path $root 'loopster/.pushguard'))) 'push guard file removed'
    Assert-Equal '' "$(git -C $root config --get remote.origin.pushurl)" 'pushurl restored (unset)'
}

Test-Case 'runner: soft limit is logged, the safety cap kills the worker tree (rc 124)' {
    $root = New-RunFixture 'run cap'
    $scen = Set-StubScenario $root @(@{ sleep = 40; child_sleep = 60; tick = $true }, @{ tick = $true; marker = 'STEP_DONE {step}' })
    $r = Invoke-Runner $root $scen @{ SOFT_LIMIT = '1s'; ITERATION_TIMEOUT = '4s'; MAX_ITERATIONS = '1' }
    Assert-Equal 3 $r.Code "MAX_ITERATIONS exit (stderr: $($r.Err))"
    $msgs = @(Get-LogMessages $root)
    Assert-True ($msgs -contains 'step S001 still running after 1s; letting it finish (safety cap 4s)') "soft-limit line in: $($msgs -join ' | ')"
    Assert-True (@($msgs | Where-Object { $_ -match '^iteration 1 hit the 4s limit \(safety cap; session killed\) after \d+s\.$' }).Count -eq 1) 'safety-cap line'
    Assert-True ($msgs -contains 'step S001 not finished on sonnet-high; next attempt escalates to sonnet-xhigh.') 'escalation line'
    Assert-Equal 'MAX_ITERATIONS=1 reached; stopping.' $msgs[-1]
    $child = [int]([System.IO.File]::ReadAllText("$scen.child").Trim())
    $alive = $null -ne (Get-Process -Id $child -ErrorAction SilentlyContinue)
    Assert-True (-not $alive) "worker child $child killed with the tree"
    Assert-Match '^- \[ \] \*\*S001\*\*' (@(Get-Content (Join-Path $root 'loopster/TASKS.md')) | Where-Object { $_ -like '*S001*' }) 'step not ticked'
    $m = @([System.IO.File]::ReadAllLines((Join-Path $root 'loopster/metrics.jsonl')) | ForEach-Object { $_ | ConvertFrom-Json })
    Assert-Equal 1 $m.Count 'one metrics line'
    Assert-Equal 'killed 124' "$($m[0].outcome) $($m[0].rc)"
    Assert-Equal 'fix-prog S001 1 sonnet-high 1 0 0' ([System.IO.File]::ReadAllText((Join-Path $root 'loopster/.state/attempts')).Trim()) 'attempt counted'
}

Test-Case 'runner: a held loop lock gives exit 5; the stop flag exits 7 before a worker starts' {
    $root = New-RunFixture 'run lock'
    $scen = Set-StubScenario $root @(@{ tick = $true })
    $h = Lock-LoopFile (Join-Path $root 'loopster/.lock') 0
    try {
        Assert-True ($null -ne $h) 'test holds the lock'
        $r = Invoke-Runner $root $scen
        Assert-Equal 5 $r.Code 'lock held'
        Assert-Match 'another loopster/runner.sh is already running' $r.Err
    } finally { if ($h) { $h.Dispose() } }
    [System.IO.File]::WriteAllBytes((Join-Path $root '.git/loop-stop'), [byte[]]@())
    $r = Invoke-Runner $root $scen
    Assert-Equal 7 $r.Code 'stop flag'
    Assert-True (-not (Test-Path "$scen.args")) 'no worker started'
    Assert-Equal '=== Loopster end ===' @(Get-LogMessages $root)[-1]
}

Test-Case 'runner: same status.py table shape and metrics keys as runner.sh on the same fixture' {
    if (-not $script:HaveBashRun) { Write-Host '    (skipped: no bash)'; return }
    $a = New-RunFixture 'par' 'par-prog'
    $b = New-RunFixture 'par' 'par-prog'
    # each attempt lasts more than a second in both runs (0 s gives pace n/a, any other time a number)
    $sa = Set-StubScenario $a @(@{ tick = $true; marker = 'STEP_DONE {step}'; sleep = 1.1 })
    $sb = Set-StubScenario $b @(@{ tick = $true; marker = 'STEP_DONE {step}'; sleep = 1.1 })
    $ra = Invoke-Runner $a $sa
    $rb = Invoke-Runner $b $sb -Bash
    Assert-Equal 0 $ra.Code "ps1 runner: $($ra.Err)"
    Assert-Equal 0 $rb.Code "bash runner: $($rb.Err)"
    $shapeA = Get-StatusShape $a
    $shapeB = Get-StatusShape $b
    Assert-Equal $shapeB $shapeA 'status.py table shape'
    $ma = @([System.IO.File]::ReadAllLines((Join-Path (Get-Archive $a)[0].FullName 'metrics.jsonl')) | ForEach-Object { $_ | ConvertFrom-Json })
    $mb = @([System.IO.File]::ReadAllLines((Join-Path (Get-Archive $b)[0].FullName 'metrics.jsonl')) | ForEach-Object { $_ | ConvertFrom-Json })
    Assert-Equal $mb.Count $ma.Count 'metrics lines'
    for ($i = 0; $i -lt $ma.Count; $i++) {
        $ka = ($ma[$i].PSObject.Properties.Name | Sort-Object) -join ','
        $kb = ($mb[$i].PSObject.Properties.Name | Sort-Object) -join ','
        Assert-Equal $kb $ka "metrics keys, line $i"
        foreach ($k in 'program', 'step', 'rung', 'base_rung', 'model', 'effort', 'attempt', 'resumed', 'rc', 'outcome', 'tokens', 'est_source', 'tag_rung', 'trial_arm', 'continues') {
            if ($mb[$i].PSObject.Properties.Name -contains $k) { Assert-Equal "$($mb[$i].$k)" "$($ma[$i].$k)" "metrics $k, line $i" }
        }
    }
    # the log templates of both runners agree (times, durations and paths masked)
    $mask = { param($r) @(Get-LogMessages $r) | ForEach-Object { [regex]::Replace($_.Replace((Split-Path -Parent $r), '<base>'), '\d+', '9') } | Where-Object { $_ -notmatch '^=== Loopster start:' } }
    Assert-Equal ((& $mask $b) -join "`n") ((& $mask $a) -join "`n") 'log messages'
}

Test-Case 'runner: shell metacharacters in step text and in the repository path are data (WINDOWS.md 3.12, 6.1)' {
    # S025 injection fixture: nothing may run, every byte of the step text survives the runner's TASKS.md edits
    $s1 = '- [ ] **S001** {rung:sonnet-high est:5m tok:1M} inj $(New-Item pwned1) `$(touch pwned2)` ; & echo x > pwned3 | %PATH% ''q'' "dq" `n $env:HOME. Verify: true'
    $s2 = '- [ ] **S002** {rung:opus-high est:9m tok:2M} two; rm -rf pwned4 && "$(id)" %COMSPEC% `whoami`. Verify: true'
    $root = New-RunFixture "r$([char]0x00E9)p o's dir" 'inj-prog' ($s1 + "`n" + $s2 + "`n")
    $scen = Set-StubScenario $root @(@{ tick = $true; marker = 'STEP_DONE {step}' })
    $r = Invoke-Runner $root $scen
    Assert-Equal 0 $r.Code "runner exit (stderr: $($r.Err))"
    $arc = @(Get-Archive $root)
    Assert-Equal 1 $arc.Count 'program archived'
    $tasks = [System.IO.File]::ReadAllText((Join-Path $arc[0].FullName 'TASKS.md'))
    Assert-True ($tasks.Contains(($s1 -replace '^- \[ \]', '- [x]'))) "step 1 text intact: $tasks"
    Assert-True ($tasks.Contains(($s2 -replace '^- \[ \]', '- [x]'))) 'step 2 text intact'
    $hits = @(Get-ChildItem -Recurse -Force (Split-Path -Parent $root) -Filter 'pwned*' -ErrorAction SilentlyContinue)
    Assert-Equal 0 $hits.Count "nothing executed: $(($hits | ForEach-Object { $_.FullName }) -join ', ')"
}

Test-Case 'runner: lean workers (S002c) pass --settings, --strict-mcp-config --mcp-config and the worker environment' {
    $root = New-RunFixture 'lean'
    $base = Split-Path -Parent $root
    $cfg = Join-Path $base 'cfg'; New-Item -ItemType Directory -Path $cfg -Force | Out-Null
    [System.IO.File]::WriteAllText((Join-Path $cfg 'settings.json'), '{"hooks":{"Stop":[{"hooks":[{"type":"command","command":"u.sh"}]}]},"env":{"A":"1"},"enabledPlugins":{"alpha@mk":true,"beta@mk":true}}')
    [System.IO.File]::WriteAllText((Join-Path $cfg '.claude.json'), '{"mcpServers":{"alpha":{"command":"a"},"beta":{"command":"b"}}}')
    $scen = Set-StubScenario $root @(@{ tick = $true; marker = 'STEP_DONE {step}'; env = @('CLAUDE_CODE_DISABLE_AUTO_MEMORY', 'LOOPSTER_TURN_BUDGET', 'LOOPSTER_TURN_STATE', 'LOOPSTER_STEP_ID') })
    $r = Invoke-Runner $root $scen -Env @{ LOOPSTER_WORKER_LEAN = '1'; LOOPSTER_WORKER_CLAUDEAI = '0'; LOOPSTER_WORKER_MEMORY = '0'; LOOPSTER_WORKER_HOOKS = '0'
        LOOPSTER_WORKER_PLUGINS_DROP = 'alpha nosuch'; LOOPSTER_WORKER_MCP = 'alpha nosuch'; LOOPSTER_TURN_BUDGET = '50'; CLAUDE_CONFIG_DIR = $cfg
        STUB_CLAUDE_PLUGINS = '[{"id":"extra@builtin","enabled":true}]' }
    Assert-Equal 0 $r.Code "runner exit (stderr: $($r.Err))"
    $st = Join-Path $root 'loopster/.state'
    $set = Join-Path $st 'worker-settings.json'; $mcp = Join-Path $st 'worker-mcp.json'
    $args1 = @([System.IO.File]::ReadAllLines("$scen.args"))
    Assert-Equal 2 $args1.Count 'two worker launches'
    foreach ($i in 0, 1) {
        Assert-Equal "<-p><--dangerously-skip-permissions><--output-format><stream-json><--verbose><--model><$(@('sonnet', 'opus')[$i])><--effort><high><--setting-sources><><--settings><$set><--strict-mcp-config><--mcp-config><$mcp>" $args1[$i] "launch $($i + 1)"
    }
    $envs = @([System.IO.File]::ReadAllLines("$scen.env"))
    Assert-Equal "CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 LOOPSTER_TURN_BUDGET=50 LOOPSTER_TURN_STATE=$(Join-Path $st 'turn-budget') LOOPSTER_STEP_ID=S001" $envs[0] 'worker env 1'
    Assert-Match 'LOOPSTER_STEP_ID=S002$' $envs[1] 'worker env 2'
    $s = Get-Content -Raw $set | ConvertFrom-Json -AsHashtable
    $h = $s.hooks.PostToolUse[0].hooks
    Assert-Equal 1 @($s.hooks.Keys).Count 'only the kit hook'
    Assert-Equal 'powershell' $h[0].shell 'hook shell'
    Assert-Match "^& '.+' -NoProfile -NonInteractive -ExecutionPolicy Bypass -File '.*turn_budget\.ps1'$" $h[0].command 'hook command'
    Assert-True $s.disableClaudeAiConnectors 'claude.ai connectors off'
    Assert-Equal '1' $s.env.A 'user settings merged back without hooks'
    Assert-Equal 'False True False' "$($s.enabledPlugins['alpha@mk']) $($s.enabledPlugins['beta@mk']) $($s.enabledPlugins.ContainsKey('extra@builtin'))" 'plugins'
    Assert-Equal '{"mcpServers":{"alpha":{"command":"a"}}}' ((Get-Content -Raw $mcp | ConvertFrom-Json) | ConvertTo-Json -Compress -Depth 5) 'strict MCP config'
    $msgs = @(Get-LogMessages $root)
    Assert-Equal 1 @($msgs | Where-Object { $_ -eq 'lean worker: plugin nosuch not enabled; ignored' }).Count 'plugin message once'
    Assert-Equal 1 @($msgs | Where-Object { $_ -eq 'lean worker: MCP server nosuch not configured; ignored' }).Count 'MCP message once'
    Assert-Equal 1 @([System.IO.File]::ReadAllLines("$scen.plugins")).Count 'plugin list once per runner'
}

Test-Case 'runner: lean off keeps the plain launch; the budget hook alone runs in PowerShell (S002c)' {
    $root = New-RunFixture 'lean off'
    $scen = Set-StubScenario $root @(@{ tick = $true; marker = 'STEP_DONE {step}'; env = @('CLAUDE_CODE_DISABLE_AUTO_MEMORY', 'LOOPSTER_TURN_BUDGET') })
    $r = Invoke-Runner $root $scen -Env @{ LOOPSTER_WORKER_LEAN = '0'; LOOPSTER_WORKER_CLAUDEAI = '0'; LOOPSTER_WORKER_MEMORY = '0'; LOOPSTER_WORKER_HOOKS = '0'; LOOPSTER_TURN_BUDGET = '50' }
    Assert-Equal 0 $r.Code "runner exit (stderr: $($r.Err))"
    $set = Join-Path $root 'loopster/.state/worker-settings.json'
    Assert-Equal "<-p><--dangerously-skip-permissions><--output-format><stream-json><--verbose><--model><sonnet><--effort><high><--settings><$set>" @([System.IO.File]::ReadAllLines("$scen.args"))[0]
    Assert-Equal 'CLAUDE_CODE_DISABLE_AUTO_MEMORY=unset LOOPSTER_TURN_BUDGET=50' @([System.IO.File]::ReadAllLines("$scen.env"))[0]
    $s = Get-Content -Raw $set | ConvertFrom-Json -AsHashtable
    Assert-Equal 'hooks' (@($s.Keys) -join ',') 'budget hook only'
    Assert-Equal 'powershell' $s.hooks.PostToolUse[0].hooks[0].shell 'hook shell'
    Assert-True (-not (Test-Path "$scen.plugins")) 'no plugin list call'
}

function New-FakeSandboxTools {
    # bwrap and socat stand-ins for sandbox.py check on Linux: bwrap fails its first FAKE_BWRAP_FAILS probes.
    param([string]$Base)
    $d = Join-Path $Base 'sbin'; New-Item -ItemType Directory -Path $d -Force | Out-Null
    $bw = "#!/usr/bin/env bash`nn=`$(( `$(cat `"$d/bwrap.n`" 2>/dev/null || echo 0) + 1 )); echo `$n >`"$d/bwrap.n`"`n" +
        "[ `"`$n`" -le `"`${FAKE_BWRAP_FAILS:-0}`" ] && { echo 'bwrap: setting up uid map: Permission denied' >&2; exit 1; }`nexit 0`n"
    [System.IO.File]::WriteAllText((Join-Path $d 'bwrap'), $bw)
    [System.IO.File]::WriteAllText((Join-Path $d 'socat'), "#!/usr/bin/env bash`nexit 0`n")
    if (-not $IsWindows) { chmod +x (Join-Path $d 'bwrap') (Join-Path $d 'socat') }
    return $d
}

Test-Case 'runner: LOOPSTER_SANDBOX=off keeps the 3.x worker argv and logs nothing about the sandbox (S027)' {
    $root = New-RunFixture 'sbx off' -Steps "- [ ] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: true`n"
    $scen = Set-StubScenario $root @(@{ tick = $true; marker = 'STEP_DONE {step}' })
    $r = Invoke-Runner $root $scen -Env @{ LOOPSTER_SANDBOX = 'off' }
    Assert-Equal 0 $r.Code "runner exit (stderr: $($r.Err))"
    Assert-Equal '<-p><--dangerously-skip-permissions><--output-format><stream-json><--verbose><--model><sonnet><--effort><high>' @([System.IO.File]::ReadAllLines("$scen.args"))[0] '3.x argv'
    Assert-Equal 0 @(Get-LogMessages $root | Where-Object { $_ -match 'sandbox' }).Count 'no sandbox log line'
}

Test-Case 'runner: LOOPSTER_SANDBOX=repo drops --dangerously-skip-permissions, adds dontAsk and one --settings (S027)' {
    if ($IsWindows) { return }   # repo mode needs Linux or macOS (sandbox.py refuses it on native Windows)
    $root = New-RunFixture 'sbx repo' -Steps "- [ ] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: true`n"
    $sbin = New-FakeSandboxTools (Split-Path -Parent $root)
    $scen = Set-StubScenario $root @(@{ tick = $true; marker = 'STEP_DONE {step}' })
    $r = Invoke-Runner $root $scen -Env @{ LOOPSTER_SANDBOX = 'repo'; LOOPSTER_SANDBOX_NET = 'github.com'; PATH = "$sbin$([System.IO.Path]::PathSeparator)$env:PATH" }
    Assert-Equal 0 $r.Code "runner exit (stderr: $($r.Err))"
    $set = Join-Path $root 'loopster/.state/worker-settings.json'
    Assert-Equal "<-p><--output-format><stream-json><--verbose><--model><sonnet><--effort><high><--settings><$set><--permission-mode><dontAsk>" @([System.IO.File]::ReadAllLines("$scen.args"))[0] 'repo argv'
    $s = Get-Content -Raw $set | ConvertFrom-Json -AsHashtable
    Assert-True $s.sandbox.enabled 'sandbox settings merged'
    Assert-Equal 'github.com' ($s.sandbox.network.allowedDomains -join ' ') 'allowlist'
    Assert-True ($s.permissions.deny -contains 'Agent') 'permission rules'
    Assert-Equal 1 @(Get-LogMessages $root | Where-Object { $_ -eq 'sandbox: repo' }).Count 'mode logged once'
    $mx = @(Get-ChildItem -Path (Join-Path $root 'loopster') -Recurse -Filter 'metrics.jsonl' | ForEach-Object { [System.IO.File]::ReadAllLines($_.FullName) } | Where-Object { $_ -match '"step": ?"S001"' })
    Assert-Equal 1 $mx.Count 'one attempt record'
    Assert-Match '"sandbox": ?"repo"' $mx[0] 'metrics field'
}

Test-Case 'runner: Claude Code refusing to start its sandbox is an environment fault of kind sandbox, not a failed attempt (S028a)' {
    $root = New-RunFixture 'sbx refused' -Steps "- [ ] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: true`n"
    $err = "Error: sandbox required but unavailable: sandbox is enabled but dependencies are missing: bubblewrap (bwrap) not installed`nRefusing to start without a working sandbox (see sandbox.failIfUnavailable)."
    $scen = Set-StubScenario $root @(@{ is_error = $true; text = ''; stderr = $err; exit = 1 }, @{ is_error = $true; text = ''; stderr = $err; exit = 1 }, @{ tick = $true; marker = 'STEP_DONE {step}' })
    $r = Invoke-Runner $root $scen -Env @{ LOOPSTER_SANDBOX = 'off'; ENV_BACKOFF_MAX = '1s' }
    Assert-Equal 0 $r.Code "runner exit (stderr: $($r.Err))"
    $msgs = @(Get-LogMessages $root)
    Assert-Equal 2 @($msgs | Where-Object { $_ -like 'environment fault (sandbox: sandbox required but unavailable: sandbox is enabled*); waiting 1 min*' }).Count 'one wait line per refusal'
    Assert-Equal 3 @([System.IO.File]::ReadAllLines("$scen.args")).Count 'three workers'
    $mx = @(Get-ChildItem -Path (Join-Path $root 'loopster') -Recurse -Filter 'metrics.jsonl' | ForEach-Object { [System.IO.File]::ReadAllLines($_.FullName) } | Where-Object { $_ -match '"step": ?"S001"' })
    Assert-Equal 2 @($mx | Where-Object { $_ -match '"outcome": ?"env_fault"' -and $_ -match '"env_kind": ?"sandbox"' }).Count 'two env_fault records of kind sandbox'
    Assert-Equal 0 @($mx | Where-Object { $_ -notmatch '"outcome": ?"(env_fault|done)"' }).Count 'no failed attempt'
}

Test-Case 'runner: a failing sandbox check waits, queues one owner line and starts no worker until it passes (S027)' {
    if ($IsWindows) { return }
    $root = New-RunFixture 'sbx fail' -Steps "- [ ] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: true`n"
    $sbin = New-FakeSandboxTools (Split-Path -Parent $root)
    $scen = Set-StubScenario $root @(@{ tick = $true; marker = 'STEP_DONE {step}' })
    $r = Invoke-Runner $root $scen -Env @{ LOOPSTER_SANDBOX = 'repo'; FAKE_BWRAP_FAILS = '2'; ENV_BACKOFF_MAX = '1s'; PATH = "$sbin$([System.IO.Path]::PathSeparator)$env:PATH" }
    Assert-Equal 0 $r.Code "runner exit (stderr: $($r.Err))"
    $msgs = @(Get-LogMessages $root)
    Assert-Equal 1 @($msgs | Where-Object { $_ -like 'sandbox: unavailable (bubblewrap cannot start a sandbox (bwrap: setting up uid map: Permission denied; *); waiting' }).Count 'unavailable line once'
    Assert-Equal 2 @($msgs | Where-Object { $_ -like 'environment fault (sandbox: bubblewrap cannot start*); waiting 1 min*' }).Count '3.x wait line per wait'
    Assert-Equal 1 @([System.IO.File]::ReadAllLines("$scen.args")).Count 'one worker, after the check passed'
    $q = @([System.IO.File]::ReadAllLines((Join-Path $root 'loopster/OWNER_QUEUE.md')) | Where-Object { $_ -like '*sandbox repo unavailable: bubblewrap cannot start*owner: install what is missing or set LOOPSTER_SANDBOX=off*meanwhile: nothing runs' })
    Assert-Equal 1 $q.Count 'one owner-queue line'
}

Test-Case 'runner: LOOPSTER_VERIFY reopens a step whose check fails (runner commit, note, FAILED entry, verify_failed, escalation) (S030)' {
    $root = New-RunFixture 'verify' -Steps ("- [ ] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: ``test -f loopster/.state/done1`` passes`n" +
        "- [ ] **S002** {rung:sonnet-high est:5m tok:1M} two. Verify: ``true```n")
    $scen = Set-StubScenario $root @(@{ tick = $true; marker = 'STEP_DONE {step}' },
        @{ tick = $true; marker = 'STEP_DONE {step}'; write = @{ 'loopster/.state/done1' = "ok`n" } },
        @{ tick = $true; marker = 'STEP_DONE {step}' })
    $r = Invoke-Runner $root $scen -Env @{ LOOPSTER_VERIFY = 'commands' }
    Assert-Equal 0 $r.Code "runner exit (stderr: $($r.Err))"
    $msgs = @(Get-LogMessages $root)
    Assert-Equal 1 @($msgs | Where-Object { $_ -like 'verify failed: S001 *test -f loopster/.state/done1*; reopened' }).Count 'verify failed line'
    Assert-Equal 1 @($msgs | Where-Object { $_ -like 'step S001 not finished on sonnet-high; next attempt escalates to *' }).Count 'escalation'
    Assert-Equal 1 @($msgs | Where-Object { $_ -like 'verify passed: S001 * 1 checks, *s' }).Count 'retry passes'
    Assert-Equal 1 @($msgs | Where-Object { $_ -like 'verify passed: S002 * 1 checks, *s' }).Count 'S002 passes'
    Assert-Equal 1 @($msgs | Where-Object { $_ -like 'step done: S001 *' }).Count 'one step done for S001'
    $subj = @(git -C $root log --format=%s)
    Assert-Equal 1 @($subj | Where-Object { $_ -ceq 'chore(loopster): verifier reopened S001 [S001]' }).Count 'one reopen commit'
    $arch = Get-ChildItem -Path (Join-Path $root 'loopster/archive') -Directory | Select-Object -First 1
    Assert-Match '(?m)^  - Note from verifier \(.*\): .*test -f loopster/\.state/done1.*; output in loopster/\.state/verify/S001\.log$' (Get-Content -Raw (Join-Path $arch.FullName 'TASKS.md')) 'verifier note'
    Assert-Match "(?m)^### S001 $([char]0x2014) FAILED $([char]0x2014) " (Get-Content -Raw (Join-Path $arch.FullName 'PROGRESS.md')) 'FAILED entry'
    $mx = @([System.IO.File]::ReadAllLines((Join-Path $arch.FullName 'metrics.jsonl')) | ForEach-Object { $_ | ConvertFrom-Json -AsHashtable } | Where-Object { -not $_.ContainsKey('kind') })
    Assert-Equal 'S001 verify_failed fail|S001 done pass|S002 done pass' (($mx | ForEach-Object { "$($_['step']) $($_['outcome']) $($_['verify'])" }) -join '|') 'attempt records'
    Assert-Equal '' "$(git -C $root status --short)" 'clean tree'
}

Test-Case 'runner: LOOPSTER_VERIFY verifies a worker-written [~] and reopens it when its check fails (S035b)' {
    $root = New-RunFixture 'verify defer' -Steps "- [ ] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: ``test -f loopster/.state/done1`` passes`n"
    $scen = Set-StubScenario $root @(@{ tick = $true; mark = '~'; marker = 'STEP_DONE {step}' },
        @{ tick = $true; marker = 'STEP_DONE {step}'; write = @{ 'loopster/.state/done1' = "ok`n" } })
    $r = Invoke-Runner $root $scen -Env @{ LOOPSTER_VERIFY = 'commands' }
    Assert-Equal 0 $r.Code "runner exit (stderr: $($r.Err))"
    $msgs = @(Get-LogMessages $root)
    Assert-Equal 1 @($msgs | Where-Object { $_ -like 'verify failed: S001 *test -f loopster/.state/done1*; reopened' }).Count 'the [~] is verified and reopened'
    Assert-Equal 1 @($msgs | Where-Object { $_ -like 'verify passed: S001 * 1 checks, *s' }).Count 'retry passes'
    $c = @(git -C $root log --format=%h --grep='verifier reopened S001 \[S001\]')
    Assert-Equal 1 $c.Count 'one reopen commit'
    Assert-Match '(?m)^-- \[~\] \*\*S001\*\*' ((git -C $root show $c[0] -- loopster/TASKS.md) -join "`n") 'the commit unticks the [~]'
    Assert-Equal '' "$(git -C $root status --short)" 'clean tree'
}

Test-Case 'runner: LOOPSTER_VERIFY unticks a step ticked by another step''s worker, then runs and verifies it (S035b)' {
    $root = New-RunFixture 'verify others' -Steps ("- [ ] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: ``true```n" +
        "- [ ] **S002** {rung:sonnet-high est:5m tok:1M} two. Verify: ``test -f loopster/.state/done2`` passes`n")
    $scen = Set-StubScenario $root @(@{ tick = $true; also_tick = @('S002'); marker = 'STEP_DONE {step}' },
        @{ tick = $true; marker = 'STEP_DONE {step}'; write = @{ 'loopster/.state/done2' = "ok`n" } })
    $r = Invoke-Runner $root $scen -Env @{ LOOPSTER_VERIFY = 'commands' }
    Assert-Equal 0 $r.Code "runner exit (stderr: $($r.Err))"
    $msgs = @(Get-LogMessages $root)
    Assert-Equal 1 @($msgs | Where-Object { $_ -eq "verify: S002 ticked by S001's worker; reopened" }).Count 'reopen line'
    Assert-Equal 1 @($msgs | Where-Object { $_ -like 'verify passed: S002 * 1 checks, *s' }).Count 'S002 runs and is verified'
    Assert-Equal 2 @([System.IO.File]::ReadAllLines("$scen.args")).Count 'two workers'
    $subj = @(git -C $root log --format=%s)
    Assert-Equal 1 @($subj | Where-Object { $_ -ceq 'chore(loopster): verifier reopened S002 [S001]' }).Count 'one runner commit'
    $arch = Get-ChildItem -Path (Join-Path $root 'loopster/archive') -Directory | Select-Object -First 1
    Assert-Match "(?m)^  - Note from verifier \(.*\): ticked during S001's attempt, not verified$" (Get-Content -Raw (Join-Path $arch.FullName 'TASKS.md')) 'note under S002'
    Assert-Equal '' "$(git -C $root status --short)" 'clean tree'
}

Test-Case 'runner: LOOPSTER_VERIFY=off runs no verification and logs nothing about it (S030)' {
    $root = New-RunFixture 'verify off' -Steps "- [ ] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: ``test -f nothing-here`` passes`n"
    $scen = Set-StubScenario $root @(@{ tick = $true; marker = 'STEP_DONE {step}' })
    $r = Invoke-Runner $root $scen
    Assert-Equal 0 $r.Code "runner exit (stderr: $($r.Err))"
    Assert-Equal 0 @(Get-LogMessages $root | Where-Object { $_ -like 'verify*' }).Count 'no verify lines'
    Assert-Equal 1 @([System.IO.File]::ReadAllLines("$scen.args")).Count 'one worker'
}
