#Requires -Version 7.2
# Reads kit/selftest.map for selftest.ps1 -Changed and tests/run.ps1 -Changed. ASCII only. Dot-sourced.
# A map line: <path pattern> <selftest.sh sections> [<selftest.ps1 sections> [<run.ps1 test files>]], each list
# comma separated, or `all`, or `-` (none). A missing column takes the 2nd one when that is `all` or `-`, else `all`.
# The first matching line wins; `*` also matches `/`. A changed path that no line matches selects everything.

function Get-ChangedSections {
    # Returns the names (in the order of -All) the changed files select. -Column: 2 = selftest.ps1, 3 = run.ps1.
    param([int]$Column, [string[]]$All, [string]$Range = '', [string]$Label = 'selftest', [string]$KitDir = '')
    if (-not $KitDir) { $KitDir = if ([System.IO.File]::Exists((Join-Path $PSScriptRoot 'selftest.map'))) { $PSScriptRoot } else { Split-Path -Parent $PSScriptRoot } }
    $map = Join-Path $KitDir 'selftest.map'
    $root = (& git -C $KitDir rev-parse --show-toplevel 2>$null | Out-String).Trim()
    if (-not $root -or $LASTEXITCODE -ne 0 -or -not [System.IO.File]::Exists($map)) {
        [Console]::Error.WriteLine("${Label}: -Changed needs the kit source in a git work tree and selftest.map; running everything")
        return @($All)
    }
    if ($Range) {
        $files = @(& git -C $root diff --name-only $Range -- 2>$null)
        if ($LASTEXITCODE -ne 0) { [Console]::Out.WriteLine("${Label}: -Changed: bad git range '$Range'"); exit 64 }
    } else {
        $files = @(& git -C $root diff --name-only HEAD -- 2>$null) + @(& git -C $root ls-files --others --exclude-standard 2>$null)
    }
    $rules = @(Get-Content -LiteralPath $map | ForEach-Object { $_.Trim() } | Where-Object { $_ -and -not $_.StartsWith('#') } | ForEach-Object { , @($_ -split '\s+') })
    $sel = [System.Collections.Generic.HashSet[string]]::new()
    foreach ($f in $files) {
        if (-not $f) { continue }
        $hit = $null
        foreach ($r in $rules) {
            if ($f -clike $r[0]) {
                $second = if ($r.Count -gt 1) { $r[1] } else { 'all' }
                $hit = if ($r.Count -gt $Column) { $r[$Column] } elseif ($second -in 'all', '-') { $second } else { 'all' }
                break
            }
        }
        if ($null -eq $hit) { [Console]::Error.WriteLine("${Label}: -Changed: $f is not in selftest.map; running everything"); $hit = 'all' }
        if ($hit -eq 'all') { return @($All) }
        if ($hit -eq '-') { continue }
        foreach ($s in ($hit -split ',')) {
            if ($All -notcontains $s) { [Console]::Out.WriteLine("selftest.map: unknown name '$s' for $Label ($($r[0]))"); exit 64 }
            [void]$sel.Add($s)
        }
    }
    return @($All | Where-Object { $sel.Contains($_) })
}
