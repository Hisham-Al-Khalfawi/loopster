#Requires -Version 7.2
# Hand a new program (a steps file) to the autonomous loop, then make sure the runner is going (kit 4.0,
# WINDOWS.md 2.1): the counterpart of loop/new_program.sh, with the same messages and exit codes.
#
#   loop/new_program.ps1 <slug> <steps-file> [-NoStart]
#   loop/new_program.ps1 -Check <steps-file>      (validate only; installs and queues nothing)
#
# No active program (or the active one is finished): the file becomes loop/TASKS.md with a fresh
# loop/PROGRESS.md, committed. Otherwise it is queued in loop/queue/ and starts automatically when the programs
# before it finish. Then loop/start.ps1 runs unless -NoStart. The bash spellings --check and --no-start work too.
# ASCII only.
Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'
$env:LOOP_DIR = $PSScriptRoot
. ([System.IO.Path]::Combine($PSScriptRoot, 'lib.ps1'))
$script:LOOP_LOG_QUIET = $true
function fail { param([int]$Code, [string]$Msg) [Console]::Error.WriteLine($Msg); exit $Code }
function usage { fail 64 'usage: loop/new_program.ps1 <slug> <steps-file> [-NoStart] | -Check <steps-file>' }

$a = @($args | ForEach-Object { [string]$_ })
if ($a.Count -lt 2) { usage }
$check = $false
if ($a[0] -ceq '-Check' -or $a[0] -ceq '--check') {
    if ($a.Count -ne 2) { usage }
    $check = $true; $slug = 'check'; $src = $a[1]; $start = $false
}
else {
    $slug = $a[0]; $src = $a[1]; $start = $true
    if ($a.Count -ge 3 -and ($a[2] -ceq '-NoStart' -or $a[2] -ceq '--no-start')) { $start = $false }
}

if ($slug -cnotmatch '^[a-z0-9][a-z0-9-]{1,60}$') { fail 65 'slug must be kebab-case (a-z, 0-9, -)' }
if (-not [System.IO.File]::Exists($src)) { fail 66 "no such file: $src" }
$src = [System.IO.Path]::GetFullPath($src)
$lines = @(Read-LoopLines $src)

# Validate the steps file.
if (-not @($lines | Where-Object { $_ -cmatch '^## Context loading' }).Count) { fail 65 "${src}: missing '## Context loading' header section" }
if (-not @($lines | Where-Object { $_ -cmatch '^- \[ \] \*\*S[0-9]' }).Count) { fail 65 "${src}: no unchecked steps ('- [ ] **S001** $([char]0x2026)')" }
$ids = @(foreach ($l in $lines) { if ($l -cmatch '^- \[[ x~]\] \*\*(S[0-9a-z]*)\*\*') { $Matches[1] } })
$dups = @($ids | Group-Object -CaseSensitive | Where-Object { $_.Count -gt 1 } | ForEach-Object { $_.Name } | Sort-Object -CaseSensitive)
if ($dups.Count) { fail 65 "${src}: duplicate step ids: $($dups -join "`n")" }
$open = @($lines | Where-Object { $_ -cmatch '^- \[ \] \*\*S' })
$idOf = { param($l) if ($l -cmatch '\*\*(S[0-9a-z]*)\*\*') { $Matches[1] } }
$noverify = @($open | Where-Object { -not $_.Contains('Verify:') } | ForEach-Object { & $idOf $_ })
if ($noverify.Count) { fail 65 "${src}: steps without a 'Verify:' clause: $(($noverify -join ' ') + ' ')" }

# Model ladder: every {rung:...} tag must name a rung on this platform's ladder; untagged steps only warn.
$ladder = 'haiku-low sonnet-medium sonnet-high sonnet-xhigh opus-medium opus-high opus-xhigh fable-high'; $defRung = 'opus-medium'
$mc = Read-ModelsConf ([System.IO.Path]::Combine($script:LOOP_DIR, 'models.conf')) @('LOOP_LADDER', 'LOOP_DEFAULT_RUNG', 'LOOP_OWNER_QUEUE', 'LOOP_PLAN_REVIEW', 'LOOP_PLAN_REVIEW_RUNG')
if ($mc.Contains('LOOP_LADDER')) { $ladder = $mc['LOOP_LADDER'] }
if ($mc.Contains('LOOP_DEFAULT_RUNG')) { $defRung = $mc['LOOP_DEFAULT_RUNG'] }
if ($mc.Contains('LOOP_OWNER_QUEUE')) { $script:LOOP_OWNER_QUEUE = $mc['LOOP_OWNER_QUEUE'] }
$rungs = @($ladder -split '\s+' | Where-Object { $_ })
$bad = ''
foreach ($l in $open) {
    if ($l -cmatch '\{[^}]*rung:\s*([A-Za-z0-9-]+)[^}]*\}') { if ($rungs -cnotcontains $Matches[1]) { $bad += " $($Matches[1])" } }
}
if ($bad) { fail 65 "${src}: rung(s) not on the ladder ($ladder):$bad" }
$untagged = @($open | Where-Object { $_ -cnotmatch '\{[^}]*rung:' } | ForEach-Object { & $idOf $_ })
if ($untagged.Count) { [Console]::Error.WriteLine("note: steps without a {rung:$([char]0x2026)} tag run on ${defRung}: $(($untagged -join ' ') + ' ')") }
# Plan checker (kit 4.0, FEATURES § 3): the rules above keep their 3.x messages; plan_lint adds the rest
# (E1 E2 E6 E7 errors exit 65; warnings only print). Untagged steps stay a note (--allow-untagged).
$pl = [System.IO.Path]::Combine($script:LOOP_DIR, 'engine', 'plan_lint.py')
if ((Get-Python).Count -and [System.IO.File]::Exists($pl)) {
    $r = Invoke-Py $pl @('check', $src, '--ladder', $ladder, '--loop-dir', $script:LOOP_DIR, '--allow-untagged')
    if ($r.Out) { [Console]::Error.WriteLine(([string]$r.Out).TrimEnd()) }
    if ($r.Err) { [Console]::Error.WriteLine(([string]$r.Err).TrimEnd()) }
    if ($r.Code -ne 0) { fail 65 "${src}: plan_lint found errors" }
}
if ($check) { "ok: $src"; exit 0 }

# Stamp the program slug on line 1.
$tmp = [System.IO.Path]::GetTempFileName()
$sb = [System.Text.StringBuilder]::new("<!-- program: $slug -->`n")
foreach ($l in $lines) { if ($l -cnotmatch '^<!-- program: .* -->$') { [void]$sb.Append("$l`n") } }
[System.IO.File]::WriteAllText($tmp, $sb.ToString(), $script:Utf8NoBom)
# Optional plan review (kit 4.0, FEATURES 3.4): LOOP_PLAN_REVIEW=on (models.conf or environment) inserts
# `## T0 - Plan review` with step S000r before the first step, once. off (default) leaves the file as 3.x.
$planReview = if ($mc.Contains('LOOP_PLAN_REVIEW')) { $mc['LOOP_PLAN_REVIEW'] } elseif ($env:LOOP_PLAN_REVIEW) { $env:LOOP_PLAN_REVIEW } else { 'off' }
if ($planReview -ceq 'on') {
    $prRung = if ($mc.Contains('LOOP_PLAN_REVIEW_RUNG')) { $mc['LOOP_PLAN_REVIEW_RUNG'] } elseif ($env:LOOP_PLAN_REVIEW_RUNG) { $env:LOOP_PLAN_REVIEW_RUNG } else { 'opus-high' }
    if ($rungs -cnotcontains $prRung) {
        [Console]::Error.WriteLine("note: LOOP_PLAN_REVIEW_RUNG '$prRung' is not on the ladder; using opus-high"); $prRung = 'opus-high'
    }
    $pr = [System.IO.Path]::Combine($script:LOOP_DIR, 'engine', 'plan_review.py')
    if ((Get-Python).Count -and [System.IO.File]::Exists($pr)) {
        $r = Invoke-Py $pr @('insert', $tmp, '--rung', $prRung)
        if ($r.Out) { [Console]::Error.WriteLine(([string]$r.Out).TrimEnd()) }
        if ($r.Code -ne 0) { [Console]::Error.WriteLine('note: plan review step not inserted (plan_review.py failed)') }
    }
    else { [Console]::Error.WriteLine('note: plan review step not inserted (needs python and loop/engine/plan_review.py)') }
}

Set-Location -LiteralPath $script:REPO_ROOT
[void][System.IO.Directory]::CreateDirectory($script:QUEUE_DIR)
$stamp = [DateTime]::UtcNow.ToString('yyyyMMddHHmmss', [System.Globalization.CultureInfo]::InvariantCulture)
if ([System.IO.File]::Exists($script:TASKS_FILE) -and (unchecked_in $script:TASKS_FILE) -gt 0) {
    $dest = [System.IO.Path]::Combine($script:QUEUE_DIR, "$stamp-$slug.md")
    [System.IO.File]::Move($tmp, $dest, $true)
    loop_log "queued program $slug ($(unchecked_in $dest) steps) behind $(program_slug $script:TASKS_FILE)"
    $others = @(Get-ChildItem -LiteralPath $script:QUEUE_DIR -Filter '*.md' -File).Count - 1
    "queued: $dest (starts after $(program_slug $script:TASKS_FILE) and $others other queued program(s))"
}
elseif (loop_runner_active) {
    # A runner is between programs; let it promote from the queue to avoid racing its commits.
    $dest = [System.IO.Path]::Combine($script:QUEUE_DIR, "$stamp-$slug.md")
    [System.IO.File]::Move($tmp, $dest, $true)
    "queued: $dest (the running loop picks it up next)"
}
else {
    archive_active_program
    $ok = $false
    try { $ok = install_program $tmp } catch { $ok = $false }
    Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
    if (-not $ok) { fail 1 'could not install program' }
    "installed as loop/TASKS.md ($(unchecked_in $script:TASKS_FILE) steps)"
}

if ($start -and (stop_requested)) { 'stop flag set: run loop/start.ps1 to resume'; exit 0 }
if ($start) {
    & ([System.IO.Path]::Combine($script:LOOP_DIR, 'start.ps1'))
    exit $LASTEXITCODE
}
exit 0
