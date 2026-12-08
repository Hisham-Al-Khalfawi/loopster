<#
Remove Loopster from THIS machine (PowerShell 7: Windows, also Linux/macOS; bash: uninstall.sh).

  pwsh -NoProfile -File uninstall.ps1          list what goes, ask, then remove it
  pwsh -NoProfile -File uninstall.ps1 -Yes     remove without asking (also the kit's CLAUDE.md backups and config.env)

Removes: <claude home>\loopster\ (kit, its old-path link, web dashboard, config.env), <claude home>\skills\loopster-program\,
skills\loopster-status\ and the old-name redirect skills, and the block between <!-- loopster:begin --> and <!-- loopster:end --> in <claude home>\CLAUDE.md
(everything else in that file is kept; the file is removed only when setup created it and nothing else is left).
<claude home> = $env:CLAUDE_CONFIG_DIR or %USERPROFILE%\.claude.
Keeps: every project's loopster\ folder (its runner, tasks, progress and scheduled task keep working on their own copy).
Asks separately before removing config.env (your settings) and the CLAUDE.md.bak-loopster-* backups (and those of older kits).
#>
param([Alias('y')][switch]$Yes, [Alias('h')][switch]$Help)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

if ($Help) { Get-Content -LiteralPath $PSCommandPath -TotalCount 13 | Select-Object -Skip 1; exit 0 }

$userHome = if ($IsWindows -and $env:USERPROFILE) { $env:USERPROFILE } else { $HOME }
$CLAUDE_HOME = if ($env:CLAUDE_CONFIG_DIR) { $env:CLAUDE_CONFIG_DIR } else { Join-Path $userHome '.claude' }
$KIT = if ($env:LOOPSTER_HOME) { $env:LOOPSTER_HOME } else { Join-Path $CLAUDE_HOME 'loopster' }
$OldKit = Join-Path $CLAUDE_HOME 'loop-kit'  # names: old (a link to the kit home until 5.0, or a kit setup has not moved yet)
$oldItem = Get-Item -LiteralPath $OldKit -Force -ErrorAction SilentlyContinue
if (-not (Test-Path -LiteralPath $KIT) -and $oldItem -and -not $oldItem.LinkType) { $KIT = $OldKit }
$MD = Join-Path $CLAUDE_HOME 'CLAUDE.md'
$SKILLS_DIR = Join-Path $CLAUDE_HOME 'skills'
$HEADER = '# Standing instructions (all projects on this machine)'
$BEGIN = '<!-- loopster:begin -->'; $END = '<!-- loopster:end -->'
$OLD_BEGIN = '<!-- loop-kit:begin -->'; $OLD_END = '<!-- loop-kit:end -->'  # names: old (a 4.x block)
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
foreach ($s in 'loopster-program', 'loopster-status', 'loop-program', 'loop-status') {  # names: old (redirect skills until 5.0)
    $p = Join-Path $SKILLS_DIR $s
    if (Test-Path -LiteralPath $p) { $skills += $p; $items += "skill: $p" }
}
$mdText = if (Test-Path -LiteralPath $MD) { [System.IO.File]::ReadAllText($MD) -replace "`r`n", "`n" } else { '' }
$hasBlock = (@($mdText -split "`n") -ccontains $BEGIN) -or (@($mdText -split "`n") -ccontains $OLD_BEGIN)
if ($hasBlock) { $items += "CLAUDE.md block: $MD (loopster:begin ... loopster:end)" }
$backups = @()
if (Test-Path -LiteralPath $CLAUDE_HOME) {
    $backups = @(Get-ChildItem -LiteralPath $CLAUDE_HOME -File -Filter 'CLAUDE.md.bak-loop*-*' | ForEach-Object FullName)  # names: old
}

if (-not $items.Count -and -not $backups.Count) { "Loopster: nothing installed under $CLAUDE_HOME"; exit 0 }
if (-not $Yes -and [Console]::IsInputRedirected) {
    [Console]::Error.WriteLine('uninstall needs a confirmation: run it in a terminal, or with -Yes'); exit 64
}

if ($items.Count) {
    'This removes:'; $items | ForEach-Object { "  $_" }
    "It keeps every project's loopster folder."
    $webState = Join-Path (Join-Path $KIT 'web') 'state'
    if ((Test-Path -LiteralPath (Join-Path $webState 'loopster-web.pid')) -or (Test-Path -LiteralPath (Join-Path $webState 'loop-web.pid'))) {  # names: old (a 4.8 server)
        [Console]::Error.WriteLine("note: a 'loopster web' server may be running from the kit; stop it first (loopster web stop)")
    }
    if (-not (Confirm-Step 'Remove Loopster?')) { 'nothing removed'; exit 1 }
    $cfg = Join-Path $KIT 'config.env'
    $keepCfg = (Test-Path -LiteralPath $cfg) -and -not (Confirm-Step "Also remove your machine settings ${cfg}?")

    # the loopster command that setup put on PATH (LOOP_BIN_DIR; before 4.9 the Windows folder was ...\loop-kit\bin):  # names: old
    # only files that point into the kit
    $binDirs = @($(if ($env:LOOPSTER_BIN_DIR) { $env:LOOPSTER_BIN_DIR } else { $env:LOOP_BIN_DIR }))  # names: old (until 5.0)
    if (-not $binDirs[0] -and (Test-Path -LiteralPath $cfg)) {
        $m = @(Get-Content -LiteralPath $cfg | Where-Object { $_ -cmatch '^LOOP(STER)?_BIN_DIR=' }) | Select-Object -Last 1
        if ($m) { $binDirs = @(($m -replace '^LOOP(STER)?_BIN_DIR=', '').Trim('"', "'")) }
    }
    if (-not $binDirs[0]) {
        $binDirs = if ($IsWindows) {
            @((Join-Path $env:LOCALAPPDATA 'Programs\loopster\bin'), (Join-Path $env:LOCALAPPDATA 'Programs\loop-kit\bin'))  # names: old
        } else { @(Join-Path $HOME '.local/bin') }
    }
    foreach ($binDir in $binDirs) {
        foreach ($n in 'loopster', 'loopster.ps1', 'loopster.cmd', 'loop-kit', 'loop-kit.ps1', 'loop-kit.cmd') {  # names: old
            $f = Join-Path $binDir $n
            $it = Get-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue
            if (-not $it) { continue }
            $text = if ($it.LinkType) { "$($it.Target)" } else { Get-Content -LiteralPath $f -Raw }
            if ($text.Contains($KIT) -or $text.Contains($OldKit)) { Remove-Item -LiteralPath $f -Force; "removed $f" }
        }
        if ($IsWindows -and (Test-Path -LiteralPath $binDir) -and -not @(Get-ChildItem -LiteralPath $binDir -Force).Count) {
            Remove-Item -LiteralPath $binDir -Force
            $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
            [Environment]::SetEnvironmentVariable('Path', ((@("$userPath" -split ';') | Where-Object { $_ -and $_ -ne $binDir }) -join ';'), 'User')
        }
    }
    if ($oldItem -and $oldItem.LinkType) { $oldItem.Delete(); "removed the link $OldKit" }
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
            if ($l -ceq $BEGIN -or $l -ceq $OLD_BEGIN) { $skip = $true; continue }
            if ($l -ceq $END -or $l -ceq $OLD_END) { $skip = $false; continue }
            if (-not $skip) { $keep.Add($l) }
        }
        while ($keep.Count -and $keep[$keep.Count - 1] -match '^[ \t\r]*$') { $keep.RemoveAt($keep.Count - 1) }
        if (-not $keep.Count -or ($keep.Count -eq 1 -and $keep[0] -ceq $HEADER)) {
            Remove-Item -LiteralPath $MD -Force; "removed $MD (it held only the Loopster block)"
        } else {
            [System.IO.File]::WriteAllText($MD, (($keep -join "`n") + "`n"), $utf8)
            "removed the Loopster block from $MD (the rest is kept)"
        }
    }
}

if ($backups.Count) {
    if (Confirm-Step "Remove $($backups.Count) CLAUDE.md backup(s) the kit wrote ($MD.bak-loopster-*)?") {
        $backups | ForEach-Object { Remove-Item -LiteralPath $_ -Force }; "removed $($backups.Count) CLAUDE.md backup(s)"
    }
}
'Loopster removed. Each project''s Loopster stays in its repository''s loopster folder: stop a runner with loopster\start.ps1 -Stop ' +
    'and remove its scheduled task with loopster\autostart.ps1 disable before deleting that folder.'
