#Requires -Version 7.2
# Loop worker in-session loop guard (kit 4.7, FEATURES 18.2): the counterpart of loopster/guard.sh. A
# PostToolUse and PostToolUseFailure hook, registered only in loop workers by the runner's worker settings file,
# beside turn_budget.ps1. A thin wrapper: the logic is loopster/engine/guard.py (one module for both shells).
#
# Env (set by loopster/runner.ps1): LOOPSTER_GUARD_STATE, LOOPSTER_GUARD_REPEATS, LOOPSTER_GUARD_NUDGES, LOOPSTER_GUARD_STOP,
# LOOPSTER_STEP_ID, LOOPSTER_GUARD_PY (the runner's Python: the command and its switches, tab-separated). Never breaks a
# worker: any problem -> exit 0, silent. ASCII only.
$ErrorActionPreference = 'Stop'
try {
    if (-not $env:LOOPSTER_GUARD_STATE) { exit 0 }
    $py = [System.IO.Path]::Combine((Split-Path -Parent $PSCommandPath), 'engine', 'guard.py')
    if (-not [System.IO.File]::Exists($py)) { exit 0 }
    $cmd = @(); if ($env:LOOPSTER_GUARD_PY) { $cmd = @($env:LOOPSTER_GUARD_PY -split "`t" | Where-Object { $_ }) }
    if (-not $cmd.Count) {
        foreach ($n in 'python3', 'python') {
            $c = @(Get-Command $n -CommandType Application -ErrorAction SilentlyContinue | Where-Object { $_.Source -notmatch '[\\/]WindowsApps[\\/]' })
            if ($c.Count) { $cmd = @($c[0].Source); break }
        }
    }
    if (-not $cmd.Count) { exit 0 }
    $hookIn = [Console]::In.ReadToEnd()
    $psi = [System.Diagnostics.ProcessStartInfo]::new($cmd[0])
    foreach ($a in @($cmd | Select-Object -Skip 1) + @('-B', $py, 'hook')) { $psi.ArgumentList.Add($a) }
    $psi.RedirectStandardInput = $true; $psi.RedirectStandardOutput = $true; $psi.RedirectStandardError = $true
    $psi.UseShellExecute = $false
    $psi.StandardInputEncoding = [System.Text.UTF8Encoding]::new($false)
    $psi.StandardOutputEncoding = [System.Text.UTF8Encoding]::new($false)
    $p = [System.Diagnostics.Process]::Start($psi)
    $p.StandardInput.Write($hookIn); $p.StandardInput.Close()
    $errTask = $p.StandardError.ReadToEndAsync()
    $out = $p.StandardOutput.ReadToEnd()
    $p.WaitForExit(); [void]$errTask.Result
    if ($out) { [Console]::Out.Write($out) }
} catch { exit 0 }
exit 0
