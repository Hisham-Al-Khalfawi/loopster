#Requires -Version 7.2
# Install (or upgrade) the autonomous loop kit into a git repository's loop/ directory (kit 4.0):
# the counterpart of install.sh.
#
#   pwsh -NoProfile -File <kit home>\install.ps1 [dir]     dir defaults to the current directory
#
# Same rules as install.sh: copies the kit files (the bash and Python set AND the PowerShell set, so one loop/
# serves every OS; older kit copies are overwritten = upgrade) through a staging folder, creates loop/RULES.md
# and loop/models.conf only when missing, adds the runtime lines to .gitignore and `loop/** text eol=lf`
# to .gitattributes (`loop/** text eol=lf`, after a `# loop-kit` comment line), stages the .sh/.py files executable (git update-index --chmod=+x: core.fileMode is false on
# Windows) and commits exactly those paths. Never ships or overwrites loop/on_boot.ps1 or loop/on_boot.sh.
# Refuses (exit 2) outside a git repo, in the home folder or a drive root; (exit 3) when loop/ exists for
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

$loop = [System.IO.Path]::Combine($repo, 'loop')
if ([System.IO.Directory]::Exists($loop) -and @([System.IO.Directory]::EnumerateFileSystemEntries($loop)).Count -gt 0 -and
    -not [System.IO.File]::Exists([System.IO.Path]::Combine($loop, 'run_loop.sh')) -and -not [System.IO.File]::Exists([System.IO.Path]::Combine($loop, 'run_loop.ps1'))) {
    Fail 3 "$loop exists and is not a loop kit $([char]0x2014) not touching it"
}

$lib = Find-KitFile 'lib.ps1'
if (-not $lib) { Fail 1 "kit file lib.ps1 not found next to $PSCommandPath" }
$env:LOOP_DIR = $loop; $env:REPO_ROOT = $repo
. $lib
$script:LOOP_LOG_QUIET = $true
[void][System.IO.Directory]::CreateDirectory($loop)
# The start lock keeps the watchdog (or a hand-run start) from starting a runner from half-copied scripts.
if (-not (start_lock 30)) { Fail 4 "a loop start is in progress in $repo $([char]0x2014) try again" }
$stage = [System.IO.Path]::Combine($script:STATE_DIR, 'kit-new')
try {
    if (loop_runner_active) { Fail 4 "a loop runner is active in $repo $([char]0x2014) upgrade after it stops (scripts must not change under a running runner)" }

    # Segregation: one loop per platform; a repository nested inside another platform's repository gets its own.
    $pg = & git -C ([System.IO.Path]::Combine($repo, '..')) rev-parse --show-toplevel 2>$null
    if ($LASTEXITCODE -eq 0 -and "$pg".Trim() -and ([System.IO.File]::Exists([System.IO.Path]::Combine("$pg".Trim(), 'loop', 'run_loop.sh')) -or [System.IO.File]::Exists([System.IO.Path]::Combine("$pg".Trim(), 'loop', 'run_loop.ps1')))) {
        [Console]::Error.WriteLine("note: $repo sits inside $("$pg".Trim()), which has its own loop $([char]0x2014) this platform gets a separate loop/")
    }

    # The same lists as install.sh, plus the PowerShell set (and install.sh copies the PowerShell set too).
    $files = @('lib.sh', 'run_loop.sh', 'start.sh', 'watchdog.sh', 'autostart.sh', 'new_program.sh', 'detach.sh', 'waitpid.sh', 'turn_budget.sh', 'loop_guard.sh',
        'loop_metrics.py', 'loop_os.py', 'lean_settings.py', 'status.py', 'dashboard.py', 'controls.py', 'loop_config.py', 'upgrade_helper.sh', 'PROMPT.md',
        'PROGRESS.template.md', 'TASKS.template.md', 'models.conf.template',
        'lib.ps1', 'run_loop.ps1', 'start.ps1', 'new_program.ps1', 'detach.ps1', 'waitpid.ps1', 'turn_budget.ps1', 'loop_guard.ps1', 'autostart.ps1',
        'watchdog.ps1', 'upgrade_helper.ps1', 'engine/__init__.py', 'engine/common.py', 'engine/sandbox.py', 'engine/verify.py', 'engine/plan_lint.py', 'engine/needs.py', 'engine/signin.py', 'engine/testlevel.py', 'engine/fulltest.py', 'engine/pitfalls.py', 'engine/guard.py', 'engine/plan_review.py', 'engine/schedule.py', 'engine/deps.py', 'engine/gates.py', 'engine/connectivity.py', 'engine/blocked.py', 'engine/parking.py', 'engine/problems.py',
        'engine/worktrees.py', 'engine/fallback.py', 'engine/notify.py', 'engine/scheduled.py', 'engine/brief.py', 'engine/knowledge.py', 'engine/readwork.py', 'engine/attempts.py', 'engine/accounts.py', 'engine/people.py', 'engine/overview.py', 'engine/prices.py', 'engine/activity.py', 'engine/warns.py', 'engine/step_report.py', 'engine/tiers.py', 'tiers.conf.template', 'engine/agents/__init__.py', 'engine/agents/base.py', 'engine/agents/claude.py',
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
    $moves = @($files); if ($kv) { $moves += 'KIT_VERSION' }
    foreach ($f in $moves) { [System.IO.File]::Move([System.IO.Path]::Combine($stage, $f), [System.IO.Path]::Combine($loop, $f), $true) }
    [System.IO.Directory]::Delete($stage, $true)
    $paths = @($moves | ForEach-Object { "loop/$_" })

    # Per-platform model ladder: created once, never overwritten.
    $mc = [System.IO.Path]::Combine($loop, 'models.conf')
    if (-not [System.IO.File]::Exists($mc)) {
        [System.IO.File]::Copy($src['models.conf.template'], $mc)
        'created loop/models.conf (model ladder; default rung opus-medium)'
    }
    $paths += 'loop/models.conf'
    # Per-platform tier map (kit 4.8, FEATURES § 21.3): created once, never overwritten.
    $tc = [System.IO.Path]::Combine($loop, 'tiers.conf')
    if (-not [System.IO.File]::Exists($tc)) {
        [System.IO.File]::Copy($src['tiers.conf.template'], $tc)
        'created loop/tiers.conf (tier map; Claude only)'
    }
    $paths += 'loop/tiers.conf'
    if (-not (Get-LoopPython).Count) { [Console]::Error.WriteLine("note: python3 not found $([char]0x2014) the loop runs, but without metrics or loop/status.py") }

    $rules = [System.IO.Path]::Combine($loop, 'RULES.md')
    if (-not [System.IO.File]::Exists($rules)) {
        $rt = Find-KitFile 'RULES.template.md'
        if (-not $rt) { Fail 1 "kit file RULES.template.md not found (kit at $KIT)" }
        $t = [System.IO.File]::ReadAllText($rt, $script:Utf8NoBom).Replace('<project name>', (Split-Path -Leaf $repo))
        [System.IO.File]::WriteAllText($rules, $t, $script:Utf8NoBom)
        'created loop/RULES.md (project specifics pending: the first program''s S000 fills them)'
    }
    $paths += 'loop/RULES.md'

    # Appends lines to a text file, starting on a new line when the file does not end with one.
    function Add-Lines {
        param([string]$Path, [string[]]$Lines)
        $pre = ''
        if ([System.IO.File]::Exists($Path)) { $b = [System.IO.File]::ReadAllBytes($Path); if ($b.Length -gt 0 -and $b[-1] -ne 10) { $pre = "`n" } }
        Add-LoopText $Path ($pre + (($Lines -join "`n") + "`n"))
    }
    $gi = [System.IO.Path]::Combine($repo, '.gitignore')
    $giLines = @(Read-LoopLines $gi)
    if (-not ($giLines -ccontains '# --- autonomous loop runtime files ---') -and -not ($giLines -ccontains '/loop/.lock')) {
        Add-Lines $gi @('# --- autonomous loop runtime files ---', '/loop/*.log', '/loop/*.pid', '/loop/.lock', '/loop/.lock.d/', '/loop/.pushguard', '/loop/queue/')
    }
    foreach ($e in '/loop/metrics.jsonl', '/loop/.state/', '/loop/__pycache__/', '/loop/.worktrees/') {
        if (-not (@(Read-LoopLines $gi) -ccontains $e)) { Add-Lines $gi @($e) }
    }
    $paths += '.gitignore'
    # Every loop file is LF, also under core.autocrlf=true (WINDOWS.md 3.8).
    $ga = [System.IO.Path]::Combine($repo, '.gitattributes')
    # (gitattributes has no trailing comments: the marker is a comment line of its own.)
    $gaLine = 'loop/** text eol=lf'
    if (-not (@(Read-LoopLines $ga) -ccontains $gaLine)) { Add-Lines $ga @('# loop-kit: loop files are LF on every OS', $gaLine) }
    $paths += '.gitattributes'

    $xpaths = @($execs | ForEach-Object { "loop/$_" })
    [void](Invoke-Git (@('add', '--') + $paths))
    [void](Invoke-Git (@('update-index', '--chmod=+x', '--') + $xpaths))
    # Commit through a temporary index (HEAD + the kit paths), not `git commit -- <paths>`: that form re-reads the
    # work tree, and under core.filemode=false (Git for Windows) it drops the +x given above, so HEAD kept 100644
    # while the index had 100755 and the next install found a change it could not commit. Other staged changes
    # of the user stay out of the commit either way.
    $tmpIdx = [System.IO.Path]::GetFullPath([System.IO.Path]::Combine($script:STATE_DIR, 'install-index'))
    $oldIdx = $env:GIT_INDEX_FILE
    try {
        if ([System.IO.File]::Exists($tmpIdx)) { [System.IO.File]::Delete($tmpIdx) }
        $env:GIT_INDEX_FILE = $tmpIdx
        if ((Invoke-Git @('rev-parse', '--verify', '-q', 'HEAD')).Code -eq 0) { [void](Invoke-Git @('read-tree', 'HEAD')) }
        [void](Invoke-Git (@('add', '--') + $paths))
        [void](Invoke-Git (@('update-index', '--chmod=+x', '--') + $xpaths))
        if ((Invoke-Git (@('diff', '--cached', '--quiet', '--') + $paths)).Code -eq 0) { "loop kit already up to date in $repo" }
        else {
            $c = Invoke-Git @('commit', '-q', '-m', 'chore(loop): install autonomous loop kit')
            if ($c.Code -ne 0) { Fail 1 "could not commit the kit files: $(($c.Err + $c.Out).Trim())" }
            "loop kit installed in $repo ($((Invoke-Git @('log', '--format=%h', '-1')).Out.Trim()))"
        }
    }
    finally {
        if ($null -eq $oldIdx) { Remove-Item Env:GIT_INDEX_FILE -ErrorAction SilentlyContinue } else { $env:GIT_INDEX_FILE = $oldIdx }
        if ([System.IO.File]::Exists($tmpIdx)) { [System.IO.File]::Delete($tmpIdx) }
    }
}
finally {
    if ([System.IO.Directory]::Exists($stage)) { try { [System.IO.Directory]::Delete($stage, $true) } catch { } }
    start_unlock
}
