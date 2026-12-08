# Tests for kit/win install.ps1, autostart.ps1 (Task Scheduler fake), watchdog.ps1 and upgrade_helper.ps1 (S021).
# Uses New-RunFixture (test_run_loop.ps1) and Add-WinScripts / Invoke-LoopScript / Wait-Until / Test-LockHeld
# (test_start.ps1), dot-sourced before this file.

function New-PlainRepo {
    # A git repository <new temp dir>/<name> with one commit; returns its root as git prints it.
    param([string]$Name = 'proj', [string]$Gitignore = $null)
    $root = Join-Path (New-TestDir) $Name
    New-Item -ItemType Directory -Path $root | Out-Null
    git -C $root init -q; git -C $root config user.email t@example.invalid; git -C $root config user.name t
    [System.IO.File]::WriteAllText((Join-Path $root 'README.md'), "x`n")
    if ($null -ne $Gitignore) { [System.IO.File]::WriteAllText((Join-Path $root '.gitignore'), $Gitignore) }
    git -C $root add -A; git -C $root commit -q -m init
    return (git -C $root rev-parse --show-toplevel).Trim()
}
function Invoke-Pwsh {
    # pwsh -File <script> <args>, output captured; Env: extra variables (null removes).
    param([string]$Script, [string[]]$Arguments = @(), [hashtable]$Env = @{}, [string]$Cwd = '')
    $psi = [System.Diagnostics.ProcessStartInfo]::new($script:PwshExe)
    foreach ($x in @('-NoProfile', '-NonInteractive', '-File', $Script) + $Arguments) { $psi.ArgumentList.Add($x) }
    $psi.UseShellExecute = $false; $psi.RedirectStandardOutput = $true; $psi.RedirectStandardError = $true
    $psi.WorkingDirectory = if ($Cwd) { $Cwd } else { (Get-Location).ProviderPath }
    foreach ($k in @($psi.Environment.Keys)) { if ($k -match '^(LOOPSTER_|REPO_ROOT$)') { [void]$psi.Environment.Remove($k) } }
    foreach ($k in $Env.Keys) { if ($null -eq $Env[$k]) { [void]$psi.Environment.Remove($k) } else { $psi.Environment[$k] = [string]$Env[$k] } }
    $p = [System.Diagnostics.Process]::Start($psi)
    $o = $p.StandardOutput.ReadToEndAsync(); $e = $p.StandardError.ReadToEndAsync()
    if (-not $p.WaitForExit(120000)) { $p.Kill($true); throw "$Script did not finish" }
    $p.WaitForExit()
    return [pscustomobject]@{ Code = $p.ExitCode; Out = $o.Result; Err = $e.Result }
}
$script:InstallPs1 = Join-Path $script:WinDir 'install.ps1'

Test-Case 'install.ps1: same files, modes, commit and .gitignore/.gitattributes as install.sh' {
    if (-not $script:HaveBashRun) { Write-Host '     (skipped: no bash)'; return }
    $a = New-PlainRepo 'proj' "node_modules/"
    $b = New-PlainRepo 'proj' "node_modules/"
    $rb = Invoke-WithStdin 'bash' @((Join-Path $script:KitDir 'install.sh'), $a)
    $rp = Invoke-Pwsh $script:InstallPs1 @($b)
    Assert-Equal 0 $rb.Code "install.sh: $($rb.Err)"
    Assert-Equal 0 $rp.Code "install.ps1: $($rp.Err)"
    $mask = { param($t, $r) ($t -replace "`r", '').Replace($r, '<repo>') -replace '\([0-9a-f]{7,}\)', '(<sha>)' }
    Assert-Equal (& $mask $rb.Out $a) (& $mask $rp.Out $b) 'stdout'
    Assert-Equal ((git -C $a ls-files -s) -join "`n") ((git -C $b ls-files -s) -join "`n") 'index: paths, modes and contents'
    Assert-Equal ((git -C $a log -1 --format=%s --name-status) -join "`n") ((git -C $b log -1 --format=%s --name-status) -join "`n") 'commit'
    Assert-True ((git -C $b ls-files loopster) -contains 'loopster/watchdog.ps1') 'the PowerShell set is installed'
    Assert-Equal "# loopster: Loopster files are LF on every OS`nloopster/** text eol=lf`n" ([System.IO.File]::ReadAllText((Join-Path $b '.gitattributes'))) '.gitattributes lines'
    Assert-Equal 'loopster/PROMPT.md: eol: lf' ((git -C $b check-attr eol -- loopster/PROMPT.md) -join '') 'git reads the attribute'
    Assert-Equal '' "$(git -C $b status --short)" 'tree clean after install.ps1'
    $r2 = Invoke-Pwsh $script:InstallPs1 @($b)
    Assert-Equal 0 $r2.Code
    Assert-Equal "Loopster already up to date in $b" $r2.Out.Trim() 'second run'
    Assert-Equal 1 @(Select-String -Path (Join-Path $b '.gitattributes') -SimpleMatch 'text eol=lf').Count 'line added once'
    # an installed kit home is flat: install.ps1 next to every file
    $kh = Join-Path (New-TestDir) 'kit'
    New-Item -ItemType Directory $kh | Out-Null
    Get-ChildItem $script:KitDir -File | Copy-Item -Destination $kh
    Get-ChildItem $script:WinDir -File -Filter '*.ps1' | Copy-Item -Destination $kh
    New-Item -ItemType Directory (Join-Path $kh 'engine') | Out-Null
    Get-ChildItem (Join-Path $script:KitDir 'engine') -File -Filter '*.py' | Copy-Item -Destination (Join-Path $kh 'engine')
    New-Item -ItemType Directory (Join-Path $kh 'engine/agents') | Out-Null
    Get-ChildItem (Join-Path $script:KitDir 'engine/agents') -File -Filter '*.py' | Copy-Item -Destination (Join-Path $kh 'engine/agents')
    Copy-Item (Join-Path (Split-Path -Parent $script:KitDir) 'VERSION') $kh
    $c = New-PlainRepo 'proj' "node_modules/"
    $rc = Invoke-Pwsh (Join-Path $kh 'install.ps1') @($c)
    Assert-Equal 0 $rc.Code "flat kit: $($rc.Err)"
    Assert-Equal ((git -C $a ls-files -s) -join "`n") ((git -C $c ls-files -s) -join "`n") 'flat kit home installs the same'
}

Test-Case 'install.ps1: refusals (not a repo, foreign loopster/, runner active)' {
    $d = New-TestDir
    $r = Invoke-Pwsh $script:InstallPs1 @($d)
    Assert-Equal 2 $r.Code 'not a git repo'
    Assert-Match '^not inside a git repository: ' $r.Err
    $f = New-PlainRepo 'foreign'
    New-Item -ItemType Directory (Join-Path $f 'loopster') | Out-Null
    [System.IO.File]::WriteAllText((Join-Path $f 'loopster/notes.txt'), "mine`n")
    $r = Invoke-Pwsh $script:InstallPs1 @($f)
    Assert-Equal 3 $r.Code 'foreign loopster/'
    Assert-Match 'is not a Loopster kit' $r.Err
    $g = New-PlainRepo 'busy'
    Assert-Equal 0 (Invoke-Pwsh $script:InstallPs1 @($g)).Code 'first install'
    $h = Lock-LoopFile (Join-Path $g 'loopster/.lock') 0
    try {
        $r = Invoke-Pwsh $script:InstallPs1 @($g)
        Assert-Equal 4 $r.Code 'runner active'
        Assert-Match 'a Loopster runner is active' $r.Err
    } finally { $h.Dispose() }
}

Test-Case 'autostart.ps1: enable/status/disable through the Task Scheduler fake; other tasks untouched' {
    $root = New-RunFixture 'auto start'
    Add-WinScripts $root
    Copy-Item (Join-Path $script:WinDir 'autostart.ps1') (Join-Path $root 'loopster/autostart.ps1')
    $fake = Join-Path (Split-Path -Parent $root) 'tasks'
    New-Item -ItemType Directory $fake | Out-Null
    [System.IO.File]::WriteAllText((Join-Path $fake 'other.json'), '{"Name":"other","Description":"/elsewhere","Triggers":[]}')
    $e = @{ LOOPSTER_SCHTASKS_FAKE = $fake }
    $u = Invoke-LoopScript $root 'autostart.ps1' @('bogus') -Env $e
    Assert-Equal 64 $u.Code 'usage'
    $s = Invoke-LoopScript $root 'autostart.ps1' @('status') -Env $e
    Assert-Equal 'autostart: disabled' $s.Out.Trim()
    # the 4.x task \loop-kit\loop-<name>-<hash> counts as ours until 5.0: status reports it, enable replaces it  # names: old
    $oldName = "loop-auto-start-$(path_hash $root)"  # names: old
    [System.IO.File]::WriteAllText((Join-Path $fake "$oldName.json"), (@{ Name = $oldName; Description = $root; Triggers = @() } | ConvertTo-Json))
    $s = Invoke-LoopScript $root 'autostart.ps1' @('status') -Env $e
    Assert-Match '^autostart: enabled \(task differs' $s.Out '4.x task reported'
    $en = Invoke-LoopScript $root 'autostart.ps1' @('enable') -Env $e
    Assert-Equal 0 $en.Code "enable: $($en.Err)"
    Assert-Match '^autostart: enabled for .*task \\loopster\\loopster-auto-start-[0-9a-f]{6};' $en.Out
    Assert-True (-not (Test-Path (Join-Path $fake "$oldName.json"))) '4.x task removed by enable'
    $name = "loopster-auto-start-$(path_hash $root)"
    $j = Get-Content -Raw (Join-Path $fake "$name.json") | ConvertFrom-Json
    Assert-Equal $root $j.Description 'description = repository path'
    Assert-Equal 'logon:PT1M repeat:PT5M' (@($j.Triggers) -join ' ') 'triggers'
    Assert-Match '-File ".*loopster[/\\]watchdog\.ps1"$' $j.Arguments 'action runs the watchdog'
    Assert-Equal $root $j.WorkingDirectory 'working directory'
    Assert-True (Test-Path (Join-Path $root 'loopster/.state/start-env')) 'start-env written'
    $s = Invoke-LoopScript $root 'autostart.ps1' @('status') -Env $e
    $sl = @($s.Out -split "`n" | ForEach-Object { $_.TrimEnd("`r") })
    Assert-Equal 'autostart: enabled' $sl[0]
    Assert-True ($sl -contains 'trigger: at logon (delay PT1M)') "logon trigger in: $($s.Out)"
    Assert-True ($sl -contains 'trigger: every PT5M') 'repeat trigger'
    # changed task -> differs
    $j.Arguments = 'x'; [System.IO.File]::WriteAllText((Join-Path $fake "$name.json"), ($j | ConvertTo-Json))
    $s = Invoke-LoopScript $root 'autostart.ps1' @('status') -Env $e
    Assert-Match '^autostart: enabled \(task differs' $s.Out
    Assert-Equal 0 (Invoke-LoopScript $root 'autostart.ps1' @('enable') -Env $e).Code 're-enable refreshes'
    Assert-Equal 'autostart: enabled' @((Invoke-LoopScript $root 'autostart.ps1' @('status') -Env $e).Out -split "`n")[0].TrimEnd("`r")
    $d = Invoke-LoopScript $root 'autostart.ps1' @('disable') -Env $e
    Assert-Equal 0 $d.Code
    Assert-True (-not (Test-Path (Join-Path $fake "$name.json"))) 'our task removed'
    Assert-True (Test-Path (Join-Path $fake 'other.json')) 'other task kept'
    # same name, other description: not ours
    [System.IO.File]::WriteAllText((Join-Path $fake "$name.json"), '{"Name":"x","Description":"/another/repo","Triggers":[]}')
    Assert-Equal 'autostart: disabled' (Invoke-LoopScript $root 'autostart.ps1' @('status') -Env $e).Out.Trim()
    Assert-Equal 1 (Invoke-LoopScript $root 'autostart.ps1' @('enable') -Env $e).Code 'enable refuses a foreign task'
    Assert-Equal 0 (Invoke-LoopScript $root 'autostart.ps1' @('disable') -Env $e).Code
    Assert-True (Test-Path (Join-Path $fake "$name.json")) 'foreign task with our name kept'
    if (-not $IsWindows) {
        $n = Invoke-LoopScript $root 'autostart.ps1' @('status') -Env @{ LOOPSTER_SCHTASKS_FAKE = $null }
        Assert-Equal 3 $n.Code 'no Task Scheduler off Windows'
    }
}

Test-Case 'watchdog.ps1: stop flag, no work, boot hook once per boot, starts the runner' {
    $root = New-RunFixture 'wd'
    Add-WinScripts $root
    Copy-Item (Join-Path $script:WinDir 'watchdog.ps1') (Join-Path $root 'loopster/watchdog.ps1')
    $log = Join-Path $root 'loopster/loopster.log'
    $stop = Join-Path (git -C $root rev-parse --absolute-git-dir).Trim() 'loop-stop'
    [System.IO.File]::WriteAllText($stop, '')
    $r = Invoke-LoopScript $root 'watchdog.ps1'
    Assert-Equal 0 $r.Code
    Assert-True (-not (Test-Path $log)) 'a no-op logs nothing'
    $r = Invoke-LoopScript $root 'watchdog.ps1' @('-Boot')
    Assert-Equal 0 $r.Code
    Assert-True ((Get-LogMessages $root) -contains 'watchdog: boot: stop flag set (loopster/start.sh clears it); not starting') 'boot no-op line'
    Remove-Item $stop
    $r = Invoke-LoopScript $root 'watchdog.ps1' @('--bogus')
    Assert-Equal 64 $r.Code 'usage'
    [System.IO.File]::WriteAllText((Join-Path $root 'loopster/on_boot.ps1'), "'hook ran in ' + (Get-Location).Path`nexit 3`n")
    $scen = Set-StubScenario $root @(@{ tick = $true; marker = 'STEP_DONE {step}' }, @{ tick = $true; marker = 'STEP_DONE {step}' })
    $r = Invoke-LoopScript $root 'watchdog.ps1' -Scenario $scen
    Assert-Equal 0 $r.Code "watchdog: $($r.Err)"
    Wait-Until { -not (Test-LockHeld $root) -and ((Get-LogMessages $root) -contains '=== Loopster end ===') } 60 'the runner to finish'
    $m = @(Get-LogMessages $root)
    foreach ($x in 'watchdog: first run since boot; running the boot hook first', 'watchdog: boot: running loopster/on_boot.ps1',
        'watchdog: on_boot.ps1 exited 3', 'watchdog: started runner') { Assert-True ($m -contains $x) "log has [$x] in: $($m -join ' | ')" }
    Assert-Match "(?m)^hook ran in $([regex]::Escape($root) -replace '/', '[/\\]')" ([System.IO.File]::ReadAllText($log)) 'hook output in the log'
    Assert-Equal "boot-test`n" ([System.IO.File]::ReadAllText((Join-Path $root 'loopster/.state/boot-hook.done'))) 'boot id recorded'
    Assert-True ($m -contains 'archived program fix-prog -> loopster/archive/' -or @($m | Where-Object { $_ -like 'archived program fix-prog*' }).Count -eq 1) 'the runner ran the program'
    # same boot, a program queued: the hook does not run twice
    New-Item -ItemType Directory -Force (Join-Path $root 'loopster/queue') | Out-Null
    [System.IO.File]::WriteAllText((Join-Path $root 'loopster/queue/20260101000000-two.md'), "<!-- program: two -->`n# two`n`n## T1 - x`n`n- [ ] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: true`n")
    $scen = Set-StubScenario $root @(@{ tick = $true; marker = 'STEP_DONE {step}' })
    $before = @(Get-LogMessages $root).Count
    $r = Invoke-LoopScript $root 'watchdog.ps1' -Scenario $scen
    Assert-Equal 0 $r.Code
    Wait-Until { -not (Test-LockHeld $root) -and (@(Get-LogMessages $root | Select-Object -Skip $before) -contains '=== Loopster end ===') } 60 'the second runner'
    $m2 = @(Get-LogMessages $root | Select-Object -Skip $before)
    Assert-True (-not ($m2 -match 'on_boot')) "no second hook run: $($m2 -join ' | ')"
    Assert-True ($m2 -contains 'watchdog: started runner') "started again in: $($m2 -join ' | ')"
    # held watchdog lock: a second watchdog exits at once
    $h = Lock-LoopFile (Join-Path $root 'loopster/.state/watchdog.lock') 0
    try { Assert-Equal 0 (Invoke-LoopScript $root 'watchdog.ps1' @('-Boot')).Code } finally { $h.Dispose() }
}

function New-UpgradeFixture {
    param([string]$Version, [string]$InstallBody)
    $root = New-RunFixture 'upg'
    Add-WinScripts $root
    Copy-Item (Join-Path $script:WinDir 'upgrade_helper.ps1') (Join-Path $root 'loopster/upgrade_helper.ps1')
    git -C $root add loopster/upgrade_helper.ps1; git -C $root commit -q -m helper
    $kh = Join-Path (Split-Path -Parent $root) 'kit-home'
    New-Item -ItemType Directory -Force $kh | Out-Null
    [System.IO.File]::WriteAllText((Join-Path $kh 'VERSION'), "$Version`n")
    [System.IO.File]::WriteAllText((Join-Path $kh 'install.ps1'), $InstallBody)
    New-Item -ItemType Directory -Force (Join-Path $root 'loopster/.state') | Out-Null
    [System.IO.File]::WriteAllText((Join-Path $root 'loopster/.state/upgrade-pending'), "from=4.0.0`nto=$Version`nt=$([DateTimeOffset]::UtcNow.ToUnixTimeSeconds())`nat=step`nprogram=fix-prog`nqueue=loopster/OWNER_QUEUE.md`n")
    [System.IO.File]::WriteAllText((Join-Path (git -C $root rev-parse --absolute-git-dir).Trim() 'loop-stop'), '')
    return $root
}

Test-Case 'upgrade_helper.ps1: install, failure, not newer, lock-wait timeout' {
    $ok = "param(`$r)`n'stub install ok'`n[System.IO.File]::WriteAllText((Join-Path `$r 'loopster/KIT_VERSION'), ""9.10.0``n"")`n"
    $root = New-UpgradeFixture '9.10.0' $ok
    $r = Invoke-LoopScript $root 'upgrade_helper.ps1' @($root, '')
    Assert-Equal 0 $r.Code "helper: $($r.Err)"
    $m = @(Get-LogMessages $root)
    foreach ($x in 'upgrade: install: stub install ok', 'upgrade: kit 4.0.0 -> 9.10.0 installed', 'upgrade: restart: stop flag set: not starting (loopster/start.ps1 clears it) (rc 0)') {
        Assert-True ($m -contains $x) "log has [$x] in: $($m -join ' | ')"
    }
    Assert-True (-not (Test-Path (Join-Path $root 'loopster/.state/upgrade-pending'))) 'upgrade-pending removed'

    $root = New-UpgradeFixture '9.10.0' "'boom'`nexit 3`n"
    $r = Invoke-LoopScript $root 'upgrade_helper.ps1' @($root, '')
    $m = @(Get-LogMessages $root)
    Assert-True ($m -contains 'upgrade: install failed (rc 3); last lines:') "failure line in: $($m -join ' | ')"
    Assert-True ($m -contains 'upgrade: install: boom') 'install output'
    Assert-Equal 'chore(loopster): kit upgrade failed' (git -C $root log -1 --format=%s) 'owner-queue line committed'
    Assert-Match "(?m)^- [0-9-]+ $([char]0xB7) kit upgrade 4\.0\.0 -> 9\.10\.0 failed $([char]0xB7) fix-prog $([char]0xB7) owner: " ([System.IO.File]::ReadAllText((Join-Path $root 'loopster/OWNER_QUEUE.md')))
    Assert-Equal '' "$(git -C $root status --short)" 'tree clean'

    $root = New-UpgradeFixture '3.9.0' $ok
    [void](Invoke-LoopScript $root 'upgrade_helper.ps1' @($root, ''))
    Assert-True ((Get-LogMessages $root) -contains 'upgrade: installed kit 3.9.0 is not newer than 4.0.0; not installing') 'not newer'

    $root = New-UpgradeFixture '9.10.0' $ok
    $r = Invoke-LoopScript $root 'upgrade_helper.ps1' @($root, "$PID") -Env @{ LOOPSTER_UPGRADE_LOCK_WAIT = '0' }
    Assert-Equal 1 $r.Code 'timeout exit'
    Assert-True ((Get-LogMessages $root) -contains 'upgrade: a runner still holds the Loopster lock after 0s; not upgrading, not restarting') 'timeout line'
    Assert-Match 'kit upgrade 4\.0\.0 -> 9\.10\.0 not done: a runner was still active' ([System.IO.File]::ReadAllText((Join-Path $root 'loopster/OWNER_QUEUE.md')))
    Assert-True (-not (Test-Path (Join-Path $root 'loopster/.state/upgrade-pending'))) 'upgrade-pending removed after timeout'
}
