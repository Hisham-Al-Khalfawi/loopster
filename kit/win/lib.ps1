#Requires -Version 7.2
# Shared helpers for the PowerShell runner and scripts (kit 4.0). Dot-source, do not run.
# The PowerShell counterpart of kit/lib.sh: same globals (as $script: variables), same function names, same
# file formats and log lines (WINDOWS.md 4). ASCII only. Values read from loop files are data, never code.
# Dot-sourcing initialises the globals from $env:LOOPSTER_DIR or this file's folder; Initialize-LoopLib -LoopDir
# re-points them (tests, other loops).

$script:Utf8NoBom = [System.Text.UTF8Encoding]::new($false)
$script:LoopLibDir = $PSScriptRoot
# Old names (RENAME.md 5): aliases.ps1 beside this file holds the alias tables; an old LOOP_* environment variable
# is copied to its LOOPSTER_* name (new wins) at the end of this file, with the once-per-day notice.
$script:AliasesPs1 = [System.IO.Path]::Combine($PSScriptRoot, 'aliases.ps1')
if ([System.IO.File]::Exists($script:AliasesPs1)) { . $script:AliasesPs1 }
if (-not (Get-Variable -Name LOOPSTER_LOG_QUIET -Scope Script -ErrorAction SilentlyContinue)) { $script:LOOPSTER_LOG_QUIET = $false }

# ---- native commands (WINDOWS.md 3.12) ---------------------------------------------------------
# Invoke-Native <exe> <args[]>: arguments through ArgumentList (one element each, no re-parsing), stdout and
# stderr read as UTF-8, optional stdin text. Returns [pscustomobject]@{ Code; Out; Err }; Code 127 = not started.
function Invoke-Native {
    param([Parameter(Mandatory)][string]$File, [string[]]$Arguments = @(), [string]$WorkingDirectory = '',
        [AllowNull()][string]$Stdin = $null)
    $psi = [System.Diagnostics.ProcessStartInfo]::new($File)
    foreach ($a in $Arguments) { $psi.ArgumentList.Add($a) }
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = $script:Utf8NoBom
    $psi.StandardErrorEncoding = $script:Utf8NoBom
    $psi.WorkingDirectory = if ($WorkingDirectory) { $WorkingDirectory } else { (Get-Location -PSProvider FileSystem).ProviderPath }
    try { $p = [System.Diagnostics.Process]::Start($psi) }
    catch { return [pscustomobject]@{ Code = 127; Out = ''; Err = $_.Exception.Message } }
    $o = $p.StandardOutput.ReadToEndAsync()
    $e = $p.StandardError.ReadToEndAsync()
    try {
        if ($null -ne $Stdin) {
            $b = $script:Utf8NoBom.GetBytes($Stdin)
            $p.StandardInput.BaseStream.Write($b, 0, $b.Length)
        }
        $p.StandardInput.Close()
    } catch [System.IO.IOException] { }   # the program exited without reading its input
    $p.WaitForExit()
    $r = [pscustomobject]@{ Code = $p.ExitCode; Out = $o.Result; Err = $e.Result }
    $p.Dispose()
    return $r
}

# git in the repository root.
function Invoke-Git { param([string[]]$GitArgs) Invoke-Native 'git' (@('-C', $script:REPO_ROOT) + $GitArgs) }

# Python by the resolved command, never the bare name (WINDOWS.md 5.9): LOOPSTER_PYTHON, python3, python (the
# Microsoft Store alias skipped), the py launcher with -3. Returns the command as an array (exe, args...), or
# an empty array when none is found.
function Get-LoopPython {
    # WINDOWS.md 1: LOOPSTER_PYTHON (environment, else the machine config; a path, or a launcher and its version
    # switch such as "py -3"); then on Windows py -3, python, python3, elsewhere python3, python, py -3.
    # Candidates under ...\WindowsApps\ are skipped (the Store alias stub opens the Store instead of running).
    $v = [string]$env:LOOPSTER_PYTHON
    if (-not $v) { $v = [string](loop_config_file_get 'LOOPSTER_PYTHON') }
    $v = $v.Trim()
    if ($v) {
        if (-not [System.IO.File]::Exists($v) -and $v -cmatch '^(\S+)\s+(-[0-9][0-9.]*)$') { return , @($Matches[1], $Matches[2]) }
        return , @($v)
    }
    $order = if ($IsWindows) { 'py', 'python', 'python3' } else { 'python3', 'python', 'py' }
    foreach ($n in $order) {
        foreach ($c in @(Get-Command $n -CommandType Application -ErrorAction SilentlyContinue)) {
            if ($c.Source -match '[\\/]WindowsApps[\\/]') { continue }
            if ($n -ceq 'py') { return , @($c.Source, '-3') }
            return , @($c.Source)
        }
    }
    return , @()
}

# ---- paths (lib.sh globals) ---------------------------------------------------------------------
function Initialize-LoopLib {
    param([string]$LoopDir = '')
    if (-not $LoopDir) { $LoopDir = if ($env:LOOPSTER_DIR) { $env:LOOPSTER_DIR } else { $script:LoopLibDir } }
    $script:LOOPSTER_DIR = [System.IO.Path]::GetFullPath($LoopDir)
    # Started through the 4.x link loop -> loopster (junction on Windows, symlink elsewhere; RENAME.md 6.1, until  # names: old
    # 5.0): use the real folder, so git paths never cross the link.
    $li = [System.IO.DirectoryInfo]::new($script:LOOPSTER_DIR.TrimEnd('\', '/'))
    if ($li.Exists -and $li.LinkTarget) { $script:LOOPSTER_DIR = [System.IO.Path]::GetFullPath($li.LinkTarget, [System.IO.Path]::GetDirectoryName($li.FullName)) }
    if ($env:REPO_ROOT) { $script:REPO_ROOT = $env:REPO_ROOT }
    else {
        $r = Invoke-Native 'git' @('-C', $script:LOOPSTER_DIR, 'rev-parse', '--show-toplevel')
        $script:REPO_ROOT = if ($r.Code -eq 0 -and $r.Out.Trim()) { $r.Out.TrimEnd("`r", "`n") } else { Split-Path -Parent $script:LOOPSTER_DIR }
    }
    $L = $script:LOOPSTER_DIR
    $script:TASKS_FILE = [System.IO.Path]::Combine($L, 'TASKS.md')
    $script:PROGRESS_FILE = [System.IO.Path]::Combine($L, 'PROGRESS.md')
    $script:PROGRESS_TEMPLATE = [System.IO.Path]::Combine($L, 'PROGRESS.template.md')
    $script:QUEUE_DIR = [System.IO.Path]::Combine($L, 'queue')
    $script:ARCHIVE_DIR = [System.IO.Path]::Combine($L, 'archive')
    $script:LOCK_FILE = [System.IO.Path]::Combine($L, '.lock')
    $script:LOG_FILE = [System.IO.Path]::Combine($L, 'loopster.log')
    $script:STATE_DIR = [System.IO.Path]::Combine($L, '.state')
    $script:METRICS_FILE = [System.IO.Path]::Combine($L, 'metrics.jsonl')
    $script:PROMPT_FILE = [System.IO.Path]::Combine($L, 'PROMPT.md')
    $script:PUSHGUARD_FILE = [System.IO.Path]::Combine($L, '.pushguard')
    $script:START_LOCK = [System.IO.Path]::Combine($script:STATE_DIR, 'start.lock')
    $script:RUNNER_PID_FILE = [System.IO.Path]::Combine($script:STATE_DIR, 'runner.pid')
    $script:UPGRADE_PENDING = [System.IO.Path]::Combine($script:STATE_DIR, 'upgrade-pending')
    $script:RUNNER_COMMIT_FILE = [System.IO.Path]::Combine($script:STATE_DIR, 'runner-commit')
    $script:ALIVE_FILE = [System.IO.Path]::Combine($script:STATE_DIR, 'runner-alive')   # kit 4.11 HEALTH.md § 1
    $script:LOOPSTER_OWNER_QUEUE = if ($env:LOOPSTER_OWNER_QUEUE) { $env:LOOPSTER_OWNER_QUEUE } else { 'loopster/OWNER_QUEUE.md' }
    # Graceful-stop flag inside .git (never shows in `git status`).
    $g = Invoke-Native 'git' @('-C', $script:REPO_ROOT, 'rev-parse', '--absolute-git-dir')
    $gd = if ($g.Code -eq 0 -and $g.Out.Trim()) { $g.Out.TrimEnd("`r", "`n") } else { $L }
    $script:STOP_FILE = [System.IO.Path]::Combine($gd, 'loop-stop')  # names: old
    if (-not (Get-Variable -Name LOOPSTER_LADDER -Scope Script -ErrorAction SilentlyContinue)) {
        $script:LOOPSTER_LADDER = 'haiku-low sonnet-medium sonnet-high sonnet-xhigh opus-medium opus-high opus-xhigh fable-high'
    }
}

# ---- text files ------------------------------------------------------------------------------------
# Lines of a text file, one pipeline item each (CRLF tolerated); nothing when the file is missing. Opened with full sharing so a
# reader never blocks a writer.
function Read-LoopLines {
    param([string]$Path)
    if (-not $Path -or -not [System.IO.File]::Exists($Path)) { return }
    $fs = [System.IO.FileStream]::new($Path, 'Open', 'Read', ([System.IO.FileShare]::ReadWrite -bor [System.IO.FileShare]::Delete))
    try { $text = [System.IO.StreamReader]::new($fs, $script:Utf8NoBom).ReadToEnd() } finally { $fs.Dispose() }
    if ($text.Length -eq 0) { return }
    if ($text.EndsWith("`n")) { $text = $text.Substring(0, $text.Length - 1) }
    foreach ($l in ($text -split "`n")) { $l.TrimEnd("`r") }
}

# Appends text (UTF-8, no BOM) in one write call (WINDOWS.md 2.2 loop_log).
function Add-LoopText {
    param([string]$Path, [string]$Text)
    $b = $script:Utf8NoBom.GetBytes($Text)
    $fs = [System.IO.FileStream]::new($Path, 'Append', 'Write', ([System.IO.FileShare]::ReadWrite -bor [System.IO.FileShare]::Delete))
    try { $fs.Write($b, 0, $b.Length) } finally { $fs.Dispose() }
}

# Writes a whole file atomically: <file>.tmp then a move with a retry on a sharing violation (WINDOWS.md 3.8).
function Write-LoopFile {
    param([string]$Path, [string]$Text)
    $tmp = "$Path.tmp"
    [System.IO.File]::WriteAllText($tmp, $Text, $script:Utf8NoBom)
    for ($i = 0; ; $i++) {
        try { [System.IO.File]::Move($tmp, $Path, $true); return }
        catch [System.IO.IOException] { if ($i -ge 9) { throw }; Start-Sleep -Milliseconds 100 }
        catch [System.UnauthorizedAccessException] { if ($i -ge 9) { throw }; Start-Sleep -Milliseconds 100 }
    }
}

# ---- machine config (GENERALIZE 2; same grammar as lib.sh and config.py) ----------------------
# loop_kit_home: LOOPSTER_HOME (or its old name), else ${CLAUDE_CONFIG_DIR:-$HOME/.claude}/loopster; the old folder
# <claude home>/loop-kit only while setup has not moved it (RENAME.md 2; engine/aliases.py kit_home).  # names: old
function loop_kit_home {
    if ($env:LOOPSTER_HOME) { return $env:LOOPSTER_HOME }
    if ($env:LOOP_KIT_HOME) { return $env:LOOP_KIT_HOME }  # names: old
    $base = if ($env:CLAUDE_CONFIG_DIR) { $env:CLAUDE_CONFIG_DIR } else { Join-Path $HOME '.claude' }
    $old = Join-Path $base 'loop-kit'  # names: old
    if (-not (Test-Path -LiteralPath (Join-Path $base 'loopster')) -and (Test-Path -LiteralPath $old -PathType Container)) { return $old }
    return (Join-Path $base 'loopster')
}
# loop_config_path: LOOPSTER_CONFIG when set (empty = no file), else <kit home>/config.env.
function loop_config_path {
    $v = [Environment]::GetEnvironmentVariable('LOOPSTER_CONFIG')
    if ($null -ne $v) { return $v }
    return (Join-Path (loop_kit_home) 'config.env')
}
# loop_config_file_get KEY: the file's value (last line wins); $null when the file or the key is absent.
function loop_config_file_get {
    param([string]$Key)
    $f = loop_config_path
    if (-not $f -or -not [System.IO.File]::Exists($f)) { return $null }
    $out = $null; $oldOut = $null
    $oldKey = if (Get-Command Get-LoopsterSettingOld -ErrorAction SilentlyContinue) { Get-LoopsterSettingOld $Key } else { $null }
    foreach ($line in (Read-LoopLines $f)) {
        $line = $line.Trim()
        if ($line -eq '' -or $line.StartsWith('#')) { continue }
        $i = $line.IndexOf('=')
        if ($i -lt 0) { continue }
        $k = $line.Substring(0, $i).TrimEnd()
        if ($k -cne $Key -and (-not $oldKey -or $k -cne $oldKey)) { continue }
        $v = $line.Substring($i + 1).TrimStart()
        if ($v.Length -ge 2 -and $v[0] -eq $v[-1] -and ($v[0] -eq '"' -or $v[0] -eq "'")) { $v = $v.Substring(1, $v.Length - 2) }
        if ($k -ceq $Key) { $out = $v } else { $oldOut = $v }
    }
    if ($null -eq $out) { return $oldOut }   # an old LOOP_* key is read as its new name; the new key wins (RENAME 5)
    return $out
}
# loop_config_get KEY [default]: environment (non-empty) > config file > DEFAULT; a leading '~/' becomes $HOME/.
function loop_config_get {
    param([string]$Key, [string]$Default = '')
    if ($Key -cnotmatch '^[A-Z][A-Z0-9_]*$') { return $Default }
    $v = [Environment]::GetEnvironmentVariable($Key)
    if (-not $v) { $v = loop_config_file_get $Key; if ($null -eq $v) { $v = $Default } }
    if ($v -eq '~') { $v = $HOME }
    elseif ($v.StartsWith('~/') -or $v.StartsWith('~\')) { $v = Join-Path $HOME $v.Substring(2) }
    return $v
}

# ---- log writer (WINDOWS.md 4.2) ---------------------------------------------------------------------
# loop_log <message>: "[yyyy-MM-dd HH:mm:ss UTC] <message>\n" appended in one write; echoed to the host unless
# $script:LOOPSTER_LOG_QUIET (bash: tee).
function loop_log {
    param([Parameter(ValueFromRemainingArguments)][string[]]$Message)
    $t = [DateTime]::UtcNow.ToString('yyyy-MM-dd HH:mm:ss', [System.Globalization.CultureInfo]::InvariantCulture)
    $line = "[$t UTC] $($Message -join ' ')"
    Add-LoopText $script:LOG_FILE "$line`n"
    if (-not $script:LOOPSTER_LOG_QUIET) { Write-Host $line }
}

# ---- TASKS.md facts ------------------------------------------------------------------------------
# progress_of <tasks file>: "<done>/<total> steps (<pct>%)[, <k> deferred]" (bash integer division).
function progress_of {
    param([string]$Path)
    if (-not [System.IO.File]::Exists($Path)) { return '0/0 steps (0%)' }
    $lines = @(Read-LoopLines $Path)
    $d = @($lines | Where-Object { $_ -cmatch '^- \[x\]' }).Count
    $t = @($lines | Where-Object { $_ -cmatch '^- \[( |x|~)\]' }).Count
    $k = @($lines | Where-Object { $_ -cmatch '^- \[~\]' }).Count
    if ($t -le 0) { return '0/0 steps (0%)' }
    $s = "$d/$t steps ($([Math]::Floor($d * 100 / $t))%)"
    if ($k -gt 0) { $s += ", $k deferred" }
    return $s
}
# unchecked_in <tasks file>: number of `- [ ]` lines (0 when missing).
function unchecked_in {
    param([string]$Path)
    return @(Read-LoopLines $Path | Where-Object { $_ -cmatch '^- \[ \]' }).Count
}
# program_slug <tasks file>: slug from the first line `<!-- program: <slug> -->`, else "program".
function program_slug {
    param([string]$Path)
    $l = @(Read-LoopLines $Path)
    if ($l.Count -and $l[0] -cmatch '^<!-- program: ([a-z0-9][a-z0-9-]*) -->$') { return $Matches[1] }
    return 'program'
}

# ---- ids ---------------------------------------------------------------------------------------
# path_hash <path>: first 6 hex digits of the SHA-1 of the path's UTF-8 bytes (= sha1sum | cut -c1-6).
function path_hash {
    param([string]$Path)
    $h = [System.Security.Cryptography.SHA1]::HashData($script:Utf8NoBom.GetBytes($Path))
    return ([System.Convert]::ToHexString($h).Substring(0, 6).ToLowerInvariant())
}
# platform_id <repo root>: <basename>-<path_hash> (WINDOWS.md 4.8).
function platform_id {
    param([string]$Root)
    $b = Split-Path -Leaf ($Root.TrimEnd('/', '\'))
    return "$b-$(path_hash $Root)"
}
# env_backoff_secs <n >= 1> <cap>: 60*2^(n-1) s, at most the cap.
function env_backoff_secs {
    param([long]$N, [long]$Cap)
    $s = 60
    while ($N -gt 1 -and $s -lt $Cap) { $s *= 2; $N-- }
    if ($s -gt $Cap) { $s = $Cap }
    return $s
}
# boot_id: LOOPSTER_BOOT_ID, else this boot's id (Windows: last boot time as UTC ticks; Linux: kernel boot id).
function boot_id {
    if ($env:LOOPSTER_BOOT_ID) { return $env:LOOPSTER_BOOT_ID }
    if ($IsWindows) {
        try { return [string](Get-CimInstance Win32_OperatingSystem -ErrorAction Stop).LastBootUpTime.ToUniversalTime().Ticks } catch { return '' }
    }
    if ([System.IO.File]::Exists('/proc/sys/kernel/random/boot_id')) { return ([System.IO.File]::ReadAllText('/proc/sys/kernel/random/boot_id')).Trim() }
    return ''
}

# ---- runner marker (kit 4.11; lib.sh alive_seen / alive_cause) -----------------------------------------------
# loopster/.state/runner-alive: written by the runner when its main loop starts, removed by every asked-for exit. One
# left behind while no runner holds the lock means the runner stopped unexpectedly (engine/health.py runner_state).
function file_mtime {
    param([string]$Path)
    if (-not $Path -or -not [System.IO.File]::Exists($Path)) { return [long]0 }
    return [DateTimeOffset]::new([System.IO.File]::GetLastWriteTimeUtc($Path)).ToUnixTimeSeconds()
}
# alive_value <marker> <key>: the last `key=` value in the marker ('' when none).
function alive_value {
    param([string]$Path, [string]$Key)
    $v = ''
    foreach ($l in (Read-LoopLines $Path)) { if ($l.StartsWith("$Key=")) { $v = $l.Substring($Key.Length + 1) } }
    return $v
}
# alive_seen <marker> [<log mtime>]: "last seen", the newer mtime of the marker and loopster.log, in the display zone
# (LOOPSTER_TZ when .NET knows it, else this computer's zone).
function alive_seen {
    param([string]$Path, [long]$LogMtime = -1)
    $a = file_mtime $Path
    if ($LogMtime -lt 0) { $LogMtime = file_mtime $script:LOG_FILE }
    if ($LogMtime -gt $a) { $a = $LogMtime }
    $t = [DateTimeOffset]::FromUnixTimeSeconds($a)
    $tz = "$env:LOOPSTER_TZ"
    $z = $null
    if ($tz -and $tz -ne 'local' -and $tz -notmatch '^[+-]') { try { $z = [System.TimeZoneInfo]::FindSystemTimeZoneById($tz) } catch { $z = $null } }
    $t = if ($z) { [System.TimeZoneInfo]::ConvertTime($t, $z) } else { $t.ToLocalTime() }
    return $t.ToString('yyyy-MM-dd HH:mm') + ' UTC' + $t.ToString('zzz')
}
# alive_cause <marker>: the cause phrase (HEALTH.md § 6): another boot, the exit the runner wrote, else killed.
function alive_cause {
    param([string]$Path)
    $b = alive_value $Path 'boot'; $cur = boot_id
    $w = alive_value $Path 'why'; $x = alive_value $Path 'exit'
    if ($b -and $cur -and $b -ne $cur) { $w = 'reboot' }
    if (-not $x) { $x = 'unknown' }
    switch ($w) {
        'reboot' { return 'the computer restarted' }
        'signal' { return 'it was ended from outside (its window was closed or the computer was shutting down)' }
        'limit' { return 'it gave up waiting for the usage limit to reset' }
        'error' { return "it stopped with an error (exit code $x)" }
        default { return 'it was killed or crashed' }
    }
}

# ---- locks (WINDOWS.md 3.2) ----------------------------------------------------------------------
# Lock-LoopFile <path> <wait seconds>: the open, locked FileStream, or $null when still held after the wait
# (0 = one try). Windows: LockFile on byte 0 (the lock Python takes with msvcrt.locking); the share mode lets
# readers open the file. Linux/macOS: an open with FileShare.None, which .NET takes with flock(LOCK_EX), the
# lock flock(1), lib.sh and os_compat take. Release: Dispose (the OS releases it when the process dies).
function Lock-LoopFile {
    param([string]$Path, [double]$WaitSeconds = 0)
    $dir = Split-Path -Parent $Path
    if ($dir -and -not [System.IO.Directory]::Exists($dir)) { [void][System.IO.Directory]::CreateDirectory($dir) }
    $deadline = [DateTime]::UtcNow.AddSeconds($WaitSeconds)
    while ($true) {
        $fs = $null
        try {
            if ($IsWindows) {
                $fs = [System.IO.FileStream]::new($Path, 'OpenOrCreate', 'ReadWrite', ([System.IO.FileShare]::ReadWrite -bor [System.IO.FileShare]::Delete))
                $fs.Lock(0, 1)
            } else {
                $fs = [System.IO.FileStream]::new($Path, 'OpenOrCreate', 'ReadWrite', [System.IO.FileShare]::None)
            }
            return $fs
        } catch [System.IO.IOException] {
            if ($fs) { $fs.Dispose() }
        }
        if ([DateTime]::UtcNow -ge $deadline) { return $null }
        Start-Sleep -Milliseconds 200
    }
}
# Lock-LoopProbe <path>: $true when another holder has the lock (take and release at once, like flock -n).
# A missing file counts as free.
function Lock-LoopProbe {
    param([string]$Path)
    if (-not [System.IO.File]::Exists($Path)) { return $false }
    $h = Lock-LoopFile $Path 0
    if ($null -eq $h) { return $true }
    $h.Dispose()
    return $false
}

# start_lock <wait seconds>: serializes start.ps1, install.ps1 and the watchdog's start. start_unlock releases.
function start_lock {
    param([double]$WaitSeconds = 0)
    $h = Lock-LoopFile $script:START_LOCK $WaitSeconds
    if ($null -eq $h) { return $false }
    $script:StartLockHandle = $h
    return $true
}
function start_unlock {
    if ((Get-Variable -Name StartLockHandle -Scope Script -ErrorAction SilentlyContinue) -and $script:StartLockHandle) {
        $script:StartLockHandle.Dispose(); $script:StartLockHandle = $null
    }
}

# Runner side: the per-repo lock for the rest of this process (3 s wait: a status probe may hold it for an
# instant). Then loopster/.state/runner.pid (pid=, created= FILETIME ticks, kit=ps1), the web server's read-only
# runner hint (WINDOWS.md 4.5). $false when held elsewhere.
function loop_lock_acquire {
    $h = Lock-LoopFile $script:LOCK_FILE 3
    if ($null -eq $h) { return $false }
    $script:LoopLockHandle = $h
    [void][System.IO.Directory]::CreateDirectory($script:STATE_DIR)
    $created = (Get-Process -Id $PID).StartTime.ToFileTimeUtc()
    Write-LoopFile $script:RUNNER_PID_FILE "pid=$PID`ncreated=$created`nkit=ps1`n"
    return $true
}
function loop_lock_release {
    if ((Get-Variable -Name LoopLockHandle -Scope Script -ErrorAction SilentlyContinue) -and $script:LoopLockHandle) {
        Remove-Item -LiteralPath $script:RUNNER_PID_FILE -Force -ErrorAction SilentlyContinue
        $script:LoopLockHandle.Dispose(); $script:LoopLockHandle = $null
    }
}
# loop_runner_active: $true when a runner (bash or PowerShell) holds this repository's lock.
function loop_runner_active { return (Lock-LoopProbe $script:LOCK_FILE) }

# upgrade_pending_fresh: $true while loopster/.state/upgrade-pending is younger than 15 min; an older one is removed.
function upgrade_pending_fresh {
    if (-not [System.IO.File]::Exists($script:UPGRADE_PENDING)) { return $false }
    $t = 0
    foreach ($l in (Read-LoopLines $script:UPGRADE_PENDING)) { if ($l -cmatch '^t=(.*)$') { $t = $Matches[1] } }
    if ("$t" -cnotmatch '^[0-9]+$') { $t = 0 }
    if ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - [long]$t -lt 900) { return $true }
    Remove-Item -LiteralPath $script:UPGRADE_PENDING -Force -ErrorAction SilentlyContinue
    return $false
}

# ---- stop flag (WINDOWS.md 3.5) ------------------------------------------------------------------
function stop_requested { return [System.IO.File]::Exists($script:STOP_FILE) }
function stop_flag_set { [System.IO.File]::WriteAllBytes($script:STOP_FILE, [byte[]]@()) }
function stop_flag_clear { Remove-Item -LiteralPath $script:STOP_FILE -Force -ErrorAction SilentlyContinue }
# stop_check [<why>]: when the flag is set, logs the two bash lines and returns $true (the runner exits 7).
# The flag is left in place; only a plain start clears it.
function stop_check {
    param([string]$Why = '')
    if (-not (stop_requested)) { return $false }
    $w = if ($Why) { " ($Why)" } else { '' }
    loop_log "stop requested by stop flag: stopping after the finished step$w; loopster/start.sh clears the flag."
    loop_log '=== Loopster end ==='
    return $true
}

# ---- push guard (WINDOWS.md 3.13) ----------------------------------------------------------------
# block_push: records each remote's pushurl in loopster/.pushguard ("<remote>\t<url or __unset__>") and sets it to
# no_push. restore_push puts them back and removes the file (also at the next start after a crash).
function restore_push {
    if (-not [System.IO.File]::Exists($script:PUSHGUARD_FILE)) { return }
    foreach ($l in (Read-LoopLines $script:PUSHGUARD_FILE)) {
        $i = $l.IndexOf("`t")
        if ($i -le 0) { continue }
        $remote = $l.Substring(0, $i); $url = $l.Substring($i + 1)
        if ($url -eq '__unset__') { [void](Invoke-Git @('config', '--unset', "remote.$remote.pushurl")) }
        else { [void](Invoke-Git @('config', "remote.$remote.pushurl", $url)) }
    }
    Remove-Item -LiteralPath $script:PUSHGUARD_FILE -Force -ErrorAction SilentlyContinue
}
function block_push {
    restore_push   # a previous runner may have been killed before restoring
    $sb = [System.Text.StringBuilder]::new()
    $remotes = (Invoke-Git @('remote')).Out -split "`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ }
    foreach ($remote in $remotes) {
        $u = (Invoke-Git @('config', '--get', "remote.$remote.pushurl")).Out.TrimEnd("`r", "`n")
        if (-not $u) { $u = '__unset__' }
        [void]$sb.Append("$remote`t$u`n")
    }
    [System.IO.File]::WriteAllText($script:PUSHGUARD_FILE, $sb.ToString(), $script:Utf8NoBom)
    foreach ($remote in $remotes) { [void](Invoke-Git @('config', "remote.$remote.pushurl", 'no_push')) }
}

# ---- models.conf (data, never dot-sourced; WINDOWS.md 3.12) ------------------------------------------
# Read-ModelsConf <path> <allowed names>: ordered map of the shell assignments `[export ]NAME=value` whose NAME
# is allowed (last wins). Values: "..." (backslash escapes \" \\ \$ \` as in sh), '...' (literal), or a bare
# word up to whitespace (a following # comment ignored). Lines that are not plain assignments are skipped.
function Read-ModelsConf {
    param([string]$Path, [string[]]$Allowed)
    $out = [ordered]@{}; $fromOld = [ordered]@{}
    foreach ($line in (Read-LoopLines $Path)) {
        if ($line -cnotmatch '^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$') { continue }
        $name = $Matches[1]; $rest = $Matches[2]; $isOld = $false
        if ($Allowed -cnotcontains $name -and $name -cmatch '^LOOP_' -and (Get-Command Get-LoopsterSettingNew -ErrorAction SilentlyContinue)) {
            $nn = Get-LoopsterSettingNew $name   # an old LOOP_* key is read as its new name (RENAME 5)
            if ($nn -and $Allowed -ccontains $nn) { $name = $nn; $isOld = $true }
        }
        if ($Allowed -cnotcontains $name) { continue }
        $v = [System.Text.StringBuilder]::new(); $i = 0; $ok = $true
        while ($i -lt $rest.Length) {
            $c = $rest[$i]
            if ($c -eq ' ' -or $c -eq "`t") { break }
            if ($c -eq "'") {
                $j = $rest.IndexOf("'", $i + 1)
                if ($j -lt 0) { $ok = $false; break }
                [void]$v.Append($rest.Substring($i + 1, $j - $i - 1)); $i = $j + 1; continue
            }
            if ($c -eq '"') {
                $i++; $closed = $false
                while ($i -lt $rest.Length) {
                    $d = $rest[$i]
                    if ($d -eq '"') { $closed = $true; $i++; break }
                    if ($d -eq '\' -and $i + 1 -lt $rest.Length -and '"\$`'.Contains($rest[$i + 1])) { [void]$v.Append($rest[$i + 1]); $i += 2; continue }
                    if ($d -eq '$' -or $d -eq '`') { $ok = $false; break }   # expansion: not plain data
                    [void]$v.Append($d); $i++
                }
                if (-not $closed) { $ok = $false }
                if (-not $ok) { break }
                continue
            }
            if ($c -eq '\' -and $i + 1 -lt $rest.Length) { [void]$v.Append($rest[$i + 1]); $i += 2; continue }
            if ('$`;&|<>()'.Contains($c)) { $ok = $false; break }
            [void]$v.Append($c); $i++
        }
        if ($ok) { if ($isOld) { $fromOld[$name] = $v.ToString() } else { $out[$name] = $v.ToString() } }
    }
    foreach ($k in $fromOld.Keys) { if (-not $out.Contains($k)) { $out[$k] = $fromOld[$k] } }   # the new key wins
    return $out
}

# ---- step tags and the ladder ------------------------------------------------------------------
# step_tag_rung <step line>: the rung of its `{... rung:<model>-<effort> ...}` tag, '' when none (runner.sh).
function step_tag_rung {
    param([string]$Line)
    if ($Line -cmatch '\{[^}]*rung:\s*([a-z]+-[a-z]+|[a-z][a-z0-9_-]*:[A-Za-z0-9._:/@+-]+)[^}]*\}') { return $Matches[1] }
    return ''
}
# parse_tag <text>: the first {...} block holding rung/est/tok pairs -> hashtable (metrics.parse_tag).
function parse_tag {
    param([string]$Text)
    $out = [ordered]@{}
    foreach ($b in [regex]::Matches("$Text", '\{([^{}]*)\}')) {
        $pairs = [regex]::Matches($b.Groups[1].Value, '(rung|est|tok)\s*:\s*([A-Za-z0-9.\-]+)')
        if ($pairs.Count) {
            foreach ($p in $pairs) { $out[$p.Groups[1].Value] = $p.Groups[2].Value }
            break
        }
    }
    return $out
}
function Get-LadderRungs { return @("$($script:LOOPSTER_LADDER)" -split '\s+' | Where-Object { $_ }) }
function rung_index {
    param([string]$Rung)
    $l = Get-LadderRungs
    for ($i = 0; $i -lt $l.Count; $i++) { if ($l[$i] -ceq $Rung) { return $i } }
    return -1
}
function rung_at {
    param([int]$Index)
    $l = Get-LadderRungs
    if ($Index -ge 0 -and $Index -lt $l.Count) { return $l[$Index] }
    return $null
}
function rung_valid { param([string]$Rung) return ((rung_index $Rung) -ge 0) }
function rung_up {
    param([string]$Rung)
    $n = rung_at ((rung_index $Rung) + 1)
    if ($null -eq $n) { return $Rung }
    return $n
}
function rung_max {
    param([string]$A, [string]$B)
    if ((rung_index $A) -ge (rung_index $B)) { return $A }
    return $B
}

# ---- metrics (WINDOWS.md 4.3) -------------------------------------------------------------------
# metrics_record <info file or -> <ordered fields> [<extra k=v>...]: one line in loopster/metrics.jsonl through
# `metrics.py record` (the same Python as bash, so the JSON is identical). $false when Python or
# metrics.py is missing or the call fails (bash ignores that too).
function metrics_record {
    param([string]$Info = '-', [System.Collections.IDictionary]$Fields, [string[]]$Extra = @())
    $py = Get-LoopPython
    $lm = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'metrics.py')
    if (-not $py.Count -or -not [System.IO.File]::Exists($lm)) { return $false }
    $a = [System.Collections.Generic.List[string]]::new()
    foreach ($x in @($py | Select-Object -Skip 1)) { $a.Add($x) }
    $a.Add($lm); $a.Add('record'); $a.Add($script:LOOPSTER_DIR); $a.Add($(if ($Info) { $Info } else { '-' }))
    foreach ($k in $Fields.Keys) { $a.Add("$k=$($Fields[$k])") }
    foreach ($x in $Extra) { $a.Add($x) }
    $r = Invoke-Native $py[0] $a.ToArray()
    return ($r.Code -eq 0)
}

# ---- worker process tree (WINDOWS.md 3.3) -----------------------------------------------------------
# Seams: Initialize-WorkerJob (once; $true when Job Objects work), New-WorkerJob, Add-WorkerToJob, Stop-WorkerTree,
# Close-WorkerJob. Windows: one Job Object per attempt with KILL_ON_JOB_CLOSE (the tree dies with the runner);
# a kill terminates the job, then the process tree. Linux/macOS and a Windows without Add-Type (Constrained
# Language Mode): no job; a kill is the .NET process-tree kill (and taskkill /T /F on Windows).
$script:JobOk = $null
$script:JobError = ''
function Initialize-WorkerJob {
    if ($null -ne $script:JobOk) { return $script:JobOk }
    $script:JobOk = $false
    if (-not $IsWindows) { $script:JobError = 'not Windows'; return $false }
    try {
        if (-not ('LoopKitJob' -as [type])) {
            Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
public static class LoopKitJob {
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern IntPtr CreateJobObjectW(IntPtr attr, string name);
    [DllImport("kernel32.dll", SetLastError = true)] static extern bool SetInformationJobObject(IntPtr job, int cls, IntPtr info, uint len);
    [DllImport("kernel32.dll", SetLastError = true)] static extern bool AssignProcessToJobObject(IntPtr job, IntPtr proc);
    [DllImport("kernel32.dll", SetLastError = true)] static extern bool TerminateJobObject(IntPtr job, uint code);
    [DllImport("kernel32.dll", SetLastError = true)] static extern bool CloseHandle(IntPtr h);
    [StructLayout(LayoutKind.Sequential)] struct Basic {
        public long PerProcessUserTimeLimit; public long PerJobUserTimeLimit; public uint LimitFlags;
        public UIntPtr MinimumWorkingSetSize; public UIntPtr MaximumWorkingSetSize; public uint ActiveProcessLimit;
        public UIntPtr Affinity; public uint PriorityClass; public uint SchedulingClass; }
    [StructLayout(LayoutKind.Sequential)] struct Io { public ulong R, W, O, RB, WB, OB; }
    [StructLayout(LayoutKind.Sequential)] struct Ext {
        public Basic BasicLimit; public Io IoInfo; public UIntPtr ProcessMemoryLimit; public UIntPtr JobMemoryLimit;
        public UIntPtr PeakProcessMemoryUsed; public UIntPtr PeakJobMemoryUsed; }
    public static IntPtr Create() {
        IntPtr h = CreateJobObjectW(IntPtr.Zero, null);
        if (h == IntPtr.Zero) throw new Win32Exception();
        Ext e = new Ext(); e.BasicLimit.LimitFlags = 0x2000; // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        int len = Marshal.SizeOf(typeof(Ext)); IntPtr p = Marshal.AllocHGlobal(len);
        try {
            Marshal.StructureToPtr(e, p, false);
            if (!SetInformationJobObject(h, 9, p, (uint)len)) { int err = Marshal.GetLastWin32Error(); CloseHandle(h); throw new Win32Exception(err); }
        } finally { Marshal.FreeHGlobal(p); }
        return h;
    }
    public static void Assign(IntPtr job, IntPtr proc) { if (!AssignProcessToJobObject(job, proc)) throw new Win32Exception(); }
    public static void Terminate(IntPtr job) { TerminateJobObject(job, 1); }
    public static void Close(IntPtr job) { CloseHandle(job); }
}
'@ -ErrorAction Stop
        }
        [LoopKitJob]::Close([LoopKitJob]::Create())
        $script:JobOk = $true
    } catch { $script:JobError = $_.Exception.Message }
    return $script:JobOk
}
# New-WorkerJob: a job handle ([IntPtr]) or $null.
function New-WorkerJob {
    if (-not (Initialize-WorkerJob)) { return $null }
    try { return [LoopKitJob]::Create() } catch { $script:JobError = $_.Exception.Message; return $null }
}
# Add-WorkerToJob <job> <process>: $true when the process is in the job.
function Add-WorkerToJob {
    param($Job, [System.Diagnostics.Process]$Process)
    if ($null -eq $Job) { return $false }
    try { [LoopKitJob]::Assign($Job, $Process.Handle); return $true } catch { $script:JobError = $_.Exception.Message; return $false }
}
# Stop-WorkerTree <process> [<job>]: kills the worker and every process it started (immediately; WINDOWS.md 3.3).
function Stop-WorkerTree {
    param([System.Diagnostics.Process]$Process, $Job = $null)
    if ($null -ne $Job) { try { [LoopKitJob]::Terminate($Job) } catch { } }
    $wpid = $Process.Id
    try { if (-not $Process.HasExited) { $Process.Kill($true) } } catch { }
    if ($IsWindows -and $null -eq $Job) { [void](Invoke-Native 'taskkill' @('/T', '/F', '/PID', "$wpid")) }
}
# Close-WorkerJob <job>: closes the handle; with KILL_ON_JOB_CLOSE whatever the worker left running ends too.
function Close-WorkerJob {
    param($Job)
    if ($null -ne $Job) { try { [LoopKitJob]::Close($Job) } catch { } }
}


# ---- programs: archive and install (lib.sh archive_active_program / install_program; shared by runner.ps1
# and new_program.ps1) ------------------------------------------------------------------------------
$script:S000_STEP = '- [ ] **S000** {rung:sonnet-high est:15m tok:3M} Fill the "Project specifics" section of `loopster/RULES.md` from the repository itself: stack; install; exact commands to build, run all unit tests, run one test, run integration/e2e tests, lint and type-check (give each a short name for Verify lines); how to start the app and check it works; required services/containers; slow or flaky areas; paths not to touch. Then delete the PROJECT-SPECIFICS-PENDING line. Verify: each command written there was run once and behaved as described (results in the PROGRESS entry); `grep -c PROJECT-SPECIFICS-PENDING loopster/RULES.md` prints 0.'
$script:ADOPT_OQ = ''   # kit 4.10: set by adopt_program (runner.ps1) when it wrote an owner-queue line
function Get-Python { $x = Get-LoopPython; return , @($x) }
function Invoke-Py {
    # Invoke-Py <script path> <args[]>: the resolved Python with -B; [pscustomobject] Code/Out/Err.
    param([string]$Script, [string[]]$Arguments = @())
    $py = Get-Python
    if (-not $py.Count) { return [pscustomobject]@{ Code = 127; Out = ''; Err = 'python not found' } }
    $a = @($py | Select-Object -Skip 1) + @('-B', $Script) + $Arguments
    return (Invoke-Native $py[0] $a -WorkingDirectory $script:REPO_ROOT)
}

function runner_commit_begin {
    param([string]$Msg, [string[]]$Paths)
    [void][System.IO.Directory]::CreateDirectory($script:STATE_DIR)
    $old = @()
    foreach ($l in (Read-LoopLines $script:RUNNER_COMMIT_FILE)) { if ($l.StartsWith('path=')) { $old += $l.Substring(5) } }
    $seen = @{}; $sb = [System.Text.StringBuilder]::new("msg=$Msg`n")
    foreach ($x in @($old + $Paths)) { if ($x -and -not $seen.ContainsKey($x)) { $seen[$x] = 1; [void]$sb.Append("path=$x`n") } }
    Write-LoopFile $script:RUNNER_COMMIT_FILE $sb.ToString()
}
function runner_commit_end { Remove-Item -LiteralPath $script:RUNNER_COMMIT_FILE -Force -ErrorAction SilentlyContinue }
function loop_commit {
    param([string]$Msg, [string[]]$Paths)
    if ((Invoke-Git (@('add', '--') + $Paths)).Code -ne 0) { return $false }
    return ((Invoke-Git (@('commit', '-q', '-m', $Msg, '--') + $Paths)).Code -eq 0)
}
function deferred_ids {
    param([string]$Path)
    $ids = foreach ($l in (Read-LoopLines $Path)) { if ($l -cmatch '^- \[~\] \*\*(S[0-9a-z]*)\*\*') { $Matches[1] } }
    return (@($ids) -join ' ')
}
function archive_active_program {
    if (-not [System.IO.File]::Exists($script:TASKS_FILE)) { return }
    $slug = program_slug $script:TASKS_FILE
    $msg = "chore(loopster): archive finished program $slug"
    $deferred = deferred_ids $script:TASKS_FILE
    if ($deferred) { $msg = "chore(loopster): archive program $slug (deferred: $deferred)" }
    $stamp = [DateTime]::UtcNow.ToString('yyyyMMdd-HHmm', [System.Globalization.CultureInfo]::InvariantCulture)
    $relDest = "loopster/archive/$stamp-$slug"
    $dest = [System.IO.Path]::Combine($script:ARCHIVE_DIR, "$stamp-$slug")
    # Kit 4.2 (FEATURES 15.3): the program's brief moves with it (no brief: nothing changes).
    $bpath = @(); if ([System.IO.File]::Exists([System.IO.Path]::Combine($script:LOOPSTER_DIR, 'briefs', "$slug.md"))) { $bpath = @("loopster/briefs/$slug.md") }
    runner_commit_begin $msg (@('loopster/TASKS.md', 'loopster/PROGRESS.md', $relDest) + $bpath)
    if ($deferred -and [System.IO.File]::Exists($script:PROGRESS_FILE)) {
        $now = [DateTime]::UtcNow.ToString('yyyy-MM-dd HH:mm', [System.Globalization.CultureInfo]::InvariantCulture)
        Add-LoopText $script:PROGRESS_FILE ("`n### $slug " + [char]0x2014 + " ARCHIVED WITH DEFERRED STEPS " + [char]0x2014 + " $now UTC`n- Deferred: $deferred (marked ``- [~]`` in TASKS.md, each with its reason)`n- Owner queue: $($script:LOOPSTER_OWNER_QUEUE) (one line per deferred step)`n- Done: $(progress_of $script:TASKS_FILE)`n")
    }
    [void][System.IO.Directory]::CreateDirectory($dest)
    [void](Invoke-Git @('mv', '-f', 'loopster/TASKS.md', "$relDest/TASKS.md"))
    if ([System.IO.File]::Exists($script:PROGRESS_FILE)) { [void](Invoke-Git @('mv', '-f', 'loopster/PROGRESS.md', "$relDest/PROGRESS.md")) }
    if ($bpath.Count) {
        if ((Invoke-Git @('mv', '-f', "loopster/briefs/$slug.md", "$relDest/brief.md")).Code -ne 0) {
            [System.IO.File]::Move([System.IO.Path]::Combine($script:LOOPSTER_DIR, 'briefs', "$slug.md"), [System.IO.Path]::Combine($dest, 'brief.md'), $true)
            [void](Invoke-Git @('add', '--', "$relDest/brief.md"))
        }
        Remove-Item -LiteralPath ([System.IO.Path]::Combine($script:STATE_DIR, 'brief-snap', $slug)) -Recurse -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath ([System.IO.Path]::Combine($script:STATE_DIR, 'brief-stale')) -Force -ErrorAction SilentlyContinue
    }
    $lm = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'metrics.py')
    if ((Get-Python).Count -and [System.IO.File]::Exists($lm) -and [System.IO.File]::Exists($script:METRICS_FILE)) {
        $r = Invoke-Py $lm @('archive', $script:LOOPSTER_DIR, $slug, $dest)
        if ($r.Out.Trim() -eq '1') { [void](Invoke-Git @('add', '--', "$relDest/metrics.jsonl")) }
    }
    # Kit 4.5 (OWNER-UX 6f): a small summary per kept attempt stream travels with it; the raw streams stay local.
    $act = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'activity.py')
    if ((Get-Python).Count -and [System.IO.File]::Exists($act) -and [System.IO.Directory]::Exists([System.IO.Path]::Combine($script:STATE_DIR, 'activity', $slug))) {
        $r = Invoke-Py $act @('archive', '--loop', $script:LOOPSTER_DIR, '--program', $slug, '--dest', $dest)
        if ($r.Out.Trim() -eq '1') { [void](Invoke-Git @('add', '--', "$relDest/activity.json")) }
    }
    $ok = (Invoke-Git (@('commit', '-q', '-m', $msg, '--', 'loopster/TASKS.md', 'loopster/PROGRESS.md', $relDest) + $bpath)).Code -eq 0
    if (-not $ok) { $ok = (Invoke-Git (@('commit', '-q', '-m', $msg, '--', 'loopster/TASKS.md', $relDest) + $bpath)).Code -eq 0 }
    if ($ok) { runner_commit_end }
    else { loop_log "could not commit the archive of $slug; the next start completes it (loopster/.state/runner-commit)" }
    loop_log "archived program $slug -> $relDest$(if ($deferred) { " (deferred: $deferred)" })"
}
# install_program <src> [<brief file>]: kit 4.2 (FEATURES 15.3): with a brief it becomes loopster/briefs/<slug>.md in
# the same start commit and its source snapshots are written; without it nothing changes.
function install_program {
    param([string]$Src, [string]$Brief = '')
    $slug = program_slug $Src
    $bpath = @(); if ($Brief -and [System.IO.File]::Exists($Brief)) { $bpath = @("loopster/briefs/$slug.md") }
    # kit 4.10: adoption's owner-queue line goes into the start commit (FEATURES 22.2)
    $opath = @(); if ($script:ADOPT_OQ) { $opath = @($script:LOOPSTER_OWNER_QUEUE) }; $script:ADOPT_OQ = ''
    runner_commit_begin "chore(loopster): start program $slug" (@('loopster/TASKS.md', 'loopster/PROGRESS.md') + $bpath + $opath)
    Copy-Item -LiteralPath $Src -Destination $script:TASKS_FILE -Force
    $bdest = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'briefs', "$slug.md")
    if ($bpath.Count) {
        [void][System.IO.Directory]::CreateDirectory([System.IO.Path]::Combine($script:LOOPSTER_DIR, 'briefs'))
        if ([System.IO.Path]::GetFullPath($Brief) -ne [System.IO.Path]::GetFullPath($bdest)) { Copy-Item -LiteralPath $Brief -Destination $bdest -Force }
    }
    $rules = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'RULES.md')
    $lines = @(Read-LoopLines $script:TASKS_FILE)
    if ([System.IO.File]::Exists($rules) -and [System.IO.File]::ReadAllText($rules).Contains('PROJECT-SPECIFICS-PENDING') -and
        -not @($lines | Where-Object { $_ -cmatch '^- \[[ x~]\] \*\*S000\*\*' }).Count) {
        $sb = [System.Text.StringBuilder]::new(); $done = $false
        foreach ($l in $lines) {
            if (-not $done -and $l -cmatch '^- \[ \] \*\*S') { [void]$sb.Append("$($script:S000_STEP)`n"); $done = $true }
            [void]$sb.Append("$l`n")
        }
        Write-LoopFile $script:TASKS_FILE $sb.ToString()
    }
    Copy-Item -LiteralPath $script:PROGRESS_TEMPLATE -Destination $script:PROGRESS_FILE -Force
    if (loop_commit "chore(loopster): start program $slug" (@('loopster/TASKS.md', 'loopster/PROGRESS.md') + $bpath + $opath)) { runner_commit_end }
    else { loop_log "could not commit the start of program $slug; the next start completes it (loopster/.state/runner-commit)" }
    if ($bpath.Count) { brief_snapshot $bdest }
    loop_log "started program $slug ($(unchecked_in $script:TASKS_FILE) steps)"
    return $true
}

# ---- program briefs (kit 4.2, FEATURES 15; lib.sh brief_of / brief_line_set / brief_snapshot) ----------------
# brief_of <tasks file>: the brief path its header's `Brief:` line names (relative to the repository), else ''.
function brief_of {
    param([string]$Path)
    foreach ($l in (Read-LoopLines $Path)) {
        if ($l.StartsWith('## ')) { break }
        if ($l -cmatch '^Brief: `([^`]+)`') { return $Matches[1] }
    }
    return ''
}
# brief_line_set <tasks file> <brief path>: the header's `Brief:` line, directly after `Spec / plan:`, else after the
# `# ` title line, else first; an existing `Brief:` line of the header is replaced.
function brief_line_set {
    param([string]$Path, [string]$Brief)
    $line = 'Brief: `' + $Brief + '` (compiled view; loopster/RULES.md, CLAUDE.md and the spec stay the source of truth)'
    $a = [System.Collections.Generic.List[string]]::new(); $hdr = $true; $spec = 0; $title = 0
    foreach ($l in (Read-LoopLines $Path)) {
        if ($hdr -and $l.StartsWith('## ')) { $hdr = $false }
        if ($hdr -and $l.StartsWith('Brief: `')) { continue }
        $a.Add($l)
        if ($hdr -and -not $spec -and $l.StartsWith('Spec / plan:')) { $spec = $a.Count }
        if ($hdr -and -not $title -and $l.StartsWith('# ')) { $title = $a.Count }
    }
    $at = if ($spec) { $spec } else { $title }
    $sb = [System.Text.StringBuilder]::new(); if (-not $at) { [void]$sb.Append("$line`n") }
    for ($i = 0; $i -lt $a.Count; $i++) { [void]$sb.Append("$($a[$i])`n"); if ($i + 1 -eq $at) { [void]$sb.Append("$line`n") } }
    Write-LoopFile $Path $sb.ToString()
}
# brief_snapshot <brief file>: the snapshots of its sources (loopster/.state/brief-snap/<slug>/); a failure only costs
# the old text of the stale report.
function brief_snapshot {
    param([string]$Path)
    $bp = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'brief.py')
    if (-not (Get-Python).Count -or -not [System.IO.File]::Exists($bp)) { return }
    try { [void](Invoke-Py $bp @('snapshot', $Path, '--repo', $script:REPO_ROOT)) } catch { }
}


# ---- detached processes and status facts (start.ps1, detach.ps1, runner.ps1) ---------------------
# ConvertTo-WinArgument <arg>: one element of a Windows command line, quoted so that CommandLineToArgvW and the
# MSVC runtime read it back unchanged (backslashes doubled only before a quote or the closing quote; an empty
# argument becomes ""). Used where an argument array must become one CommandLine string (CIM Win32_Process).
function ConvertTo-WinArgument {
    param([AllowEmptyString()][string]$Arg)
    if ($Arg.Length -and $Arg -notmatch '[\s"]') { return $Arg }
    $sb = [System.Text.StringBuilder]::new('"'); $n = 0
    foreach ($ch in $Arg.ToCharArray()) {
        if ($ch -eq [char]92) { $n++; continue }
        if ($ch -eq [char]34) { [void]$sb.Append([char]92, 2 * $n + 1).Append([char]34); $n = 0; continue }
        if ($n) { [void]$sb.Append([char]92, $n); $n = 0 }
        [void]$sb.Append($ch)
    }
    [void]$sb.Append([char]92, 2 * $n).Append([char]34)
    return $sb.ToString()
}
function Start-Detached {
    # Start-Detached <exe> <args[]> <log>: a process that outlives the runner (WINDOWS.md 3.1)
    param([string]$Exe, [string[]]$Arguments, [string]$Log)
    if ($IsWindows) {
        # the program name is parsed by CreateProcess (quotes only, no escapes): quote it when it has a space
        $cl = (@($(if ($Exe -match '\s') { "`"$Exe`"" } else { $Exe })) + @($Arguments | ForEach-Object { ConvertTo-WinArgument $_ })) -join ' '
        $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $cl; CurrentDirectory = $script:REPO_ROOT }
        return ($r.ReturnValue -eq 0)
    }
    $sh = 'exec "$@" </dev/null >>"$LOOPSTER_DETACH_LOG" 2>&1'
    $psi = [System.Diagnostics.ProcessStartInfo]::new('/bin/sh')
    $setsid = Get-Command setsid -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($setsid) { $psi.FileName = $setsid.Source; foreach ($x in '/bin/sh', '-c', $sh, 'sh') { $psi.ArgumentList.Add($x) } }
    else { foreach ($x in '-c', $sh, 'sh') { $psi.ArgumentList.Add($x) } }
    $psi.ArgumentList.Add($Exe); foreach ($x in $Arguments) { $psi.ArgumentList.Add($x) }
    $psi.Environment['LOOPSTER_DETACH_LOG'] = $Log
    $psi.UseShellExecute = $false; $psi.WorkingDirectory = $script:REPO_ROOT
    try { $p = [System.Diagnostics.Process]::Start($psi); $p.Dispose(); return $true } catch { return $false }
}

# current_wait: what the runner waits for, as lib.sh prints it ("<reason> until <t>", "usage limit until <t>",
# "environment fault (<kind>) until <t>"); '' when no runner is active or it is not waiting.
function current_wait {
    if (-not (loop_runner_active)) { return '' }
    $wf = [System.IO.Path]::Combine($script:STATE_DIR, 'wait')
    if ([System.IO.File]::Exists($wf)) {
        $wk = ''; $wu = ''; $wr = ''
        foreach ($l in (Read-LoopLines $wf)) {
            if ($l.StartsWith('kind=')) { $wk = $l.Substring(5) } elseif ($l.StartsWith('until=')) { $wu = $l.Substring(6) } elseif ($l.StartsWith('reason=')) { $wr = $l.Substring(7) }
        }
        if ($wk -and $wk -cne 'usage' -and $wk -cne 'env') {
            $what = if ($wr) { $wr } else { $wk }
            if ($wu -cnotmatch '^[0-9]+$' -or $wu -ceq '0') {
                if ($wk -ceq 'hold') { return "$what until released" }
                return "$what (no end time)"
            }
            $t = [DateTimeOffset]::FromUnixTimeSeconds([long]$wu).UtcDateTime.ToString('yyyy-MM-dd HH:mm', [System.Globalization.CultureInfo]::InvariantCulture)
            return "$what until $t UTC"
        }
    }
    $lines = @(Read-LoopLines $script:LOG_FILE)
    $w = ''
    foreach ($l in @($lines | Select-Object -Last 200)) {
        if ($l -cnotmatch '^\[[^\]]*\] (.*)$') { continue }
        $msg = $Matches[1]
        if ($msg -cmatch '^(--- iteration|step done:|=== (Loopster|loop) (start|end))') { $w = ''; continue }  # names: old (4.x log words read until 5.0)
        if ($msg -cmatch '^(account usage limit reached;|environment fault \().*waiting [0-9]+ min \(until ([^)]*)\)') {
            $u = $Matches[2]
            if ($msg.StartsWith('account')) { $w = "usage limit until $u" }
            else { $k = $msg.Substring('environment fault ('.Length); $k = ($k -split ':', 2)[0]; $w = "environment fault ($k) until $u" }
        }
    }
    return $w
}

# status_facts: the "key: value" lines of lib.sh status_facts (start.ps1 -Status, status.py): stop flag,
# autostart, deferred steps, waiting (only when waiting), owner-queue lines, interrupted (only when it applies).
function status_facts {
    if (stop_requested) { 'stop flag: set' } else { 'stop flag: not set' }
    $a = ''
    $as = if ($IsWindows) { [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'autostart.ps1') } else { [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'autostart.sh') }
    if ([System.IO.File]::Exists($as)) {
        $r = if ($as.EndsWith('.ps1')) { Invoke-Native ((Get-Process -Id $PID).Path) @('-NoProfile', '-NonInteractive', '-File', $as, 'status') } else { Invoke-Native 'bash' @($as, 'status') }
        $first = @("$($r.Out)" -split "`n")[0].TrimEnd("`r")
        if ($first.StartsWith('autostart: ')) { $a = $first.Substring(11) }
    }
    "autostart: $(if ($a) { $a } else { 'unknown' })"
    $ids = deferred_ids $script:TASKS_FILE
    $n = @("$ids" -split '\s+' | Where-Object { $_ }).Count
    "deferred: $n$(if ($ids) { " ($ids)" })"
    $w = current_wait
    if ($w) { "waiting: $w" }
    $q = $script:LOOPSTER_OWNER_QUEUE
    $mc = Read-ModelsConf ([System.IO.Path]::Combine($script:LOOPSTER_DIR, 'models.conf')) @('LOOPSTER_OWNER_QUEUE')
    if ($mc.Contains('LOOPSTER_OWNER_QUEUE')) { $q = $mc['LOOPSTER_OWNER_QUEUE'] }
    $k = @(Read-LoopLines ([System.IO.Path]::Combine($script:REPO_ROOT, $q)) | Where-Object { $_.StartsWith('- ') }).Count
    "owner queue: $k line(s)"
    $cur = [System.IO.Path]::Combine($script:STATE_DIR, 'current')
    if ([System.IO.File]::Exists($cur) -and [System.IO.File]::Exists($script:TASKS_FILE) -and -not (loop_runner_active)) {
        $prog = ''; $id = ''
        foreach ($l in (Read-LoopLines $cur)) { if ($l.StartsWith('program=')) { $prog = $l.Substring(8) } elseif ($l.StartsWith('step=')) { $id = $l.Substring(5) } }
        if ($prog -ceq (program_slug $script:TASKS_FILE)) { "interrupted: $id (resumes on the next start)" }
    }
}


# ---- queue, owner queue (shared by runner.ps1, watchdog.ps1, upgrade_helper.ps1) ----------------
# next_queued: full path of the first queued program (loopster/queue/*.md, by name), '' when none.
function next_queued {
    $q = @(Get-ChildItem -LiteralPath $script:QUEUE_DIR -Filter '*.md' -File -ErrorAction SilentlyContinue | Sort-Object { $_.Name } -Culture ([System.Globalization.CultureInfo]::InvariantCulture))
    if ($q.Count) { return $q[0].FullName }
    return ''
}

# owner_queue_add <line>: appends to the owner-queue file, created with its two-line header first.
function owner_queue_add {
    param([string]$Line)
    try {
        $f = [System.IO.Path]::Combine($script:REPO_ROOT, $script:LOOPSTER_OWNER_QUEUE)
        [void][System.IO.Directory]::CreateDirectory([System.IO.Path]::GetDirectoryName($f))
        if (-not [System.IO.File]::Exists($f)) { Write-LoopFile $f "# Owner queue`nItems Loopster could not settle. Loopster only appends; delete or edit lines once handled.`n" }
        Add-LoopText $f "$Line`n"
        return $true
    } catch { return $false }
}

# runner_name: loop-<basename>-<path hash>, the runner and scheduled-task name (WINDOWS.md 3.1, 3.7).
function runner_name {
    return "loopster-$((Split-Path -Leaf $script:REPO_ROOT) -replace '[^A-Za-z0-9_-]', '-' -replace '-*$', '')-$(path_hash $script:REPO_ROOT)"
}

# ---- Task Scheduler seam (WINDOWS.md 3.7) ------------------------------------------------------------
# Invoke-LoopTask get|register|unregister -Name <n> [-Spec <hashtable>]: every scheduled-task call of the kit.
# A task is described by a plain object: Name, Path ('\loopster\'), Description, Execute, Arguments,
# WorkingDirectory, Triggers (strings 'logon:<delay>' and 'repeat:<interval>', ISO 8601 durations).
# get returns that object or $null; register replaces the task; unregister removes it ($true when it was there).
# LOOPSTER_SCHTASKS_FAKE=<dir>: the tasks are JSON files <dir>/<name>.json instead (tests; any OS).
# -TaskPath: the 4.x folder $LOOPSTER_OLD_TASK_PATH is read and removed until 5.0 (autostart.ps1).
$script:LOOPSTER_TASK_PATH = '\loopster\'
$script:LOOPSTER_OLD_TASK_PATH = '\loop-kit\'  # names: old
function Invoke-LoopTask {
    param([Parameter(Mandatory)][ValidateSet('get', 'register', 'unregister')][string]$Op, [Parameter(Mandatory)][string]$Name,
        [hashtable]$Spec = @{}, [string]$TaskPath = '')
    if (-not $TaskPath) { $TaskPath = $script:LOOPSTER_TASK_PATH }
    $fake = $env:LOOPSTER_SCHTASKS_FAKE
    if ($fake) {
        $f = [System.IO.Path]::Combine($fake, "$Name.json")
        switch ($Op) {
            'get' {
                if (-not [System.IO.File]::Exists($f)) { return $null }
                $o = [System.IO.File]::ReadAllText($f) | ConvertFrom-Json
                $o.Triggers = @($o.Triggers)
                return $o
            }
            'register' {
                [void][System.IO.Directory]::CreateDirectory($fake)
                $o = [ordered]@{ Name = $Name; Path = $TaskPath }
                foreach ($k in 'Description', 'Execute', 'Arguments', 'WorkingDirectory') { $o[$k] = [string]$Spec[$k] }
                $o['Triggers'] = @($Spec['Triggers'])
                Write-LoopFile $f (($o | ConvertTo-Json -Depth 4) + "`n")
                return $true
            }
            'unregister' {
                if (-not [System.IO.File]::Exists($f)) { return $false }
                [System.IO.File]::Delete($f); return $true
            }
        }
    }
    if (-not $IsWindows) { throw 'Task Scheduler exists only on Windows (set LOOPSTER_SCHTASKS_FAKE to test)' }
    Import-Module ScheduledTasks -ErrorAction Stop
    $t = Get-ScheduledTask -TaskPath $TaskPath -TaskName $Name -ErrorAction SilentlyContinue
    switch ($Op) {
        'get' {
            if (-not $t) { return $null }
            $a = @($t.Actions)[0]
            $tr = foreach ($x in @($t.Triggers)) {
                if ($x.CimClass.CimClassName -eq 'MSFT_TaskLogonTrigger') { "logon:$($x.Delay)" }
                elseif ($x.Repetition -and $x.Repetition.Interval) { "repeat:$($x.Repetition.Interval)" }
                else { "other:$($x.CimClass.CimClassName)" }
            }
            return [pscustomobject]@{ Name = $t.TaskName; Path = $t.TaskPath; Description = [string]$t.Description; Execute = [string]$a.Execute
                Arguments = [string]$a.Arguments; WorkingDirectory = [string]$a.WorkingDirectory; Triggers = @($tr) }
        }
        'register' {
            $user = if ($env:USERDOMAIN) { "$($env:USERDOMAIN)\$($env:USERNAME)" } else { $env:USERNAME }
            $act = New-ScheduledTaskAction -Execute $Spec['Execute'] -Argument $Spec['Arguments'] -WorkingDirectory $Spec['WorkingDirectory']
            $trs = foreach ($x in @($Spec['Triggers'])) {
                $kind, $dur = $x -split ':', 2
                if ($kind -eq 'logon') { $g = New-ScheduledTaskTrigger -AtLogOn -User $user; $g.Delay = $dur; $g }
                elseif ($kind -eq 'repeat') {
                    New-ScheduledTaskTrigger -Once -At ([DateTime]::Now.AddMinutes(1)) -RepetitionInterval ([System.Xml.XmlConvert]::ToTimeSpan($dur))
                }
            }
            $set = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
            $pr = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
            [void](Register-ScheduledTask -TaskPath $TaskPath -TaskName $Name -Description $Spec['Description'] -Action $act -Trigger @($trs) -Settings $set -Principal $pr -Force -ErrorAction Stop)
            return $true
        }
        'unregister' {
            if (-not $t) { return $false }
            Unregister-ScheduledTask -TaskPath $TaskPath -TaskName $Name -Confirm:$false -ErrorAction Stop
            return $true
        }
    }
}

# ---- start environment (WINDOWS.md 3.1) --------------------------------------------------------------
# Write-StartEnv: loopster/.state/start-env = PATH and every loop setting of this environment (KEY=value lines;
# start.ps1, autostart.ps1 enable). runner.ps1 and watchdog.ps1 import it before dot-sourcing this file (a
# process started by CIM or Task Scheduler does not inherit the caller's environment). Nothing is evaluated.
function Write-StartEnv {
    [void][System.IO.Directory]::CreateDirectory($script:STATE_DIR)
    $sb = [System.Text.StringBuilder]::new()
    foreach ($k in @([Environment]::GetEnvironmentVariables().Keys | Sort-Object)) {
        if ($k -cnotmatch '^(PATH|Path|SOFT_LIMIT|ITERATION_TIMEOUT|PAUSE_SECONDS|MAX_ITERATIONS|STALL_LIMIT|LIMIT_.*|FABLE_FALLBACK_WAIT|ENV_BACKOFF_MAX|LOOPSTER_.*|CLAUDE_CONFIG_DIR|CLAUDE_CODE_GIT_BASH_PATH|PYTHONUTF8)$') { continue }
        if ($k -ceq 'LOOPSTER_DIR' -or $k -ceq 'LOOPSTER_FROM_WATCHDOG') { continue }
        $v = [Environment]::GetEnvironmentVariable($k)
        if ($v -match "[`r`n]") { continue }
        [void]$sb.Append("$k=$v`n")
    }
    Write-LoopFile ([System.IO.Path]::Combine($script:STATE_DIR, 'start-env')) $sb.ToString()
}

if (Get-Command Invoke-LoopsterEnvCompat -ErrorAction SilentlyContinue) {
    $aliasLog = if (Get-Variable -Name LOOPSTER_ALIAS_LOG -Scope Script -ErrorAction SilentlyContinue) { $script:LOOPSTER_ALIAS_LOG } else { '' }
    Invoke-LoopsterEnvCompat -Log $aliasLog -PythonOf { Get-LoopPython }
}
Initialize-LoopLib
