# Loopster command for PowerShell 7 (Windows, also Linux and macOS). Installed by setup into <kit home>\bin\
# (Windows: the folder %LOCALAPPDATA%\Programs\loop-kit\bin on the user PATH holds a forwarder); works from the
# source tree (kit\bin\) too. Every subcommand is a thin wrapper over an existing kit script; the table is in
# engine\loopkit.py. `loop-kit.ps1 --help` lists them.
$ErrorActionPreference = 'Stop'
$kit = Split-Path -Parent $PSScriptRoot

function Get-KitPython {
    # LOOP_PYTHON, then (Windows) py -3, python, python3; the Microsoft Store alias stub is skipped (WINDOWS.md 1)
    if ($env:LOOP_PYTHON) { return , @($env:LOOP_PYTHON) }
    $order = if ($IsWindows) { 'py', 'python', 'python3' } else { 'python3', 'python', 'py' }
    foreach ($n in $order) {
        foreach ($c in @(Get-Command $n -CommandType Application -ErrorAction SilentlyContinue)) {
            if ($c.Source -match '[\\/]WindowsApps[\\/]') { continue }
            if ($n -ceq 'py') { return , @($c.Source, '-3') }
            return , @($c.Source)
        }
    }
    [Console]::Error.WriteLine('loop-kit: Python 3 not found (install it, or set LOOP_PYTHON)')
    exit 1
}

$py = Get-KitPython
$exe = $py[0]; $pre = @($py | Select-Object -Skip 1)
$cli = Join-Path (Join-Path $kit 'engine') 'loopkit.py'
& $exe @pre -B $cli --kit $kit --shell pwsh @args
exit $LASTEXITCODE
