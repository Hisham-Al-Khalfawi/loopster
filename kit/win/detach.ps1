#Requires -Version 7.2
# Run a command fully detached, so it survives the worker session being killed (kit 4.0):
# the counterpart of loopster/detach.sh.
#
#   loopster/detach.ps1 <name> <command> [args...]
#
# Output (stdout and stderr) goes to loopster/<name>.log, the pid to loopster/<name>.pid (`<pid> <created>`: creation time
# as FILETIME ticks, so waitpid.ps1 is safe against pid reuse). Runs in the current directory. The job is created
# through CIM on Windows (outside the worker's Job Object), through setsid elsewhere. A <command> ending in .ps1
# runs with pwsh -File. Wait for it with: loopster/waitpid.ps1 <name> [max seconds]
# Internal: detach.ps1 --run <name> <dir> <command> [args...] is the detached wrapper itself. ASCII only.
Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'
$loopDir = $PSScriptRoot
$a = @($args)

if ($a.Count -ge 4 -and $a[0] -ceq '--run') {
    # The detached wrapper: write our own pid, run the command with output to the log, exit with its code.
    $name = $a[1]; $dir = $a[2]; $cmd = $a[3]; $rest = @($a | Select-Object -Skip 4)
    $log = [System.IO.Path]::Combine($loopDir, "$name.log"); $pidf = [System.IO.Path]::Combine($loopDir, "$name.pid")
    $self = Get-Process -Id $PID
    [System.IO.File]::WriteAllText("$pidf.tmp", "$PID $($self.StartTime.ToFileTimeUtc())`n")
    [System.IO.File]::Move("$pidf.tmp", $pidf, $true)
    $psi = [System.Diagnostics.ProcessStartInfo]::new()
    if ($cmd -like '*.ps1') { $psi.FileName = $self.Path; foreach ($x in '-NoProfile', '-NonInteractive', '-File', $cmd) { $psi.ArgumentList.Add($x) } }
    else { $psi.FileName = $cmd }
    foreach ($x in $rest) { $psi.ArgumentList.Add([string]$x) }
    $psi.WorkingDirectory = $dir; $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true; $psi.RedirectStandardError = $true; $psi.RedirectStandardInput = $true
    $fs = [System.IO.FileStream]::new($log, 'Append', 'Write', ([System.IO.FileShare]::ReadWrite -bor [System.IO.FileShare]::Delete))
    $w = [System.IO.StreamWriter]::new($fs, [System.Text.UTF8Encoding]::new($false)); $w.AutoFlush = $true
    try { $p = [System.Diagnostics.Process]::Start($psi) }
    catch { $w.WriteLine("detach: could not start ${cmd}: $($_.Exception.Message)"); $w.Dispose(); exit 127 }
    $p.StandardInput.Close()
    $oT = $p.StandardOutput.ReadLineAsync(); $eT = $p.StandardError.ReadLineAsync(); $oDone = $false; $eDone = $false
    while (-not ($oDone -and $eDone)) {
        $pending = @(); if (-not $oDone) { $pending += $oT }; if (-not $eDone) { $pending += $eT }
        [void][System.Threading.Tasks.Task]::WaitAny([System.Threading.Tasks.Task[]]$pending)
        if (-not $oDone -and $oT.IsCompleted) { if ($null -eq $oT.Result) { $oDone = $true } else { $w.WriteLine($oT.Result); $oT = $p.StandardOutput.ReadLineAsync() } }
        if (-not $eDone -and $eT.IsCompleted) { if ($null -eq $eT.Result) { $eDone = $true } else { $w.WriteLine($eT.Result); $eT = $p.StandardError.ReadLineAsync() } }
    }
    $p.WaitForExit()
    $w.Dispose()
    exit $p.ExitCode
}

if ($a.Count -lt 2) { [Console]::Error.WriteLine('usage: loopster/detach.ps1 <name> <command> [args...]'); exit 64 }
$name = [string]$a[0]
$log = [System.IO.Path]::Combine($loopDir, "$name.log"); $pidf = [System.IO.Path]::Combine($loopDir, "$name.pid")
Remove-Item -LiteralPath $pidf -Force -ErrorAction SilentlyContinue
[System.IO.File]::WriteAllBytes($log, [byte[]]@())
$env:LOOPSTER_DIR = $loopDir
. ([System.IO.Path]::Combine($loopDir, 'lib.ps1'))
$here = (Get-Location).ProviderPath
$script:REPO_ROOT = $here   # Start-Detached runs the wrapper in the current directory
$pw = (Get-Process -Id $PID).Path
$wrapArgs = @('-NoProfile', '-NonInteractive', '-File', [System.IO.Path]::Combine($loopDir, 'detach.ps1'), '--run', $name, $here) + @($a | Select-Object -Skip 1 | ForEach-Object { [string]$_ })
if (-not (Start-Detached $pw $wrapArgs $log)) { [Console]::Error.WriteLine("detach: $name did not start (see $log)"); exit 1 }
for ($i = 0; $i -lt 150; $i++) {   # pwsh needs a moment to start
    if ([System.IO.File]::Exists($pidf) -and (Get-Item -LiteralPath $pidf).Length -gt 0) { break }
    Start-Sleep -Milliseconds 100
}
if (-not ([System.IO.File]::Exists($pidf) -and (Get-Item -LiteralPath $pidf).Length -gt 0)) { [Console]::Error.WriteLine("detach: $name did not start (see $log)"); exit 1 }
"started $name (pid $(@(([System.IO.File]::ReadAllText($pidf)).Trim() -split '\s+')[0])); log $log"
