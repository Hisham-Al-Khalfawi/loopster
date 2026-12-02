#Requires -Version 7.2
# Test runner for kit/win (WINDOWS.md 6.1). ASCII only. No Pester.
#   pwsh -NoProfile -File kit/win/tests/run.ps1 [-Filter <substring>] [-Only <file>[,<file>...]] [-Jobs N|auto]
#                                               [-Changed [-Range <git range>]] [-Timings] [-List]
# 1. Parses every .ps1 under kit/win (syntax check; a parse error is a failure).
# 2. Dot-sources every kit/win/tests/test_*.ps1; each calls Test-Case.
# Prints "tests: <passed> passed, <failed> failed"; exit code = failures.
#   -Only     run only the tests of these files (names as -List prints them: test_<name>.ps1 without both ends)
#   -Jobs     run the tests in N processes at once (default 1; auto = the CPU count, at most 4). Every process
#             loads every test file (helpers are shared between files) and takes the next test nobody has taken.
#   -Changed  only the files the changed paths touch, from kit/selftest.map (4th column); -Range <git range>
#             instead of the uncommitted changes. A path the map does not know runs every file.
#   -Timings  print the seconds each test took, slowest first.
param([string]$Filter = '', [string[]]$Only = @(), [string]$Jobs = '1', [switch]$Changed, [string]$Range = '',
    [switch]$Timings, [switch]$List, [string]$Worker = '')
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 3.0
$script:TestFilter = $Filter
. (Join-Path $PSScriptRoot 'assert.ps1')
$script:WinDir = Split-Path -Parent $PSScriptRoot
$script:StubClaude = Join-Path $PSScriptRoot 'stub_claude.py'

$testFiles = @(Get-ChildItem -Path $PSScriptRoot -Filter 'test_*.ps1' -File | Sort-Object Name)
$names = @($testFiles | ForEach-Object { $_.BaseName -replace '^test_', '' })
function Stop-Usage { param([string]$M) Write-Host "run.ps1: $M"; exit 64 }
if ($List) { $names | ForEach-Object { Write-Host $_ }; exit 0 }
$Only = @($Only | ForEach-Object { $_ -split ',' } | Where-Object { $_ })
foreach ($o in $Only) { if ($names -notcontains $o) { Stop-Usage "unknown test file '$o' (see -List)" } }

if (-not $Worker) {
    $n = 1
    if ($Jobs -eq 'auto') { $n = [Math]::Max(1, [Math]::Min(4, [Environment]::ProcessorCount)) }
    elseif ($Jobs -match '^[1-9][0-9]*$') { $n = [int]$Jobs }
    else { Stop-Usage '-Jobs needs a positive number or auto' }
    if ($Changed) {
        . (Join-Path $script:WinDir 'selftest_map.ps1')
        $sel = @(Get-ChangedSections -Column 3 -All $names -Range $Range -Label 'run.ps1')
        Write-Host "run.ps1: -Changed selects: $(if ($sel.Count) { $sel -join ' ' } else { 'no test file' })"
        $Only = @(if ($Only.Count) { $Only | Where-Object { $sel -contains $_ } } else { $sel })
        if (-not $Only.Count) { Write-Host 'tests: 0 passed, 0 failed'; Write-Host 'tests: ALL PASS'; exit 0 }
    }
}
$script:TestOnly = $Only

$syntaxBad = 0
if (-not $Worker) {
    $files = @(Get-ChildItem -Path $script:WinDir -Recurse -Filter '*.ps1' -File)
    foreach ($f in $files) {
        $tokens = $null; $errs = $null
        [void][System.Management.Automation.Language.Parser]::ParseFile($f.FullName, [ref]$tokens, [ref]$errs)
        if ($errs -and $errs.Count -gt 0) {
            $syntaxBad++
            foreach ($e in $errs) { Write-Host "SYNTAX $($f.FullName):$($e.Extent.StartLineNumber): $($e.Message)" }
        }
    }
    Write-Host "syntax: $($files.Count - $syntaxBad) of $($files.Count) files OK"
}

if (-not $Worker -and $n -gt 1) {
    # N worker processes share a claim directory: each walks every test in order and runs those it claims first.
    $claims = New-TestDir
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $procs = @()
    foreach ($k in 1..$n) {
        $psi = [System.Diagnostics.ProcessStartInfo]::new((Get-Process -Id $PID).Path)
        foreach ($x in @('-NoProfile', '-NonInteractive', '-File', $PSCommandPath, '-Worker', $claims)) { $psi.ArgumentList.Add($x) }
        if ($Filter) { $psi.ArgumentList.Add('-Filter'); $psi.ArgumentList.Add($Filter) }
        if ($Only.Count) { $psi.ArgumentList.Add('-Only'); $psi.ArgumentList.Add(($Only -join ',')) }
        $psi.UseShellExecute = $false; $psi.RedirectStandardOutput = $true; $psi.RedirectStandardInput = $true
        $p = [System.Diagnostics.Process]::Start($psi); $p.StandardInput.Close()
        $procs += [pscustomobject]@{ P = $p; Out = $p.StandardOutput.ReadToEndAsync(); K = $k }
    }
    $passed = 0; $bad = 0; $times = @()
    foreach ($w in $procs) {
        $w.P.WaitForExit()
        $lines = @($w.Out.Result -split "`r?`n")
        Write-Host "== worker $($w.K) of $n"
        foreach ($l in $lines) {
            if ($l -like '#time *') { $times += $l; continue }
            if ($l -eq '#worker-end' -or $l -eq '') { continue }
            Write-Host $l
        }
        $passed += @($lines -like 'ok   *').Count; $bad += @($lines -like 'FAIL *').Count
        if ($lines -notcontains '#worker-end') { Write-Host "FAIL worker $($w.K) ended early (exit code $($w.P.ExitCode))"; $bad++ }
    }
    Remove-Item -LiteralPath $claims -Recurse -Force -ErrorAction SilentlyContinue
    if ($Timings) {
        $times | ForEach-Object { $x = $_ -split ' ', 3; [pscustomobject]@{ Ms = [int]$x[1]; Name = $x[2] } } | Sort-Object Ms -Descending |
            ForEach-Object { Write-Host ('time {0,6:N1}s  {1}' -f ($_.Ms / 1000), $_.Name) }
    }
    Write-Host "tests: $passed passed, $bad failed ($([int]$sw.Elapsed.TotalSeconds)s with $n at a time)"
    $failed = $bad + $syntaxBad
    if ($failed -eq 0) { Write-Host 'tests: ALL PASS' }
    exit $failed
}

$script:TestClaimDir = $Worker
foreach ($t in $testFiles) {
    if (-not $Worker) { Write-Host "== $($t.Name)" }
    $script:TestFile = $t.BaseName -replace '^test_', ''
    $script:TestGroup = ''
    . $t.FullName
}

if ($Worker) {
    foreach ($x in $script:TestTimes) { Write-Host "#time $($x.Ms) $($x.Name)" }
    Write-Host '#worker-end'
    exit $script:TestFailed
}
if ($Timings) { $script:TestTimes | Sort-Object Ms -Descending | ForEach-Object { Write-Host ('time {0,6:N1}s  {1}' -f ($_.Ms / 1000), $_.Name) } }
$failed = $script:TestFailed + $syntaxBad
Write-Host "tests: $($script:TestPassed) passed, $($script:TestFailed) failed"
if ($failed -eq 0) { Write-Host 'tests: ALL PASS' }
exit $failed
