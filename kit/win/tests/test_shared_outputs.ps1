# Shared files are byte-compatible (S025, WINDOWS.md 4): a fixture run by runner.ps1 and an identical one
# run by runner.sh give the same answers from every shared reader: status.py (table and --steps),
# dashboard.py --once (both views), controls.py show and the web /api/tree payload (web_server.Platform.tree,
# the bytes the route sends). Only what legitimately differs between two runs is masked: the fixture
# folder, clock times (HH:MM included), attempt durations in seconds (tree.secs too) and what is computed from them
# (pace, projections).
# Needs bash (skipped on Windows and where bash is missing).

$script:SharedTreeNorm = @'
import json, re, sys
sys.path.insert(0, sys.argv[1])
import server as web_server
wire = json.loads(web_server.Platform(sys.argv[2], ["scan"]).tree()[2])
fields = wire.get("step_fields") or []
for p in wire.get("programs") or []:
    for ph in p.get("phases") or []:
        ph["steps"] = [dict(zip(fields, row)) for row in ph.get("steps") or []]
def timed(k):
    k = k.lower()
    return k in ("version", "ratio", "ended") or k.startswith("projected") or "pace" in k or (
        "secs" in k and not k.startswith(("expected", "est")))
def norm(v, key=""):
    if isinstance(v, dict):
        # a timed map (tree.secs: step id -> seconds) masks its leaves too
        return {k: ("<t>" if (timed(k) or timed(key)) and not isinstance(x, (dict, list)) else norm(x, key if timed(key) else k))
                for k, x in v.items()}
    if isinstance(v, list):
        return [norm(x, key) for x in v]
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 1e9:
        return "<epoch>"
    if isinstance(v, str):
        return re.sub(r"\d{4}-\d\d-\d\d[ T]\d\d:\d\d(:\d\d)?", "<time>", v.replace(sys.argv[3], "<base>"))
    return v
print(json.dumps(norm(wire), indent=1, sort_keys=True, ensure_ascii=False))
'@

function Get-SharedOutputs {
    # Every shared reader's answer for one fixture, masked; a hashtable name -> text.
    param([string]$Root)
    $py = Get-TestPython
    $base = Split-Path -Parent $Root
    $mask = {
        param([string]$t)
        $t = $t.Replace($base, '<base>')
        $t = [regex]::Replace($t, '\d{4}-\d\d-\d\d \d\d:\d\d(:\d\d)?', '<time>')
        $t = [regex]::Replace($t, '(?<![\d.])\d+d \d\dh \d\dm \d\ds\b', '<span>')
        $t = [regex]::Replace($t, '(?<![\d.])\d\d:\d\d:\d\d(?!\d)', '<clock>')
        $t = [regex]::Replace($t, '(?<![\d.:])\d\d:\d\d(?![\d:])', '<hm>')   # finish clocks (status.py projections)
        $t = [regex]::Replace($t, '(?<![\d.])\d+(\.\d+)?s\b', '<secs>')
        $t = [regex]::Replace($t, '(?<![\d.])\d+(\.\d+)?x\b', '<pace>')
        $t = [regex]::Replace($t, '(?<![\d.])\d+% (faster|slower)\b', '<pct> $1')
        return $t
    }
    $runs = [ordered]@{
        'status.py' = @('-B', "$Root/loopster/status.py")
        'status.py --steps' = @('-B', "$Root/loopster/status.py", '--steps')
        'dashboard.py --once' = @('-B', "$script:KitDir/dashboard.py", '--repo', $Root, '--once', '--tz', '+0')
        'dashboard.py --once --pending' = @('-B', "$script:KitDir/dashboard.py", '--repo', $Root, '--once', '--pending', '--tz', '+0')
        'controls.py show' = @('-B', "$Root/loopster/controls.py", '--loop-dir', "$Root/loopster", 'show')
        'controls.py show --json' = @('-B', "$Root/loopster/controls.py", '--loop-dir', "$Root/loopster", 'show', '--json')
        '/api/tree' = @('-B', '-c', $script:SharedTreeNorm, "$script:KitDir/web", $Root, $base)
    }
    # This computer's own plan usage, room and running jobs change between the two readings: made-up ones instead
    $own = [ordered]@{ LOOPSTER_PLAN_USAGE = "$base/no-usage.json"; LOOPSTER_CAPACITY_DIR = "$base/capacity"; LOOPSTER_CAPACITY_FIGURES = "$base/figures.json" }
    [System.IO.File]::WriteAllText($own.LOOPSTER_CAPACITY_FIGURES, '{"cpus": 32, "load1": 3, "mem_total_mb": 131072, "mem_free_mb": 110000}')
    $was = @{}; foreach ($n in $own.Keys) { $was[$n] = [Environment]::GetEnvironmentVariable($n); Set-Item "Env:$n" $own[$n] }
    $out = [ordered]@{}
    try { foreach ($k in $runs.Keys) {
        $r = Invoke-Native $py $runs[$k] -WorkingDirectory $Root
        Assert-Equal 0 $r.Code "$k exit (stderr: $($r.Err))"
        Assert-True ($r.Out.Trim().Length -gt 0) "$k printed something"
        $out[$k] = & $mask $r.Out
    } }
    finally { foreach ($n in $was.Keys) { if ($null -eq $was[$n]) { Remove-Item "Env:$n" -ErrorAction SilentlyContinue } else { Set-Item "Env:$n" $was[$n] } } }
    return $out
}

Test-Case 'shared files: status.py, dashboard.py --once, controls.py show and /api/tree answer the same for a ps1 run and a bash run' {
    if (-not $script:HaveBashRun) { Write-Host '    (skipped: no bash)'; return }
    $steps = "- [ ] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: true`n" +
        "- [ ] **S002** {rung:opus-high est:9m tok:2M} two. Verify: true`n" +
        "- [ ] **S003** {rung:haiku-low est:3m tok:1M} three. Verify: true`n"
    # S001 done, S002 handed off (escalation, attempts file, owner-visible INCOMPLETE entry), S003 open:
    # MAX_ITERATIONS stops both runners with the program still active (exit 3).
    $att = @(@{ tick = $true; marker = 'STEP_DONE {step}'; sleep = 1.1 }, @{ progress = 'INCOMPLETE'; commit = $true; sleep = 1.1 })
    $a = New-RunFixture 'shared' 'shared-prog' $steps
    $b = New-RunFixture 'shared' 'shared-prog' $steps
    $ra = Invoke-Runner $a (Set-StubScenario $a $att) @{ MAX_ITERATIONS = '2' }
    $rb = Invoke-Runner $b (Set-StubScenario $b $att) @{ MAX_ITERATIONS = '2' } -Bash
    Assert-Equal 3 $ra.Code "ps1 runner: $($ra.Err)"
    Assert-Equal 3 $rb.Code "bash runner: $($rb.Err)"
    $oa = Get-SharedOutputs $a
    $ob = Get-SharedOutputs $b
    Assert-Match '\| S001 \| T1 - test \| one \| sonnet' $oa['status.py'] 'status table lists the done step'
    Assert-Match '"id": "S002"' $oa['/api/tree'] 'tree lists S002'
    foreach ($k in $ob.Keys) {
        if ($ob[$k] -cne $oa[$k]) {
            $la = $oa[$k] -split "`n"; $lb = $ob[$k] -split "`n"
            $i = 0; while ($i -lt [Math]::Min($la.Count, $lb.Count) -and $la[$i] -ceq $lb[$i]) { $i++ }
            $first = if ($i -lt $la.Count) { $la[$i] } else { '<end>' }
            $second = if ($i -lt $lb.Count) { $lb[$i] } else { '<end>' }
            $ctx = ($la[[Math]::Max(0, $i - 8)..[Math]::Max(0, $i - 1)] | ForEach-Object { $_.Trim() }) -join ' '
            throw "${k}: ps1 and bash runs differ at line $($i + 1): ps1 '$first' / bash '$second' (after: $ctx)"
        }
    }
}
