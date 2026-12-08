#Requires -Version 7.2
# Loop worker turn budget (kit 4.0): the counterpart of loopster/turn_budget.sh. A PostToolUse hook,
# registered only in loop workers by the runner's worker settings file. Counts the session's turns = distinct
# assistant message ids in the transcript; at LOOPSTER_TURN_BUDGET it tells the worker ONCE to hand off (STEP_CONTINUE).
#
# Env (set by loopster/runner.ps1): LOOPSTER_TURN_BUDGET (0 = off), LOOPSTER_TURN_STATE (state file, lines turns=<n> and
# told=1), LOOPSTER_STEP_ID. Never breaks a worker: any problem -> exit 0, silent. ASCII only.
$ErrorActionPreference = 'Stop'
try {
    $budget = "$env:LOOPSTER_TURN_BUDGET"; $state = "$env:LOOPSTER_TURN_STATE"
    $step = if ($env:LOOPSTER_STEP_ID) { $env:LOOPSTER_STEP_ID } else { 'the step' }
    if ($budget -cnotmatch '^[0-9]+$') { exit 0 }
    $budget = [long]$budget
    if ($budget -le 0 -or -not $state) { exit 0 }

    $hookIn = [Console]::In.ReadToEnd()
    if ($hookIn -cnotmatch '"transcript_path" *: *"([^"]*)"') { exit 0 }
    $transcript = $Matches[1] -replace '\\\\', '\'
    if (-not $transcript -or -not [System.IO.File]::Exists($transcript)) { exit 0 }

    $fs = [System.IO.FileStream]::new($transcript, 'Open', 'Read', ([System.IO.FileShare]::ReadWrite -bor [System.IO.FileShare]::Delete))
    try { $text = [System.IO.StreamReader]::new($fs, [System.Text.UTF8Encoding]::new($false)).ReadToEnd() } finally { $fs.Dispose() }
    $ids = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::Ordinal)
    foreach ($m in [regex]::Matches($text, '"id":"msg_[A-Za-z0-9_]*"')) { [void]$ids.Add($m.Value) }
    $turns = $ids.Count

    $told = $false
    if ([System.IO.File]::Exists($state)) {
        foreach ($l in [System.IO.File]::ReadAllLines($state)) { if ($l -ceq 'told=1') { $told = $true } }
    }
    $body = "turns=$turns`n"; if ($told) { $body += "told=1`n" }
    [System.IO.File]::WriteAllText($state, $body)

    if ($told -or $turns -lt $budget) { exit 0 }
    [System.IO.File]::AppendAllText($state, "told=1`n")

    $msg = "LOOP TURN BUDGET: this session has used $turns turns (budget $budget). Do not start any new work. Finish only the action in progress. If the step is now complete and verified, tick it, record it and commit as usual (STEP_DONE). Otherwise hand off at once: append a CONTINUE entry to loopster/PROGRESS.md (status CONTINUE; what is done, what is left, the modified files, the next command to run), commit only loopster/PROGRESS.md with the message ``chore(loopster): continue $step``, leave the code changes in the working tree, print ``STEP_CONTINUE $step`` on its own line and exit. A fresh session on the same model continues from your entry; a CONTINUE is not a failure."
    $out = @{ hookSpecificOutput = [ordered]@{ hookEventName = 'PostToolUse'; additionalContext = $msg } } | ConvertTo-Json -Compress -Depth 3
    [Console]::Out.Write("$out`n")
} catch { exit 0 }
exit 0
