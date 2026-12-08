#Requires -Version 7.2
# Kit upgrade at a boundary (kit 4.0): the counterpart of upgrade_helper.sh.
#
#   pwsh -NoProfile -NonInteractive -File loopster/.state/upgrade_helper.run.ps1 <repo root> <runner pid>
#
# Started by runner.ps1 upgrade_check, detached (CIM on Windows, setsid elsewhere), from a COPY of
# loopster/upgrade_helper.ps1 (install.ps1 overwrites this script). The runner has written loopster/.state/upgrade-pending
# (from, to, t, at, program, queue, runner) and exits 9. On Windows nothing captures this script's output, so every
# line goes to loopster/loopster.log through loop_log as `upgrade: ...`.
#   1. Lock wait: every 2 s, at most LOOPSTER_UPGRADE_LOCK_WAIT seconds (600), until the runner pid is gone and no
#      runner holds the loop lock. On timeout: one owner-queue line, remove upgrade-pending, exit 1.
#   2. Version check: <kit home>/VERSION against loopster/KIT_VERSION ([version] compare). Not newer: no install.
#   3. Install: <kit home>/install.ps1 <repo>. Failure: its last 20 lines in the log, one owner-queue line,
#      committed alone.
#   4. Restart: remove upgrade-pending, then loopster/start.ps1 with LOOPSTER_FROM_WATCHDOG=1 (never clears a stop flag).
# ASCII only.
param([Parameter(Position = 0)][string]$Root = '', [Parameter(Position = 1)][string]$RunnerPid = '')
Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'
if (-not $Root -or -not [System.IO.Directory]::Exists($Root)) { [Console]::Error.WriteLine('usage: upgrade_helper.ps1 <repo root> <runner pid>'); exit 64 }
$Root = [System.IO.Path]::GetFullPath($Root)
$env:LOOPSTER_DIR = [System.IO.Path]::Combine($Root, 'loopster')
$env:REPO_ROOT = $Root.TrimEnd('/', '\')
. ([System.IO.Path]::Combine($env:LOOPSTER_DIR, 'lib.ps1'))
$script:LOOPSTER_LOG_QUIET = $true
Set-Location -LiteralPath $script:REPO_ROOT
function ulog { param([string]$M) loop_log "upgrade: $M" }
function pkv {
    param([string]$K)
    $v = ''
    foreach ($l in (Read-LoopLines $script:UPGRADE_PENDING)) { if ($l.StartsWith("$K=")) { $v = $l.Substring($K.Length + 1) } }
    return $v
}
function first_line { param([string]$P) $l = @(Read-LoopLines $P); if ($l.Count) { return $l[0].Trim() }; return '' }
$md = [char]0xB7
$kitHome = loop_kit_home
$kitVer = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'KIT_VERSION')
$from = pkv 'from'; if (-not $from) { $from = first_line $kitVer; if (-not $from) { $from = 'unknown' } }
$prog = pkv 'program'; if (-not $prog) { $prog = program_slug $script:TASKS_FILE }
$q = pkv 'queue'; if ($q) { $script:LOOPSTER_OWNER_QUEUE = $q }
$today = [DateTime]::UtcNow.ToString('yyyy-MM-dd', [System.Globalization.CultureInfo]::InvariantCulture)
$installer = [System.IO.Path]::Combine($kitHome, 'install.ps1')
$startPs = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'start.ps1')
$pwsh = (Get-Process -Id $PID).Path

# 1. lock wait
$max = 600; $n = 0L
if ([long]::TryParse("$env:LOOPSTER_UPGRADE_LOCK_WAIT", [ref]$n) -and $n -ge 0) { $max = $n }
$rp = if ($RunnerPid) { $RunnerPid } else { '?' }
ulog "helper started (pid $PID): waiting for runner $rp to exit (at most ${max}s)"
function runner_pid_alive {
    $i = 0
    if (-not [int]::TryParse($RunnerPid, [ref]$i) -or $i -le 0) { return $false }
    $p = Get-Process -Id $i -ErrorAction SilentlyContinue
    return ($null -ne $p -and -not $p.HasExited)
}
$waited = 0
while ((runner_pid_alive) -or (loop_runner_active)) {
    if ($waited -ge $max) {
        ulog "a runner still holds the Loopster lock after ${max}s; not upgrading, not restarting"
        $to0 = first_line ([System.IO.Path]::Combine($kitHome, 'VERSION')); if (-not $to0) { $to0 = '?' }
        if (-not (owner_queue_add "- $today $md kit upgrade $from -> $to0 not done: a runner was still active $md $(if ($prog) { $prog } else { 'loopster' }) $md owner: run $installer $($script:REPO_ROOT) once the runner is stopped (loopster/start.ps1 -Stop), then loopster/start.ps1 $md meanwhile: the active runner carries on with kit $from")) {
            ulog "could not write the owner queue $($script:LOOPSTER_OWNER_QUEUE)"
        }
        Remove-Item -LiteralPath $script:UPGRADE_PENDING -Force -ErrorAction SilentlyContinue
        exit 1
    }
    Start-Sleep -Seconds 2; $waited += 2
}

# 2. version check ([version] needs 2-4 numeric parts; anything else compares as text)
$to = (first_line ([System.IO.Path]::Combine($kitHome, 'VERSION'))) -replace '\s', ''
$newer = $false
function newer_than {
    param([string]$A, [string]$B)   # $true when $B is newer than $A
    $va = $null; $vb = $null
    if ([version]::TryParse($A, [ref]$va) -and [version]::TryParse($B, [ref]$vb)) { return ($vb -gt $va) }
    return ([string]::CompareOrdinal($B, $A) -gt 0)
}
if (-not $to) { ulog "no installed kit version ($([System.IO.Path]::Combine($kitHome, 'VERSION'))); not installing" }
elseif ($to -ceq $from) { ulog "kit already current ($from); not installing" }
elseif (-not (newer_than $from $to)) { ulog "installed kit $to is not newer than $from; not installing" }
else { $newer = $true }

# 3. install
if ($newer) {
    ulog "installing kit ${to}: $installer $($script:REPO_ROOT)"
    $r = Invoke-Native $pwsh @('-NoProfile', '-NonInteractive', '-File', $installer, $script:REPO_ROOT) -WorkingDirectory $script:REPO_ROOT
    $tail = @("$($r.Out)$($r.Err)" -split "`n" | ForEach-Object { $_.TrimEnd("`r") } | Where-Object { $_ -ne '' } | Select-Object -Last 20)
    if ($r.Code -eq 0) {
        foreach ($l in $tail) { ulog "install: $l" }
        $now = first_line $kitVer; if (-not $now) { $now = $to }
        ulog "kit $from -> $now installed"
    }
    else {
        ulog "install failed (rc $($r.Code)); last lines:"
        foreach ($l in $tail) { ulog "install: $l" }
        $msg = 'chore(loopster): kit upgrade failed'
        runner_commit_begin $msg @($script:LOOPSTER_OWNER_QUEUE)
        if (-not (owner_queue_add "- $today $md kit upgrade $from -> $to failed $md $(if ($prog) { $prog } else { 'loopster' }) $md owner: read loopster/loopster.log, run $installer $($script:REPO_ROOT) by hand $md meanwhile: the runner restarted on kit $from")) {
            ulog "could not write the owner queue $($script:LOOPSTER_OWNER_QUEUE)"
        }
        if (loop_commit $msg @($script:LOOPSTER_OWNER_QUEUE)) { runner_commit_end }
        else { ulog 'could not commit the owner-queue line; it stays in the working tree (the next start commits it)' }
    }
}

# 4. restart
Remove-Item -LiteralPath $script:UPGRADE_PENDING -Force -ErrorAction SilentlyContinue
$env:LOOPSTER_FROM_WATCHDOG = '1'
$r = Invoke-Native $pwsh @('-NoProfile', '-NonInteractive', '-File', $startPs) -WorkingDirectory $script:REPO_ROOT
$first = @("$($r.Out)$($r.Err)" -split "`n" | ForEach-Object { $_.TrimEnd("`r") } | Where-Object { $_ -ne '' } | Select-Object -First 1)
ulog "restart: $(if ($first.Count) { $first[0] } else { '' }) (rc $($r.Code))"
exit $r.Code
