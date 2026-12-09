#Requires -Version 7.2
# Start loopster/runner.ps1 detached and hidden (kit 4.0): the counterpart of loopster/start.sh.
# Safe to call any time: does nothing when a runner is already active (it picks up queued programs by itself).
#
#   loopster/start.ps1             clear the stop flag, then start if not running
#   loopster/start.ps1 -Status     whether a runner is active, the active program/step and progress, the stop flag,
#                              autostart, deferred steps, the current wait, the owner-queue line count, an
#                              interrupted step, and how to watch the log
#   loopster/start.ps1 -Table      the full status table (loopster/status.py; further arguments go to status.py:
#                              --all-steps, --program SLUG, --build PREFIX, --json)
#   loopster/start.ps1 -Steps      the short view (loopster/status.py --steps)
#   loopster/start.ps1 -Controls   every control with its effective value and source (loopster/controls.py show)
#   loopster/start.ps1 -Undo ID [-Force] [--reason TEXT]
#                              undo a done step (loopster/controls.py request undo-step): revert its commits as one
#                              commit and queue it again; loopster/controls.py undo-plan --step ID shows the dry run
#   loopster/start.ps1 -Stop       set the stop flag: the runner finishes the current step, then exits (code 7); the
#                              flag stays set until a plain loopster/start.ps1 clears it
#   loopster/start.ps1 -Help       this text (an unknown argument without a mode is refused with exit 64)
# $env:LOOPSTER_FROM_WATCHDOG = '1': never clears the flag; starts nothing while it is set, nor while a kit upgrade
# is in progress (loopster/.state/upgrade-pending younger than 15 min).
#
# Windows: the runner is created through CIM Win32_Process.Create (not a child of this shell, so it outlives the
# terminal and the Claude Code session), hidden, with its output in loopster/.state/runner.out. A CIM child does not
# inherit this environment, so loopster/.state/start-env carries PATH and the loop settings (KEY=value lines).
# Linux/macOS (tests): setsid. ASCII only.
param(
    [switch]$Stop, [switch]$Status, [switch]$Table, [switch]$Steps, [switch]$Controls,
    [string]$Undo = '', [switch]$Force,
    [Parameter(ValueFromRemainingArguments)][string[]]$Rest = @()
)
Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'
$env:LOOPSTER_DIR = $PSScriptRoot
. ([System.IO.Path]::Combine($PSScriptRoot, 'lib.ps1'))
$script:LOOPSTER_LOG_QUIET = $true
$Rest = @($Rest | Where-Object { $null -ne $_ })
# -Help / --help / -h print the usage above. Without a mode, any leftover argument is refused (exit 64): an unknown
# option must never fall through to a start (a start replaces the runner).
if (@($Rest | Where-Object { $_ -in @('-h', '--help', '-Help', '/?') }).Count -gt 0) {
    Get-Content -LiteralPath $PSCommandPath -TotalCount 20 | Select-Object -Skip 1 | ForEach-Object { $_ -replace '^# ?', '' }
    exit 0
}
if ($Rest.Count -gt 0 -and -not ($Status -or $Table -or $Steps -or $Controls -or $Undo -or $Stop)) {
    [Console]::Error.WriteLine("loopster/start.ps1: unknown argument '$($Rest[0])' (see loopster/start.ps1 -Help)")
    exit 64
}
$script:SESSION = runner_name
$script:Pwsh = (Get-Process -Id $PID).Path

function conf_values {
    # Environment, then loopster/models.conf (as the runner reads them), for the given keys and defaults.
    param([System.Collections.Specialized.OrderedDictionary]$Defaults)
    $v = [ordered]@{}
    foreach ($k in $Defaults.Keys) { $e = [Environment]::GetEnvironmentVariable($k); $v[$k] = if ($e) { $e } else { $Defaults[$k] } }
    $mc = Read-ModelsConf ([System.IO.Path]::Combine($script:LOOPSTER_DIR, 'models.conf')) @($Defaults.Keys)
    foreach ($k in $mc.Keys) { $v[$k] = $mc[$k] }
    return $v
}
function is_uint { param([string]$V) return ($V -cmatch '^[0-9]+$') }

function turn_budget_line {
    $v = conf_values ([ordered]@{ LOOPSTER_TURN_BUDGET = '50'; LOOPSTER_MAX_CONTINUES = '4' })
    $b = if (is_uint $v.LOOPSTER_TURN_BUDGET) { [long]$v.LOOPSTER_TURN_BUDGET } else { 50 }
    $c = if (is_uint $v.LOOPSTER_MAX_CONTINUES) { $v.LOOPSTER_MAX_CONTINUES } else { '4' }
    if ($b -eq 0) { return 'turn budget: off' }
    return "turn budget: $b turns (max $c continues)"
}
function lean_worker_lines {
    $v = conf_values ([ordered]@{ LOOPSTER_WORKER_LEAN = '0'; LOOPSTER_WORKER_MCP = ''; LOOPSTER_WORKER_CLAUDEAI = '1'; LOOPSTER_WORKER_MEMORY = '1'
            LOOPSTER_WORKER_HOOKS = '1'; LOOPSTER_WORKER_PLUGINS_DROP = ''; LOOPSTER_TURN_BUDGET = '50' })
    # the controls overlay wins, as in the runner (`controls.py env`; 4.2 S015: the overlay was ignored)
    if ([System.IO.File]::Exists([System.IO.Path]::Combine($script:LOOPSTER_DIR, 'controls.py'))) {
        $r = Invoke-LoopPy 'controls.py' @('--loop-dir', $script:LOOPSTER_DIR, 'env')
        if ($r.Code -eq 0) {
            foreach ($line in ($r.Out -split "`r?`n")) {
                $k, $val = $line -split '=', 2
                if ($null -ne $val -and $v.Contains($k)) { $v[$k] = $val }
            }
        }
    }
    $b = if (is_uint $v.LOOPSTER_TURN_BUDGET) { [long]$v.LOOPSTER_TURN_BUDGET } else { 50 }
    if ($v.LOOPSTER_WORKER_LEAN -cne '1') { 'lean worker: off'; return }
    if (-not (Get-LoopPython).Count) { 'lean worker: off (needs python3)'; return }
    $onoff = { param($x) if ($x -ceq '0') { 'off' } else { 'on' } }
    $mcp = if ($v.LOOPSTER_WORKER_MCP) { $v.LOOPSTER_WORKER_MCP } else { 'none' }
    $drop = if ($v.LOOPSTER_WORKER_PLUGINS_DROP) { $v.LOOPSTER_WORKER_PLUGINS_DROP } else { 'none' }
    "lean worker: on (mcp: $mcp; claude.ai: $(& $onoff $v.LOOPSTER_WORKER_CLAUDEAI); memory: $(& $onoff $v.LOOPSTER_WORKER_MEMORY); hooks: $(& $onoff $v.LOOPSTER_WORKER_HOOKS); plugins dropped: $drop)"
    if ($v.LOOPSTER_WORKER_HOOKS -ceq '0' -and $b -gt 0) {
        'plugin hooks: kept (the turn budget needs hooks); drop the plugin with LOOPSTER_WORKER_PLUGINS_DROP to remove its hook'
    }
}
function rung_trial_line {
    $v = conf_values ([ordered]@{ LOOPSTER_RUNG_TRIAL = 'off'; LOOPSTER_RUNG_TRIAL_FLOOR = 'sonnet-medium' })
    if ($v.LOOPSTER_RUNG_TRIAL -cne 'alternate' -and $v.LOOPSTER_RUNG_TRIAL -cne 'all') { return 'rung trial: off' }
    $tl = @(Read-LoopLines ([System.IO.Path]::Combine($script:STATE_DIR, 'trial')))
    $arms = { param($a) @($tl | Where-Object { @($_ -split '\s+')[2] -ceq $a }).Count }
    $floor = if ($v.LOOPSTER_RUNG_TRIAL_FLOOR) { $v.LOOPSTER_RUNG_TRIAL_FLOOR } else { 'sonnet-medium' }
    return "rung trial: $($v.LOOPSTER_RUNG_TRIAL) (floor $floor; $(& $arms 'shifted') shifted, $(& $arms 'control') control so far)"
}
function Invoke-LoopPy {
    param([string]$Script, [string[]]$Arguments)
    $py = Get-LoopPython
    if (-not $py.Count) { return [pscustomobject]@{ Code = 127; Out = ''; Err = 'python not found' } }
    return (Invoke-Native $py[0] (@($py | Select-Object -Skip 1) + @('-B', [System.IO.Path]::Combine($script:LOOPSTER_DIR, $Script)) + $Arguments) -WorkingDirectory $script:REPO_ROOT)
}

function show_status {
    $active = loop_runner_active
    if ($active) { 'runner: active' } else { 'runner: not running' }
    # 4.11 health (HEALTH.md § 3): one line for a runner that stopped unexpectedly, one for a very busy machine
    if ((Get-LoopPython).Count -and [System.IO.File]::Exists([System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'health.py'))) {
        $r = Invoke-LoopPy ([System.IO.Path]::Combine('engine', 'health.py')) @('status', '--loop', $script:LOOPSTER_DIR)
        if ($r.Code -eq 0) { foreach ($l in ("$($r.Out)" -split "`n")) { $l = $l.TrimEnd("`r"); if ($l) { $l } } }
    }
    status_facts
    if ((Get-LoopPython).Count -and [System.IO.File]::Exists([System.IO.Path]::Combine($script:LOOPSTER_DIR, 'status.py'))) {
        $r = Invoke-LoopPy 'status.py' @('--loop', $script:LOOPSTER_DIR, '--facts')
        if ($r.Code -eq 0) { foreach ($l in ("$($r.Out)" -split "`n")) { $l = $l.TrimEnd("`r"); if ($l) { $l } } }
    }
    turn_budget_line
    lean_worker_lines
    rung_trial_line
    if ([System.IO.File]::Exists($script:TASKS_FILE)) {
        $next = ''
        foreach ($l in (Read-LoopLines $script:TASKS_FILE)) { if ($l -cmatch '^- \[ \]') { if ($l -cmatch '\*\*(S[0-9a-z]*)\*\*') { $next = $Matches[1] }; break } }
        "program: $(program_slug $script:TASKS_FILE) $([char]0x2014) $(unchecked_in $script:TASKS_FILE) unchecked step(s); next: $next"
        "progress: $(progress_of $script:TASKS_FILE)"
        $cur = [System.IO.Path]::Combine($script:STATE_DIR, 'current')
        if ([System.IO.File]::Exists($cur) -and $active) {
            $c = @{}
            foreach ($l in (Read-LoopLines $cur)) { if ($l -cmatch '^([a-z_]+)=(.*)$') { $c[$Matches[1]] = $Matches[2] } }
            $st = 0L; [void][long]::TryParse("$($c['started'])", [ref]$st)
            $min = [Math]::Floor(([DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - $st) / 60)
            "current: $($c['step']) on $($c['rung']), attempt $($c['attempt']), started $min min ago"
        }
    }
    else { 'program: none active' }
    "queued: $(@(Get-ChildItem -LiteralPath $script:QUEUE_DIR -Filter '*.md' -File -ErrorAction SilentlyContinue).Count)"
    if ($active) { "watch: Get-Content -Wait -Tail 40 '$([System.Management.Automation.Language.CodeGeneration]::EscapeSingleQuotedStringContent($script:LOG_FILE))'" }
    "log: $($script:LOG_FILE)"
    if ((Get-LoopPython).Count -and [System.IO.File]::Exists([System.IO.Path]::Combine($script:LOOPSTER_DIR, 'status.py'))) {
        "table: python3 loopster/status.py   (time, tokens, pace, per model $([char]0x00B7) effort)"
    }
}
function Write-Lines { param($Lines) foreach ($l in @($Lines)) { [Console]::Out.WriteLine($l) } }

function exec_py {
    param([string]$Script, [string[]]$Arguments)
    $py = Get-LoopPython
    if (-not $py.Count) { [Console]::Error.WriteLine('python not found (set LOOPSTER_PYTHON)'); exit 127 }
    & $py[0] @(@($py | Select-Object -Skip 1) + @('-B', [System.IO.Path]::Combine($script:LOOPSTER_DIR, $Script)) + $Arguments)
    exit $LASTEXITCODE
}

if ($Status) { Write-Lines (show_status); exit 0 }
if ($Table) { exec_py 'status.py' $Rest }
if ($Steps) { exec_py 'status.py' (@('--steps') + $Rest) }
if ($Controls) { exec_py 'controls.py' (@('--loop-dir', $script:LOOPSTER_DIR, 'show') + $Rest) }
if ($Undo) {
    $ua = @('--loop-dir', $script:LOOPSTER_DIR, 'request', 'undo-step', '--step', $Undo)
    if ($Force) { $ua += '--force' }
    exec_py 'controls.py' ($ua + $Rest)
}
if ($Stop) {
    try { stop_flag_set } catch { [Console]::Error.WriteLine("could not create the stop flag $($script:STOP_FILE)"); exit 1 }
    if (loop_runner_active) { 'stop requested: the runner stops after the current step; it stays stopped until loopster/start.ps1' }
    else {
        'stop flag set: no runner active; the watchdog will not start one until loopster/start.ps1'
        if ([System.IO.File]::Exists($script:ALIVE_FILE)) {   # HEALTH.md § 1: the owner has just asked for "stopped"
            "the unexpected stop at $(alive_seen $script:ALIVE_FILE) is cleared: the runner stays stopped, as you asked"
            Remove-Item -LiteralPath $script:ALIVE_FILE -Force -ErrorAction SilentlyContinue
        }
    }
    exit 0
}

# Start lock (loopster/.state/start.lock): two starts at once must not both see no runner. The flag is re-checked
# under it.
if (-not (start_lock 30)) { [Console]::Error.WriteLine("another loopster/start.ps1 or install.ps1 holds $($script:START_LOCK) $([char]0x2014) try again"); exit 1 }
try {
    if ($env:LOOPSTER_FROM_WATCHDOG -eq '1') {
        if (stop_requested) { 'stop flag set: not starting (loopster/start.ps1 clears it)'; exit 0 }
        if (upgrade_pending_fresh) { 'kit upgrade in progress (loopster/.state/upgrade-pending): not starting'; exit 0 }
    }
    else {
        [void](upgrade_pending_fresh)   # removes a stale one (the helper died); a fresh one stays
        stop_flag_clear
    }
    if (loop_runner_active) {
        "Loopster already running $([char]0x2014) queued programs will be picked up automatically."
        Write-Lines (show_status)
        exit 0
    }

    # loopster/.state/start-env: PATH and every loop setting of this environment (KEY=value; runner.ps1 imports it).
    Write-StartEnv

    $runner = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'runner.ps1')
    $out = [System.IO.Path]::Combine($script:STATE_DIR, 'runner.out')
    $started = $false
    if ($IsWindows) {
        # single-quoted PowerShell literals: EscapeSingleQuotedStringContent also doubles the typographic quotes
        # (U+2018..U+201B) that PowerShell accepts as single quotes, so no path can end the literal early
        $q = { param($s) [System.Management.Automation.Language.CodeGeneration]::EscapeSingleQuotedStringContent($s) }
        $cmd = "& '$(& $q $runner)' -StartEnv *>> '$(& $q $out)'"
        $enc = [Convert]::ToBase64String([System.Text.Encoding]::Unicode.GetBytes($cmd))
        $cl = "`"$($script:Pwsh)`" -NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -EncodedCommand $enc"
        try {
            $si = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ ShowWindow = [uint16]0 }
            $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $cl; CurrentDirectory = $script:REPO_ROOT; ProcessStartupInformation = $si } -ErrorAction Stop
            $started = ($r.ReturnValue -eq 0)
        } catch { $started = $false }
        if (-not $started) {
            [Console]::Error.WriteLine('warning: CIM process creation failed; starting the runner with Start-Process (closing this session may stop it)')
            Start-Process -FilePath $script:Pwsh -WindowStyle Hidden -WorkingDirectory $script:REPO_ROOT -ArgumentList @('-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-EncodedCommand', $enc)
            $started = $true
        }
    }
    else {
        $started = Start-Detached $script:Pwsh @('-NoProfile', '-NonInteractive', '-File', $runner, '-StartEnv') $out
    }
}
finally { start_unlock }

for ($i = 0; $i -lt 20; $i++) { if (loop_runner_active) { break }; Start-Sleep -Milliseconds 500 }
if (loop_runner_active) { 'Loopster started.' }
else { [Console]::Error.WriteLine("Loopster did not start $([char]0x2014) see $($script:LOG_FILE) and $out"); exit 1 }
Write-Lines (show_status)
