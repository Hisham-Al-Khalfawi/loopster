<#
Install or update Loopster (the autonomous loop kit for Claude Code) on THIS machine (PowerShell 7: Windows, also Linux/macOS),
from this repository or an unpacked bundle. Linux/macOS users normally run setup.sh; both install the same files.

  pwsh -NoProfile -File setup.ps1               install/update %USERPROFILE%\.claude (or $env:CLAUDE_CONFIG_DIR), then run the self-test
  pwsh -NoProfile -File setup.ps1 -NoTest       skip the self-test
  pwsh -NoProfile -File setup.ps1 -Repo DIR     also install/upgrade the kit in a project repository (repeatable: -Repo A,B)
  pwsh -NoProfile -File setup.ps1 -DryRun       write nothing: print the config.env it would write and the CLAUDE.md block diff
  pwsh -NoProfile -File setup.ps1 -FromPlugin   everything except the skills, which the Claude Code plugin provides (/loopster:setup)

Writes: <claude home>\loop-kit\ (the bash/Python kit, the .ps1 set flat beside it, uninstall.sh/.ps1, web\ dashboard,
VERSION), <claude home>\skills\loop-program\ and skills\loop-status\, and the block between <!-- loop-kit:begin --> and
<!-- loop-kit:end --> in <claude home>\CLAUDE.md (everything else in that file is kept; a backup is written first).
Idempotent. Remove it all with uninstall.ps1. Nothing here is specific to one machine, user or project.
Machine config: <claude home>\loop-kit\config.env is never overwritten. When it is missing, setup writes one with the
3.x defaults that 4.0 changes (upgrade from 3.x only) and, on Windows, LOOP_PYTHON = the Python it resolved.
#>
param(
    [switch]$NoTest,
    [switch]$DryRun,
    [switch]$FromPlugin,
    [string[]]$Repo = @(),
    [Alias('h')][switch]$Help
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

if ($Help) { Get-Content -LiteralPath $PSCommandPath -TotalCount 18 | Select-Object -Skip 1; exit 0 }

$SRC = $PSScriptRoot
$userHome = if ($IsWindows -and $env:USERPROFILE) { $env:USERPROFILE } else { $HOME }
$CLAUDE_HOME = if ($env:CLAUDE_CONFIG_DIR) { $env:CLAUDE_CONFIG_DIR } else { Join-Path $userHome '.claude' }
$KIT = Join-Path $CLAUDE_HOME 'loop-kit'
$utf8 = [System.Text.UTF8Encoding]::new($false)

function Read-Text([string]$Path) { return ([System.IO.File]::ReadAllText($Path) -replace "`r`n", "`n") }
function Write-Text([string]$Path, [string]$Text) { [System.IO.File]::WriteAllText($Path, $Text, $utf8) }
function Find-App([string]$Name) {
    foreach ($c in @(Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue)) {
        if ($c.Source -notmatch '[\\/]WindowsApps[\\/]') { return $c.Source }
    }
    return $null
}

if (-not (Find-App 'git')) { [Console]::Error.WriteLine('required tool missing: git (Windows: Git for Windows)'); exit 1 }
if (-not (Get-Command claude -ErrorAction SilentlyContinue)) { [Console]::Error.WriteLine('warning: the claude CLI is not on PATH; the loop needs it to run workers') }

# Python, in the WINDOWS.md order: LOOP_PYTHON -> py -3 -> python -> python3 (Store alias stubs skipped), 3.9 or later.
function Resolve-Python {
    $cands = @()
    if ($env:LOOP_PYTHON) { $cands += , @($env:LOOP_PYTHON) }
    $py = Find-App 'py'; if ($py) { $cands += , @($py, '-3') }
    foreach ($n in 'python', 'python3') { $p = Find-App $n; if ($p) { $cands += , @($p) } }
    foreach ($c in $cands) {
        $a = @($c | Select-Object -Skip 1) + @('-c', 'import sys; print(sys.executable if sys.version_info >= (3, 9) else "")')
        try { $out = & $c[0] @a 2>$null } catch { continue }
        if ($LASTEXITCODE -eq 0 -and $out -and "$out".Trim()) { return "$out".Trim() }
    }
    return $null
}
$python = Resolve-Python
if (-not $python) { [Console]::Error.WriteLine('warning: Python 3.9+ not found - loops run, but without metrics or the status table (Windows: winget install Python.Python.3.12)') }

$version = (Read-Text (Join-Path $SRC 'VERSION')).Trim()
$verFile = Join-Path $KIT 'VERSION'
$old = if (Test-Path -LiteralPath $verFile) { (Read-Text $verFile).Trim() } else { 'none' }
$blockPath = Join-Path (Join-Path $SRC 'claude-md') 'loop-kit-block.md'
$block = Read-Text $blockPath
if (-not $block.EndsWith("`n")) { $block += "`n" }
$md = Join-Path $CLAUDE_HOME 'CLAUDE.md'
$BEGIN = '<!-- loop-kit:begin -->'; $END = '<!-- loop-kit:end -->'

# config.env (GENERALIZE 3.1): only when missing. 3.x upgrade keeps GMT+3; Windows records the resolved Python.
$cfg = Join-Path $KIT 'config.env'
$cfgLines = @()
if (-not (Test-Path -LiteralPath $cfg)) {
    if ($old -match '^[0-3](\.|$)') {
        $cfgLines += "# written by setup $version`: keeps the 3.x behaviour; edit or delete freely"
        $cfgLines += '# 3.x showed every time in GMT+3; 4.0 shows the system zone unless LOOP_TZ is set.'
        $cfgLines += 'LOOP_TZ=+3'
    }
    if ($IsWindows -and $python -and -not $env:LOOP_PYTHON) {
        $cfgLines += "# written by setup $version`: the Python the loop scripts run (WINDOWS.md 1)"
        $cfgLines += "LOOP_PYTHON=$python"
    }
}
$cfgText = if ($cfgLines.Count) { ($cfgLines -join "`n") + "`n" } else { '' }

function Get-InstalledBlock {
    if (-not (Test-Path -LiteralPath $md)) { return '' }
    $sb = [System.Text.StringBuilder]::new(); $on = $false
    foreach ($l in ((Read-Text $md) -split "`n")) {
        if ($l -ceq $BEGIN) { $on = $true }
        if ($on) { [void]$sb.Append("$l`n") }
        if ($l -ceq $END) { $on = $false }
    }
    return $sb.ToString()
}

if ($DryRun) {
    "setup -DryRun: Loopster $version over $old in $KIT; nothing is written."
    if ($cfgText) { "config.env: would write $cfg`:"; $cfgText.TrimEnd("`n") }
    elseif (Test-Path -LiteralPath $cfg) { "config.env: kept: $cfg" }
    else { "config.env: none written (fresh install or kit 4.0 or later; see $KIT\config.env.example)" }
    $cur = Get-InstalledBlock
    if ($cur -ceq $block) { "CLAUDE.md block: unchanged ($md)" }
    else {
        "CLAUDE.md block differs ($md):"
        $a = @($cur -split "`n"); $b = @($block -split "`n")
        foreach ($d in @(Compare-Object $a $b -SyncWindow 1000 -CaseSensitive)) {
            $sign = if ($d.SideIndicator -eq '<=') { '-' } else { '+' }
            "$sign$($d.InputObject)"
        }
    }
    exit 0
}

foreach ($d in @($KIT, (Join-Path $KIT 'web'), (Join-Path $CLAUDE_HOME 'skills'))) { [void][System.IO.Directory]::CreateDirectory($d) }
# files only: kit/web/tests, kit/win/tests and __pycache__ stay out; an existing web/state/ (pid, log) is kept
Get-ChildItem -LiteralPath (Join-Path $SRC 'kit') -File | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $KIT -Force }
[void][System.IO.Directory]::CreateDirectory((Join-Path $KIT 'engine'))
Get-ChildItem -LiteralPath (Join-Path (Join-Path $SRC 'kit') 'engine') -File -Filter '*.py' | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $KIT 'engine') -Force }
# agent adapters (kit 4.1, FEATURES § 6.2)
[void][System.IO.Directory]::CreateDirectory((Join-Path (Join-Path $KIT 'engine') 'agents'))
Get-ChildItem -LiteralPath (Join-Path (Join-Path (Join-Path $SRC 'kit') 'engine') 'agents') -File -Filter '*.py' | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination (Join-Path (Join-Path $KIT 'engine') 'agents') -Force }
# the preview channel server (kit 4.1, FEATURES § 12.9; off until the policy key `channel` is on)
[void][System.IO.Directory]::CreateDirectory((Join-Path (Join-Path $KIT 'engine') 'channel'))
Get-ChildItem -LiteralPath (Join-Path (Join-Path (Join-Path $SRC 'kit') 'engine') 'channel') -File -Filter '*.py' | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination (Join-Path (Join-Path $KIT 'engine') 'channel') -Force }
# the demo generator, the loop-kit command (kit 4.0: `loop-kit demo`) and the templates library (kit 4.1)
foreach ($sub in 'demo', 'bin', 'templates') {
    $from = Join-Path (Join-Path $SRC 'kit') $sub
    if (Test-Path -LiteralPath $from) {
        [void][System.IO.Directory]::CreateDirectory((Join-Path $KIT $sub))
        Get-ChildItem -LiteralPath $from -File | Where-Object { $_.Extension -ne '.pyc' } | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $KIT $sub) -Force }
    }
}
Get-ChildItem -LiteralPath (Join-Path (Join-Path $SRC 'kit') 'web') -File | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $KIT 'web') -Force }
# brand images (logo layers, favicon; OWNER-UX § 6c), served from web\brand\
$brandDir = Join-Path (Join-Path (Join-Path $SRC 'kit') 'web') 'brand'
if (Test-Path -LiteralPath $brandDir) {
    [void][System.IO.Directory]::CreateDirectory((Join-Path (Join-Path $KIT 'web') 'brand'))
    Get-ChildItem -LiteralPath $brandDir -File | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination (Join-Path (Join-Path $KIT 'web') 'brand') -Force }
}
$winDir = Join-Path (Join-Path $SRC 'kit') 'win'
if (Test-Path -LiteralPath $winDir) {
    Get-ChildItem -LiteralPath $winDir -File -Filter '*.ps1' | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $KIT -Force }
}
foreach ($f in 'uninstall.sh', 'uninstall.ps1') {
    $p = Join-Path $SRC $f; if (Test-Path -LiteralPath $p) { Copy-Item -LiteralPath $p -Destination (Join-Path $KIT $f) -Force }
}
Copy-Item -LiteralPath (Join-Path $SRC 'VERSION') -Destination $verFile -Force
# the docs for the web dashboard's Docs viewer (OWNER-UX § 6g): the public pages (the export allowlist's
# `+ docs/<page>.md` lines when this is the source tree; every docs\*.md in a public tree) and docs\images\, never
# docs\release, docs\web or docs\reviews; installed fresh so a page removed upstream goes too
$docsSrc = Join-Path $SRC 'docs'
if (Test-Path -LiteralPath $docsSrc -PathType Container) {
    $docsDst = Join-Path $KIT 'docs'
    if (Test-Path -LiteralPath $docsDst) { Remove-Item -LiteralPath $docsDst -Recurse -Force }
    [void][System.IO.Directory]::CreateDirectory((Join-Path $docsDst 'images'))
    $manifest = Join-Path (Join-Path $SRC 'tools') 'export_manifest.txt'
    if (Test-Path -LiteralPath $manifest) {
        $docPages = @(Get-Content -LiteralPath $manifest | ForEach-Object { if ($_ -match '^\+ docs/([A-Za-z0-9_-]+)\.md$') { $Matches[1] } })
    } else {
        $docPages = @(Get-ChildItem -LiteralPath $docsSrc -File -Filter '*.md' | ForEach-Object { $_.BaseName })
    }
    foreach ($p in $docPages) {
        $f = Join-Path $docsSrc "$p.md"
        if (Test-Path -LiteralPath $f -PathType Leaf) { Copy-Item -LiteralPath $f -Destination (Join-Path $docsDst "$p.md") -Force }
    }
    $imgSrc = Join-Path $docsSrc 'images'
    if (Test-Path -LiteralPath $imgSrc) {
        Get-ChildItem -LiteralPath $imgSrc -File -Recurse -Depth 1 | Where-Object { $_.Extension -match '^\.(png|jpe?g|gif|webp)$' } | ForEach-Object {
            $rel = [System.IO.Path]::GetRelativePath($imgSrc, $_.FullName)
            $to = Join-Path (Join-Path $docsDst 'images') $rel
            [void][System.IO.Directory]::CreateDirectory((Split-Path -Parent $to))
            Copy-Item -LiteralPath $_.FullName -Destination $to -Force
        }
    }
}
if (-not $IsWindows) {
    $x = @(Get-ChildItem -LiteralPath $KIT -File | Where-Object { $_.Extension -in '.sh', '.py' } | ForEach-Object FullName)
    if ($x.Count) { & chmod +x @x }
}
# the loop-kit command (FEATURES § 8.1): <kit home>\SOURCE for `loop-kit update`, and the command on PATH from
# LOOP_BIN_DIR (environment, then config.env; Windows default %LOCALAPPDATA%\Programs\loop-kit\bin, else ~/.local/bin)
Write-Text (Join-Path $KIT 'SOURCE') "$SRC`n"
$binDir = $env:LOOP_BIN_DIR
$cfgPath = Join-Path $KIT 'config.env'
if (-not $binDir -and (Test-Path -LiteralPath $cfgPath)) {
    $m = @(Get-Content -LiteralPath $cfgPath | Where-Object { $_ -cmatch '^LOOP_BIN_DIR=' }) | Select-Object -Last 1
    if ($m) { $binDir = ($m -replace '^LOOP_BIN_DIR=', '').Trim('"', "'") }
}
if (-not $binDir) {
    $binDir = if ($IsWindows) { Join-Path $env:LOCALAPPDATA 'Programs\loop-kit\bin' } else { Join-Path $HOME '.local/bin' }
}
if ($binDir.StartsWith('~')) { $binDir = Join-Path $HOME $binDir.Substring(1).TrimStart('/', '\') }
$pathNote = ''
$kitPs1 = Join-Path (Join-Path $KIT 'bin') 'loop-kit.ps1'
try {
    [void][System.IO.Directory]::CreateDirectory($binDir)
    if ($IsWindows) {
        $q = [System.Management.Automation.Language.CodeGeneration]::EscapeSingleQuotedStringContent($kitPs1)
        Write-Text (Join-Path $binDir 'loop-kit.ps1') "& '$q' @args`r`nexit `$LASTEXITCODE`r`n"
        Write-Text (Join-Path $binDir 'loop-kit.cmd') "@pwsh -NoProfile -ExecutionPolicy Bypass -File `"$kitPs1`" %*`r`n"
        $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
        if (-not (@("$userPath" -split ';') -contains $binDir)) {
            [Environment]::SetEnvironmentVariable('Path', ((@("$userPath" -split ';' | Where-Object { $_ }) + $binDir) -join ';'), 'User')
            $pathNote = "added $binDir to your user PATH: new terminals find loop-kit (this one does not)"
        }
    } else {
        $link = Join-Path $binDir 'loop-kit'
        $item = Get-Item -LiteralPath $link -Force -ErrorAction SilentlyContinue
        if ($item -and -not $item.LinkType) {
            [Console]::Error.WriteLine("note: $link exists and is not a link: left alone; run the command as $(Join-Path (Join-Path $KIT 'bin') 'loop-kit')")
        } else {
            if ($item) { Remove-Item -LiteralPath $link -Force }
            [void](New-Item -ItemType SymbolicLink -Path $link -Target (Join-Path (Join-Path $KIT 'bin') 'loop-kit'))
            if (-not (@("$env:PATH" -split ':') -contains $binDir)) {
                $pathNote = "loop-kit is in $binDir, which is not on your PATH. Add it to your shell profile, then open a new terminal:`n  export PATH=`"$binDir`:`$PATH`""
            }
        }
    }
} catch {
    [Console]::Error.WriteLine("note: could not put loop-kit into $binDir ($($_.Exception.Message)); run it as $kitPs1")
}
$skillNames = @()
foreach ($d in @(Get-ChildItem -LiteralPath (Join-Path $SRC 'skills') -Directory)) {
    $dst = Join-Path (Join-Path $CLAUDE_HOME 'skills') $d.Name
    if ($FromPlugin) {
        # the plugin provides the skills (loopster:<name>); a copy left by an earlier script install would trigger twice
        $old_skill = Join-Path $dst 'SKILL.md'
        if (Test-Path -LiteralPath $old_skill) {
            Remove-Item -LiteralPath $old_skill -Force
            if (-not @(Get-ChildItem -LiteralPath $dst -Force).Count) { Remove-Item -LiteralPath $dst -Force }
            "removed the script-installed skill $dst (the plugin provides loopster:$($d.Name))"
        }
        continue
    }
    [void][System.IO.Directory]::CreateDirectory($dst)
    Copy-Item -LiteralPath (Join-Path $d.FullName 'SKILL.md') -Destination (Join-Path $dst 'SKILL.md') -Force
    $skillNames += $d.Name
}

if ($cfgText) {
    Write-Text $cfg $cfgText
    if (-not $IsWindows) { & chmod 600 $cfg }
    "wrote $cfg`: " + ((@($cfgLines | Where-Object { -not $_.StartsWith('#') })) -join ' ')
}

if (Test-Path -LiteralPath $md) {
    Copy-Item -LiteralPath $md -Destination "$md.bak-loopkit-$([DateTime]::UtcNow.ToString('yyyyMMddHHmmss'))" -Force
    $text = Read-Text $md
    $lines = @($text -split "`n"); if ($text.EndsWith("`n")) { $lines = @($lines | Select-Object -SkipLast 1) }
    if ($lines -ccontains $BEGIN) {
        $sb = [System.Text.StringBuilder]::new(); $skip = $false
        foreach ($l in $lines) {
            if ($l -ceq $BEGIN) { [void]$sb.Append($block); $skip = $true; continue }
            if ($l -ceq $END) { $skip = $false; continue }
            if (-not $skip) { [void]$sb.Append("$l`n") }
        }
        Write-Text $md $sb.ToString()
    } else {
        Write-Text $md ($text + "`n" + $block)   # as setup.sh: one newline, then the block
    }
} else {
    Write-Text $md ("# Standing instructions (all projects on this machine)`n`n" + $block)
}
# keep at most 3 backups (names sort by their UTC time stamp)
Get-ChildItem -LiteralPath $CLAUDE_HOME -File -Filter 'CLAUDE.md.bak-loopkit-*' | Sort-Object Name -Descending |
    Select-Object -Skip 3 | ForEach-Object { Remove-Item -LiteralPath $_.FullName -Force }

# bootstrap.sh / LOOP_SETUP_PROMPT.md are Linux/macOS installers (make_bootstrap.sh is not ported, WINDOWS.md 2.1)
if (-not $IsWindows -and -not $FromPlugin -and (Find-App 'bash')) {
    & bash (Join-Path $KIT 'make_bootstrap.sh') *> $null
}
@'
   /===\     _    ___   ___  ___  ___ _____ ___ ___
  / (o) \   | |  / _ \ / _ \| _ \/ __|_   _| __| _ \
 |   |   |  | |_| (_) | (_) |  _/\__ \ | | | _||   /
  \  v  /   |____\___/ \___/|_|  |___/ |_| |___|_|_\
   \===/
'@
"Loopster $version installed in $KIT (was: $old); $(if ($FromPlugin) { 'skills: from the plugin' } else { "skills: $($skillNames -join ' ')" }); CLAUDE.md block updated."
if ($pathNote) { $pathNote }

if (-not $NoTest) {
    $st = Join-Path $KIT 'selftest.ps1'
    if (Test-Path -LiteralPath $st) {
        $pwsh = (Get-Process -Id $PID).Path
        $out = @(& $pwsh -NoProfile -NonInteractive -File $st 2>$null)
        if ($out.Count) { $out[-1] }
    } else { 'note: this kit has no selftest.ps1 yet; self-test skipped' }
}

foreach ($r in $Repo) { & (Join-Path $KIT 'install.ps1') $r }
if (-not $Repo.Count) { "Upgrade a project's loop (while its runner is idle): pwsh -NoProfile -File `"$(Join-Path $KIT 'install.ps1')`" <repo>" }
