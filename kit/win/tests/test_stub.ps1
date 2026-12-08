# Checks the stub claude itself (stdin match, markers, tick and commit, exit codes).
Test-Case 'stub: stdin match, stream-json events, marker, tick, exit code' {
    $py = Get-TestPython
    $d = New-TestDir
    try {
        Push-Location $d
        git init -q .; git config user.email t@example.invalid; git config user.name t
        New-Item -ItemType Directory loopster | Out-Null
        [System.IO.File]::WriteAllText("$d/loopster/TASKS.md", "# t`n`n## A`n`n- [ ] **S001** one`n- [ ] **S002** two`n")
        [System.IO.File]::WriteAllText("$d/loopster/PROGRESS.md", "# p`n")
        [System.IO.File]::WriteAllText("$d/prompt.md", "PROMPT bytes`n")
        git add loopster; git commit -q -m init
        $scen = "$d/scen.json"
        $obj = @{ attempts = @(
            @{ expect_stdin = "$d/prompt.md"; tick = $true; marker = 'STEP_DONE {step}'; exit = 0 },
            @{ marker = 'LOOPSTER_ENV_FAULT'; stderr = 'boom'; exit = 3 }) }
        [System.IO.File]::WriteAllText($scen, ($obj | ConvertTo-Json -Depth 5))
        $env:STUB_CLAUDE_SCENARIO = $scen
        $r = Invoke-WithStdin $py @($script:StubClaude, '-p', '--model', 'opus') ([System.IO.File]::ReadAllBytes("$d/prompt.md"))
        Assert-Equal 0 $r.Code "first attempt exit: $($r.Err)"
        $lines = @($r.Out.TrimEnd("`n").Split("`n"))
        Assert-Equal 3 $lines.Count 'three stream-json events'
        $res = $lines[2] | ConvertFrom-Json
        Assert-Equal 'result' $res.type
        Assert-Match 'STEP_DONE S001$' $res.result
        Assert-Match '^- \[x\] \*\*S001\*\*' ((Get-Content "$d/loopster/TASKS.md")[4])
        Assert-Match 'tick \[S001\]' (git log -1 --format=%s)
        Assert-Equal '<-p><--model><opus>' (@(Get-Content "$scen.args")[0])
        $r = Invoke-WithStdin $py @($script:StubClaude, '-p') ([byte[]][char[]]'other')
        Assert-Equal 3 $r.Code 'second attempt exit'
        Assert-Equal 'boom' $r.Err.Trim()
        Assert-Match 'LOOPSTER_ENV_FAULT$' (($r.Out.TrimEnd("`n").Split("`n")[-1] | ConvertFrom-Json).result)
        # a third run repeats the last attempt; a stdin mismatch gives 97
        [System.IO.File]::WriteAllText($scen, (@{ expect_stdin = "$d/prompt.md" } | ConvertTo-Json))
        Remove-Item "$scen.count"
        $r = Invoke-WithStdin $py @($script:StubClaude, '-p') ([byte[]][char[]]'wrong')
        Assert-Equal 97 $r.Code 'stdin mismatch exit'
    } finally {
        Pop-Location
        Remove-Item Env:STUB_CLAUDE_SCENARIO -ErrorAction SilentlyContinue
        Remove-Item -Recurse -Force $d
    }
}
