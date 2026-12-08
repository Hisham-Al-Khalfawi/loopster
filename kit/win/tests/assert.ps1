# Plain assertions for the PowerShell tests (no Pester dependency). ASCII only.
# Dot-sourced by run.ps1; test files call Test-Case with a script block.
$script:TestPassed = 0
$script:TestFailed = 0
$script:TestFailures = [System.Collections.Generic.List[string]]::new()
$script:TestTimes = [System.Collections.Generic.List[object]]::new()
$script:TestOwned = [System.Collections.Generic.HashSet[string]]::new()
$script:TestIndex = 0
if (-not (Test-Path variable:script:TestOnly)) { $script:TestOnly = @() }
if (-not (Test-Path variable:script:TestClaimDir)) { $script:TestClaimDir = '' }
if (-not (Test-Path variable:script:TestFile)) { $script:TestFile = '' }
if (-not (Test-Path variable:script:TestGroup)) { $script:TestGroup = '' }

function Assert-True {
    param([Parameter(Mandatory)][AllowNull()]$Condition, [string]$Message = 'expected true')
    if (-not $Condition) { throw "Assert-True failed: $Message" }
}

function Assert-Equal {
    param([AllowNull()]$Expected, [AllowNull()]$Actual, [string]$Message = '')
    $e = if ($null -eq $Expected) { '<null>' } else { [string]$Expected }
    $a = if ($null -eq $Actual) { '<null>' } else { [string]$Actual }
    if ($e -cne $a) { throw "Assert-Equal failed: $Message`n  expected: [$e]`n  actual:   [$a]" }
}

function Assert-Match {
    param([string]$Pattern, [AllowNull()][string]$Actual, [string]$Message = '')
    # CRLF -> LF first: Windows programs (python print to a file, native tools) end lines with CRLF, and .NET's
    # (?m)$ does not match before a CR. Byte-exact LF checks use Assert-Equal on the file text instead.
    if ($null -ne $Actual) { $Actual = $Actual -replace "`r`n", "`n" }
    if ($null -eq $Actual -or $Actual -cnotmatch $Pattern) { throw "Assert-Match failed: $Message`n  pattern: $Pattern`n  actual:  [$Actual]" }
}

function Test-Claim {
    # Parallel run (run.ps1 -Jobs): true when this process is the first to take the test (or its file's group).
    param([string]$Key)
    if ($script:TestOwned.Contains($Key)) { return $true }
    try { [System.IO.File]::Open((Join-Path $script:TestClaimDir $Key), [System.IO.FileMode]::CreateNew).Dispose() } catch { return $false }
    [void]$script:TestOwned.Add($Key)
    return $true
}

function Test-Case {
    param([Parameter(Mandatory)][string]$Name, [Parameter(Mandatory)][scriptblock]$Body)
    if ($script:TestFilter -and $Name -notlike "*$($script:TestFilter)*") { return }
    if ($script:TestOnly.Count -and $script:TestOnly -notcontains $script:TestFile) { return }
    $script:TestIndex++
    # A test file whose tests share state in the process sets $script:TestGroup: its tests stay together.
    if ($script:TestClaimDir -and -not (Test-Claim $(if ($script:TestGroup) { "g-$($script:TestGroup)" } else { "t-$($script:TestIndex)" }))) { return }
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    try {
        & $Body
        $script:TestPassed++
        Write-Host "ok   $Name"
    } catch {
        $script:TestFailed++
        $script:TestFailures.Add("$Name`n    $($_.Exception.Message)")
        Write-Host "FAIL $Name"
        Write-Host "    $($_.Exception.Message)"
    }
    $script:TestTimes.Add([pscustomobject]@{ Name = $Name; Ms = [int]$sw.ElapsedMilliseconds })
}

function Get-TestPython {
    # Python for the stub: LOOPSTER_PYTHON, then python3, then python (Store stub skipped).
    if ($env:LOOPSTER_PYTHON) { return $env:LOOPSTER_PYTHON }
    foreach ($n in 'python3', 'python') {
        foreach ($c in @(Get-Command $n -CommandType Application -ErrorAction SilentlyContinue)) {
            if ($c.Source -notmatch '\\WindowsApps\\') { return $c.Source }
        }
    }
    throw 'python not found'
}

function New-TestDir {
    $d = Join-Path ([System.IO.Path]::GetTempPath()) ("loopkit-win-" + [guid]::NewGuid().ToString('N').Substring(0, 12))
    New-Item -ItemType Directory -Path $d | Out-Null
    return $d
}

function Invoke-WithStdin {
    # Runs a native program with exact stdin bytes (a PowerShell pipe adds a newline).
    # Returns @{ Code; Out; Err }. Arguments go through ArgumentList, one per element.
    param([Parameter(Mandatory)][string]$File, [string[]]$Arguments = @(), [byte[]]$Stdin = @())
    $psi = [System.Diagnostics.ProcessStartInfo]::new($File)
    foreach ($x in $Arguments) { $psi.ArgumentList.Add($x) }
    $psi.UseShellExecute = $false
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.WorkingDirectory = (Get-Location).ProviderPath
    $p = [System.Diagnostics.Process]::Start($psi)
    $errTask = $p.StandardError.ReadToEndAsync()
    $outTask = $p.StandardOutput.ReadToEndAsync()
    $p.StandardInput.BaseStream.Write($Stdin, 0, $Stdin.Length)
    $p.StandardInput.Close()
    $p.WaitForExit()
    return @{ Code = $p.ExitCode; Out = $outTask.Result; Err = $errTask.Result }
}
