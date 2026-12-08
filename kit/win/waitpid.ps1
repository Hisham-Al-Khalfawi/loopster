#Requires -Version 7.2
# Wait for a job started with loopster/detach.ps1 (kit 4.0): the counterpart of loopster/waitpid.sh.
#
#   loopster/waitpid.ps1 <name> [max seconds, default 600]
#
# Exit 0: the job has finished (read loopster/<name>.log for its result).
# Exit 124: still running after the wait: record WAITING in loopster/PROGRESS.md and hand off.
# Exit 2: no pid file.
# The pid file holds `<pid> [<created>]`; with a creation time (FILETIME ticks) a reused pid counts as finished.
# ASCII only.
Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'
if ($args.Count -lt 1) { [Console]::Error.WriteLine('usage: loopster/waitpid.ps1 <name> [max seconds]'); exit 64 }
$name = [string]$args[0]
$max = 600
if ($args.Count -ge 2) { if ("$($args[1])" -cmatch '^[0-9]+$') { $max = [long]$args[1] } }
$pidf = [System.IO.Path]::Combine($PSScriptRoot, "$name.pid")
if (-not [System.IO.File]::Exists($pidf)) { [Console]::Error.WriteLine("no pid file $pidf"); exit 2 }
$f = @(([System.IO.File]::ReadAllText($pidf)).Trim() -split '\s+')
$jobPid = 0; [void][int]::TryParse($f[0], [ref]$jobPid)
$created = 0L; if ($f.Count -ge 2) { [void][long]::TryParse($f[1], [ref]$created) }

function job_alive {
    if ($jobPid -le 0) { return $false }
    $p = Get-Process -Id $jobPid -ErrorAction SilentlyContinue
    if (-not $p) { return $false }
    try { if ($p.HasExited) { return $false } } catch { }
    if ($created -gt 0) {
        # Windows: exact (GetProcessTimes), matched within 1 ms. Elsewhere .NET derives it from the boot time and
        # clock ticks, which two readers can see a little apart: 2 s.
        $tol = if ($IsWindows) { 10000 } else { 20000000 }
        try { if ([Math]::Abs($p.StartTime.ToFileTimeUtc() - $created) -gt $tol) { return $false } } catch { }
    }
    return $true
}

$end = [DateTime]::UtcNow.AddSeconds($max)
while (job_alive) {
    if ([DateTime]::UtcNow -ge $end) { "$name (pid $jobPid) still running after ${max}s"; exit 124 }
    Start-Sleep -Seconds ([Math]::Min(5, [Math]::Max(1, ($end - [DateTime]::UtcNow).TotalSeconds)))
}
"$name (pid $jobPid) finished; see $([System.IO.Path]::Combine($PSScriptRoot, "$name.log"))"
exit 0
