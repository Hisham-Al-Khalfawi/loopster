# names: old-file — twin of kit/engine/aliases.py; drop at 5.0. Dot-sourced by PowerShell code that cannot import
# Python; kit/web/tests/test_aliases.py checks that these tables match the Python ones.
$LoopsterAliasCommands = [ordered]@{ 'loop-kit' = 'loopster'; 'loop-kit.ps1' = 'loopster.ps1'; 'loop-kit.cmd' = 'loopster.cmd' }
$LoopsterAliasPaths = [ordered]@{ 'loop-kit' = 'loopster' }
# settings: the rule LOOP_<NAME> -> LOOPSTER_<NAME>; this table lists its exceptions (RENAME.md 4)
$LoopsterAliasSettings = [ordered]@{ 'LOOP_KIT_HOME' = 'LOOPSTER_HOME' }
$LoopsterAliasMarkers = [ordered]@{ 'LOOP_ENV_FAULT' = 'LOOPSTER_ENV_FAULT'; 'LOOP_STUCK' = 'LOOPSTER_STUCK'; 'LOOP_BLOCKED' = 'LOOPSTER_BLOCKED' }

# Get-LoopsterSettingNew <old>: the new name of an old LOOP_* setting or environment variable; $null when none.
function Get-LoopsterSettingNew {
    param([string]$Old)
    if ($LoopsterAliasSettings.Contains($Old)) { return $LoopsterAliasSettings[$Old] }
    if ($Old -cmatch '^LOOP_(.+)$') { return "LOOPSTER_$($Matches[1])" }
    return $null
}

# Get-LoopsterSettingOld <new>: the old name of a LOOPSTER_* name; $null when none.
function Get-LoopsterSettingOld {
    param([string]$New)
    foreach ($k in $LoopsterAliasSettings.Keys) { if ($LoopsterAliasSettings[$k] -ceq $New) { return $k } }
    if ($New -cmatch '^LOOPSTER_(.+)$') { return "LOOP_$($Matches[1])" }
    return $null
}

# Invoke-LoopsterEnvCompat [-Log <file>] [-PythonOf <scriptblock>]: every old LOOP_* process environment variable
# whose new LOOPSTER_* name is not set is copied to the new name (new wins; the old one is then ignored without a
# notice). One notice per old name and day (engine/aliases.py run by the Python argv that -PythonOf returns, called
# only when an old name was found), on stderr or appended to -Log.
function Invoke-LoopsterEnvCompat {
    param([string]$Log = '', [scriptblock]$PythonOf = $null)
    $pairs = @()
    foreach ($k in @([Environment]::GetEnvironmentVariables().Keys | Sort-Object)) {
        $new = Get-LoopsterSettingNew ([string]$k)
        if (-not $new -or $null -ne [Environment]::GetEnvironmentVariable($new)) { continue }
        [Environment]::SetEnvironmentVariable($new, [Environment]::GetEnvironmentVariable([string]$k))
        $pairs += @([string]$k, $new)
    }
    if (-not $pairs.Count -or -not $PythonOf) { return }
    $Python = @(& $PythonOf)
    $py = [System.IO.Path]::Combine($PSScriptRoot, 'engine', 'aliases.py')   # installed: loopster/engine/aliases.py
    if (-not [System.IO.File]::Exists($py)) { $py = [System.IO.Path]::Combine($PSScriptRoot, '..', 'engine', 'aliases.py') }
    if (-not $Python.Count -or -not [System.IO.File]::Exists($py)) { return }
    $exe = $Python[0]; $pre = @($Python | Select-Object -Skip 1)
    try {
        $text = & $exe @pre -B $py notice @pairs 2>&1 | Out-String
        if ($text.Trim()) {
            if ($Log) { [System.IO.File]::AppendAllText($Log, $text) } else { [Console]::Error.Write($text) }
        }
    } catch { }
}

# Get-LoopsterOldEnv <ordered map>: the same NAME=value pairs under the old names (until 5.0 the runner gives
# workers and hooks every LOOPSTER_* variable under its old name too).
function Get-LoopsterOldEnv {
    param($Map)
    $out = [ordered]@{}
    foreach ($k in @($Map.Keys)) { $o = Get-LoopsterSettingOld ([string]$k); if ($o) { $out[$o] = $Map[$k] } }
    return $out
}
