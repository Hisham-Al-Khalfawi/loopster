# Loopster command for PowerShell 7 (kit 4.0: the `demo` subcommand; 4.1 adds doctor, init, new, templates and
# the rest of FEATURES § 8.1). Installed by setup into <kit home>\bin\; works from the source tree (kit\bin\) too.
#
#   loop-kit.ps1 demo [--port 8799] [--interval 5] [--out DIR]   try the dashboards without Claude: builds the
#                                                               fictional demo platforms, runs a stand-in runner
#                                                               and opens `loop web --read-only` (Ctrl+C ends it)
#   loop-kit.ps1 demo build [--out DIR] [--state mid] [--now T]  only build the demo platforms
#   loop-kit.ps1 version
$ErrorActionPreference = 'Stop'
$kit = Split-Path -Parent $PSScriptRoot

function Get-DemoPython {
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
    throw 'loop-kit: Python 3 not found (install it, or set LOOP_PYTHON)'
}

$sub = if ($args.Count -gt 0) { [string]$args[0] } else { '' }
$rest = if ($args.Count -gt 1) { @($args[1..($args.Count - 1)]) } else { @() }
switch ($sub) {
    'demo' {
        $py = Get-DemoPython
        $exe = $py[0]; $pre = @($py | Select-Object -Skip 1)
        $demo = Join-Path (Join-Path $kit 'demo') 'make_demo.py'
        if ($rest.Count -gt 0 -and $rest[0] -ceq 'build') {
            & $exe @pre -B $demo build @($rest | Select-Object -Skip 1)
        } else {
            & $exe @pre -B $demo serve @rest
        }
        exit $LASTEXITCODE
    }
    { $_ -in 'version', '--version' } {
        $v = Join-Path $kit 'VERSION'
        if (-not (Test-Path -LiteralPath $v)) { $v = Join-Path (Split-Path -Parent $kit) 'VERSION' }
        $ver = if (Test-Path -LiteralPath $v) { (Get-Content -LiteralPath $v -Raw).Trim() } else { 'unknown' }
        Write-Output "Loopster $ver (Hisham Al-Khalfawi)"
        exit 0
    }
    { $_ -in '', '-h', '--help', 'help' } {
        Get-Content -LiteralPath $PSCommandPath -TotalCount 7 | Select-Object -Skip 1 | ForEach-Object { $_ -replace '^# ?', '' }
        exit 0
    }
    default {
        [Console]::Error.WriteLine("loop-kit: unknown subcommand '$sub' (this version has: demo, version; see loop-kit.ps1 --help)")
        exit 2
    }
}
