<#
Remove Loopster (the autonomous loop kit) from THIS machine (PowerShell 7: Windows, also Linux/macOS; bash: uninstall.sh).

  pwsh -NoProfile -File uninstall.ps1          list what goes, ask, then remove it
  pwsh -NoProfile -File uninstall.ps1 -Yes     remove without asking (also the kit's CLAUDE.md backups and config.env)

Removes: <claude home>\loop-kit\ (kit, web dashboard, config.env), <claude home>\skills\loop-program\ and
skills\loop-status\, and the block between <!-- loop-kit:begin --> and <!-- loop-kit:end --> in <claude home>\CLAUDE.md
(everything else in that file is kept; the file is removed only when setup created it and nothing else is left).
<claude home> = $env:CLAUDE_CONFIG_DIR or %USERPROFILE%\.claude.
Keeps: every project's loop\ folder (its runner, tasks, progress and scheduled task keep working on their own copy).
Asks separately before removing config.env (your settings) and the CLAUDE.md.bak-loopkit-* backups.
#>
param([Alias('y')][switch]$Yes, [Alias('h')][switch]$Help)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

if ($Help) { Get-Content -LiteralPath $PSCommandPath -TotalCount 13 | Select-Object -Skip 1; exit 0 }

$userHome = if ($IsWindows -and $env:USERPROFILE) { $env:USERPROFILE } else { $HOME }
$CLAUDE_HOME = if ($env:CLAUDE_CONFIG_DIR) { $env:CLAUDE_CONFIG_DIR } else { Join-Path $userHome '.claude' }
$KIT = Join-Path $CLAUDE_HOME 'loop-kit'
$MD = Join-Path $CLAUDE_HOME 'CLAUDE.md'
$SKILLS_DIR = Join-Path $CLAUDE_HOME 'skills'
$HEADER = '# Standing instructions (all projects on this machine)'
$BEGIN = '<!-- loop-kit:begin -->'; $END = '<!-- loop-kit:end -->'
$utf8 = [System.Text.UTF8Encoding]::new($false)

function Confirm-Step([string]$Question) {
    if ($Yes) { return $true }
    $a = Read-Host "$Question [y/N]"
    return ($a -match '^(y|yes)$')
}

$items = @()
if (Test-Path -LiteralPath $KIT) {
    $vf = Join-Path $KIT 'VERSION'
    $v = if (Test-Path -LiteralPath $vf) { ([System.IO.File]::ReadAllText($vf)).Trim() } else { 'unknown version' }
    $items += "kit: $KIT ($v)"
}
$skills = @()
foreach ($s in 'loop-program', 'loop-status') {
    $p = Join-Path $SKILLS_DIR $s
    if (Test-Path -LiteralPath $p) { $skills += $p; $items += "skill: $p" }
}
$mdText = if (Test-Path -LiteralPath $MD) { [System.IO.File]::ReadAllText($MD) -replace "`r`n", "`n" } else { '' }
$hasBlock = @($mdText -split "`n") -ccontains $BEGIN
if ($hasBlock) { $items += "CLAUDE.md block: $MD (loop-kit:begin ... loop-kit:end)" }
$backups = @()
if (Test-Path -LiteralPath $CLAUDE_HOME) {
    $backups = @(Get-ChildItem -LiteralPath $CLAUDE_HOME -File -Filter 'CLAUDE.md.bak-loopkit-*' | ForEach-Object FullName)
}

if (-not $items.Count -and -not $backups.Count) { "Loopster: nothing installed under $CLAUDE_HOME"; exit 0 }
if (-not $Yes -and [Console]::IsInputRedirected) {
    [Console]::Error.WriteLine('uninstall needs a confirmation: run it in a terminal, or with -Yes'); exit 64
}

if ($items.Count) {
    'This removes:'; $items | ForEach-Object { "  $_" }
    "It keeps every project's loop folder."
    if (Test-Path -LiteralPath (Join-Path (Join-Path (Join-Path $KIT 'web') 'state') 'loop-web.pid')) {
        [Console]::Error.WriteLine("note: a 'loop web' server may be running from the kit; stop it first (loop_web.py stop)")
    }
    if (-not (Confirm-Step 'Remove Loopster?')) { 'nothing removed'; exit 1 }
    $cfg = Join-Path $KIT 'config.env'
    $keepCfg = (Test-Path -LiteralPath $cfg) -and -not (Confirm-Step "Also remove your machine settings ${cfg}?")

    # the loop-kit command that setup put on PATH (LOOP_BIN_DIR): only files that point into the kit
    $binDir = $env:LOOP_BIN_DIR
    if (-not $binDir -and (Test-Path -LiteralPath $cfg)) {
        $m = @(Get-Content -LiteralPath $cfg | Where-Object { $_ -cmatch '^LOOP_BIN_DIR=' }) | Select-Object -Last 1
        if ($m) { $binDir = ($m -replace '^LOOP_BIN_DIR=', '').Trim('"', "'") }
    }
    if (-not $binDir) {
        $binDir = if ($IsWindows) { Join-Path $env:LOCALAPPDATA 'Programs\loop-kit\bin' } else { Join-Path $HOME '.local/bin' }
    }
    foreach ($n in 'loop-kit', 'loop-kit.ps1', 'loop-kit.cmd') {
        $f = Join-Path $binDir $n
        $it = Get-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue
        if (-not $it) { continue }
        $points = if ($it.LinkType) { "$($it.Target)".StartsWith($KIT) } else { (Get-Content -LiteralPath $f -Raw) -like "*$KIT*" }
        if ($points) { Remove-Item -LiteralPath $f -Force; "removed $f" }
    }
    if ($IsWindows -and (Test-Path -LiteralPath $binDir) -and -not @(Get-ChildItem -LiteralPath $binDir -Force).Count) {
        Remove-Item -LiteralPath $binDir -Force
        $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
        [Environment]::SetEnvironmentVariable('Path', ((@("$userPath" -split ';') | Where-Object { $_ -and $_ -ne $binDir }) -join ';'), 'User')
    }
    if (Test-Path -LiteralPath $KIT) {
        if ($keepCfg) {
            Get-ChildItem -LiteralPath $KIT -Force | Where-Object Name -ne 'config.env' |
                ForEach-Object { Remove-Item -LiteralPath $_.FullName -Recurse -Force }
            "removed $KIT (kept config.env)"
        } else {
            Remove-Item -LiteralPath $KIT -Recurse -Force; "removed $KIT"
        }
    }
    foreach ($p in $skills) { Remove-Item -LiteralPath $p -Recurse -Force; "removed skill $(Split-Path -Leaf $p)" }
    if ((Test-Path -LiteralPath $SKILLS_DIR) -and -not @(Get-ChildItem -LiteralPath $SKILLS_DIR -Force).Count) {
        Remove-Item -LiteralPath $SKILLS_DIR -Force
    }
    if ($hasBlock) {
        # drop the block, then the blank lines it leaves at the end of the file
        $keep = [System.Collections.Generic.List[string]]::new(); $skip = $false
        $lines = @($mdText -split "`n"); if ($mdText.EndsWith("`n")) { $lines = @($lines | Select-Object -SkipLast 1) }
        foreach ($l in $lines) {
            if ($l -ceq $BEGIN) { $skip = $true; continue }
            if ($l -ceq $END) { $skip = $false; continue }
            if (-not $skip) { $keep.Add($l) }
        }
        while ($keep.Count -and $keep[$keep.Count - 1] -match '^[ \t\r]*$') { $keep.RemoveAt($keep.Count - 1) }
        if (-not $keep.Count -or ($keep.Count -eq 1 -and $keep[0] -ceq $HEADER)) {
            Remove-Item -LiteralPath $MD -Force; "removed $MD (it held only the loop kit block)"
        } else {
            [System.IO.File]::WriteAllText($MD, (($keep -join "`n") + "`n"), $utf8)
            "removed the loop kit block from $MD (the rest is kept)"
        }
    }
}

if ($backups.Count) {
    if (Confirm-Step "Remove $($backups.Count) CLAUDE.md backup(s) the kit wrote ($MD.bak-loopkit-*)?") {
        $backups | ForEach-Object { Remove-Item -LiteralPath $_ -Force }; "removed $($backups.Count) CLAUDE.md backup(s)"
    }
}
'Loopster removed. Project loops stay in each repository''s loop folder: stop a runner with loop\start.ps1 -Stop ' +
    'and remove its scheduled task with loop\autostart.ps1 disable before deleting that folder.'
