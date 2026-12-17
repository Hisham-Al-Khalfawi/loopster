#Requires -Version 7.2
# Install (or upgrade) the autonomous loop kit into a git repository's loopster/ directory (kit 4.0):
# the counterpart of install.sh.
#
#   pwsh -NoProfile -File <kit home>\install.ps1 [dir]     dir defaults to the current directory
#
# Same rules as install.sh: copies the kit files (the bash and Python set AND the PowerShell set, so one loopster/
# serves every OS; older kit copies are overwritten = upgrade) through a staging folder, creates loopster/RULES.md
# and loopster/models.conf only when missing, adds the runtime lines to .gitignore and `loopster/** text eol=lf`
# to .gitattributes (`loopster/** text eol=lf`, after a `# loopster` comment line), stages the .sh/.py files executable (git update-index --chmod=+x: core.fileMode is false on
# Windows) and commits exactly those paths. Never ships or overwrites loopster/on_boot.ps1 or loopster/on_boot.sh.
# Refuses (exit 2) outside a git repo, in the home folder or a drive root; (exit 3) when loopster/ exists for
# something else; (exit 4) while a runner is active or a start is in progress. ASCII only.
param([Parameter(Position = 0)][string]$Dir = '')
Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding
[System.Threading.Thread]::CurrentThread.CurrentCulture = [System.Globalization.CultureInfo]::InvariantCulture

$KIT = $PSScriptRoot
$target = if ($Dir) { $Dir } else { (Get-Location -PSProvider FileSystem).ProviderPath }
function Fail { param([int]$Code, [string]$Msg) [Console]::Error.WriteLine($Msg); exit $Code }

# Kit files: in the installed kit every file sits in one folder; in the source tree the PowerShell set is in kit/win
# and the rest in kit/. Looked up next to this script, then in win/, then one level up.
function Find-KitFile {
    param([string]$Name)
    foreach ($d in @($KIT, [System.IO.Path]::Combine($KIT, 'win'), [System.IO.Path]::GetDirectoryName($KIT))) {
        if (-not $d) { continue }
        $p = [System.IO.Path]::Combine($d, $Name)
        if ([System.IO.File]::Exists($p)) { return $p }
    }
    return ''
}

$g = & git -C $target rev-parse --show-toplevel 2>$null
if ($LASTEXITCODE -ne 0 -or -not "$g".Trim()) { Fail 2 "not inside a git repository: $target (create one first: git init + an initial commit)" }
$repo = "$g".Trim()
$norm = { param($p) $x = ("$p" -replace '\\', '/').TrimEnd('/'); if ($IsWindows) { $x.ToLowerInvariant() } else { $x } }
$homeDir = if ($IsWindows -and $env:USERPROFILE) { $env:USERPROFILE } else { $env:HOME }
if ((& $norm $repo) -eq '' -or (& $norm $repo) -match '^[A-Za-z]:$' -or ($homeDir -and (& $norm $repo) -eq (& $norm $homeDir))) {
    Fail 2 "refusing to install into $repo"
}

$loop = [System.IO.Path]::Combine($repo, 'loopster')
$lib = Find-KitFile 'lib.ps1'
if (-not $lib) { Fail 1 "kit file lib.ps1 not found next to $PSCommandPath" }
# A 4.x platform (RENAME.md 6.1) first moves its folder loop/ to loopster/ (engine/migrate.py: tree check, move,  # names: old
# old-named kit files, .gitignore/.gitattributes, setting keys, parked branches), refused while its runner is
# active; the kit files below land in the moved folder, one commit records both, then the loop link (a junction on
# Windows) and autostart under the new names. An interrupted migration resumes; a migrated platform finds nothing.
$old = [System.IO.Path]::Combine($repo, 'loop')  # names: old
$oldInfo = [System.IO.DirectoryInfo]::new($old)
$oldReal = ($oldInfo.Exists -and -not $oldInfo.LinkTarget)
$migrating = $false
# An upgrade (the repository had a loop before) ends with the read-only adoption notice (FEATURES 22.7).
$upgrade = [System.IO.File]::Exists([System.IO.Path]::Combine($loop, 'KIT_VERSION')) -or [System.IO.File]::Exists([System.IO.Path]::Combine($old, 'KIT_VERSION'))  # names: old
$py = @(); $pyArgs = @(); $mig = ''
if ($oldReal -or [System.IO.File]::Exists([System.IO.Path]::Combine($loop, '.state', 'migration.json'))) {
    $env:LOOPSTER_DIR = if ($oldReal) { $old } else { $loop }; $env:REPO_ROOT = $repo
    . $lib
    $script:LOOPSTER_LOG_QUIET = $true
    $py = @(Get-LoopPython); $mig = Find-KitFile 'engine/migrate.py'
    if ($py.Count -gt 1) { $pyArgs = @($py[1..($py.Count - 1)]) }
    if (-not $py.Count -or -not $mig) {
        if ([System.IO.File]::Exists([System.IO.Path]::Combine($old, 'KIT_VERSION')) -or [System.IO.File]::Exists([System.IO.Path]::Combine($old, 'run_loop.ps1'))) {  # names: old
            Fail 5 'Loopster: Python is needed to move loop/ to loopster/; install it, then run install again.'  # names: old
        }
    }
    else {
        $why = & $py[0] @pyArgs -B $mig needed --repo $repo
        if ($LASTEXITCODE -eq 0) {
            if ($oldReal -and (loop_runner_active)) {
                Fail 4 'Loopster: stop the runner first (loop/start.ps1 -Stop), then run install again.'  # names: old
            }
            "migration: $why"
            & $py[0] @pyArgs -B $mig pre --repo $repo
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
            $migrating = $true
        }
    }
}
if (-not $migrating -and [System.IO.Directory]::Exists($loop) -and @([System.IO.Directory]::EnumerateFileSystemEntries($loop)).Count -gt 0 -and
    -not [System.IO.File]::Exists([System.IO.Path]::Combine($loop, 'runner.sh')) -and -not [System.IO.File]::Exists([System.IO.Path]::Combine($loop, 'runner.ps1'))) {
    Fail 3 "$loop exists and is not a Loopster kit $([char]0x2014) not touching it"
}

$env:LOOPSTER_DIR = $loop; $env:REPO_ROOT = $repo
. $lib
$script:LOOPSTER_LOG_QUIET = $true
[void][System.IO.Directory]::CreateDirectory($loop)
# The start lock keeps the watchdog (or a hand-run start) from starting a runner from half-copied scripts.
if (-not (start_lock 30)) { Fail 4 "a Loopster start is in progress in $repo $([char]0x2014) try again" }
$stage = [System.IO.Path]::Combine($script:STATE_DIR, 'kit-new')
try {
    if (loop_runner_active) { Fail 4 "a Loopster runner is active in $repo $([char]0x2014) upgrade after it stops (scripts must not change under a running runner)" }

    # Segregation: one loop per platform; a repository nested inside another platform's repository gets its own.
    $pg = & git -C ([System.IO.Path]::Combine($repo, '..')) rev-parse --show-toplevel 2>$null
    if ($LASTEXITCODE -eq 0 -and "$pg".Trim() -and ([System.IO.File]::Exists([System.IO.Path]::Combine("$pg".Trim(), 'loopster', 'runner.sh')) -or [System.IO.File]::Exists([System.IO.Path]::Combine("$pg".Trim(), 'loopster', 'runner.ps1')))) {
        [Console]::Error.WriteLine("note: $repo sits inside $("$pg".Trim()), which has its own Loopster $([char]0x2014) this platform gets a separate loopster/")
    }

    # The same lists as install.sh, plus the PowerShell set (and install.sh copies the PowerShell set too).
    $files = @('lib.sh', 'aliases.sh', 'runner.sh', 'start.sh', 'watchdog.sh', 'autostart.sh', 'new_program.sh', 'detach.sh', 'waitpid.sh', 'heavy.sh', 'turn_budget.sh', 'guard.sh',
        'metrics.py', 'os_compat.py', 'lean_settings.py', 'status.py', 'dashboard.py', 'controls.py', 'config.py', 'upgrade_helper.sh', 'PROMPT.md',
        'PROGRESS.template.md', 'TASKS.template.md', 'models.conf.template',
        'lib.ps1', 'aliases.ps1', 'runner.ps1', 'start.ps1', 'new_program.ps1', 'detach.ps1', 'waitpid.ps1', 'heavy.ps1', 'turn_budget.ps1', 'guard.ps1', 'autostart.ps1',
        'watchdog.ps1', 'upgrade_helper.ps1', 'engine/__init__.py', 'engine/common.py', 'engine/aliases.py', 'engine/sandbox.py', 'engine/verify.py', 'engine/plan_lint.py', 'engine/needs.py', 'engine/signin.py', 'engine/testlevel.py', 'engine/fulltest.py', 'engine/pitfalls.py', 'engine/guard.py', 'engine/plan_review.py', 'engine/schedule.py', 'engine/deps.py', 'engine/gates.py', 'engine/connectivity.py', 'engine/blocked.py', 'engine/parking.py', 'engine/problems.py',
        'engine/worktrees.py', 'engine/fallback.py', 'engine/notify.py', 'engine/scheduled.py', 'engine/brief.py', 'engine/knowledge.py', 'engine/adopt.py', 'engine/readwork.py', 'engine/attempts.py', 'engine/accounts.py', 'engine/people.py', 'engine/overview.py', 'engine/prices.py', 'engine/activity.py', 'engine/warns.py', 'engine/health.py', 'engine/capacity.py', 'engine/step_report.py', 'engine/termcolor.py', 'engine/nesting.py', 'engine/worktime.py', 'engine/stepstate.py', 'engine/tiers.py', 'tiers.conf.template', 'engine/agents/__init__.py', 'engine/agents/base.py', 'engine/agents/claude.py',
        'engine/agents/cli.py', 'engine/agents/codex.py', 'engine/agents/gemini.py', 'engine/agents/qwen.py', 'engine/agents/custom.py', 'VERIFY_PROMPT.md')
    $execs = @($files | Where-Object { ($_ -like '*.sh' -or $_ -like '*.py') -and $_ -notlike 'engine/*' })
    $src = @{}
    foreach ($f in $files) { $p = Find-KitFile $f; if (-not $p) { Fail 1 "kit file $f not found (kit at $KIT)" }; $src[$f] = $p }
    $kv = ''
    foreach ($v in @([System.IO.Path]::Combine($KIT, 'VERSION'), [System.IO.Path]::Combine($KIT, '..', 'VERSION'), [System.IO.Path]::Combine($KIT, '..', '..', 'VERSION'))) {
        if ([System.IO.File]::Exists($v)) { $kv = $v; break }
    }
    # Stage first: a copy that fails leaves the old kit whole.
    if ([System.IO.Directory]::Exists($stage)) { [System.IO.Directory]::Delete($stage, $true) }
    [void][System.IO.Directory]::CreateDirectory([System.IO.Path]::Combine($stage, 'engine', 'agents'))
    [void][System.IO.Directory]::CreateDirectory([System.IO.Path]::Combine($loop, 'engine', 'agents'))
    foreach ($f in $files) { [System.IO.File]::Copy($src[$f], [System.IO.Path]::Combine($stage, $f), $true) }
    if ($kv) { [System.IO.File]::Copy($kv, [System.IO.Path]::Combine($stage, 'KIT_VERSION'), $true) }
    if (-not $IsWindows) {
        foreach ($f in $execs) { [System.IO.File]::SetUnixFileMode([System.IO.Path]::Combine($stage, $f), [System.IO.UnixFileMode]'UserRead, UserWrite, UserExecute, GroupRead, GroupExecute, OtherRead, OtherExecute') }
    }
    # A gate for heavy jobs the project wrote itself (CAPACITY.md 5.7) is kept under another name, once, and committed.
    $kept = @()
    foreach ($f in 'heavy.sh', 'heavy.ps1') {
        $mine = [System.IO.Path]::Combine($loop, $f)
        if (-not [System.IO.File]::Exists($mine) -or @(Get-Content -LiteralPath $mine -TotalCount 5) -clike '# Loopster kit file: heavy*') { continue }
        $bytes = [Convert]::ToBase64String([System.IO.File]::ReadAllBytes($mine)); $ext = [System.IO.Path]::GetExtension($f); $own = "heavy.project$ext"
        for ($n = 2; [System.IO.File]::Exists([System.IO.Path]::Combine($loop, $own)) -and $bytes -cne [Convert]::ToBase64String([System.IO.File]::ReadAllBytes([System.IO.Path]::Combine($loop, $own))); $n++) { $own = "heavy.project.$n$ext" }
        if (-not [System.IO.File]::Exists([System.IO.Path]::Combine($loop, $own))) { [System.IO.File]::Copy($mine, [System.IO.Path]::Combine($loop, $own)) }
        $kept += "loopster/$f", "loopster/$own"
        "kept your own loopster/$f as loopster/$own; Loopster's $f replaces it (same command form)"
    }
    # Automatic steps at once came with 4.13 (CAPACITY.md 9): did the Loopster that is replaced know it?
    $ctl = [System.IO.Path]::Combine($loop, 'controls.py')
    $newAuto = $upgrade -and -not ([System.IO.File]::Exists($ctl) -and [System.IO.File]::ReadAllText($ctl).Contains('"auto_int"'))
    $moves = @($files); if ($kv) { $moves += 'KIT_VERSION' }
    foreach ($f in $moves) { [System.IO.File]::Move([System.IO.Path]::Combine($stage, $f), [System.IO.Path]::Combine($loop, $f), $true) }
    [System.IO.Directory]::Delete($stage, $true)
    $paths = @($moves | ForEach-Object { "loopster/$_" })

    # Per-platform model ladder: created once, never overwritten.
    $mc = [System.IO.Path]::Combine($loop, 'models.conf')
    if (-not [System.IO.File]::Exists($mc)) {
        [System.IO.File]::Copy($src['models.conf.template'], $mc)
        'created loopster/models.conf (model ladder; default rung opus-medium)'
    }
    $paths += 'loopster/models.conf'
    # Per-platform tier map (kit 4.8, FEATURES § 21.3): created once, never overwritten.
    $tc = [System.IO.Path]::Combine($loop, 'tiers.conf')
    if (-not [System.IO.File]::Exists($tc)) {
        [System.IO.File]::Copy($src['tiers.conf.template'], $tc)
        'created loopster/tiers.conf (tier map; Claude only)'
    }
    $paths += 'loopster/tiers.conf'
    if (-not (Get-LoopPython).Count) { [Console]::Error.WriteLine("note: python3 not found $([char]0x2014) Loopster runs, but without metrics or loopster/status.py") }

    $rules = [System.IO.Path]::Combine($loop, 'RULES.md')
    if (-not [System.IO.File]::Exists($rules)) {
        $rt = Find-KitFile 'RULES.template.md'
        if (-not $rt) { Fail 1 "kit file RULES.template.md not found (kit at $KIT)" }
        $t = [System.IO.File]::ReadAllText($rt, $script:Utf8NoBom).Replace('<project name>', (Split-Path -Leaf $repo))
        [System.IO.File]::WriteAllText($rules, $t, $script:Utf8NoBom)
        'created loopster/RULES.md (project specifics pending: the first program''s S000 fills them)'
    }
    $paths += 'loopster/RULES.md'

    # Appends lines to a text file, starting on a new line when the file does not end with one.
    function Add-Lines {
        param([string]$Path, [string[]]$Lines)
        $pre = ''
        if ([System.IO.File]::Exists($Path)) { $b = [System.IO.File]::ReadAllBytes($Path); if ($b.Length -gt 0 -and $b[-1] -ne 10) { $pre = "`n" } }
        Add-LoopText $Path ($pre + (($Lines -join "`n") + "`n"))
    }
    $gi = [System.IO.Path]::Combine($repo, '.gitignore')
    $giLines = @(Read-LoopLines $gi)
    if (-not ($giLines -ccontains '# --- Loopster runtime files ---') -and -not ($giLines -ccontains '/loopster/.lock')) {
        Add-Lines $gi @('# --- Loopster runtime files ---', '/loopster/*.log', '/loopster/*.pid', '/loopster/.lock', '/loopster/.lock.d/', '/loopster/.pushguard', '/loopster/queue/')
    }
    foreach ($e in '/loopster/metrics.jsonl', '/loopster/.state/', '/loopster/__pycache__/', '/loopster/.worktrees/') {
        if (-not (@(Read-LoopLines $gi) -ccontains $e)) { Add-Lines $gi @($e) }
    }
    $paths += '.gitignore'
    # Every Loopster file is LF, also under core.autocrlf=true (WINDOWS.md 3.8).
    $ga = [System.IO.Path]::Combine($repo, '.gitattributes')
    # (gitattributes has no trailing comments: the marker is a comment line of its own.)
    $gaLine = 'loopster/** text eol=lf'
    if (-not (@(Read-LoopLines $ga) -ccontains $gaLine)) { Add-Lines $ga @('# loopster: Loopster files are LF on every OS', $gaLine) }
    $paths += '.gitattributes'

    $xpaths = @($execs | ForEach-Object { "loopster/$_" })
    if ($kept.Count) { $paths += $kept; [void](Invoke-Git (@('add', '-f', '--') + $kept)) }   # also when it was ignored
    [void](Invoke-Git (@('add', '--') + $paths))
    [void](Invoke-Git (@('update-index', '--chmod=+x', '--') + $xpaths))
    # Commit through a temporary index (HEAD + the kit paths), not `git commit -- <paths>`: that form re-reads the
    # work tree, and under core.filemode=false (Git for Windows) it drops the +x given above, so HEAD kept 100644
    # while the index had 100755 and the next install found a change it could not commit. Other staged changes
    # of the user stay out of the commit either way.
    $tmpIdx = [System.IO.Path]::GetFullPath([System.IO.Path]::Combine($script:STATE_DIR, 'install-index'))
    $oldIdx = $env:GIT_INDEX_FILE
    # A migration commits the move too: the temporary index starts as the real one (the staged move keeps each
    # file's mode) with every other path back at HEAD, so the user's other staged changes stay out.
    $realIdx = ''
    if ($migrating) { $realIdx = [System.IO.Path]::GetFullPath([System.IO.Path]::Combine($repo, (Invoke-Git @('rev-parse', '--git-path', 'index')).Out.Trim())) }
    $msg = 'chore(loopster): install Loopster'
    if ($migrating -and (Invoke-Git @('ls-tree', '--name-only', 'HEAD', '--', 'loop')).Out.Trim()) { $msg = 'chore(loopster): move loop/ to loopster/' }  # names: old
    try {
        if ([System.IO.File]::Exists($tmpIdx)) { [System.IO.File]::Delete($tmpIdx) }
        $env:GIT_INDEX_FILE = $tmpIdx
        if ($migrating) {
            [System.IO.File]::Copy($realIdx, $tmpIdx, $true)
            [void](Invoke-Git @('reset', '-q', 'HEAD', '--', '.', ':(exclude)loop', ':(exclude)loopster', ':(exclude).gitignore', ':(exclude).gitattributes'))  # names: old
        }
        elseif ((Invoke-Git @('rev-parse', '--verify', '-q', 'HEAD')).Code -eq 0) { [void](Invoke-Git @('read-tree', 'HEAD')) }
        if ($kept.Count) { [void](Invoke-Git (@('add', '-f', '--') + $kept)) }
        [void](Invoke-Git (@('add', '--') + $paths))
        [void](Invoke-Git (@('update-index', '--chmod=+x', '--') + $xpaths))
        $same = if ($migrating) { (Invoke-Git @('diff', '--cached', '--quiet', 'HEAD')).Code -eq 0 } else { (Invoke-Git (@('diff', '--cached', '--quiet', '--') + $paths)).Code -eq 0 }
        if ($same) { "Loopster already up to date in $repo" }
        else {
            $c = Invoke-Git @('commit', '-q', '-m', $msg)
            if ($c.Code -ne 0) { Fail 1 "could not commit the kit files: $(($c.Err + $c.Out).Trim())" }
            "Loopster installed in $repo ($((Invoke-Git @('log', '--format=%h', '-1')).Out.Trim()))"
        }
    }
    finally {
        if ($null -eq $oldIdx) { Remove-Item Env:GIT_INDEX_FILE -ErrorAction SilentlyContinue } else { $env:GIT_INDEX_FILE = $oldIdx }
        if ([System.IO.File]::Exists($tmpIdx)) { [System.IO.File]::Delete($tmpIdx) }
    }
    if ($migrating) {
        & $py[0] @pyArgs -B $mig post --repo $repo
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        # Autostart under the new names: the 4.x task counts as ours, so enable replaces it.
        $as = [System.IO.Path]::Combine($loop, 'autostart.ps1')
        $st = @(& (Get-Process -Id $PID).Path -NoProfile -File $as status 2>$null)
        if ($st.Count -and "$($st[0])".StartsWith('autostart: enabled')) {
            & (Get-Process -Id $PID).Path -NoProfile -File $as enable
            if ($LASTEXITCODE -ne 0) { [Console]::Error.WriteLine('note: autostart could not be rewritten; run loopster/autostart.ps1 enable') }
        }
    }
}
finally {
    if ([System.IO.Directory]::Exists($stage)) { try { [System.IO.Directory]::Delete($stage, $true) } catch { } }
    start_unlock
}
# Said once, at the upgrade that brings it, and only to a project without a number of its own.
if ($newAuto) {
    $np = @(Get-LoopPython)
    if ($np.Count) {
        $na = @(); if ($np.Count -gt 1) { $na = @($np[1..($np.Count - 1)]) }
        $now = "$(& $np[0] @na -B $ctl --loop-dir $loop get LOOPSTER_PARALLEL 2>$null)".Trim()
        $global:LASTEXITCODE = 0
        if ($now -ceq 'auto') { 'Steps that do not depend on each other now run side by side when this computer has room. To keep one at a time: python3 loopster/controls.py set LOOPSTER_PARALLEL 1' }
    }
}
# Adoption notice (FEATURES 22.7): upgrade only; adopt.py plan is read-only (writes nothing, takes no lock) and
# prints nothing when adoption is off or nothing would be adopted at the next program start.
$adoptPy = [System.IO.Path]::Combine($loop, 'engine', 'adopt.py')
if ($upgrade -and [System.IO.File]::Exists($adoptPy)) {
    $np = @(Get-LoopPython)
    if ($np.Count) {
        $na = @(); if ($np.Count -gt 1) { $na = @($np[1..($np.Count - 1)]) }
        $out = @(& $np[0] @na -B $adoptPy plan --notice --repo $repo 2>$null)
        if ($LASTEXITCODE -eq 0) { foreach ($l in $out) { "$l" } }
        $global:LASTEXITCODE = 0
    }
}
