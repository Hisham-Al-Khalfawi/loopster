#Requires -Version 7.2
# Hand a new program (a steps file) to the autonomous loop, then make sure the runner is going (kit 4.0):
# the counterpart of loopster/new_program.sh, with the same messages and exit codes.
#
#   loopster/new_program.ps1 <slug> <steps-file> [-NoStart] [-Brief <file>]
#   loopster/new_program.ps1 -Check <steps-file> [-Brief <file>]      (validate only; installs and queues nothing)
#
# No active program (or the active one is finished): the file becomes loopster/TASKS.md with a fresh
# loopster/PROGRESS.md, committed. Otherwise it is queued in loopster/queue/ and starts automatically when the programs
# before it finish. Then loopster/start.ps1 runs unless -NoStart. The bash spellings --check, --no-start and --brief
# work too. -Brief <file> (kit 4.2): the program's brief, checked by loopster/engine/brief.py check; it goes
# to loopster/briefs/<slug>.md (queued: loopster/queue/briefs/<slug>.md) and a `Brief:` line into the TASKS header.
# ASCII only.
Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'
$env:LOOPSTER_DIR = $PSScriptRoot
. ([System.IO.Path]::Combine($PSScriptRoot, 'lib.ps1'))
$script:LOOPSTER_LOG_QUIET = $true
function fail { param([int]$Code, [string]$Msg) [Console]::Error.WriteLine($Msg); exit $Code }
function usage { fail 64 'usage: loopster/new_program.ps1 <slug> <steps-file> [-NoStart] [-Brief <file>] | -Check <steps-file> [-Brief <file>]' }

$a = @($args | ForEach-Object { [string]$_ })
if ($a.Count -lt 2) { usage }
$check = $false; $start = $true; $brief = ''; $pos = [System.Collections.Generic.List[string]]::new()
for ($i = 0; $i -lt $a.Count; $i++) {
    $x = $a[$i]
    if ($x -ceq '-Check' -or $x -ceq '--check') { if ($pos.Count -or $check) { usage }; $check = $true }
    elseif ($x -ceq '-NoStart' -or $x -ceq '--no-start') { $start = $false }
    elseif ($x -ceq '-Brief' -or $x -ceq '--brief') { if ($i + 1 -ge $a.Count -or $brief) { usage }; $i++; $brief = $a[$i] }
    elseif ($x.StartsWith('--brief=')) { if ($brief) { usage }; $brief = $x.Substring(8); if (-not $brief) { usage } }
    else { $pos.Add($x) }
}
if ($check) {
    if ($pos.Count -ne 1 -or -not $start) { usage }
    $slug = 'check'; $src = $pos[0]; $start = $false
}
else {
    if ($pos.Count -ne 2) { usage }
    $slug = $pos[0]; $src = $pos[1]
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
# Stage gates (kit 4.7, OWNER-UX § 6.2): a gate step has no Verify clause and no rung tag
$gateRe = '\{([^}]* )?gate( [^}]*)?\}'
$noverify = @($open | Where-Object { -not $_.Contains('Verify:') -and $_ -cnotmatch $gateRe } | ForEach-Object { & $idOf $_ })
if ($noverify.Count) { fail 65 "${src}: steps without a 'Verify:' clause: $(($noverify -join ' ') + ' ')" }

# Model ladder: every {rung:...} tag must name a rung on this platform's ladder; untagged steps only warn.
$ladder = 'haiku-low sonnet-medium sonnet-high sonnet-xhigh opus-medium opus-high opus-xhigh fable-high'; $defRung = 'opus-medium'
$mc = Read-ModelsConf ([System.IO.Path]::Combine($script:LOOPSTER_DIR, 'models.conf')) @('LOOPSTER_LADDER', 'LOOPSTER_DEFAULT_RUNG', 'LOOPSTER_OWNER_QUEUE', 'LOOPSTER_PLAN_REVIEW', 'LOOPSTER_PLAN_REVIEW_RUNG', 'LOOPSTER_TESTS_FINAL', 'LOOPSTER_TESTS_FINAL_RUNG', 'LOOPSTER_ADOPT')
if ($mc.Contains('LOOPSTER_LADDER')) { $ladder = $mc['LOOPSTER_LADDER'] }
if ($mc.Contains('LOOPSTER_DEFAULT_RUNG')) { $defRung = $mc['LOOPSTER_DEFAULT_RUNG'] }
if ($mc.Contains('LOOPSTER_OWNER_QUEUE')) { $script:LOOPSTER_OWNER_QUEUE = $mc['LOOPSTER_OWNER_QUEUE'] }
$rungs = @($ladder -split '\s+' | Where-Object { $_ })
$bad = ''
foreach ($l in $open) {
    if ($l -cmatch '\{[^}]*rung:\s*([A-Za-z0-9._:/@+-]+)[^}]*\}') { if ($rungs -cnotcontains $Matches[1]) { $bad += " $($Matches[1])" } }
}
if ($bad) { fail 65 "${src}: rung(s) not on the ladder ($ladder):$bad" }
$untagged = @($open | Where-Object { $_ -cnotmatch '\{[^}]*rung:' -and $_ -cnotmatch $gateRe } | ForEach-Object { & $idOf $_ })
if ($untagged.Count) { [Console]::Error.WriteLine("note: steps without a {rung:$([char]0x2026)} tag run on ${defRung}: $(($untagged -join ' ') + ' ')") }
# Plan checker (kit 4.0, FEATURES § 3): the rules above keep their 3.x messages; plan_lint adds the rest
# (E1 E2 E6 E7 errors exit 65; warnings only print). Untagged steps stay a note (--allow-untagged).
$pl = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'plan_lint.py')
if ((Get-Python).Count -and [System.IO.File]::Exists($pl)) {
    $r = Invoke-Py $pl @('check', $src, '--ladder', $ladder, '--loop-dir', $script:LOOPSTER_DIR, '--allow-untagged')
    if ($r.Out) { [Console]::Error.WriteLine(([string]$r.Out).TrimEnd()) }
    if ($r.Err) { [Console]::Error.WriteLine(([string]$r.Err).TrimEnd()) }
    if ($r.Code -ne 0) { fail 65 "${src}: plan_lint found errors" }
}
# Stage gates (kit 4.7, OWNER-UX § 6.2): a loop older than 4.7 would hand a gate step to a worker session.
if (@($lines | Where-Object { $_ -cmatch '^- \[.\] \*\*S[0-9a-z]+\*\*' -and $_ -cmatch $gateRe }).Count) {
    $kvFile = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'KIT_VERSION')
    $kv = if ([System.IO.File]::Exists($kvFile)) { ([System.IO.File]::ReadAllText($kvFile)).Trim() } else { '' }
    $old = -not [System.IO.File]::Exists([System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'gates.py'))
    if (-not $old -and $kv) {
        $v = $null
        if ([version]::TryParse(($kv -replace '[^0-9.].*$', ''), [ref]$v)) { $old = $v -lt [version]'4.7' }
    }
    if ($old) { fail 65 "${src}: stage gate steps ({gate}) need Loopster kit 4.7 or newer; this project's Loopster has $(if ($kv) { $kv } else { 'an older kit' }). Upgrade Loopster first, or plan without gates." }
}
# The brief (kit 4.2, FEATURES 15.3): brief.py check against the steps file must pass, and its title must name the
# slug; errors install nothing (exit 65, like plan_lint).
if ($brief) {
    if (-not [System.IO.File]::Exists($brief)) { fail 66 "no such file: $brief" }
    $brief = [System.IO.Path]::GetFullPath($brief)
    $bpy = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'brief.py')
    if (-not (Get-Python).Count -or -not [System.IO.File]::Exists($bpy)) { fail 65 "${brief}: --brief needs python3 and loopster/engine/brief.py" }
    $r = Invoke-Py $bpy @('check', $brief, '--steps', $src, '--repo', $script:REPO_ROOT)
    if ($r.Out) { [Console]::Error.WriteLine(([string]$r.Out).TrimEnd()) }
    if ($r.Err) { [Console]::Error.WriteLine(([string]$r.Err).TrimEnd()) }
    if ($r.Code -ne 0) { fail 65 "${brief}: brief check found errors" }
    $bslug = ''
    foreach ($l in (Read-LoopLines $brief)) { if ($l.StartsWith('# Brief:')) { $bslug = $l.Substring(8).Trim(); break } }
    if (-not $check -and $bslug -cne $slug) { fail 65 "${brief}: its title '# Brief: $bslug' does not name the program $slug" }
}
if ($check) { "ok: $src"; exit 0 }

# Stamp the program slug on line 1, and who queued it on line 2 (FEATURES 20.4): LOOPSTER_CONTROLS_ACTOR when valid
# (a web request's audit actor), else the OS user; a source that already has a Queued-by: line keeps it.
$queuedBy = "$env:LOOPSTER_CONTROLS_ACTOR"
if ($queuedBy -cnotmatch '^[A-Za-z0-9_.:@-]{1,64}$') { $queuedBy = [Environment]::UserName }
if ($queuedBy -cnotmatch '^[A-Za-z0-9_.:@-]{1,64}$') { $queuedBy = 'unknown' }
$tmp = [System.IO.Path]::GetTempFileName()
$sb = [System.Text.StringBuilder]::new("<!-- program: $slug -->`n")
if (-not ($lines | Where-Object { $_ -cmatch '^Queued-by:' })) { [void]$sb.Append("Queued-by: $queuedBy`n") }
foreach ($l in $lines) { if ($l -cnotmatch '^<!-- program: .* -->$') { [void]$sb.Append("$l`n") } }
[System.IO.File]::WriteAllText($tmp, $sb.ToString(), $script:Utf8NoBom)
if ($brief) { brief_line_set $tmp "loopster/briefs/$slug.md" }
# Optional plan review (kit 4.0, FEATURES 3.4): LOOPSTER_PLAN_REVIEW=on (models.conf or environment) inserts
# `## T0 - Plan review` with step S000r before the first step, once. off (default) leaves the file as 3.x.
$planReview = if ($mc.Contains('LOOPSTER_PLAN_REVIEW')) { $mc['LOOPSTER_PLAN_REVIEW'] } elseif ($env:LOOPSTER_PLAN_REVIEW) { $env:LOOPSTER_PLAN_REVIEW } else { 'off' }
if ($planReview -ceq 'on') {
    $prRung = if ($mc.Contains('LOOPSTER_PLAN_REVIEW_RUNG')) { $mc['LOOPSTER_PLAN_REVIEW_RUNG'] } elseif ($env:LOOPSTER_PLAN_REVIEW_RUNG) { $env:LOOPSTER_PLAN_REVIEW_RUNG } else { 'opus-high' }
    if ($rungs -cnotcontains $prRung) {
        [Console]::Error.WriteLine("note: LOOPSTER_PLAN_REVIEW_RUNG '$prRung' is not on the ladder; using opus-high"); $prRung = 'opus-high'
    }
    $pr = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'plan_review.py')
    if ((Get-Python).Count -and [System.IO.File]::Exists($pr)) {
        $r = Invoke-Py $pr @('insert', $tmp, '--rung', $prRung)
        if ($r.Out) { [Console]::Error.WriteLine(([string]$r.Out).TrimEnd()) }
        if ($r.Code -ne 0) { [Console]::Error.WriteLine('note: plan review step not inserted (plan_review.py failed)') }
    }
    else { [Console]::Error.WriteLine('note: plan review step not inserted (needs python and loopster/engine/plan_review.py)') }
}
# Scheduled full test (kit 4.7, OWNER-UX 6n.1 item 5): LOOPSTER_TESTS_FINAL=program|build inserts one "Full test"
# step S<n>ft before the docs or release topic (else at the end); build only while no program waits in the queue.
$testsFinal = if ($mc.Contains('LOOPSTER_TESTS_FINAL')) { $mc['LOOPSTER_TESTS_FINAL'] } elseif ($env:LOOPSTER_TESTS_FINAL) { $env:LOOPSTER_TESTS_FINAL } else { 'off' }
if ($testsFinal -ceq 'program' -or $testsFinal -ceq 'build') {
    $ftRung = if ($mc.Contains('LOOPSTER_TESTS_FINAL_RUNG')) { $mc['LOOPSTER_TESTS_FINAL_RUNG'] } elseif ($env:LOOPSTER_TESTS_FINAL_RUNG) { $env:LOOPSTER_TESTS_FINAL_RUNG } else { 'opus-high' }
    if ($rungs -cnotcontains $ftRung) {
        [Console]::Error.WriteLine("note: LOOPSTER_TESTS_FINAL_RUNG '$ftRung' is not on the ladder; using opus-high"); $ftRung = 'opus-high'
    }
    $ft = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'fulltest.py')
    if ((Get-Python).Count -and [System.IO.File]::Exists($ft)) {
        $r = Invoke-Py $ft @('insert', $tmp, '--mode', $testsFinal, '--rung', $ftRung, '--queue-dir', $script:QUEUE_DIR)
        if ($r.Out) { [Console]::Error.WriteLine(([string]$r.Out).TrimEnd()) }
        if ($r.Code -ne 0) { [Console]::Error.WriteLine('note: full test step not inserted (fulltest.py failed)') }
    }
    else { [Console]::Error.WriteLine('note: full test step not inserted (needs python and loopster/engine/fulltest.py)') }
}

Set-Location -LiteralPath $script:REPO_ROOT
[void][System.IO.Directory]::CreateDirectory($script:QUEUE_DIR)
$stamp = [DateTime]::UtcNow.ToString('yyyyMMddHHmmss', [System.Globalization.CultureInfo]::InvariantCulture)
# queue_brief: a queued program's brief waits in loopster/queue/briefs/<slug>.md (keyed by slug, FEATURES 15.1)
function queue_brief {
    if (-not $brief) { return }
    $qd = [System.IO.Path]::Combine($script:QUEUE_DIR, 'briefs'); [void][System.IO.Directory]::CreateDirectory($qd)
    $qb = [System.IO.Path]::Combine($qd, "$slug.md"); Copy-Item -LiteralPath $brief -Destination $qb -Force; brief_snapshot $qb
}
# adopt_work <program file>: what adoption would do at its start (adopt.py plan, FEATURES 22.1), else ''.
# LOOPSTER_ADOPT=off, no python or no adopt.py: '', without a Python call.
function adopt_work {
    param([string]$File)
    $on = if ($mc.Contains('LOOPSTER_ADOPT')) { $mc['LOOPSTER_ADOPT'] } elseif ($env:LOOPSTER_ADOPT) { $env:LOOPSTER_ADOPT } else { 'on' }
    $eng = [System.IO.Path]::Combine($script:LOOPSTER_DIR, 'engine', 'adopt.py')
    if ($on -ceq 'off' -or -not (Get-Python).Count -or -not [System.IO.File]::Exists($eng)) { return '' }
    $r = Invoke-Py $eng @('plan', '--repo', $script:REPO_ROOT, '--program-file', $File)
    foreach ($l in ("$($r.Out)" -split "`n")) {
        if ($l -cmatch '^knowledge: needed ') { return 'knowledge files first' }
        if ($l -cmatch '^brief: needed ') { return 'brief step S000b' }
    }
    return ''
}
if ([System.IO.File]::Exists($script:TASKS_FILE) -and (unchecked_in $script:TASKS_FILE) -gt 0) {
    $dest = [System.IO.Path]::Combine($script:QUEUE_DIR, "$stamp-$slug.md")
    queue_brief
    [System.IO.File]::Move($tmp, $dest, $true)
    loop_log "queued program $slug ($(unchecked_in $dest) steps) behind $(program_slug $script:TASKS_FILE)"
    $others = @(Get-ChildItem -LiteralPath $script:QUEUE_DIR -Filter '*.md' -File).Count - 1
    "queued: $dest (starts after $(program_slug $script:TASKS_FILE) and $others other queued program(s))"
}
elseif (loop_runner_active) {
    # A runner is between programs; let it promote from the queue to avoid racing its commits.
    $dest = [System.IO.Path]::Combine($script:QUEUE_DIR, "$stamp-$slug.md")
    queue_brief
    [System.IO.File]::Move($tmp, $dest, $true)
    "queued: $dest (the running Loopster picks it up next)"
}
elseif (($adoptWhy = adopt_work $tmp)) {
    # kit 4.10 (FEATURES 22.1): adoption will change this program, so only the runner installs it
    $dest = [System.IO.Path]::Combine($script:QUEUE_DIR, "$stamp-$slug.md")
    queue_brief
    [System.IO.File]::Move($tmp, $dest, $true)
    "queued: $dest (Loopster adopts it when the runner starts it: $adoptWhy)"
}
else {
    archive_active_program
    $ok = $false
    try { $ok = install_program $tmp $brief } catch { $ok = $false }
    Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
    if (-not $ok) { fail 1 'could not install program' }
    "installed as loopster/TASKS.md ($(unchecked_in $script:TASKS_FILE) steps)"
}

if ($start -and (stop_requested)) { 'stop flag set: run loopster/start.ps1 to resume'; exit 0 }
if ($start) {
    & ([System.IO.Path]::Combine($script:LOOPSTER_DIR, 'start.ps1'))
    exit $LASTEXITCODE
}
exit 0
