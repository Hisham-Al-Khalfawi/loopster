#Requires -Version 7.2
# Loopster kit file: heavy   (install keeps a project's own heavy.ps1, which lacks this line, as heavy.project.ps1)
# Run a big job (tests, a build) when this computer has room for it, so big jobs do not push each other out of memory:
# the counterpart of loopster/heavy.sh (kit 4.13).
#
#   loopster/heavy.ps1 [-w <seconds>] [--name <kind>] [--mem <size>] shared|solo <command> [args...]
#
# shared   tests, type checks, docs and security checks: as many at once as fit, at low processor priority
# solo     image builds, browser tests, anything that uses one shared thing: one at a time per project
# -w       give up after this many seconds (exit 75, nothing was started); without it: wait as long as it takes
# --name   what Loopster remembers the job's memory under; without it: made from the command
# --mem    the most memory the job needs, such as 3G or 800M; without it: learned from earlier runs
#
# Same output and exit code as the command. Works from a worktree too. A call inside a heavy job runs at once.
# A <command> ending in .ps1 runs with pwsh -File. At a PowerShell prompt, put quotes around a lone '--'.
# engine/capacity.py does the work (CAPACITY.md 5); without Python one heavy job runs at a time.
# A worker's processes end with it: start a job that may outlive it with detach.ps1 <name> loopster/heavy.ps1 ...
# ASCII only.
# From a PowerShell prompt `-a:b` comes as `-a:` and `b`: put it together again. Plain strings from here on.
$words = @(); $open = $false
foreach ($x in $args) {
    if ($open) { $words[-1] += "$x" } else { $words += @($x | ForEach-Object { "$_" }) }
    $open = -not $open -and $x -is [string] -and $x -clike '-*:' -and $x.PSObject.Properties['<CommandParameterName>']
}
if (-not $MyInvocation.Line) {
    # Started with pwsh -File: PowerShell cuts `-a:b` in two in $args, so take the words of the command line itself.
    $raw = [Environment]::GetCommandLineArgs()
    for ($i = 1; $i -lt $raw.Count; $i++) {
        if ([System.IO.Path]::GetFileName($raw[$i]) -eq [System.IO.Path]::GetFileName($PSCommandPath)) { $words = @($raw | Select-Object -Skip ($i + 1)); break }
    }
}
Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$loopDir = $PSScriptRoot
function Say { param([string]$Text) [Console]::Error.WriteLine("heavy: $Text") }
function Stop-Usage { [Console]::Error.WriteLine('usage: loopster/heavy.ps1 [-w <seconds>] [--name <kind>] [--mem <size>] shared|solo <command> [args...]'); exit 64 }

# Where the command starts: after the options (each has a value) and the word shared or solo.
$at = 0; $named = $false
while ($at -lt $words.Count -and $words[$at] -cin '-w', '--name', '--mem') { if ($words[$at] -ceq '--name') { $named = $true }; $at += 2 }
$cmdAt = $at + 1
if ($cmdAt -lt $words.Count -and $words[$cmdAt] -like '*.ps1' -and (Test-Path -LiteralPath $words[$cmdAt] -PathType Leaf)) {
    $script = $words[$cmdAt]
    $words = @(if ($at) { $words[0..($at - 1)] }) + @(if (-not $named) { '--name', [System.IO.Path]::GetFileName($script) }) + @($words[$at]) +
        @((Get-Process -Id $PID).Path, '-NoProfile', '-NonInteractive', '-File') + @($words | Select-Object -Skip $cmdAt)
}

. ([System.IO.Path]::Combine($loopDir, 'lib.ps1'))
$py = @(Get-LoopPython)
$gate = [System.IO.Path]::Combine($loopDir, 'engine', 'capacity.py')
if ($py.Count -and [System.IO.File]::Exists($gate) -and (Get-Command $py[0] -CommandType Application -ErrorAction SilentlyContinue)) {
    $pyArgs = @($py | Select-Object -Skip 1) + @('-B', $gate, 'run', '--loop-dir', $loopDir)
    & $py[0] @pyArgs @words   # `&`: input, output and folder stay the caller's
    exit $LASTEXITCODE
}

# ---- without Python: one heavy job at a time per project ----
$max = $null; $at = 0
while ($at -lt $words.Count -and $words[$at] -cin '-w', '--name', '--mem') {
    if ($at + 1 -ge $words.Count) { Stop-Usage }
    if ($words[$at] -ceq '-w') { if ($words[$at + 1] -cnotmatch '^[0-9]+$') { Stop-Usage }; $max = [Math]::Min([double]$words[$at + 1], 1e9) }
    $at += 2
}
if ($at + 1 -ge $words.Count -or $words[$at] -cnotin 'shared', 'solo') { Stop-Usage }
$kind = $words[$at]; $cmd = $words[$at + 1]; $rest = @($words | Select-Object -Skip ($at + 2))
if (-not (Get-Command $cmd -CommandType Application -ErrorAction SilentlyContinue)) {
    if ($cmd -match '[\\/]' -and (Test-Path -LiteralPath $cmd)) { Say "${cmd}: cannot be run"; exit 126 }
    Say "${cmd}: command not found"; exit 127
}

# Inside a heavy job that still runs (its id holds the process number of its gate): waiting would never end.
$nested = "$env:LOOPSTER_HEAVY_JOB" -cmatch '^[^-]*-([0-9]{1,9})(-|$)' -and (Get-Process -Id ([int]$Matches[1]) -ErrorAction SilentlyContinue)
$lock = $null; $turn = ''; $outer = $env:LOOPSTER_HEAVY_JOB; $me = Get-Process -Id $PID; $priority = $null; $code = 70
try {
    if (-not $nested) {
        # The lock lives in the main checkout, so its worktrees share it.
        $root = Split-Path -Parent $loopDir
        $g = Invoke-Native 'git' @('-C', $loopDir, 'rev-parse', '--show-toplevel', '--git-common-dir')
        $l = @($g.Out -split '\r?\n')
        if ($g.Code -eq 0 -and $l.Count -ge 2) {
            $common = [System.IO.Path]::GetFullPath($l[1], $loopDir)
            $root = if ((Split-Path -Leaf $common) -eq '.git') { Split-Path -Parent $common } else { $l[0] }
        }
        $state = [System.IO.Path]::Combine($root, 'loopster', '.state')
        $file = [System.IO.Path]::Combine($state, 'heavy.lock')
        $lock = Lock-LoopFile $file 0
        if ($null -eq $lock) {
            Say 'Python is missing, so heavy jobs run one at a time'
            do { $lock = Lock-LoopFile $file $(if ($null -eq $max) { 3600 } else { $max }) } while ($null -eq $lock -and $null -eq $max)
        }
        if ($null -eq $lock) { Say "no room after $max s: another heavy job of this project is running. Nothing was started."; $code = 75 }
    }
    if ($lock) {
        $turn = [System.IO.Path]::Combine($state, 'heavy.turn')   # a solo call inside this job that does find Python reads it
        [System.IO.File]::WriteAllText($turn, "$PID`n")
        $env:LOOPSTER_HEAVY_JOB = "$kind-$PID-$([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds())"
    }
    if ($lock -or $nested) {
        if ($kind -ceq 'shared') {
            # Windows: a process started by a below-normal one is below normal too. Elsewhere: nice, as heavy.sh does.
            if ($IsWindows) { $priority = $me.PriorityClass; $me.PriorityClass = 'BelowNormal' }
            else { $rest = @('-n', '10', $cmd) + $rest; $cmd = 'nice' }
        }
        & $cmd @rest
        $code = $LASTEXITCODE
    }
}
catch { Say "$($_.Exception.Message)" }
finally {
    # Put this process back as it was: the caller may be a PowerShell session that goes on.
    if ($null -ne $priority) { $me.PriorityClass = $priority }
    $env:LOOPSTER_HEAVY_JOB = $outer
    if ($turn) { Remove-Item -LiteralPath $turn -Force -ErrorAction SilentlyContinue }
    if ($lock) { $lock.Dispose() }
}
exit $code
