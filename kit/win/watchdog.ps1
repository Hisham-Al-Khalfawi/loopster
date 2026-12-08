#Requires -Version 7.2
# Restart this repository's loop runner when it should be running (kit 4.0): the counterpart of
# watchdog.sh. Run by Task Scheduler (loopster/autostart.ps1 enable: at logon and every 5 minutes) or by hand.
#
#   loopster/watchdog.ps1          start loopster/start.ps1 when no stop flag is set, no runner is active, no kit upgrade
#                              is in progress (loopster/.state/upgrade-pending younger than 15 min) and work is queued
#                              (an unchecked step, or a queued program); else do nothing
#   loopster/watchdog.ps1 -Boot    the same; before starting, run loopster/on_boot.ps1 when it exists (platform-owned hook,
#                              e.g. start the platform's containers; the kit never ships or overwrites it); output
#                              goes to loopster/loopster.log. The first run of a boot runs the hook too (once per boot id).
#
# Only this repository's runner: every path comes from this script's own location. One watchdog per repo at a time
# (loopster/.state/watchdog.lock; a second one exits at once). Actions are logged to loopster/loopster.log as `watchdog: ...`;
# a no-op logs nothing (with -Boot: one line saying why). Exit 0 unless the start failed (then start.ps1's code).
# ASCII only.
param([switch]$Boot, [Parameter(ValueFromRemainingArguments)][string[]]$Rest = @())
Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'
if (@($Rest | Where-Object { $_ -ceq '--boot' }).Count) { $Boot = [switch]$true; $Rest = @($Rest | Where-Object { $_ -cne '--boot' }) }
if (@($Rest | Where-Object { $null -ne $_ }).Count) { [Console]::Error.WriteLine('usage: loopster/watchdog.ps1 [-Boot]'); exit 64 }

# Task Scheduler gives a plain logon environment: PATH and the loop settings come from loopster/.state/start-env
# (written by start.ps1 and autostart.ps1 enable) before lib.ps1 runs git. KEY=value lines; nothing is evaluated.
$startEnv = [System.IO.Path]::Combine($PSScriptRoot, '.state', 'start-env')
if ([System.IO.File]::Exists($startEnv)) {
    foreach ($l in [System.IO.File]::ReadAllLines($startEnv)) {
        if ($l -cmatch '^([A-Za-z_][A-Za-z0-9_]*)=(.*)$' -and $Matches[1] -cne 'LOOPSTER_DIR' -and $Matches[1] -cne 'LOOPSTER_FROM_WATCHDOG') {
            [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2])
        }
    }
}
$env:LOOPSTER_DIR = $PSScriptRoot
. ([System.IO.Path]::Combine($PSScriptRoot, 'lib.ps1'))
$script:LOOPSTER_LOG_QUIET = $true

[void][System.IO.Directory]::CreateDirectory($script:STATE_DIR)
$wdLock = Lock-LoopFile ([System.IO.Path]::Combine($script:STATE_DIR, 'watchdog.lock')) 0
if ($null -eq $wdLock) { exit 0 }
try {
    Set-Location -LiteralPath $script:REPO_ROOT
    $why = ''
    if (stop_requested) { $why = 'stop flag set (loopster/start.sh clears it)' }
    elseif (loop_runner_active) { $why = 'runner already active' }
    elseif (upgrade_pending_fresh) { $why = 'kit upgrade in progress (loopster/.state/upgrade-pending)' }
    elseif ((unchecked_in $script:TASKS_FILE) -eq 0 -and -not (next_queued)) { $why = 'no work (no unchecked step, no queued program)' }
    if ($why) {
        if ($Boot) { loop_log "watchdog: boot: $why; not starting" }
        exit 0
    }

    $pwsh = (Get-Process -Id $PID).Path
    $hook = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'on_boot.ps1')
    $hookDone = [System.IO.Path]::Combine($script:STATE_DIR, 'boot-hook.done')
    $bid = boot_id
    $last = if ([System.IO.File]::Exists($hookDone)) { [System.IO.File]::ReadAllText($hookDone).Trim() } else { '' }
    if (-not $Boot -and $bid -and [System.IO.File]::Exists($hook) -and $last -cne $bid) {
        $Boot = [switch]$true; loop_log 'watchdog: first run since boot; running the boot hook first'
    }
    if ($Boot -and [System.IO.File]::Exists($hook)) {
        loop_log 'watchdog: boot: running loopster/on_boot.ps1'
        if ($bid) { Write-LoopFile $hookDone "$bid`n" }
        # At most 15 minutes; output appended to loopster/loopster.log (a sh/cmd wrapper on neither OS: pwsh does it).
        $wrap = '$ErrorActionPreference = ''Continue''; & $env:LOOPSTER_HOOK_FILE *>> $env:LOOPSTER_HOOK_LOG; exit $LASTEXITCODE'
        $psi = [System.Diagnostics.ProcessStartInfo]::new($pwsh)
        foreach ($x in '-NoProfile', '-NonInteractive', '-Command', $wrap) { $psi.ArgumentList.Add($x) }
        $psi.Environment['LOOPSTER_HOOK_FILE'] = $hook; $psi.Environment['LOOPSTER_HOOK_LOG'] = $script:LOG_FILE
        $psi.UseShellExecute = $false; $psi.CreateNoWindow = $true; $psi.WorkingDirectory = $script:REPO_ROOT
        $p = [System.Diagnostics.Process]::Start($psi)
        if ($p.WaitForExit(900000)) { $rc = $p.ExitCode } else { try { $p.Kill($true) } catch { }; $rc = 124 }
        loop_log "watchdog: on_boot.ps1 exited $rc"
    }

    $env:LOOPSTER_FROM_WATCHDOG = '1'
    $r = Invoke-Native $pwsh @('-NoProfile', '-NonInteractive', '-File', [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'start.ps1')) -WorkingDirectory $script:REPO_ROOT
    Remove-Item Env:LOOPSTER_FROM_WATCHDOG -ErrorAction SilentlyContinue
    $out = @("$($r.Out)$($r.Err)" -split "`n" | ForEach-Object { $_.TrimEnd("`r") } | Where-Object { $_ -ne '' })
    if ($r.Code -eq 0 -and (($out -ccontains 'Loopster started.') -or ($out -ccontains 'loop started.'))) { loop_log 'watchdog: started runner' }  # names: old
    elseif ($r.Code -eq 0) { loop_log "watchdog: start.sh started nothing: $(@($out)[0])" }
    else {
        loop_log "watchdog: start failed (rc $($r.Code)): $(@($out)[-1])"
        exit $r.Code
    }
}
finally { $wdLock.Dispose() }
exit 0
