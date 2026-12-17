#Requires -Version 7.2
# Autonomous loop, PowerShell runner (kit 4.0): one fresh `claude -p` worker session per step of
# loopster/TASKS.md. The counterpart of loopster/runner.sh: same iteration order, same log lines (WINDOWS.md 4.2), same
# loopster/.state files (4.5), the same metrics.py and controls.py calls, same exit codes (1 error, 3
# MAX_ITERATIONS, 5 lock held, 7 stop).
#
# Each iteration runs loopster/PROMPT.md in a fresh session for exactly one step. The prompt goes to the worker on
# stdin (WINDOWS.md 3.6); stdout (stream-json) is copied byte for byte into a temp file, stderr appended after
# exit (3.4). A worker that passes SOFT_LIMIT (15m) is not killed: the runner logs it and waits. Only a hung
# session is killed, at the safety cap ITERATION_TIMEOUT (60m): the whole process tree (a Job Object on Windows,
# 3.3), rc 124. Every finished step logs a "step done:" line; every attempt is one line in loopster/metrics.jsonl.
# When the active program has no unchecked step left it is archived to loopster/archive/ and the next program
# waiting in loopster/queue/ starts. Graceful stop: the stop flag <git dir>/loop-stop (3.5), checked between
# attempts. While the runner holds the loop lock, `git push` is disabled for every remote.
#
# Usage: pwsh -NoProfile -File loopster/runner.ps1   (normally started hidden by loopster/start.ps1)
# Tunables (env, as runner.sh): SOFT_LIMIT, ITERATION_TIMEOUT, MAX_ITERATIONS, STALL_LIMIT, PAUSE_SECONDS,
# LIMIT_FALLBACK_WAIT, LIMIT_MAX_WAITS, FABLE_FALLBACK_WAIT, ENV_BACKOFF_MAX, LOOPSTER_MIN_FREE_MB, SIGNIN_CHECK; Windows only:
# LOOPSTER_PROMPT_STDIN=0 passes the prompt as an argument instead of stdin. Model ladder settings: loopster/models.conf
# (read as data, never run).
#
# WARNING: workers run with --dangerously-skip-permissions: every tool call runs without asking.
# ASCII only. Values read from loop files are data, never code (no Invoke-Expression).
#
# -StartEnv: set by start.ps1 only. A runner started through CIM does not inherit the caller's environment, so
# it imports loopster/.state/start-env (written by start.ps1, WINDOWS.md 3.1). A runner started by hand keeps its
# own environment, as `bash loopster/runner.sh` does (S025: the file stays behind after every start).
# -ParWorker w<n> -ParOut <file>: set by the runner itself in parallel mode (kit 4.1, FEATURES 5.6): this process is
# one parallel worker's host (the twin of runner.sh's background subshell): it runs the attempt described by
# loopster/.state/workers/w<n> in its worktree, writes the exit status to w<n>.rc and exits. It never takes the lock.
param([switch]$StartEnv, [string]$ParWorker = '', [string]$ParOut = '')

Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'

# loopster/.state/start-env: KEY=value lines; nothing is evaluated.
$startEnvFile = [System.IO.Path]::Combine($PSScriptRoot, '.state', 'start-env')
if ($StartEnv -and [System.IO.File]::Exists($startEnvFile)) {
    foreach ($l in [System.IO.File]::ReadAllLines($startEnvFile)) {
        if ($l -cmatch '^([A-Za-z_][A-Za-z0-9_]*)=(.*)$') { [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2]) }
    }
}
# A runner started from inside a worker session (the self-tests start runners) must not hand that worker's own
# per-step variables to its workers (4.12 S015a). Dropped under both names before lib.ps1 maps old LOOP_* names and
# before any setting is read; settings an owner sets for a runner (LOOPSTER_TURN_BUDGET, LOOPSTER_GUARD_REPEATS …) stay.
foreach ($v in 'BRIEF_FILE', 'BRIEF_TOPIC', 'GUARD_STATE', 'TURN_STATE', 'STEP_ID', 'TESTS_LEVEL', 'FROM_WATCHDOG', 'PARALLEL_WORKER', 'WORKTREE', 'HEAVY_JOB') {
    Remove-Item -LiteralPath "Env:LOOPSTER_$v", "Env:LOOP_$v" -ErrorAction SilentlyContinue   # removed: [Environment]::SetEnvironmentVariable(k, $null) leaves an empty one on Linux
}
$env:LOOPSTER_DIR = $PSScriptRoot
$script:LOOPSTER_ALIAS_LOG = [System.IO.Path]::Combine($PSScriptRoot, 'loopster.log')   # old-name notices (RENAME 5) go to the log
. ([System.IO.Path]::Combine($PSScriptRoot, 'lib.ps1'))

function envv { param([string]$Name, [string]$Default = '') $v = [Environment]::GetEnvironmentVariable($Name); if ($v) { return $v }; return $Default }
function Set-Ctl { param([string]$Name, [AllowEmptyString()][string]$Value) Set-Variable -Name $Name -Value $Value -Scope Script }
function Get-Ctl { param([string]$Name) return [string](Get-Variable -Name $Name -Scope Script -ValueOnly) }
function int_of { param([AllowEmptyString()][string]$V, [long]$Default = 0) $n = 0L; if ([long]::TryParse("$V".Trim(), [ref]$n)) { return $n }; return $Default }
function now_s { return [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() }

# Controls (kit 3.7, CONTROLS 1.1): catalogue keys set in the start environment, written to .state/env-defaults
# once the loop lock is held, so `controls.py env` layers env < models.conf < overlay.
$script:START_ENV_LINES = ''
foreach ($k in @([Environment]::GetEnvironmentVariables().Keys | Sort-Object)) {
    if ($k -cnotmatch '^(SOFT_LIMIT|ITERATION_TIMEOUT|PAUSE_SECONDS|MAX_ITERATIONS|STALL_LIMIT|LIMIT_.*|FABLE_FALLBACK_WAIT|ENV_BACKOFF_MAX|LOOPSTER_.*)$') { continue }
    $v = [Environment]::GetEnvironmentVariable($k)
    if (-not $v -and $k -cne 'LOOPSTER_RUNG_TRIAL_PIN_RE') { continue }
    $script:START_ENV_LINES += "$k=$($v -replace "`r?`n", ' ')`n"
}

$runnerDefaults = [ordered]@{
    SOFT_LIMIT = '15m'; ITERATION_TIMEOUT = '60m'; PAUSE_SECONDS = '2'; STALL_LIMIT = '3'; MAX_ITERATIONS = '0'
    LIMIT_FALLBACK_WAIT = '30m'; LIMIT_MAX_WAITS = '0'; FABLE_FALLBACK_WAIT = '5h'; ENV_BACKOFF_MAX = '30m'; LOOPSTER_MIN_FREE_MB = '2048'
    LOOPSTER_LADDER = 'haiku-low sonnet-medium sonnet-high sonnet-xhigh opus-medium opus-high opus-xhigh fable-high'
    LOOPSTER_DEFAULT_RUNG = 'opus-medium'; LOOPSTER_FLOOR_RUNG = ''; LOOPSTER_ESCALATE = '1'; LOOPSTER_FABLE_FALLBACK = 'opus-xhigh'; LOOPSTER_MODEL_SELECTION = '1'
    LOOPSTER_RUN_WINDOWS = ''; LOOPSTER_RUN_TZ = ''; LOOPSTER_DIAGNOSE = '1'
    LOOPSTER_PROGRAM_TOKEN_BUDGET = '0'; LOOPSTER_PROGRAM_COST_BUDGET = '0'; LOOPSTER_DAY_TOKEN_CAP = '0'; LOOPSTER_DAY_COST_CAP = '0'
    LOOPSTER_GUARD_WEEKLY = '0'; LOOPSTER_GUARD_5H = '0'; LOOPSTER_GUARD_MAX_AGE = '30m'
    LOOPSTER_RELATIVE_CAP = '0'; LOOPSTER_RELATIVE_CAP_FLOOR = '20m'; LOOPSTER_STEP_TOKEN_CAP = '0'; LOOPSTER_PARALLEL = 'auto'; LOOPSTER_WORKTREE_KEEP = '0'
    LOOPSTER_LIMIT_FALLBACK = ''; LOOPSTER_LIMIT_FALLBACK_MAX_RUNG = 'sonnet-high'; LOOPSTER_AGENT_PRICES = ''; LOOPSTER_ACCOUNTS = ''
    LOOPSTER_NOTIFY = 'off'
    # Full-test time limit (kit 4.12.1, FULL-TEST-CAP.md): the safety cap of an attempt whose tests level is full; empty = ITERATION_TIMEOUT.
    LOOPSTER_FULL_TEST_TIMEOUT = ''
    # Blocked steps and skip-ahead (kit 4.2, FEATURES 14.2-14.5): 0 = off, the 4.1 waits and step order.
    LOOPSTER_BLOCK_AFTER = '5m'
    # Step work view (kit 4.5, OWNER-UX 6f): each attempt's stream kept under loopster/.state/activity/ (engine/activity.py).
    LOOPSTER_ACTIVITY_MAX_MB = '20'; LOOPSTER_ACTIVITY_KEEP_DAYS = '30'; LOOPSTER_LIVE_PARTIAL = 'off'
    # Stage gates (kit 4.7, OWNER-UX 6): what the loop does while a stage's questions are open, and for how long.
    LOOPSTER_GATE_STRATEGY = 'wait-then-default'; LOOPSTER_GATE_TIMEOUT = '12h'
    # Learned pitfalls (kit 4.7, FEATURES 18.1): the miner after each attempt; the proposer's review prompt line.
    LOOPSTER_PITFALLS = 'on'; LOOPSTER_PITFALLS_PROPOSE = '0'
    # In-session loop guard (kit 4.7, FEATURES 18.2): a worker hook beside the turn budget (LOOPSTER_GUARD=0: none).
    LOOPSTER_GUARD = '1'; LOOPSTER_GUARD_REPEATS = '3'; LOOPSTER_GUARD_NUDGES = '1'; LOOPSTER_GUARD_STOP = 'off'
    # Vendor-neutral mapping (kit 4.8, FEATURES 21.4): where a retry goes when tiers.conf lists other vendors.
    LOOPSTER_VENDOR_POLICY = 'same-vendor-first'
    # Rung trial across vendors (kit 4.8, FEATURES 21.5): 1 = the shifted arm runs on the tier's other-vendor candidate.
    LOOPSTER_RUNG_TRIAL_VENDORS = '0'
    # Adopting older projects (kit 4.10, FEATURES 22.4): off = no adopt.py call at a program start (4.9 behaviour).
    LOOPSTER_ADOPT = 'on'
}
# runner.sh takes the ladder keys from its own defaults (not the environment) before models.conf.
$ladderKeys = 'LOOPSTER_LADDER', 'LOOPSTER_DEFAULT_RUNG', 'LOOPSTER_FLOOR_RUNG', 'LOOPSTER_ESCALATE', 'LOOPSTER_FABLE_FALLBACK', 'LOOPSTER_MODEL_SELECTION'
foreach ($k in $runnerDefaults.Keys) {
    if ($ladderKeys -ccontains $k) { Set-Ctl $k $runnerDefaults[$k] } else { Set-Ctl $k (envv $k $runnerDefaults[$k]) }
}
$script:TOKEN_CAP_EVERY = envv 'LOOPSTER_TOKEN_CAP_EVERY' '30'
$script:RUNNER_KEYS = @($runnerDefaults.Keys)
$script:TIER = ''; $script:TIER_TAG = ''; $script:VENDOR_DEFER = ''; $script:TIERS_OTHER = $false; $script:PINNED_LOGGED = $false   # kit 4.8 (21.4)
$script:TRIAL_PIN_RE_DEFAULT = '(^|[^a-z])(recon|plan|design|expand|review|audit|verif|record|release|migrat|secur|secret|credential|auth|permission|crypt|diagnos)'
$pin = [Environment]::GetEnvironmentVariable('LOOPSTER_RUNG_TRIAL_PIN_RE')
$workerDefaults = [ordered]@{
    LOOPSTER_WORKER_LEAN = (envv 'LOOPSTER_WORKER_LEAN' '0'); LOOPSTER_WORKER_MCP = (envv 'LOOPSTER_WORKER_MCP' ''); LOOPSTER_WORKER_CLAUDEAI = (envv 'LOOPSTER_WORKER_CLAUDEAI' '1')
    LOOPSTER_WORKER_MEMORY = (envv 'LOOPSTER_WORKER_MEMORY' '1'); LOOPSTER_WORKER_HOOKS = (envv 'LOOPSTER_WORKER_HOOKS' '1'); LOOPSTER_WORKER_PLUGINS_DROP = (envv 'LOOPSTER_WORKER_PLUGINS_DROP' '')
    LOOPSTER_TURN_BUDGET = (envv 'LOOPSTER_TURN_BUDGET' '50'); LOOPSTER_MAX_CONTINUES = (envv 'LOOPSTER_MAX_CONTINUES' '4'); LOOPSTER_RUNG_TRIAL = (envv 'LOOPSTER_RUNG_TRIAL' 'off')
    LOOPSTER_RUNG_TRIAL_FLOOR = (envv 'LOOPSTER_RUNG_TRIAL_FLOOR' 'sonnet-medium')
    LOOPSTER_RUNG_TRIAL_PIN_RE = $(if ($null -ne $pin) { $pin } else { $script:TRIAL_PIN_RE_DEFAULT })
    LOOPSTER_SANDBOX = (envv 'LOOPSTER_SANDBOX' 'off'); LOOPSTER_VERIFY = (envv 'LOOPSTER_VERIFY' 'off')
    LOOPSTER_BRIEF = (envv 'LOOPSTER_BRIEF' '1'); LOOPSTER_KNOWLEDGE = (envv 'LOOPSTER_KNOWLEDGE' '1')
    LOOPSTER_TESTS = (envv 'LOOPSTER_TESTS' 'smart'); LOOPSTER_TESTS_AT_REVIEW = (envv 'LOOPSTER_TESTS_AT_REVIEW' 'full')
}
$script:WORKER_KEYS = @($workerDefaults.Keys)
$script:CONTROL_KEYS = @($script:RUNNER_KEYS + $script:WORKER_KEYS)
# CONTROL_BASE: kit default < environment, the fallback when controls.py env fails (models.conf read on top).
$script:CONTROL_BASE = [ordered]@{}
foreach ($k in $workerDefaults.Keys) { $script:CONTROL_BASE[$k] = $workerDefaults[$k]; Set-Ctl $k $workerDefaults[$k] }
foreach ($k in $script:RUNNER_KEYS) { $script:CONTROL_BASE[$k] = (Get-Ctl $k) -replace "`r?`n", ' ' }
$script:MODELS_CONF = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'models.conf')
$mc = Read-ModelsConf $script:MODELS_CONF $script:CONTROL_KEYS
foreach ($k in $mc.Keys) { Set-Ctl $k $mc[$k] }

$script:RESUME_PROMPT = 'The model running this Loopster step hit its usage limit part-way through. Continue the SAME step from where it stopped, following the Loopster worker contract you were given at the start of this session (loopster/PROMPT.md): finish the step, verify it, tick it, append the PROGRESS entry, commit, and print the marker on its own line.'
$script:CURRENT_FILE = [System.IO.Path]::Combine($script:STATE_DIR, 'current')
$script:ATTEMPTS_FILE = [System.IO.Path]::Combine($script:STATE_DIR, 'attempts')
$script:RESUME_NOTE = [System.IO.Path]::Combine($script:STATE_DIR, 'resume-note')
$script:KILL_FILE = [System.IO.Path]::Combine($script:STATE_DIR, 'owner_kill')
$script:KILL_REASON_FILE = [System.IO.Path]::Combine($script:STATE_DIR, 'kill-reason')
# Parallel steps (kit 4.1, FEATURES 5.6-5.7): a parallel worker's host process (-ParWorker) points these at its own
# files (loopster/.state/workers/w<n>...), its worktree, prompt tail, environment and log suffix; the serial path keeps
# the 3.x files and adds nothing.
$script:TURN_STATE = [System.IO.Path]::Combine($script:STATE_DIR, 'turn-budget')
$script:GUARD_STATE = [System.IO.Path]::Combine($script:STATE_DIR, 'guard.json')   # loop guard (FEATURES 18.2)
$script:GUARD_OFF_LOGGED = ''; $script:GUARD_SEEN = ''
$script:WSFX = ''; $script:PAR_PROMPT = ''; $script:PAR_ENV = [ordered]@{}; $script:WORKDIR = ''
$script:WORKERS_DIR = [System.IO.Path]::Combine($script:STATE_DIR, 'workers')
$script:PAR_WIDS = [System.Collections.Generic.List[string]]::new(); $script:PAR_PROCS = @{}; $script:PAR_OUTS = @{}; $script:PAR_HOLD_UNTIL = 0L
$script:SELF = $PSCommandPath

function die { param([string]$Message) loop_log "ERROR: $Message"; $script:ALIVE_RC = 1; exit 1 }

# ---- small helpers -----------------------------------------------------------------------------
function to_seconds {
    param([string]$V)
    if ("$V".Trim() -cmatch '^([0-9]+)([dhms]?)$') {
        $n = [long]$Matches[1]
        switch ($Matches[2]) { 'd' { return $n * 86400 } 'h' { return $n * 3600 } 'm' { return $n * 60 } default { return $n } }
    }
    return 0
}
function head_sha { $r = Invoke-Git @('rev-parse', 'HEAD'); if ($r.Code -eq 0) { return $r.Out.Trim() }; return 'none' }
# kv <key> <file>: the last value of key=... in the file ('' when none).
function kv {
    param([string]$Key, [string]$Path)
    $v = ''
    foreach ($l in (Read-LoopLines $Path)) { if ($l.StartsWith("$Key=")) { $v = $l.Substring($Key.Length + 1) } }
    return $v
}
function first_unchecked_id {
    foreach ($l in (Read-LoopLines $script:TASKS_FILE)) {
        if ($l -cmatch '^- \[ \]') { if ($l -cmatch '\*\*(S[0-9a-z]*)\*\*') { return $Matches[1] }; return '' }
    }
    return ''
}
function step_line_is {
    # step_line_is <id> <box regex>: a TASKS.md line `- [<box>] **<id>**` exists.
    param([string]$Id, [string]$Box)
    $re = '^- \[' + $Box + '\] \*\*' + [regex]::Escape($Id) + '\*\*'
    foreach ($l in (Read-LoopLines $script:TASKS_FILE)) { if ($l -cmatch $re) { return $true } }
    return $false
}

# ---- claude (WINDOWS.md 3.6) ---------------------------------------------------------------------
# Resolve-ClaudeCommand: the command as an array (exe, args...), never through cmd.exe; empty when not found.
# LOOPSTER_CLAUDE_BIN (a path or a name) -> claude.exe -> the npm shim (claude.cmd / claude.ps1) as node + cli.js.
# A .py names a test stub (run with Python), a .ps1 that is not an npm shim runs with pwsh -File.
function Resolve-ClaudeCommand {
    $bin = loop_config_get 'LOOPSTER_CLAUDE_BIN' 'claude'
    $path = $null
    if ($bin -and [System.IO.File]::Exists($bin)) { $path = [System.IO.Path]::GetFullPath($bin) }
    else {
        $names = if ($IsWindows -and $bin -eq 'claude') { @('claude.exe', 'claude.cmd', 'claude.ps1') } else { @($bin) }
        foreach ($n in $names) {
            $c = @(Get-Command $n -CommandType Application, ExternalScript -ErrorAction SilentlyContinue)
            if ($c.Count) { $path = $c[0].Source; break }
        }
    }
    if (-not $path) { return , @() }
    $ext = [System.IO.Path]::GetExtension($path).ToLowerInvariant()
    if ($ext -eq '.py') { $py = Get-Python; if (-not $py.Count) { return , @() }; return , @($py + @($path)) }
    if ($ext -in '.cmd', '.bat', '.ps1') {
        $dir = Split-Path -Parent $path
        $cli = [System.IO.Path]::Combine($dir, 'node_modules', '@anthropic-ai', 'claude-code', 'cli.js')
        if ([System.IO.File]::Exists($cli)) {
            $node = [System.IO.Path]::Combine($dir, 'node.exe')
            if (-not [System.IO.File]::Exists($node)) {
                $nc = @(Get-Command node -CommandType Application -ErrorAction SilentlyContinue)
                if (-not $nc.Count) { return , @() }
                $node = $nc[0].Source
            }
            return , @($node, $cli)
        }
        if ($ext -eq '.ps1') { return , @((Get-Process -Id $PID).Path, '-NoProfile', '-NonInteractive', '-File', $path) }
        return , @()   # a .cmd/.bat that is not the npm shim: never through cmd.exe
    }
    return , @($path)
}
# Git Bash for Claude Code on Windows when bash.exe is not on PATH (WINDOWS.md 3.6).
function Find-GitBash {
    if (-not $IsWindows -or $env:CLAUDE_CODE_GIT_BASH_PATH) { return '' }
    if (@(Get-Command bash.exe -CommandType Application -ErrorAction SilentlyContinue).Count) { return '' }
    $g = @(Get-Command git.exe -CommandType Application -ErrorAction SilentlyContinue)
    if (-not $g.Count) { return '' }
    $d = Split-Path -Parent $g[0].Source
    foreach ($c in @((Join-Path $d '..\bin\bash.exe'), (Join-Path $d 'bash.exe'), (Join-Path $d '..\usr\bin\bash.exe'))) {
        if ([System.IO.File]::Exists($c)) { return [System.IO.Path]::GetFullPath($c) }
    }
    return ''
}

# ---- preflight -----------------------------------------------------------------------------------
$script:CLAUDE_BIN = loop_config_get 'LOOPSTER_CLAUDE_BIN' 'claude'
$script:CLAUDE_CMD = Resolve-ClaudeCommand
if (-not $script:CLAUDE_CMD.Count) { die "$($script:CLAUDE_BIN) not found on PATH" }
if (-not @(Get-Command git -CommandType Application -ErrorAction SilentlyContinue).Count) { die 'git not found on PATH' }
if (-not [System.IO.File]::Exists($script:PROMPT_FILE)) { die "missing $($script:PROMPT_FILE)" }
Set-Location -LiteralPath $script:REPO_ROOT
[void][System.IO.Directory]::CreateDirectory($script:QUEUE_DIR)
[void][System.IO.Directory]::CreateDirectory($script:STATE_DIR)
$script:ALIVE_LOG_MTIME = file_mtime $script:LOG_FILE   # before this run writes the log: "last seen" of a left marker
$script:ALIVE_RC = $null; $script:ALIVE_ERR = $false
if (-not [System.IO.File]::Exists($script:LOG_FILE)) { [System.IO.File]::WriteAllBytes($script:LOG_FILE, [byte[]]@()) }
$script:HAVE_PY = [bool]((Get-Python).Count -and [System.IO.File]::Exists([System.IO.Path]::Combine($script:LOOPSTER_DIR, 'metrics.py')))
$script:NOTIFY_ARMED = $false; $script:NOTIFY_FINAL = $false; $script:NOTIFY_SENT = $false; $script:NOTIFY_OQ_LINES = 0
$script:LOOPSTER_METRICS = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'metrics.py')
$script:CONTROLS_PY = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'controls.py')

if (-not $ParWorker -and -not (loop_lock_acquire)) { [Console]::Error.WriteLine("another loopster/runner.sh is already running in $($script:REPO_ROOT)"); exit 5 }

# ---- attempts file ------------------------------------------------------------------------------
# "<program> <step> <counted> <last rung> <noprog> <waits> <continues>"; a missing field reads 0.
function attempt_get {
    param([string]$Program, [string]$Step)
    foreach ($l in (Read-LoopLines $script:ATTEMPTS_FILE)) {
        $f = @($l -split '\s+' | Where-Object { $_ -ne '' })
        if ($f.Count -ge 2 -and $f[0] -ceq $Program -and $f[1] -ceq $Step) {
            $g = { param($i, $d) if ($f.Count -gt $i -and $f[$i] -ne '') { $f[$i] } else { $d } }
            return [pscustomobject]@{ Counted = (int_of (& $g 2 '0')); Last = (& $g 3 '-'); NoProg = (int_of (& $g 4 '0')); Waits = (int_of (& $g 5 '0')); Conts = (int_of (& $g 6 '0')) }
        }
    }
    return [pscustomobject]@{ Counted = 0; Last = '-'; NoProg = 0; Waits = 0; Conts = 0 }
}
function attempt_put {
    # <program> <step> <counted> <last rung> [<noprog> <waits> <continues>]; all 0 = forget the step
    param([string]$Program, [string]$Step, [long]$Counted, [string]$Last, [long]$NoProg = 0, [long]$Waits = 0, [long]$Conts = 0)
    $sb = [System.Text.StringBuilder]::new()
    foreach ($l in (Read-LoopLines $script:ATTEMPTS_FILE)) { if (-not $l.StartsWith("$Program $Step ")) { [void]$sb.Append("$l`n") } }
    if ($Counted -gt 0 -or $NoProg -gt 0 -or $Waits -gt 0 -or $Conts -gt 0) { [void]$sb.Append("$Program $Step $Counted $Last $NoProg $Waits $Conts`n") }
    Write-LoopFile $script:ATTEMPTS_FILE $sb.ToString()
}

# ---- model choice (runner.sh choose_rung, with the rung trial) ---------------------------------------
function policy_query {
    param([string[]]$Arguments)
    if (-not $script:HAVE_CONTROLS) { return $null }
    $r = Invoke-Py $script:CONTROLS_PY (@('--loop-dir', $script:LOOPSTER_DIR, 'rung') + $Arguments)
    if ($r.Code -ne 0) { return $null }
    return $r.Out
}
function kv_text { param([AllowNull()][string]$Text, [string]$Key) foreach ($l in ("$Text" -split "`n")) { if ($l.StartsWith("$Key=")) { return $l.Substring($Key.Length + 1).TrimEnd("`r") } }; return '' }
function top_rung {
    $r = kv_text (policy_query @('--tag', (rung_at 0))) 'top'
    if ($r -and (rung_valid $r)) { return $r }
    return @(Get-LadderRungs)[-1]
}
function policy_up {
    param([string]$Rung)
    $r = kv_text (policy_query @('--tag', $Rung, '--up', $Rung)) 'up'
    if ($r -and (rung_valid $r)) { return $r }
    return (rung_up $Rung)
}
function fable_blocked {
    $u = int_of ((Read-LoopLines ([System.IO.Path]::Combine($script:STATE_DIR, 'fable-blocked-until')) | Select-Object -First 1)) 0
    return ((now_s) -lt $u)
}
function diagnosed { param([string]$Step) return (step_line_is "${Step}dx" 'x') }
function policy_fail {
    if (-not $script:POLICY_FAILED) { loop_log 'rung policy: controls.py rung failed; using the 3.6 rung rules until it works again' }
    $script:POLICY_FAILED = $true
}
# policy_read <controls.py rung output>: Base, Planned, Rung, Fallback, Log (every rung valid), else $null.
function policy_read {
    param([AllowNull()][string]$Out)
    if ($null -eq $Out) { return $null }
    $r = [pscustomobject]@{ Base = (kv_text $Out 'base'); Planned = (kv_text $Out 'planned'); Rung = (kv_text $Out 'rung'); Fallback = (kv_text $Out 'fallback'); Log = @() }
    if (-not ((rung_valid $r.Base) -and (rung_valid $r.Planned) -and (rung_valid $r.Rung) -and (rung_valid $r.Fallback))) { return $null }
    $r.Log = @(foreach ($l in ("$Out" -split "`n")) { if ($l.StartsWith('log=')) { $l.Substring(4).TrimEnd("`r") } })
    return $r
}
function choose_rung {
    $step = $script:next_step
    $script:STEP_LINE = ''
    $re = '^- \[ \] \*\*' + [regex]::Escape($step) + '\*\*'
    foreach ($l in (Read-LoopLines $script:TASKS_FILE)) { if ($l -cmatch $re) { $script:STEP_LINE = $l; break } }
    $tag = step_tag_rung $script:STEP_LINE
    # kit 4.8 (FEATURES 21.1): a tier tag starts the 4.7 rules on its Claude start; vendor_choose picks the candidate
    $script:TIER_TAG = ''
    if (-not $tag -and $script:STEP_LINE -cmatch '\{[^}]*tier:\s*(t[1-6](-[a-z]+)?)[^}]*\}') { $script:TIER_TAG = $Matches[1]; $tag = tier_claude $script:TIER_TAG }
    $script:BASE_RUNG = if ($tag) { $tag } else { $script:LOOPSTER_DEFAULT_RUNG }
    if (-not (rung_valid $script:BASE_RUNG)) {
        loop_log "unknown rung '$($script:BASE_RUNG)' on step $step; using $($script:LOOPSTER_DEFAULT_RUNG)"
        $script:BASE_RUNG = $script:LOOPSTER_DEFAULT_RUNG
    }
    $a = attempt_get $script:program $step
    $dx = if (diagnosed $step) { '1' } else { '0' }
    $fb = if (fable_blocked) { '1' } else { '0' }
    $script:FABLE_FALLBACK_RUNG = $script:LOOPSTER_FABLE_FALLBACK
    $script:TRIAL_ARM = 'off'
    $q = @('--program', $script:program, '--step', $step, '--tag', $script:BASE_RUNG, '--counted', "$($a.Counted)", '--last', $a.Last, '--diagnosed', $dx, '--fable-blocked', $fb)
    $out = policy_query $q
    $p = policy_read $out
    if ($p) {
        $script:BASE_RUNG = $p.Base
        trial_arm $a.Counted $a.Conts
        $p2 = $null
        if ($script:TRIAL_ARM -eq 'shifted' -and $a.Counted -eq 0) { $p2 = policy_read (policy_query ($q + @('--trial', 'shifted'))) }
        if ($script:TRIAL_ARM -eq 'shifted' -and $a.Counted -eq 0 -and -not $p2) {
            policy_fail   # 3.6 shift: one ladder rung below the base
            $sh = rung_at ((rung_index $script:BASE_RUNG) - 1); if (-not $sh) { $sh = $script:BASE_RUNG }
            $p = [pscustomobject]@{ Base = $script:BASE_RUNG; Planned = $sh; Rung = $sh; Fallback = $script:LOOPSTER_FABLE_FALLBACK; Log = @() }
        } else {
            if ($p2) { $p = $p2 }
            foreach ($l in $p.Log) { if ($l) { loop_log "rung policy: $l" } }
            if ($script:POLICY_FAILED) { loop_log 'rung policy: controls.py rung works again' }
            $script:POLICY_FAILED = $false
        }
        $script:PLANNED_RUNG = $p.Planned; $script:RUNG = $p.Rung; $script:FABLE_FALLBACK_RUNG = $p.Fallback
        $script:ATTEMPT = $a.Counted + 1
        if (-not (trial_vendor $a.Counted $a.Last $dx)) { vendor_choose $a.Counted $a.Last $dx }
        return
    }
    if ($script:HAVE_CONTROLS) { policy_fail }
    if ($script:LOOPSTER_FLOOR_RUNG -and (rung_valid $script:LOOPSTER_FLOOR_RUNG)) { $script:BASE_RUNG = rung_max $script:BASE_RUNG $script:LOOPSTER_FLOOR_RUNG }
    trial_arm $a.Counted $a.Conts
    $r = $script:BASE_RUNG
    # a shifted step runs one rung below its tag until a counted failure (continues keep the shifted rung)
    if ($script:TRIAL_ARM -eq 'shifted' -and $a.Counted -eq 0) { $r = rung_at ((rung_index $script:BASE_RUNG) - 1); if (-not $r) { $r = $script:BASE_RUNG } }
    if ($a.Counted -gt 0 -and $script:LOOPSTER_ESCALATE -eq '1' -and (rung_valid $a.Last)) { $r = rung_max (rung_up $a.Last) $script:BASE_RUNG }
    if ($dx -eq '1') { $r = top_rung }
    $script:PLANNED_RUNG = $r
    if ($r.StartsWith('fable-') -and $fb -eq '1') { $r = $script:LOOPSTER_FABLE_FALLBACK }
    $script:RUNG = $r
    $script:ATTEMPT = $a.Counted + 1
    if (-not (trial_vendor $a.Counted $a.Last $dx)) { vendor_choose $a.Counted $a.Last $dx }
}

# ---- vendor-neutral mapping (kit 4.8, FEATURES 21.4; runner.sh twin) -------------------------------------
# tier_claude <tier tag>: the tier's Claude start on LOOPSTER_LADDER (`tiers.py resolve`, claude= line), '' without one.
function tier_claude {
    param([string]$Tag)
    if (-not $script:HAVE_PY -or -not [System.IO.File]::Exists((engine_path 'tiers.py'))) { return '' }
    $r = Invoke-Py (engine_path 'tiers.py') @('resolve', $Tag, '--loop', $script:LOOPSTER_DIR)
    if ($r.Code -ne 0) { return '' }
    return (kv_text $r.Out 'claude')
}
# tiers_settings: TIERS_OTHER when loopster/tiers.conf names an agent other than Claude; a rung setting given as a tier
# (LOOPSTER_DEFAULT_RUNG=t4) becomes its tier's Claude start, so the 4.7 rung rules index the ladder as before.
function tiers_settings {
    $script:TIERS_OTHER = $false
    $tf = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'tiers.conf')
    foreach ($l in (Read-LoopLines $tf)) {
        if ($l -cmatch '^\s*#' -or $l -cnotmatch '^\s*t[1-6]\s*=') { continue }
        $v = ($l -replace '#.*$', '') -replace '^[^=]*=', ''
        foreach ($w in ($v.Trim() -split '\s+')) { if ($w.Contains(':') -and -not $w.StartsWith('claude:')) { $script:TIERS_OTHER = $true } }
    }
    foreach ($k in 'LOOPSTER_DEFAULT_RUNG', 'LOOPSTER_FLOOR_RUNG', 'LOOPSTER_FABLE_FALLBACK', 'LOOPSTER_LIMIT_FALLBACK_MAX_RUNG', 'LOOPSTER_RUNG_TRIAL_FLOOR') {
        $v = "$(Get-Variable -Scope Script -Name $k -ValueOnly -ErrorAction SilentlyContinue)"
        if ($v -cnotmatch '^t[1-6](-[a-z]+)?$') { continue }
        $r = tier_claude $v
        if ($r) { Set-Variable -Scope Script -Name $k -Value $r }
    }
}
# vendor_on: the step has a tier tag or a step key, tiers.conf names another vendor, or the policy is not the
# default; otherwise nothing below runs and the 4.7 path is untouched.
function vendor_on {
    if (-not $script:HAVE_PY -or -not [System.IO.File]::Exists((engine_path 'tiers.py'))) { return $false }
    if ($script:LOOPSTER_VENDOR_POLICY -cne 'same-vendor-first' -or $script:TIERS_OTHER) { return $true }
    return ($script:STEP_LINE -cmatch '\{[^}]*(tier:|vendors:|local-only|caps:)')
}
# vendor_query <why> [args]: `tiers.py next` for next_step -> [pscustomobject] Agent Rung Tier Switch From Defer Wait Err
function vendor_query {
    param([string]$Why, [string[]]$Extra = @())
    $a = @('next', '--loop', $script:LOOPSTER_DIR, '--step', $script:next_step, '--why', $Why, '--program', $script:program,
        '--policy', $script:LOOPSTER_VENDOR_POLICY, '--sandbox', $(if ($script:LOOPSTER_SANDBOX) { $script:LOOPSTER_SANDBOX } else { 'off' })) + $Extra
    $r = Invoke-Py (engine_path 'tiers.py') $a
    $o = "$($r.Out)"
    $q = [pscustomobject]@{ Agent = (kv_text $o 'agent'); Rung = (kv_text $o 'rung'); Tier = (kv_text $o 'tier'); Switch = (kv_text $o 'switch')
        From = (kv_text $o 'from'); Defer = (kv_text $o 'defer'); Wait = (kv_text $o 'wait'); Err = (kv_text $o 'error') }
    if (-not ($q.Rung + $q.Defer + $q.Wait + $q.Err)) { $q.Err = cut_text (last_line "$o`n$($r.Err)") 200 }
    return $q
}
# vendor_checkable: 6.5 guard 3 for the usage-limit chain (21.4): the step's Verify: clause gives a command check
# (fallback.py checkable, the one parser). Not checkable -> logged once per step; it waits for Claude.
$script:VCHECK_LOGGED = ''
function vendor_checkable {
    $f = engine_path 'fallback.py'
    if (-not [System.IO.File]::Exists($f)) { return $false }
    $r = Invoke-Py $f @('checkable', '--loop-dir', $script:LOOPSTER_DIR, '--step', $script:next_step)
    if ($r.Code -eq 0) { return $true }
    if ($script:VCHECK_LOGGED -cne $script:next_step) {
        loop_log "vendor: $($script:next_step) waits for Claude in the usage limit ($(("$($r.Out)".Trim()) -replace '^guard 3: ', ''))"
    }
    $script:VCHECK_LOGGED = $script:next_step
    return $false
}
# esc_next <step> <counted> <escalate-to rung>: the tail of the `not finished` line. Under switch-first, when the next
# attempt switches vendor (tiers.py next --why retry gives a switch), `next attempt: see vendor switch`; else the 4.7 text.
function esc_next {
    param([string]$Step, [long]$Counted, [string]$EscTo)
    if ($script:LOOPSTER_VENDOR_POLICY -ceq 'switch-first' -and (vendor_on)) {
        $keep = $script:next_step; $script:next_step = $Step
        try { $q = vendor_query 'retry' @('--planned', $EscTo, '--last', $script:RUNG, '--counted', "$Counted", '--diagnosed', '0', '--escalate', '1') }
        finally { $script:next_step = $keep }
        if (-not $q.Err -and $q.Switch) { return 'next attempt: see vendor switch' }
    }
    return "next attempt escalates to $EscTo"
}
# vendor_choose <counted> <last rung> <diagnosed 0|1>: after the 4.7 choice the tier map, the step keys and
# LOOPSTER_VENDOR_POLICY decide the candidate (21.4). Sets TIER (tier-tagged steps) and VENDOR_DEFER (no candidate fits).
function vendor_choose {
    param([long]$Counted, [string]$Last, [string]$Dx)
    $script:VENDOR_DEFER = ''; $script:TIER = ''
    if (-not (vendor_on)) { return }
    $why = if ($Counted -gt 0) { 'retry' } else { 'start' }
    $esc = if ($script:LOOPSTER_ESCALATE -eq '1' -and $script:LOOPSTER_MODEL_SELECTION -eq '1') { '1' } else { '0' }
    $q = vendor_query $why @('--planned', $script:PLANNED_RUNG, '--last', $(if ($Last) { $Last } else { '-' }), '--counted', "$Counted", '--diagnosed', $Dx, '--escalate', $esc)
    if ($q.Err) { loop_log "vendor: $($script:next_step) $($script:EM) tiers.py next failed ($($q.Err)); runs on $($script:RUNG)"; return }
    if ($script:TIER_TAG) { $script:TIER = $q.Tier }
    if ($q.Defer) { $script:VENDOR_DEFER = $q.Defer; return }
    if (-not $q.Rung) { return }
    if ($q.Rung -ceq $script:PLANNED_RUNG) {   # back to the 4.7 rung from another vendor (S025): still a switch
        if ($q.Switch -and $q.From -and $q.From.Contains(':') -and $q.From.Split(':')[0] -cne $q.Rung.Split(':')[0]) {
            loop_log "vendor switch: $($script:next_step) $($q.From) $([char]0x2192) $($q.Rung) ($($q.Switch))"
        }
        return
    }
    $from = if ($q.From) { $q.From } else { $script:RUNG }
    if ($q.Switch) { loop_log "vendor switch: $($script:next_step) $from $([char]0x2192) $($q.Rung) ($($q.Switch))" }
    $script:PLANNED_RUNG = $q.Rung; $script:RUNG = $q.Rung
    if ($script:RUNG.StartsWith('fable-') -and (fable_blocked)) { $script:RUNG = $script:FABLE_FALLBACK_RUNG }
}
# vendor_no_claude: the step's keys leave Claude out (local-only, or vendors: without claude); its verifier session
# (a Claude session, 2.3) gives way to `commands` (21.4)
function vendor_no_claude {
    if ($script:STEP_LINE -cmatch '\{[^}]*local-only') { return $true }
    if ($script:STEP_LINE -cnotmatch '\{[^}]*vendors:\s*([A-Za-z0-9_.,-]+)[^}]*\}') { return $false }
    return -not (@($Matches[1] -split ',') -ccontains 'claude')
}
# vendor_block <step>: no candidate fits (21.4): logged, blocked at once as an owner action with the probe
# `tiers.py can-run <id>`; never run on a wrong agent. Without the blocked-steps engine the step is deferred.
function vendor_block {
    param([string]$Id)
    $keys = $script:VENDOR_DEFER
    loop_log "vendor: $Id fits no candidate ($keys)"
    $t = if ($script:TIER) { $script:TIER } else { '<tier>' }
    $script:OWNER_WHAT = "$Id fits no candidate ($keys): add a candidate to loopster/tiers.conf (loopster tiers set $t $([char]0x2026)) or change the step's keys"
    if (-not (block_on)) { defer_step $Id "fits no candidate ($keys)" "add a candidate to loopster/tiers.conf or change the step's keys"; return }
    $script:BLOCK_NOPARK = $true; $script:BLOCK_BY = ''
    [void](owner_block '' "python3 -B loopster/engine/tiers.py can-run $Id --loop loopster")
    $script:BLOCK_NOPARK = $false
}

# ---- controls (kit 3.7) ---------------------------------------------------------------------------
# load_controls: every catalogue key from `controls.py env` (kit default < environment < models.conf < overlay);
# when that fails, CONTROL_BASE with loopster/models.conf read on top. Only CONTROL_KEYS names are assigned.
function load_controls {
    $out = $null
    $errFile = [System.IO.Path]::Combine($script:STATE_DIR, 'controls-env.err')
    if ($script:HAVE_CONTROLS) {
        $r = Invoke-Py $script:CONTROLS_PY @('--loop-dir', $script:LOOPSTER_DIR, 'env')
        [System.IO.File]::WriteAllText($errFile, $r.Err, $script:Utf8NoBom)
        if ($r.Code -ne 0 -or -not $r.Out) {
            if (-not $script:CONTROLS_FAILED) {
                $e = $r.Err; if ($e.Length -gt 300) { $e = $e.Substring(0, 300) }
                loop_log "controls: controls.py env failed (rc $($r.Code): $($e -replace "`n", ' ')); using environment < models.conf until it works again"
            }
            $script:CONTROLS_FAILED = $true
        } else {
            if ($script:CONTROLS_FAILED) { loop_log 'controls: controls.py env works again' }
            $script:CONTROLS_FAILED = $false
            $e = $r.Err; if ($e.Length -gt 600) { $e = $e.Substring(0, 600) }
            $e = $e -replace "`n", ' '
            if ($e -cne $script:CONTROLS_ERR) { if ($e) { loop_log "controls: $e" }; $script:CONTROLS_ERR = $e }
            $out = [ordered]@{}
            foreach ($l in ($r.Out -split "`n")) {
                $i = $l.IndexOf('=')
                if ($i -gt 0) { $out[$l.Substring(0, $i)] = $l.Substring($i + 1).TrimEnd("`r") }
            }
        }
    }
    if ($null -eq $out) {
        $out = [ordered]@{}
        foreach ($k in $script:CONTROL_BASE.Keys) { $out[$k] = $script:CONTROL_BASE[$k] }
        $mc = Read-ModelsConf $script:MODELS_CONF $script:CONTROL_KEYS
        foreach ($k in $mc.Keys) { $out[$k] = $mc[$k] -replace "`r?`n", ' ' }
    }
    foreach ($k in $out.Keys) { if ($script:CONTROL_KEYS -ccontains $k) { Set-Ctl $k $out[$k] } }
    if ($script:LOOPSTER_TURN_BUDGET -cnotmatch '^[0-9]+$') { $script:LOOPSTER_TURN_BUDGET = '50' }
    if ($script:LOOPSTER_MAX_CONTINUES -cnotmatch '^[0-9]+$') { $script:LOOPSTER_MAX_CONTINUES = '4' }
    if ("$($script:LOOPSTER_PARALLEL)" -ieq 'auto') { $script:LOOPSTER_PARALLEL = 'auto' }
    if ($script:LOOPSTER_RUNG_TRIAL -cnotin 'off', 'alternate', 'all') { $script:LOOPSTER_RUNG_TRIAL = 'off' }
    if ($script:LOOPSTER_GUARD -cnotin '0', '1') { $script:LOOPSTER_GUARD = '1' }
    if ($script:LOOPSTER_GUARD_REPEATS -cnotmatch '^[0-9]+$') { $script:LOOPSTER_GUARD_REPEATS = '3' }
    if ($script:LOOPSTER_GUARD_NUDGES -cnotmatch '^[0-9]+$') { $script:LOOPSTER_GUARD_NUDGES = '1' }
    if ($script:LOOPSTER_GUARD_STOP -cnotin 'on', 'off') { $script:LOOPSTER_GUARD_STOP = 'off' }
    if ($script:LOOPSTER_VENDOR_POLICY -cnotin 'same-vendor-first', 'switch-first', 'pinned') { $script:LOOPSTER_VENDOR_POLICY = 'same-vendor-first' }
    if ($script:LOOPSTER_RUNG_TRIAL_VENDORS -cnotin '0', '1') { $script:LOOPSTER_RUNG_TRIAL_VENDORS = '0' }
    tiers_settings
    $script:TIMEOUT_SECS = to_seconds $script:ITERATION_TIMEOUT
    $script:SOFT_SECS = to_seconds $script:SOFT_LIMIT
}

# ---- worker ----------------------------------------------------------------------------------------
function lean_log_once {
    # lean_log_once <message>: logs a lean-worker message only the first time this runner sees it (runner.sh twin).
    param([string]$Message)
    if ($script:LEAN_LOGGED.Contains("|$Message|")) { return }
    $script:LEAN_LOGGED += "|$Message|"; loop_log $Message
}
# lean_plugin_list: sets LEAN_PLUGIN_FILE to the CLI's installed plugins (`claude plugin list --json`) in
# loopster/.state/plugin-list.json, fetched once per runner (60 s at most) and only when LOOPSTER_WORKER_PLUGINS_DROP is set.
function lean_plugin_list {
    if ($script:LEAN_PLUGIN_FILE) { return }
    $script:LEAN_PLUGIN_FILE = [System.IO.Path]::Combine($script:STATE_DIR, 'plugin-list.json')
    $out = ''
    $cmd = $script:CLAUDE_CMD
    $psi = [System.Diagnostics.ProcessStartInfo]::new($cmd[0])
    foreach ($x in @(@($cmd | Select-Object -Skip 1) + @('plugin', 'list', '--json'))) { $psi.ArgumentList.Add($x) }
    $psi.UseShellExecute = $false; $psi.CreateNoWindow = $true
    $psi.RedirectStandardInput = $true; $psi.RedirectStandardOutput = $true; $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = $script:Utf8NoBom
    $psi.WorkingDirectory = $script:REPO_ROOT
    try {
        $p = [System.Diagnostics.Process]::Start($psi)
        $p.StandardInput.Close()
        $o = $p.StandardOutput.ReadToEndAsync(); [void]$p.StandardError.ReadToEndAsync()
        if ($p.WaitForExit(60000)) { $p.WaitForExit(); if ($p.ExitCode -eq 0) { $out = $o.Result } }
        else { try { $p.Kill($true) } catch { } }
        $p.Dispose()
    } catch { $out = '' }
    [System.IO.File]::WriteAllText($script:LEAN_PLUGIN_FILE, $out, $script:Utf8NoBom)
}
# worker_launch_prep [<resume>]: WORKER_ARGS and WORKER_ENV as runner.sh decides them (docs/lean-workers.md
# § Turn budget, § Launch recipe). The turn-budget hook is loopster/turn_budget.ps1, registered with
# "shell": "powershell" and pwsh named explicitly (WINDOWS.md § 1). LOOPSTER_WORKER_LEAN=1: the settings file comes
# from loopster/lean_settings.py, the writer runner.sh uses too.
function worker_launch_prep {
    param([string]$Resume = '')
    $settings = [System.IO.Path]::Combine($script:STATE_DIR, 'worker-settings.json')
    $mcpfile = [System.IO.Path]::Combine($script:STATE_DIR, 'worker-mcp.json')
    $hook = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'turn_budget.ps1')
    $leanPy = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'lean_settings.py')
    $budget = int_of $script:LOOPSTER_TURN_BUDGET 50
    $script:WORKER_ARGS = [System.Collections.Generic.List[string]]::new()
    $script:WORKER_ENV = [ordered]@{}
    if (-not $Resume) { Remove-Item -LiteralPath $script:TURN_STATE -Force -ErrorAction SilentlyContinue }
    # loop guard (kit 4.7, FEATURES 18.2; runner.sh worker_launch_prep): loopster/guard.ps1 on PostToolUse and
    # PostToolUseFailure in the same settings file; LOOPSTER_GUARD=0: nothing
    $guard = $false; $guardcmd = ''
    $ghook = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'guard.ps1')
    if ("$($script:LOOPSTER_GUARD)" -eq '1') {
        if (-not $Resume) { Remove-Item -LiteralPath $script:GUARD_STATE -Force -ErrorAction SilentlyContinue }
        $why = ''
        if (-not (Get-Python).Count) { $why = 'needs python3' }
        elseif (-not [System.IO.File]::Exists($ghook) -or -not [System.IO.File]::Exists([System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'guard.py'))) {
            $why = 'the hook script or loopster/engine/guard.py missing (re-run the installer)'   # same text in runner.sh (parity)
        }
        if ($why) {
            if ($script:GUARD_OFF_LOGGED -cne $why) { loop_log "repeat guard: $why; off" }
            $script:GUARD_OFF_LOGGED = $why
        } else { $guard = $true }
    }
    if ($budget -gt 0 -and -not [System.IO.File]::Exists($hook)) {
        if (-not $script:WORKER_HOOK_MISSING_LOGGED) { loop_log "turn budget: $hook missing or not executable; running without the budget (re-run install.sh)" }
        $script:WORKER_HOOK_MISSING_LOGGED = $true; $budget = 0
    }
    $lean = $false
    if ($script:LOOPSTER_WORKER_LEAN -eq '1') {
        if ((Get-Python).Count -and [System.IO.File]::Exists($leanPy)) { $lean = $true }
        else { lean_log_once 'lean worker needs python3 and loopster/lean_settings.py; running without it' }
    }
    $hookcmd = ''
    $q = { param($t) "'" + ($t -replace "'", "''") + "'" }
    if ($budget -gt 0) {
        $hookcmd = '& ' + (& $q (Get-Process -Id $PID).Path) + ' -NoProfile -NonInteractive -ExecutionPolicy Bypass -File ' + (& $q $hook)
    }
    if ($guard) { $guardcmd = '& ' + (& $q (Get-Process -Id $PID).Path) + ' -NoProfile -NonInteractive -ExecutionPolicy Bypass -File ' + (& $q $ghook) }
    if ($lean) {
        $plist = ''
        if ($script:LOOPSTER_WORKER_PLUGINS_DROP) { lean_plugin_list; $plist = $script:LEAN_PLUGIN_FILE }
        $hookShell = if ($hookcmd -or $guardcmd) { 'powershell' } else { '' }
        $la = @($settings, $script:REPO_ROOT, $hookcmd, "$($script:LOOPSTER_WORKER_CLAUDEAI)", "$($script:LOOPSTER_WORKER_HOOKS)",
            "$($script:LOOPSTER_WORKER_PLUGINS_DROP)", $plist, $mcpfile, "$($script:LOOPSTER_WORKER_MCP)", $hookShell)
        if ($guardcmd) { $la += @($guardcmd) }
        $r = Invoke-Py $leanPy $la
        foreach ($m in ($r.Out -split "`r?`n")) { if ($m) { lean_log_once $m } }
        if ($script:LOOPSTER_WORKER_HOOKS -eq '0') { $script:WORKER_ARGS.Add('--setting-sources'); $script:WORKER_ARGS.Add('') }
        $script:WORKER_ARGS.Add('--settings'); $script:WORKER_ARGS.Add($settings)
        if ($script:LOOPSTER_WORKER_CLAUDEAI -eq '0') { foreach ($x in '--strict-mcp-config', '--mcp-config', $mcpfile) { $script:WORKER_ARGS.Add($x) } }
        if ($script:LOOPSTER_WORKER_MEMORY -eq '0') { $script:WORKER_ENV['CLAUDE_CODE_DISABLE_AUTO_MEMORY'] = '1' }
    }
    elseif ($guard) {
        $ge = [ordered]@{ type = 'command'; command = $guardcmd; shell = 'powershell' }
        $hs = @(); if ($budget -gt 0) { $hs += [ordered]@{ type = 'command'; command = $hookcmd; shell = 'powershell' } }
        $hs += $ge
        $obj = @{ hooks = [ordered]@{ PostToolUse = @(@{ matcher = '*'; hooks = $hs }); PostToolUseFailure = @(@{ matcher = '*'; hooks = @($ge) }) } }
        [System.IO.File]::WriteAllText($settings, (($obj | ConvertTo-Json -Depth 8 -Compress) + "`n"), $script:Utf8NoBom)
        $script:WORKER_ARGS.Add('--settings'); $script:WORKER_ARGS.Add($settings)
    }
    elseif ($budget -gt 0) {
        $obj = @{ hooks = @{ PostToolUse = @(@{ matcher = '*'; hooks = @([ordered]@{ type = 'command'; command = $hookcmd; shell = 'powershell' }) }) } }
        [System.IO.File]::WriteAllText($settings, (($obj | ConvertTo-Json -Depth 8 -Compress) + "`n"), $script:Utf8NoBom)
        $script:WORKER_ARGS.Add('--settings'); $script:WORKER_ARGS.Add($settings)
    }
    if ($budget -gt 0) {
        $script:WORKER_ENV['LOOPSTER_TURN_BUDGET'] = "$budget"
        $script:WORKER_ENV['LOOPSTER_TURN_STATE'] = $script:TURN_STATE
        $script:WORKER_ENV['LOOPSTER_STEP_ID'] = "$($script:next_step)"
    }
    if ($budget -le 0 -and $script:SKIP_PROMPT) { $script:WORKER_ENV['LOOPSTER_STEP_ID'] = "$($script:next_step)" }   # skip-ahead (14.3)
    if ($guard) {
        $script:WORKER_ENV['LOOPSTER_GUARD_STATE'] = $script:GUARD_STATE
        $script:WORKER_ENV['LOOPSTER_GUARD_REPEATS'] = "$($script:LOOPSTER_GUARD_REPEATS)"
        $script:WORKER_ENV['LOOPSTER_GUARD_NUDGES'] = "$($script:LOOPSTER_GUARD_NUDGES)"
        $script:WORKER_ENV['LOOPSTER_GUARD_STOP'] = "$($script:LOOPSTER_GUARD_STOP)"
        $gpy = Get-Python   # one array (Get-Python returns it whole: @(Get-Python) would nest it)
        $script:WORKER_ENV['LOOPSTER_GUARD_PY'] = [string]::Join("`t", [string[]]@($gpy))
        $script:WORKER_ENV['LOOPSTER_STEP_ID'] = "$($script:next_step)"
    }
    if ("$($script:LOOPSTER_KNOWLEDGE)" -eq '0') { $script:WORKER_ENV['LOOPSTER_KNOWLEDGE'] = '0' }   # knowledge files off (16.5); only when 0
    $script:WORKER_SKIP = $true; $script:WORKER_WRAP = @(); $script:SANDBOX_BIN = ''; $script:SANDBOX_LAUNCH_FAIL = ''
    if ($script:LOOPSTER_SANDBOX -ne 'off') { [void](sandbox_launch_prep $settings ($lean -or $budget -gt 0 -or $guard)) }
}

# ---- sandboxed workers (kit 4.0, FEATURES § 1), the runner.sh twins ----------------------------------
# With LOOPSTER_SANDBOX=off nothing here runs: the worker argv stays the 3.x one. Native Windows supports only
# `container` (sandbox.py says why for the other modes). Any failure fails closed (SANDBOX_LAUNCH_FAIL).
function sandbox_launch_prep {
    param([string]$Settings, [bool]$HaveSettings)
    $sb = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'sandbox.py')
    if (-not (Get-Python).Count -or -not [System.IO.File]::Exists($sb)) { $script:SANDBOX_LAUNCH_FAIL = 'needs python3 and loopster/engine/sandbox.py'; return $false }
    if (-not $HaveSettings) {
        [System.IO.File]::WriteAllText($Settings, "{}`n", $script:Utf8NoBom)
        $script:WORKER_ARGS.Add('--settings'); $script:WORKER_ARGS.Add($Settings)
    }
    $r = Invoke-Py $sb @('argv', '--mode', $script:LOOPSTER_SANDBOX, '--loop-dir', $script:LOOPSTER_DIR, '--workdir', $script:REPO_ROOT, '--settings-out', $Settings, '--json')
    $j = $null
    try { $j = $r.Out | ConvertFrom-Json -ErrorAction Stop } catch { $j = $null }
    if ($null -eq $j) { $script:SANDBOX_LAUNCH_FAIL = "sandbox.py argv failed: $("$($r.Err)".Trim() -replace "`r?`n", ' ')"; return $false }
    if (-not $j.ok) { $script:SANDBOX_LAUNCH_FAIL = $(if ($j.reason) { "$($j.reason)" } else { 'sandbox.py argv refused' }); return $false }
    if (@($j.drop) -contains '--dangerously-skip-permissions') { $script:WORKER_SKIP = $false }
    foreach ($x in @($j.add)) { if ($null -ne $x) { $script:WORKER_ARGS.Add("$x") } }
    $script:WORKER_WRAP = @($j.wrap | Where-Object { $null -ne $_ } | ForEach-Object { "$_" })
    if ($j.PSObject.Properties['env'] -and $j.env) { foreach ($pr in $j.env.PSObject.Properties) { $script:WORKER_ENV[$pr.Name] = "$($pr.Value)" } }
    if ($j.PSObject.Properties['bin'] -and $j.bin) { $script:SANDBOX_BIN = "$($j.bin)" }
    # container on Windows: host paths of the repository become container paths in the worker's arguments
    if ($j.PSObject.Properties['path_map'] -and $j.path_map) {
        foreach ($pr in $j.path_map.PSObject.Properties) {
            $from = ($pr.Name -replace '\\', '/'); $to = "$($pr.Value)"
            for ($i = 0; $i -lt $script:WORKER_ARGS.Count; $i++) {
                $v = $script:WORKER_ARGS[$i] -replace '\\', '/'
                if ($from -ne $to -and $v.StartsWith($from, [System.StringComparison]::OrdinalIgnoreCase)) { $script:WORKER_ARGS[$i] = $to + $v.Substring($from.Length) }
            }
        }
    }
    return $true
}
# sandbox_check: as runner.sh's (FEATURES § 1.4): runs when the mode changes and after a failed check; logs
# `sandbox: <mode>`, or `sandbox: unavailable (<reason>); waiting` plus one owner-queue line, and fails.
$script:SANDBOX_OK = 'off'; $script:SANDBOX_FAIL = ''
function sandbox_check {
    if ($script:LOOPSTER_SANDBOX -ceq $script:SANDBOX_OK) { return $true }
    if ($script:LOOPSTER_SANDBOX -eq 'off') { loop_log 'sandbox: off'; $script:SANDBOX_OK = 'off'; $script:SANDBOX_FAIL = ''; return $true }
    $sb = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'sandbox.py')
    $reason = ''
    if (-not (Get-Python).Count -or -not [System.IO.File]::Exists($sb)) { $reason = 'needs python3 and loopster/engine/sandbox.py' }
    else {
        $r = Invoke-Py $sb @('check', '--mode', $script:LOOPSTER_SANDBOX, '--loop-dir', $script:LOOPSTER_DIR, '--json')
        if ($r.Code -eq 0) {
            $script:SANDBOX_OK = $script:LOOPSTER_SANDBOX; $script:SANDBOX_FAIL = ''
            loop_log "sandbox: $($script:LOOPSTER_SANDBOX)"
            return $true
        }
        try { $reason = "$(($r.Out | ConvertFrom-Json -ErrorAction Stop).reason)" } catch { $reason = '' }
        if (-not $reason) { $reason = "sandbox.py check exited $($r.Code)" }
    }
    $script:SANDBOX_OK = ''
    $script:ENV_KIND = 'sandbox'; $script:ENV_DETAIL = $reason
    if ($script:SANDBOX_FAIL -cne "$($script:LOOPSTER_SANDBOX) $reason") {
        loop_log "sandbox: unavailable ($reason); waiting"
        $md = [char]0xB7
        $key = "$md sandbox $($script:LOOPSTER_SANDBOX) unavailable: $reason $md $($script:program) $md"
        $q = [System.IO.Path]::Combine($script:REPO_ROOT, $script:LOOPSTER_OWNER_QUEUE)
        $have = $false
        if ([System.IO.File]::Exists($q)) { $have = ([System.IO.File]::ReadAllText($q)).Contains($key) }
        if (-not $have) {
            $line = "- $([DateTime]::UtcNow.ToString('yyyy-MM-dd')) $md sandbox $($script:LOOPSTER_SANDBOX) unavailable: $reason $md $($script:program) $md owner: install what is missing or set LOOPSTER_SANDBOX=off $md meanwhile: nothing runs"
            $msg = "chore(loopster): sandbox $($script:LOOPSTER_SANDBOX) unavailable [$($script:program)]"
            runner_commit_begin $msg @($script:LOOPSTER_OWNER_QUEUE)
            if (-not (owner_queue_add $line)) { loop_log "could not write the owner queue $($script:LOOPSTER_OWNER_QUEUE)" }
            if (loop_commit $msg @($script:LOOPSTER_OWNER_QUEUE)) { runner_commit_end }
            else { loop_log "could not commit the sandbox owner-queue line; it stays in the working tree (the next start commits it)" }
        }
        $script:SANDBOX_FAIL = "$($script:LOOPSTER_SANDBOX) $reason"
    }
    return $false
}

# ---- runner verification (kit 4.0, FEATURES § 2; runner.sh verify_after_done) ------------------------
# verify_after_done <start sha> [own]: after an attempt that ticked its step ([x], or a worker-written [~]), with
# LOOPSTER_VERIFY != off, re-check the step with loopster/engine/verify.py (the clause from the attempt's start commit).
# Sets VERIFY_REC (record_attempt extras) and VERIFY_REOPENED when a failed check reopened the step: one runner
# commit `chore(loopster): verifier reopened <id> [<id>]` unticks it, adds the `Note from verifier` and a FAILED
# PROGRESS entry. `error` never reopens. Steps other than the attempt's own that were open at the start commit
# and are ticked after it (S035b, verify.py's `others`) are unticked in the same commit (or in their own
# `chore(loopster): verifier reopened <ids> [<id>]` when the step itself stays done). -Own $false (an attempt that
# ended unticked): only that check. With LOOPSTER_VERIFY=off nothing runs and nothing is logged (3.x).
$script:VERIFY_REC = @(); $script:VERIFY_REOPENED = $false; $script:VERIFY_PY_ERR = $false
function verify_after_done {
    param([string]$StartSha, [bool]$Own = $true)
    $script:VERIFY_REC = @(); $script:VERIFY_REOPENED = $false
    if ("$($script:LOOPSTER_VERIFY)" -in @('', 'off')) { return }
    $id = $script:next_step
    if (-not $id) { return }
    if ($Own -and -not (step_line_is $id '[x~]')) { return }
    $vp = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'verify.py')
    if (-not $script:HAVE_PY -or -not [System.IO.File]::Exists($vp)) {
        if (-not $script:VERIFY_PY_ERR) { loop_log 'verify: needs python3 and loopster/engine/verify.py; off' }
        $script:VERIFY_PY_ERR = $true; return
    }
    $script:VERIFY_PY_ERR = $false
    $r = Invoke-Py $vp @('run', '--step', $id, '--loop-dir', $script:LOOPSTER_DIR, '--start-sha', $StartSha,
        '--mode', $(if ($Own) { $script:LOOPSTER_VERIFY } else { 'off' }), '--total-timeout', $script:ITERATION_TIMEOUT, '--tsv')
    $outLines = @(("$($r.Out)" -split "`r?`n") | Where-Object { $_ -ne '' })
    $p = $(if ($outLines.Count) { $outLines[0] } else { '' }).Split("`t")
    $g = { param($i) if ($i -lt $p.Count) { $p[$i] } else { '' } }
    $res = & $g 0; $n = & $g 1; $secs = & $g 2; $unch = & $g 3; $changed = & $g 4; $reason = & $g 5
    $vrung = & $g 6; $vtok = & $g 7; $vcost = & $g 8; $vsecs = & $g 9; $vres = & $g 10; $others = & $g 11
    if ($r.Code -gt 1 -or -not $res) {
        $err = ("$($r.Err)" -replace "`r?`n", ' ')
        if ($err.Length -gt 200) { $err = $err.Substring(0, 200) }
        $res = 'error'; $n = '0'; $secs = '0'; $unch = '0'; $changed = '0'; $vrung = ''; $others = ''
        $reason = "verify.py exited $($r.Code): $err"
    }
    $secs = ($secs -split '\.')[0]; if (-not $secs) { $secs = '0' }
    if (-not $n) { $n = '0' }
    if (-not $Own -or $res -eq 'skipped') { verify_reopen_others $vp $others; return }
    $script:VERIFY_REC = @("verify=$res", "verify_secs=$secs", "verify_checks=$n")
    if ($vrung) {
        $mf = [ordered]@{ kind = 'verify'; program = $script:program; step = $id; rung = $vrung
            tokens_total = $(if ($vtok) { $vtok } else { '0' }); cost_usd = $vcost; secs = ($vsecs -split '\.')[0]; result = $vres
            account = $script:ATTEMPT_ACCOUNT; actor = (attempt_actor) }
        [void](metrics_record '-' $mf)
    }
    $md = [char]0xB7; $q = ''; $qf = $script:LOOPSTER_OWNER_QUEUE
    if ($changed -eq '1') {
        loop_log "verify: $id wording changed by the worker; the original wording is used"
        $key = "$md $id Verify: wording changed by the worker $md $($script:program) $id $md"
        $qp = [System.IO.Path]::Combine($script:REPO_ROOT, $qf)
        $have = [System.IO.File]::Exists($qp) -and ([System.IO.File]::ReadAllText($qp)).Contains($key)
        if (-not $have) {
            $q = "- $([DateTime]::UtcNow.ToString('yyyy-MM-dd')) $md $id Verify: wording changed by the worker $md $($script:program) $id $md owner: check the step's wording in loopster/TASKS.md $md meanwhile: verified against the original wording"
            if (-not (owner_queue_add $q)) { loop_log "could not write the owner queue $qf" }
        }
    }
    $paths = @('loopster/TASKS.md', 'loopster/PROGRESS.md') + @(if ($q) { $qf })
    switch ($res) {
        { $_ -in 'pass', 'unchecked' } {
            loop_log "verify passed: $id $($script:EM) $n checks, ${secs}s$(if ($res -eq 'unchecked') { ", $(if ($unch) { $unch } else { '0' }) unchecked" })"
        }
        'fail' {
            $msg = "chore(loopster): verifier reopened $id [$id]"
            runner_commit_begin $msg $paths
            $ro = Invoke-Py $vp @('reopen', '--step', $id, '--loop-dir', $script:LOOPSTER_DIR, '--reason', $reason,
                '--others', $others)
            if ($ro.Code -eq 0) {
                if (loop_commit $msg $paths) { runner_commit_end }
                else { loop_log "could not commit the reopening of $id; it stays in the working tree (the next start commits it)" }
                $q = ''
                $script:VERIFY_REOPENED = $true
                loop_log "verify failed: $id $($script:EM) $reason; reopened"
                if ($others) { loop_log "verify: $($others -replace ',', ' ') ticked by $id's worker; reopened" }
                $others = ''
            } else {
                runner_commit_end
                loop_log "verify error: $id $($script:EM) could not reopen the step ($reason)"
                $script:VERIFY_REC = @('verify=error', "verify_secs=$secs", "verify_checks=$n")
            }
        }
        default {
            loop_log "verify error: $id $($script:EM) $(if ($reason) { $reason } else { 'unknown' })"
            $script:VERIFY_REC = @('verify=error', "verify_secs=$secs", "verify_checks=$n")
        }
    }
    verify_reopen_others $vp $others
    if ($q) {
        if (-not (loop_commit "chore(loopster): verify wording changed $id [$($script:program)]" @($qf))) {
            loop_log 'could not commit the owner-queue line; it stays in the working tree (the next start commits it)'
        }
    }
}

# verify_reopen_others <verify.py> <ids>: S035b. Untick the comma-separated steps another step's worker ticked
# during the attempt of next_step (one runner commit `chore(loopster): verifier reopened <ids> [<id>]`).
function verify_reopen_others {
    param([string]$Vp, [string]$Ids)
    if (-not $Ids) { return }
    $id = $script:next_step; $list = $Ids -replace ',', ' '
    $msg = "chore(loopster): verifier reopened $list [$id]"
    runner_commit_begin $msg @('loopster/TASKS.md')
    $ro = Invoke-Py $Vp @('reopen', '--step', $id, '--loop-dir', $script:LOOPSTER_DIR, '--others', $Ids, '--others-only')
    if ($ro.Code -eq 0) {
        if (loop_commit $msg @('loopster/TASKS.md')) { runner_commit_end }
        else { loop_log "could not commit the reopening of $list; it stays in the working tree (the next start commits it)" }
        loop_log "verify: $list ticked by $id's worker; reopened"
    } else {
        runner_commit_end
        loop_log "verify error: could not reopen $list (ticked by $id's worker)"
    }
}

# Room on this computer (kit 4.13, CAPACITY.md 3, 4; runner.sh cap_*): every attempt is an entry in the
# register all Loopsters of this computer share, from before its worker starts until it ended. An entry a killed runner
# leaves behind goes away by itself once its process has ended.
function cap_on { return ($script:HAVE_PY -and [System.IO.File]::Exists((engine_path 'capacity.py'))) }
function cap_py { param([string]$Cmd, [string[]]$A) return (Invoke-Py (engine_path 'capacity.py') (@($Cmd, '--repo', $script:REPO_ROOT) + $A)) }
function cap_done { # <job id, may be empty> [<exit code>]: the attempt ended; its place is free
    param([string]$Job, [string]$Rc = '')
    if (-not $Job) { return }
    $a = @('--job', $Job); if ($Rc) { $a += @('--exit', $Rc) }
    [void](cap_py 'done' $a)
}
function cap_main_tree { # a step on the main tree is registered without asking; it never waits and never logs (4.2)
    $script:CAP_JOB = ''
    if (-not (cap_on)) { return }
    $r = cap_py 'take' @('--step', $(if ($script:next_step) { $script:next_step } else { 'none' }), '--pid', "$PID", '--always')
    foreach ($l in ("$($r.Out)" -split "`r?`n")) { if ($l.StartsWith('id=')) { $script:CAP_JOB = $l.Substring(3) } }
}
# run_worker <output file> <model> <effort> [<resume session id>] -> exit status (124 = safety cap).
# One process per attempt (WINDOWS.md 3.3-3.6): arguments through ArgumentList, the prompt on stdin, stdout
# copied raw into the output file (stream-json), stderr appended after exit; one poll loop logs the soft limit
# and kills the whole tree at the safety cap.
function run_worker {
    param([string]$Out, [string]$Model, [string]$Effort, [string]$Resume = '')
    $a = [System.Collections.Generic.List[string]]::new()
    $script:AGENT_FAULT = ''
    $agentRung = $script:RUNG.Contains(':')
    $agentEnv = @{}
    $acct = account_prep $(if ($agentRung) { $script:RUNG.Split(':')[0] } else { 'claude' })
    if (-not $acct) { [System.IO.File]::WriteAllText($Out, "agent: $($script:AGENT_FAULT)`n", $script:Utf8NoBom); return 125 }
    if ($agentRung) {
        # a rung of another agent (kit 4.1, FEATURES § 6.2): argv, env and stdin from engine/agents/cli.py launch
        Add-LoopText $script:CURRENT_FILE "out=$Out`n"
        $ag = agent_launch_prep $Out
        if (-not $ag) { [System.IO.File]::WriteAllText($Out, "agent: $($script:AGENT_FAULT)`n", $script:Utf8NoBom); return 125 }
        $cmd = @($ag.Argv); $agentEnv = $ag.Env; $promptBytes = $ag.Stdin; $useStdin = $null -ne $ag.Stdin
    } else {
    if ($Resume) { $promptBytes = $script:Utf8NoBom.GetBytes($script:RESUME_PROMPT); $a.Add('--resume'); $a.Add($Resume) }
    else { $promptBytes = [System.IO.File]::ReadAllBytes($script:PROMPT_FILE) }
    if (-not $Resume -and "$($script:PAR_PROMPT)$($script:SKIP_PROMPT)$($script:BRIEF_PROMPT)") {   # parallel worker / skip-ahead / brief: loopster/PROMPT.md, then the tail
        $promptBytes = $script:Utf8NoBom.GetBytes($script:Utf8NoBom.GetString($promptBytes).TrimEnd("`n", "`r") + $script:PAR_PROMPT + $script:SKIP_PROMPT + $script:BRIEF_PROMPT + "`n")
    }
    if ($script:HAVE_PY) { $a.Add('--output-format'); $a.Add('stream-json'); $a.Add('--verbose') }
    # OWNER-UX § 6f.2 (4.5 S009e): partial messages (text word by word) for the Live screen
    if ($script:HAVE_PY -and "$($script:LOOPSTER_LIVE_PARTIAL)" -eq 'on') { $a.Add('--include-partial-messages') }
    Add-LoopText $script:CURRENT_FILE "out=$Out`n"
    if ($script:LOOPSTER_MODEL_SELECTION -eq '1' -and $Model) {
        $a.Add('--model'); $a.Add($Model)
        if ($Effort) { $a.Add('--effort'); $a.Add($Effort) }
    }
    worker_launch_prep $Resume
    if ($script:SANDBOX_LAUNCH_FAIL) { [System.IO.File]::WriteAllText($Out, "sandbox: $($script:SANDBOX_LAUNCH_FAIL)`n", $script:Utf8NoBom); return 125 }
    foreach ($x in $script:WORKER_ARGS) { $a.Add($x) }

    $cmd = $script:CLAUDE_CMD
    if ($script:SANDBOX_BIN) { $cmd = @($script:SANDBOX_BIN) }
    if ($script:WORKER_WRAP.Count) { $cmd = @($script:WORKER_WRAP) + @($cmd) }
    }
    $psi = [System.Diagnostics.ProcessStartInfo]::new($cmd[0])
    foreach ($x in @($cmd | Select-Object -Skip 1)) { $psi.ArgumentList.Add($x) }
    if (-not $agentRung) {
    $psi.ArgumentList.Add('-p')
    $useStdin = (envv 'LOOPSTER_PROMPT_STDIN' '1') -ne '0'
    if (-not $useStdin) { $psi.ArgumentList.Add($script:Utf8NoBom.GetString($promptBytes).TrimEnd("`n", "`r")) }
    if ($script:WORKER_SKIP) { $psi.ArgumentList.Add('--dangerously-skip-permissions') }
    foreach ($x in $a) { $psi.ArgumentList.Add($x) }
    }
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.WorkingDirectory = if ($script:WORKDIR) { $script:WORKDIR } else { $script:REPO_ROOT }
    if (-not $agentRung) { foreach ($k in $script:WORKER_ENV.Keys) { $psi.Environment[$k] = $script:WORKER_ENV[$k] } }
    foreach ($k in $agentEnv.Keys) { $psi.Environment[$k] = $agentEnv[$k] }
    foreach ($k in $script:PAR_ENV.Keys) { $psi.Environment[$k] = $script:PAR_ENV[$k] }
    foreach ($k in $script:BRIEF_ENV.Keys) { $psi.Environment[$k] = $script:BRIEF_ENV[$k] }
    # RENAME 5: until 5.0 the worker and its hooks get every LOOPSTER_* variable under its old name too
    foreach ($k in @($psi.Environment.Keys)) { if ("$k" -cmatch '^LOOPSTER_' -and (Get-Command Get-LoopsterSettingOld -ErrorAction SilentlyContinue)) { $o = Get-LoopsterSettingOld "$k"; if ($o) { $psi.Environment[$o] = $psi.Environment[$k] } } }
    # FEATURES § 20.3: the account's folder variable, and each key variable copied by NAME in the child only
    foreach ($k in $acct.Env.Keys) { $psi.Environment[$k] = $acct.Env[$k] }
    foreach ($k in $acct.EnvFrom.Keys) { $psi.Environment[$k] = [Environment]::GetEnvironmentVariable($acct.EnvFrom[$k]) }
    if ($IsWindows) {
        $psi.Environment['PYTHONUTF8'] = '1'
        $gb = Find-GitBash; if ($gb) { $psi.Environment['CLAUDE_CODE_GIT_BASH_PATH'] = $gb }
    }

    $share = [System.IO.FileShare]::ReadWrite -bor [System.IO.FileShare]::Delete
    $fsOut = [System.IO.FileStream]::new($Out, 'Create', 'Write', $share, 1)
    $fsErr = [System.IO.FileStream]::new("$Out.err", 'Create', 'Write', $share, 1)
    $job = $null
    try {
        try { $p = [System.Diagnostics.Process]::Start($psi) }
        catch {
            $b = $script:Utf8NoBom.GetBytes("runner.ps1: cannot start $($cmd[0]): $($_.Exception.Message)`n")
            $fsErr.Write($b, 0, $b.Length)
            return 127
        }
        if ($IsWindows) {
            $job = New-WorkerJob
            if (-not (Add-WorkerToJob $job $p)) {
                if (-not $script:JOB_WARNED) { loop_log "kill: no Job Object ($($script:JobError)); using taskkill"; $script:JOB_WARNED = $true }
                Close-WorkerJob $job; $job = $null
            }
        }
        Add-LoopText $script:CURRENT_FILE "worker_pid=$($p.Id)`n"
        $tOut = $p.StandardOutput.BaseStream.CopyToAsync($fsOut)
        $tErr = $p.StandardError.BaseStream.CopyToAsync($fsErr)
        $stdin = $p.StandardInput.BaseStream
        $tIn = $null
        if ($useStdin) { try { $tIn = $stdin.WriteAsync($promptBytes, 0, $promptBytes.Length) } catch { $tIn = $null } }
        $inOpen = $true
        $close_in = { if ($inOpen) { try { $stdin.Close() } catch { }; Set-Variable -Name inOpen -Value $false -Scope 1 } }
        if ($null -eq $tIn) { & $close_in }
        else { try { if ($tIn.Wait(2000)) { & $close_in } } catch { & $close_in } }

        $t0 = [DateTime]::UtcNow
        if ($script:CAP_JOB) { [void](cap_py 'bind' @('--job', $script:CAP_JOB, '--pid', "$($p.Id)")) }   # kit 4.13: its memory is measured from now on
        $soft = $false; $capped = $false
        $script:WATCH_NEXT_TOK = $script:start + (int_of $script:TOKEN_CAP_EVERY 30); $script:WATCH_BAD = ''; $script:GUARD_SEEN = ''
        $watchOn = [System.IO.File]::Exists($script:KILL_FILE) -or $script:WATCH_REL -gt 0 -or $script:WATCH_TOK -gt 0
        # kit 4.12.1: the attempt's safety cap (attempt_cap; ITERATION_TIMEOUT when no attempt_cap ran)
        $capSecs = if ($script:ATTEMPT_CAP_SECS -gt 0) { $script:ATTEMPT_CAP_SECS } else { $script:TIMEOUT_SECS }
        $capTxt = if ($script:ATTEMPT_CAP) { $script:ATTEMPT_CAP } else { $script:ITERATION_TIMEOUT }
        while ($true) {
            $el = ([DateTime]::UtcNow - $t0).TotalSeconds
            $next = 2.0
            if (-not $soft -and $script:SOFT_SECS -gt 0) { $next = [Math]::Min($next, $script:SOFT_SECS - $el) }
            if ($capSecs -gt 0) { $next = [Math]::Min($next, $capSecs - $el) }
            if ($p.WaitForExit([int][Math]::Max(50, [Math]::Ceiling($next * 1000)))) { break }
            if ($inOpen -and ($null -eq $tIn -or $tIn.IsCompleted)) { & $close_in }
            $el = ([DateTime]::UtcNow - $t0).TotalSeconds
            if (-not $soft -and $script:SOFT_SECS -gt 0 -and $el -ge $script:SOFT_SECS) {
                $soft = $true
                loop_log "step $(if ($script:next_step) { $script:next_step } else { '?' }) still running after $($script:SOFT_LIMIT); letting it finish (safety cap $capTxt)$($script:WSFX)"
            }
            if ($capSecs -gt 0 -and $el -ge $capSecs) {
                Stop-WorkerTree $p $job
                $capped = $true
                break
            }
            # attempt watchdog (runner.sh attempt_watchdog): owner kill, relative cap, token cap; loop guard lines
            if ($script:GUARD_SEEN -cne 'ended') { guard_watch }
            if ($watchOn -or [System.IO.File]::Exists($script:KILL_FILE)) {
                if (watch_check $Out $p.Id) { Stop-WorkerTree $p $job; break }
            }
        }
        $p.WaitForExit()
        $rc = if ($capped) { 124 } else { $p.ExitCode }
        & $close_in
        Close-WorkerJob $job; $job = $null   # KILL_ON_JOB_CLOSE: whatever the worker left running ends with it
        # a process the worker left running (no job: Linux/macOS) may still hold the pipes: wait a little, then go on
        try { [void][System.Threading.Tasks.Task]::WaitAll(@($tOut, $tErr), 10000) } catch { }
        $p.Dispose()
        return $rc
    } finally {
        Close-WorkerJob $job
        $fsOut.Dispose(); $fsErr.Dispose()
        # stderr after stdout (bash merges 2>&1; the tail then holds the error text as on Linux)
        $errPath = "$Out.err"
        if ([System.IO.File]::Exists($errPath)) {
            $eb = [System.IO.File]::ReadAllBytes($errPath)
            if ($eb.Length) { $fs = [System.IO.FileStream]::new($Out, 'Append', 'Write', $share); try { $fs.Write($eb, 0, $eb.Length) } finally { $fs.Dispose() } }
            Remove-Item -LiteralPath $errPath -Force -ErrorAction SilentlyContinue
        }
        Remove-Item -LiteralPath "$Out.prompt" -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath "$Out.settings" -Recurse -Force -ErrorAction SilentlyContinue
    }
}

# ---- other agents (kit 4.1, FEATURES §§ 6.2–6.6; runner.sh rung_split, agent_launch_prep, agent_limit) ----------
function agents_cli { param([string[]]$A) return (Invoke-Py ([System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'agents', 'cli.py')) $A) }
# rung_split <rung>: @{agent; model; effort}; a Claude rung splits as 3.x without Python; $null = unknown agent
function rung_split {
    param([string]$Rung)
    if (-not $Rung.Contains(':')) { $i = $Rung.IndexOf('-'); return @{ agent = 'claude'; model = $(if ($i -ge 0) { $Rung.Substring(0, $i) } else { $Rung }); effort = $(if ($i -ge 0) { $Rung.Substring($i + 1) } else { '' }) } }
    $r = agents_cli @('rung', $Rung, '--json')
    if ($r.Code -ne 0) { return $null }
    try { $o = $r.Out | ConvertFrom-Json -ErrorAction Stop } catch { return $null }
    return @{ agent = [string]$o.agent; model = [string]$o.model; effort = [string]$o.effort }
}
# account_prep <agent>: the attempt's account (FEATURES § 20.3) from accounts.py launch-env under LOOPSTER_ACCOUNTS:
# @{Env (folder variable); EnvFrom (key variable NAME -> NAME)} and ATTEMPT_ACCOUNT; $null = fail closed with
# AGENT_FAULT (an environment fault of kind agent). Empty LOOPSTER_ACCOUNTS: no call for Claude, the default account
# (today); another agent still asks launch-env, for its agents.conf section's own key_env (4.8 S006, § 20.5).
function account_prep {
    param([string]$Agent)
    $script:ATTEMPT_ACCOUNT = 'default'
    $res = @{ Env = @{}; EnvFrom = @{} }
    $f = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'accounts.py')
    if (-not $script:LOOPSTER_ACCOUNTS) {
        if ($Agent -eq 'claude' -or -not $script:HAVE_PY -or -not [System.IO.File]::Exists($f)) { return $res }
    } elseif (-not $script:HAVE_PY -or -not [System.IO.File]::Exists($f)) { $script:AGENT_FAULT = "$Agent unavailable (LOOPSTER_ACCOUNTS needs python3 and engine/accounts.py)"; return $null }
    $r = Invoke-Py $f @('launch-env', '--agent', $Agent, '--choice', $script:LOOPSTER_ACCOUNTS, '--json')
    $o = $null; if ($r.Code -eq 0) { try { $o = $r.Out | ConvertFrom-Json -ErrorAction Stop } catch { $o = $null } }
    if (-not $o) {
        $why = "$($r.Out)".Trim(); if ($why.StartsWith('error=')) { $why = $why.Substring(6) } elseif (-not $why) { $why = "accounts.py launch-env exited $($r.Code)" }
        $script:AGENT_FAULT = "$Agent unavailable ($why)"; return $null
    }
    $script:ATTEMPT_ACCOUNT = [string]$o.account
    if ($o.env) { foreach ($p in $o.env.PSObject.Properties) { $res.Env[$p.Name] = [string]$p.Value } }
    if ($o.env_from) { foreach ($p in $o.env_from.PSObject.Properties) { $res.EnvFrom[$p.Name] = [string]$p.Value } }
    return $res
}
# agent_launch_prep <output file>: @{Argv; Env; Stdin (bytes or $null)} for a rung of another agent, or $null with
# AGENT_FAULT = "<agent> unavailable (<reason>)". In 4.1 other agents run only with LOOPSTER_SANDBOX=off (§ 6.6).
function agent_launch_prep {
    param([string]$Out)
    $script:AGENT_FAULT = ''
    $sp = rung_split $script:RUNG
    if (-not $sp) { $script:AGENT_FAULT = "$($script:RUNG.Split(':')[0]) unavailable (rung $($script:RUNG): not built in or defined in agents.conf)"; return $null }
    $script:R_AGENT = $sp.agent
    if ($script:LOOPSTER_SANDBOX -and $script:LOOPSTER_SANDBOX -ne 'off') { $script:AGENT_FAULT = "$($sp.agent) unavailable (LOOPSTER_SANDBOX=$($script:LOOPSTER_SANDBOX) cannot run it yet)"; return $null }
    $pf = "$Out.prompt"
    $text = [System.IO.File]::ReadAllText($script:PROMPT_FILE, $script:Utf8NoBom)
    if ("$($script:PAR_PROMPT)$($script:SKIP_PROMPT)$($script:BRIEF_PROMPT)") { $text = $text.TrimEnd("`n", "`r") + $script:PAR_PROMPT + $script:SKIP_PROMPT + $script:BRIEF_PROMPT + "`n" }
    [System.IO.File]::WriteAllText($pf, $text, $script:Utf8NoBom)
    $wd = if ($script:WORKDIR) { $script:WORKDIR } else { $script:REPO_ROOT }
    $la = @('launch', '--agent', $sp.agent, "--model=$($sp.model)", "--effort=$($sp.effort)", '--prompt-file', $pf, '--workdir', $wd, '--out', $Out)
    foreach ($k in $script:PAR_ENV.Keys) { $la += "--env=$k=$($script:PAR_ENV[$k])" }
    foreach ($k in $script:BRIEF_ENV.Keys) { $la += "--env=$k=$($script:BRIEF_ENV[$k])" }
    if ($script:SKIP_PROMPT) { $la += "--env=LOOPSTER_STEP_ID=$($script:next_step)" }
    if ("$($script:LOOPSTER_KNOWLEDGE)" -eq '0') { $la += '--env=LOOPSTER_KNOWLEDGE=0' }   # 16.5
    foreach ($x in @($la)) {   # RENAME 5: the same variables under their old names too, until 5.0
        if ("$x" -cmatch '^--env=(LOOPSTER_[A-Za-z0-9_]+)=(.*)$' -and (Get-Command Get-LoopsterSettingOld -ErrorAction SilentlyContinue)) {
            $o = Get-LoopsterSettingOld $Matches[1]; if ($o) { $la += "--env=$o=$($Matches[2])" }
        }
    }
    $la += "--settings-dir=$Out.settings"   # 21.2: Gemini/Qwen effort file, removed after the attempt
    $r = agents_cli $la
    try { $o = $r.Out | ConvertFrom-Json -ErrorAction Stop } catch { $o = $null }
    if ($r.Code -ne 0 -or -not $o -or -not @($o.argv).Count) {
        $why = if ($o -and $o.reason) { [string]$o.reason } else { "cli.py launch exited $($r.Code)" }
        $script:AGENT_FAULT = "$($sp.agent) unavailable ($why)"; return $null
    }
    foreach ($n in @($o.notes)) { if ("$n") { loop_log "effort: $($script:next_step) $(("$n") -replace '^effort: ', '')" } }   # S016b
    $env = @{}; if ($o.env) { foreach ($p in $o.env.PSObject.Properties) { $env[$p.Name] = [string]$p.Value } }
    $stdin = $null; if ($o.stdin) { $stdin = [System.IO.File]::ReadAllBytes([string]$o.stdin) }
    return @{ Argv = @($o.argv | ForEach-Object { [string]$_ }); Env = $env; Stdin = $stdin }
}
# agent_limit <txt> <rc>: @{Hit; Secs; Billing} from cli.py limit for the attempt's agent. Billing (kit 4.11): the
# provider whose credit or billing error ended the attempt (then Hit is $false: the step waits for the owner, not a reset).
function agent_limit {
    param([string]$Txt, [int]$Rc)
    $r = agents_cli @('limit', '--agent', $script:R_AGENT, '--txt', $Txt, '--rc', "$Rc")
    try { $o = $r.Out | ConvertFrom-Json -ErrorAction Stop } catch { return @{ Hit = $false; Secs = $null; Billing = '' } }
    $b = if ($o.PSObject.Properties['billing'] -and $o.billing) { [string]$o.billing } else { '' }
    return @{ Hit = [bool]$o.hit; Secs = $o.reset_secs; Billing = $b }
}
# agent_sample <txt> <rc>: kit 4.11: keep the first failure of this API-key agent that matched no known pattern
# (masked, loopster/.state/agent-errors/<agent>.txt, never overwritten; cli.py sample skips limits and billing itself).
function agent_sample {
    param([string]$Txt, [int]$Rc)
    $r = agents_cli @('sample', '--agent', $script:R_AGENT, '--txt', $Txt, '--loop', $script:LOOPSTER_DIR, '--rc', "$Rc", '--json')
    try { $o = $r.Out | ConvertFrom-Json -ErrorAction Stop } catch { return }
    if ($o.kept) { loop_log "agent error kept: $($script:R_AGENT) failed with text Loopster does not recognise; a masked copy is in loopster/.state/agent-errors/$($script:R_AGENT).txt" }
}
# Limit fallback (FEATURES § 6.5): CLAUDE_WAIT_END > 0 = Claude waits until then with LOOPSTER_LIMIT_FALLBACK set.
$script:CLAUDE_WAIT_END = 0; $script:CLAUDE_WAIT_OF = ''; $script:FALLBACK_ATTEMPT = $false; $script:R_AGENT = 'claude'
function fallback_ok {
    if (-not $script:LOOPSTER_LIMIT_FALLBACK -or -not $script:HAVE_PY) { return $false }
    $f = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'fallback.py')
    if (-not [System.IO.File]::Exists($f)) { return $false }
    $planned = if ($script:PLANNED_RUNG) { $script:PLANNED_RUNG } else { $script:RUNG }
    $sb = if ($script:LOOPSTER_SANDBOX) { $script:LOOPSTER_SANDBOX } else { 'off' }
    $r = Invoke-Py $f @('eligible', '--loop-dir', $script:LOOPSTER_DIR, '--step', $script:next_step, '--fallback', $script:LOOPSTER_LIMIT_FALLBACK,
        '--planned', $planned, '--ladder', $script:LOOPSTER_LADDER, '--max-rung', $script:LOOPSTER_LIMIT_FALLBACK_MAX_RUNG,
        "--pin-re=$($script:LOOPSTER_RUNG_TRIAL_PIN_RE)", '--sandbox', $sb)
    return $r.Code -eq 0
}
function claude_wait {
    $waitS = $script:CLAUDE_WAIT_END - (now_s)
    if ($waitS -le 0) { $script:CLAUDE_WAIT_END = 0; return }
    $st = if ($script:next_step) { $script:next_step } else { '?' }
    loop_log "account usage limit reached; waiting $([long][math]::Floor(($waitS + 59) / 60)) min (until $(hhmm_utc $script:CLAUDE_WAIT_END)), then retrying step $st (wait $(if ($script:CLAUDE_WAIT_OF) { $script:CLAUDE_WAIT_OF } else { '1' }))."
    wait_state_set 'usage' "$($script:CLAUDE_WAIT_END)" 'usage limit'
    notify_wait 'usage_wait' $waitS $script:CLAUDE_WAIT_END
    while ((now_s) -lt $script:CLAUDE_WAIT_END) {
        schedule_due
        if (stop_requested) { break }
        Start-Sleep -Seconds ([math]::Max(1, [math]::Min($script:CLAUDE_WAIT_END - (now_s), 15)))
    }
    wait_state_clear
    if ((now_s) -ge $script:CLAUDE_WAIT_END) { $script:CLAUDE_WAIT_END = 0 }
}

# record_attempt <outcome> [extra k=v ...]: one line in loopster/metrics.jsonl (Python only).
# Program briefs (kit 4.2, FEATURES 15.2-15.3; runner.sh brief_prepare). Before every attempt (serial, and each
# parallel dispatch). A program without a `Brief:` line in its TASKS header gets nothing: no Python call, file, log
# line, prompt text or metrics field (4.1 byte for byte). Otherwise BRIEF_REC = brief=on|stale|off; on and stale
# also set BRIEF_ENV (LOOPSTER_BRIEF_FILE, LOOPSTER_BRIEF_TOPIC) and BRIEF_PROMPT, and loopster/.state/brief-stale holds the
# stale report (removed when fresh). A brief is not a safety feature: it never makes the runner wait.
# Knowledge files (16.4-16.5): brief.py stale also reports the stale knowledge entries the step's topic and the
# shared part point to (a second block of the report; the log line lists them as <file>#<anchor> after the source
# keys); LOOPSTER_KNOWLEDGE=0 passes --no-knowledge.
function brief_off {
    param([string]$Reason)
    $script:BRIEF_REC = @('brief=off')
    Remove-Item -LiteralPath ([System.IO.Path]::Combine($script:STATE_DIR, 'brief-stale')) -Force -ErrorAction SilentlyContinue
    if (-not $Reason) { return }
    $key = "|$($script:program):$Reason|"
    if (-not $script:BRIEF_OFF.Contains($key)) { loop_log "brief: off ($Reason)"; $script:BRIEF_OFF += $key }
}
function brief_paragraph {
    param([string]$File)
    return "`n`nBrief mode: this program has a brief ($File). In procedure step 2, run " + '`python3 -B loopster/engine/brief.py topic <step id>`' + ' instead of reading loopster/RULES.md and the TASKS header in full; in step 7 its output replaces the Context loading reads.'
}
function brief_prepare {
    $script:BRIEF_PROMPT = ''; $script:BRIEF_ENV = [ordered]@{}; $script:BRIEF_REC = @()
    $f = brief_of $script:TASKS_FILE
    if (-not $f) { return }
    if ("$($script:LOOPSTER_BRIEF)" -eq '0') { brief_off ''; return }
    if (-not [System.IO.File]::Exists([System.IO.Path]::Combine($script:REPO_ROOT, $f))) { brief_off "missing $f"; return }
    $bp = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'brief.py')
    if (-not (Get-Python).Count -or -not [System.IO.File]::Exists($bp)) { brief_off 'needs python3 and loopster/engine/brief.py'; return }
    $a = @('stale', '--repo', $script:REPO_ROOT, '--brief', [System.IO.Path]::Combine($script:REPO_ROOT, $f))
    if ($script:next_step) { $a += @('--step', $script:next_step) }
    $a += @('--write', [System.IO.Path]::Combine($script:STATE_DIR, 'brief-stale'), '--json')
    if ("$($script:LOOPSTER_KNOWLEDGE)" -eq '0') { $a += '--no-knowledge' }
    $r = Invoke-Py $bp $a
    $state = switch ($r.Code) { 0 { 'on' } 1 { 'stale' } default { '' } }
    if ($r.Code -eq 3) { brief_off "$f missing or not a brief"; return }
    if (-not $state) { brief_off "brief.py stale failed (exit $($r.Code))"; return }
    try { $js = "$($r.Out)" | ConvertFrom-Json -ErrorAction Stop } catch { $js = $null }
    $topic = if ($js -and $js.topic) { [string]$js.topic } else { '' }
    $st = if ($script:next_step) { $script:next_step } else { '?' }
    if ($state -eq 'stale') {
        $keys = if ($js) {
            @(@($js.stale | Where-Object { $_ } | ForEach-Object { [string]$_.key }) +
              @($js.knowledge | Where-Object { $_ } | ForEach-Object { "$($_.file)#$($_.anchor)" })) -join ', '
        } else { '' }
        if ($script:BRIEF_KEYS -ne "$($script:program):$keys") { loop_log "brief: stale $st ($keys)$($script:WSFX)" }
        $script:BRIEF_KEYS = "$($script:program):$keys"
    }
    else {
        if ($script:BRIEF_KEYS) { loop_log "brief: fresh $st$($script:WSFX)" }
        $script:BRIEF_KEYS = ''
    }
    $script:BRIEF_REC = @("brief=$state")
    $script:BRIEF_ENV = [ordered]@{ LOOPSTER_BRIEF_FILE = $f; LOOPSTER_BRIEF_TOPIC = $topic }
    $script:BRIEF_PROMPT = brief_paragraph $f
}
# Tests level (kit 4.7, OWNER-UX 6n; runner.sh tests_prepare). tests_resolve before every attempt (serial, and
# each parallel dispatch, which writes tests=/tests_from= into the worker file): engine/testlevel.py resolves the
# step's level (an owner override of the step, its topic or the program, 6n.1, else its {tests:...} tag, else LOOPSTER_TESTS_AT_REVIEW for a review or release step, else LOOPSTER_TESTS).
# tests_apply puts it in the worker's environment (LOOPSTER_TESTS_LEVEL) and one prompt line, carried on BRIEF_ENV and
# BRIEF_PROMPT; the serial runner calls it after brief_prepare, a parallel worker after restoring the brief.
function tests_resolve {
    $script:TESTS_LEVEL = "$($script:LOOPSTER_TESTS)"; if (-not $script:TESTS_LEVEL) { $script:TESTS_LEVEL = 'smart' }
    $script:TESTS_FROM = 'LOOPSTER_TESTS'
    $tp = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'testlevel.py')
    if (-not $script:next_step -or -not (Get-Python).Count -or -not [System.IO.File]::Exists($tp)) { return }
    $ar = "$($script:LOOPSTER_TESTS_AT_REVIEW)"; if (-not $ar) { $ar = 'full' }
    $pa = @('level', '--tasks', $script:TASKS_FILE, '--step', $script:next_step, '--loop', $script:LOOPSTER_DIR, '--setting', $script:TESTS_LEVEL, '--at-review', $ar)
    if ($script:program) { $pa += @('--program', $script:program) }
    $r = Invoke-Py $tp $pa
    $o = "$($r.Out)".Trim()
    if ($r.Code -eq 0 -and $o -match '^(\S+) (\S+)$') { $script:TESTS_LEVEL = $Matches[1]; $script:TESTS_FROM = $Matches[2] }
}
# attempt_cap (kit 4.12.1, FULL-TEST-CAP.md 3; runner.sh attempt_cap): the safety cap of the attempt
# about to start, right after tests_resolve (serial and each parallel dispatch): LOOPSTER_FULL_TEST_TIMEOUT when the
# step's level is full and the setting is longer than ITERATION_TIMEOUT; else ITERATION_TIMEOUT (TIMEOUT_SECS stays
# the plain value).
$script:ATTEMPT_CAP = ''; $script:ATTEMPT_CAP_SECS = 0; $script:ATTEMPT_FULL = 0
function attempt_cap {
    $script:ATTEMPT_CAP = $script:ITERATION_TIMEOUT; $script:ATTEMPT_CAP_SECS = $script:TIMEOUT_SECS; $script:ATTEMPT_FULL = 0
    if ("$($script:TESTS_LEVEL)" -cne 'full' -or -not "$($script:LOOPSTER_FULL_TEST_TIMEOUT)") { return }
    $s = to_seconds $script:LOOPSTER_FULL_TEST_TIMEOUT
    if ($s -le $script:TIMEOUT_SECS) { return }
    $script:ATTEMPT_CAP = $script:LOOPSTER_FULL_TEST_TIMEOUT; $script:ATTEMPT_CAP_SECS = $s; $script:ATTEMPT_FULL = 1
    loop_log "full-test step $(if ($script:next_step) { $script:next_step } else { '?' }): safety cap $($script:ATTEMPT_CAP) (LOOPSTER_FULL_TEST_TIMEOUT)$($script:WSFX)"
}
function tests_apply {
    param([string]$Level, [string]$From)
    $script:BRIEF_ENV['LOOPSTER_TESTS_LEVEL'] = $Level
    $script:BRIEF_PROMPT += "`n`nTests for this step: $Level (set by $From). loopster/PROMPT.md " + [char]0xA7 + ' "Tests level" says what each level runs.'
    # kit 4.7 (FEATURES 18.1 "The proposer"): LOOPSTER_PITFALLS_PROPOSE=1 gives a review step one prompt line
    $pf = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'pitfalls.py')
    if ("$($script:LOOPSTER_PITFALLS_PROPOSE)" -eq '1' -and "$($script:LOOPSTER_PITFALLS)" -cne 'off' -and $script:next_step -and [System.IO.File]::Exists($pf) -and (Get-Python).Count) {
        $r = Invoke-Py $pf @('prompt', '--tasks', $script:TASKS_FILE, '--step', "$($script:next_step)")
        $o = "$($r.Out)".Trim()
        if ($r.Code -eq 0 -and $o) { $script:BRIEF_PROMPT += "`n`n$o" }
    }
    # kit 4.7 (FEATURES 18.2 "The runner"): the retry of a step whose newest attempt was looping gets one line
    $gp = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'guard.py')
    $mf = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'metrics.jsonl')
    if ("$($script:LOOPSTER_GUARD)" -eq '1' -and $script:next_step -and [System.IO.File]::Exists($gp) -and [System.IO.File]::Exists($mf) -and
        (Select-String -LiteralPath $mf -SimpleMatch '"guard_looping":1' -Quiet) -and (Get-Python).Count) {
        $r = Invoke-Py $gp @('prompt', '--state', $script:GUARD_STATE, '--metrics', $mf, '--program', "$($script:program)", '--step', "$($script:next_step)")
        $o = "$($r.Out)".Trim()
        if ($r.Code -eq 0 -and $o) { $script:BRIEF_PROMPT += "`n`n$o" }
    }
}
# The attempt record (FEATURES 20.1): the account label (20.3) and the person (20.4) every metrics line counts for,
# passed as record pairs; metrics.py record fills agent, provider, model, model_id and effort itself.
$script:ATTEMPT_ACCOUNT = 'default'; $script:ATTEMPT_ACTOR = 'unknown'
# attempt_actor: the active program's `Queued-by:` (20.4; header lines only, cheap), else unknown; also kept in
# $script:ATTEMPT_ACTOR.
function attempt_actor {
    $a = 'unknown'
    try {
        foreach ($l in @(Get-Content -LiteralPath $script:TASKS_FILE -TotalCount 40 -Encoding UTF8 -ErrorAction Stop)) {
            if ($l.StartsWith('## ')) { break }
            if ($l -cmatch '^Queued-by:[ \t]*([A-Za-z0-9_.:@-]{1,64})[ \t]*$') { $a = $Matches[1]; break }
        }
    } catch { }
    $script:ATTEMPT_ACTOR = $a
    return $a
}
function record_attempt {
    param([string]$Outcome, [string[]]$Extra = @(), [switch]$NoNotify)
    if (-not $script:HAVE_PY) { return }
    $st = if ($script:next_step) { $script:next_step } else { '?' }
    $k = attempt_get $script:program $st
    $f = [ordered]@{
        program = $script:program; step = $st; rung = $script:RUNG; base_rung = $script:BASE_RUNG
        model = $script:RUNG.Split('-')[0]; effort = $script:RUNG.Substring($script:RUNG.IndexOf('-') + 1)
        attempt = $script:ATTEMPT; resumed = $script:resume_used; rc = $script:rc; started = $script:start; ended = (now_s); secs = $script:elapsed
        est_secs = $script:est_secs; est_tokens = $script:est_tokens; est_source = $script:est_src; outcome = $Outcome; continues = $k.Conts
        tag_rung = $script:BASE_RUNG; trial_arm = $(if ($script:TRIAL_ARM) { $script:TRIAL_ARM } else { 'off' })
        account = $script:ATTEMPT_ACCOUNT; actor = (attempt_actor)
    }
    if ($script:LOOPSTER_SANDBOX -and $script:LOOPSTER_SANDBOX -ne 'off') { $f['sandbox'] = $script:LOOPSTER_SANDBOX }
    if ($script:RUNG.Contains(':')) {
        $sp = rung_split $script:RUNG
        if ($sp) { $f['model'] = $sp.model; $f['effort'] = $sp.effort; $f['agent'] = $sp.agent }
    }
    if ($script:FALLBACK_ATTEMPT) { $f['fallback'] = '1' }
    if ($script:TIER) { $f['tier'] = $script:TIER }   # kit 4.8 (21.1): tier-tagged steps only
    if ($script:TRIAL_ARM -ceq 'shifted') { $tv = trial_vendor_rung; if ($tv.Count -ge 1 -and $tv[0] -ceq $script:RUNG) { $f['trial'] = 'vendor' } }   # 21.5
    if ($script:TESTS_LEVEL) { $f['tests'] = $script:TESTS_LEVEL; $f['tests_from'] = $script:TESTS_FROM }   # kit 4.7 (6n.1)
    # loop guard (FEATURES 18.3): its four fields, only when it fired in this attempt (state written since start)
    $grec = @(); $gs = $GUARD_STATE   # par_finish's own value when it calls (a parallel worker's file), else the script's
    if ($gs -and [System.IO.File]::Exists($gs) -and (Select-String -LiteralPath $gs -SimpleMatch '"trigger":"' -Quiet)) {
        $r = Invoke-Py ([System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'guard.py')) @('summary', '--state', $gs, '--since', "$($script:start)")
        if ($r.Code -eq 0) { $grec = @("$($r.Out)" -split "`r?`n" | Where-Object { $_ -match '^guard_[a-z]+=' }) }
    }
    $info = if ($script:info) { $script:info } else { '-' }
    [void](metrics_record $info $f (@($script:SKIP_REC) + @($script:RET_REC) + @($script:BRIEF_REC) + @($grec) + @($Extra)))
    if (-not $NoNotify) { notify_after_attempt $Outcome }
    pitfalls_after_attempt
}

# pitfalls_after_attempt (kit 4.7, FEATURES 18.1 "The runner"; runner.sh pitfalls_after_attempt): after every
# attempt that ends, once its metrics line is recorded (parallel: after the merge, on the main tree),
# engine/pitfalls.py mines it (no model call) and prints the rows to relay (log, event, file, msg, tab-separated).
# The runner logs, notifies and commits exactly the files named (facts.md, the owner queue). An error or a run over
# 5 s: one `pitfalls: ...; skipped` line per program. LOOPSTER_PITFALLS=off: never called.
$script:PIT_ERR_PROG = $null; $script:PIT_DIRTY_PROG = $null
function pitfalls_after_attempt {
    if ("$($script:LOOPSTER_PITFALLS)" -ceq 'off' -or -not $script:HAVE_PY) { return }
    $pf = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'pitfalls.py')
    if (-not [System.IO.File]::Exists($pf)) { return }
    $prog = if ($script:program) { "$($script:program)" } else { '?' }
    $st = if ($script:next_step) { "$($script:next_step)" } else { '?' }
    $r = $null
    try { $r = Invoke-Py $pf @('apply', '--runner', '--program', $prog, '--step', $st, '--queue', $script:LOOPSTER_OWNER_QUEUE, '--repo', $script:REPO_ROOT) } catch { $r = $null }
    if (-not $r -or $r.Code -ne 0) {
        $e = if ($r) { @(("$($r.Err)" -split "`r?`n") | Where-Object { $_ } | Select-Object -First 1) -join '' } else { '' }
        $e = $e -replace '^pitfalls\.py: ', ''
        if (-not $e) { $e = if ($r) { "exit $($r.Code)" } else { 'could not start python' } }
        if ($script:PIT_ERR_PROG -cne "$($script:program)") { loop_log "pitfalls: $e; skipped" }
        $script:PIT_ERR_PROG = "$($script:program)"
        return
    }
    $files = @(); $msg = ''
    foreach ($l in ("$($r.Out)" -split "`r?`n")) {
        if (-not $l) { continue }
        $p = $l.Split("`t")
        switch -CaseSensitive ($p[0]) {
            'log' {
                $t = $p[1]
                if ($t.StartsWith('pitfalls: ') -and $t.EndsWith('; skipped')) {
                    if ($script:PIT_ERR_PROG -ceq "$($script:program)") { continue }
                    $script:PIT_ERR_PROG = "$($script:program)"
                } elseif ($t.StartsWith('pitfalls: ')) {
                    if ($script:PIT_DIRTY_PROG -ceq "$($script:program)") { continue }
                    $script:PIT_DIRTY_PROG = "$($script:program)"
                }
                loop_log $t
            }
            'event' { notify_event $p[1] "$($script:next_step)" '' $(if ($p.Count -gt 2) { $p[2] } else { '' }) }
            'file' { $files += $p[1] }
            'msg' { $msg = $p[1] }
        }
    }
    if ($files.Count -gt 0) {
        runner_commit_begin $msg $files
        if (loop_commit $msg $files) { runner_commit_end }
        else { loop_log "pitfalls: could not commit $($files -join ' '); they stay in the working tree (the next start commits them)" }
    }
    if ($script:LOOPSTER_NOTIFY -ceq 'on') { $script:NOTIFY_OQ_LINES = owner_queue_lines }
}

# Notifications (kit 4.1, FEATURES § 7.4; runner.sh notify_bg): with LOOPSTER_NOTIFY=on an event goes to
# loopster/engine/notify.py in a detached process (Start-Detached: no window, output discarded); the runner never
# waits for it and ignores its status. Off = no call at all.
function notify_bg {
    param([string[]]$A)
    if ($script:LOOPSTER_NOTIFY -cne 'on' -or -not $script:HAVE_PY) { return }
    $nf = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'notify.py')
    if (-not [System.IO.File]::Exists($nf)) { return }
    try {
        $py = Get-Python
        if (-not $py.Count) { return }
        $null = Start-Detached $py[0] (@($py | Select-Object -Skip 1) + @('-B', $nf, '--loop', $script:LOOPSTER_DIR) + $A) $(if ($IsWindows) { 'NUL' } else { '/dev/null' })
    } catch { }
}
function notify_event {
    param([string]$Ev, [string]$Step = '', [string]$Until = '', [string]$Detail = '')
    $script:NOTIFY_SENT = $true
    $a = @('emit', '--event', $Ev, '--program', "$($script:program)")
    if ($Step) { $a += @('--step', $Step) }
    if ($Until) { $a += @('--until', $Until) }
    if ($Detail) { $a += @('--detail', $Detail) }
    notify_bg $a
}
# OWNER-UX 6d.3 (kit 4.7): once a day (engine/signin.py keeps its clock in loopster/.state/signin.json and runs only
# `claude auth status`, never a model), warn 3 days before the Claude Code sign-in expires: `sign-in expiring:` log
# line, one committed owner-queue line and the signin_expiring event; the web banner reads the state file.
# SIGNIN_CHECK=0 turns it off (the self-test's stand-in claude).
function signin_daily {
    if ("$env:SIGNIN_CHECK" -eq '0' -or -not $script:HAVE_PY) { return }
    $sp = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'signin.py')
    if (-not [System.IO.File]::Exists($sp)) { return }
    $r = $null
    try { $r = Invoke-Py $sp @('daily', '--loop', $script:LOOPSTER_DIR, '--claude', $script:CLAUDE_BIN, '--program', "$($script:program)") } catch { return }
    if (-not $r -or $r.Code -ne 0) { return }
    $lines = @(("$($r.Out)" -split "`r?`n") | Where-Object { $_ })
    if ($lines.Count -lt 2) { return }
    $q = $lines[1]; $dot = " $([char]0xB7) "
    $parts = $q -split [regex]::Escape($dot)
    $what = if ($parts.Count -ge 2) { $parts[1].Trim() } else { 'Claude Code sign-in ends soon' }
    loop_log "sign-in expiring: $what; run claude setup-token (unattended machines) or claude, then /login"
    $qf = [System.IO.Path]::Combine($script:REPO_ROOT, $script:LOOPSTER_OWNER_QUEUE)
    $have = $false
    if ([System.IO.File]::Exists($qf)) { $have = ([System.IO.File]::ReadAllText($qf)).Contains($q) }
    if (-not $have) {
        $msg = 'chore(loopster): sign-in expiring'
        runner_commit_begin $msg @($script:LOOPSTER_OWNER_QUEUE)
        if (owner_queue_add $q) {
            if (loop_commit $msg @($script:LOOPSTER_OWNER_QUEUE)) { runner_commit_end }
            else { loop_log "could not commit the owner queue $($script:LOOPSTER_OWNER_QUEUE); it stays in the working tree" }
        } else { runner_commit_end; loop_log "could not write the owner queue $($script:LOOPSTER_OWNER_QUEUE)" }
    }
    notify_event 'signin_expiring' '' '' $what
}
function notify_wait { # <event> <wait seconds> <until epoch>: usage waits of 30 minutes or more only (FEATURES § 7.2)
    param([string]$Ev, [long]$Secs, [long]$Until)
    if ($Ev -ceq 'usage_wait' -and $Secs -lt 1800) { return }
    notify_event $Ev "$($script:next_step)" "$Until"
}
function owner_queue_lines {
    $f = [System.IO.Path]::Combine($script:REPO_ROOT, $script:LOOPSTER_OWNER_QUEUE)
    if (-not [System.IO.File]::Exists($f)) { return 0 }
    return @(Read-LoopLines $f).Count
}
# notify_after_attempt <outcome>: the attempt's own event, a line added to the owner queue since the last
# check, else a flush so quiet hours and digests end without a new event.
function notify_after_attempt {
    param([string]$Outcome)
    if ($script:LOOPSTER_NOTIFY -cne 'on') { return }
    $script:NOTIFY_SENT = $false
    if ($Outcome -ceq 'done') { notify_event 'step_done' "$($script:next_step)" }
    elseif ($Outcome -ceq 'merge_conflict' -or $Outcome -ceq 'verify_failed') { notify_event $Outcome "$($script:next_step)" }
    $n = owner_queue_lines
    if ($n -gt $script:NOTIFY_OQ_LINES) {
        $last = @(Read-LoopLines ([System.IO.Path]::Combine($script:REPO_ROOT, $script:LOOPSTER_OWNER_QUEUE)) | Select-Object -Last 1)
        notify_event 'owner_queue' "$($script:next_step)" '' "$($last -join '')"
    }
    $script:NOTIFY_OQ_LINES = $n
    if (-not $script:NOTIFY_SENT) { notify_bg @('flush') }
}

# ---- program archive and queue (runner.sh/lib.sh advance_program; controls come with S019) ----------
# advance_program: 0 = an active program has unchecked steps, 1 = nothing left, 2 = stop after the program
# just archived (.state/owner_stop_after_program).
$script:STOPPED_AFTER = ''; $script:STOPPED_STAY = ''
function advance_program {
    if ([System.IO.File]::Exists($script:TASKS_FILE) -and (unchecked_in $script:TASKS_FILE) -gt 0) { return 0 }
    $f = [System.IO.Path]::Combine($script:STATE_DIR, 'owner_stop_after_program')
    if ([System.IO.File]::Exists($script:TASKS_FILE)) {
        $doneSlug = program_slug $script:TASKS_FILE
        archive_active_program
        if ([System.IO.File]::Exists($f)) {
            $want = kv 'program' $f
            if ($want -eq 'current' -or ($want -and $want -eq $doneSlug)) {
                if (@(Read-LoopLines $f) -ccontains 'stay=1') { stop_flag_set; $script:STOPPED_STAY = '1' }
                Remove-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue
                $script:STOPPED_AFTER = $doneSlug
                return 2
            }
        }
    }
    $next = next_queued
    if (-not $next) { return 1 }
    # kit 4.2: a queued brief (loopster/queue/briefs/<slug>.md) moves to loopster/briefs/ with the start (15.3)
    $qb = [System.IO.Path]::Combine($script:QUEUE_DIR, 'briefs', "$(program_slug $next).md")
    if (-not [System.IO.File]::Exists($qb)) { $qb = '' }
    # kit 4.10 (FEATURES 22.1): adoption, before install_program copies the queued file
    if ((adopt_program $next) -eq 3) { return 0 }
    if (install_program $next $qb) {
        Remove-Item -LiteralPath $next -Force
        if ($qb) { Remove-Item -LiteralPath $qb -Force -ErrorAction SilentlyContinue }
        return 0
    }
    return 1
}

# ---- adoption (kit 4.10, FEATURES 22; lib.sh adopt_program) ---------------------------------------------
# adopt_program <queued file>: the knowledge rule and the brief rule for the program about to start (adopt.py plan).
# Returns 3 when the bootstrap knowledge-files was installed instead (the queued file and its queued brief stay
# queued); otherwise 0, with S000b written into the queued file when the brief rule applied. LOOPSTER_ADOPT=off: no
# Python call and nothing logged (4.9 bytes). A missing or failing adopt.py never stops a start (22.5).
function adopt_program {
    param([string]$Next)
    if ((Get-Ctl 'LOOPSTER_ADOPT') -ceq 'off') { return 0 }
    $slug = program_slug $Next
    $eng = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'adopt.py')
    if (-not (Get-Python).Count) { loop_log "adopt: skipped for $slug (no python3)"; return 0 }
    if (-not [System.IO.File]::Exists($eng)) { loop_log "adopt: skipped for $slug (adopt.py missing)"; return 0 }
    $r = Invoke-Py $eng @('plan', '--repo', $script:REPO_ROOT, '--program-file', $Next, '--json')
    if ($r.Code -ne 0) { loop_log "adopt: skipped for $slug (adopt.py exit $($r.Code))"; return 0 }
    $k = $null; $b = $null; $n = '0'; $mn = ''
    try {
        $js = "$($r.Out)" | ConvertFrom-Json -ErrorAction Stop
        $k = $js.knowledge; $b = $js.brief
        if ($null -eq $k -or $null -eq $b -or $null -eq $k.needed) { throw 'no plan' }
        if ($js.PSObject.Properties['open_steps'] -and $js.open_steps) { $n = "$($js.open_steps)" }
        if ($b.PSObject.Properties['min']) { $mn = "$($b.min)" }
    } catch { loop_log "adopt: skipped for $slug (adopt.py exit 4)"; return 0 }
    $km = @($k.missing | Where-Object { $_ }) -join ', '
    if ($k.needed -eq $true) {
        [void][System.IO.Directory]::CreateDirectory($script:STATE_DIR)
        $f = [System.IO.Path]::Combine($script:STATE_DIR, 'adopt-knowledge.md')
        $kr = Invoke-Py $eng @('knowledge-program', '--repo', $script:REPO_ROOT, '--out', $f)
        if ($kr.Code -eq 0) {
            loop_log "adopt: knowledge files first (missing: $km)"
            [void](install_program $f '')
            Remove-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue
            return 3
        }
        Remove-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue
        loop_log "adopt: skipped for $slug (knowledge-program failed)"; return 0
    }
    if ("$($k.reason)" -ceq 'ran-before') {
        loop_log "adopt: knowledge files still missing after knowledge-files (missing: $km); not run again"
        $q = "knowledge files still missing after the knowledge-files program (missing: $km) ·"
        $oq = [System.IO.Path]::Combine($script:REPO_ROOT, $script:LOOPSTER_OWNER_QUEUE)
        $have = [System.IO.File]::Exists($oq) -and [System.IO.File]::ReadAllText($oq).Contains("· $q")
        if (-not $have) {
            $d = [DateTime]::UtcNow.ToString('yyyy-MM-dd', [System.Globalization.CultureInfo]::InvariantCulture)
            if (owner_queue_add "- $d · $q $slug adopt · owner: build them by hand (python3 -B loopster/engine/adopt.py knowledge-program --out <file>, then loopster/new_program.sh knowledge-files <file>) or set LOOPSTER_ADOPT off · meanwhile: programs start without them") { $script:ADOPT_OQ = '1' }
            else { loop_log "could not write the owner queue $($script:LOOPSTER_OWNER_QUEUE)" }
        }
    }
    if ($b.needed -eq $true) {
        $br = Invoke-Py $eng @('brief-step', $slug, '--repo', $script:REPO_ROOT, '--insert', $Next)
        if ($br.Code -eq 0) { loop_log "adopt: brief step S000b for $slug ($n open steps)" }
        else { loop_log "adopt: skipped for $slug (adopt.py exit $($br.Code))" }
    }
    elseif ("$($b.reason)" -ceq 'below-min') { loop_log "adopt: no brief step for $slug ($n open steps < $mn)" }
    return 0
}

# ---- tick bookkeeping ----------------------------------------------------------------------------
function head_has_tick {
    param([string]$Step)
    $r = Invoke-Git @('show', 'HEAD:loopster/TASKS.md')
    if ($r.Code -ne 0) { return $false }
    $re = '^- \[x\] \*\*' + [regex]::Escape($Step) + '\*\*'
    foreach ($l in ($r.Out -split "`n")) { if ($l.TrimEnd("`r") -cmatch $re) { return $true } }
    return $false
}
function untick_uncommitted {
    param([string]$Step)
    if (-not (step_line_is $Step 'x')) { return }
    if (head_has_tick $Step) { return }
    $re = '^- \[x\] \*\*' + [regex]::Escape($Step) + '\*\*'
    $sb = [System.Text.StringBuilder]::new()
    foreach ($l in (Read-LoopLines $script:TASKS_FILE)) {
        if ($l -cmatch $re) { $l = '- [ ]' + $l.Substring(5) }
        [void]$sb.Append("$l`n")
    }
    Write-LoopFile $script:TASKS_FILE $sb.ToString()
    loop_log "un-ticked ${Step}: its tick was never committed"
}
function step_text_marker {
    # step_text_marker <text> <marker regex>: a line that holds only the marker (surrounding blanks allowed).
    param([string]$Text, [string]$Re)
    foreach ($l in ($Text -split "`n")) { if ($l.TrimEnd("`r") -cmatch "^\s*$Re\s*$") { return $true } }
    return $false
}
function New-RawFile {
    $tmp = [System.IO.Path]::GetTempPath()
    $chars = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'
    for ($i = 0; $i -lt 100; $i++) {
        $n = -join (1..6 | ForEach-Object { $chars[[System.Security.Cryptography.RandomNumberGenerator]::GetInt32($chars.Length)] })
        $p = [System.IO.Path]::Combine($tmp, "claude-loop-iter.$n")  # names: old
        try { $fs = [System.IO.FileStream]::new($p, 'CreateNew', 'Write'); $fs.Dispose(); return $p } catch [System.IO.IOException] { }
    }
    die 'cannot create a temp file for the worker output'
}
function activity_keep {
    # activity_keep <raw> <program> <step> <attempt> [rung] (kit 4.5, OWNER-UX 6f; runner.sh activity_keep): the
    # attempt's stream kept as loopster/.state/activity/<program>/<step>-a<n>.jsonl.gz (gzip, LOOPSTER_ACTIVITY_MAX_MB cap, a
    # summary beside it); streams older than LOOPSTER_ACTIVITY_KEEP_DAYS removed (never the running program's). Best
    # effort: a failure never changes the attempt's outcome. Only the runner's own temp files, before drop_raw.
    param([string]$Raw, [string]$Program, [string]$Step, [string]$Attempt, [string]$Rung = '')
    if (-not $Raw -or -not [System.IO.Path]::GetFileName($Raw).StartsWith('claude-loop-iter.')) { return }  # names: old
    if (-not $script:HAVE_PY -or -not $Step -or -not [System.IO.File]::Exists($Raw) -or (Get-Item -LiteralPath $Raw).Length -eq 0) { return }
    $eng = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'activity.py')
    if (-not [System.IO.File]::Exists($eng)) { return }
    if (-not $Rung) { $Rung = "$($script:RUNG)" }
    if (-not $Attempt) { $Attempt = '1' }
    $r = Invoke-Py $eng @('keep', '--loop', $script:LOOPSTER_DIR, '--raw', $Raw, '--program', $Program, '--step', $Step, '--attempt', $Attempt,
        '--rung', $Rung, '--max-mb', "$($script:LOOPSTER_ACTIVITY_MAX_MB)", '--keep-days', "$($script:LOOPSTER_ACTIVITY_KEEP_DAYS)")
    if ($r.Code -ne 0) { loop_log "could not keep the stream of $Step attempt $Attempt (engine/activity.py keep)" }
}
function drop_raw {
    param([string]$Raw)
    if ([System.IO.Path]::GetFileName($Raw).StartsWith('claude-loop-iter.')) {  # names: old
        foreach ($x in $Raw, "$Raw.txt", "$Raw.info", "$Raw.err") { Remove-Item -LiteralPath $x -Force -ErrorAction SilentlyContinue }
    }
}
function dirty_list_text {
    # git status --porcelain=v1 entries (renames: the new path only), one per line (dirty_list).
    $r = Invoke-Git @('status', '--porcelain=v1', '-z', '--untracked-files=all')
    if ($r.Code -ne 0) { return '' }
    $sb = [System.Text.StringBuilder]::new(); $skip = $false
    foreach ($e in ($r.Out -split "`0")) {
        if ($skip) { $skip = $false; continue }
        if ($e.Length -lt 3) { continue }
        if ($e.Substring(0, 2) -cmatch '^(R.|C.|.R|.C)$') { $skip = $true }
        if ($e.Contains("`n")) { continue }
        [void]$sb.Append("$e`n")
    }
    return $sb.ToString()
}

# ---- part 2: outcomes and recovery (runner.sh / lib.sh, S018) ----------------------------------------
$script:EM = [string][char]0x2014
$script:MD = [string][char]0x00B7
$script:BASELINE_FILE = [System.IO.Path]::Combine($script:STATE_DIR, 'baseline.dirty')
$script:INTERRUPTS_FILE = [System.IO.Path]::Combine($script:STATE_DIR, 'interrupts')
$script:WAIT_FILE = [System.IO.Path]::Combine($script:STATE_DIR, 'wait')
$script:ENV_FAULT_RE = 'API Error|ECONNREFUSED|ENOTFOUND|ETIMEDOUT|ECONNRESET|EAI_AGAIN|fetch failed|socket hang up|[Oo]verloaded|(HTTP|status|API Error:?) ?5[0-9][0-9]'
function tail_lines {
    param([string]$Path, [int]$N = 5)
    $l = @(Read-LoopLines $Path)
    if ($l.Count -le $N) { return $l }
    return $l[($l.Count - $N)..($l.Count - 1)]
}
function hhmm_utc { param([long]$Epoch) return [DateTimeOffset]::FromUnixTimeSeconds($Epoch).UtcDateTime.ToString('HH:mm', [Globalization.CultureInfo]::InvariantCulture) + ' UTC' }
function utc_of {
    param([string]$Epoch)
    $n = 0L
    if (-not [long]::TryParse($Epoch, [ref]$n)) { return $Epoch }
    return [DateTimeOffset]::FromUnixTimeSeconds($n).UtcDateTime.ToString('yyyy-MM-dd HH:mm', [Globalization.CultureInfo]::InvariantCulture) + ' UTC'
}
function wait_state_set {
    # wait_state_set <kind> <until epoch|0> <reason>: .state/wait for status.py, the dashboard and the page.
    param([string]$Kind, [string]$Until, [string]$Reason)
    $since = ''
    if ((kv 'kind' $script:WAIT_FILE) -ceq $Kind) { $since = kv 'since' $script:WAIT_FILE }
    if (-not $since) { $since = now_s }
    Write-LoopFile $script:WAIT_FILE "kind=$Kind`nuntil=$Until`nreason=$Reason`nsince=$since`n"
}
function wait_state_clear { Remove-Item -LiteralPath $script:WAIT_FILE -Force -ErrorAction SilentlyContinue }

# usage_limit_hit <worker text>: the session ended on an account usage / rate limit (last 5 lines).
function usage_limit_hit {
    param([string]$Txt)
    foreach ($l in (tail_lines $Txt 5)) { if ($l -match '(hit|reached|exceeded) your .*limit|usage limit|rate limit') { return $true } }
    return $false
}
# limit_reset_seconds <worker text>: seconds until the reset the message names (+60 s, at most 6 h); '' when no
# reset time can be read. Reads the forms GNU date reads in these messages: "3pm", "3:30 pm", "15:00", optionally
# after a month and day ("Dec 3 5am"; with a comma GNU date fails, so this does too); the zone in parentheses
# (IANA name), else UTC. Other forms give '' (the fallback wait), as in runner.sh.
function limit_reset_seconds {
    param([string]$Txt)
    $line = ''
    foreach ($l in (tail_lines $Txt 5)) { foreach ($m in [regex]::Matches($l, '(?i)resets? (at )?[^\u00B7]*')) { $line = $m.Value } }
    if (-not $line) { return '' }
    $when = [regex]::Replace($line, '^[Rr]esets? (at )?', '')
    $when = ([regex]::new('\([^)]*\)')).Replace($when, '', 1).TrimEnd()
    $tz = ''; $tm = [regex]::Match($line, '^.*\(([^)]*)\).*$'); if ($tm.Success) { $tz = $tm.Groups[1].Value }
    $zone = [TimeZoneInfo]::Utc
    if ($tz) { try { $zone = [TimeZoneInfo]::FindSystemTimeZoneById($tz) } catch { $zone = [TimeZoneInfo]::Utc } }
    $m = [regex]::Match($when, '^(?i)(?:([a-z]{3,9})\s+(\d{1,2})\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?$')
    if (-not $m.Success) { return '' }
    $h = [int]$m.Groups[3].Value; $mi = if ($m.Groups[4].Success) { [int]$m.Groups[4].Value } else { 0 }
    if ($m.Groups[5].Success) {
        if ($h -lt 1 -or $h -gt 12) { return '' }
        $pm = $m.Groups[5].Value -ieq 'pm'
        if ($h -eq 12) { $h = 0 }; if ($pm) { $h += 12 }
    }
    if ($h -gt 23 -or $mi -gt 59) { return '' }
    $local = [TimeZoneInfo]::ConvertTimeFromUtc([DateTime]::UtcNow, $zone)
    $day = $local.Date
    try {
        if ($m.Groups[1].Success) {
            $mon = [DateTime]::ParseExact($m.Groups[1].Value.Substring(0, 3), 'MMM', [Globalization.CultureInfo]::InvariantCulture).Month
            $day = [DateTime]::new($local.Year, $mon, [int]$m.Groups[2].Value)
        }
        $wall = [DateTime]::SpecifyKind($day.AddHours($h).AddMinutes($mi), [DateTimeKind]::Unspecified)
        $target = [DateTimeOffset]::new([TimeZoneInfo]::ConvertTimeToUtc($wall, $zone)).ToUnixTimeSeconds()
    } catch { return '' }
    $now = now_s
    while ($target -le $now) { $target += 86400 }
    $s = $target - $now + 60
    if ($s -gt 21600) { $s = 21600 }
    return "$s"
}
function limit_wait_seconds { param([string]$Txt) $s = limit_reset_seconds $Txt; if ($s) { return [long]$s }; return (to_seconds $script:LIMIT_FALLBACK_WAIT) }
# env_fault_text <worker text>: the error line when the last 5 lines show an API or network fault (blanks
# squeezed, the line end kept as one blank, at most 160 characters; as lib.sh prints it).
function env_fault_text {
    param([string]$Txt)
    foreach ($l in (tail_lines $Txt 5)) {
        if ($l -cmatch $script:ENV_FAULT_RE) {
            $t = [regex]::Replace("$l`n", '\s+', ' ')
            if ($t.Length -gt 160) { $t = $t.Substring(0, 160) }
            return $t
        }
    }
    return ''
}
# sandbox_start_fault <worker output>: the error line when Claude Code refused to start without its sandbox
# (last 5 lines, "Error: " dropped, blanks squeezed, at most 160 characters; as runner.sh prints it).
$script:SANDBOX_START_RE = 'sandbox required but unavailable|Refusing to start without a working sandbox'
function sandbox_start_fault {
    param([string]$Path)
    foreach ($l in (tail_lines $Path 5)) {
        if ($l -cmatch $script:SANDBOX_START_RE) {
            $t = [regex]::Replace(($l -creplace '^Error: ', '') + "`n", '\s+', ' ')
            if ($t.Length -gt 160) { $t = $t.Substring(0, 160) }
            return $t
        }
    }
    return ''
}
# env_probe_of <step>: the "- Probe: `<cmd>`" line of the step's last PROGRESS entry when it is an ENV_FAULT one.
function env_probe_of {
    param([string]$Step)
    $h = "### $Step $($script:EM) "; $on = $false; $p = ''
    foreach ($l in (Read-LoopLines $script:PROGRESS_FILE)) {
        if ($l.StartsWith($h)) { $on = $l.Contains(" $($script:EM) ENV_FAULT $($script:EM) "); $p = ''; continue }
        if ($l.StartsWith('### ')) { $on = $false; continue }
        if ($on -and $l -cmatch '^- Probe: `(.*)`\s*$') { $p = $Matches[1] }
    }
    return $p
}
function free_mb {
    param([string]$Dir)
    try { return [string][long][math]::Floor(([System.IO.DriveInfo]::new($Dir)).AvailableFreeSpace / 1048576) } catch { return '' }
}
# Invoke-Probe <command>: runs a worker's probe with bash (Git Bash on Windows) in the repository root, stdin
# closed, output discarded, at most 60 s (124 after that); 127 when no bash is found.
function Invoke-Probe {
    param([string]$Cmd)
    $bash = ''
    if ($IsWindows) { $bash = Find-GitBash }
    if (-not $bash) {
        $c = @(Get-Command bash -CommandType Application -ErrorAction SilentlyContinue)
        if ($c.Count -and -not ($IsWindows -and $c[0].Source -like '*\System32\*')) { $bash = $c[0].Source }
    }
    if (-not $bash) { return 127 }
    $psi = [System.Diagnostics.ProcessStartInfo]::new($bash)
    $psi.ArgumentList.Add('-c'); $psi.ArgumentList.Add($Cmd)
    $psi.UseShellExecute = $false; $psi.WorkingDirectory = $script:REPO_ROOT
    $psi.RedirectStandardInput = $true; $psi.RedirectStandardOutput = $true; $psi.RedirectStandardError = $true
    try { $p = [System.Diagnostics.Process]::Start($psi) } catch { return 127 }
    $p.StandardInput.Close()
    [void]$p.StandardOutput.ReadToEndAsync(); [void]$p.StandardError.ReadToEndAsync()
    if (-not $p.WaitForExit(60000)) { try { $p.Kill($true) } catch { }; return 124 }
    return $p.ExitCode
}
# env_precheck: the environment is fit to start a worker (enough free disk; the pending probe of a worker's
# ENV_FAULT entry passes). Otherwise sets ENV_KIND/ENV_DETAIL and returns $false.
function env_precheck {
    $mb = free_mb $script:REPO_ROOT
    $min = int_of $script:LOOPSTER_MIN_FREE_MB 0
    if ($mb -and $min -gt 0 -and (int_of $mb 0) -lt $min) { $script:ENV_KIND = 'disk'; $script:ENV_DETAIL = "$mb MB free, below $($script:LOOPSTER_MIN_FREE_MB) MB"; return $false }
    if ($script:LOOPSTER_SANDBOX -ne 'off' -or $script:SANDBOX_OK -ne 'off') { if (-not (sandbox_check)) { return $false } }
    if ($script:ENV_PROBE -and $script:ENV_PROBE_STEP -ceq $script:next_step) {
        $prc = Invoke-Probe $script:ENV_PROBE
        if ($prc -ne 0) { $script:ENV_KIND = 'probe'; $script:ENV_DETAIL = "$($script:ENV_PROBE) exited $prc"; return $false }
        loop_log "environment probe passed for step $($script:next_step): $($script:ENV_PROBE)"
    }
    $script:ENV_PROBE = ''; $script:ENV_PROBE_STEP = ''
    return $true
}
function env_fault_wait {
    param([string]$Kind, [string]$Detail)
    $script:env_waits++
    $s = env_backoff_secs $script:env_waits (to_seconds $script:ENV_BACKOFF_MAX)
    $end = (now_s) + $s
    $st = if ($script:next_step) { $script:next_step } else { '?' }
    loop_log "environment fault (${Kind}: $Detail); waiting $([long][math]::Floor(($s + 59) / 60)) min (until $(hhmm_utc $end)), then retrying step $st on $($script:RUNG) (wait $($script:env_waits))."
    wait_state_set 'env' "$end" "environment fault ($Kind)"
    if ($script:env_waits -eq 1) { notify_event 'env_fault' "$($script:next_step)" "$end" "${Kind}: $Detail" }
    # kit 4.2 (14.2): a step-scope wait runs next_step's block clock, one tick per poll; at the limit the wait
    # ends with BLOCK_NOW and the caller blocks the step (block_step)
    $bt = block_wait_start $Kind $Detail
    $last = now_s
    while (-not (stop_requested)) {
        # kit 4.2 (14.7): the owner's requests are applied at each poll; a retry-now, resolve or skip ends the wait
        apply_owner_requests; problem_actions
        if ($script:PA_ACTED) { $script:BLOCK_NOW = $false; break }
        schedule_due
        $rem = $end - (now_s)
        if ($rem -le 0) { break }
        $nap = [math]::Min($rem, 15)
        if ($bt -and $script:BLOCK_LEFT -gt 0 -and $script:BLOCK_LEFT -lt $nap) { $nap = $script:BLOCK_LEFT }
        Start-Sleep -Seconds $nap
        if ($bt) {
            $now = now_s; block_tick ($now - $last); $last = $now
            if ($script:BLOCK_NOW) { break }
        }
    }
    wait_state_clear
}
# env_fault_wait_block <kind> <detail>: env_fault_wait, then block the step when its clock reached the limit
function env_fault_wait_block {
    param([string]$Kind, [string]$Detail)
    env_fault_wait $Kind $Detail
    env_fault_block
}
# env_fault_block: after env_fault_wait, block next_step when its clock reached the limit (block_step)
function env_fault_block {
    if (-not $script:BLOCK_NOW) { return }
    if (stop_requested) { return }
    [void](block_step)
    $script:BLOCK_NOW = $false
}

# ---- blocked steps and skip-ahead (kit 4.2, FEATURES 14.2-14.5), the runner.sh twins ---------------------
# With LOOPSTER_BLOCK_AFTER=0 (or without Python and the engine) nothing here calls the engine: no blocked.json, no
# connection check, no parking; the waits, the log lines and the step order are those of 4.1.
# The block clock runs only inside step-scope waits (env_fault_wait of kind worker with Fault scope step, probe,
# sandbox, agent; blocked.py tick). At the limit the runner parks the step's own files (parking.py), marks it
# blocked, commits a BLOCKED PROGRESS entry (and the owner-queue line the first time) and picks the next step
# that is ready without it (deps.py ready --blocked): skip ahead.
$script:BLOCKED_FILE = [System.IO.Path]::Combine($script:STATE_DIR, 'blocked.json')
$script:RETURN_FILE = [System.IO.Path]::Combine($script:STATE_DIR, 'returning')
$script:BLOCK_NOW = $false; $script:BLOCK_LEFT = 0L; $script:BLOCK_WAITED = 0L; $script:BLOCK_KIND = ''; $script:BLOCK_FAULT = ''
$script:BLOCK_REASON = ''; $script:RETRY_OWNER = ''; $script:BLOCK_BY = ''; $script:BLOCK_NOPARK = $false; $script:PA_ACTED = $false; $script:BLOCK_SCOPE = 'machine'; $script:ENV_REC = @(); $script:BLOCK_ERR_LAST = ''; $script:CONN_DOWN = $false; $script:SAME_FAULT_SIG = ''; $script:SKIP_LAST = ''
$script:BLOCK_WAIT_IDS = ''; $script:BLOCK_WAITING = $false; $script:BLOCK_RECHECK = 'all'; $script:UNPARK_NOTE = ''
$script:SKIP_PROMPT = ''; $script:SKIP_REC = @(); $script:RET_REC = @()
$script:BRIEF_PROMPT = ''; $script:BRIEF_ENV = [ordered]@{}; $script:BRIEF_REC = @(); $script:BRIEF_KEYS = ''; $script:BRIEF_OFF = ''
$script:TESTS_LEVEL = ''; $script:TESTS_FROM = ''   # kit 4.7 (6n.1): read by record_attempt on paths that never resolve a level (StrictMode)
# kit 4.2 (14.5, LOOPSTER_PARALLEL > 1): the par step whose block clock runs during its dispatch hold (one at a time), the
# steps dispatched into their kept worktree next (PAR_REUSE), the probe of the last recorded handoff (PAR_PROBE)
$script:PAR_CLK = ''; $script:PAR_CLK_UNTIL = 0L; $script:PAR_CLK_T0 = 0L; $script:PAR_CLK_KIND = ''; $script:PAR_CLK_FAULT = ''; $script:PAR_CLK_REASON = ''
$script:PAR_CLK_PROBE = ''; $script:PAR_REUSE = @(); $script:PAR_PROBE = ''
# kit 4.13 (CAPACITY.md 4): the attempt's entry in the machine's register of running jobs; the last answer of
# capacity.py take; what the log said last; a first worker the machine policy refused; no worktree for lack of disk
$script:CAP_JOB = ''; $script:TAKE_JOB = ''; $script:TAKE_TOTAL = ''; $script:TAKE_MORE = 0; $script:TAKE_REASON = ''; $script:TAKE_TEXT = ''; $script:TAKE_FLOOR = 0
$script:PAR_SAID = ''; $script:PAR_FULL = $false; $script:PAR_WAIT = $false; $script:PAR_DISK_UNTIL = 0L
function engine_path { param([string]$Name) return [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', $Name) }
function block_secs { return [long](to_seconds "$($script:LOOPSTER_BLOCK_AFTER)") }
function block_on {
    return ($script:HAVE_PY -and [System.IO.File]::Exists((engine_path 'blocked.py')) -and [System.IO.File]::Exists((engine_path 'deps.py')) -and (block_secs) -gt 0)
}
# engine_err_log <stderr>: the engine's stderr lines (a state file moved aside, an unknown fault scope) go to the
# log; a line equal to the one logged last is not repeated
function engine_err_log {
    param([AllowNull()][AllowEmptyString()][string]$Err)
    foreach ($l in ("$Err" -split "`r?`n")) { if ($l -and $l -cne $script:BLOCK_ERR_LAST) { loop_log $l; $script:BLOCK_ERR_LAST = $l } }
}
function blocked_py {
    param([string]$Cmd, [string[]]$A = @())
    $r = Invoke-Py (engine_path 'blocked.py') (@($Cmd, '--state', $script:BLOCKED_FILE, '--program', $script:program) + $A)
    engine_err_log $r.Err
    return $r
}
function deps_py { param([string[]]$A) $r = Invoke-Py (engine_path 'deps.py') $A; engine_err_log $r.Err; return $r }
function out_text { param($R) return "$($R.Out)".Trim() }
function out_first { param($R) $l = @("$($R.Out)" -split "`r?`n" | Where-Object { $_.Trim() }); if ($l.Count) { return $l[0].Trim() }; return '' }
function out_words { param($R) return @("$($R.Out)" -split '[\s,]+' | Where-Object { $_ }) }
function count_ids { param([AllowEmptyString()][string]$Ids) return @($Ids -split ',' | Where-Object { $_ }).Count }
function oq_has { param([string]$Line) return (@(Read-LoopLines ([System.IO.Path]::Combine($script:REPO_ROOT, $script:LOOPSTER_OWNER_QUEUE))) -ccontains $Line) }
function parked_branch { param([string]$Id) return ((Invoke-Git @('show-ref', '--verify', '--quiet', "refs/heads/loopster/parked/$Id")).Code -eq 0) }
# blocked_entry_field <step> <field>: one field of the step's blocked.json entry (empty when not blocked)
function blocked_entry_field {
    param([string]$Step, [string]$Field)
    try { $d = [System.IO.File]::ReadAllText($script:BLOCKED_FILE) | ConvertFrom-Json -ErrorAction Stop } catch { return '' }
    foreach ($e in @(jget $d 'blocked')) {
        if ($null -ne $e -and [string](jget $e 'step') -ceq $Step) { $v = jget $e $Field; if ($v) { return [string]$v }; return '' }
    }
    return ''
}
# conn_ok: the connection check (14.2, connectivity.py, cached 60 s in loopster/.state/connection.json); one log line
# when its result changes. Down = the wait is machine-scope (no step is blocked).
function conn_ok {
    if (-not [System.IO.File]::Exists((engine_path 'connectivity.py'))) { return $true }
    $r = Invoke-Py (engine_path 'connectivity.py') @('check', '--repo', $script:REPO_ROOT, '--cache',
        [System.IO.Path]::Combine($script:STATE_DIR, 'connection.json'), '--max-age', (envv 'LOOPSTER_CONN_MAX_AGE' '60'))
    $o = if ($r.Code -eq 0) { out_first $r } else { 'ok' }
    if ($o.StartsWith('down ')) {
        if (-not $script:CONN_DOWN) { loop_log "connection: down ($($o.Substring(5))); Loopster waits, no step is blocked" }
        $script:CONN_DOWN = $true; return $false
    }
    if ($script:CONN_DOWN) { loop_log 'connection: back' }
    $script:CONN_DOWN = $false; return $true
}
# block_wait_start <kind> <detail>: $true = this wait runs the block clock of next_step (sets BLOCK_KIND, BLOCK_FAULT,
# BLOCK_REASON); $false = it does not (off, or machine scope). BLOCK_SCOPE: step or machine (the metrics' fault_scope).
function block_wait_start {
    param([string]$Kind, [string]$Detail)
    $script:BLOCK_NOW = $false; $script:BLOCK_LEFT = 0L; $script:BLOCK_SCOPE = 'machine'
    if (-not (block_on) -or -not $script:next_step) { return $false }
    if ($Kind -ceq 'worker' -or $Kind -ceq 'probe') {
        $r = Invoke-Py (engine_path 'connectivity.py') @('scope', '--progress', $script:PROGRESS_FILE, '--step', $script:next_step)
        engine_err_log $r.Err
        if ((out_first $r) -ceq 'machine') { return $false }
        $script:BLOCK_FAULT = ''
        if ($script:ENV_PROBE -and $script:ENV_PROBE_STEP -ceq $script:next_step) { $script:BLOCK_FAULT = "probe:$($script:ENV_PROBE)" }
    }
    elseif ($Kind -ceq 'sandbox') { $script:BLOCK_FAULT = 'sandbox' }
    elseif ($Kind -ceq 'agent') { $script:BLOCK_FAULT = "agent:$(if ($script:R_AGENT) { $script:R_AGENT } else { $script:RUNG.Split(':')[0] })" }
    else { return $false }
    $script:BLOCK_KIND = $Kind; $script:BLOCK_REASON = $Detail; $script:BLOCK_SCOPE = 'step'
    return $true
}
# block_env_rec: the 14.5 fields of an env_fault row, after its wait (none while the block clock is off): fault_scope
# (step = the wait ran the step's clock) and block_secs (the step's clock after this wait)
function block_env_rec {
    $script:ENV_REC = @()
    if (-not (block_on) -or -not $script:next_step) { return }
    $w = ''
    $re = '^' + [regex]::Escape($script:next_step) + ' clock [^ ]* waited=([0-9]*)s'
    foreach ($l in ("$((blocked_py 'list').Out)" -split "`r?`n")) { if ($l -cmatch $re) { $w = $Matches[1]; break } }
    $script:ENV_REC = @("fault_scope=$(if ($script:BLOCK_SCOPE) { $script:BLOCK_SCOPE } else { 'machine' })", "block_secs=$(if ($w) { $w } else { '0' })")
}
# block_tick <secs>: one tick of next_step's clock (14.2 rules 1, 3, 4). BLOCK_NOW at the limit; BLOCK_LEFT = seconds
# still to go (0 = unknown or paused).
function block_tick {
    param([long]$Secs)
    $script:BLOCK_LEFT = 0L
    if (-not (conn_ok)) { return }
    $r = blocked_py 'tick' @('--step', $script:next_step, '--kind', $script:BLOCK_KIND, '--fault', $script:BLOCK_FAULT, '--secs', "$Secs",
        '--after', "$(block_secs)", '--reason', $script:BLOCK_REASON, '--json')
    if ($r.Code -ne 0) { return }
    try { $o = $r.Out | ConvertFrom-Json -ErrorAction Stop } catch { return }
    $res = [string](jget $o 'result')
    if ($res -ceq 'blocked') { $script:BLOCK_NOW = $true; $script:BLOCK_WAITED = int_of "$(jget $o 'waited')" 0 }
    elseif ($res -ceq 'counting') { $w = int_of "$(jget $o 'waited')" 0; $script:BLOCK_WAITED = $w; $script:BLOCK_LEFT = (block_secs) - $w }
    elseif ($res -ceq 'paused') {
        $sf = [string](jget $o 'same_fault')
        if ($sf -and $script:SAME_FAULT_SIG -cne "$($script:next_step):$sf") {
            loop_log "same fault: $($script:next_step) $($script:EM) $($script:BLOCK_KIND) as blocked $sf; Loopster waits (not the step's fault)"
            $script:SAME_FAULT_SIG = "$($script:next_step):$sf"
        }
    }
}
# held_up_of <ids>: the open steps that depend on any of them (deps.py dependents), comma-separated, file order
function held_up_of {
    param([string[]]$Ids)
    $all = [System.Collections.Generic.List[string]]::new()
    foreach ($b in $Ids) {
        if (-not $b) { continue }
        foreach ($d in (out_words (deps_py @('dependents', '--tasks', $script:TASKS_FILE, '--step', $b)))) {
            if ((step_line_is $d ' ') -and -not $all.Contains($d)) { $all.Add($d) }
        }
    }
    return ($all -join ',')
}
# block_step [<worktree>]: 14.3 for next_step (no worker alive): park its own files, mark it blocked, commit the
# BLOCKED entry (and the owner-queue line on its first block), log and notify. $false = parking failed: the step is not
# blocked, the runner keeps waiting as 4.1 (the clock stays at its limit, the next round tries again).
# <worktree> (a par step at LOOPSTER_PARALLEL > 1, 14.5): nothing is parked, its worktree and branch loopster/<id> stay.
# owner_fault <step>: kit 4.7 (OWNER-UX 6d.1): $true = the step's last ENV_FAULT entry says `Kind: owner` (an action only
# the owner can take) and the block machinery is on (LOOPSTER_BLOCK_AFTER > 0); OWNER_WHAT = what the owner must do.
# Kind transient, no Kind line, Fault scope machine, or LOOPSTER_BLOCK_AFTER=0: $false (the 4.2 back-off wait).
function owner_fault {
    param([string]$Step)
    $script:OWNER_WHAT = ''
    if (-not (block_on) -or -not [System.IO.File]::Exists((engine_path 'connectivity.py'))) { return $false }
    $r = Invoke-Py (engine_path 'connectivity.py') @('kind', '--progress', $script:PROGRESS_FILE, '--step', $Step)
    engine_err_log $r.Err
    $o = out_first $r
    if ($o.StartsWith('owner ')) { $script:OWNER_WHAT = $o.Substring(6); return $true }
    return $false
}
# needs_gate <step>: kit 4.7 (OWNER-UX 6d.2): the step's `needs:` prerequisites, checked before any session.
# $true = unmet and the step is now blocked at once (kind needs, reason needs:<what>, the needs check as its probe;
# nothing parked: it never ran); $false = met, no needs, no needs.py, LOOPSTER_BLOCK_AFTER=0 (one log line, it runs as
# before) or the block failed. next_step and the caller's fault state are kept.
$script:NEEDS_LOGGED = ''; $script:NEEDS_WAIVE = ''
function needs_gate {
    param([string]$Id)
    if (-not $Id -or -not $script:HAVE_PY -or -not [System.IO.File]::Exists((engine_path 'needs.py'))) { return $false }
    $line = @(Get-Content -LiteralPath $script:TASKS_FILE -Encoding utf8 -ErrorAction SilentlyContinue | Where-Object { $_.StartsWith("- [ ] **$Id**") } | Select-Object -First 1)
    if (-not $line.Count -or $line[0] -notmatch 'needs:') { return $false }
    if ($script:NEEDS_WAIVE -ceq $Id) { loop_log "needs: $Id $($script:EM) not checked this once (the owner marked it resolved)"; $script:NEEDS_WAIVE = ''; return $false }
    if (blocked_entry_field $Id 'step') { return $false }
    $r = Invoke-Py (engine_path 'needs.py') @('unmet', '--tasks', $script:TASKS_FILE, '--step', $Id, '--repo', $script:REPO_ROOT)
    engine_err_log $r.Err
    $o = out_first $r
    if (-not $o.StartsWith('unmet ')) { return $false }
    $what = $o.Substring(6)
    if (-not (block_on)) {
        if ($script:NEEDS_LOGGED -cne "${Id}:$what") { loop_log "needs: $Id $($script:EM) unmet: $what; runs anyway (LOOPSTER_BLOCK_AFTER=0)" }
        $script:NEEDS_LOGGED = "${Id}:$what"; return $false
    }
    $sv = @($script:next_step, $script:ENV_PROBE, $script:ENV_PROBE_STEP, $script:BLOCK_KIND, $script:BLOCK_FAULT, $script:BLOCK_REASON, $script:BLOCK_WAITED, $script:BLOCK_SCOPE)
    $script:next_step = $Id; $script:BLOCK_KIND = 'needs'; $script:BLOCK_FAULT = "needs:$Id"; $script:BLOCK_REASON = "needs:$what"
    $script:BLOCK_SCOPE = 'step'; $script:BLOCK_WAITED = 0L
    $script:ENV_PROBE = "python3 -B loopster/engine/needs.py check --tasks loopster/TASKS.md --step $Id"; $script:ENV_PROBE_STEP = $Id
    $script:BLOCK_NOPARK = $true; $script:BLOCK_BY = ''
    $ok = block_step
    $script:BLOCK_NOPARK = $false
    $script:next_step = $sv[0]; $script:ENV_PROBE = $sv[1]; $script:ENV_PROBE_STEP = $sv[2]; $script:BLOCK_KIND = $sv[3]
    $script:BLOCK_FAULT = $sv[4]; $script:BLOCK_REASON = $sv[5]; $script:BLOCK_WAITED = $sv[6]; $script:BLOCK_SCOPE = $sv[7]
    return [bool]$ok
}
# owner_block [<worktree>]: block next_step at once (no wait, no clock) with kind owner_action and reason owner:<what>;
# its re-check is the entry's probe ($Probe first: a parallel worker's `--- probe` handoff section), without one only
# the owner's retry now or resolve (14.4). $false = parking failed.
function owner_block {
    # -Src (kit 4.11): why the action is the owner's, for the BLOCKED entry and log line; '' = the worker's `Kind: owner`
    param([string]$Wtk = '', [string]$Probe = '', [string]$Src = '')
    $script:OWNER_SRC = $Src
    $script:BLOCK_KIND = 'owner_action'; $script:BLOCK_FAULT = "owner_action:$($script:next_step)"
    $script:BLOCK_REASON = "owner:$($script:OWNER_WHAT)"; $script:BLOCK_SCOPE = 'step'; $script:BLOCK_WAITED = 0L
    $script:ENV_PROBE = if ($Probe) { $Probe } else { env_probe_of $script:next_step }; $script:ENV_PROBE_STEP = $script:next_step
    return (block_step $Wtk)
}
function block_step {
    param([string]$Wtk = '')
    $id = $script:next_step; $em = $script:EM; $md = $script:MD
    $n = '0'; $ref = ''; $sha = ''; $base = ''; $files = ''; $pout = 'kept'; $r = $null
    if (-not $Wtk -and -not $script:BLOCK_NOPARK) {
        $r = Invoke-Py (engine_path 'parking.py') @('park', '--step', $id, '--kind', $script:BLOCK_KIND, '--reason', $script:BLOCK_REASON,
            '--owner-queue', $script:LOOPSTER_OWNER_QUEUE)
        engine_err_log $r.Err
        $pout = out_first $r
    }
    if ($pout -ceq 'kept') { }
    elseif ($pout.StartsWith('parked ')) {
        $p = @($pout -split '\s+'); $n = $p[1]; $ref = $p[2]; $sha = $p[3]; $base = $p[4]
        $files = (@("$((Invoke-Git @('diff', '--name-only', $base, $sha)).Out)" -split "`r?`n" | Where-Object { $_ }) -join ',')
    } elseif ($pout -cne 'nothing') {
        if ($r.Code -eq 0) { $pout = "failed: $(if ($pout) { $pout } else { 'no output' })" }
        if (-not $pout) { $pout = "failed: parking.py exited $($r.Code)" }
        if ($pout.StartsWith('failed: ')) { $pout = $pout.Substring(8) }
        loop_log "park failed: $id $em $pout; not skipping ahead"; return $false
    }
    $probe = ''
    if (($script:BLOCK_KIND -ceq 'worker' -or $script:BLOCK_KIND -ceq 'probe' -or $script:BLOCK_KIND -ceq 'owner_action' -or $script:BLOCK_KIND -ceq 'needs') -and $script:ENV_PROBE_STEP -ceq $id) { $probe = $script:ENV_PROBE }
    $what = $script:BLOCK_REASON -replace '^owner:', '' -replace '^needs:', ''
    $held = held_up_of @($id)
    $ma = @('--step', $id, '--kind', $script:BLOCK_KIND, '--fault', $script:BLOCK_FAULT, '--reason', $script:BLOCK_REASON)
    if ($probe) { $ma += @('--probe', $probe) }
    if ($script:BLOCK_BY) { $ma += @('--by', $script:BLOCK_BY) }
    $ma += @('--held-up', $held, '--backoff-max', "$(to_seconds $script:ENV_BACKOFF_MAX)")
    if ($ref) { $ma += @('--parked-ref', $ref, '--parked-sha', $sha, '--parked-base', $base, '--parked-files', $files) }
    if ($Wtk) { $ma += @('--worktree', $Wtk) }
    $first = out_first (blocked_py 'mark' $ma)
    if (-not $first) { loop_log "park: $id parked but blocked.py mark failed; not skipping ahead"; return $false }
    $nxt = out_first (deps_py @('ready', '--tasks', $script:TASKS_FILE, '--blocked', (out_text (blocked_py 'ids'))))
    $mins = [long][math]::Floor(($script:BLOCK_WAITED + 59) / 60)
    $today = [DateTime]::UtcNow.ToString('yyyy-MM-dd', [Globalization.CultureInfo]::InvariantCulture)
    $parkedTxt = if ($ref) { "parked $n files on loopster/parked/$id" } elseif ($Wtk) { "work kept in worktree $Wtk" } else { 'nothing to park' }
    $heldTxt = if ($held) { $held -replace ',', ', ' } else { 'none' }
    $msg = "chore(loopster): blocked $id"
    runner_commit_begin $msg @('loopster/PROGRESS.md', $script:LOOPSTER_OWNER_QUEUE)
    $sb = [System.Text.StringBuilder]::new()
    [void]$sb.Append("`n### $id $em BLOCKED $em $(utc_of "$(now_s)")`n")
    $by = if ($script:BLOCK_BY) { $script:BLOCK_BY } else { 'owner' }
    if ($script:BLOCK_KIND -ceq 'owner') { [void]$sb.Append("- Did: owner set the step aside (skip, by $by): $($script:BLOCK_REASON)`n") }
    elseif ($script:BLOCK_KIND -ceq 'owner_action' -and $script:OWNER_SRC) { [void]$sb.Append("- Did: runner set the step aside at once: $($script:OWNER_SRC); only the owner can fix it: $what`n") }
    elseif ($script:BLOCK_KIND -ceq 'owner_action') { [void]$sb.Append("- Did: runner set the step aside at once: the worker reported an action only the owner can take (Kind: owner): $what`n") }
    elseif ($script:BLOCK_KIND -ceq 'needs') { [void]$sb.Append("- Did: runner set the step aside before starting it: its needs: prerequisites are missing: $what`n") }
    else { [void]$sb.Append("- Did: runner set the step aside after waiting $mins min (LOOPSTER_BLOCK_AFTER=$($script:LOOPSTER_BLOCK_AFTER)): $($script:BLOCK_KIND): $($script:BLOCK_REASON)`n") }
    if ($ref) { [void]$sb.Append("- Parked: $n files on branch $ref ($($files -replace ',', ', '))`n") }
    elseif ($Wtk) { [void]$sb.Append("- Parked: work kept in worktree $Wtk (branch loopster/$id)`n") }
    else { [void]$sb.Append("- Parked: nothing to park`n") }
    [void]$sb.Append("- Held up: $heldTxt$(if ($held) { ' (they depend on it)' })")
    if ($nxt) { [void]$sb.Append("; next: $nxt (skip ahead)`n") } else { [void]$sb.Append("; nothing else is ready; Loopster waits on it`n") }
    if ($script:BLOCK_KIND -ceq 'owner_action' -and -not $probe) { [void]$sb.Append("- Handoff: no probe: it runs again after the owner says retry now or mark resolved; its parked files come back first`n") }
    else { [void]$sb.Append("- Handoff: the runner re-checks it after every finished step; when the check passes it runs next and its parked files come back first`n") }
    Add-LoopText $script:PROGRESS_FILE $sb.ToString()
    $oq = @('loopster/PROGRESS.md')
    if ($first -ceq 'first') {
        $text = step_text $id
        $q = "- $today $md $(if ($text) { $text } else { $id }) $md $($script:program) $id blocked $md owner: fix $($script:BLOCK_KIND): $($script:BLOCK_REASON), then retry now or mark resolved (or defer it) $md meanwhile: steps that do not depend on it run; held up: $heldTxt"
        if ($script:BLOCK_KIND -ceq 'owner_action') {   # kit 4.7 (OWNER-UX 6d.1): the action itself, and how the step returns
            $lead = "- $today $md $(if ($text) { $text } else { $id }) $md $($script:program) $id owner action $md owner: $what"
            if ($probe) { $q = "$lead (Loopster runs it again by itself once ``$probe`` passes; or retry now, mark resolved or defer it) $md meanwhile: steps that do not depend on it run; held up: $heldTxt" }
            else { $q = "$lead, then retry now or mark resolved (or defer it) $md meanwhile: steps that do not depend on it run; held up: $heldTxt" }
        } elseif ($script:BLOCK_KIND -ceq 'needs') {   # kit 4.7 (OWNER-UX 6d.2): what is missing and the fix commands
            $q = "- $today $md $(if ($text) { $text } else { $id }) $md $($script:program) $id needs $md owner: provide $what (Loopster runs it by itself once ``$probe`` passes; or retry now, mark resolved or defer it) $md meanwhile: steps that do not depend on it run; held up: $heldTxt"
        }
        if ($ref) { $q += "; its work is on branch $ref" }
        if ($Wtk) { $q += "; its work is in worktree $Wtk (branch loopster/$id)" }
        if (-not (oq_has $q)) {
            if (owner_queue_add $q) { $oq += $script:LOOPSTER_OWNER_QUEUE } else { loop_log "could not write the owner queue $($script:LOOPSTER_OWNER_QUEUE)" }
        }
    }
    if (loop_commit $msg $oq) { runner_commit_end }
    else { loop_log "could not commit the BLOCKED entry of $id; it stays in the working tree (the next start commits it)" }
    if ($script:BLOCK_KIND -ceq 'owner') { loop_log "blocked: $id $em owner: $($script:BLOCK_REASON); set aside by $by (skip); $parkedTxt" }
    elseif ($script:BLOCK_KIND -ceq 'owner_action') { loop_log "blocked: $id $em owner action: $what; set aside at once ($(if ($script:OWNER_SRC) { 'out of credits' } else { 'Kind: owner' })); $parkedTxt" }
    elseif ($script:BLOCK_KIND -ceq 'needs') { loop_log "blocked: $id $em needs: $what; set aside before any session; $parkedTxt" }
    else { loop_log "blocked: $id $em $($script:BLOCK_KIND): $($script:BLOCK_REASON); waited $mins min (LOOPSTER_BLOCK_AFTER=$($script:LOOPSTER_BLOCK_AFTER)); $parkedTxt" }
    if ($script:BLOCK_KIND -ceq 'owner_action' -or $script:BLOCK_KIND -ceq 'needs') { notify_event 'owner_action' $id '' "$id owner action; held up: $(count_ids $held)" }
    else { notify_event 'blocked' $id '' "$id $($script:BLOCK_KIND); held up: $(count_ids $held)" }
    # its files are parked (or it had none): the next step takes a fresh baseline (a worktree step never had one)
    if (-not $Wtk -and -not $script:BLOCK_NOPARK) { Remove-Item -LiteralPath $script:BASELINE_FILE -Force -ErrorAction SilentlyContinue; $script:FORCE_RUNG = ''; $script:RESUME_SID = '' }
    $script:env_waits = 0; $script:ENV_PROBE = ''; $script:ENV_PROBE_STEP = ''
    $script:BLOCK_NOW = $false; $script:SAME_FAULT_SIG = ''
    return $true
}
# block_pick: while steps are blocked, the step to run instead of the first open one (14.3 "The choice"): deps.py
# ready --blocked <ids>, logged `skip ahead:` once per choice. None ready: BLOCK_WAIT_IDS = the blocked ids and the
# caller waits on them (block_wait, 14.4); a blocked step is never attempted while it is blocked.
function block_pick {
    $script:SKIP_PROMPT = ''; $script:SKIP_REC = @(); $script:BLOCK_WAIT_IDS = ''
    $ids = ''
    if ([System.IO.File]::Exists($script:BLOCKED_FILE) -and (block_on)) { $ids = out_text (blocked_py 'ids') }
    if (-not $ids -and -not $script:SG_HELD) { $script:SKIP_LAST = ''; return }
    # kit 4.7 (OWNER-UX 6.4.3): open `continue` stage gates hold their steps the way blocked steps do
    $a = @('ready', '--tasks', $script:TASKS_FILE)
    if ($ids) { $a += @('--blocked', $ids) }
    if ($script:SG_HELD) { $a += @('--held', $script:SG_HELD) }
    $first = out_first (deps_py $a)
    if ($first) {
        if ($first -ceq $script:next_step) { return }
        $why = ''
        if ($ids) {
            $held = held_up_of @($ids -split ',')
            if ($script:SKIP_LAST -cne "${first}:$ids") {
                loop_log "skip ahead: $first ($($ids -replace ',', ', ') blocked; held up: $(if ($held) { $held -replace ',', ', ' } else { 'none' }))"
                notify_event 'skip_ahead' $first '' "$first; blocked: $ids; held up: $(count_ids $held)"
                $script:SKIP_LAST = "${first}:$ids"
            }
            $why = "steps $($ids -replace ',', ', ') are set aside (blocked) and are not yours"
        }
        if ($script:SG_HELD) {
            if ($script:SG_HELD_LAST -cne "${first}:$($script:SG_HELD):$($script:SG_STEPS)") {
                loop_log "gate held: $($script:SG_STEPS -replace ',', ', ') wait for $($script:SG_HELD -replace ',', ', ') (continue); next: $first"
                $script:SG_HELD_LAST = "${first}:$($script:SG_HELD):$($script:SG_STEPS)"
            }
            $w = "steps $($script:SG_STEPS -replace ',', ', ') wait for answers at stage gate $($script:SG_HELD -replace ',', ', ') and are not yours"
            $why = if ($why) { "$why; $w" } else { $w }
        }
        $script:next_step = $first
        $script:SKIP_PROMPT = "`n`nSkip-ahead: this session does step $first; $why."
        $script:SKIP_REC = @('skip_ahead=1', "blocked_by=$ids")
        return
    }
    if ($ids) { $script:BLOCK_WAIT_IDS = $ids }
    $script:SKIP_LAST = ''
}

# ---- stage gates (kit 4.7, OWNER-UX 6) ---------------------------------------------------------------------
# A gate step ({gate}) never starts a worker session. At each check point the runner asks loopster/engine/gates.py
# `check` what to do: apply answers (or the recommended ones at the default time), open a gate it reached, hold the
# steps an open `continue` gate holds (SG_HELD, SG_STEPS: deps/schedule --held, the skip-ahead clause), or wait
# (wait kind `gate`). A program without a gate step never calls Python here (sg_on fails on the file scan).
$script:SG_HELD = ''; $script:SG_STEPS = ''; $script:SG_WAIT = ''; $script:SG_UNTIL = 0L; $script:SG_SIG = ''; $script:SG_HELD_LAST = ''
$script:SG_RE = '\{([^}]* )?gate( [^}]*)?\}'
function sg_on {
    if (-not [System.IO.File]::Exists($script:TASKS_FILE)) { return $false }
    $hit = $false
    foreach ($l in (tasks_lines)) { if ($l -cmatch '^- \[.\] \*\*S[0-9a-z]+\*\*' -and $l -cmatch $script:SG_RE) { $hit = $true; break } }
    return ($hit -and $script:HAVE_PY -and [System.IO.File]::Exists((engine_path 'gates.py')) -and [System.IO.File]::Exists((engine_path 'deps.py')))
}
function sg_is_gate {
    param([string]$Id)
    if (-not $Id) { return $false }
    $re = '^- \[.\] \*\*' + [regex]::Escape($Id) + '\*\*'
    foreach ($l in (tasks_lines)) { if ($l -cmatch $re) { return ($l -cmatch $script:SG_RE) } }
    return $false
}
function gates_py {
    param([string]$Cmd, [string[]]$A = @())
    $r = Invoke-Py (engine_path 'gates.py') (@($Cmd, '--tasks', $script:TASKS_FILE, '--state-dir', $script:STATE_DIR) + $A)
    engine_err_log $r.Err
    return $r
}
function sg_hm { param([string]$Epoch) $n = 0L; if (-not [long]::TryParse($Epoch, [ref]$n) -or $n -le 0) { return 'later' }; return [DateTimeOffset]::FromUnixTimeSeconds($n).UtcDateTime.ToString('HH:mm', [Globalization.CultureInfo]::InvariantCulture) }
# stage_gate_check <serial|parallel> [<running ids>]: $true = go on (SG_HELD / SG_STEPS set while `continue` gates hold
# steps); $false = wait at a gate (SG_WAIT, SG_UNTIL: the caller runs stage_gate_wait, no attempt starts).
function stage_gate_check {
    param([string]$Mode, [string]$Running = '')
    $script:SG_HELD = ''; $script:SG_STEPS = ''; $script:SG_WAIT = ''; $script:SG_UNTIL = 0L
    if (-not (sg_on)) { $script:SG_HELD_LAST = ''; return $true }
    $bl = ''
    if ([System.IO.File]::Exists($script:BLOCKED_FILE) -and (block_on)) { $bl = out_text (blocked_py 'ids') }
    $oq = [System.IO.Path]::Combine($script:REPO_ROOT, $script:LOOPSTER_OWNER_QUEUE)
    for ($n = 0; $n -lt 8; $n++) {
        $again = $false; $script:SG_HELD = ''; $script:SG_STEPS = ''; $script:SG_WAIT = ''; $script:SG_UNTIL = 0L
        $a = @('--mode', $Mode, '--strategy', "$($script:LOOPSTER_GATE_STRATEGY)", '--timeout', "$($script:LOOPSTER_GATE_TIMEOUT)", '--queue', $oq)
        if ($bl) { $a += @('--blocked', $bl) }
        if ($Running) { $a += @('--running', $Running) }
        $r = gates_py 'check' $a
        foreach ($line in @("$($r.Out)" -split "`r?`n")) {
            if (-not $line.Trim()) { continue }
            $f = @($line.TrimEnd() -split "`t") + @('', '', '', '', '', '')
            switch -CaseSensitive ($f[0]) {
                'apply' { [void](stage_gate_apply $f[1] $f[2] $f[3] $f[4]); $again = $true }
                'open' {   # open <id> <questions> <default_at|0> <strategy> <affects>
                    $w = if ($f[4] -ceq 'continue' -or $f[4] -ceq 'wait') { $f[4] } else { "$($f[4]); default at $(sg_hm $f[3]) UTC" }
                    $q = if ($f[2] -ceq '1') { 'question' } else { 'questions' }
                    loop_log "gate open: $($f[1]) $($script:EM) $($f[2]) $q ($w); affects $($f[5] -replace ',', ', ')"
                    notify_event 'gate_open' $f[1] $(if ($f[3] -cne '0') { $f[3] } else { '' }) "$($f[2]) $q"
                    $msg = "chore(loopster): gate $($f[1]) open"
                    runner_commit_begin $msg @($script:LOOPSTER_OWNER_QUEUE)
                    if (-not (loop_commit $msg @($script:LOOPSTER_OWNER_QUEUE))) { loop_log "gate $($f[1]): could not commit the owner-queue line; it stays in the working tree" }
                    runner_commit_end
                }
                'idle' { loop_log "gate $($f[1]): nothing else to run; default at $(utc_of $f[2])" }
                'held' { $script:SG_HELD = $f[1]; $script:SG_STEPS = $f[2] }
                'wait' { $script:SG_WAIT = $f[1]; $script:SG_UNTIL = [long](int_of $f[2] 0) }
            }
        }
        if (-not $again) { break }   # answers applied: check again (the next gate, the next step)
    }
    if (-not $script:SG_HELD) { $script:SG_HELD_LAST = '' }
    return (-not $script:SG_WAIT)
}
# stage_gate_apply <id> <answered|default|amended> <answers text> <by | the timeout for a default>: write the answers
# (gates.py apply), commit them as the runner, log the `gate answered:` / `gate default taken:` line.
function stage_gate_apply {
    param([string]$Id, [string]$How, [string]$Txt, [string]$By)
    $paths = @('loopster/TASKS.md', 'loopster/PROGRESS.md'); $a = @('--step', $Id)
    $msg = "chore(loopster): gate $Id answered"
    if ($How -ceq 'default') { $msg = "chore(loopster): gate $Id default taken"; $a += '--default'; $paths += $script:LOOPSTER_OWNER_QUEUE }
    elseif ($How -ceq 'amended') { $msg = "chore(loopster): gate $Id amended" }
    $a += @('--queue', [System.IO.Path]::Combine($script:REPO_ROOT, $script:LOOPSTER_OWNER_QUEUE), '--metrics', [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'metrics.jsonl'))
    runner_commit_begin $msg $paths
    $r = gates_py 'apply' $a
    if ($r.Code -ne 0) { runner_commit_end; loop_log "gate ${Id}: applying the answers failed; tried again at the next check"; return $false }
    if (loop_commit $msg $paths) { runner_commit_end }
    else { loop_log "gate ${Id}: could not commit the answers; they stay in the working tree (the next start commits them)" }
    if ($How -ceq 'default') {
        loop_log "gate default taken: $Id $($script:EM) after $By; $Txt"
        notify_event 'gate_default' $Id '' $Txt
    } else { loop_log "gate answered: $Id $($script:EM) $Txt (by $By)" }
    if ($script:SG_SIG) { $script:SG_SIG = ''; wait_state_clear }
    $script:SG_HELD_LAST = ''
    return $true
}
# stage_gate_wait: one wait round (at most 15 s; gate_wait: stop flag, default time, an answer recorded)
function stage_gate_wait {
    $r = "waiting for answers to stage gate $($script:SG_WAIT)"
    if ($script:SG_SIG -cne "$($script:SG_WAIT):$($script:SG_UNTIL)") {
        if ($script:SG_UNTIL -gt 0) { loop_log "stage gate $($script:SG_WAIT): $r, default at $(utc_of "$($script:SG_UNTIL)")" }
        else { loop_log "stage gate $($script:SG_WAIT): $r" }
        $script:SG_SIG = "$($script:SG_WAIT):$($script:SG_UNTIL)"
    }
    wait_state_set 'gate' "$($script:SG_UNTIL)" $r
    $script:GATE_KIND = 'gate'; $script:GATE_UNTIL = $script:SG_UNTIL
    gate_wait
    $script:GATE_KIND = ''
}
# in_file_order <comma ids>: those ids in loopster/TASKS.md order (ids not in the file are dropped)
function in_file_order {
    param([AllowEmptyString()][string]$Ids)
    $want = @($Ids -split ',' | Where-Object { $_ })
    return @(foreach ($l in (tasks_lines)) { if ($l -cmatch '^- \[.\] \*\*(S[0-9a-z]*)\*\*' -and $want -ccontains $Matches[1]) { $Matches[1] } })
}
# block_unblock <id> <why>: 14.4 unblock: clear it in blocked.json, commit an UNBLOCKED entry, log, notify. The
# return is remembered in loopster/.state/returning ("<program> <id> <blocked secs>") for the metrics of its next
# attempt; that attempt restores its parked files first (block_unpark).
function block_unblock {
    param([string]$Id, [string]$Why)
    $since = blocked_entry_field $Id 'since'; $secs = 0L
    if ($since -cmatch '^[0-9]+$') { $secs = (now_s) - [long]$since }
    [void](blocked_py 'clear' @('--step', $Id))
    $keep = @(Read-LoopLines $script:RETURN_FILE | Where-Object { -not $_.StartsWith("$($script:program) $Id ") })
    Write-LoopFile $script:RETURN_FILE (((@($keep) + @("$($script:program) $Id $secs")) -join "`n") + "`n")
    $msg = "chore(loopster): unblocked $Id"
    runner_commit_begin $msg @('loopster/PROGRESS.md')
    Add-LoopText $script:PROGRESS_FILE "`n### $Id $($script:EM) UNBLOCKED $($script:EM) $(utc_of "$(now_s)")`n- Did: $Why`n- Handoff: runs next; parked files come back first`n"
    if (loop_commit $msg @('loopster/PROGRESS.md')) { runner_commit_end }
    else { loop_log "could not commit the UNBLOCKED entry of $Id; it stays in the working tree (the next start commits it)" }
    loop_log "unblocked: $Id $($script:EM) $Why; runs next"
    notify_event 'unblocked' $Id '' "$Id; $Why"
    $script:SKIP_LAST = ''
}
# block_recheck <all|due>: the 14.4 check point (no worker alive): every blocked step (all: runner start, after a
# finished step) or those whose next_check is due (due: after any other attempt end, after a wait on blocked), in
# file order. A down connection checks none. Per kind: worker/probe with a probe -> the probe (repo root, 60 s);
# worker without one -> passes; sandbox -> sandbox_check; agent -> agents/cli.py check; owner -> never by itself.
# LOOPSTER_BLOCK_AFTER=0 with steps still blocked: all are unblocked (the 4.1 order from here on).
function block_recheck {
    param([string]$Mode)
    if (-not $script:HAVE_PY -or -not [System.IO.File]::Exists($script:BLOCKED_FILE) -or -not [System.IO.File]::Exists((engine_path 'blocked.py'))) { return }
    # a step ticked or deferred meanwhile (the owner's defer, a manual tick) is no longer blocked: it holds nothing back
    [void](blocked_py 'refresh-held' @('--tasks', $script:TASKS_FILE))
    if ((block_secs) -eq 0) {
        foreach ($id in (in_file_order (out_text (blocked_py 'ids')))) { block_unblock $id 'LOOPSTER_BLOCK_AFTER=0' }
        return
    }
    if (-not (block_on)) { return }
    if ($Mode -ceq 'due') { $ids = @(out_words (blocked_py 'check-due' @('--tasks', $script:TASKS_FILE))) }
    elseif ($Mode -ceq 'all') { $ids = @(in_file_order (out_text (blocked_py 'ids'))) }
    else { $ids = @($Mode) }   # <id>: the owner's retry now of that step
    if (-not $ids.Count) { return }
    if (-not (conn_ok)) { return }
    foreach ($id in $ids) {
        $k = blocked_entry_field $id 'kind'; $probe = blocked_entry_field $id 'probe'; $why = ''; $detail = ''
        if ($k -ceq 'worker' -or $k -ceq 'probe') {
            if ($probe) { $prc = Invoke-Probe $probe; if ($prc -eq 0) { $why = 'probe passed' } else { $detail = "probe $probe exited $prc" } }
            else { $why = 'the step gets another try' }
        }
        elseif ($k -ceq 'sandbox') { if (sandbox_check) { $why = 'sandbox available' } else { $detail = "sandbox: $($script:ENV_DETAIL)" } }
        elseif ($k -ceq 'agent') {
            $a = blocked_entry_field $id 'fault'; if ($a.StartsWith('agent:')) { $a = $a.Substring(6) }; $a = $a.Split(':')[0]
            if ($a -and (agents_cli @('check', '--agent', $a)).Code -eq 0) { $why = 'agent available' } else { $detail = "$(if ($a) { $a } else { 'agent' }) unavailable" }
        }
        elseif ($k -ceq 'owner') { if ($script:RETRY_OWNER -and $script:RETRY_OWNER -ceq $id) { $why = 'owner retry now' } else { $detail = 'set aside by the owner' } }
        elseif ($k -ceq 'owner_action') {   # kit 4.7 (OWNER-UX 6d.1): the entry's probe; without one only the owner's retry now
            if ($probe) { $prc = Invoke-Probe $probe; if ($prc -eq 0) { $why = 'probe passed' } else { $detail = "waits for the owner; probe $probe exited $prc" } }
            elseif ($script:RETRY_OWNER -and $script:RETRY_OWNER -ceq $id) { $why = 'owner retry now' }
            else { $detail = "waits for the owner: $((blocked_entry_field $id 'reason') -replace '^owner:', '')" }
        }
        elseif ($k -ceq 'needs') {   # kit 4.7 (OWNER-UX 6d.2): the needs check (no bash needed; retry now runs it too, resolve skips it once)
            $nr = Invoke-Py (engine_path 'needs.py') @('check', '--tasks', $script:TASKS_FILE, '--step', $id, '--repo', $script:REPO_ROOT)
            if ($nr.Code -eq 0) { $why = 'needs met' } else { $detail = "needs still missing: $((blocked_entry_field $id 'reason') -replace '^needs:', '')" }
        }
        else { $why = 'the step gets another try' }
        if ($why) { block_unblock $id $why }
        else {
            loop_log "blocked check: $id $($script:EM) still failing ($detail)"
            [void](blocked_py 'checked' @('--step', $id, '--result', $detail, '--backoff-max', "$(to_seconds $script:ENV_BACKOFF_MAX)"))
        }
    }
    if ([System.IO.File]::Exists($script:BLOCKED_FILE)) { [void](blocked_py 'refresh-held' @('--tasks', $script:TASKS_FILE)) }
}
# block_wait_sig: changes when blocked.json, loopster/TASKS.md or the owner's files change (a wait on blocked ends)
function block_wait_sig { return "$(file_sig $script:BLOCKED_FILE) $(file_sig $script:TASKS_FILE) $(owner_sig)" }
# block_wait <comma ids>: 14.4 "Waiting on blocked" (no step ready, no worker alive): wait state kind=blocked until
# the earliest next_check, one log line per wait, notify + owner-queue line on the first wait of a stretch
# (BLOCK_WAITING, reset when an attempt starts). Polls every 15 s: owner requests, scheduled controls, the stop flag;
# ends early when blocked.json, loopster/TASKS.md or the owner's files change. The caller then re-checks.
# owner_waiting <comma ids>: kit 4.7 (OWNER-UX 6d.1): when nothing else can run and steps wait for an owner action, one
# line per change of the list: `waiting for owner: <id> (<what>), ...` (the hold and the probes go on as 14.4)
$script:OWNER_WAIT_LAST = ''; $script:OWNER_SRC = ''
function owner_waiting {
    param([AllowEmptyString()][string]$Ids)
    $parts = @()
    foreach ($id in @($Ids -split ',' | Where-Object { $_ })) {
        if ((blocked_entry_field $id 'kind') -cne 'owner_action') { continue }
        $parts += "$id ($((blocked_entry_field $id 'reason') -replace '^owner:', ''))"
    }
    $txt = $parts -join ', '
    if ($txt -and $txt -cne $script:OWNER_WAIT_LAST) { loop_log "waiting for owner: $txt" }
    $script:OWNER_WAIT_LAST = $txt
}
function block_wait {
    param([string]$Ids)
    $d = @((out_text (blocked_py 'due')) -split '\s+')
    $until = if ($d.Count -ge 2) { $d[1] } else { '' }; $secs = if ($d.Count -ge 3) { $d[2] } else { '' }
    if ($until -cnotmatch '^[0-9]+$') { $secs = '60'; $until = "$((now_s) + 60)" }
    if ($secs -cnotmatch '^[0-9]+$') { $secs = '0' }
    $until = [long]$until; $secs = [long]$secs
    # a check that is due already did not run (connection down, an engine error): wait one poll, never spin
    if ($secs -le 0) {
        $secs = [long](to_seconds $script:ENV_BACKOFF_MAX); if ($secs -le 0) { $secs = 15L }
        if ($secs -gt 15) { $secs = 15L }
        $until = (now_s) + $secs
    }
    $n = count_ids (held_up_of @($Ids -split ','))
    $idsC = $Ids -replace ',', ', '; $idsS = $Ids -replace ',', ' '
    wait_state_set 'blocked' "$until" "waiting on blocked $idsC"
    loop_log "waiting on blocked: $idsC (held up: $n); next check in $([long][math]::Floor(($secs + 59) / 60)) min (until $(hhmm_utc $until))"
    owner_waiting $Ids
    if (-not $script:BLOCK_WAITING) {
        $script:BLOCK_WAITING = $true
        notify_event 'waiting_blocked' ($Ids.Split(',')[0]) "$until" "$idsS; held up: $n"
        $md = $script:MD
        $q = "- $([DateTime]::UtcNow.ToString('yyyy-MM-dd', [Globalization.CultureInfo]::InvariantCulture)) $md Loopster waits on blocked steps $md $($script:program) $idsS $md owner: fix them, then retry now or mark resolved, or defer them $md meanwhile: nothing runs; held up: $n steps"
        if (-not (oq_has $q)) {
            $msg = "chore(loopster): waiting on blocked $idsS"
            runner_commit_begin $msg @($script:LOOPSTER_OWNER_QUEUE)
            if ((owner_queue_add $q) -and (loop_commit $msg @($script:LOOPSTER_OWNER_QUEUE))) { runner_commit_end }
            else { loop_log "could not write or commit the owner queue $($script:LOOPSTER_OWNER_QUEUE)" }
        }
    }
    $sig0 = block_wait_sig
    while ($true) {
        apply_owner_requests; problem_actions; schedule_due
        if ($script:PA_ACTED) { break }
        if (stop_requested) { break }
        if ((block_wait_sig) -cne $sig0) { break }
        $nap = $until - (now_s); if ($nap -le 0) { break }
        if ($nap -gt 15) { $nap = 15 }
        Start-Sleep -Seconds $nap
    }
    wait_state_clear
}
# block_unpark: at the start of every attempt (after baseline_ensure, before write_resume_note), the step's parked
# work comes back (parking.py unpark; 14.3). No branch loopster/parked/<id>: nothing is called. Sets UNPARK_NOTE (the
# resume-note reason) and RET_REC (the metrics of a returning attempt: returned, blocked_secs, unparked,
# parked_conflict).
function block_unpark {
    $id = $script:next_step; $n = 0; $conf = $false; $ret = ''; $em = $script:EM
    $script:UNPARK_NOTE = ''; $script:RET_REC = @()
    $rl = @(Read-LoopLines $script:RETURN_FILE)
    foreach ($l in $rl) { $f = @($l -split '\s+'); if ($f.Count -ge 3 -and $f[0] -ceq $script:program -and $f[1] -ceq $id) { $ret = $f[2] } }
    if ($ret) {
        $keep = @($rl | Where-Object { -not $_.StartsWith("$($script:program) $id ") })
        if ($keep.Count) { Write-LoopFile $script:RETURN_FILE (($keep -join "`n") + "`n") }
        else { Remove-Item -LiteralPath $script:RETURN_FILE -Force -ErrorAction SilentlyContinue }
    }
    if ($script:HAVE_PY -and $id -and [System.IO.File]::Exists((engine_path 'parking.py')) -and (parked_branch $id)) {
        $why = ''
        foreach ($l in ("$((Invoke-Git @('log', '-1', '--format=%b', "loopster/parked/$id")).Out)" -split "`r?`n")) { if ($l.StartsWith('Blocked: ')) { $why = $l.Substring(9); break } }
        $r = Invoke-Py (engine_path 'parking.py') @('unpark', '--step', $id, '--tasks', $script:TASKS_FILE, '--program', $script:program, '--json')
        engine_err_log $r.Err
        try { $o = $r.Out | ConvertFrom-Json -ErrorAction Stop } catch { $o = $null }
        $st = [string](jget $o 'status'); if (-not $st) { $st = 'failed' }
        if ($st -ceq 'restored') {
            $n = @(jget $o 'files' | Where-Object { $null -ne $_ }).Count
            loop_log "unpark: $id $em restored $n files from loopster/parked/$id"
            $script:UNPARK_NOTE = "parked work restored from loopster/parked/$id (the step was set aside: $(if ($why) { $why } else { 'blocked' }))"
        } elseif ($st -ceq 'conflict') {
            $conf = $true; $n = 0
            $oq = [string](jget $o 'owner_queue')
            $msg = "chore(loopster): unpark conflict $id"
            runner_commit_begin $msg @('loopster/TASKS.md', $script:LOOPSTER_OWNER_QUEUE)
            $cf = @('loopster/TASKS.md')
            if ($oq -and -not (oq_has $oq)) {
                if (owner_queue_add $oq) { $cf += $script:LOOPSTER_OWNER_QUEUE } else { loop_log "could not write the owner queue $($script:LOOPSTER_OWNER_QUEUE)" }
            }
            if (loop_commit $msg $cf) { runner_commit_end }
            else { loop_log "could not commit the unpark conflict note of $id; it stays in the working tree (the next start commits it)" }
            loop_log "unpark conflict: $id $em $((@(jget $o 'conflicts' | Where-Object { $null -ne $_ })) -join ', '); branch loopster/parked/$id kept; starting clean"
        } elseif ($st -ceq 'none' -or $st -ceq 'already' -or $st -ceq 'kept') { $n = 0 }
        else {
            $n = 0; $rs = [string](jget $o 'reason'); if (-not $rs) { $rs = 'no output' }
            loop_log "unpark failed: $id $em $rs; starting the step anyway"
        }
    }
    if ($ret) {
        $script:RET_REC = @('returned=1', "blocked_secs=$ret", "unparked=$n")
        if ($conf) { $script:RET_REC += 'parked_conflict=1' }
    }
}
# block_switch: the step about to start is not the one whose baseline is in loopster/.state/baseline.dirty, and that
# other step is still open with attempt files in the tree (a skip-ahead step's INCOMPLETE/CONTINUE/WAITING handoff
# or an interrupted attempt, then a blocked step returns or LOOPSTER_BLOCK_AFTER=0 unblocks all): its half-work is
# parked on loopster/parked/<id> (kind switch), so the starting step gets a clean tree and that step gets its files back
# from the branch when it runs again (block_unpark). Only with the block clock on or for a returning step; a park
# failure keeps the 4.1 behaviour (the files become the starting step's "dirty before the step") with a log line.
function block_switch {
    $nx = $script:next_step; $em = $script:EM
    if (-not $script:HAVE_PY -or -not $nx -or -not [System.IO.File]::Exists((engine_path 'parking.py'))) { return }
    if (-not [System.IO.File]::Exists($script:BASELINE_FILE)) { return }
    $bl = "$(@(Read-LoopLines $script:BASELINE_FILE) | Select-Object -First 1)"
    $pre = "# program=$($script:program) step="
    if (-not $bl.StartsWith($pre, [System.StringComparison]::Ordinal) -or $bl.Length -le $pre.Length) { return }
    $bid = $bl.Substring($pre.Length)
    if ($bid -ceq $(if ($nx.EndsWith('dx')) { $nx.Substring(0, $nx.Length - 2) } else { $nx })) { return }
    if (-not (block_on)) {
        $ret = $false
        foreach ($l in (Read-LoopLines $script:RETURN_FILE)) { $f = @($l -split '\s+'); if ($f.Count -ge 2 -and $f[0] -ceq $script:program -and $f[1] -ceq $nx) { $ret = $true } }
        if (-not $ret) { return }
    }
    $id = $bid; if (step_line_is "${bid}dx" ' ') { $id = "${bid}dx" }   # its open diagnose step ran last
    if (-not (step_line_is $id ' ')) { return }   # done, deferred or gone: its files stay (4.1)
    if (-not @(attempt_files).Count) { return }
    $r = Invoke-Py (engine_path 'parking.py') @('park', '--step', $id, '--kind', 'switch', '--reason', "set aside: $nx runs first",
        '--owner-queue', $script:LOOPSTER_OWNER_QUEUE)
    engine_err_log $r.Err
    $pout = out_first $r
    if ($pout.StartsWith('parked ')) {
        loop_log "set aside: $id $em $(@($pout -split '\s+')[1]) files parked on loopster/parked/$id ($nx runs first)"
        Remove-Item -LiteralPath $script:BASELINE_FILE -Force -ErrorAction SilentlyContinue
    } elseif ($pout -cne 'nothing') {
        if ($r.Code -eq 0) { $pout = "failed: $(if ($pout) { $pout } else { 'no output' })" }
        if (-not $pout) { $pout = "failed: parking.py exited $($r.Code)" }
        if ($pout.StartsWith('failed: ')) { $pout = $pout.Substring(8) }
        loop_log "park failed: $id $em $pout; its files stay in the tree ($nx runs first)"
    }
}
# block_drop <id>: after `step done:`, its restored parked branch goes (a branch never restored is the owner's)
function block_drop {
    param([string]$Id)
    if (-not $script:HAVE_PY -or -not $Id -or -not [System.IO.File]::Exists((engine_path 'parking.py'))) { return }
    if (-not (parked_branch $Id)) { return }
    $r = Invoke-Py (engine_path 'parking.py') @('drop', '--step', $Id); engine_err_log $r.Err
    if ((out_first $r) -ceq 'removed') { loop_log "parked branch loopster/parked/$Id removed (step done)" }
}
# block_next_name: the step that runs next as `step done:` names it (the first ready one without the blocked)
function block_next_name {
    $nx = ''
    if ([System.IO.File]::Exists($script:BLOCKED_FILE) -and (block_on)) {
        $ids = out_text (blocked_py 'ids')
        if ($ids) { $nx = out_first (deps_py @('ready', '--tasks', $script:TASKS_FILE, '--blocked', $ids)) }
    }
    if (-not $nx) { $nx = first_unchecked_id }
    return $nx
}

# ---- stuck steps, diagnose steps, deferral (kit 3.0) ------------------------------------------------
function tasks_lines { return @(Read-LoopLines $script:TASKS_FILE) }
function write_tasks { param([System.Collections.Generic.List[string]]$Lines) Write-LoopFile $script:TASKS_FILE ((($Lines -join "`n")) + "`n") }
function count_lines { param([string]$Re) return @(tasks_lines | Where-Object { $_ -cmatch $Re }).Count }
# stuck_reason <counted|waiting> <step> <planned rung> <counted> <noprog> <waits> <LOOPSTER_STUCK 0|1>
function stuck_reason {
    param([string]$Kind, [string]$Step, [string]$Planned, [long]$Cnt, [long]$NoProg, [long]$Waits, [string]$Mark)
    if ($Kind -eq 'waiting') { if ($Waits -gt 8) { return "$Waits WAITING outcomes" }; return '' }
    $stall = int_of $script:STALL_LIMIT 3
    if ($Mark -eq '1') { return 'worker printed LOOPSTER_STUCK' }
    if ($Planned -ceq (top_rung)) { return "failed on the top rung $Planned" }
    if (($script:LOOPSTER_ESCALATE -ne '1' -or $script:LOOPSTER_MODEL_SELECTION -ne '1') -and $Cnt -ge $stall) { return "$Cnt attempts and escalation is off" }
    if ($NoProg -ge $stall) { return "$NoProg attempts without progress" }
    if ($Step.EndsWith('dx')) { return 'the diagnosis failed' }
    if (diagnosed $Step) { return 'failed again after its diagnosis' }
    return ''
}
# insert_diagnose_step <id> <top rung>: the <id>dx line before <id>'s unchecked line; $false when <id>dx
# exists already or <id> has no unchecked line.
function insert_diagnose_step {
    param([string]$Id, [string]$Top)
    if (step_line_is "${Id}dx" '.') { return $false }
    if (-not (step_line_is $Id ' ')) { return $false }
    $line = "- [ ] **${Id}dx** {rung:$Top est:30m tok:4M} Diagnose and fix why $Id keeps failing: read every PROGRESS entry and loopster.log excerpt for $Id; find the root cause; fix it (code, environment, wrong assumption in the plan) or record why it cannot be fixed; add a `"Note from ${Id}dx`" under $Id; add an indented `"  - Dependents: <ids>|none`" line under $Id naming the later steps that cannot succeed without it. Verify: the root cause is named in PROGRESS and the Dependents line exists."
    $out = [System.Collections.Generic.List[string]]::new(); $d = $false
    foreach ($l in (tasks_lines)) { if (-not $d -and $l.StartsWith("- [ ] **$Id**")) { $out.Add($line); $d = $true }; $out.Add($l) }
    write_tasks $out
    return $true
}
# step_dependents <id>: the ids on <id>'s indented "  - Dependents: <ids>|none" line, space-separated.
function step_dependents {
    param([string]$Id)
    $on = $false; $ids = [System.Collections.Generic.List[string]]::new()
    foreach ($l in (tasks_lines)) {
        if ($l.StartsWith('- [')) { $on = ($l.IndexOf("] **$Id**") -eq 4); continue }
        if ($on -and $l -cmatch '^[ \t]+[^ \t]') {
            if ($l.StartsWith('  - Dependents:')) { foreach ($m in [regex]::Matches($l.Substring(15), 'S[0-9]+[a-z0-9]*')) { if (-not $ids.Contains($m.Value)) { $ids.Add($m.Value) } } }
            continue
        }
        $on = $false
    }
    return ($ids -join ' ')
}
# defer_steps <date> <reason> <ids>: the still-unchecked ones become `- [~]` with "  - Deferred <date>: <reason>"
# after each one's indented block.
function defer_steps {
    param([string]$Date, [string]$Reason, [string[]]$Ids)
    $note = "  - Deferred ${Date}: $Reason"; $set = " $($Ids -join ' ') "
    $out = [System.Collections.Generic.List[string]]::new(); $pending = $false
    foreach ($l in (tasks_lines)) {
        if ($pending -and $l -cnotmatch '^[ \t]+[^ \t]') { $out.Add($note); $pending = $false }
        if ($l -cmatch '^- \[ \] \*\*(S[0-9a-z]*)\*\*' -and $set.Contains(" $($Matches[1]) ")) { $out.Add('- [~]' + $l.Substring(5)); $pending = $true; continue }
        $out.Add($l)
    }
    if ($pending) { $out.Add($note) }
    write_tasks $out
}
# step_text <id>: the step's text without its id and tags, first 80 characters.
function step_text {
    param([string]$Id)
    foreach ($l in (tasks_lines)) {
        if ($l -cmatch ('^- \[.\] \*\*' + [regex]::Escape($Id) + '\*\* *(.*)$')) {
            $t = [regex]::Replace([regex]::Replace($Matches[1], '\{[^}]*\}', ''), '\s+', ' ')
            if ($t.StartsWith(' ')) { $t = $t.Substring(1) }
            if ($t.Length -gt 80) { $t = $t.Substring(0, 80) }
            if ($t.EndsWith(' ')) { $t = $t.Substring(0, $t.Length - 1) }
            return $t
        }
    }
    return ''
}
function interrupts_get {
    param([string]$Program, [string]$Step)
    $n = 0
    foreach ($l in (Read-LoopLines $script:INTERRUPTS_FILE)) { $f = @($l -split '\s+'); if ($f.Count -ge 3 -and $f[0] -ceq $Program -and $f[1] -ceq $Step) { $n = int_of $f[2] 0 } }
    return $n
}
function interrupts_put {
    param([string]$Program, [string]$Step, [long]$N)
    $sb = [System.Text.StringBuilder]::new()
    foreach ($l in (Read-LoopLines $script:INTERRUPTS_FILE)) { if (-not $l.StartsWith("$Program $Step ")) { [void]$sb.Append("$l`n") } }
    if ($N -gt 0) { [void]$sb.Append("$Program $Step $N`n") }
    Write-LoopFile $script:INTERRUPTS_FILE $sb.ToString()
}
# graph_dependents <id>: every step that depends on <id>, directly or through others (FEATURES 14.1: barriers,
# par, after:, <id>dx inheritance, old Dependents lines), space-separated in file order, from loopster/engine/deps.py;
# $null when python or deps.py is missing or the call fails (runner.sh graph_dependents).
function graph_dependents {
    param([string]$Id)
    $dp = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'deps.py')
    if (-not (Get-Python).Count -or -not [System.IO.File]::Exists($dp)) { return $null }
    $r = Invoke-Py $dp @('dependents', '--tasks', $script:TASKS_FILE, '--step', $Id)
    if ($r.Code -ne 0) { return $null }
    return ((@("$($r.Out)" -split "`r?`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ })) -join ' ')
}
# defer_step <id> <reason> <why> [<extra>]: <id>, an unfinished <id>dx and every open step that depends on <id>
# (graph_dependents; without the graph, the ids on <id>'s Dependents line as in 4.1) become `- [~]`; one
# owner-queue line naming them; committed as "chore(loopster): defer <id>".
function defer_step {
    param([string]$Id, [string]$Reason, [string]$Why, [string]$Extra = '')
    $today = [DateTime]::UtcNow.ToString('yyyy-MM-dd', [Globalization.CultureInfo]::InvariantCulture)
    $lineIds = @((step_dependents $Id) -split ' ' | Where-Object { $_ })
    $g = graph_dependents $Id
    $graph = ($null -ne $g)
    if ($graph) { $deps = @("$g" -split ' ' | Where-Object { $_ }) }
    else {
        $deps = $lineIds
        loop_log "deferral of ${Id}: no dependency graph (needs python3 and loopster/engine/deps.py); deferring the ids on its Dependents line only"
    }
    foreach ($d in $lineIds) {   # ids on the old Dependents line the graph does not use: unknown, or not after <id>
        if (-not (step_line_is $d '.')) { loop_log "Dependents of ${Id}: no step $d in loopster/TASKS.md; ignored" }
        elseif ($graph -and (step_line_is $d ' ') -and ($deps -notcontains $d)) { loop_log "Dependents of ${Id}: $d is not after ${Id}; ignored" }
    }
    $depOk = @()
    foreach ($d in $deps) { if ($d -cne "${Id}dx" -and (step_line_is $d ' ')) { $depOk += $d } }
    $own = @()
    if (step_line_is $Id ' ') { $own += $Id }
    if (step_line_is "${Id}dx" ' ') { $own += "${Id}dx" }
    if (-not ($own.Count + $depOk.Count)) { loop_log "step $Id stuck ($Why); nothing left to defer"; return }
    $text = step_text $Id
    # kit 4.2 (14.4): deferral wins over blocked; the parked work stays on its branch for the owner
    if ($script:HAVE_PY -and [System.IO.File]::Exists($script:BLOCKED_FILE) -and [System.IO.File]::Exists((engine_path 'blocked.py'))) {
        [void](blocked_py 'clear' @('--step', ((@($own) + @($depOk)) -join ',')))
    }
    if (parked_branch $Id) { $Extra = if ($Extra) { "$Extra; its parked work is on branch loopster/parked/$Id" } else { "its parked work is on branch loopster/parked/$Id" } }
    $msg = "chore(loopster): defer $Id"
    runner_commit_begin $msg @('loopster/TASKS.md', $script:LOOPSTER_OWNER_QUEUE)
    if ($own.Count) { defer_steps $today $Reason $own }
    if ($depOk.Count) { defer_steps $today "depends on deferred $Id" $depOk }
    $doneN = count_lines '^- \[x\]'; $total = count_lines '^- \[( |x|~)\]'
    $deps = if ($depOk.Count) { $depOk -join ' ' } else { 'none' }
    $ex = if ($Extra) { "; $Extra" } else { '' }
    $md = $script:MD
    $line = "- $today $md $(if ($text) { $text } else { $Id }) $md $($script:program) $Id $md owner: review the deferred step, its diagnosis ${Id}dx and dependents $deps$ex $md meanwhile: $doneN/$total steps of $($script:program) completed; the runner moved on"
    if (-not (owner_queue_add $line)) { loop_log "could not write the owner queue $($script:LOOPSTER_OWNER_QUEUE)" }
    if (loop_commit $msg @('loopster/TASKS.md', $script:LOOPSTER_OWNER_QUEUE)) { runner_commit_end }
    else { loop_log "could not commit the deferral of $Id; it stays in the working tree (the next start commits it)" }
    attempt_put $script:program $Id 0 '-'; attempt_put $script:program "${Id}dx" 0 '-'
    interrupts_put $script:program $Id 0; interrupts_put $script:program "${Id}dx" 0
    Remove-Item -LiteralPath $script:BASELINE_FILE -Force -ErrorAction SilentlyContinue
    loop_log "step $Id stuck ($Why): $Reason"
    loop_log "deferred: $($own -join ' ')$(if ($depOk.Count) { ' ' + ($depOk -join ' ') })"
    notify_event 'deferred' $Id '' $Reason
}
# step_stuck <step> <reason>: insert the diagnose step <step>dx (top rung) before <step> and commit it; a
# stuck diagnose step, or a step stuck after its diagnosis, is deferred.
function step_stuck {
    param([string]$Id, [string]$Why)
    notify_event 'stuck' $Id '' $Why
    if ($Id.EndsWith('dx')) { $base = $Id.Substring(0, $Id.Length - 2); defer_step $base "diagnosis $Id stuck" $Why; return }
    if (diagnosed $Id) { defer_step $Id "stuck after diagnosis (${Id}dx)" $Why; return }
    if ($script:LOOPSTER_DIAGNOSE -and $script:LOOPSTER_DIAGNOSE -ne '1') { defer_step $Id 'stuck, diagnose step off (LOOPSTER_DIAGNOSE=0)' $Why; return }
    $hadMarker = [System.IO.File]::Exists($script:RUNNER_COMMIT_FILE)
    $msg = "chore(loopster): diagnose $Id"
    runner_commit_begin $msg @('loopster/TASKS.md')
    if (-not (insert_diagnose_step $Id (top_rung))) {
        if (-not $hadMarker) { runner_commit_end }
        loop_log "step $Id stuck ($Why); ${Id}dx not inserted (it exists already or $Id is not unchecked)"
        return
    }
    $a = attempt_get $script:program $Id
    attempt_put $script:program $Id $a.Counted $a.Last 0 0
    if (loop_commit $msg @('loopster/TASKS.md')) { runner_commit_end }
    else { loop_log "could not commit the diagnose step ${Id}dx; it stays in loopster/TASKS.md (the next start commits it)" }
    loop_log "step $Id stuck ($Why); inserted ${Id}dx before it"
}

# ---- rung trial (kit 3.6, docs/lean-workers.md) --------------------------------------------------------
function trial_pinned {
    $step = $script:next_step
    if ($step.EndsWith('dx')) { return $true }
    $tm = [regex]::Match($script:STEP_LINE, '^.*(\{[^}]*rung:[^}]*\}).*$')
    $tagtxt = if ($tm.Success) { $tm.Groups[1].Value } else { '' }
    if ($tagtxt -cmatch '[{\s]pin(\s|}|$)') { return $true }
    if (-not $script:LOOPSTER_RUNG_TRIAL_PIN_RE) { return $false }
    $text = $script:STEP_LINE; $k = $text.IndexOf("**$step**"); if ($k -ge 0) { $text = $text.Substring($k + $step.Length + 4) }
    if ($tagtxt) { $k = $text.IndexOf($tagtxt); if ($k -ge 0) { $text = $text.Remove($k, $tagtxt.Length) } }
    $k = $text.IndexOf(' Verify:'); if ($k -ge 0) { $text = $text.Substring(0, $k) }
    try { return [regex]::IsMatch($text, $script:LOOPSTER_RUNG_TRIAL_PIN_RE, 'IgnoreCase') } catch { return $true }
}
# trial_arm <counted> <continues>: TRIAL_ARM (shifted|control|pinned|off), decided at the step's first attempt
# and kept in .state/trial ("<program> <step> <arm> <tag rung>"); alternate counter .state/trial-seq.
# kit 4.8 (FEATURES 21.5): with LOOPSTER_RUNG_TRIAL_VENDORS=1 a shifted step whose tier has a candidate of another vendor
# (`tiers.py next --why trial`) runs on it instead of one rung down; the line also carries "<candidate> <tier>".
function trial_arm {
    param([long]$Cnt, [long]$Conts)
    $tf = [System.IO.Path]::Combine($script:STATE_DIR, 'trial'); $sf = [System.IO.Path]::Combine($script:STATE_DIR, 'trial-seq')
    $stored = ''
    foreach ($l in (Read-LoopLines $tf)) { $f = @($l -split '\s+'); if ($f.Count -ge 3 -and $f[0] -ceq $script:program -and $f[1] -ceq $script:next_step) { $stored = $f[2] } }
    if ($stored) { $script:TRIAL_ARM = $stored; return }
    $script:TRIAL_ARM = 'off'
    if ($script:LOOPSTER_RUNG_TRIAL -eq 'off' -or $Cnt -ne 0 -or $Conts -ne 0) { return }
    $floor = $script:LOOPSTER_RUNG_TRIAL_FLOOR; if (-not (rung_valid $floor)) { $floor = rung_at 0 }
    if ($script:LOOPSTER_FLOOR_RUNG -and (rung_valid $script:LOOPSTER_FLOOR_RUNG)) { $floor = rung_max $floor $script:LOOPSTER_FLOOR_RUNG }
    if ((rung_index $script:BASE_RUNG) - 1 -lt (rung_index $floor)) { $script:TRIAL_ARM = 'off' }
    elseif (trial_pinned) { $script:TRIAL_ARM = 'pinned' }
    elseif ($script:LOOPSTER_RUNG_TRIAL -eq 'all') { $script:TRIAL_ARM = 'shifted' }
    else {
        $seq = int_of (@(Read-LoopLines $sf) | Select-Object -First 1) 0
        $script:TRIAL_ARM = if ($seq % 2 -eq 0) { 'shifted' } else { 'control' }
        Write-LoopFile $sf "$($seq + 1)`n"
    }
    $vr = ''
    if ($script:TRIAL_ARM -eq 'shifted' -and $script:LOOPSTER_RUNG_TRIAL_VENDORS -eq '1' -and (vendor_on)) {
        $q = vendor_query 'trial' @('--planned', $script:BASE_RUNG)
        if (-not $q.Err -and $q.Rung) { $vr = "$($q.Rung) $(if ($q.Tier) { $q.Tier } else { '-' })" }
    }
    Add-LoopText $tf "$($script:program) $($script:next_step) $($script:TRIAL_ARM) $($script:BASE_RUNG)$(if ($vr) { " $vr" })`n"
    if ($vr) { loop_log "trial: $($script:next_step) vendor $($script:BASE_RUNG) -> $($vr.Split(' ')[0])" }
    elseif ($script:TRIAL_ARM -eq 'shifted') { loop_log "trial: $($script:next_step) shifted $($script:BASE_RUNG) -> $(rung_at ((rung_index $script:BASE_RUNG) - 1))" }
}
# trial_vendor_rung: @(candidate, tier) of the current step's vendor trial (.state/trial), or @()
function trial_vendor_rung {
    $v = @()
    foreach ($l in (Read-LoopLines ([System.IO.Path]::Combine($script:STATE_DIR, 'trial')))) {
        $f = @($l.Trim() -split '\s+')
        if ($f.Count -ge 5 -and $f[0] -ceq $script:program -and $f[1] -ceq $script:next_step -and $f[2] -ceq 'shifted') { $v = @($f[4], $(if ($f.Count -ge 6) { $f[5] } else { '-' })) }
    }
    return ,$v
}
# trial_vendor <counted> <last rung> <diagnosed 0|1>: the vendor trial's choice instead of vendor_choose (21.5); the
# first attempt runs on the stored candidate, a failed trial attempt retries on the tier's first candidate (no
# escalation), later attempts escalate as usual. $false = not a vendor trial.
function trial_vendor {
    param([long]$Counted, [string]$Last, [string]$Dx)
    if ($script:TRIAL_ARM -cne 'shifted' -or $Dx -eq '1') { return $false }
    $v = trial_vendor_rung
    if ($v.Count -lt 2) { return $false }
    if ($Counted -eq 0) {
        $script:VENDOR_DEFER = ''; $script:TIER = ''
        $script:PLANNED_RUNG = $v[0]; $script:RUNG = $v[0]
        if ($script:TIER_TAG -and $v[1] -cne '-') { $script:TIER = $v[1] }
        return $true
    }
    if ($Last -cne $v[0]) { return $false }
    $q = vendor_query 'start' @('--planned', $script:BASE_RUNG)
    if ($q.Err -or -not $q.Rung) { return $false }
    $script:VENDOR_DEFER = ''; $script:TIER = ''
    if ($script:TIER_TAG) { $script:TIER = $q.Tier }
    loop_log "vendor switch: $($script:next_step) $($v[0]) $([char]0x2192) $($q.Rung) (rung trial failed)"
    $script:PLANNED_RUNG = $q.Rung; $script:RUNG = $q.Rung
    if ($script:RUNG.StartsWith('fable-') -and (fable_blocked)) { $script:RUNG = $script:FABLE_FALLBACK_RUNG }
    return $true
}
# trial_safety_check: after a `step done:` with the trial on, `metrics.py trial-check` may stop it:
# LOOPSTER_RUNG_TRIAL="off" in loopster/models.conf, one owner-queue line, one runner commit, log "trial stopped: <why>".
function trial_safety_check {
    if (-not $script:HAVE_PY -or $script:LOOPSTER_RUNG_TRIAL -eq 'off') { return }
    $r = Invoke-Py $script:LOOPSTER_METRICS @('trial-check', $script:LOOPSTER_DIR, $script:LOOPSTER_RUNG_TRIAL)
    if ($r.Code -ne 0) { return }
    $out = "$($r.Out)".Trim()
    if (-not $out.StartsWith('stop ')) { return }
    $why = $out.Substring(5)
    $msg = 'chore(loopster): stop rung trial'
    runner_commit_begin $msg @('loopster/models.conf', $script:LOOPSTER_OWNER_QUEUE)
    $lines = [System.Collections.Generic.List[string]]::new(); $hit = $false
    foreach ($l in (Read-LoopLines $script:MODELS_CONF)) { if ($l -cmatch '^\s*(export\s+)?LOOPSTER_RUNG_TRIAL=') { $lines.Add('LOOPSTER_RUNG_TRIAL="off"'); $hit = $true } else { $lines.Add($l) } }
    if (-not $hit) { $lines.Add('LOOPSTER_RUNG_TRIAL="off"') }
    Write-LoopFile $script:MODELS_CONF (($lines -join "`n") + "`n")
    $script:LOOPSTER_RUNG_TRIAL = 'off'
    $md = $script:MD
    $today = [DateTime]::UtcNow.ToString('yyyy-MM-dd', [Globalization.CultureInfo]::InvariantCulture)
    if (-not (owner_queue_add "- $today $md rung trial stopped $md $($script:program) $md owner: $why; review the Quality and Trial tables, set LOOPSTER_RUNG_TRIAL in loopster/models.conf to resume $md meanwhile: every step runs on its tagged rung")) {
        loop_log "could not write the owner queue $($script:LOOPSTER_OWNER_QUEUE)"
    }
    if (loop_commit $msg @('loopster/models.conf', $script:LOOPSTER_OWNER_QUEUE)) { runner_commit_end }
    else { loop_log 'could not commit the rung trial stop; it stays in the working tree (the next start commits it)' }
    loop_log "trial stopped: $why"
}

# ---- resume of an interrupted attempt (kit 3.0) ------------------------------------------------------
# Loop-owned paths (TASKS, PROGRESS, archive, owner queue) are never in a step's baseline, never attempt files.
function loop_owned { param([string]$P) return ($P -ceq 'loopster/TASKS.md' -or $P -ceq 'loopster/PROGRESS.md' -or $P.StartsWith('loopster/archive/') -or $P -ceq $script:LOOPSTER_OWNER_QUEUE) }
function step_dirty_lines { foreach ($l in ((dirty_list_text) -split "`n")) { if ($l -and -not (loop_owned $l.Substring(3))) { $l } } }
function loop_dirty_lines { foreach ($l in ((dirty_list_text) -split "`n")) { if ($l -and (loop_owned $l.Substring(3))) { $l } } }
function hash_of { param([string]$P) $r = Invoke-Git @('hash-object', '--', $P); if ($r.Code -eq 0 -and $r.Out.Trim()) { return $r.Out.Trim() }; return '-' }
function baseline_ensure {
    param([string]$Program, [string]$Step)
    if ((@(Read-LoopLines $script:BASELINE_FILE) | Select-Object -First 1) -ceq "# program=$Program step=$Step") { return }
    $sb = [System.Text.StringBuilder]::new("# program=$Program step=$Step`n# started=$(now_s)`n")
    foreach ($l in (step_dirty_lines)) { [void]$sb.Append("$(hash_of $l.Substring(3)) $l`n") }
    Write-LoopFile $script:BASELINE_FILE $sb.ToString()
}
function baseline_lines {
    foreach ($l in (Read-LoopLines $script:BASELINE_FILE)) {
        if ($l.StartsWith('#')) { continue }
        $x = [regex]::Replace($l, '^[^ ]* ', '')
        if ($x.Length -ge 3 -and -not (loop_owned $x.Substring(3))) { $x }
    }
}
function attempt_files {
    if (-not [System.IO.File]::Exists($script:BASELINE_FILE)) { return }
    $seen = @{}
    foreach ($l in (Read-LoopLines $script:BASELINE_FILE)) { if (-not $l.StartsWith('#')) { $seen[[regex]::Replace($l, '^[^ ]* .. ', '')] = 1 } }
    foreach ($l in (step_dirty_lines)) { if (-not $seen.ContainsKey($l.Substring(3))) { $l } }
}
function foreign_changed {
    foreach ($l in (Read-LoopLines $script:BASELINE_FILE)) {
        if ($l.StartsWith('#')) { continue }
        $i = $l.IndexOf(' '); if ($i -lt 0) { continue }
        $p = $l.Substring($i + 1); if ($p.Length -lt 3) { continue }; $p = $p.Substring(3)
        if (loop_owned $p) { continue }
        if ((hash_of $p) -cne $l.Substring(0, $i)) { $p }
    }
}
# write_resume_note: loopster/.state/resume-note for the worker (loopster/PROMPT.md step 5).
function write_resume_note {
    $af = @(attempt_files); $lf = @(loop_dirty_lines)
    $step = $script:next_step
    if ($step -cne $script:RESUME_STEP -and -not $af.Count -and -not $lf.Count) { Remove-Item -LiteralPath $script:RESUME_NOTE -Force -ErrorAction SilentlyContinue; return }
    $sb = [System.Text.StringBuilder]::new("step=$step`nprogram=$($script:program)`n")
    if ($step -ceq $script:RESUME_STEP) {
        [void]$sb.Append("reason=interrupted (the runner or the machine stopped during the attempt)`n")
        [void]$sb.Append("started=$($script:RESUME_STARTED) ($(utc_of $script:RESUME_STARTED))`n")
        [void]$sb.Append("detected=$($script:RESUME_DETECTED) ($(utc_of $script:RESUME_DETECTED))`n")
        [void]$sb.Append("rung=$($script:RESUME_OF_RUNG)`n")
    } else {
        if ($af.Count -and $script:UNPARK_NOTE) { [void]$sb.Append("reason=$($script:UNPARK_NOTE)`n") }
        elseif ($af.Count -and $step -ceq $script:KILL_NOTE_STEP) { [void]$sb.Append("reason=$($script:KILL_NOTE_REASON)`n") }
        elseif ($af.Count) {
            if ($step.EndsWith('dx')) { [void]$sb.Append("reason=attempts of $($step.Substring(0, $step.Length - 2)) (the step this one diagnoses) left changes`n") }
            else { [void]$sb.Append("reason=an earlier attempt of this step left changes`n") }
        }
        if (-not $af.Count) { [void]$sb.Append("reason=Loopster's own files have uncommitted changes`n") }
    }
    [void]$sb.Append("dirty before the step (not Loopster's; never touch):`n")
    foreach ($l in (baseline_lines)) { [void]$sb.Append("$l`n") }
    [void]$sb.Append("dirty now (Loopster files not included):`n")
    foreach ($l in (step_dirty_lines)) { [void]$sb.Append("$l`n") }
    [void]$sb.Append("Loopster files (Loopster's own; keep their changes and commit them with your step):`n")
    foreach ($l in $lf) { [void]$sb.Append("$l`n") }
    [void]$sb.Append("attempt files (dirty now, not dirty before; finish or discard only these, and only those this step's work explains: the owner may have changed others meanwhile):`n")
    foreach ($l in $af) { [void]$sb.Append("$l`n") }
    [void]$sb.Append("foreign files changed during the attempt (dirty before, content changed since; never discard; mention in PROGRESS):`n")
    foreach ($l in (foreign_changed)) { [void]$sb.Append("$l`n") }
    Write-LoopFile $script:RESUME_NOTE $sb.ToString()
}
# kill_orphan_worker <pid> <boot id> <step>: a worker still running after its runner died (same boot, still a
# loop worker's command line). On Windows the Job Object closed with the runner has normally killed it already.
function kill_orphan_worker {
    param([string]$WorkerPid, [string]$Boot, [string]$Step)
    $n = 0
    if (-not [int]::TryParse($WorkerPid, [ref]$n) -or $Boot -cne (boot_id)) { return }
    $p = Get-Process -Id $n -ErrorAction SilentlyContinue
    if (-not $p) { return }
    $cl = ''; try { $cl = [string]$p.CommandLine } catch { }
    $exe = [System.IO.Path]::GetFileName([string]$script:CLAUDE_CMD[-1])
    if (-not $cl -or -not $cl.Contains(' -p ') -or -not $cl.Contains($exe)) { return }
    try { $p.Kill($true) } catch { }
    loop_log "killed orphan worker $n of step $Step"
}
# remove_stale_git_locks [<from> <to>]: git locks older than 60 s; with an epoch span also younger locks last
# modified inside it (a killed attempt's start and kill time). The owner's git elsewhere is safe.
function remove_stale_git_locks {
    param([long]$From = 0, [long]$To = 0)
    $r = Invoke-Git @('rev-parse', '--absolute-git-dir')
    if ($r.Code -ne 0) { return }
    $gd = $r.Out.Trim()
    $files = @("$gd/index.lock", "$gd/HEAD.lock") + @(Get-ChildItem -LiteralPath "$gd/refs/heads" -Recurse -File -Filter '*.lock' -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName })
    foreach ($f in $files) {
        if (-not [System.IO.File]::Exists($f)) { continue }
        $m = [DateTimeOffset]::new([System.IO.File]::GetLastWriteTimeUtc($f)).ToUnixTimeSeconds()
        $age = (now_s) - $m
        if ($age -le 60) { if (-not $From) { continue }; if ($m -lt $From -or $m -gt $To) { continue } }
        try { Remove-Item -LiteralPath $f -Force -ErrorAction Stop } catch { continue }
        loop_log "removed stale git lock $([System.IO.Path]::GetRelativePath($gd, $f).Replace('\', '/')) (${age}s old)"
    }
}
# complete_runner_commit: a leftover .state/runner-commit means the runner died between its own edit and the
# commit: commit exactly the marker's paths (an uncommitted tick of the interrupted worker's step undone first).
function complete_runner_commit {
    if (-not [System.IO.File]::Exists($script:RUNNER_COMMIT_FILE)) { return }
    $msg = kv 'msg' $script:RUNNER_COMMIT_FILE
    $add = @(); $com = @()
    foreach ($l in (Read-LoopLines $script:RUNNER_COMMIT_FILE)) {
        if (-not $l.StartsWith('path=')) { continue }
        $p = $l.Substring(5); if (-not $p) { continue }
        if ((Test-Path -LiteralPath $p) -or (Invoke-Git @('ls-files', '--error-unmatch', '--', $p)).Code -eq 0) { $add += $p; $com += $p }
        elseif ((Invoke-Git @('cat-file', '-e', "HEAD:$p")).Code -eq 0) { $com += $p }
    }
    $cs = kv 'step' $script:CURRENT_FILE; if ($cs) { untick_uncommitted $cs }
    if (-not $com.Count -or -not (Invoke-Git (@('status', '--porcelain', '--') + $com)).Out.Trim()) {
        loop_log "runner-commit marker ($msg): nothing left to commit; dropped"
        runner_commit_end; return
    }
    remove_stale_git_locks
    $ok = (-not $add.Count) -or (Invoke-Git (@('add', '--') + $add)).Code -eq 0
    if ($ok) { $ok = (Invoke-Git (@('commit', '-q', '-m', "chore(loopster): complete interrupted runner commit ($msg)", '--') + $com)).Code -eq 0 }
    if ($ok) { loop_log "completed an interrupted runner commit ($msg): $($com -join ' ')"; runner_commit_end }
    else { loop_log "could not complete the interrupted runner commit ($msg); loopster/.state/runner-commit kept for the next start" }
}
# record_attempt_of <current file> <outcome>: a metrics line for an attempt this runner did not see to its end
# (the bash runner's subshell with the attempt's values).
function record_attempt_of {
    param([string]$Cur, [string]$Outcome)
    $save = @{}
    foreach ($k in 'program', 'next_step', 'RUNG', 'BASE_RUNG', 'TRIAL_ARM', 'ATTEMPT', 'rc', 'start', 'elapsed', 'info', 'resume_used', 'est_secs', 'est_tokens', 'est_src') { $save[$k] = Get-Variable -Name $k -Scope Script -ValueOnly -ErrorAction SilentlyContinue }
    try {
        $script:program = kv 'program' $Cur; $script:next_step = kv 'step' $Cur; $script:RUNG = kv 'rung' $Cur
        $script:BASE_RUNG = kv 'base_rung' $Cur; $script:TRIAL_ARM = kv 'trial_arm' $Cur; $script:ATTEMPT = kv 'attempt' $Cur
        $script:rc = ''; $script:start = kv 'started' $Cur; $script:elapsed = (now_s) - (int_of $script:start 0)
        $script:info = ''; $raw = kv 'out' $Cur
        if ($script:HAVE_PY -and $raw -and [System.IO.File]::Exists($raw)) {
            if ((Invoke-Py $script:LOOPSTER_METRICS @('extract', $raw, "$raw.txt", "$raw.info")).Code -eq 0) { $script:info = "$raw.info" }
        }
        $script:resume_used = 0; $script:est_secs = ''; $script:est_tokens = ''; $script:est_src = ''
        record_attempt $Outcome
    } finally { foreach ($k in $save.Keys) { Set-Variable -Name $k -Scope Script -Value $save[$k] } }
}
# recover_interrupted: a leftover .state/current is an attempt this runner did not see to its end. Sets
# RESUME_STEP/RESUME_RUNG/RESUME_STARTED/RESUME_DETECTED/RESUME_OF_RUNG for the step's next attempt.
function recover_interrupted {
    $cur = $script:CURRENT_FILE
    if (-not [System.IO.File]::Exists($cur)) { return }
    $cProg = kv 'program' $cur; $cStep = kv 'step' $cur; $cRung = kv 'rung' $cur
    if (-not [System.IO.File]::Exists($script:TASKS_FILE) -or -not $cStep -or $cProg -cne (program_slug $script:TASKS_FILE)) {
        loop_log "dropping the record of an interrupted attempt ($cProg $(if ($cStep) { $cStep } else { '?' })): not the active program"
        Remove-Item -LiteralPath $cur -Force -ErrorAction SilentlyContinue; return
    }
    if (-not (kv 'recovered' $cur)) {
        kill_orphan_worker (kv 'worker_pid' $cur) (kv 'boot_id' $cur) $cStep
        remove_stale_git_locks
    }
    if (head_has_tick $cStep) {
        loop_log "interrupted attempt of $cStep had finished"
        record_attempt_of $cur 'done_orphan'
        activity_keep (kv 'out' $cur) (kv 'program' $cur) (kv 'step' $cur) (kv 'attempt' $cur) (kv 'rung' $cur)
        drop_raw (kv 'out' $cur)
        attempt_put $cProg $cStep 0 '-'; interrupts_put $cProg $cStep 0
        Remove-Item -LiteralPath $script:RESUME_NOTE, $cur -Force -ErrorAction SilentlyContinue
        if (-not $cStep.EndsWith('dx')) { Remove-Item -LiteralPath $script:BASELINE_FILE -Force -ErrorAction SilentlyContinue }
        return
    }
    untick_uncommitted $cStep
    $bStep = if ($cStep.EndsWith('dx')) { $cStep.Substring(0, $cStep.Length - 2) } else { $cStep }
    $cd = [System.IO.Path]::Combine($script:STATE_DIR, 'current.dirty')
    # (a parallel worker has its own worktree and leaves nothing on the main tree)
    if (-not (kv 'worker' $cur) -and (@(Read-LoopLines $script:BASELINE_FILE) | Select-Object -First 1) -cne "# program=$cProg step=$bStep" -and [System.IO.File]::Exists($cd)) {
        $sb = [System.Text.StringBuilder]::new("# program=$cProg step=$bStep`n# started=$(kv 'started' $cur)`n")
        foreach ($l in (Read-LoopLines $cd)) { if ($l.Length -ge 3 -and -not (loop_owned $l.Substring(3))) { [void]$sb.Append("$(hash_of $l.Substring(3)) $l`n") } }
        Write-LoopFile $script:BASELINE_FILE $sb.ToString()
    }
    if (-not (kv 'recovered' $cur)) {
        $n = (interrupts_get $cProg $cStep) + 1; interrupts_put $cProg $cStep $n
        Add-LoopText $cur "recovered=$(now_s)`ninterruptions=$n`n"
        if ($n -ge 2) {
            $a = attempt_get $cProg $cStep
            $cnt = $a.Counted + 1; $np = $a.NoProg + 1
            attempt_put $cProg $cStep $cnt $cRung $np $a.Waits $a.Conts
            record_attempt_of $cur 'interrupted'
            $pr = kv 'planned_rung' $cur; if (-not $pr) { $pr = $cRung }
            $saveProg = $script:program; $script:program = $cProg
            try {
                $why = stuck_reason 'counted' $cStep $pr $cnt $np $a.Waits '0'
                $esc = ''
                if (-not $why -and $script:LOOPSTER_ESCALATE -eq '1' -and $script:LOOPSTER_MODEL_SELECTION -eq '1' -and (rung_valid $cRung)) { $esc = "; next attempt escalates to $(policy_up $cRung)" }
                loop_log "step $cStep interrupted $n times: this interruption counts as a failed attempt$esc."
                if ($why) { step_stuck $cStep $why }
            } finally { $script:program = $saveProg }
        }
        activity_keep (kv 'out' $cur) (kv 'program' $cur) (kv 'step' $cur) (kv 'attempt' $cur) (kv 'rung' $cur)
        drop_raw (kv 'out' $cur)
    }
    if (-not (step_line_is $cStep ' ')) {
        loop_log "interrupted step $cStep is no longer unchecked; not resuming it"
        Remove-Item -LiteralPath $cur, $script:RESUME_NOTE -Force -ErrorAction SilentlyContinue; return
    }
    $script:RESUME_STEP = $cStep; $script:RESUME_STARTED = kv 'started' $cur; $script:RESUME_DETECTED = kv 'recovered' $cur; $script:RESUME_OF_RUNG = $cRung
    if ((int_of (kv 'interruptions' $cur) 99) -le 1) { $script:RESUME_RUNG = $cRung }
    loop_log "resuming step $cStep (interrupted at $(utc_of $script:RESUME_STARTED))"
}

# ---- owner requests and the upgrade hand-over (kit 3.7, CONTROLS 1.4, 4) -------------------------------
# apply_owner_requests: between attempts the runner applies the owner's pending requests
# (loopster/.state/requests/*.json) through `controls.py apply --as-runner` and logs each output line.
# schedule_due (kit 4.1, FEATURES § 12.6): fires the due scheduled controls of loopster/.state/schedule.json
# (`controls.py schedule due --fire`: pause, stop flag, resume) and logs each line as printed, e.g.
# `schedule fired: <kind> <args> (<rule id>)`. Called between attempts (the loop top, so in every gate wait round
# too), in the usage-limit and environment-fault wait rounds, and right after a step is ticked. Nothing runs while
# no rule is pending. A failing call (an older controls.py without `schedule` exits 2) is ignored, one log line
# per distinct error.
$script:SCHED_FILE = [System.IO.Path]::Combine($script:STATE_DIR, 'schedule.json'); $script:SCHED_ERR = ''
function schedule_due {
    if (-not $script:HAVE_CONTROLS -or -not [System.IO.File]::Exists($script:SCHED_FILE)) { return }
    $txt = try { [System.IO.File]::ReadAllText($script:SCHED_FILE) } catch { '' }
    if ($txt -notmatch '"state"\s*:\s*"pending"') { return }
    $r = Invoke-Py $script:CONTROLS_PY @('--loop-dir', $script:LOOPSTER_DIR, 'schedule', 'due', '--fire')
    if ($r.Code -ne 0) {
        $e = ("$($r.Out) $($r.Err)" -replace '\s+', ' ').Trim()
        $line = "schedule: due check failed (rc $($r.Code): $($e.Substring(0, [math]::Min(300, $e.Length))))"
        if ($script:SCHED_ERR -ne $line) { loop_log $line }
        $script:SCHED_ERR = $line; return
    }
    $script:SCHED_ERR = ''
    foreach ($l in ("$($r.Out)" -split "`r?`n")) { if ($l) { loop_log $l } }
}
function apply_owner_requests {
    if (-not $script:HAVE_CONTROLS) { return }
    $rd = [System.IO.Path]::Combine($script:STATE_DIR, 'requests')
    if (-not @(Get-ChildItem -LiteralPath $rd -Filter '*.json' -File -ErrorAction SilentlyContinue).Count) { return }
    $r = Invoke-Py $script:CONTROLS_PY @('--loop-dir', $script:LOOPSTER_DIR, 'apply', '--as-runner')
    foreach ($l in (("$($r.Out)`n$($r.Err)") -split "`r?`n")) { if ($l) { loop_log "controls: $l" } }
}
# problem_actions (kit 4.2, FEATURES 14.7): the owner's retry-now, resolve and skip requests, which `apply
# --as-runner` hands over in loopster/.state/problem-actions (`<action>\t<step|->\t<actor>\t<reason>`). Called with no
# worker of the main tree alive: at the loop top and in the env-fault and blocked waits. PA_ACTED: one was applied
# (the caller's wait ends). The runner.sh twin.
$script:PA_FILE = [System.IO.Path]::Combine($script:STATE_DIR, 'problem-actions')
function problem_actions {
    $script:PA_ACTED = $false
    $f = "$($script:PA_FILE).run"
    try { if ((Get-Item -LiteralPath $script:PA_FILE -ErrorAction Stop).Length -eq 0) { return } } catch { return }
    try { Move-Item -LiteralPath $script:PA_FILE -Destination $f -Force -ErrorAction Stop } catch { return }
    if (-not $script:program) { $script:program = program_slug $script:TASKS_FILE }
    foreach ($l in @(Read-LoopLines $f)) {
        $p = @($l -split "`t")
        if (-not $p[0]) { continue }
        $act = $p[0]; $sid = if ($p.Count -gt 1 -and $p[1] -cne '-') { $p[1] } else { '' }
        $who = if ($p.Count -gt 2) { $p[2] } else { '' }; $why = if ($p.Count -gt 3) { $p[3] } else { '' }
        $script:PA_ACTED = $true
        if ($act -ceq 'retry-now') { owner_retry_now $sid }
        elseif ($act -ceq 'resolve') {
            # the owner's --reason after the words, as the no-runner path writes it (S023); "owner resolved" = none given
            $r = if (-not $why -or $why -ceq 'owner resolved') { 'owner resolved' } else { "owner resolved: $why" }
            # kit 4.7 (OWNER-UX 6d.2): a needs block the owner resolved runs once without the needs check
            if ($sid -and (blocked_entry_field $sid 'kind') -ceq 'needs') { $script:NEEDS_WAIVE = $sid }
            if ($sid -and (blocked_entry_field $sid 'step')) { block_unblock $sid $r }
            else { loop_log "owner resolve: $(if ($sid) { $sid } else { '?' }) is not blocked; nothing to do" }
        }
        elseif ($act -ceq 'skip') { owner_skip $sid $who $why }
    }
    Remove-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue
}
# owner_retry_now [<id>]: a blocked step is checked now (an owner block: unblocked); a step in an env-fault wait
# ends its back-off (the caller's wait ends on PA_ACTED); no id: every blocked step is re-checked now
function owner_retry_now {
    param([AllowEmptyString()][string]$Id)
    if (-not $Id) { loop_log 'owner retry now: every blocked step is re-checked; the current wait ends'; block_recheck 'all'; return }
    if (blocked_entry_field $Id 'step') { $script:RETRY_OWNER = $Id; block_recheck $Id; $script:RETRY_OWNER = '' }
    else { loop_log "owner retry now: $Id $($script:EM) the back-off ends; the step is tried again"; $script:env_waits = 0 }
}
# owner_skip <id> <actor> <reason>: 14.4 "Owner skip": block the step at once with kind owner, park its work (only
# when its attempt files are in the tree), skip ahead. Refused (one log line) when skip-ahead is off, the step is not
# open or is blocked already.
function owner_skip {
    param([string]$Id, [AllowEmptyString()][string]$By, [AllowEmptyString()][string]$Why)
    if (-not $By) { $By = 'owner' }; if (-not $Why) { $Why = 'set aside by the owner' }
    $keep = $script:next_step
    $sv = @($script:env_waits, $script:ENV_PROBE, $script:ENV_PROBE_STEP, $script:BLOCK_NOW, $script:SAME_FAULT_SIG, $script:BLOCK_KIND, $script:BLOCK_FAULT, $script:BLOCK_REASON)
    if (-not (block_on)) { loop_log "owner skip: $Id refused: skip-ahead is off (LOOPSTER_BLOCK_AFTER=0)"; return }
    if (-not @(tasks_lines | Where-Object { $_.StartsWith("- [ ] **$Id**", [System.StringComparison]::Ordinal) }).Count) { loop_log "owner skip: $Id refused: it is not an open step"; return }
    if (blocked_entry_field $Id 'step') { loop_log "owner skip: $Id refused: it is blocked already"; return }
    $bl = ''
    if ([System.IO.File]::Exists($script:BASELINE_FILE)) { $bl = "$(@(Read-LoopLines $script:BASELINE_FILE) | Select-Object -First 1)" }
    $script:BLOCK_NOPARK = ($bl -cne "# program=$($script:program) step=$Id")
    $script:next_step = $Id; $script:BLOCK_KIND = 'owner'; $script:BLOCK_FAULT = 'owner'; $script:BLOCK_REASON = $Why
    $script:BLOCK_WAITED = 0L; $script:BLOCK_BY = $By
    if (-not (block_step)) { loop_log "owner skip: $Id could not be set aside; it stays open" }
    $script:BLOCK_BY = ''; $script:BLOCK_NOPARK = $false; $script:SKIP_LAST = ''
    if ($Id -cne $keep) {
        $script:env_waits = $sv[0]; $script:ENV_PROBE = $sv[1]; $script:ENV_PROBE_STEP = $sv[2]; $script:BLOCK_NOW = $sv[3]
        $script:SAME_FAULT_SIG = $sv[4]; $script:BLOCK_KIND = $sv[5]; $script:BLOCK_FAULT = $sv[6]; $script:BLOCK_REASON = $sv[7]
    }
    $script:next_step = $keep
}
# upgrade_check: loopster/.state/owner_upgrade (at=step|program) hands over to a copy of loopster/upgrade_helper.ps1
# (loopster/.state/upgrade_helper.run.ps1, started detached: CIM on Windows, setsid elsewhere), then exit 9.
$script:UPGRADE_REQ = [System.IO.Path]::Combine($script:STATE_DIR, 'owner_upgrade')
function first_line_of { param([string]$Path) $l = @(Read-LoopLines $Path); if ($l.Count) { return ($l[0] -replace '\s', '') }; return '' }
function upgrade_check {
    if (-not [System.IO.File]::Exists($script:UPGRADE_REQ)) { return }
    $helper = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'upgrade_helper.ps1')
    $run = [System.IO.Path]::Combine($script:STATE_DIR, 'upgrade_helper.run.ps1')
    $at = kv 'at' $script:UPGRADE_REQ
    if ($at -ceq 'program') { if ((unchecked_in $script:TASKS_FILE) -ne 0) { return } }
    elseif ($at -cne 'step') {
        loop_log "upgrade request ignored and removed: at='$at' (step or program)"
        Remove-Item -LiteralPath $script:UPGRADE_REQ -Force -ErrorAction SilentlyContinue; return
    }
    $from = first_line_of ([System.IO.Path]::Combine($script:LOOPSTER_DIR, 'KIT_VERSION')); if (-not $from) { $from = 'unknown' }
    $to = first_line_of ([System.IO.Path]::Combine((loop_kit_home), 'VERSION')); if (-not $to) { $to = 'unknown' }
    if (-not [System.IO.File]::Exists($helper)) {
        loop_log "upgrade requested at $at boundary, but loopster/upgrade_helper.ps1 is missing; request removed (run $([System.IO.Path]::Combine((loop_kit_home), 'install.ps1')) by hand while the runner is stopped)"
        Remove-Item -LiteralPath $script:UPGRADE_REQ -Force -ErrorAction SilentlyContinue; return
    }
    loop_log "upgrade requested at $at boundary: $from -> $to; handing over to the upgrade helper"
    $slug = ''; try { $slug = program_slug $script:TASKS_FILE } catch { }
    Write-LoopFile $script:UPGRADE_PENDING "from=$from`nto=$to`nt=$(now_s)`nat=$at`nprogram=$slug`nqueue=$($script:LOOPSTER_OWNER_QUEUE)`nrunner=$PID`n"
    Remove-Item -LiteralPath $script:UPGRADE_REQ -Force -ErrorAction SilentlyContinue
    try { Copy-Item -LiteralPath $helper -Destination $run -Force } catch {
        loop_log "upgrade: could not copy the helper to $run; not upgrading, carrying on"
        Remove-Item -LiteralPath $script:UPGRADE_PENDING -Force -ErrorAction SilentlyContinue; return
    }
    $pw = (Get-Process -Id $PID).Path
    if (-not (Start-Detached $pw @('-NoProfile', '-NonInteractive', '-File', $run, $script:REPO_ROOT, "$PID") $script:LOG_FILE)) {
        loop_log "upgrade: could not start the helper $run; not upgrading, carrying on"
        Remove-Item -LiteralPath $script:UPGRADE_PENDING -Force -ErrorAction SilentlyContinue; return
    }
    wait_state_clear
    loop_log 'upgrade: runner exits (code 9) for the upgrade; the helper restarts it'
    loop_log '=== Loopster end ==='
    $script:ALIVE_RC = 9; exit 9
}

# ---- owner holds, run windows, budget guards, machine policy and slots (kit 3.7, CONTROLS 1.5, 2.2, 5) ---
$script:HOLD_FILE = [System.IO.Path]::Combine($script:STATE_DIR, 'owner_hold')
$script:GATE_SIG = ''; $script:GATE_ERR = ''; $script:GATE_KIND = ''; $script:GATE_UNTIL = 0; $script:GATE_REASON = ''; $script:GATE_LINE = ''
function gate_err_once { param([string]$M) if ($script:GATE_ERR -cne $M) { loop_log $M }; $script:GATE_ERR = $M }
function cut_text { param([string]$S, [int]$N) $S = $S -replace "`r?`n", ' '; if ($S.Length -gt $N) { return $S.Substring(0, $N) }; return $S }
# window_start: 0 when a new attempt may start now (inside a run window, or none set), else the epoch of the
# next window start (controls.py window-next). Fails open, with one log line, when it cannot tell.
function window_start {
    if (-not $script:LOOPSTER_RUN_WINDOWS) { return 0 }
    if (-not $script:HAVE_CONTROLS) { gate_err_once 'run windows set but python3 or loopster/controls.py missing; windows ignored'; return 0 }
    $r = Invoke-Py $script:CONTROLS_PY @('--loop-dir', $script:LOOPSTER_DIR, 'window-next', '--windows', $script:LOOPSTER_RUN_WINDOWS, '--tz', $script:LOOPSTER_RUN_TZ)
    $o = "$($r.Out)".Trim()
    if ($r.Code -ne 0 -or $o -cnotmatch '^[0-9]+$') { gate_err_once "run windows ignored: $(cut_text ("$($r.Out)$($r.Err)".Trim()) 200)"; return 0 }
    return [long]$o
}
$script:GUARD_FILE = [System.IO.Path]::Combine($script:STATE_DIR, 'guard-tripped'); $script:GUARD_WARN = ''
function plan_usage_file { return (loop_config_get 'LOOPSTER_PLAN_USAGE' ([System.IO.Path]::Combine((loop_kit_home), 'plan-usage.json'))).Trim() }
function guard_clear {
    if (-not [System.IO.File]::Exists($script:GUARD_FILE)) { return }
    loop_log "guard: $(kv 'key' $script:GUARD_FILE) cleared; resuming"
    Remove-Item -LiteralPath $script:GUARD_FILE -Force -ErrorAction SilentlyContinue
}
function guard_trip {
    param([string]$Key, [string]$Reason, [long]$Until)
    if ((kv 'key' $script:GUARD_FILE) -ceq $Key) { return }
    $msg = "chore(loopster): guard $Key tripped"; $meanwhile = 'the runner holds before the next step'
    if ($Until -gt 0) { $meanwhile += " until $(utc_of "$Until")" }
    Write-LoopFile $script:GUARD_FILE "key=$Key`nt=$(now_s)`nreason=$Reason`n"
    runner_commit_begin $msg @($script:LOOPSTER_OWNER_QUEUE)
    $how = "raise or clear $Key (loopster/controls.py set|unset $Key, or the web page)"
    if ($Key.StartsWith('policy:')) { $pk = $Key.Substring(7); $how = "raise or clear the machine policy's $pk (loopster/controls.py policy set|unset $pk, or the web page)" }
    $day = [DateTime]::UtcNow.ToString('yyyy-MM-dd', [Globalization.CultureInfo]::InvariantCulture)
    if (-not (owner_queue_add "- $day $([char]0xB7) $Reason $([char]0xB7) $($script:program) $([char]0xB7) owner: $how to resume $([char]0xB7) meanwhile: $meanwhile")) { loop_log "could not write the owner queue $($script:LOOPSTER_OWNER_QUEUE)" }
    if (loop_commit $msg @($script:LOOPSTER_OWNER_QUEUE)) { runner_commit_end }
    else { loop_log 'could not commit the guard owner-queue line; it stays in the working tree (the next start commits it)' }
}
function pct_stricter {
    param([string]$A, [string]$B)
    $a = 0.0; $b = 0.0; $ic = [Globalization.CultureInfo]::InvariantCulture
    [void][double]::TryParse($A, [Globalization.NumberStyles]::Float, $ic, [ref]$a); [void][double]::TryParse($B, [Globalization.NumberStyles]::Float, $ic, [ref]$b)
    if ($b -gt 0 -and ($a -le 0 -or $b -lt $a)) { return 'b' }; return 'a'
}
function is_zero_setting { param([string]$V) return ($V -ceq '' -or $V -ceq '0' -or $V -ceq '0.0' -or $V -ceq '0.00') }
# budget_guard: $true = no guard tripped (or none set); $false = GATE_* set (kind budget or guard).
function budget_guard {
    $gw = $script:LOOPSTER_GUARD_WEEKLY; $g5 = $script:LOOPSTER_GUARD_5H; $gws = $false; $g5s = $false
    if ($script:POL_WEEKLY -ne '0' -and (pct_stricter $gw $script:POL_WEEKLY) -eq 'b') { $gw = $script:POL_WEEKLY; $gws = $true }
    if ($script:POL_5H -ne '0' -and (pct_stricter $g5 $script:POL_5H) -eq 'b') { $g5 = $script:POL_5H; $g5s = $true }
    $on = $false
    foreach ($v in $script:LOOPSTER_PROGRAM_TOKEN_BUDGET, $script:LOOPSTER_PROGRAM_COST_BUDGET, $script:LOOPSTER_DAY_TOKEN_CAP, $script:LOOPSTER_DAY_COST_CAP, $gw, $g5) { if (-not (is_zero_setting $v)) { $on = $true } }
    if (-not $on) { $script:GUARD_WARN = ''; guard_clear; return $true }
    if (-not $script:HAVE_PY) { gate_err_once 'budget guards set but python3 or loopster/metrics.py missing; guards ignored'; return $true }
    $r = Invoke-Py $script:LOOPSTER_METRICS @('guard', $script:LOOPSTER_DIR, $script:program,
        "LOOPSTER_PROGRAM_TOKEN_BUDGET=$($script:LOOPSTER_PROGRAM_TOKEN_BUDGET)", "LOOPSTER_PROGRAM_COST_BUDGET=$($script:LOOPSTER_PROGRAM_COST_BUDGET)",
        "LOOPSTER_DAY_TOKEN_CAP=$($script:LOOPSTER_DAY_TOKEN_CAP)", "LOOPSTER_DAY_COST_CAP=$($script:LOOPSTER_DAY_COST_CAP)", "LOOPSTER_GUARD_WEEKLY=$gw",
        "LOOPSTER_GUARD_5H=$g5", "LOOPSTER_GUARD_MAX_AGE=$($script:LOOPSTER_GUARD_MAX_AGE)", "usage=$(plan_usage_file)")
    $all = "$($r.Out)$($r.Err)"
    if ($r.Code -ne 0) { $ll = @(($all.TrimEnd() -split "`r?`n")); gate_err_once "budget guards ignored: $(cut_text $ll[-1] 200)"; return $true }
    $wc = ''; $wt = ''; $hit = ''
    foreach ($line in ($all -split "`r?`n")) {
        if ($line.StartsWith('warn ')) {
            $w = $line.Substring(5); $sp = $w.IndexOf(' ')
            $cls = if ($sp -ge 0) { $w.Substring(0, $sp) } else { $w }; $txt = if ($sp -ge 0) { $w.Substring($sp + 1) } else { $w }
            $wc = if ($wc) { "$wc $cls" } else { $cls }; $wt = if ($wt) { "$wt; $txt" } else { $txt }
        } elseif ($line.StartsWith('wait ')) { $hit = $line.Substring(5) }
    }
    if ($wc -and $script:GUARD_WARN -cne $wc) { loop_log $wt }
    $script:GUARD_WARN = $wc
    if (-not $hit) { guard_clear; return $true }
    $f = @($hit -split ' ', 4)
    $kind = $f[0]; $until = if ($f.Count -gt 1) { int_of $f[1] 0 } else { 0 }; $key = if ($f.Count -gt 2) { $f[2] } else { '' }; $reason = if ($f.Count -gt 3) { $f[3] } else { '' }
    if ($key -ceq 'LOOPSTER_GUARD_WEEKLY' -and $gws) { $key = 'policy:plan_guard.weekly'; $reason = $reason.Replace('(LOOPSTER_GUARD_WEEKLY)', '(machine policy plan_guard.weekly)') }
    if ($key -ceq 'LOOPSTER_GUARD_5H' -and $g5s) { $key = 'policy:plan_guard.five_hour'; $reason = $reason.Replace('(LOOPSTER_GUARD_5H)', '(machine policy plan_guard.five_hour)') }
    $script:GATE_KIND = $kind; $script:GATE_UNTIL = $until; $script:GATE_REASON = $reason
    if ($until -gt 0) { $script:GATE_LINE = "guard: $reason; waiting until $(utc_of "$until")" }
    else { $script:GATE_LINE = "guard: $reason; waiting until the owner raises or clears $key" }
    guard_trip $key $reason $until
    return $false
}
$script:POLICY_FILE = loop_config_get 'LOOPSTER_POLICY' ([System.IO.Path]::Combine((loop_kit_home), 'policy.json'))
$script:SLOTS_DIR = [System.IO.Path]::Combine([System.IO.Path]::GetDirectoryName($script:POLICY_FILE), 'slots')
$script:PLATFORM_ID = platform_id $script:REPO_ROOT
$script:POLICY_SIG = 'unread'; $script:POL_MAX = '0'; $script:POL_RANK = '0'; $script:POL_WEEKLY = '0'; $script:POL_5H = '0'
$script:SLOT_HELD = $null; $script:SLOT_INDEX = ''; $script:SLOT_SINCE = ''
# file_sig: changes on every write or replace (Windows has no inode: creation time + write time + size)
function file_sig {
    param([string]$Path)
    if (-not [System.IO.File]::Exists($Path)) { return 'none' }
    $fi = [System.IO.FileInfo]::new($Path)
    return "$($fi.CreationTimeUtc.Ticks) $($fi.LastWriteTimeUtc.Ticks) $($fi.Length)"
}
function policy_load {
    $sig = file_sig $script:POLICY_FILE
    if ($sig -ceq $script:POLICY_SIG) { return }
    $script:POLICY_SIG = $sig; $script:POL_MAX = '0'; $script:POL_RANK = '0'; $script:POL_WEEKLY = '0'; $script:POL_5H = '0'
    if (-not $script:HAVE_CONTROLS) { loop_log 'machine policy: python3 or loopster/controls.py missing; no machine limits'; return }
    $r = Invoke-Py $script:CONTROLS_PY @('--loop-dir', $script:LOOPSTER_DIR, 'policy', 'runner', '--platform', $script:PLATFORM_ID)
    if ($r.Code -ne 0) { $ll = @(("$($r.Out)$($r.Err)".TrimEnd() -split "`r?`n")); loop_log "machine policy: $($script:POLICY_FILE) unreadable ($(cut_text $ll[-1] 200)); no machine limits"; return }
    $valid = ''; $err = ''; $mx = '0'; $rk = '0'; $wk = '0'; $fh = '0'
    foreach ($line in ("$($r.Out)" -split "`r?`n")) {
        if ($line -cmatch '^(valid|error|max|rank|weekly|five_hour)=(.*)$') {
            switch -CaseSensitive ($Matches[1]) { 'valid' { $valid = $Matches[2] } 'error' { $err = $Matches[2] } 'max' { $mx = $Matches[2] } 'rank' { $rk = $Matches[2] } 'weekly' { $wk = $Matches[2] } 'five_hour' { $fh = $Matches[2] } }
        }
    }
    foreach ($v in $mx, $rk, $wk, $fh) { if ($v -cnotmatch '^[0-9]+$') { $valid = '0'; $err = 'unexpected output from controls.py policy runner' } }
    if ($valid -ceq '1') {
        $script:POL_MAX = $mx; $script:POL_RANK = $rk; $script:POL_WEEKLY = $wk; $script:POL_5H = $fh
        loop_log "machine policy: max_active_workers=$mx, rank $rk ($($script:PLATFORM_ID)), plan_guard weekly=$wk 5h=$fh ($($script:POLICY_FILE))"
    } elseif ($valid -ceq 'none') { loop_log "machine policy: none ($($script:POLICY_FILE)); no machine limits" }
    else { loop_log "machine policy: $($script:POLICY_FILE) $(if ($err) { $err } else { 'invalid' }); no machine limits" }
}
# pid_runs <pid> <pattern>: the process is alive and its command line holds the pattern
function pid_runs {
    param([string]$ProcId, [string]$Pattern)
    $n = 0; if (-not [int]::TryParse($ProcId, [ref]$n) -or $n -le 0) { return $false }
    if ($IsWindows) {
        try { $p = Get-CimInstance Win32_Process -Filter "ProcessId=$n" -ErrorAction Stop; return ($null -ne $p) -and "$($p.CommandLine)".Contains($Pattern) } catch { return $false }
    }
    $f = "/proc/$n/cmdline"
    if ([System.IO.File]::Exists($f)) { try { return ([System.IO.File]::ReadAllText($f) -replace "`0", ' ').Contains($Pattern) } catch { return $false } }
    $r = Invoke-Native 'ps' @('-o', 'args=', '-p', "$n")
    return ($r.Code -eq 0 -and "$($r.Out)".Contains($Pattern))
}
function slot_hb { return [System.IO.Path]::Combine($script:SLOTS_DIR, 'waiting', $script:PLATFORM_ID) }
function slot_unwait { if (-not $script:SLOT_SINCE) { return }; Remove-Item -LiteralPath (slot_hb) -Force -ErrorAction SilentlyContinue; $script:SLOT_SINCE = '' }
function slot_release {
    if ($null -eq $script:SLOT_HELD) { return }
    $script:SLOT_HELD.Dispose()
    loop_log "machine slot $($script:SLOT_INDEX) released"
    $script:SLOT_HELD = $null; $script:SLOT_INDEX = ''
}
# slot_better_waiter <my since>: the id of a fresh waiting heartbeat ranked better than this runner (lower
# rank; equal rank and earlier since); stale (> 2 min) or dead ones are ignored.
function slot_better_waiter {
    param([long]$Since)
    $now = [DateTime]::UtcNow
    foreach ($f in @(Get-ChildItem -LiteralPath ([System.IO.Path]::Combine($script:SLOTS_DIR, 'waiting')) -File -ErrorAction SilentlyContinue)) {
        $id = $f.Name
        if ($id -ceq $script:PLATFORM_ID -or $id.EndsWith('.tmp')) { continue }
        if (($now - $f.LastWriteTimeUtc).TotalSeconds -ge 120) { continue }
        $r = kv 'rank' $f.FullName; $s = kv 'since' $f.FullName; $p = kv 'pid' $f.FullName
        if ($r -cnotmatch '^[0-9]+$' -or $s -cnotmatch '^[0-9]+$') { continue }
        if (-not (pid_runs $p 'runner')) { continue }
        if ([long]$r -lt [long]$script:POL_RANK -or ([long]$r -eq [long]$script:POL_RANK -and [long]$s -lt $Since)) { return $id }
    }
    return ''
}
# slot_take: $true = no limit, or a slot is held now; $false = GATE_* set (kind slot).
function slot_take {
    $n = int_of $script:POL_MAX 0
    if ($n -le 0) { slot_unwait; return $true }
    if ($null -ne $script:SLOT_HELD) { return $true }
    try { [void][System.IO.Directory]::CreateDirectory([System.IO.Path]::Combine($script:SLOTS_DIR, 'waiting')) }
    catch { gate_err_once "machine policy: cannot create $($script:SLOTS_DIR); no machine slot taken"; return $true }
    if (-not $script:SLOT_SINCE) { $script:SLOT_SINCE = "$(now_s)" }
    $who = slot_better_waiter ([long]$script:SLOT_SINCE)
    if ($who) { $script:GATE_REASON = "waiting for a machine slot ($who ranks higher)" }
    else {
        for ($i = 0; $i -lt $n; $i++) {
            $h = Lock-LoopFile ([System.IO.Path]::Combine($script:SLOTS_DIR, "slot-$i.lock")) 0
            if ($null -ne $h) {
                $script:SLOT_HELD = $h; $script:SLOT_INDEX = "$i"
                $after = if ($script:GATE_KIND -ceq 'slot') { " after waiting $((now_s) - [long]$script:SLOT_SINCE)s" } else { '' }
                loop_log "machine slot $i of $n taken$after"
                slot_unwait; return $true
            }
        }
        $script:GATE_REASON = "waiting for a machine slot ($n of $n busy)"
    }
    try { Write-LoopFile (slot_hb) "pid=$PID`nrepo=$($script:REPO_ROOT)`nsince=$($script:SLOT_SINCE)`nrank=$($script:POL_RANK)`n" } catch { }
    $script:GATE_KIND = 'slot'; $script:GATE_UNTIL = 0
    $script:GATE_LINE = "$($script:GATE_REASON); rank $($script:POL_RANK) in the machine policy"
    return $false
}
# pre_attempt_gate: an owner hold, a run window, a budget guard or a machine slot keeps the next attempt from
# starting ($false, GATE_* set); the running attempt is never stopped. Same order as runner.sh.
function pre_attempt_gate {
    $now = now_s; $kind = $script:GATE_KIND; $script:GATE_KIND = ''
    if ([System.IO.File]::Exists($script:HOLD_FILE)) {
        $u = kv 'until' $script:HOLD_FILE
        if ($u -cnotmatch '^[0-9]+$') { gate_err_once "owner hold file has no valid until= ($($script:HOLD_FILE)); ignored" }
        elseif ([long]$u -eq 0 -or $now -lt [long]$u) {
            $r = cut_text ((kv 'reason' $script:HOLD_FILE) -replace "`r", '') 120
            $script:GATE_KIND = 'hold'; $script:GATE_UNTIL = [long]$u; $script:GATE_REASON = "owner hold$(if ($r) { " ($r)" })"
            $script:GATE_LINE = if ([long]$u -eq 0) { "$($script:GATE_REASON) until released" } else { "$($script:GATE_REASON) until $(utc_of $u)" }
            return $false
        } else {
            Remove-Item -LiteralPath $script:HOLD_FILE -Force -ErrorAction SilentlyContinue
            loop_log "owner hold expired ($(utc_of $u)); removed"
        }
    }
    $nx = window_start
    if ($nx -ne 0) {
        $script:GATE_KIND = 'window'; $script:GATE_UNTIL = $nx; $script:GATE_REASON = 'outside run window'
        $script:GATE_LINE = "outside run window, next start $(utc_of "$nx") (windows $($script:LOOPSTER_RUN_WINDOWS)$(if ($script:LOOPSTER_RUN_TZ) { ", zone $($script:LOOPSTER_RUN_TZ)" }))"
        return $false
    }
    policy_load
    if (-not (budget_guard)) { return $false }
    $script:GATE_KIND = $kind   # slot_take tells a wait that went on from a fresh take
    if (-not (slot_take)) { return $false }
    return $true
}
# owner_sig: changes when the owner changes the overlay, the hold, models.conf, the stop-after-program flag or
# the policy (a plan-usage guard wait also wakes on plan-usage.json), so a wait ends early.
function owner_sig {
    $fs = @([System.IO.Path]::Combine($script:STATE_DIR, 'controls.json'), $script:HOLD_FILE, $script:MODELS_CONF,
        [System.IO.Path]::Combine($script:STATE_DIR, 'owner_stop_after_program'), $script:POLICY_FILE)
    if ($script:GATE_KIND -ceq 'guard') { $pu = plan_usage_file; if ($pu) { $fs += $pu } }
    # a stage gate wait wakes when an answer is recorded (the gate's state file is replaced)
    if ($script:GATE_KIND -ceq 'gate') { $fs += [System.IO.Path]::Combine($script:STATE_DIR, 'gates', "$(if ($script:SG_WAIT) { $script:SG_WAIT } else { 'none' }).json") }
    return (($fs | ForEach-Object { "$_ $(file_sig $_)" }) -join ' ')
}
# gate_wait: one wait round of at most 15 s (a slot wait: LOOPSTER_SLOT_POLL, 5 s); ends early on the stop flag,
# the until time or an owner change. The caller then re-runs the loop top.
function gate_wait {
    $n = 15; if ($script:GATE_KIND -ceq 'slot') { $n = int_of (envv 'LOOPSTER_SLOT_POLL' '5') 5 }
    $sig0 = owner_sig
    for ($i = 0; $i -lt $n; $i++) {
        if (stop_requested) { return }
        if ($script:GATE_UNTIL -gt 0 -and (now_s) -ge $script:GATE_UNTIL) { return }
        if ((owner_sig) -cne $sig0) { return }
        Start-Sleep -Seconds 1
    }
}

# ---- attempt watchdog (kit 3.7, CONTROLS 3): checked in run_worker's poll loop ----------------------------
$script:WATCH_REL = 0; $script:WATCH_TOK = 0; $script:WATCH_REL_TXT = ''; $script:WATCH_NOEST_LOGGED = $false
function is_ratio {
    param([string]$V)
    if ($V -cnotmatch '^[0-9.]+$' -or $V -cmatch '\..*\.' -or $V -ceq '.') { return $false }
    $d = 0.0; [void][double]::TryParse($V, [Globalization.NumberStyles]::Float, [Globalization.CultureInfo]::InvariantCulture, [ref]$d)
    return $d -gt 0
}
function ratio_of { param([string]$V) $d = 0.0; [void][double]::TryParse($V, [Globalization.NumberStyles]::Float, [Globalization.CultureInfo]::InvariantCulture, [ref]$d); return $d }
# watch_caps: the caps of the attempt about to start: WATCH_REL = max(floor, k x est_secs), never above the
# safety cap; WATCH_TOK = N x est_tokens (0 = off).
function watch_caps {
    $script:WATCH_REL = 0; $script:WATCH_TOK = 0; $script:WATCH_REL_TXT = ''
    if ($script:ATTEMPT_FULL -eq 1) { return }   # kit 4.12.1: a full-test attempt with its own cap: neither cap stops it
    $st = if ($script:next_step) { $script:next_step } else { '?' }
    if (is_ratio $script:LOOPSTER_RELATIVE_CAP) {
        $e = int_of $script:est_secs 0
        if ($e -gt 0) {
            $s = (ratio_of $script:LOOPSTER_RELATIVE_CAP) * $e
            $fl = to_seconds $script:LOOPSTER_RELATIVE_CAP_FLOOR
            if ($s -lt $fl) { $s = $fl }
            if ($s -gt $script:TIMEOUT_SECS) { $s = $script:TIMEOUT_SECS }
            $script:WATCH_REL = [long][Math]::Truncate($s)
            $script:WATCH_REL_TXT = "$($script:LOOPSTER_RELATIVE_CAP) $([char]0xD7) est $($script:est_secs)s, floor $($script:LOOPSTER_RELATIVE_CAP_FLOOR)"
        } elseif (-not $script:WATCH_NOEST_LOGGED) {
            loop_log "relative cap: step $st has no time estimate; the cap is off for its attempt"; $script:WATCH_NOEST_LOGGED = $true
        }
    }
    if (is_ratio $script:LOOPSTER_STEP_TOKEN_CAP) {
        $t = int_of $script:est_tokens 0
        if ($script:HAVE_PY -and $t -gt 0) { $script:WATCH_TOK = [long][Math]::Truncate((ratio_of $script:LOOPSTER_STEP_TOKEN_CAP) * $t) }
        elseif (-not $script:WATCH_NOEST_LOGGED) {
            loop_log "token cap: step $st has no token estimate or no live token count (python3); the cap is off for its attempt"; $script:WATCH_NOEST_LOGGED = $true
        }
    }
}
# guard_watch (kit 4.7, FEATURES 18.2; runner.sh guard_watch): once per attempt, `loop guard: <id> looping (...)`
# when the guard state turns looping and `loop guard: <id> ending the attempt (...)` when the hook ends the session;
# both send the `looping` event. $script:GUARD_SEEN: '' | looping | ended.
function guard_watch {
    if ("$($script:LOOPSTER_GUARD)" -ne '1' -or -not [System.IO.File]::Exists($script:GUARD_STATE)) { return }
    try { $t = [System.IO.File]::ReadAllText($script:GUARD_STATE) } catch { return }
    $kind = ''
    if (-not $script:GUARD_SEEN -and $t.Contains('"looping":true')) { $kind = 'looping' }
    if ($t.Contains('"stop":"ended"')) { $kind = 'ended' }
    if (-not $kind) { return }
    $gp = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'guard.py')
    $st = if ($script:next_step) { $script:next_step } else { '?' }
    $kinds = if ($kind -ceq 'ended' -and -not $script:GUARD_SEEN) { @('looping', 'ended') } else { @($kind) }
    foreach ($k in $kinds) {
        $gl = "$((Invoke-Py $gp @('line', $k, '--state', $script:GUARD_STATE, '--step', $st)).Out)".Trim()
        if (-not $gl) { continue }
        loop_log "$gl$($script:WSFX)"; $script:GUARD_SEEN = $k
        if ($k -ceq $kind) { notify_event 'looping' "$($script:next_step)" '' ($gl -replace '^repeat guard: ', '') }
    }
}
# watch_check <raw output file> <worker pid>: one watchdog round; the kill line when the attempt must end
# (kill-reason written), else ''. State between rounds: $script:WATCH_NEXT_TOK, $script:WATCH_BAD.
function watch_check {
    param([string]$Out, [int]$WorkerPid)
    $now = now_s; $why = ''; $line = ''
    if ([System.IO.File]::Exists($script:KILL_FILE) -and (kv 'program' $script:KILL_FILE) -ceq $script:program -and
        (kv 'step' $script:KILL_FILE) -ceq $script:next_step -and (kv 'started' $script:KILL_FILE) -ceq "$($script:start)") {
        $mode = kv 'mode' $script:KILL_FILE
        if ($mode -cin 'retry', 'escalate', 'defer', 'stop') { $why = "owner_kill $mode"; $line = "owner kill (mode $mode, by $(kv 'by' $script:KILL_FILE))" }
        else {
            if ($script:WATCH_BAD -cne "bad mode $mode") { loop_log "attempt watchdog: owner_kill with unknown mode '$mode' ignored" }
            $script:WATCH_BAD = "bad mode $mode"
        }
    }
    if (-not $why -and $script:WATCH_REL -gt 0 -and ($now - $script:start) -ge $script:WATCH_REL) {
        $why = 'relative_cap'; $line = "relative cap $($script:WATCH_REL)s reached ($($script:WATCH_REL_TXT))"
    }
    if (-not $why -and $script:WATCH_TOK -gt 0 -and $now -ge $script:WATCH_NEXT_TOK) {
        $script:WATCH_NEXT_TOK = $now + (int_of $script:TOKEN_CAP_EVERY 30)
        $r = Invoke-Py $script:LOOPSTER_METRICS @('live', $Out)
        $tok = int_of (@("$($r.Out)".Trim() -split '\s+')[0]) 0
        if ($tok -ge $script:WATCH_TOK) { $why = 'token_cap'; $line = "token cap $($script:WATCH_TOK) reached ($tok tokens so far)" }
    }
    if (-not $why) { return '' }
    Write-LoopFile $script:KILL_REASON_FILE "$why`n"
    loop_log "attempt watchdog: $line; killing step $(if ($script:next_step) { $script:next_step } else { '?' }) (worker $WorkerPid and its processes)$($script:WSFX)"
    return $line
}
function kill_reason_text {
    param([string]$R)
    if ($R.StartsWith('owner_kill ')) { return "killed by the owner (mode $($R.Substring(11)))" }
    switch -CaseSensitive ($R) {
        'relative_cap' { return "killed at the relative cap (k $([char]0xD7) the step's expected time)" }
        'token_cap' { return "killed at the token cap (N $([char]0xD7) the step's expected tokens)" }
    }
    return "killed ($R)"
}

# ---- parallel steps (kit 4.1, FEATURES 5.3-5.7; the runner.sh par_* twins) ------------------------------
# Only when LOOPSTER_PARALLEL is auto or above 1 (and Python): at 1 the scheduler is never called and nothing below runs.
# Each running step has a worker id w<n>, a file loopster/.state/workers/w<n> (the fields of .state/current plus
# worker=, worktree=, parallel=, iteration=, before_sha=), its worktree loopster/.worktrees/<id> on branch loopster/<id> and
# a host process (this script with -ParWorker) that runs the attempt there with its own caps and writes w<n>.rc.
# The runner alone writes TASKS.md and PROGRESS.md: from each worker's handoff file, in one runner commit.
# Kit 4.13 (CAPACITY.md 4): before each dispatch engine/capacity.py is asked whether this computer has
# room for one more worker. Running workers are never stopped for lack of room. In auto a step that is ready alone also
# takes the serial path, so a program whose steps all follow each other runs as at 1.
function par_engine { param([string]$Name, [string[]]$A) return (Invoke-Py ([System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', "$Name.py")) $A) }
function par_wf { param([string]$W) return [System.IO.Path]::Combine($script:WORKERS_DIR, $W) }
function jget { param($O, [string]$K) if ($null -ne $O -and $O.PSObject.Properties.Name -contains $K) { return $O.$K }; return $null }   # a list comes unrolled: @(jget ...)
# par_list <engine JSON> <field>: the field as a list of strings (none when not JSON); par_json: joined by spaces
function par_list {
    param([AllowEmptyString()][string]$Text, [string]$Field)
    try { $o = $Text | ConvertFrom-Json -ErrorAction Stop } catch { return @() }
    $v = jget $o $Field
    return @(@($v) | Where-Object { $null -ne $_ -and "$_" -ne '' } | ForEach-Object { "$_" })
}
function par_json { param([AllowEmptyString()][string]$Text, [string]$Field) return ((par_list $Text $Field) -join ' ') }
function last_line { param([AllowEmptyString()][string]$Text) $l = @(("$Text".Trim()) -split "`r?`n"); return $l[-1] }
function par_running { # [<worker to leave out>]: the running steps, comma-separated
    param([string]$Skip = '')
    return (@(foreach ($w in $script:PAR_WIDS) { if ($w -cne $Skip) { kv 'step' (par_wf $w) } }) -join ',')
}
function par_ready { # [<at most>]: the ready steps up to the first barrier, one id per pipeline object
    param([int]$Most = [int]::MaxValue)
    $a = @('ready', '--tasks', $script:TASKS_FILE, "--running=$(par_running)", '--slots', 'auto', '--json')
    # kit 4.13: a step whose work is parked (loopster/parked/<id>) gets it back on the main tree only: never listed
    $parked = @("$((Invoke-Git @('for-each-ref', '--format=%(refname:lstrip=4)', 'refs/heads/loopster/parked')).Out)" -split "`r?`n")
    # kit 4.2 (14.5): blocked steps and the steps they hold up are never ready (no log call here: the output = ids)
    if ((block_on) -and [System.IO.File]::Exists($script:BLOCKED_FILE)) {
        $bl = "$((Invoke-Py (engine_path 'blocked.py') @('ids', '--state', $script:BLOCKED_FILE, '--program', $script:program)).Out)".Trim()
        if ($bl) { $a += "--blocked=$bl" }
    }
    # kit 4.7 (OWNER-UX 6.4): open `continue` stage gates hold their steps (--held); a gate is never dispatched
    if ($script:SG_HELD) { $a += "--held=$($script:SG_HELD)" }
    $r = par_engine 'schedule' $a
    try { $o = $r.Out | ConvertFrom-Json -ErrorAction Stop } catch { return }
    $k = 0
    foreach ($s in @(jget $o 'steps')) {
        if ($null -eq $s) { continue }
        if ((jget $s 'kind') -ceq 'barrier') { break }
        if ((jget $s 'kind') -ceq 'gate' -or $parked -ccontains [string](jget $s 'id')) { continue }
        if ($k -ge $Most) { break }
        [string](jget $s 'id'); $k++
    }
}
# par_returning: this program's ids in loopster/.state/returning (unblocked, not yet dispatched again), file order
function par_returning {
    return @(foreach ($l in (Read-LoopLines $script:RETURN_FILE)) { $f = @("$l".Trim() -split '\s+'); if ($f.Count -ge 2 -and $f[0] -ceq $script:program) { $f[1] } })
}
# par_keep: the steps whose worktree stays through recovery and is reused at dispatch (14.3, 14.5): blocked ones, the
# one whose block clock runs, the ones released from it and the returning ones. Comma-separated; no log call here.
function par_keep {
    $ids = [System.Collections.Generic.List[string]]::new()
    if ($script:HAVE_PY -and [System.IO.File]::Exists($script:BLOCKED_FILE) -and [System.IO.File]::Exists((engine_path 'blocked.py'))) {
        $bl = "$((Invoke-Py (engine_path 'blocked.py') @('ids', '--state', $script:BLOCKED_FILE, '--program', $script:program)).Out)".Trim()
        foreach ($x in ($bl -split ',')) { if ($x -and -not $ids.Contains($x)) { $ids.Add($x) } }
    }
    foreach ($x in @($script:PAR_CLK) + @($script:PAR_REUSE) + @(par_returning)) { if ($x -and -not $ids.Contains($x)) { $ids.Add($x) } }
    return ($ids -join ',')
}
# par_order: the ready steps, an unblocked (returning) one first (14.5 "Return")
function par_order {
    $ready = @(par_ready); $ret = @(par_returning)
    return @(@($ready | Where-Object { $ret -ccontains $_ }) + @($ready | Where-Object { $ret -cnotcontains $_ }))
}
# par_clock: 14.5 "Clock" at LOOPSTER_PARALLEL > 1. After a par step's step-scope fault (par_finish) its block clock runs
# while dispatch is held (one tick when its hold ends, as env_fault_wait ticks). At LOOPSTER_BLOCK_AFTER the step is
# blocked without parking (block_step <worktree>) and dispatch resumes; below it, a failing probe holds dispatch again
# (at most 1 min, never past the limit), a passing one (or none) releases the step: it is dispatched again into its
# kept worktree.
function par_clock {
    if (-not $script:PAR_CLK) { return }
    $now = now_s; if ($now -lt $script:PAR_CLK_UNTIL) { return }
    if (stop_requested) { return }
    $c = $script:PAR_CLK
    if (-not (step_line_is $c ' ')) { $script:PAR_CLK = ''; return }   # done, deferred or gone
    $sv = $script:next_step
    $script:next_step = $c; $script:BLOCK_KIND = $script:PAR_CLK_KIND; $script:BLOCK_FAULT = $script:PAR_CLK_FAULT; $script:BLOCK_REASON = $script:PAR_CLK_REASON
    $script:BLOCK_NOW = $false; block_tick ($now - $script:PAR_CLK_T0); $script:PAR_CLK_T0 = $now
    if ($script:BLOCK_NOW) {
        $script:ENV_PROBE = $script:PAR_CLK_PROBE; $script:ENV_PROBE_STEP = $c
        if (block_step "loopster/.worktrees/$c") { $script:PAR_CLK = '' }
        else { $script:PAR_CLK_UNTIL = $now + 60; if ($script:PAR_HOLD_UNTIL -lt $script:PAR_CLK_UNTIL) { $script:PAR_HOLD_UNTIL = $script:PAR_CLK_UNTIL } }
        $script:ENV_PROBE = ''; $script:ENV_PROBE_STEP = ''
    } else {
        $prc = 0; if ($script:PAR_CLK_PROBE) { $prc = Invoke-Probe $script:PAR_CLK_PROBE }
        if ($prc -ne 0) {
            $h = 60L; if ($script:BLOCK_LEFT -gt 0 -and $script:BLOCK_LEFT -lt 60) { $h = $script:BLOCK_LEFT }
            $script:PAR_CLK_UNTIL = $now + $h; if ($script:PAR_HOLD_UNTIL -lt $script:PAR_CLK_UNTIL) { $script:PAR_HOLD_UNTIL = $script:PAR_CLK_UNTIL }
            loop_log "environment fault (probe: $($script:PAR_CLK_PROBE) exited $prc); no new dispatch for $(if ($h -ge 60) { '1 min' } else { "$h s" }), then retrying step $c."
        } else {
            if ($script:PAR_CLK_PROBE) { loop_log "environment probe passed for step ${c}: $($script:PAR_CLK_PROBE)" }
            if ($script:PAR_REUSE -cnotcontains $c) { $script:PAR_REUSE = @($script:PAR_REUSE) + @($c) }
            $script:PAR_CLK = ''
        }
    }
    $script:next_step = $sv
}
function par_mode { # LOOPSTER_PARALLEL is auto or above 1, and the engine is installed
    if ($script:LOOPSTER_PARALLEL -ceq 'auto') { if (-not (cap_on) -or (int_of $script:POL_MAX 0) -eq 1) { return $false } }   # one step at a time anyway: no separate copies
    elseif ("$($script:LOOPSTER_PARALLEL)" -cnotmatch '^[0-9]+$' -or (int_of $script:LOOPSTER_PARALLEL 1) -le 1) { return $false }
    if (-not $script:HAVE_PY) { return $false }
    foreach ($n in 'schedule.py', 'worktrees.py') { if (-not [System.IO.File]::Exists((engine_path $n))) { return $false } }
    return $true
}
function par_wanted { # parallel mode applies now: par_mode and a par step is ready (auto: par_fan)
    if (-not (par_mode) -or (now_s) -lt $script:PAR_DISK_UNTIL -or (par_main_open)) { return $false }
    if ($script:LOOPSTER_PARALLEL -ceq 'auto') { return (par_fan @(par_ready 2)) }
    return (@(par_ready 1).Count -gt 0)
}
function par_fan { # <ready step ids>: auto: two steps are ready, or one with a worktree (kept, or left by a killed runner:
    # par_recover); one alone runs on the main tree
    param([AllowEmptyCollection()][string[]]$Ids)
    $n = @($Ids).Count
    return ($n -ge 2 -or ($n -eq 1 -and [System.IO.Directory]::Exists([System.IO.Path]::Combine($script:REPO_ROOT, 'loopster', '.worktrees', @($Ids)[0]))))
}
function par_main_open { # a step begun on the main tree is still open: its half-work is there, so it is finished there first
    $b = "$(@(Read-LoopLines $script:BASELINE_FILE) | Select-Object -First 1)"; $h = "# program=$($script:program) step="
    return ($b.Length -gt $h.Length -and $b.StartsWith($h, [StringComparison]::Ordinal) -and (step_line_is $b.Substring($h.Length) ' '))
}
function par_free { # how many more workers the setting and the machine policy leave; this computer is asked in par_take
    if (-not (par_mode)) { return 0 }   # the owner set 1 meanwhile: the running workers finish, then the main loop goes on
    $most = if ($script:LOOPSTER_PARALLEL -ceq 'auto') { unchecked_in $script:TASKS_FILE } else { int_of $script:LOOPSTER_PARALLEL 1 }
    $pol = int_of $script:POL_MAX 0
    if ($pol -gt 0 -and $pol -lt $most) { $most = $pol }
    return ($most - $script:PAR_WIDS.Count)
}
# par_take [<has a kept worktree>]: ask this computer for room for next_step (CAPACITY.md 4.2). $true = it may start:
# TAKE_JOB (its entry in the register), TAKE_TOTAL (how many fit at once); $false = no room now: TAKE_REASON, TAKE_TEXT.
function par_take {
    param([bool]$Kept = $false)
    $script:TAKE_JOB = ''; $script:TAKE_TOTAL = ''; $script:TAKE_MORE = 0; $script:TAKE_REASON = ''; $script:TAKE_TEXT = ''; $script:TAKE_FLOOR = 0
    if (-not (cap_on)) { return $true }   # a number without capacity.py: as in 4.12
    $n = $script:PAR_WIDS.Count
    $a = @('--step', $script:next_step, '--pid', "$PID", '--limit', "$($script:LOOPSTER_PARALLEL)", '--running', "$n", '--policy-max', "$(int_of $script:POL_MAX 0)")
    if (-not $Kept) { $a += @('--disk', "$(int_of $script:LOOPSTER_MIN_FREE_MB 0)") }
    $r = cap_py 'take' $a
    foreach ($l in ("$($r.Out)" -split "`r?`n")) {
        $i = $l.IndexOf('='); if ($i -lt 1) { continue }
        $v = $l.Substring($i + 1)
        switch -CaseSensitive ($l.Substring(0, $i)) {
            'id' { $script:TAKE_JOB = $v } 'total' { $script:TAKE_TOTAL = $v } 'more' { $script:TAKE_MORE = int_of $v 0 }
            'floor' { $script:TAKE_FLOOR = int_of $v 0 } 'reason' { $script:TAKE_REASON = $v } 'text' { $script:TAKE_TEXT = $v }
        }
    }
    if ($r.Code -gt 1 -or $r.Code -lt 0 -or -not $script:TAKE_REASON) {   # no answer: one at a time, as when the figures cannot be read
        $script:TAKE_JOB = ''; $script:TAKE_TOTAL = '1'; $script:TAKE_MORE = 0; $script:TAKE_REASON = 'unreadable'; $script:TAKE_TEXT = "this computer's figures cannot be read, so one at a time"
        return ($n -eq 0)
    }
    return ($r.Code -eq 0)
}
# par_say <started|refused>: the log line about room, only when the number or the reason is not the one last written
function par_say {
    param([string]$What)
    if (-not $script:TAKE_REASON) { return }
    $n = $script:PAR_WIDS.Count
    if ($What -ceq 'refused') {
        if ($script:PAR_SAID -cne "$n $($script:TAKE_REASON)") { loop_log "no more steps start for now: $($script:TAKE_TEXT) ($n running)" }
        $script:PAR_SAID = "$n $($script:TAKE_REASON)"; $script:PAR_FULL = $true
    } elseif ($n -eq 0) {
        $said = "$($script:TAKE_TOTAL) $($script:TAKE_REASON)"
        if ($script:PAR_SAID -cne $said) {
            $fit = if ($script:TAKE_REASON -ceq 'unreadable') { $script:TAKE_TEXT }
            elseif ($script:TAKE_FLOOR -eq 1) { "one at a time for now: $($script:TAKE_TEXT)" }
            else { "$($script:TAKE_TOTAL) $(if ($script:TAKE_TOTAL -ceq '1') { 'fits' } else { 'fit' }) now, then $($script:TAKE_TEXT)" }
            loop_log "parallel steps run; $(if ($script:LOOPSTER_PARALLEL -ceq 'auto') { 'automatic' } else { "at most $($script:LOOPSTER_PARALLEL) at once" }): $fit"
        }
        $script:PAR_SAID = $said; $script:PAR_FULL = $false
    } elseif ($script:PAR_FULL -and $script:TAKE_MORE -gt 0) {
        loop_log "room again: steps start as they become ready ($n running)"
        $script:PAR_SAID = 'room'; $script:PAR_FULL = $false
    }
}
function par_current { # loopster/.state/current names the oldest running step (3.x readers); none running: removed
    $best = ''; $bs = 0L
    foreach ($w in $script:PAR_WIDS) { $s = int_of (kv 'started' (par_wf $w)) 0; if (-not $best -or $s -lt $bs) { $best = $w; $bs = $s } }
    if ($best) { Write-LoopFile $script:CURRENT_FILE ([System.IO.File]::ReadAllText((par_wf $best), $script:Utf8NoBom)) }
    else { Remove-Item -LiteralPath $script:CURRENT_FILE -Force -ErrorAction SilentlyContinue }
}
function par_files_rm { # <worker file>: the worker's own state files
    param([string]$F)
    foreach ($x in '', '.tmp', '.rc', '.rc.tmp', '.kill', '.kill.tmp', '.turn', '.ctl', '.ctl.tmp', '.host', '.host.tmp') { Remove-Item -LiteralPath "$F$x" -Force -ErrorAction SilentlyContinue }
}
function par_dispatch { # <step id>: start the step on the lowest free worker id, in its own worktree.
    # 0 = started (or set aside); 1 = no worktree or no host process; 2 = no room on this computer now (kit 4.13)
    param([string]$Id)
    $n = 1; while ($script:PAR_WIDS -ccontains "w$n") { $n++ }
    $w = "w$n"; $script:next_step = $Id
    $reuse = @((par_keep) -split ',') -ccontains $Id   # a kept worktree (14.3): dispatched into it again
    # kit 4.13: asked before the model is chosen: a refused step is asked again every 5 s, and that choice may write to the log
    if (-not (par_take ($reuse -and [System.IO.Directory]::Exists([System.IO.Path]::Combine($script:REPO_ROOT, 'loopster', '.worktrees', $Id))))) { par_say 'refused'; return 2 }
    $job = $script:TAKE_JOB
    choose_rung
    # kit 4.8 (21.4): no candidate fits: set aside like the serial path, never dispatched on a wrong agent
    if ($script:VENDOR_DEFER) { cap_done $job; vendor_block $Id; $script:FORCE_RUNG = ''; return 0 }
    $ca = @('create', '--repo', $script:REPO_ROOT, '--step', $Id)
    if ($reuse) { $ca += '--reuse' }
    $r = par_engine 'worktrees' $ca
    $wt = last_line $r.Out
    if ($r.Code -ne 0 -or -not $wt) {
        cap_done $job
        $script:PAR_HOLD_UNTIL = (now_s) + 60
        loop_log "dispatch: $Id has no worktree ($(cut_text (last_line "$($r.Out)`n$($r.Err)") 200)); no new dispatch for 1 min"
        return 1
    }
    $script:iteration++
    $script:PAR_REUSE = @($script:PAR_REUSE | Where-Object { $_ -cne $Id })
    # a returning step (14.4) takes its entry out of loopster/.state/returning; its attempt's metrics say so
    $ret = ''; $rl = @(Read-LoopLines $script:RETURN_FILE)
    foreach ($l in $rl) { $f = @("$l".Trim() -split '\s+'); if ($f.Count -ge 3 -and $f[0] -ceq $script:program -and $f[1] -ceq $Id) { $ret = $f[2] } }
    if ($ret) {
        $keep = @($rl | Where-Object { -not $_.StartsWith("$($script:program) $Id ") })
        if ($keep.Count) { Write-LoopFile $script:RETURN_FILE (($keep -join "`n") + "`n") }
        else { Remove-Item -LiteralPath $script:RETURN_FILE -Force -ErrorAction SilentlyContinue }
    }
    $script:est_secs = ''; $script:est_tokens = ''; $script:est_src = ''
    if ($script:HAVE_PY) {
        $er = Invoke-Py $script:LOOPSTER_METRICS @('estimate', $script:LOOPSTER_DIR, $script:BASE_RUNG, $script:STEP_LINE)
        $ef = @("$($er.Out)".Trim() -split '\s+')
        if ($er.Code -eq 0 -and $ef.Count -ge 1) { $script:est_secs = $ef[0]; if ($ef.Count -ge 2) { $script:est_tokens = $ef[1] }; if ($ef.Count -ge 3) { $script:est_src = $ef[2] } }
    }
    $out = New-RawFile
    [void][System.IO.Directory]::CreateDirectory($script:WORKERS_DIR); $f = par_wf $w; par_files_rm $f
    # kit 4.2 (15.2): the brief's stale check for this step; the worktree gets the stale report
    $wsfx0 = $script:WSFX; $script:WSFX = " $([char]0xB7) worker=$w"; brief_prepare; $script:WSFX = $wsfx0
    tests_resolve   # kit 4.7 (6n): the worker process applies it from tests=/tests_from= below
    $wsfx0 = $script:WSFX; $script:WSFX = " $([char]0xB7) worker=$w"; attempt_cap; $script:WSFX = $wsfx0   # kit 4.12.1: this dispatch's safety cap
    $bstale = [System.IO.Path]::Combine($script:STATE_DIR, 'brief-stale'); $wstale = [System.IO.Path]::Combine($wt, 'loopster', '.state', 'brief-stale')
    if ([System.IO.File]::Exists($bstale)) { [void][System.IO.Directory]::CreateDirectory([System.IO.Path]::GetDirectoryName($wstale)); Copy-Item -LiteralPath $bstale -Destination $wstale -Force }
    else { Remove-Item -LiteralPath $wstale -Force -ErrorAction SilentlyContinue }
    $script:start = now_s
    $before = (Invoke-Native 'git' @('-C', $wt, 'rev-parse', 'HEAD')).Out.Trim()
    $par = "$($script:LOOPSTER_PARALLEL)"; if ($par -ceq 'auto') { $par = if ($script:TAKE_TOTAL) { $script:TAKE_TOTAL } else { "$($script:PAR_WIDS.Count + 1)" } }   # metrics.py reads a whole number
    Write-LoopFile $f ("program=$($script:program)`nstep=$Id`nrung=$($script:RUNG)`nbase_rung=$($script:BASE_RUNG)`nattempt=$($script:ATTEMPT)`nresumed=0`nstarted=$($script:start)`n" +
        "est_secs=$($script:est_secs)`nest_tokens=$($script:est_tokens)`nest_source=$($script:est_src)`nboot_id=$(boot_id)`nplanned_rung=$($script:PLANNED_RUNG)`n" +
        "trial_arm=$($script:TRIAL_ARM)`nworker=$w`nworktree=$wt`nparallel=$par`niteration=$($script:iteration)`nbefore_sha=$before`nreturned=$ret`n" +
        $(if ($script:BRIEF_REC.Count) { "$($script:BRIEF_REC[0])`n" }) + $(if ($script:BRIEF_ENV.Count) { "brief_file=$($script:BRIEF_ENV['LOOPSTER_BRIEF_FILE'])`nbrief_topic=$($script:BRIEF_ENV['LOOPSTER_BRIEF_TOPIC'])`n" }) +
        "tests=$($script:TESTS_LEVEL)`ntests_from=$($script:TESTS_FROM)`ncap=$($script:ATTEMPT_CAP)`njob=$job`n" + $(if ($script:ATTEMPT_FULL -eq 1) { "cap_full=1`n" }))
    # the host process gets the runner's settings as they are now (a bash subshell inherits them): the control keys,
    # the caps and the attempt watchdog's limits; it reads them as data
    watch_caps
    $sb = [System.Text.StringBuilder]::new()
    foreach ($k in @($script:CONTROL_KEYS) + @('TIMEOUT_SECS', 'SOFT_SECS', 'WATCH_REL', 'WATCH_TOK', 'WATCH_REL_TXT', 'ATTEMPT_CAP', 'ATTEMPT_CAP_SECS', 'ATTEMPT_FULL')) {
        [void]$sb.Append("$k=$((Get-Ctl $k) -replace "`r?`n", ' ')`n")
    }
    Write-LoopFile "$f.ctl" $sb.ToString()
    par_say 'started'
    loop_log "dispatch: $Id $([char]0x2192) $w ($($script:RUNG))"
    loop_log "--- iteration $($script:iteration) [$($script:program)]: step $Id ($(unchecked_in $script:TASKS_FILE) unchecked) on $($script:RUNG), attempt $($script:ATTEMPT) --- $([char]0xB7) worker=$w"
    $psi = [System.Diagnostics.ProcessStartInfo]::new((Get-Process -Id $PID).Path)
    foreach ($x in '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', $script:SELF, '-ParWorker', $w, '-ParOut', $out) { $psi.ArgumentList.Add($x) }
    $psi.UseShellExecute = $false; $psi.CreateNoWindow = $true; $psi.RedirectStandardInput = $true; $psi.WorkingDirectory = $script:REPO_ROOT
    try { $p = [System.Diagnostics.Process]::Start($psi); try { $p.StandardInput.Close() } catch { } }
    catch {
        loop_log "dispatch: $Id could not start its worker host ($(cut_text $_.Exception.Message 200)); no new dispatch for 1 min $([char]0xB7) worker=$w"
        cap_done $job; par_files_rm $f; drop_raw $out; $script:PAR_HOLD_UNTIL = (now_s) + 60
        [void](par_engine 'worktrees' @('remove', '--repo', $script:REPO_ROOT, '--step', $Id))
        return 1
    }
    Write-LoopFile "$f.host" "$($p.Id)`n"   # kit 4.13: a runner that takes over ends this process first (par_orphans)
    $script:PAR_PROCS[$w] = $p; $script:PAR_OUTS[$w] = $out
    $script:PAR_WIDS.Add($w)
    par_current
    return 0
}
# par_worker_host <w> <raw output file>: the body of a -ParWorker process: one attempt in the worktree, its exit
# status in w<n>.rc (runner.sh: the subshell of par_dispatch).
function par_worker_host {
    param([string]$W, [string]$Out)
    $f = par_wf $W
    foreach ($l in (Read-LoopLines "$f.ctl")) { $i = $l.IndexOf('='); if ($i -gt 0) { Set-Variable -Name $l.Substring(0, $i) -Value $l.Substring($i + 1) -Scope Script } }
    foreach ($k in 'TIMEOUT_SECS', 'SOFT_SECS', 'WATCH_REL', 'WATCH_TOK', 'ATTEMPT_CAP_SECS', 'ATTEMPT_FULL') { Set-Variable -Name $k -Value (int_of (Get-Ctl $k) 0) -Scope Script }
    $c = [string]::Join("`n", @(Read-LoopLines $f))
    $id = kv_text $c 'step'; $wt = kv_text $c 'worktree'
    if (-not $id -or -not $wt) { return }   # its runner was killed and the next one has cleared the attempt already
    $script:CAP_JOB = kv_text $c 'job'
    $script:program = kv_text $c 'program'; $script:next_step = $id; $script:RUNG = kv_text $c 'rung'
    $script:start = int_of (kv_text $c 'started') (now_s); $script:est_secs = kv_text $c 'est_secs'; $script:est_tokens = kv_text $c 'est_tokens'
    $script:CURRENT_FILE = $f; $script:TURN_STATE = "$f.turn"; $script:KILL_REASON_FILE = "$f.kill"; $script:WSFX = " $([char]0xB7) worker=$W"
    $script:GUARD_STATE = [System.IO.Path]::Combine($script:STATE_DIR, "guard-$W.json")
    $script:WORKDIR = $wt
    $script:PAR_ENV = [ordered]@{ LOOPSTER_PARALLEL_WORKER = '1'; LOOPSTER_STEP_ID = $id; LOOPSTER_WORKTREE = $wt }
    $script:PAR_PROMPT = "`n`n## Parallel mode: this session`n`nYou are parallel worker $W. Your step is step $id (not the first unchecked step). Your working directory is the git worktree $wt on branch loopster/$id. Follow the `"Parallel mode`" section above: commit your code there, never edit loopster/TASKS.md or loopster/PROGRESS.md, and finish with the handoff file loopster/.state/handoff/$id.md."
    $bf = kv_text $c 'brief_file'   # kit 4.2 (15.2): the brief paragraph and environment the dispatch prepared
    if ($bf) { $script:BRIEF_ENV = [ordered]@{ LOOPSTER_BRIEF_FILE = $bf; LOOPSTER_BRIEF_TOPIC = (kv_text $c 'brief_topic') }; $script:BRIEF_PROMPT = brief_paragraph $bf }
    $tl = kv_text $c 'tests'   # kit 4.7 (6n): the tests level the dispatch resolved
    if ($tl) { tests_apply $tl (kv_text $c 'tests_from') }
    $script:HAVE_CONTROLS = $false; $script:LEAN_LOGGED = ''; $script:LEAN_PLUGIN_FILE = ''; $script:WORKER_HOOK_MISSING_LOGGED = $false; $script:JOB_WARNED = $false
    if ($IsWindows) { [void](Initialize-WorkerJob) }
    $i = $script:RUNG.IndexOf('-')
    $model = if ($i -ge 0) { $script:RUNG.Substring(0, $i) } else { $script:RUNG }
    $effort = if ($i -ge 0) { $script:RUNG.Substring($i + 1) } else { $script:RUNG }
    $rc = 1
    try { $rc = run_worker $Out $model $effort '' }
    catch { loop_log "worker host ${W}: $(cut_text $_.Exception.Message 200)$($script:WSFX)"; $rc = 1 }
    Add-LoopText $f "account=$($script:ATTEMPT_ACCOUNT)`n"   # the runner records the attempt (FEATURES 20.3)
    Write-LoopFile "$f.rc" "$rc`n"
}
# Merge-back (FEATURES 5.5, S004). The runner holds the loop lock for its whole life and merges one DONE step at a
# time from its own loop, so nothing else writes the main tree meanwhile: workers only write their worktrees and
# branches, and controls.py applies TASKS actions only while no runner holds the lock.
# par_merge <worktree>: rebase loopster/<id> onto HEAD, verify there, fast-forward the main tree. Sets MRC: 0 = merged,
# 1 = conflict or a loop-file edit (MERGE_FILES), 2 = a verification check failed (VERIFY_REASON).
function par_merge {
    param([string]$Wt)
    $t0 = now_s; $id = $script:next_step
    $script:MERGE_FILES = ''; $script:MERGE_SECS = ''; $script:VERIFY_REC = @(); $script:VERIFY_REASON = ''; $script:MRC = 1
    $r = par_engine 'worktrees' @('rebase', '--repo', $script:REPO_ROOT, '--step', $id, '--json')
    if ($r.Code -ne 0) {
        $script:MERGE_FILES = par_json $r.Out 'files'
        if (-not $script:MERGE_FILES) { $script:MERGE_FILES = "(rebase failed: $(cut_text (last_line "$($r.Out)`n$($r.Err)") 120))" }
        return
    }
    par_verify $Wt
    if (-not $script:VERIFY_OK) { $script:MRC = 2; return }
    $r = par_engine 'worktrees' @('ff', '--repo', $script:REPO_ROOT, '--step', $id, '--json')
    if ($r.Code -ne 0) { $script:MERGE_FILES = "(fast-forward refused: $(cut_text (par_json $r.Out 'reason') 120))"; return }
    $script:MERGE_SECS = "$((now_s) - $t0)"
    loop_log "merge: $id fast-forwarded ($((Invoke-Git @('rev-parse', '--short', 'HEAD')).Out.Trim()))$($script:WSFX)"
    $script:MRC = 0
}
# par_verify <worktree>: 5.5 step 3, runner verification (2) in the rebased worktree, so it checks the code as it will
# land; the clause comes from the main HEAD (workers cannot edit TASKS.md). Sets VERIFY_OK ($false = a check failed).
function par_verify {
    param([string]$Wt)
    $script:VERIFY_OK = $true
    if ("$($script:LOOPSTER_VERIFY)" -in @('', 'off')) { return }
    $vp = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'verify.py')
    if (-not $script:HAVE_PY -or -not [System.IO.File]::Exists($vp)) {
        if (-not $script:VERIFY_PY_ERR) { loop_log 'verify: needs python3 and loopster/engine/verify.py; off' }
        $script:VERIFY_PY_ERR = $true; return
    }
    $script:VERIFY_PY_ERR = $false
    $id = $script:next_step
    $r = Invoke-Py $vp @('run', '--step', $id, '--loop-dir', $script:LOOPSTER_DIR, '--start-sha', (head_sha), '--mode', $script:LOOPSTER_VERIFY,
        '--workdir', $Wt, '--total-timeout', $script:ITERATION_TIMEOUT, '--tsv')
    [System.IO.File]::WriteAllText([System.IO.Path]::Combine($script:STATE_DIR, 'verify.err'), "$($r.Err)", $script:Utf8NoBom)
    $outLines = @(("$($r.Out)" -split "`r?`n") | Where-Object { $_ -ne '' })
    $p = $(if ($outLines.Count) { $outLines[0] } else { '' }).Split("`t")
    $g = { param($i) if ($i -lt $p.Count) { $p[$i] } else { '' } }
    $res = & $g 0; $n = & $g 1; $secs = & $g 2; $unch = & $g 3; $reason = & $g 5
    $vrung = & $g 6; $vtok = & $g 7; $vcost = & $g 8; $vsecs = & $g 9; $vres = & $g 10
    if ($r.Code -gt 1 -or -not $res) {
        $res = 'error'; $n = '0'; $secs = '0'; $vrung = ''
        $reason = "verify.py exited $($r.Code): $(cut_text "$($r.Err)" 200)"
    }
    $secs = ($secs -split '\.')[0]; if (-not $secs) { $secs = '0' }
    if (-not $n) { $n = '0' }
    if ($res -eq 'skipped') { return }
    $script:VERIFY_REC = @("verify=$res", "verify_secs=$secs", "verify_checks=$n")
    if ($vrung) {
        $mf = [ordered]@{ kind = 'verify'; program = $script:program; step = $id; rung = $vrung
            tokens_total = $(if ($vtok) { $vtok } else { '0' }); cost_usd = $vcost; secs = ($vsecs -split '\.')[0]; result = $vres
            account = $script:ATTEMPT_ACCOUNT; actor = (attempt_actor) }
        [void](metrics_record '-' $mf)
    }
    switch ($res) {
        { $_ -in 'pass', 'unchecked' } {
            loop_log "verify passed: $id $($script:EM) $n checks, ${secs}s$(if ($res -eq 'unchecked') { ", $(if ($unch) { $unch } else { '0' }) unchecked" })$($script:WSFX)"
        }
        'fail' { $script:VERIFY_REASON = if ($reason) { $reason } else { 'a check failed' }; $script:VERIFY_OK = $false }
        default {
            loop_log "verify error: $id $($script:EM) $(if ($reason) { $reason } else { 'unknown' })$($script:WSFX)"
            $script:VERIFY_REC = @('verify=error', "verify_secs=$secs", "verify_checks=$n")
        }
    }
}
function par_commit { # <msg> <paths> <what>: one runner commit of loop files
    param([string]$Msg, [string[]]$Paths, [string]$What)
    if (-not @($Paths).Count) { return }
    runner_commit_begin $Msg $Paths
    if (loop_commit $Msg $Paths) { runner_commit_end } else { loop_log "could not commit $What of $($script:next_step) ($($Paths -join ' '))$($script:WSFX)" }
}
function par_conflict { # 5.5 step 4 after an aborted merge-back: branch kept as loopster/conflict/<id>, the step marked serial
    # (a barrier from now on, it runs alone on the main tree) and `Note from runner` under it in its own runner commit
    $id = $script:next_step; $mf = if ($script:MERGE_FILES) { $script:MERGE_FILES } else { 'unknown files' }
    $r = par_engine 'worktrees' @('conflict', '--repo', $script:REPO_ROOT, '--step', $id, "--files=$mf", '--json')
    $files = par_list $r.Out 'files'
    $sf = [System.IO.Path]::Combine($script:STATE_DIR, 'serial', $id)
    if (-not [System.IO.File]::Exists($sf)) { [void][System.IO.Directory]::CreateDirectory([System.IO.Path]::GetDirectoryName($sf)); [System.IO.File]::WriteAllBytes($sf, [byte[]]@()) }
    loop_log "merge conflict: $id $($script:EM) $mf; re-queued to run alone$($script:WSFX)"
    par_commit "chore(loopster): merge conflict $id [$id]" $files 'the merge-conflict note'
}
function par_record { # <worktree> <msg>: apply the handoff to the main tree's loop files and commit them; PAR_PROBE = its probe
    param([string]$Wt, [string]$Msg)
    $r = par_engine 'worktrees' @('record', '--repo', $script:REPO_ROOT, '--worktree', $Wt, '--step', $script:next_step, '--queue', $script:LOOPSTER_OWNER_QUEUE, '--json')
    $script:PAR_PROBE = par_json $r.Out 'probe'
    par_commit $Msg (par_list $r.Out 'files') 'the handoff'
}
function par_reopen { # <worktree>: a DONE step whose verification failed is not merged: its handoff is recorded and the
    # step reopened (Note from verifier, FAILED entry) in one runner commit, as in serial mode; its branch is kept as
    # loopster/stale/<id>-<epoch> and the next attempt starts from the main HEAD
    param([string]$Wt)
    $id = $script:next_step
    $r = par_engine 'worktrees' @('record', '--repo', $script:REPO_ROOT, '--worktree', $Wt, '--step', $id, '--queue', $script:LOOPSTER_OWNER_QUEUE, '--json')
    $files = @(par_list $r.Out 'files')
    $ro = Invoke-Py ([System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'verify.py')) @('reopen', '--step', $id, '--loop-dir', $script:LOOPSTER_DIR, '--reason', $script:VERIFY_REASON)
    if ($ro.Code -eq 0) { $files = @($files + @('loopster/TASKS.md', 'loopster/PROGRESS.md') | Sort-Object -Unique -CaseSensitive) }
    elseif ($ro.Err) { Add-LoopText ([System.IO.Path]::Combine($script:STATE_DIR, 'verify.err')) "$($ro.Err)" }
    par_commit "chore(loopster): verifier reopened $id [$id]" $files 'the reopening'
    $kept = par_json (par_engine 'worktrees' @('discard', '--repo', $script:REPO_ROOT, '--step', $id, '--json')).Out 'branch'
    loop_log "verify failed: $id $($script:EM) $($script:VERIFY_REASON); reopened, not merged$(if ($kept) { " (work kept on branch $kept)" })$($script:WSFX)"
}
function par_orphans { # kit 4.13: the workers a killed runner left behind end now, before their worktrees go; their places are free
    foreach ($x in @(Get-ChildItem -LiteralPath $script:WORKERS_DIR -File -Filter 'w*' -ErrorAction SilentlyContinue)) {
        if ($x.Name.Contains('.')) { continue }
        $f = $x.FullName
        # first the worker's host process, or it reports the end (w<n>.rc) to this runner
        $hp = "$(@(Read-LoopLines "$f.host") | Select-Object -First 1)".Trim()
        if ($hp -and (kv 'boot_id' $f) -ceq (boot_id) -and (pid_runs $hp '-ParWorker')) {
            try { $q = Get-Process -Id ([int]$hp) -ErrorAction Stop; $q.Kill(); [void]$q.WaitForExit(5000) } catch { }
        }
        kill_orphan_worker (kv 'worker_pid' $f) (kv 'boot_id' $f) (kv 'step' $f)
        cap_done (kv 'job' $f); drop_raw (kv 'out' $f); par_files_rm $f
    }
}
function par_recover { # crash recovery (5.3) before dispatching: a worktree left with a DONE handoff merges back now (no
    # new attempt, nothing in metrics: the attempt's numbers died with the old runner); the others go (engine recover),
    # except the worktree of a step blocked.json lists (kit 4.2, 14.3: par_keep)
    $script:WSFX = ''
    par_orphans
    $r = par_engine 'worktrees' @('recover', '--repo', $script:REPO_ROOT, "--live=$(par_running)", "--keep=$(par_keep)", '--json')
    try { $o = $r.Out | ConvertFrom-Json -ErrorAction Stop } catch { return }
    foreach ($x in @(jget $o 'recovered')) {
        if ($null -eq $x -or (jget $x 'action') -cne 'merge') { continue }
        $id = [string](jget $x 'step'); $wt = [string](jget $x 'worktree')
        if (-not $id) { continue }
        $script:next_step = $id
        if (-not (step_line_is $id ' ')) {   # recorded before the crash, or no longer open
            [void](par_engine 'worktrees' @('discard', '--repo', $script:REPO_ROOT, '--step', $id))
            loop_log "recover: $id is not open; its worktree is removed"
            continue
        }
        par_merge $wt
        if ($script:MRC -eq 0) {
            par_record $wt "chore(loopster): record $id [$id]"
            attempt_put $script:program $id 0 '-'; interrupts_put $script:program $id 0
            loop_log "recover: $id merged after a restart; recorded"
            if ($script:LOOPSTER_WORKTREE_KEEP -ne '1') { [void](par_engine 'worktrees' @('remove', '--repo', $script:REPO_ROOT, '--step', $id)) }
        } elseif ($script:MRC -eq 1) { par_conflict }
        else { par_reopen $wt }
    }
}
function par_finish { # <worker id>: its session ended; record the attempt, merge and apply the handoff, free the worker
    param([string]$W)
    $f = par_wf $W; $md = [char]0xB7
    $c = [string]::Join("`n", @(Read-LoopLines $f))
    $id = kv_text $c 'step'
    $script:program = kv_text $c 'program'; $script:next_step = $id; $script:RUNG = kv_text $c 'rung'; $script:BASE_RUNG = kv_text $c 'base_rung'
    $script:ATTEMPT = int_of (kv_text $c 'attempt') 1; $script:start = int_of (kv_text $c 'started') (now_s); $script:PLANNED_RUNG = kv_text $c 'planned_rung'
    $script:TRIAL_ARM = kv_text $c 'trial_arm'; $script:est_secs = kv_text $c 'est_secs'; $script:est_tokens = kv_text $c 'est_tokens'; $script:est_src = kv_text $c 'est_source'
    $wt = kv_text $c 'worktree'; $it = kv_text $c 'iteration'; $par = kv_text $c 'parallel'; $before = kv_text $c 'before_sha'
    $script:ATTEMPT_ACCOUNT = kv_text $c 'account'; if (-not $script:ATTEMPT_ACCOUNT) { $script:ATTEMPT_ACCOUNT = 'default' }
    $out = kv_text $c 'out'; if (-not $out -and $script:PAR_OUTS.ContainsKey($W)) { $out = $script:PAR_OUTS[$W] }
    $rcl = @(Read-LoopLines "$f.rc"); $script:rc = [int](int_of $(if ($rcl.Count) { $rcl[0].Trim() } else { '' }) 1)
    cap_done (kv_text $c 'job') "$($script:rc)"   # kit 4.13: its place on this computer is free
    $script:resume_used = 0; $script:elapsed = (now_s) - $script:start; $script:WSFX = " $md worker=$W"; $script:MERGE_SECS = ''; $script:PAR_PROBE = ''
    $GUARD_STATE = [System.IO.Path]::Combine($script:STATE_DIR, "guard-$W.json")   # this worker's loop guard state (18.2), read by record_attempt (dynamic scope)
    $rt = kv_text $c 'returned'; $script:RET_REC = if ($rt) { @('returned=1', "blocked_secs=$rt", 'unparked=0') } else { @() }
    $bs = kv_text $c 'brief'; $script:BRIEF_REC = if ($bs) { @("brief=$bs") } else { @() }
    $script:TESTS_LEVEL = kv_text $c 'tests'; $script:TESTS_FROM = kv_text $c 'tests_from'   # kit 4.7 (6n.1): metrics
    $txt = "$out.txt"; $script:info = "$out.info"
    $kl = @(Read-LoopLines "$f.kill"); $killReason = if ($kl.Count) { $kl[0] } else { '' }
    $extracted = $false
    if ($script:HAVE_PY -and $out) { $extracted = (Invoke-Py $script:LOOPSTER_METRICS @('extract', $out, $txt, $script:info)).Code -eq 0 }
    activity_keep $out $script:program $id "$($script:ATTEMPT)" $script:RUNG
    if (-not $extracted -and $out) {
        if ([System.IO.File]::Exists($out)) { Copy-Item -LiteralPath $out -Destination $txt -Force } else { [System.IO.File]::WriteAllBytes($txt, [byte[]]@()) }
        [System.IO.File]::WriteAllBytes($script:info, [byte[]]@())
    }
    $infoText = [string]::Join("`n", @(Read-LoopLines $script:info))
    $failed = ($script:rc -ne 0) -or ((kv_text $infoText 'is_error') -eq '1')
    $txtText = if ($out -and [System.IO.File]::Exists($txt)) { [System.IO.File]::ReadAllText($txt, $script:Utf8NoBom) } else { '' }
    Add-LoopText $script:LOG_FILE ("----- worker output (iteration $it, $W, step $id, exit $($script:rc), $($script:elapsed)s) -----`n" + $txtText + "----- end worker output -----`n")
    if ($killReason) { loop_log "iteration ${it}: worker killed by the attempt watchdog ($killReason) after $($script:elapsed)s.$($script:WSFX)" }
    elseif ($script:rc -eq 124) {
        $cap = kv_text $c 'cap'; if (-not $cap) { $cap = $script:ITERATION_TIMEOUT }
        $capw = if ((kv_text $c 'cap_full') -eq '1') { ' LOOPSTER_FULL_TEST_TIMEOUT' } else { '' }
        loop_log "iteration $it hit the $cap limit (safety cap$capw; session killed) after $($script:elapsed)s.$($script:WSFX)"
    }
    elseif ($script:rc -ne 0) { loop_log "iteration ${it}: claude exited with status $($script:rc) after $($script:elapsed)s.$($script:WSFX)" }
    else { loop_log "iteration $it finished in $($script:elapsed)s.$($script:WSFX)" }
    $status = ''
    $h = par_engine 'worktrees' @('handoff', '--worktree', $wt, '--step', $id)
    if ($h.Code -eq 0) { $hs = "$($h.Out)".Trim(); $i = $hs.IndexOf(' '); $status = if ($i -ge 0) { $hs.Substring($i + 1) } else { $hs } }
    $ahead = $false
    if ($before) { $ar = Invoke-Git @('rev-list', '--count', "$before..loopster/$id"); $ahead = ($ar.Code -eq 0) -and ((int_of $ar.Out.Trim() 0) -gt 0) }
    $a = attempt_get $script:program $id
    $cnt = $a.Counted; $waits = $a.Waits
    $wx = @("worker=$W", "parallel=$par", 'worktree=1')
    $script:VERIFY_REC = @(); $outcome = ''; $why = ''
    if ($status -ceq 'DONE') {
        par_merge $wt
        if ($script:MRC -eq 0) {
            par_record $wt "chore(loopster): record $id [$id]"
            record_attempt 'done' (@($wx) + @('merge=ff', "merge_secs=$($script:MERGE_SECS)") + @($script:VERIFY_REC))
            attempt_put $script:program $id 0 '-'; interrupts_put $script:program $id 0
            loop_log "step done: $id [$($script:program)] $($script:EM) $(progress_of $script:TASKS_FILE), $($script:elapsed)s; next: $(first_unchecked_id)$($script:WSFX)"
            schedule_due
            if ($script:LOOPSTER_WORKTREE_KEEP -ne '1') { [void](par_engine 'worktrees' @('remove', '--repo', $script:REPO_ROOT, '--step', $id)) }
        } elseif ($script:MRC -eq 1) {
            # merge-back conflict: not the worker's fault, not counted; the step runs alone on the main tree next
            record_attempt 'merge_conflict' (@($wx) + @('merge=conflict'))
            par_conflict
        } else { par_reopen $wt; $outcome = 'verify_failed' }   # counted below, as a serial verify_failed attempt
    }
    if ($status -cne 'DONE' -or $outcome -ceq 'verify_failed') {
        if ($status -and $status -cne 'DONE') { par_record $wt "chore(loopster): record $id [$id]" }
        if ($outcome) { }
        elseif ($killReason) { $outcome = if ($killReason.StartsWith('owner_kill ')) { 'owner_kill' } else { $killReason } }
        elseif ($failed -and (usage_limit_hit $txt)) { $outcome = 'limit' }
        elseif ($status -ceq 'ENV_FAULT' -or (step_text_marker $txtText 'LOOP(STER)?_ENV_FAULT' <# names: old #>)) { $outcome = 'env_fault' }
        elseif ($status -ceq 'WAITING') { $outcome = 'waiting' }
        elseif ($script:rc -eq 124) { $outcome = 'killed' }
        elseif ($ahead -or $status) { $outcome = 'handoff' }
        else { $outcome = 'no_progress' }
        $mode = if ($killReason.StartsWith('owner_kill ')) { $killReason.Substring(11) } else { '' }
        if ($outcome -ceq 'limit') {
            $waitS = [long](limit_wait_seconds $txt)
            record_attempt 'limit' (@("wait_secs=$waitS") + @($wx))
            $script:PAR_HOLD_UNTIL = (now_s) + $waitS
            loop_log "account usage limit reached; waiting $([long][math]::Floor(($waitS + 59) / 60)) min (until $(utc_of $script:PAR_HOLD_UNTIL)), then retrying step $id (no new dispatch meanwhile).$($script:WSFX)"
            notify_wait 'usage_wait' $waitS $script:PAR_HOLD_UNTIL
        } elseif ($outcome -ceq 'env_fault') {
            # kit 4.2 (14.5): a step-scope fault (connectivity.py scope, the connection check first) runs the step's
            # block clock during the dispatch hold (par_clock); its worktree stays (par_keep). One clock at a time.
            $hold = 60L; $script:BLOCK_SCOPE = 'machine'
            if ((owner_fault $id) -and (owner_block "loopster/.worktrees/$id" $script:PAR_PROBE)) {
                # kit 4.7 (OWNER-UX 6d.1): an owner action sets the step aside at once, its worktree stays (par_keep),
                # dispatch goes on with the steps that do not depend on it
                if ($script:PAR_CLK -ceq $id) { $script:PAR_CLK = '' }
                record_attempt 'env_fault' (@('env_kind=owner_action') + @($wx) + @('fault_scope=step', 'block_secs=0'))
            } else {
            if (-not $script:PAR_CLK -or $script:PAR_CLK -ceq $id) {
                $script:ENV_PROBE = if ($script:PAR_PROBE) { $script:PAR_PROBE } else { env_probe_of $id }; $script:ENV_PROBE_STEP = $id
                if (block_wait_start 'worker' 'worker reported LOOPSTER_ENV_FAULT, see the handoff') {
                    block_tick 0
                    $script:PAR_CLK = $id; $script:PAR_CLK_T0 = now_s; $script:PAR_CLK_KIND = $script:BLOCK_KIND; $script:PAR_CLK_FAULT = $script:BLOCK_FAULT
                    $script:PAR_CLK_REASON = $script:BLOCK_REASON; $script:PAR_CLK_PROBE = $script:ENV_PROBE
                    if ($script:BLOCK_NOW) { $hold = 1L }
                    elseif ($script:BLOCK_LEFT -gt 0 -and $script:BLOCK_LEFT -lt 60) { $hold = [long]$script:BLOCK_LEFT }
                    $script:PAR_CLK_UNTIL = $script:PAR_CLK_T0 + $hold
                }
                $script:ENV_PROBE = ''; $script:ENV_PROBE_STEP = ''; $script:BLOCK_NOW = $false
            }
            block_env_rec
            record_attempt 'env_fault' (@('env_kind=worker') + @($wx) + @($script:ENV_REC))
            $hu = (now_s) + $hold; if ($script:PAR_HOLD_UNTIL -lt $hu) { $script:PAR_HOLD_UNTIL = $hu }
            loop_log "environment fault (worker: worker reported LOOPSTER_ENV_FAULT, see the handoff); no new dispatch for $(if ($hold -ge 60) { '1 min' } else { "$hold s" }), then retrying step $id.$($script:WSFX)"
            }
        } elseif ($outcome -ceq 'waiting') {
            record_attempt 'waiting' $wx
            $waits++; attempt_put $script:program $id $cnt $a.Last $a.NoProg $waits $a.Conts
            $why = stuck_reason 'waiting' $id $script:PLANNED_RUNG $cnt $a.NoProg $waits '0'
        } elseif ($outcome -ceq 'owner_kill' -and $mode -ceq 'retry') {
            record_attempt 'owner_kill' (@('kill_mode=retry') + @($wx))
            loop_log "owner kill (mode retry): step $id runs again on $($script:RUNG) (not counted).$($script:WSFX)"
        } elseif ($outcome -ceq 'owner_kill' -and $mode -ceq 'stop') {
            record_attempt 'owner_kill' (@('kill_mode=stop') + @($wx)); stop_flag_set
            loop_log "owner kill (mode stop): step $id not counted; stop flag set (running workers finish first).$($script:WSFX)"
        } elseif ($outcome -ceq 'owner_kill' -and $mode -ceq 'defer') {
            record_attempt 'owner_kill' (@('kill_mode=defer') + @($wx))
            $ds = if ($id.EndsWith('dx')) { $id.Substring(0, $id.Length - 2) } else { $id }
            defer_step $ds 'deferred by the owner (killed)' 'owner kill, mode defer' "its commits, if any, stay on a loopster/stale/$id-<epoch> branch"
        } else {
            $cnt++; $noprog = if ($ahead) { 0 } else { $a.NoProg + 1 }
            attempt_put $script:program $id $cnt $script:RUNG $noprog $waits $a.Conts
            $why = stuck_reason 'counted' $id $script:PLANNED_RUNG $cnt $noprog $waits '0'
            $escTo = ''   # the record's escalate_to (kit 4.5): the rung the next attempt runs on, when it escalates
            if (-not $why -and $script:LOOPSTER_ESCALATE -eq '1' -and $script:LOOPSTER_MODEL_SELECTION -eq '1' -and (rung_valid $script:RUNG)) {
                $up = policy_up $script:RUNG
                if ($up -ne $script:RUNG) { $escTo = $up }
            }
            record_attempt $outcome (@(if ($killReason) { "kill_mode=$($killReason -replace '^owner_kill ', '')" }) + @($wx) + @($script:VERIFY_REC) + @("entry_status=$status", "escalate_to=$escTo"))
            if ($escTo) { loop_log "step $id not finished on $($script:RUNG); $(esc_next $id $cnt $escTo).$($script:WSFX)" }
        }
        # the worktree goes; commits it made stay on loopster/stale/<id>-<epoch> (engine/worktrees.py recover); a blocked
        # step's, or one whose block clock runs, stays (par_keep)
        [void](par_engine 'worktrees' @('recover', '--repo', $script:REPO_ROOT, "--live=$(par_running $W)", "--keep=$(par_keep)"))
    }
    # rule 2 (14.2): an attempt that ends without an environment fault (or a usage limit) resets the step's clock
    if ($outcome -cne 'env_fault' -and $outcome -cne 'limit' -and (block_on) -and [System.IO.File]::Exists($script:BLOCKED_FILE)) { [void](blocked_py 'reset' @('--step', $id)) }
    if ($out) { Remove-Item -LiteralPath $out, $txt, $script:info -Force -ErrorAction SilentlyContinue }
    par_files_rm $f
    [void]$script:PAR_WIDS.Remove($W); $script:PAR_PROCS.Remove($W); $script:PAR_OUTS.Remove($W)
    par_current
    if ($why) { step_stuck $id $why }
    $script:WSFX = ''; $script:RET_REC = @()
}
function par_run { # dispatch ready steps while there is room; return when no worker runs and no par step is ready (auto:
    # fewer than two, par_fan). A dispatch hold, or a first worker the machine policy refuses, is waited out here.
    $look = $true; $nextLook = 0L; $sig = ''; $waited = $false
    par_recover
    $script:PAR_WAIT = $false
    while ($true) {
        $fin = $false
        foreach ($w in @($script:PAR_WIDS)) {
            $f = par_wf $w
            if (-not [System.IO.File]::Exists("$f.rc")) {
                $p = $script:PAR_PROCS[$w]
                if ($null -ne $p -and -not $p.HasExited) { continue }
                # the host process ended without a status (it died): the attempt failed
                if (-not [System.IO.File]::Exists("$f.rc")) { Write-LoopFile "$f.rc" "1`n" }
            }
            par_finish $w; $fin = $true; $look = $true
        }
        # kit 4.2 (14.5): the block clock of a faulted par step; the re-check of blocked steps after every finished worker
        par_clock
        if ($fin -and [System.IO.File]::Exists($script:BLOCKED_FILE)) { block_recheck 'all' }
        $now = now_s; $maxIt = int_of $script:MAX_ITERATIONS 0
        # graceful stop, iteration cap, usage-limit or fault hold: no new dispatch, running workers finish
        if (-not (stop_requested) -and $now -ge $script:PAR_HOLD_UNTIL -and ($maxIt -le 0 -or $script:iteration -lt $maxIt)) {
            apply_owner_requests; load_controls
            # kit 4.13: auto nearly always has a free place, so the gates, the scheduler and the computer are asked after a
            # finished worker, when the steps or the blocked ones changed, and otherwise every 5 s
            $s = (@(foreach ($x in $script:TASKS_FILE, $script:BLOCKED_FILE) { $fi = [System.IO.FileInfo]::new($x); if ($fi.Exists) { "$($fi.LastWriteTimeUtc.Ticks) $($fi.Length)" } else { '-' } }) -join '|')
            if ($s -cne $sig -or $now -ge $nextLook) { $look = $true }
            if ($look) {
                $look = $false; $sig = $s; $nextLook = $now + 5; $script:PAR_WAIT = $false; $drc = 0
                $free = par_free
                # kit 4.7 (OWNER-UX 6.4): stage gates between dispatches
                if ($free -gt 0 -and (pre_attempt_gate) -and (stage_gate_check 'parallel' (par_running))) {
                    $ready = @(par_order)
                    # auto: one ready step and nothing running: it runs on the main tree (the main loop)
                    if ($script:LOOPSTER_PARALLEL -ceq 'auto' -and $script:PAR_WIDS.Count -eq 0 -and -not (par_fan $ready)) { $ready = @() }
                    foreach ($id in $ready) {
                        # starting many takes a while: a stop and MAX_ITERATIONS count from one to the next
                        if ($free -le 0 -or (stop_requested) -or ($maxIt -gt 0 -and $script:iteration -ge $maxIt)) { break }
                        if (needs_gate $id) { continue }   # 4.7 S006: unmet needs: blocked before any session
                        $drc = @(par_dispatch $id)[-1]
                        if ($drc -ne 0) { break }
                        $free--
                    }
                    if ($drc -eq 2 -and $script:PAR_WIDS.Count -eq 0) {
                        # not even the first one: without disk space for a worktree the steps go on one by one on the main
                        # tree; the machine policy's places are taken by other projects: wait for one here
                        if ($script:TAKE_REASON -ceq 'disk') { $script:PAR_DISK_UNTIL = (now_s) + 60 }
                        else { $script:PAR_WAIT = $true; $waited = $true; wait_state_set 'slot' '0' $script:TAKE_TEXT }
                    }
                }
            }
        }
        if ($waited -and -not $script:PAR_WAIT) { $waited = $false; wait_state_clear }
        if ($script:PAR_WIDS.Count -eq 0) {
            # nothing runs and only a dispatch hold (or the machine policy) keeps the next step back: wait here in 1 s ticks (no engine calls)
            # rather than return, or the main loop re-runs recovery, controls, the gate and the scheduler every round
            # for the whole hold. Ends at once on the stop flag or MAX_ITERATIONS (ps1 has no signal trap); then dispatch.
            $maxIt = int_of $script:MAX_ITERATIONS 0
            if ((stop_requested) -or (-not $script:PAR_WAIT -and (now_s) -ge $script:PAR_HOLD_UNTIL) -or ($maxIt -gt 0 -and $script:iteration -ge $maxIt)) { break }
        }
        Start-Sleep -Seconds 1
    }
    if ($waited) { wait_state_clear }
    try { [System.IO.Directory]::Delete($script:WORKERS_DIR) } catch { }   # only when empty
}

# A parallel worker's host process (-ParWorker): one attempt, then exit (no lock, no push guard, no main loop).
if ($ParWorker) { par_worker_host $ParWorker $ParOut; exit 0 }

# ---- push guard, controls state, main loop ---------------------------------------------------------
# ---- runner marker (kit 4.11; runner.sh alive_exit) -------------------------------------------------------------
# A marker left from before (we hold the lock, so its runner is gone) means the last run stopped unexpectedly: the log
# line and the stopped_unexpectedly event come once the log and notify are ready, unless a doctor run already sent it
# (notified=). The new marker replaces it, which clears the alert.
$script:ALIVE_PREV_SEEN = ''; $script:ALIVE_PREV_CAUSE = ''; $script:ALIVE_PREV_NOTIFIED = $false
function alive_start {
    if ([System.IO.File]::Exists($script:ALIVE_FILE)) {
        $script:ALIVE_PREV_SEEN = alive_seen $script:ALIVE_FILE $script:ALIVE_LOG_MTIME
        $script:ALIVE_PREV_CAUSE = alive_cause $script:ALIVE_FILE
        $script:ALIVE_PREV_NOTIFIED = [bool](alive_value $script:ALIVE_FILE 'notified')
    }
    $kv = first_line_of ([System.IO.Path]::Combine($script:LOOPSTER_DIR, 'KIT_VERSION'))
    Write-LoopFile $script:ALIVE_FILE "pid=$PID`nboot=$(boot_id)`nstarted=$(now_s)`nkit=$("$kv".Trim())`n"
}
# alive_exit: first in the outer finally. Asked-for exits remove the marker: nothing left, MAX_ITERATIONS (3), the stop
# flag or an owner stop (7: ps1 has no signal trap, so a 7 is always asked), the upgrade hand-over (9). Any other end
# appends ended/exit/why and leaves it: 6 → limit, an end of the loop that is neither nothing-left nor the flag → error, die or an uncaught error → error, an end with no exit code and no
# error (Ctrl-C, the window closed) → signal. A hard kill runs no finally: the marker stays as written.
function alive_exit {
    if (-not [System.IO.File]::Exists($script:ALIVE_FILE) -or (alive_value $script:ALIVE_FILE 'pid') -ne "$PID") { return }
    $rc = $script:ALIVE_RC; $why = ''
    if ($null -eq $rc) {
        if ($script:ALIVE_ERR) { $why = 'error'; $rc = 1 }
        elseif (-not $script:NOTIFY_FINAL) { $why = 'signal'; $rc = 'none' }
    } elseif ($rc -eq 0) { if (-not $script:NOTIFY_FINAL -and -not (stop_requested)) { $why = 'error' } }
    elseif ($rc -eq 6) { $why = 'limit' }
    elseif ($rc -notin @(3, 7, 9)) { $why = 'error' }
    if (-not $why) { Remove-Item -LiteralPath $script:ALIVE_FILE -Force -ErrorAction SilentlyContinue }
    else { Add-LoopText $script:ALIVE_FILE "ended=$(now_s)`nexit=$rc`nwhy=$why`n" }
}

try {
    alive_start
    block_push
    Write-LoopFile ([System.IO.Path]::Combine($script:STATE_DIR, 'env-defaults')) $script:START_ENV_LINES
    $script:HAVE_CONTROLS = $false
    $script:POLICY_FAILED = $false; $script:PINNED_LOGGED = $false; $script:TIER = ''; $script:TIER_TAG = ''; $script:VENDOR_DEFER = ''; $script:TIERS_OTHER = $false; $script:CONTROLS_FAILED = $false; $script:CONTROLS_ERR = ''
    $script:LEAN_LOGGED = ''; $script:LEAN_PLUGIN_FILE = ''; $script:WORKER_HOOK_MISSING_LOGGED = $false; $script:JOB_WARNED = $false
    if (-not (Get-Python).Count) { loop_log 'controls: python3 missing; overlay ignored' }
    elseif (-not [System.IO.File]::Exists($script:CONTROLS_PY)) { loop_log 'controls: loopster/controls.py missing; overlay ignored' }
    else { $script:HAVE_CONTROLS = $true }
    load_controls

    $timeoutImpl = if ($IsWindows) { if (Initialize-WorkerJob) { 'job object' } else { 'taskkill' } } else { 'process tree kill' }
    $ladderTxt = 'off'; if ($script:LOOPSTER_MODEL_SELECTION -eq '1') { $ladderTxt = "on, default $($script:LOOPSTER_DEFAULT_RUNG)" }
    $metricsTxt = if ($script:HAVE_PY) { 'on' } else { 'off (no python3)' }
    loop_log "=== Loopster start: repo=$($script:REPO_ROOT) soft limit=$($script:SOFT_LIMIT), safety cap=$($script:ITERATION_TIMEOUT)$(if ($script:LOOPSTER_FULL_TEST_TIMEOUT) { ", full-test cap=$($script:LOOPSTER_FULL_TEST_TIMEOUT)" }) ($timeoutImpl) push disabled while running; model ladder $ladderTxt; metrics $metricsTxt ==="
    if ((Invoke-Git @('status', '--short')).Out.Trim()) { loop_log 'note: working tree is not clean at start; the first worker will inspect it' }
    $script:RESUME_STEP = ''; $script:RESUME_RUNG = ''; $script:RESUME_STARTED = ''; $script:RESUME_DETECTED = ''; $script:RESUME_OF_RUNG = ''
    $script:KILL_NOTE_STEP = ''; $script:KILL_NOTE_REASON = ''
    $script:next_step = ''; $script:RUNG = ''; $script:BASE_RUNG = ''; $script:TRIAL_ARM = 'off'; $script:ATTEMPT = 1
    $script:rc = 0; $script:start = 0; $script:elapsed = 0; $script:resume_used = 0; $script:info = ''
    $script:est_secs = ''; $script:est_tokens = ''; $script:est_src = ''
    complete_runner_commit
    recover_interrupted

    $stalls = 0
    $iteration = 0
    $script:program = ''
    $script:FORCE_RUNG = ''; $script:RESUME_SID = ''
    $script:next_step = ''; $script:RUNG = ''; $script:BASE_RUNG = ''; $script:PLANNED_RUNG = ''; $script:ATTEMPT = 1; $script:TRIAL_ARM = 'off'
    $script:rc = 0; $script:start = 0; $script:elapsed = 0; $script:resume_used = 0; $script:info = ''
    $script:est_secs = ''; $script:est_tokens = ''; $script:est_src = ''
    $script:limit_waits = 0; $script:env_waits = 0
    $script:ENV_PROBE = ''; $script:ENV_PROBE_STEP = ''; $script:ENV_KIND = ''; $script:ENV_DETAIL = ''
    wait_state_clear
    $script:NOTIFY_OQ_LINES = owner_queue_lines; $script:NOTIFY_ARMED = $true
    if ($script:ALIVE_PREV_CAUSE) {   # HEALTH.md § 1/§ 6: the earlier run stopped unexpectedly
        loop_log "health: the runner stopped unexpectedly (last seen $($script:ALIVE_PREV_SEEN); $($script:ALIVE_PREV_CAUSE)); started again"
        if (-not $script:ALIVE_PREV_NOTIFIED) { notify_event 'stopped_unexpectedly' '' '' "runner stopped at $($script:ALIVE_PREV_SEEN): $($script:ALIVE_PREV_CAUSE); started again" }
    }
    while ($true) {
        apply_owner_requests
        schedule_due
        if (stop_check) { $script:ALIVE_RC = 7; exit 7 }
        upgrade_check
        # program_done: the active program has no unchecked step left, so advance_program archives it now.
        $doneProg = ''
        if ([System.IO.File]::Exists($script:TASKS_FILE) -and (unchecked_in $script:TASKS_FILE) -eq 0) { $doneProg = program_slug $script:TASKS_FILE }
        $arc = advance_program
        if ($doneProg) { $p0 = $script:program; $script:program = $doneProg; notify_event 'program_done'; $script:program = $p0 }
        if ($arc -eq 2) {
            if ($script:STOPPED_STAY) {
                loop_log "stop after program $($script:STOPPED_AFTER): archived; owner asked to stop after it; the stop flag is set, so the runner stays stopped (the next queued program starts on the next loopster/start.sh)."
            } else {
                loop_log "stop after program $($script:STOPPED_AFTER): archived; owner asked to stop after it (the next queued program starts on the next loopster/start.sh)."
            }
            loop_log '=== Loopster end ==='
            $script:ALIVE_RC = 7; exit 7
        }
        if ($arc -ne 0) { loop_log 'No unchecked steps and no queued program. Stopping.'; $script:NOTIFY_FINAL = $true; notify_event 'all_done'; break }
        $current = program_slug $script:TASKS_FILE
        if ($current -cne $script:program) {
            $script:program = $current; $stalls = 0; $script:FORCE_RUNG = ''; $script:RESUME_SID = ''
            Remove-Item -LiteralPath ([System.IO.Path]::Combine($script:STATE_DIR, 'fallback-skip')) -Recurse -Force -ErrorAction SilentlyContinue
            loop_log "active program: $($script:program)"
        }
        load_controls

        $maxIt = int_of $script:MAX_ITERATIONS 0
        if ($maxIt -gt 0 -and $iteration -ge $maxIt) { loop_log "MAX_ITERATIONS=$maxIt reached; stopping."; $script:ALIVE_RC = 3; exit 3 }
        # Owner hold, outside the run windows, a budget guard or no machine slot: wait without starting an
        # attempt (not an iteration).
        if (-not (pre_attempt_gate)) {
            if ($script:GATE_KIND -cne 'slot') { slot_unwait }
            $gs = "$($script:GATE_KIND):$($script:GATE_UNTIL):$($script:GATE_REASON)"
            if ($gs -cne $script:GATE_SIG) { loop_log $script:GATE_LINE; $script:GATE_SIG = $gs }
            wait_state_set $script:GATE_KIND "$($script:GATE_UNTIL)" $script:GATE_REASON
            gate_wait
            continue
        }
        if ($script:GATE_SIG) { $script:GATE_SIG = ''; wait_state_clear }
        # Parallel steps (kit 4.1): not at LOOPSTER_PARALLEL=1, only while a `par`/`after:` step is ready (auto: two)
        $script:SKIP_PROMPT = ''; $script:SKIP_REC = @(); $script:RET_REC = @(); $script:BRIEF_PROMPT = ''; $script:BRIEF_ENV = [ordered]@{}; $script:BRIEF_REC = @(); $script:TESTS_LEVEL = ''; $script:TESTS_FROM = '' 
        # kit 4.2 (14.4): re-check blocked steps - all at runner start and after a finished step, else the due ones
        problem_actions   # kit 4.2 (14.7): the owner's retry-now, resolve and skip, handed over by apply_owner_requests
        block_recheck $script:BLOCK_RECHECK; $script:BLOCK_RECHECK = 'due'
        signin_daily      # kit 4.7 (OWNER-UX 6d.3): at most once a day
        # kit 4.7 (OWNER-UX 6.4): stage gates - apply answers and defaults, open a gate the loop reached, wait at one
        $sgMode = if (par_mode) { 'parallel' } else { 'serial' }
        if (-not (stage_gate_check $sgMode)) { slot_release; stage_gate_wait; continue }
        if ($script:SG_SIG) { $script:SG_SIG = ''; wait_state_clear }
        if (par_wanted) { par_run; slot_release; $script:BLOCK_RECHECK = 'all'; if (stop_check) { $script:ALIVE_RC = 7; exit 7 }; continue }
        $iteration++

        $remaining = unchecked_in $script:TASKS_FILE
        $script:next_step = first_unchecked_id
        block_pick   # kit 4.2: steps are blocked -> the first step ready without them (skip ahead, 14.3)
        if ($script:BLOCK_WAIT_IDS) {   # nothing is ready without the blocked steps: wait on them, then re-check
            slot_release; $iteration--
            block_wait $script:BLOCK_WAIT_IDS
            continue
        }
        if (sg_is_gate $script:next_step) {   # kit 4.7: a stage gate never gets a worker session
            slot_release; $iteration--
            if ($script:SG_SIG -cne "stuck:$($script:next_step)") {
                loop_log "stage gate $($script:next_step) is next but cannot be opened (needs Python and loopster/engine/gates.py; see the lines above); waiting"
                $script:SG_SIG = "stuck:$($script:next_step)"
            }
            wait_state_set 'gate' '0' "stage gate $($script:next_step) cannot be opened"
            $script:GATE_KIND = 'gate'; $script:GATE_UNTIL = 0L; gate_wait; $script:GATE_KIND = ''
            continue
        }
        # kit 4.7 (OWNER-UX 6d.2): unmet `needs:` prerequisites block the step before any session (skip ahead)
        if (needs_gate $script:next_step) { slot_release; $iteration--; $script:BLOCK_RECHECK = 'due'; continue }
        $script:BLOCK_WAITING = $false
        choose_rung
        if ($script:VENDOR_DEFER) {   # kit 4.8 (21.4): no candidate fits: set aside, never run on a wrong agent
            vendor_block $script:next_step; slot_release; $iteration--; $script:BLOCK_RECHECK = 'due'; $script:FORCE_RUNG = ''; continue
        }
        $script:resume_used = 0
        # the first interruption is not counted: the resumed attempt keeps the interrupted attempt's rung
        if ($script:next_step -ceq $script:RESUME_STEP -and $script:RESUME_RUNG -and (rung_valid $script:RESUME_RUNG)) { $script:RUNG = $script:RESUME_RUNG }
        if ($script:FORCE_RUNG) { $script:RUNG = $script:FORCE_RUNG }
        # Limit fallback (kit 4.1, FEATURES § 6.5): while Claude waits, an eligible step runs on LOOPSTER_LIMIT_FALLBACK;
        # an ineligible one waits for Claude (never skipping ahead). Not reached with LOOPSTER_LIMIT_FALLBACK empty.
        $script:FALLBACK_ATTEMPT = $false
        if ($script:CLAUDE_WAIT_END -gt 0) {
            $vq = $null
            if ((now_s) -lt $script:CLAUDE_WAIT_END -and -not $script:RUNG.Contains(':') -and -not $script:FORCE_RUNG -and $script:LOOPSTER_VENDOR_POLICY -cne 'pinned' -and (vendor_on) `
                -and -not [System.IO.File]::Exists([System.IO.Path]::Combine($script:STATE_DIR, 'fallback-skip', $script:next_step)) -and (vendor_checkable)) {
                $vq = vendor_query 'limit' @('--planned', $script:RUNG, '--limited', 'claude')
                if (-not $vq.Rung) { $vq = $null }
            }
            if ((now_s) -ge $script:CLAUDE_WAIT_END) { $script:CLAUDE_WAIT_END = 0 }
            elseif ($script:RUNG.Contains(':') -and $script:RUNG.Split(':')[0] -cne 'claude') { }   # another agent's rung: Claude's limit does not hold it (S025)
            elseif ($vq) {
                # kit 4.8 (21.4): the usage-limit chain, first the tier's later candidates of other vendors
                loop_log "vendor switch: $($script:next_step) $($script:RUNG) $([char]0x2192) $($vq.Rung) (usage limit)"
                $script:RUNG = $vq.Rung; $script:FALLBACK_ATTEMPT = $true; $script:RESUME_SID = ''
                notify_event 'limit_fallback' "$($script:next_step)" "$($script:CLAUDE_WAIT_END)"
            } elseif ($script:LOOPSTER_VENDOR_POLICY -ceq 'pinned' -and $script:LOOPSTER_LIMIT_FALLBACK) {
                if (-not $script:PINNED_LOGGED) { loop_log 'vendor: LOOPSTER_VENDOR_POLICY=pinned ignores LOOPSTER_LIMIT_FALLBACK; the usage limit is waited out' }
                $script:PINNED_LOGGED = $true
                slot_release; $iteration--; $script:FORCE_RUNG = ''
                claude_wait
                continue
            } elseif (fallback_ok) {
                $script:RUNG = $script:LOOPSTER_LIMIT_FALLBACK; $script:FALLBACK_ATTEMPT = $true; $script:RESUME_SID = ''
                loop_log "limit fallback: $(if ($script:next_step) { $script:next_step } else { '?' }) on $($script:RUNG) while Claude waits (until $(hhmm_utc $script:CLAUDE_WAIT_END))"
                notify_event 'limit_fallback' "$($script:next_step)" "$($script:CLAUDE_WAIT_END)"
            } else {
                slot_release; $iteration--; $script:FORCE_RUNG = ''
                claude_wait
                continue
            }
        }
        # Environment fault before a worker starts (low disk, failing probe): wait, then check again.
        if (-not (env_precheck)) {
            slot_release
            $iteration--
            env_fault_wait_block $script:ENV_KIND $script:ENV_DETAIL
            continue
        }
        $resume = $script:RESUME_SID; if ($resume) { $script:resume_used = 1 }
        $script:FORCE_RUNG = ''; $script:RESUME_SID = ''
        $script:est_secs = ''; $script:est_tokens = ''; $script:est_src = ''
        if ($script:HAVE_PY) {
            $er = Invoke-Py $script:LOOPSTER_METRICS @('estimate', $script:LOOPSTER_DIR, $script:BASE_RUNG, $script:STEP_LINE)
            $ef = @("$($er.Out)".Trim() -split '\s+')
            if ($er.Code -eq 0 -and $ef.Count -ge 1) { $script:est_secs = $ef[0]; if ($ef.Count -ge 2) { $script:est_tokens = $ef[1] }; if ($ef.Count -ge 3) { $script:est_src = $ef[2] } }
        }
        $beforeSha = head_sha
        $out = New-RawFile; $txt = "$out.txt"; $script:info = "$out.info"

        block_switch   # kit 4.2: another open step's half-work is set aside first (14.3-14.4)
        Write-LoopFile ([System.IO.Path]::Combine($script:STATE_DIR, 'current.dirty')) (dirty_list_text)
        # a diagnose step <id>dx works on <id>'s baseline
        baseline_ensure $script:program $(if ($script:next_step.EndsWith('dx')) { $script:next_step.Substring(0, $script:next_step.Length - 2) } else { $script:next_step })
        block_unpark   # kit 4.2: a step set aside earlier gets its parked work back (14.3)
        write_resume_note; $script:KILL_NOTE_STEP = ''
        Remove-Item -LiteralPath $script:KILL_FILE, $script:KILL_REASON_FILE -Force -ErrorAction SilentlyContinue
        brief_prepare   # kit 4.2 (15.3): the stale check, prompt paragraph and environment of a program with a brief
        tests_resolve; tests_apply $script:TESTS_LEVEL $script:TESTS_FROM   # kit 4.7 (6n): the step's tests level
        attempt_cap   # kit 4.12.1: the attempt's safety cap (LOOPSTER_FULL_TEST_TIMEOUT for a full-test step)
        $script:start = now_s
        $cur = "program=$($script:program)`nstep=$($script:next_step)`nrung=$($script:RUNG)`nbase_rung=$($script:BASE_RUNG)`nattempt=$($script:ATTEMPT)`nresumed=$($script:resume_used)`nstarted=$($script:start)`nest_secs=$($script:est_secs)`nest_tokens=$($script:est_tokens)`nest_source=$($script:est_src)`nboot_id=$(boot_id)`nplanned_rung=$($script:PLANNED_RUNG)`ntrial_arm=$($script:TRIAL_ARM)`n"
        if ($script:RUNG.Contains(':')) { $cur += "agent=$($script:RUNG.Split(':')[0])`n" }
        if ($script:TIER) { $cur += "tier=$($script:TIER)`n" }   # kit 4.8 (21.1)
        if ($script:SKIP_PROMPT) { $cur += "skip_ahead=1`nblocked=$($script:SKIP_REC[1].Substring(11))`n" }
        $cur += "tests=$($script:TESTS_LEVEL)`ntests_from=$($script:TESTS_FROM)`ncap=$($script:ATTEMPT_CAP)`n"   # kit 4.7 (6n, 6n.1); cap: 4.12.1
        Write-LoopFile $script:CURRENT_FILE $cur
        $ladderNote = ''
        if ($script:LOOPSTER_MODEL_SELECTION -eq '1') { $ladderNote = " on $($script:RUNG), attempt $($script:ATTEMPT)$(if ($resume) { ', resumed' })" }
        $stepTxt = if ($script:next_step) { $script:next_step } else { '?' }
        loop_log "--- iteration $iteration [$($script:program)]: step $stepTxt ($remaining unchecked)$ladderNote ---"
        $i = $script:RUNG.IndexOf('-')
        $model = if ($i -ge 0) { $script:RUNG.Substring(0, $i) } else { $script:RUNG }
        $effort = if ($i -ge 0) { $script:RUNG.Substring($i + 1) } else { $script:RUNG }
        watch_caps
        cap_main_tree
        $script:rc = run_worker $out $model $effort $resume
        cap_done $script:CAP_JOB "$($script:rc)"; $script:CAP_JOB = ''
        slot_release   # before the post-attempt work: a long apply or commit never holds a machine slot
        $script:elapsed = (now_s) - $script:start
        $killReason = ''; $l = @(Read-LoopLines $script:KILL_REASON_FILE); if ($l.Count) { $killReason = $l[0] }
        $killOutcome = ''; $killMode = ''

        $extracted = $false; $asfx = ''
        if ($script:RUNG.Contains(':')) {
            # another agent (FEATURES § 6.2): its adapter writes the same txt and info files; engine/prices.py prices it (§ 20.2)
            $sp = rung_split $script:RUNG; $script:R_AGENT = if ($sp) { $sp.agent } else { $script:RUNG.Split(':')[0] }; $asfx = " · agent=$($script:R_AGENT)"
            if ($sp) { $extracted = (agents_cli @('parse', '--agent', $sp.agent, '--raw', $out, '--txt', $txt, '--info', $script:info, '--rc', "$($script:rc)")).Code -eq 0 }
            if ($extracted) {
                $pargs = @('price', '--info', $script:info, '--rung', $script:RUNG)
                if ($script:LOOPSTER_AGENT_PRICES) { $pargs += @('--prices', $script:LOOPSTER_AGENT_PRICES) }
                [void](Invoke-Py ([System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'fallback.py')) $pargs)
            }
        } else {
            $script:R_AGENT = 'claude'
            if ($script:HAVE_PY) { $extracted = (Invoke-Py $script:LOOPSTER_METRICS @('extract', $out, $txt, $script:info)).Code -eq 0 }
        }
        if (-not $extracted) { Copy-Item -LiteralPath $out -Destination $txt -Force; [System.IO.File]::WriteAllBytes($script:info, [byte[]]@()) }
        activity_keep $out $script:program $script:next_step "$($script:ATTEMPT)" $script:RUNG
        $sessionId = kv_text ([string]::Join("`n", @(Read-LoopLines $script:info))) 'session_id'
        $failed = ($script:rc -ne 0) -or ((kv_text ([string]::Join("`n", @(Read-LoopLines $script:info))) 'is_error') -eq '1')
        $txtText = [System.IO.File]::ReadAllText($txt, $script:Utf8NoBom)
        Add-LoopText $script:LOG_FILE ("----- worker output (iteration $iteration, exit $($script:rc), $($script:elapsed)s) -----`n" + $txtText + "----- end worker output -----`n")
        if (-not $script:LOOPSTER_LOG_QUIET) { @(Read-LoopLines $txt) | Select-Object -Last 3 | ForEach-Object { Write-Host $_ } }

        if ($killReason) { loop_log "iteration ${iteration}: worker killed by the attempt watchdog ($killReason) after $($script:elapsed)s." }
        elseif ($script:rc -eq 124) {
            $capw = if ($script:ATTEMPT_FULL -eq 1) { ' LOOPSTER_FULL_TEST_TIMEOUT' } else { '' }
            loop_log "iteration $iteration hit the $($script:ATTEMPT_CAP) limit (safety cap$capw; session killed) after $($script:elapsed)s."
        }
        elseif ($script:rc -ne 0) { loop_log "iteration ${iteration}: claude exited with status $($script:rc) after $($script:elapsed)s." }
        else { loop_log "iteration $iteration finished in $($script:elapsed)s." }
        if ($script:next_step) { untick_uncommitted $script:next_step }

        # Attempt watchdog kill (kit 3.7, CONTROLS 3). The runner reads .state/kill-reason, never the rc. A step
        # committed as finished before the kill took effect is simply done. Retry: same step, same rung, not
        # counted. Stop: not counted, stop flag set. Defer: the step is deferred, the runner moves on. Escalate
        # and the caps are counted below like a safety-cap kill (the next attempt escalates).
        if ($killReason) {
            Remove-Item -LiteralPath $script:KILL_REASON_FILE, $script:KILL_FILE -Force -ErrorAction SilentlyContinue
            if ($script:next_step -and (step_line_is $script:next_step '[x~]')) {
                loop_log "step $($script:next_step) was finished before the kill took effect ($killReason); counted as done."
            } else {
                remove_stale_git_locks $script:start (now_s)
                if ($killReason.StartsWith('owner_kill ')) { $killOutcome = 'owner_kill'; $killMode = $killReason.Substring(11) } else { $killOutcome = $killReason }
                $script:KILL_NOTE_STEP = $script:next_step; $script:KILL_NOTE_REASON = kill_reason_text $killReason
            }
        }
        if ($killMode -cin 'retry', 'stop', 'defer') {
            record_attempt 'owner_kill' @("kill_mode=$killMode")
            drop_raw $out
            Remove-Item -LiteralPath $script:CURRENT_FILE, $script:RESUME_NOTE -Force -ErrorAction SilentlyContinue
            $script:RESUME_STEP = ''; $script:RESUME_RUNG = ''
            if ($killMode -ceq 'retry') {
                $script:FORCE_RUNG = $script:RUNG; $iteration--
                loop_log "owner kill (mode retry): step $($script:next_step) runs again on $($script:RUNG) (not counted)."
                continue
            }
            if ($killMode -ceq 'stop') {
                stop_flag_set
                loop_log "owner kill (mode stop): step $($script:next_step) not counted; stop flag set (loopster/start.sh runs it again on $($script:RUNG))."
                loop_log '=== Loopster end ==='
                $script:ALIVE_RC = 7; exit 7
            }
            $kf = (@(attempt_files) | ForEach-Object { $_.Substring(3) }) -join ' '   # before defer_step drops the baseline
            $ds = $script:next_step; if ($ds.EndsWith('dx')) { $ds = $ds.Substring(0, $ds.Length - 2) }
            defer_step $ds 'deferred by the owner (killed)' 'owner kill, mode defer' "attempt files left in the tree: $(if ($kf) { $kf } else { 'none' })"
            continue
        }
        # (A runner stopped by a signal leaves .state/current behind; recover_interrupted resumes the step on
        # the next start: ps1 has no signal trap.)
        Remove-Item -LiteralPath $script:CURRENT_FILE, $script:RESUME_NOTE -Force -ErrorAction SilentlyContinue
        $script:RESUME_STEP = ''; $script:RESUME_RUNG = ''

        # Fable hit its usage limit: resume the same session on the fallback rung at once (no wait); Fable is
        # skipped until its reset. If the fallback also hits a limit, the plain wait below applies.
        if (-not $killOutcome -and $failed -and $script:RUNG.Split('-')[0] -ceq 'fable' -and (usage_limit_hit $txt)) {
            $fs = limit_reset_seconds $txt
            $fsN = if ($fs) { [long]$fs } else { to_seconds $script:FABLE_FALLBACK_WAIT }
            Write-LoopFile ([System.IO.Path]::Combine($script:STATE_DIR, 'fable-blocked-until')) "$((now_s) + $fsN)`n"
            record_attempt 'limit_fable'
            drop_raw $out
            $script:FORCE_RUNG = if ($script:FABLE_FALLBACK_RUNG) { $script:FABLE_FALLBACK_RUNG } else { $script:LOOPSTER_FABLE_FALLBACK }
            $script:RESUME_SID = $sessionId
            $iteration--
            loop_log "Fable usage limit reached at step $stepTxt; continuing $(if ($sessionId) { 'the same session ' })on $($script:FORCE_RUNG) now (Fable skipped for $([long][math]::Floor(($fsN + 59) / 60)) min)."
            continue
        }

        # Another agent's usage limit (FEATURES § 6.5): a fallback attempt marks the agent waiting and the step waits
        # for Claude (no fallback-skip: not the step's fault); a ladder rung of that agent waits as in 3.x below.
        $limitNow = $false; $alSecs = $null; $alBilling = ''
        if (-not $killOutcome -and $failed) {
            if ($asfx) { $al = agent_limit $txt $script:rc; $limitNow = $al.Hit; $alSecs = $al.Secs; $alBilling = $al.Billing } else { $limitNow = usage_limit_hit $txt }
        }
        if ($limitNow -and $script:FALLBACK_ATTEMPT) {
            $fbUntil = (now_s) + $(if ($null -ne $alSecs) { [long]$alSecs } else { to_seconds $script:LIMIT_FALLBACK_WAIT })
            $ad = [System.IO.Path]::Combine($script:STATE_DIR, 'agents'); [void][System.IO.Directory]::CreateDirectory($ad)
            Write-LoopFile ([System.IO.Path]::Combine($ad, "$($script:R_AGENT).limit")) "$fbUntil`n"
            record_attempt 'limit' @("wait_secs=$($fbUntil - (now_s))")
            drop_raw $out
            $iteration--
            loop_log "limit fallback: $($script:R_AGENT) limit until $(hhmm_utc $fbUntil); waiting for Claude"
            continue
        }
        # Account usage limit: not the step's fault and not a stall. Wait for the reset, retry the same step.
        if ($limitNow) {
            $script:limit_waits++
            $lmw = int_of $script:LIMIT_MAX_WAITS 0
            if ($lmw -gt 0 -and $script:limit_waits -gt $lmw) {
                record_attempt 'limit'
                drop_raw $out
                loop_log "usage limit still in force after $($script:LIMIT_MAX_WAITS) waits; stopping."
                $script:ALIVE_RC = 6; exit 6
            }
            $waitS = if ($asfx) { $(if ($null -ne $alSecs) { [long]$alSecs } else { [long](to_seconds $script:LIMIT_FALLBACK_WAIT) }) } else { [long](limit_wait_seconds $txt) }
            record_attempt 'limit' @("wait_secs=$waitS")
            drop_raw $out
            $iteration--
            $waitOf = if ($lmw -gt 0) { "$($script:limit_waits)/$lmw" } else { "$($script:limit_waits)" }
            # a Claude limit with LOOPSTER_LIMIT_FALLBACK set: the next attempts decide between the fallback and the wait
            # kit 4.8 (21.4): also when tiers.conf names another vendor (the usage-limit chain), never under pinned
            if (($script:LOOPSTER_LIMIT_FALLBACK -or ($script:TIERS_OTHER -and $script:LOOPSTER_VENDOR_POLICY -cne 'pinned')) -and -not $asfx) { $script:CLAUDE_WAIT_END = (now_s) + $waitS; $script:CLAUDE_WAIT_OF = $waitOf; continue }
            loop_log "account usage limit reached; waiting $([long][math]::Floor(($waitS + 59) / 60)) min (until $(hhmm_utc ((now_s) + $waitS))), then retrying step $stepTxt (wait $waitOf)."
            $waitEnd = (now_s) + $waitS
            wait_state_set 'usage' "$waitEnd" 'usage limit'
            notify_wait 'usage_wait' $waitS $waitEnd
            while ((now_s) -lt $waitEnd) {
                schedule_due
                if (stop_requested) { break }
                Start-Sleep -Seconds ([math]::Max(1, [math]::Min($waitEnd - (now_s), 15)))
            }
            wait_state_clear
            continue
        }
        $script:limit_waits = 0

        # Environment fault (database down, network, API overloaded, claude missing): not the step's fault.
        # Wait with back-off and retry the same step on the same rung; never escalate, count or stall.
        $script:ENV_KIND = ''
        if (-not $killOutcome -and -not (step_line_is $script:next_step 'x')) {
            if (step_text_marker $txtText 'LOOP(STER)?_ENV_FAULT') {  # names: old (marker alias until 5.0)
                $script:ENV_KIND = 'worker'; $script:ENV_DETAIL = 'worker reported LOOPSTER_ENV_FAULT, see loopster/PROGRESS.md'
                $script:ENV_PROBE = env_probe_of $script:next_step; $script:ENV_PROBE_STEP = $script:next_step
            } elseif ($alBilling) {   # kit 4.11: an API-key agent out of credits: only the owner can top them up
                $script:ENV_KIND = 'billing'; $script:ENV_DETAIL = "$($script:R_AGENT) is out of credits or its billing is off ($alBilling)"
                loop_log "agent: $($script:ENV_DETAIL); this is an owner action, not a failed attempt"
            } elseif ($script:rc -eq 125 -and $script:AGENT_FAULT) {
                $script:ENV_KIND = 'agent'; $script:ENV_DETAIL = $script:AGENT_FAULT; loop_log "agent: $($script:AGENT_FAULT)"
            } elseif ($asfx -and ($script:rc -eq 126 -or $script:rc -eq 127)) {
                $script:ENV_KIND = 'agent'; $script:ENV_DETAIL = "$($script:R_AGENT) unavailable (exit $($script:rc), not installed or not runnable)"; loop_log "agent: $($script:ENV_DETAIL)"
            } elseif ($script:rc -eq 125 -and $script:SANDBOX_LAUNCH_FAIL) {
                $script:ENV_KIND = 'sandbox'; $script:ENV_DETAIL = $script:SANDBOX_LAUNCH_FAIL; $script:SANDBOX_OK = ''
            } elseif ($failed -and $script:rc -ne 124 -and ($sft = sandbox_start_fault $out)) {
                # Claude Code refused to start its own sandbox (sandbox.failIfUnavailable, FEATURES § 1.9): the
                # host, not the step. Forget the cached check so sandbox_check runs again before the next attempt.
                $script:ENV_KIND = 'sandbox'; $script:ENV_DETAIL = $sft; $script:SANDBOX_OK = ''
            } elseif ($script:rc -eq 126 -or $script:rc -eq 127) {
                $script:ENV_KIND = 'claude'; $script:ENV_DETAIL = "exit $($script:rc), $($script:CLAUDE_BIN) missing or not runnable"
            } elseif ($failed -and $script:rc -ne 124) {
                $eft = env_fault_text $txt
                if ($eft) { $script:ENV_KIND = 'api'; $script:ENV_DETAIL = $eft }
            }
        }
        if ($script:ENV_KIND -and $script:FALLBACK_ATTEMPT -and ($script:ENV_KIND -eq 'agent' -or $script:ENV_KIND -eq 'billing')) {
            # the fallback agent cannot run: the step waits for Claude (FEATURES § 6.5 guard 4, one try)
            record_attempt 'env_fault' @("env_kind=$($script:ENV_KIND)")
            drop_raw $out
            $sd = [System.IO.Path]::Combine($script:STATE_DIR, 'fallback-skip'); [void][System.IO.Directory]::CreateDirectory($sd)
            Write-LoopFile ([System.IO.Path]::Combine($sd, $script:next_step)) ''
            $iteration--
            continue
        }
        if ($script:ENV_KIND) {
            # kit 4.2 (14.5): the row is written after the wait (fault_scope, block_secs = the clock after it), with the
            # attempt's own end time; its notifications go out before the wait, as in 4.1
            $envEnded = now_s
            notify_after_attempt 'env_fault'
            $script:FORCE_RUNG = if ($script:FALLBACK_ATTEMPT) { '' } else { $script:RUNG }
            $iteration--
            # kit 4.7 (OWNER-UX 6d.1): `Kind: owner` in the worker's entry sets the step aside at once (no back-off wait,
            # no block clock): parked, its dependents held up, the next ready step runs. Parking failed: the 4.2 wait below.
            # kit 4.11: an API-key agent out of credits is set aside the same way (top up, then retry now or mark resolved)
            $ownerNow = if ($script:ENV_KIND -ceq 'worker') { owner_fault $script:next_step }
                elseif ($script:ENV_KIND -ceq 'billing' -and (block_on)) { $script:OWNER_WHAT = "top up credits for $($script:R_AGENT) ($alBilling account)"; $true }
                else { $false }
            if ($ownerNow -and (owner_block -Src $(if ($script:ENV_KIND -ceq 'billing') { $script:ENV_DETAIL } else { '' }))) {
                record_attempt 'env_fault' @('env_kind=owner_action', 'fault_scope=step', 'block_secs=0', "ended=$envEnded") -NoNotify
                drop_raw $out
                continue
            }
            env_fault_wait $script:ENV_KIND $script:ENV_DETAIL
            block_env_rec
            record_attempt 'env_fault' (@("env_kind=$($script:ENV_KIND)") + @($script:ENV_REC) + @("ended=$envEnded")) -NoNotify
            drop_raw $out
            env_fault_block
            continue
        }
        $script:env_waits = 0; $script:ENV_PROBE = ''; $script:ENV_PROBE_STEP = ''
        # kit 4.11: a failed API-key attempt whose text matched no known pattern: keep a masked sample for later tuning
        if (-not $killOutcome -and $failed -and $asfx) { agent_sample $txt $script:rc }
        # rule 2 (14.2): an attempt that ends without an environment fault resets the step's block clock
        if ((block_on) -and [System.IO.File]::Exists($script:BLOCKED_FILE)) { [void](blocked_py 'reset' @('--step', $script:next_step)) }

        # Markers must stand on their own line (mentions inside sentences are ignored). A legacy LOOPSTER_BLOCKED
        # (a worker on a pre-3.0 PROMPT) is a failed attempt: it escalates and feeds the stuck-step path.
        $legacyBlocked = $false
        if (step_text_marker $txtText 'LOOP(STER)?_BLOCKED') {  # names: old (marker alias until 5.0)
            $legacyBlocked = $true
            loop_log "Worker printed legacy LOOPSTER_BLOCKED at $($script:program) step ${stepTxt}; counted as a failed attempt (never a stop). See loopster/PROGRESS.md."
        }
        if (step_text_marker $txtText 'ALL_TASKS_COMPLETE') {
            $left = unchecked_in $script:TASKS_FILE
            if ($left -ne 0) { loop_log "Worker printed ALL_TASKS_COMPLETE but $left step(s) are still unchecked; continuing with them." }
            else { loop_log "ALL_TASKS_COMPLETE for program $($script:program)." }
        }

        # The step is done when its own line is ticked (or deferred) after the attempt, whatever the count.
        $afterRemaining = unchecked_in $script:TASKS_FILE
        $stepFinished = $false
        if ($script:next_step) { $stepFinished = step_line_is $script:next_step '[x~]' }
        elseif ($afterRemaining -lt $remaining) { $stepFinished = $true }
        $script:VERIFY_REC = @(); $script:VERIFY_REOPENED = $false
        # a fallback attempt runs with verification at least `commands` (FEATURES § 6.5 guard 3)
        $verifySave = $script:LOOPSTER_VERIFY
        if ($script:FALLBACK_ATTEMPT -and $script:LOOPSTER_VERIFY -ne 'full') { $script:LOOPSTER_VERIFY = 'commands' }
        if ($script:LOOPSTER_VERIFY -ceq 'full' -and (vendor_no_claude)) {   # kit 4.8 (21.4): no Claude verifier session
            $script:LOOPSTER_VERIFY = 'commands'
            if ($stepFinished) { loop_log "verify: $(if ($script:next_step) { $script:next_step } else { '?' }) on commands only (no allowed verifier)" }
        }
        if ($stepFinished) { verify_after_done $beforeSha; if ($script:VERIFY_REOPENED) { $stepFinished = $false } }
        else { verify_after_done $beforeSha $false }
        $script:LOOPSTER_VERIFY = $verifySave
        $a = attempt_get $script:program $script:next_step
        if ($stepFinished) {
            record_attempt 'done' $script:VERIFY_REC
            attempt_put $script:program $script:next_step 0 '-'; interrupts_put $script:program $script:next_step 0
            if (-not $script:next_step.EndsWith('dx')) { Remove-Item -LiteralPath $script:BASELINE_FILE -Force -ErrorAction SilentlyContinue }
            if ($script:LOOPSTER_LIMIT_FALLBACK) { Remove-Item -LiteralPath ([System.IO.Path]::Combine($script:STATE_DIR, 'fallback-skip', $script:next_step)) -Force -ErrorAction SilentlyContinue }
            loop_log "step done: $stepTxt [$($script:program)] $([char]0x2014) $(progress_of $script:TASKS_FILE), $($script:elapsed)s; next: $(block_next_name)$asfx$(if ($script:TIER) { " $([char]0xB7) tier=$($script:TIER)" })"
            block_drop $script:next_step; $script:BLOCK_RECHECK = 'all'   # its restored parked branch goes; every blocked step is re-checked
            schedule_due   # pause-after-step / stop-after-step fire right after the tick (stop_check below exits)
            trial_safety_check
        } elseif ($script:FALLBACK_ATTEMPT) {
            # a fallback attempt that did not finish (or failed verification): one try only, no count, no escalation;
            # the step waits for Claude and its next attempt runs on the planned Claude rung (FEATURES § 6.5)
            record_attempt 'fallback_failed' (@($script:VERIFY_REC) + @(if ($killOutcome) { "kill_outcome=$killOutcome" }))
            $sd = [System.IO.Path]::Combine($script:STATE_DIR, 'fallback-skip'); [void][System.IO.Directory]::CreateDirectory($sd)
            Write-LoopFile ([System.IO.Path]::Combine($sd, $script:next_step)) ''
            loop_log "limit fallback: $($script:next_step) not finished on $($script:RUNG); it waits for Claude (one try)$asfx"
            $why = ''
        } else {
            # Not ticked: a WAITING handoff (background job) keeps the rung; a turn-budget CONTINUE the worker was
            # told to make (hook state told=1, below LOOPSTER_MAX_CONTINUES) gets a fresh session on the same rung
            # without counting; anything else escalates next time. A stuck step gets a diagnose step: step_stuck.
            $stuckMark = if (step_text_marker $txtText 'LOOP(STER)?_STUCK') { '1' } else { '0' }  # names: old (marker alias until 5.0)
            $latest = ''; $hdr = "### $($script:next_step) $($script:EM) "
            foreach ($l in (Read-LoopLines $script:PROGRESS_FILE)) { if ($l.StartsWith($hdr)) { $latest = $l } }
            $tbFile = [System.IO.Path]::Combine($script:STATE_DIR, 'turn-budget')
            $contClaim = $false; $contTold = $false
            if (-not $script:VERIFY_REOPENED -and -not $killOutcome -and $stuckMark -eq '0' -and -not $legacyBlocked -and -not $failed -and $script:next_step) {
                if ((step_text_marker $txtText ('STEP_CONTINUE\s+' + [regex]::Escape($script:next_step))) -or $latest.Contains(" $($script:EM) CONTINUE $($script:EM) ")) {
                    $contClaim = $true
                    if (@(Read-LoopLines $tbFile) -ccontains 'told=1') { $contTold = $true }
                }
            }
            $why = ''
            if (-not $script:VERIFY_REOPENED -and -not $killOutcome -and $stuckMark -eq '0' -and -not $legacyBlocked -and $latest.Contains(" $($script:EM) WAITING $($script:EM) ")) {
                record_attempt 'waiting'
                $waits = $a.Waits + 1
                attempt_put $script:program $script:next_step $a.Counted $a.Last $a.NoProg $waits $a.Conts
                $why = stuck_reason 'waiting' $script:next_step $script:PLANNED_RUNG $a.Counted $a.NoProg $waits '0'
            } elseif ($contTold -and $a.Conts -lt (int_of $script:LOOPSTER_MAX_CONTINUES 4)) {
                $turns = kv 'num_turns' $script:info
                if ($turns -cnotmatch '^[0-9]+$' -or $turns -eq '0') { $turns = kv 'turns' $tbFile }
                record_attempt 'continue' @("turns=$turns")
                attempt_put $script:program $script:next_step $a.Counted $a.Last $a.NoProg $a.Waits ($a.Conts + 1)
                $script:FORCE_RUNG = $script:RUNG
                loop_log "continue: $($script:next_step) after $(if ($turns) { $turns } else { '?' }) turns $($script:EM) fresh session on $($script:RUNG)"
            } else {
                if ($contTold) { loop_log "continue: $($script:next_step) limit LOOPSTER_MAX_CONTINUES=$($script:LOOPSTER_MAX_CONTINUES) reached; counted as INCOMPLETE" }
                elseif ($contClaim) { loop_log "continue: $($script:next_step) claimed without a turn-budget message; counted as INCOMPLETE" }
                $cnt = $a.Counted + 1
                $noprog = if ((head_sha) -ne $beforeSha) { 0 } else { $a.NoProg + 1 }
                attempt_put $script:program $script:next_step $cnt $script:RUNG $noprog $a.Waits $a.Conts
                $why = stuck_reason 'counted' $script:next_step $script:PLANNED_RUNG $cnt $noprog $a.Waits $stuckMark
                $escTo = ''   # the record's escalate_to (kit 4.5): the rung the next attempt runs on, when it escalates
                if (-not $why -and $script:LOOPSTER_ESCALATE -eq '1' -and $script:LOOPSTER_MODEL_SELECTION -eq '1' -and (rung_valid $script:RUNG)) {
                    $up = policy_up $script:RUNG
                    if ($up -ne $script:RUNG) { $escTo = $up }
                }
                # entry_status: the status of the step's latest PROGRESS entry (metrics.end_of tells handoff,
                # INCOMPLETE, FAILED and STUCK apart)
                $entSt = ''; if ($latest -cmatch "^### \S+ $($script:EM) ([A-Z_]+) $($script:EM) ") { $entSt = $Matches[1] }
                $ex = @("escalate_to=$escTo")
                if ($script:VERIFY_REOPENED) { record_attempt 'verify_failed' (@($script:VERIFY_REC) + $ex) }
                elseif ($killOutcome) { record_attempt $killOutcome (@(if ($killMode) { "kill_mode=$killMode" }) + $ex) }
                elseif ($script:rc -eq 124) { record_attempt 'killed' $ex }
                elseif ($legacyBlocked) { record_attempt 'blocked' $ex }
                elseif ((head_sha) -ne $beforeSha) { record_attempt 'handoff' (@("entry_status=$entSt") + $ex) }
                else { record_attempt 'no_progress' $ex }
                if ($escTo) { loop_log "step $stepTxt not finished on $($script:RUNG); $(esc_next $script:next_step $cnt $escTo)." }
            }
            if ($why) { step_stuck $script:next_step $why }
        }
        drop_raw $out
        # Information only: stalls feed the stuck-step path above; nothing exits on them.
        if ($stepFinished -or (head_sha) -ne $beforeSha) { $stalls = 0 }
        else { $stalls++; loop_log "no progress this iteration (no step ticked, no commit): $stalls in a row" }

        if (stop_check) { $script:ALIVE_RC = 7; exit 7 }
        Start-Sleep -Seconds (int_of $script:PAUSE_SECONDS 2)
    }
    $script:ALIVE_RC = 0
    loop_log '=== Loopster end ==='
} catch { $script:ALIVE_ERR = $true; throw } finally {
    try { alive_exit } catch { }
    # once the main loop has started, any exit other than "nothing left" is runner_stopped (runner.sh notify_exit)
    try { if ($script:NOTIFY_ARMED -and -not $script:NOTIFY_FINAL) { notify_event 'runner_stopped' "$($script:next_step)" } } catch { }
    restore_push
    try { if ($null -ne $script:SLOT_HELD) { $script:SLOT_HELD.Dispose() }; slot_unwait } catch { }
    loop_lock_release
}
