<#
Install or update Loopster for Claude Code on THIS machine (PowerShell 7: Windows, also Linux/macOS),
from this repository or an unpacked bundle. Linux/macOS users normally run setup.sh; both install the same files.

  pwsh -NoProfile -File setup.ps1               install/update %USERPROFILE%\.claude (or $env:CLAUDE_CONFIG_DIR), then run the self-test
  pwsh -NoProfile -File setup.ps1 -NoTest       skip the self-test
  pwsh -NoProfile -File setup.ps1 -Repo DIR     also install/upgrade the kit in a project repository (repeatable: -Repo A,B)
  pwsh -NoProfile -File setup.ps1 -DryRun       write nothing: print the config.env it would write and the CLAUDE.md block diff
  pwsh -NoProfile -File setup.ps1 -FromPlugin   everything except the skills, which the Claude Code plugin provides (/loopster:setup)

Writes: <claude home>\loopster\ (the bash/Python kit, the .ps1 set flat beside it, uninstall.sh/.ps1, web\ dashboard,
VERSION), <claude home>\skills\loopster-program\ and skills\loopster-status\ (and the old-name redirect skills until 5.0), and the block between
<!-- loopster:begin --> and <!-- loopster:end --> (an older Loopster block is replaced) in <claude home>\CLAUDE.md (everything else in that file is kept; a backup is written first).
Idempotent. Remove it all with uninstall.ps1. Nothing here is specific to one machine, user or project.
Machine config: <claude home>\loopster\config.env is never overwritten. When it is missing, setup writes one with the
3.x defaults that 4.0 changes (upgrade from 3.x only) and, on Windows, LOOPSTER_PYTHON = the Python it resolved.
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
# Kit home (4.9): LOOPSTER_HOME (or its old name), else <claude home>\loopster. An old
# <claude home>\loop-kit folder is moved there once and left as a link (junction on Windows) until Loopster 5.0.  # names: old
$KIT = if ($env:LOOPSTER_HOME) { $env:LOOPSTER_HOME } elseif ($env:LOOP_KIT_HOME) { $env:LOOP_KIT_HOME } else { Join-Path $CLAUDE_HOME 'loopster' }  # names: old
$OldKit = Join-Path $CLAUDE_HOME 'loop-kit'  # names: old
$oldItem = Get-Item -LiteralPath $OldKit -Force -ErrorAction SilentlyContinue
$moveOld = $false
if ($KIT -eq (Join-Path $CLAUDE_HOME 'loopster') -and $oldItem -and $oldItem.PSIsContainer -and -not $oldItem.LinkType) {
    if (Test-Path -LiteralPath $KIT) {
        [Console]::Error.WriteLine("note: $OldKit and $KIT both exist: $OldKit is left alone (copy what you need from it, then delete it)")
    } else { $moveOld = $true }
}
if ($moveOld -and -not $DryRun) {
    Move-Item -LiteralPath $OldKit -Destination $KIT
    if ($IsWindows) { [void](New-Item -ItemType Junction -Path $OldKit -Target $KIT) }
    else { [void](New-Item -ItemType SymbolicLink -Path $OldKit -Target 'loopster') }
    "moved $OldKit to $KIT (the old path is a link to it until Loopster 5.0)"
}
$curKit = if ($moveOld -and $DryRun) { $OldKit } else { $KIT }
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
if (-not (Get-Command claude -ErrorAction SilentlyContinue)) { [Console]::Error.WriteLine('warning: the claude CLI is not on PATH; Loopster needs it to run workers') }

# Python, in the WINDOWS.md order: LOOPSTER_PYTHON -> py -3 -> python -> python3 (Store alias stubs skipped), 3.9 or later.
function Resolve-Python {
    $cands = @()
    if ($env:LOOPSTER_PYTHON) { $cands += , @($env:LOOPSTER_PYTHON) }
    elseif ($env:LOOP_PYTHON) { $cands += , @($env:LOOP_PYTHON) }  # names: old (until 5.0)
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
if (-not $python) { [Console]::Error.WriteLine('warning: Python 3.9+ not found - Loopster runs, but without metrics or the status table (Windows: winget install Python.Python.3.12)') }

$version = (Read-Text (Join-Path $SRC 'VERSION')).Trim()
$verFile = Join-Path $curKit 'VERSION'
$old = if (Test-Path -LiteralPath $verFile) { (Read-Text $verFile).Trim() } else { 'none' }
$blockPath = Join-Path (Join-Path $SRC 'claude-md') 'loopster-block.md'
$block = Read-Text $blockPath
if (-not $block.EndsWith("`n")) { $block += "`n" }
$md = Join-Path $CLAUDE_HOME 'CLAUDE.md'
$BEGIN = '<!-- loopster:begin -->'; $END = '<!-- loopster:end -->'
$OLD_BEGIN = '<!-- loop-kit:begin -->'; $OLD_END = '<!-- loop-kit:end -->'  # names: old (a 4.x block is replaced)

# config.env (GENERALIZE 3.1): only when missing. 3.x upgrade keeps GMT+3; Windows records the resolved Python.
$cfg = Join-Path $curKit 'config.env'
$cfgLines = @()
if (-not (Test-Path -LiteralPath $cfg)) {
    if ($old -match '^[0-3](\.|$)') {
        $cfgLines += "# written by setup $version`: keeps the 3.x behaviour; edit or delete freely"
        $cfgLines += '# 3.x showed every time in GMT+3; 4.0 shows the system zone unless LOOPSTER_TZ is set.'
        $cfgLines += 'LOOPSTER_TZ=+3'
    }
    if ($IsWindows -and $python -and -not $env:LOOPSTER_PYTHON -and -not $env:LOOP_PYTHON) {  # names: old
        $cfgLines += "# written by setup $version`: the Python the Loopster scripts run (WINDOWS.md 1)"
        $cfgLines += "LOOPSTER_PYTHON=$python"
    }
}
$cfgText = if ($cfgLines.Count) { ($cfgLines -join "`n") + "`n" } else { '' }

function Get-InstalledBlock {
    if (-not (Test-Path -LiteralPath $md)) { return '' }
    $sb = [System.Text.StringBuilder]::new(); $on = $false
    foreach ($l in ((Read-Text $md) -split "`n")) {
        if ($l -ceq $BEGIN -or $l -ceq $OLD_BEGIN) { $on = $true }
        if ($on) { [void]$sb.Append("$l`n") }
        if ($l -ceq $END -or $l -ceq $OLD_END) { $on = $false }
    }
    return $sb.ToString()
}

if ($DryRun) {
    "setup -DryRun: Loopster $version over $old in $KIT; nothing is written."
    if ($moveOld) { "kit home: would move $OldKit to $KIT and leave a link at the old path" }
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
# the demo generator, the loopster command (kit 4.0: `loopster demo`) and the templates library (kit 4.1)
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
# A web server started before 4.9 (web\state\loop-web.pid) runs again as `loopster-web`, with the same port and  # names: old
# read-only choice and a new token (RENAME.md 6.2 item 7); nothing runs: nothing happens.
$webState = if ($env:LOOPSTER_WEB_STATE) { $env:LOOPSTER_WEB_STATE } else { Join-Path (Join-Path $KIT 'web') 'state' }
if ($python -and (Test-Path -LiteralPath (Join-Path $webState 'loop-web.pid'))) {  # names: old (until 5.0)
    & $python -B (Join-Path (Join-Path $KIT 'web') 'server.py') --restart-renamed
    if ($LASTEXITCODE -ne 0) { [Console]::Error.WriteLine('web: the running web server could not be restarted as loopster-web; run: loopster web stop; loopster web start') }
}
# the loopster command (FEATURES § 8.1): <kit home>\SOURCE for `loopster update`, and the command on PATH from
# LOOPSTER_BIN_DIR (environment, then config.env; Windows default %LOCALAPPDATA%\Programs\loopster\bin, else ~/.local/bin).
# Old `loop-kit` commands of an earlier install now run the alias launcher, until Loopster 5.0.  # names: old
Write-Text (Join-Path $KIT 'SOURCE') "$SRC`n"
$binDir = if ($env:LOOPSTER_BIN_DIR) { $env:LOOPSTER_BIN_DIR } else { $env:LOOP_BIN_DIR }  # names: old (until 5.0)
$cfgPath = Join-Path $KIT 'config.env'
# Old setting names (RENAME.md 6.2): LOOP_* keys in config.env become LOOPSTER_* (the key only; when the file also
# sets the new name, the old line is commented out). The file before the change is kept as config.env.bak.
if (Test-Path -LiteralPath $cfgPath) {
    $cfgOld = Read-Text $cfgPath
    $cfgKeys = @([regex]::Matches($cfgOld, '(?m)^\s*(?:export\s+)?(LOOPSTER_[A-Za-z0-9_]+)=') | ForEach-Object { $_.Groups[1].Value })
    $cfgNew = [regex]::Replace($cfgOld, '(?m)^(\s*(?:export\s+)?)(LOOP_[A-Za-z0-9_]+)=(.*)$', {
        param($mm)
        $o = $mm.Groups[2].Value
        $n = if ($o -ceq 'LOOP_KIT_HOME') { 'LOOPSTER_HOME' } else { 'LOOPSTER_' + $o.Substring(5) }  # names: old
        if ($cfgKeys -ccontains $n) { return "# ($o`: its new name $n is set in this file) $($mm.Value)" }
        return "$($mm.Groups[1].Value)$n=$($mm.Groups[3].Value)"
    })
    if ($cfgNew -cne $cfgOld) {
        Write-Text "$cfgPath.bak" $cfgOld
        Write-Text $cfgPath $cfgNew
        "config.env: old LOOP_* keys renamed to LOOPSTER_* (before: $cfgPath.bak)"
    }
}
if (-not $binDir -and (Test-Path -LiteralPath $cfgPath)) {
    $m = @(Get-Content -LiteralPath $cfgPath | Where-Object { $_ -cmatch '^LOOPSTER_BIN_DIR=' }) | Select-Object -Last 1
    if ($m) { $binDir = ($m -replace '^LOOPSTER_BIN_DIR=', '').Trim('"', "'") }
}
$oldBinDir = $null
if (-not $binDir) {
    $binDir = if ($IsWindows) { Join-Path $env:LOCALAPPDATA 'Programs\loopster\bin' } else { Join-Path $HOME '.local/bin' }
    if ($IsWindows) { $oldBinDir = Join-Path $env:LOCALAPPDATA 'Programs\loop-kit\bin' }  # names: old
}
if ($binDir.StartsWith('~')) { $binDir = Join-Path $HOME $binDir.Substring(1).TrimStart('/', '\') }
$pathNote = ''
$kitBin = Join-Path $KIT 'bin'
$kitPs1 = Join-Path $kitBin 'loopster.ps1'
function Write-Forwarders([string]$Dir, [string]$Name, [string]$Target) {
    $q = [System.Management.Automation.Language.CodeGeneration]::EscapeSingleQuotedStringContent($Target)
    Write-Text (Join-Path $Dir "$Name.ps1") "& '$q' @args`r`nexit `$LASTEXITCODE`r`n"
    Write-Text (Join-Path $Dir "$Name.cmd") "@pwsh -NoProfile -ExecutionPolicy Bypass -File `"$Target`" %*`r`n"
}
try {
    [void][System.IO.Directory]::CreateDirectory($binDir)
    if ($IsWindows) {
        Write-Forwarders $binDir 'loopster' $kitPs1
        foreach ($d in @($binDir, $oldBinDir)) {  # names: old — an earlier install's forwarders of the old command: point them at the alias
            if ($d -and (Test-Path -LiteralPath (Join-Path $d 'loop-kit.ps1'))) { Write-Forwarders $d 'loop-kit' (Join-Path $kitBin 'loop-kit.ps1') }  # names: old
        }
        $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
        if (-not (@("$userPath" -split ';') -contains $binDir)) {
            [Environment]::SetEnvironmentVariable('Path', ((@("$userPath" -split ';' | Where-Object { $_ }) + $binDir) -join ';'), 'User')
            $pathNote = "added $binDir to your user PATH: new terminals find loopster (this one does not)"
        }
    } else {
        $link = Join-Path $binDir 'loopster'
        $item = Get-Item -LiteralPath $link -Force -ErrorAction SilentlyContinue
        if ($item -and -not $item.LinkType) {
            [Console]::Error.WriteLine("note: $link exists and is not a link: left alone; run the command as $(Join-Path $kitBin 'loopster')")
        } else {
            if ($item) { Remove-Item -LiteralPath $link -Force }
            [void](New-Item -ItemType SymbolicLink -Path $link -Target (Join-Path $kitBin 'loopster'))
            if (-not (@("$env:PATH" -split ':') -contains $binDir)) {
                $pathNote = "loopster is in $binDir, which is not on your PATH. Add it to your shell profile, then open a new terminal:`n  export PATH=`"$binDir`:`$PATH`""
            }
        }
        $oldLink = Join-Path $binDir 'loop-kit'  # names: old
        $oi = Get-Item -LiteralPath $oldLink -Force -ErrorAction SilentlyContinue
        if ($oi -and $oi.LinkType) { Remove-Item -LiteralPath $oldLink -Force; [void](New-Item -ItemType SymbolicLink -Path $oldLink -Target (Join-Path $kitBin 'loop-kit')) }  # names: old
    }
} catch {
    [Console]::Error.WriteLine("note: could not put loopster into $binDir ($($_.Exception.Message)); run it as $kitPs1")
}
$skillNames = @()
foreach ($d in @(Get-ChildItem -LiteralPath (Join-Path $SRC 'skills') -Directory)) {
    # skills/program and skills/status install as loopster-program and loopster-status (`name:` line rewritten); the
    # old-name redirect skills (skills/loop-*) install under their own names until Loopster 5.0
    $inst = if ($d.Name.StartsWith('loop-')) { $d.Name } else { "loopster-$($d.Name)" }  # names: old
    $dst = Join-Path (Join-Path $CLAUDE_HOME 'skills') $inst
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
    $sk = (Read-Text (Join-Path $d.FullName 'SKILL.md')) -creplace "(?m)^name: $([regex]::Escape($d.Name))$", "name: $inst"
    Write-Text (Join-Path $dst 'SKILL.md') $sk
    if (-not $d.Name.StartsWith('loop-')) { $skillNames += $inst }  # names: old
}

if ($cfgText) {
    Write-Text $cfg $cfgText
    if (-not $IsWindows) { & chmod 600 $cfg }
    "wrote $cfg`: " + ((@($cfgLines | Where-Object { -not $_.StartsWith('#') })) -join ' ')
}

if (Test-Path -LiteralPath $md) {
    Copy-Item -LiteralPath $md -Destination "$md.bak-loopster-$([DateTime]::UtcNow.ToString('yyyyMMddHHmmss'))" -Force
    $text = Read-Text $md
    $lines = @($text -split "`n"); if ($text.EndsWith("`n")) { $lines = @($lines | Select-Object -SkipLast 1) }
    if (($lines -ccontains $BEGIN) -or ($lines -ccontains $OLD_BEGIN)) {
        $sb = [System.Text.StringBuilder]::new(); $skip = $false; $done = $false
        foreach ($l in $lines) {
            if ($l -ceq $BEGIN -or $l -ceq $OLD_BEGIN) { if (-not $done) { [void]$sb.Append($block) }; $done = $true; $skip = $true; continue }
            if ($l -ceq $END -or $l -ceq $OLD_END) { $skip = $false; continue }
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
Get-ChildItem -LiteralPath $CLAUDE_HOME -File -Filter 'CLAUDE.md.bak-loop*-*' | Sort-Object LastWriteTime -Descending |  # names: old
    Select-Object -Skip 3 | ForEach-Object { Remove-Item -LiteralPath $_.FullName -Force }

# bootstrap.sh / LOOPSTER_SETUP_PROMPT.md are Linux/macOS installers (make_bootstrap.sh is not ported, WINDOWS.md 2.1)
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
# old skill names outside the block are never edited: say what to change instead (aliases.py claude-md)
if ($python) {
    $mdNotes = @(& $python -B (Join-Path (Join-Path $KIT 'engine') 'aliases.py') claude-md $md 2>$null)
    if ($mdNotes.Count) { 'CLAUDE.md names old skill names outside the Loopster block (left as they are; they work until 5.0):'; $mdNotes }
}

if (-not $NoTest) {
    $st = Join-Path $KIT 'selftest.ps1'
    if (Test-Path -LiteralPath $st) {
        $pwsh = (Get-Process -Id $PID).Path
        $out = @(& $pwsh -NoProfile -NonInteractive -File $st 2>$null)
        if ($out.Count) { $out[-1] }
    } else { 'note: this kit has no selftest.ps1 yet; self-test skipped' }
}

foreach ($r in $Repo) { & (Join-Path $KIT 'install.ps1') $r }
if (-not $Repo.Count) { "Upgrade a project's Loopster (while its runner is idle): pwsh -NoProfile -File `"$(Join-Path $KIT 'install.ps1')`" <repo>" }
