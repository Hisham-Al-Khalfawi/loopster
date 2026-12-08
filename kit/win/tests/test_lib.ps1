# Tests for kit/win/lib.ps1 (S016): paths, config loader, locks, log writer, stop flag, push guard,
# models.conf and tag parsing, metrics append. Parity checks against kit/lib.sh run where bash exists.
. (Join-Path $script:WinDir 'lib.ps1')
$script:KitDir = Split-Path -Parent $script:WinDir
$script:HaveBash = [bool](Get-Command bash -CommandType Application -ErrorAction SilentlyContinue) -and -not $IsWindows
$script:LOOPSTER_LOG_QUIET = $true
$script:TestGroup = 'lib'   # these tests share lib.ps1 state in the process: run.ps1 -Jobs keeps them together

function New-LoopFixture {
    # A git repository with loopster/ holding the kit files the Python and bash sides need.
    param([string]$Name = 'repo')
    $root = Join-Path (New-TestDir) $Name
    New-Item -ItemType Directory -Path (Join-Path $root 'loopster') -Force | Out-Null
    Push-Location $root
    try {
        git init -q .; git config user.email t@example.invalid; git config user.name t
        foreach ($f in 'lib.sh', 'status.py', 'metrics.py', 'os_compat.py', 'config.py') {
            Copy-Item (Join-Path $script:KitDir $f) (Join-Path $root "loopster/$f")
        }
        $tasks = "<!-- program: demo-prog -->`n# t`n`n## A`n`n- [x] **S001** {rung:sonnet-high est:5m tok:1M} one`n- [ ] **S002** {rung:opus-high est:12m tok:3M} two. Verify: x`n- [~] **S003** three`n"
        [System.IO.File]::WriteAllText((Join-Path $root 'loopster/TASKS.md'), $tasks)
        [System.IO.File]::WriteAllText((Join-Path $root 'loopster/PROGRESS.md'), "# p`n")
        git add loopster; git commit -q -m init
    } finally { Pop-Location }
    return (Invoke-Native git @('-C', $root, 'rev-parse', '--show-toplevel')).Out.Trim()
}

function Invoke-LibSh {
    # Runs `. lib.sh; <code>` for the fixture's loop dir; returns @{ Code; Out; Err }.
    param([string]$Root, [string]$Code)
    Invoke-Native bash @('-c', ". `"`$1/lib.sh`"; $Code", '_', "$Root/loopster") -WorkingDirectory $Root
}

Test-Case 'lib: paths from the loop dir' {
    $root = New-LoopFixture 'my repo'
    Initialize-LoopLib -LoopDir "$root/loopster"
    Assert-Equal $root $script:REPO_ROOT 'REPO_ROOT = git toplevel'
    Assert-Equal ([System.IO.Path]::Combine($script:LOOPSTER_DIR, 'TASKS.md')) $script:TASKS_FILE
    Assert-Match '[\\/]\.git[\\/]loop-stop$' $script:STOP_FILE 'stop flag inside .git'
    Assert-Match '[\\/]\.state$' $script:STATE_DIR
    Assert-Equal 'loopster/OWNER_QUEUE.md' $script:LOOPSTER_OWNER_QUEUE
    Assert-Equal '1/3 steps (33%), 1 deferred' (progress_of $script:TASKS_FILE)
    Assert-Equal 1 (unchecked_in $script:TASKS_FILE)
    Assert-Equal 'demo-prog' (program_slug $script:TASKS_FILE)
    Assert-Equal 'program' (program_slug (Join-Path $root 'nope.md'))
    Assert-Equal '0/0 steps (0%)' (progress_of (Join-Path $root 'nope.md'))
    if ($script:HaveBash) {
        $r = Invoke-LibSh $root 'progress_of "$TASKS_FILE"; platform_id "$REPO_ROOT"; echo; path_hash "$REPO_ROOT"; env_backoff_secs 4 600; env_backoff_secs 9 600'
        $want = @((progress_of $script:TASKS_FILE), (platform_id $root), (path_hash $root), (env_backoff_secs 4 600), (env_backoff_secs 9 600)) -join "`n"
        Assert-Equal $want $r.Out.TrimEnd("`n") 'same as lib.sh'
    }
    $py = Get-TestPython
    $pyId = (Invoke-Native $py @('-c', 'import hashlib,sys,os; p=sys.argv[1]; print(os.path.basename(p)+"-"+hashlib.sha1(p.encode()).hexdigest()[:6])', $root)).Out.Trim()
    Assert-Equal $pyId (platform_id $root) 'platform id = basename-sha1[:6]'
}

Test-Case 'lib: config loader (grammar, precedence, ~ expansion)' {
    $d = New-TestDir
    $cfg = Join-Path $d 'config.env'
    [System.IO.File]::WriteAllText($cfg, "# comment`r`n`r`n  LOOPSTER_TZ = +3  `r`nLOOPSTER_WEB_PORT=`"9000`"`nLOOPSTER_WEB_PORT='9001'`nnot a line`nLOOPSTER_WEB_ROOTS=~/src`nSOFT_LIMIT=1200`nLOOPSTER_SSH_HINT=`"me@box`n")
    $saved = @{ LOOPSTER_CONFIG = $env:LOOPSTER_CONFIG; LOOPSTER_TZ = $env:LOOPSTER_TZ; LOOPSTER_HOME = $env:LOOPSTER_HOME }
    try {
        $env:LOOPSTER_CONFIG = $cfg; $env:LOOPSTER_TZ = $null
        Assert-Equal '+3' (loop_config_get 'LOOPSTER_TZ' 'local') 'trimmed'
        Assert-Equal '9001' (loop_config_get 'LOOPSTER_WEB_PORT') 'quotes stripped, last wins'
        Assert-Equal ((Join-Path $HOME 'src') -replace '\\', '/') ((loop_config_get 'LOOPSTER_WEB_ROOTS') -replace '\\', '/') '~/ expanded'
        Assert-Equal '1200' (loop_config_get 'SOFT_LIMIT')
        Assert-Equal '"me@box' (loop_config_get 'LOOPSTER_SSH_HINT') 'unmatched quote kept'
        Assert-Equal 'dflt' (loop_config_get 'LOOPSTER_NOPE' 'dflt') 'default'
        Assert-Equal 'dflt' (loop_config_get 'bad key' 'dflt') 'invalid key name gives the default'
        Assert-True ($null -eq (loop_config_file_get 'LOOPSTER_NOPE')) 'absent key = null'
        $env:LOOPSTER_TZ = 'UTC'
        Assert-Equal 'UTC' (loop_config_get 'LOOPSTER_TZ' 'local') 'environment wins'
        $env:LOOPSTER_TZ = ''
        Assert-Equal '+3' (loop_config_get 'LOOPSTER_TZ' 'local') 'empty environment value ignored'
        if ($script:HaveBash) {
            $r = Invoke-Native bash @('-c', '. "$1/lib.sh"; for k in LOOPSTER_TZ LOOPSTER_WEB_PORT LOOPSTER_WEB_ROOTS SOFT_LIMIT LOOPSTER_SSH_HINT LOOPSTER_NOPE; do loop_config_get $k dflt; done', '_', $script:KitDir)
            $mine = @('LOOPSTER_TZ', 'LOOPSTER_WEB_PORT', 'LOOPSTER_WEB_ROOTS', 'SOFT_LIMIT', 'LOOPSTER_SSH_HINT', 'LOOPSTER_NOPE' | ForEach-Object { loop_config_get $_ 'dflt' }) -join "`n"
            Assert-Equal $mine $r.Out.TrimEnd("`n") 'same values as lib.sh'
        }
        $env:LOOPSTER_CONFIG = ''
        Assert-Equal 'local' (loop_config_get 'LOOPSTER_TZ' 'local') 'LOOPSTER_CONFIG empty = no file'
        $env:LOOPSTER_CONFIG = $null; $env:LOOPSTER_HOME = $d
        Assert-Equal (Join-Path $d 'config.env') (loop_config_path) 'kit home config'
        Assert-Equal '9001' (loop_config_get 'LOOPSTER_WEB_PORT')
    } finally {
        foreach ($k in $saved.Keys) { [Environment]::SetEnvironmentVariable($k, $saved[$k]) }
    }
}

Test-Case 'lib: loop lock is exclusive and seen by lib.sh and os_compat' {
    $root = New-LoopFixture
    Initialize-LoopLib -LoopDir "$root/loopster"
    Assert-True (-not (loop_runner_active)) 'no lock file = not active'
    Assert-True (loop_lock_acquire) 'acquired'
    try {
        Assert-True (loop_runner_active) 'probe sees our own lock'
        $h = Lock-LoopFile $script:LOCK_FILE 0
        Assert-True ($null -eq $h) 'second holder refused'
        $pidFile = Get-Content -Raw (Join-Path $script:STATE_DIR 'runner.pid')
        Assert-Match "(?m)^pid=$PID`n" $pidFile 'runner.pid pid='
        Assert-Match '(?m)^created=\d{17,}$' $pidFile 'created= FILETIME ticks'
        Assert-Match '(?m)^kit=ps1$' $pidFile
        $py = Get-TestPython
        $r = Invoke-Native $py @('-B', '-c', 'import sys; sys.path.insert(0, sys.argv[1]); import os_compat; print(os_compat.lock_probe(sys.argv[2]))', "$root/loopster", $script:LOCK_FILE)
        Assert-Equal 'True' $r.Out.Trim() "os_compat.lock_probe: $($r.Err)"
        if ($script:HaveBash) {
            Assert-Equal 0 (Invoke-LibSh $root 'loop_runner_active').Code 'lib.sh sees the runner'
        }
    } finally { loop_lock_release }
    Assert-True (-not (Test-Path (Join-Path $script:STATE_DIR 'runner.pid'))) 'runner.pid removed'
    Assert-True (-not (loop_runner_active)) 'released'
    if ($script:HaveBash) {
        Assert-Equal 1 (Invoke-LibSh $root 'loop_runner_active').Code 'lib.sh sees it free'
        # a bash flock holder is seen by lib.ps1
        $psi = [System.Diagnostics.ProcessStartInfo]::new('bash')
        foreach ($x in @('-c', 'exec flock "$1" sleep 10', '_', $script:LOCK_FILE)) { $psi.ArgumentList.Add($x) }
        $p = [System.Diagnostics.Process]::Start($psi)
        try {
            $seen = $false
            for ($i = 0; $i -lt 20 -and -not $seen; $i++) { Start-Sleep -Milliseconds 100; $seen = loop_runner_active }
            Assert-True $seen 'lib.ps1 sees a flock holder'
            Assert-True (-not (loop_lock_acquire)) 'cannot take a flock-held lock'
        } finally { loop_lock_release; try { $p.Kill($true) } catch { }; $p.WaitForExit() }
    }
    Assert-True (start_lock 1) 'start lock'
    Assert-True ($null -eq (Lock-LoopFile $script:START_LOCK 0)) 'start lock exclusive'
    start_unlock
    $h = Lock-LoopFile $script:START_LOCK 0
    Assert-True ($null -ne $h) 'start lock free after unlock'
    $h.Dispose()
}

Test-Case 'lib: log lines byte-identical to lib.sh' {
    $root = New-LoopFixture
    Initialize-LoopLib -LoopDir "$root/loopster"
    $msg = "step done: S002 [demo-prog] $([char]0x2014) 2/3 steps (66%), 1 deferred, 42s; next: S004"
    loop_log $msg
    loop_log 'iteration 1 finished in 5s.'
    $bytes = [System.IO.File]::ReadAllBytes($script:LOG_FILE)
    Assert-True ($bytes[0] -ne 0xEF) 'no BOM'
    $text = [System.Text.Encoding]::UTF8.GetString($bytes)
    Assert-Match '^\[\d{4}-\d\d-\d\d \d\d:\d\d:\d\d UTC\] step done: S002 \[demo-prog\] \u2014 2/3 steps \(66%\), 1 deferred, 42s; next: S004\n\[[^\]]+\] iteration 1 finished in 5s\.\n$' $text
    if ($script:HaveBash) {
        $r = Invoke-Native bash @('-c', '. "$1/lib.sh"; loop_log "$2" >/dev/null; loop_log "iteration 1 finished in 5s." >/dev/null', '_', "$root/loopster", $msg)
        $sh = [System.IO.File]::ReadAllText($script:LOG_FILE).Substring($text.Length)
        $mask = { param($s) $s -replace '\[\d{4}-\d\d-\d\d \d\d:\d\d:\d\d UTC\]', '[T]' }
        Assert-Equal (& $mask $text) (& $mask $sh) 'masked bytes equal'
    }
}

Test-Case 'lib: a lib.ps1 log line parses in status.py like a lib.sh one' {
    if (-not $script:HaveBash) { return }   # status.py reads the wait through lib.sh on POSIX
    $root = New-LoopFixture
    Initialize-LoopLib -LoopDir "$root/loopster"
    $py = Get-TestPython
    $msg = 'account usage limit reached; waiting 30 min (until 2026-12-01 18:00 UTC), then retrying step S002 (wait 1).'
    $outs = @{}
    foreach ($side in 'ps1', 'sh') {
        Remove-Item -Force -ErrorAction SilentlyContinue $script:LOG_FILE
        if ($side -eq 'ps1') { loop_log '--- iteration 3 [demo-prog]: step S002 (1 unchecked) on opus-high, attempt 1 ---'; loop_log $msg }
        else { [void](Invoke-Native bash @('-c', '. "$1/lib.sh"; loop_log "--- iteration 3 [demo-prog]: step S002 (1 unchecked) on opus-high, attempt 1 ---" >/dev/null; loop_log "$2" >/dev/null', '_', "$root/loopster", $msg)) }
        Assert-True (loop_lock_acquire) 'runner lock'
        try { $r = Invoke-Native $py @('-B', "$root/loopster/status.py") -WorkingDirectory $root }
        finally { loop_lock_release }
        Assert-Equal 0 $r.Code "status.py rc ($side): $($r.Err)"
        $outs[$side] = $r.Out
    }
    Assert-Match 'waiting: usage limit until 2026-12-01 18:00 UTC' $outs['ps1'] 'wait parsed from the lib.ps1 line'
    Assert-Equal $outs['sh'] $outs['ps1'] 'status.py output identical'
    $ev = Invoke-Native $py @('-B', '-c', 'import sys; sys.path.insert(0, sys.argv[1]); import model; [print(e["type"], e["step"], e["program"]) for e in filter(None, (model.parse_log_line(l, "demo-prog") for l in open(sys.argv[2], encoding="utf-8").read().splitlines()))]', "$($script:KitDir)/web", $script:LOG_FILE)
    Assert-Equal "iteration_start S002 demo-prog`nusage_wait S002 demo-prog" $ev.Out.TrimEnd("`n") "model.py events: $($ev.Err)"
}

Test-Case 'lib: stop flag' {
    $root = New-LoopFixture
    Initialize-LoopLib -LoopDir "$root/loopster"
    Assert-True (-not (stop_requested)) 'not set'
    Assert-True (-not (stop_check 'S002')) 'no stop'
    stop_flag_set
    Assert-True (stop_requested) 'set'
    if ($script:HaveBash) { Assert-Equal 'stop flag: set' (Invoke-LibSh $root '[ -e "$STOP_FILE" ] && echo "stop flag: set"').Out.Trim() 'lib.sh sees the same file' }
    Assert-True (stop_check 'S002') 'stop'
    $log = Get-Content -Raw $script:LOG_FILE
    Assert-Match 'UTC\] stop requested by stop flag: stopping after the finished step \(S002\); loopster/start.sh clears the flag\.\n\[[^\]]+\] === Loopster end ===\n$' $log
    stop_flag_clear
    Assert-True (-not (stop_requested)) 'cleared'
}

Test-Case 'lib: push guard blocks and restores pushurl' {
    $root = New-LoopFixture
    Initialize-LoopLib -LoopDir "$root/loopster"
    git -C $root remote add origin https://example.invalid/a.git
    git -C $root remote add second https://example.invalid/b.git
    git -C $root config remote.second.pushurl https://example.invalid/push-b.git
    block_push
    Assert-Equal 'no_push' (git -C $root config --get remote.origin.pushurl)
    Assert-Equal 'no_push' (git -C $root config --get remote.second.pushurl)
    Assert-Equal "origin`t__unset__`nsecond`thttps://example.invalid/push-b.git`n" ([System.IO.File]::ReadAllText($script:PUSHGUARD_FILE)) 'pushguard file as bash writes it'
    block_push   # a second block first restores, so the saved urls stay the real ones
    Assert-Match 'push-b' ([System.IO.File]::ReadAllText($script:PUSHGUARD_FILE))
    restore_push
    Assert-Equal '' ((git -C $root config --get remote.origin.pushurl) -join '') 'origin pushurl unset again'
    Assert-Equal 'https://example.invalid/push-b.git' (git -C $root config --get remote.second.pushurl)
    Assert-True (-not (Test-Path $script:PUSHGUARD_FILE)) 'file removed'
    restore_push   # no file: nothing to do
}

Test-Case 'lib: models.conf parsed as data, whitelist only' {
    $d = New-TestDir
    $conf = Join-Path $d 'models.conf'
    $text = @(
        '# comment', '', 'LOOPSTER_DEFAULT_RUNG="sonnet-high"', "LOOPSTER_LADDER='haiku-low sonnet-high opus-high'",
        'export SOFT_LIMIT=900   # trailing comment', 'LOOPSTER_FLOOR_RUNG=', 'LOOPSTER_RUNG_TRIAL_PIN_RE="(^|[^a-z])(re\"view|\\d)"',
        'LOOPSTER_OWNER_QUEUE="docs/OWNER QUEUE.md"', 'EVIL=$(echo hi)', 'LOOPSTER_ESCALATE=0', 'LOOPSTER_ESCALATE=1', '  PAUSE_SECONDS = 5') -join "`n"
    [System.IO.File]::WriteAllText($conf, $text + "`n")
    $allowed = @('LOOPSTER_DEFAULT_RUNG', 'LOOPSTER_LADDER', 'SOFT_LIMIT', 'LOOPSTER_FLOOR_RUNG', 'LOOPSTER_RUNG_TRIAL_PIN_RE', 'LOOPSTER_OWNER_QUEUE', 'LOOPSTER_ESCALATE', 'PAUSE_SECONDS')
    $m = Read-ModelsConf $conf $allowed
    Assert-Equal 'sonnet-high' $m['LOOPSTER_DEFAULT_RUNG']
    Assert-Equal 'haiku-low sonnet-high opus-high' $m['LOOPSTER_LADDER']
    Assert-Equal '900' $m['SOFT_LIMIT']
    Assert-Equal '' $m['LOOPSTER_FLOOR_RUNG'] 'empty value is set'
    Assert-Equal '(^|[^a-z])(re"view|\d)' $m['LOOPSTER_RUNG_TRIAL_PIN_RE'] 'double-quote escapes'
    Assert-Equal 'docs/OWNER QUEUE.md' $m['LOOPSTER_OWNER_QUEUE']
    Assert-Equal '1' $m['LOOPSTER_ESCALATE'] 'last wins'
    Assert-True (-not $m.Contains('EVIL')) 'not whitelisted'
    Assert-True (-not $m.Contains('PAUSE_SECONDS')) 'spaces around = are not an assignment in sh'
    Assert-Equal 0 (Read-ModelsConf (Join-Path $d 'none.conf') $allowed).Count 'missing file = empty'
    if ($script:HaveBash) {
        $r = Invoke-Native bash @('-c', '. "$1" 2>/dev/null; for k in LOOPSTER_DEFAULT_RUNG LOOPSTER_LADDER SOFT_LIMIT LOOPSTER_RUNG_TRIAL_PIN_RE LOOPSTER_OWNER_QUEUE LOOPSTER_ESCALATE; do printf "%s\n" "${!k}"; done', '_', $conf)
        $mine = @('LOOPSTER_DEFAULT_RUNG', 'LOOPSTER_LADDER', 'SOFT_LIMIT', 'LOOPSTER_RUNG_TRIAL_PIN_RE', 'LOOPSTER_OWNER_QUEUE', 'LOOPSTER_ESCALATE' | ForEach-Object { $m[$_] }) -join "`n"
        Assert-Equal $mine $r.Out.TrimEnd("`n") 'same values as sourcing in bash'
    }
}

Test-Case 'lib: step tags and the ladder' {
    $line = '- [ ] **S017** {rung:opus-xhigh est:21m tok:6.4M} `kit/win/runner.ps1` part 1 {not a tag}'
    Assert-Equal 'opus-xhigh' (step_tag_rung $line)
    Assert-Equal '' (step_tag_rung '- [ ] **S1** no tag') 'no tag'
    Assert-Equal 'sonnet-high' (step_tag_rung '- [ ] **S1** {est:5m rung: sonnet-high}') 'rung anywhere in the block'
    $t = parse_tag $line
    Assert-Equal 'opus-xhigh|21m|6.4M' ("{0}|{1}|{2}" -f $t['rung'], $t['est'], $t['tok'])
    Assert-Equal 0 (parse_tag '- [ ] **S1** {x} plain').Count
    $py = Get-TestPython
    foreach ($l in @($line, '- [ ] **S2** {foo} {est:3m tok:1M}', '- [ ] **S3** {rung : haiku-low}')) {
        $r = Invoke-Native $py @('-B', '-c', 'import sys,json; sys.path.insert(0, sys.argv[1]); import metrics as m; print(json.dumps(m.parse_tag(sys.argv[2]), sort_keys=True))', $script:KitDir, $l)
        $t = parse_tag $l
        $mine = '{' + ((@($t.Keys | Sort-Object | ForEach-Object { '"{0}": "{1}"' -f $_, $t[$_] })) -join ', ') + '}'
        Assert-Equal $r.Out.Trim() $mine "parse_tag like metrics.py for: $l"
    }
    $script:LOOPSTER_LADDER = 'haiku-low sonnet-medium opus-high fable-high'
    Assert-Equal 2 (rung_index 'opus-high')
    Assert-Equal -1 (rung_index 'nope-x')
    Assert-True (rung_valid 'haiku-low')
    Assert-Equal 'fable-high' (rung_up 'opus-high')
    Assert-Equal 'fable-high' (rung_up 'fable-high') 'top stays'
    Assert-Equal 'opus-high' (rung_max 'sonnet-medium' 'opus-high')
    Assert-Equal 'opus-high' (rung_max 'opus-high' 'haiku-low')
}

Test-Case 'lib: metrics append through metrics.py' {
    $root = New-LoopFixture
    Initialize-LoopLib -LoopDir "$root/loopster"
    $f = [ordered]@{ program = 'demo-prog'; step = 'S002'; rung = 'opus-high'; base_rung = 'opus-high'; model = 'opus'; effort = 'high'
        attempt = '1'; resumed = '0'; rc = '0'; started = '100'; ended = '160'; secs = '60'; est_secs = '720'; est_tokens = ''; est_source = 'tag'
        outcome = 'done'; continues = '0'; tag_rung = 'opus-high'; trial_arm = 'off' }
    Assert-True (metrics_record '-' $f @('note=a b')) 'recorded'
    $lines = @(Get-Content $script:METRICS_FILE)
    Assert-Equal 1 $lines.Count
    $rec = $lines[0] | ConvertFrom-Json
    Assert-Equal 'S002' $rec.step
    Assert-Equal 60 $rec.secs 'int key'
    Assert-Equal 'done' $rec.outcome
    Assert-Equal 'a b' $rec.note 'extra pair'
    Assert-True ([System.IO.File]::ReadAllText($script:METRICS_FILE).EndsWith("}`n")) 'LF line end'
}

Test-Case 'Get-LoopPython: LOOPSTER_PYTHON from the environment, else from the machine config (WINDOWS.md 1)' {
    $saved = @{ LOOPSTER_CONFIG = $env:LOOPSTER_CONFIG; LOOPSTER_PYTHON = $env:LOOPSTER_PYTHON }
    try {
        $d = New-TestDir
        $exe = Join-Path $d 'my python.exe'
        [System.IO.File]::WriteAllText($exe, '')
        $cfg = Join-Path $d 'config.env'
        [System.IO.File]::WriteAllText($cfg, "LOOPSTER_PYTHON=$exe`n")
        $env:LOOPSTER_CONFIG = $cfg; $env:LOOPSTER_PYTHON = $null
        Assert-Equal $exe ((Get-LoopPython) -join '|') 'config.env value (a path with a space)'
        $env:LOOPSTER_PYTHON = 'py -3'
        Assert-Equal 'py|-3' ((Get-LoopPython) -join '|') 'environment wins; "py -3" = launcher + version switch'
        $env:LOOPSTER_PYTHON = $null; $env:LOOPSTER_CONFIG = ''
        $r = @(Get-LoopPython)
        if ($r.Count) { Assert-True ($r[0] -notmatch '[\\/]WindowsApps[\\/]') 'search skips the Store stub' }
    }
    finally { foreach ($k in $saved.Keys) { [Environment]::SetEnvironmentVariable($k, $saved[$k]) } }
}

Test-Case 'ConvertTo-WinArgument: argv quoting that CommandLineToArgvW reads back (Start-Detached on Windows)' {
    $bs = [string][char]92
    $cases = [ordered]@{
        'abc' = 'abc'; '' = '""'; 'a b' = '"a b"'; 'C:\p\x' = 'C:\p\x'
        'a"b' = '"a\"b"'; 'C:\a b\' = '"C:\a b\\"'; ('a' + $bs + $bs + '"b') = ('"a' + $bs * 5 + '"b"'); "t`tab" = "`"t`tab`""
    }
    foreach ($k in $cases.Keys) { Assert-Equal $cases[$k] (ConvertTo-WinArgument $k) "argument [$k]" }
}
