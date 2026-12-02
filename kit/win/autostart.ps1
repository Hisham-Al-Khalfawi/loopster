#Requires -Version 7.2
# Start this repository's loop at logon and keep it running (kit 4.0, WINDOWS.md 3.7): the counterpart of
# autostart.sh, with Task Scheduler instead of crontab. A platform opts in; install.ps1 never enables it.
#
#   loop/autostart.ps1 enable    write (or refresh) our task \loop-kit\<runner name> and loop/.state/start-env:
#                                  at logon of this user (after 60 s) and every 5 minutes -> loop/watchdog.ps1
#   loop/autostart.ps1 disable   remove our task (loop/.state/start-env stays; it is harmless)
#   loop/autostart.ps1 status    print `autostart: enabled|disabled` and our task's triggers
#
# Ours = the exact task path and name AND a description equal to the repository path; every other task stays
# untouched. One action serves both triggers: the watchdog runs loop/on_boot.ps1 once per boot. The task runs only
# while the user is logged on (no stored password); a machine that must run loops with nobody logged on uses WSL2
# or a task with stored credentials (documented, not automated).
# Exit: 0 ok, 2 repo path unusable in a task (contains " or a newline), 3 no Task Scheduler, 1 the task could not
# be read or written, 64 usage. LOOP_SCHTASKS_FAKE=<dir> replaces Task Scheduler with JSON files (tests). ASCII only.
param([Parameter(Position = 0)][string]$Cmd = '')
Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'
$env:LOOP_DIR = $PSScriptRoot
. ([System.IO.Path]::Combine($PSScriptRoot, 'lib.ps1'))
$script:LOOP_LOG_QUIET = $true

if ($Cmd -cnotin @('enable', 'disable', 'status')) { [Console]::Error.WriteLine('usage: loop/autostart.ps1 enable|disable|status'); exit 64 }
if ($script:REPO_ROOT -match "[`"`r`n]") {
    [Console]::Error.WriteLine("autostart: refusing $($script:REPO_ROOT) $([char]0x2014) a path with `" or a newline cannot be used in a scheduled task. Move the repository to a plain path.")
    exit 2
}
if (-not $IsWindows -and -not $env:LOOP_SCHTASKS_FAKE) {
    [Console]::Error.WriteLine('autostart: Task Scheduler exists only on Windows; on Linux and macOS use loop/autostart.sh (cron).')
    exit 3
}

$name = runner_name
$desc = $script:REPO_ROOT
$pwsh = (Get-Process -Id $PID).Path
$wd = [System.IO.Path]::Combine($script:LOOP_DIR, 'watchdog.ps1')
$psArgs = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$wd`""
# conhost.exe --headless (Windows 10 1809+) starts pwsh without a console window; plain -WindowStyle Hidden may
# flash one briefly every 5 minutes.
$exe = $pwsh; $args1 = $psArgs
$conhost = if ($IsWindows -and $env:SystemRoot) { [System.IO.Path]::Combine($env:SystemRoot, 'System32', 'conhost.exe') } else { '' }
if ($conhost -and [System.IO.File]::Exists($conhost) -and [Environment]::OSVersion.Version.Build -ge 17763) {
    $exe = $conhost; $args1 = "--headless `"$pwsh`" $psArgs"
}
$spec = @{ Description = $desc; Execute = $exe; Arguments = $args1; WorkingDirectory = $script:REPO_ROOT; Triggers = @('logon:PT1M', 'repeat:PT5M') }

try { $cur = Invoke-LoopTask get $name }
catch { [Console]::Error.WriteLine("autostart: cannot read the scheduled task: $($_.Exception.Message)"); exit 1 }
$ours = ($null -ne $cur -and [string]$cur.Description -ceq $desc)
if ($null -ne $cur -and -not $ours -and $Cmd -ceq 'enable') {
    [Console]::Error.WriteLine("autostart: a task $($script:LOOP_TASK_PATH)$name exists for another path ($($cur.Description)); not touching it")
    exit 1
}

switch ($Cmd) {
    'enable' {
        try { [void](Invoke-LoopTask register $name -Spec $spec) }
        catch { [Console]::Error.WriteLine("autostart: cannot write the scheduled task: $($_.Exception.Message)"); exit 1 }
        Write-StartEnv
        foreach ($t in 'claude', 'git') {
            if (-not (Get-Command $t -ErrorAction SilentlyContinue)) { [Console]::Error.WriteLine("autostart: warning: ``$t`` not found on PATH $([char]0x2014) the scheduled task will not find it either") }
        }
        if (-not (Get-LoopPython).Count) { [Console]::Error.WriteLine("autostart: warning: python not found on PATH $([char]0x2014) the scheduled task will not find it either") }
        if ($env:ANTHROPIC_API_KEY -and -not [Environment]::GetEnvironmentVariable('ANTHROPIC_API_KEY', 'User')) {
            [Console]::Error.WriteLine('autostart: warning: ANTHROPIC_API_KEY is set in this shell only, so the scheduled task will not have it (it is never copied). Log the account in with `claude login` so the credentials file is used.')
        }
        "autostart: enabled for $($script:REPO_ROOT) (at logon and every 5 minutes: loop/watchdog.ps1; task $($script:LOOP_TASK_PATH)$name; env in loop/.state/start-env)"
    }
    'disable' {
        if ($ours) {
            try { [void](Invoke-LoopTask unregister $name) }
            catch { [Console]::Error.WriteLine("autostart: cannot remove the scheduled task: $($_.Exception.Message)"); exit 1 }
        }
        "autostart: disabled for $($script:REPO_ROOT)"
    }
    'status' {
        if (-not $ours) { 'autostart: disabled'; break }
        $same = ([string]$cur.Execute -ceq $exe -and [string]$cur.Arguments -ceq $args1 -and [string]$cur.WorkingDirectory -ceq $script:REPO_ROOT -and
            ((@($cur.Triggers) -join ' ') -ceq ($spec.Triggers -join ' ')))
        if ($same) { 'autostart: enabled' } else { 'autostart: enabled (task differs from this kit''s; run loop/autostart.ps1 enable to refresh)' }
        "task: $($script:LOOP_TASK_PATH)$name"
        foreach ($t in @($cur.Triggers)) {
            $k, $d = "$t" -split ':', 2
            if ($k -ceq 'logon') { "trigger: at logon (delay $d)" } elseif ($k -ceq 'repeat') { "trigger: every $d" } else { "trigger: $t" }
        }
        "action: $($cur.Execute) $($cur.Arguments)"
    }
}
exit 0
