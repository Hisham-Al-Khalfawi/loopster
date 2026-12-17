#!/usr/bin/env bash
# Self-test of the loop kit with a stand-in for `claude` (no model calls, nothing outside a temp dir).
#
#   ~/.claude/loop-kit/selftest.sh [options]   prints PASS/FAIL per check, exit 0 only when all pass
#
#   --list                 the sections, one per line, with what they cover
#   --only <s>[,<s>...]    run only these sections
#   --skip <s>[,<s>...]    run every section except these
#   --jobs N|auto          run N sections at once (default 1; auto = the CPU count, at most 4)
#   --changed [<range>]    only the sections the changed files touch, from selftest.map (path pattern ->
#                          sections; a path the map does not know -> every section). Without a range: the
#                          working tree and untracked files against HEAD; with one: git diff --name-only <range>.
#
# Every section runs in its own process with its own temp dir, fixtures and free ports, so it can run alone and
# sections can run in parallel; whatever the options, a section runs the same checks. Each section's output is
# printed when it ends, with its time; the last line is "selftest: ALL PASS" or "selftest: <n> FAILED".
set -u
KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ST_SELF="$KIT/$(basename "${BASH_SOURCE[0]}")"
SECTIONS="install runner escalation lean sandbox metrics watchdog autostart migrate resume faults blocked skipahead owneraction needs signin health pitfalls guard guardpit tests gates brief stuck status markers status-data texts web controls kill fullcap upgrade policy web-server config verification parallel agents billing vendors providers notify schedule tokens adopt heavy fit"

st_desc() {
  case "$1" in
    install) echo 'install, controls.py and KIT_VERSION, new_program, queue, archive, push guard, platform segregation (1, 1b, 2, 4)' ;;
    runner) echo 'one runner per repo, LOOPSTER_BLOCKED, stuck, time limits, stop flag, detach, usage-limit wait (3, 3a-3c)' ;;
    escalation) echo 'model ladder, metrics, escalation, Fable fallback, turn budget, rung trials (5, 5a, 5a2*)' ;;
    lean) echo 'lean worker keys, MCP allow-list, lean_settings.py (5a3-5a5)' ;;
    sandbox) echo 'sandboxed workers in runner.sh (5a6)' ;;
    metrics) echo 'worker stream, metrics, calibration, rung trial tables (5b, 5c)' ;;
    watchdog) echo 'watchdog.sh starts the runner only when needed (3d)' ;;
    autostart) echo "autostart.sh manages only this repo's crontab lines (3e)" ;;
    migrate) echo "install.sh moves a 4.x platform's loop/ to loopster/ (RENAME.md 6.1)" ;;  # names: old
    resume) echo 'resume of an interrupted attempt (3f)' ;;
    faults) echo 'environment faults (3g)' ;;
    blocked) echo 'block clock, parking, skip ahead, return and waiting on blocked in runner.sh (4.2 S009-S010)' ;;
    skipahead) echo 'skip-ahead integration on a 6-step program: diamond, independent branch (4.2 S012)' ;;
    owneraction) echo 'owner-action faults: Kind: owner sets a step aside at once, later steps run, the loop holds and probes, the step returns (4.7 S005)' ;;
    needs) echo 'step prerequisites: an unmet needs: blocks the step before any session, later steps run, the needs check brings it back (4.7 S006)' ;;
    tests) echo 'tests level: the runner passes each step its level (tag, review step, LOOPSTER_TESTS) in one prompt line and LOOPSTER_TESTS_LEVEL (4.7 S008); LOOPSTER_TESTS_FINAL full test step from new_program (4.7 S008b)' ;;
    health) echo 'runner marker: an asked-for stop leaves no alert, a killed or signalled runner leaves one, the next start reports and clears it (4.11 S011)' ;;
    signin) echo 'daily Claude Code sign-in expiry check: log line, committed owner-queue line, signin_expiring event, once a day (4.7 S007)' ;;
    pitfalls) echo 'learned pitfalls in the runner: the miner after each attempt, pitfall learned: and its commit, LOOPSTER_PITFALLS=off, a dirty facts.md (4.7 S016)' ;;
    guard) echo 'in-session loop guard in the runner: both hooks in the worker settings (normal, lean), LOOPSTER_GUARD=0 = 4.6, a looping worker: one redirect, log line, event, metrics fields, retry prompt line (4.7 S017)' ;;
    guardpit) echo 'learned pitfalls and the loop guard end to end: a looping worker (one redirect, looping in loop-kit problems and the web), LOOPSTER_GUARD_STOP=on ends it and escalates, three attempts learn a pitfall and a fourth drops it, a red-green cycle fires nothing, no transcript text stored (4.7 S019)' ;;
    gates) echo 'stage gates in the bash runner: wait-then-default, wait, continue; new_program refuses gates on a loop older than 4.7 (4.7 S002)' ;;
    brief) echo 'program briefs: new_program --brief, stale check, prompt and environment, metrics, promotion, archive; knowledge pointers, LOOPSTER_KNOWLEDGE (4.2 S030, S037)' ;;
    stuck) echo 'stuck steps, diagnose, defer (3h)' ;;
    status) echo 'start.sh --status and status.py facts (3i)' ;;
    markers) echo 'runner-commit marker, tick detection (3j, 3k, 3k2)' ;;
    status-data) echo 'status data, Markdown table, step names (3l-3o)' ;;
    texts) echo 'turn budget hook, planner, hygiene and Defect texts, review diff base (3p-3t)' ;;
    web) echo 'web dashboard: unit tests and a real server (3u)' ;;
    controls) echo 'runner reads the controls, owner holds, model policy, budget guards (3.7a-3.7d)' ;;
    kill) echo 'attempt watchdog: kill now / after the step (3.7e)' ;;
    fullcap) echo 'full-test time limit: LOOPSTER_FULL_TEST_TIMEOUT is the safety cap of a full-test attempt (4.12.1 S002)' ;;
    upgrade) echo 'upgrade at a step or program boundary (3.7f)' ;;
    policy) echo 'machine policy and worker slots (3.7g)' ;;
    web-server) echo 'server.py server integration against fixture roots (6)' ;;
    config) echo 'kit 4.0 machine config: parsed, never run; setup --dry-run (5 config)' ;;
    verification) echo 'runner verification: Verify: commands, [~] and steps ticked by another worker (5b verify)' ;;
    parallel) echo 'parallel steps in worktrees: dispatch, handoff records, per-worker caps (5c parallel)' ;;
    agents) echo 'other agents as rungs: mixed ladder, LOOPSTER_LIMIT_FALLBACK while Claude waits (5d agents)' ;;
    vendors) echo 'vendor-neutral mapping in the runner: tier tags, step keys, LOOPSTER_VENDOR_POLICY, the usage-limit chain, the 4.7 golden run (4.8 S022)' ;;
    providers) echo 'provider-neutral data end to end: fake Claude, Codex, Gemini and Qwen CLIs, costs, people, no key value anywhere (4.8 providers)' ;;
    notify) echo 'notification hooks: asynchronous emit, events, LOOPSTER_NOTIFY=off makes no call (5e notify)' ;;
    schedule) echo 'scheduled controls in the runner: after-step rules, time rules in a wait (5f schedule)' ;;
    tokens) echo 'token CLI: create, list, revoke; a revoked token refused by a test server (5h tokens)' ;;
    heavy) echo 'heavy.sh, the gate for big jobs: output and exit codes, waiting for room, solo turns, nested calls, worktrees, without Python, own scope (4.13 S005)' ;;
    fit) echo 'as many steps at once as fit on this computer: 12, 3, 1; figures that change; policy, disk, killed runner; a chain in auto (4.13 S006)' ;;
    adopt) echo 'adopting older projects: knowledge bootstrap first, brief step S000b, new_program queues for adoption, LOOPSTER_ADOPT=off (4.10 S005)' ;;
  esac
}
st_die() { echo "selftest: $*" >&2; exit 64; }
st_has() { case " $SECTIONS " in *" $1 "*) return 0 ;; esac; return 1; }
st_split() { echo "$1" | tr ',' ' '; }
st_check_names() { local s; for s in $(st_split "$1"); do st_has "$s" || st_die "unknown section '$s' (see --list)"; done; }
st_in() { case " $2 " in *" $1 "*) return 0 ;; esac; return 1; }   # <word> <list>
st_cpus() { getconf _NPROCESSORS_ONLN 2>/dev/null || nproc 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || echo 1; }

# The sections the changed files touch (selftest.map), in the canonical order; every section when the kit is not
# in a git work tree, the map is missing, or a changed path matches no pattern.
st_changed() { # <git range or ''>
  local map="$KIT/selftest.map" root files f pat secs hit sel="" s
  root="$(git -C "$KIT" rev-parse --show-toplevel 2>/dev/null)" || root=""
  if [ -z "$root" ] || [ ! -f "$map" ]; then
    echo "selftest: --changed needs the kit source in a git work tree and selftest.map; running every section" >&2
    echo "$SECTIONS"; return 0
  fi
  if [ -n "$1" ]; then
    files="$(git -C "$root" diff --name-only "$1" --)" || st_die "--changed: bad git range '$1'"
  else
    files="$(git -C "$root" diff --name-only HEAD -- 2>/dev/null; git -C "$root" ls-files --others --exclude-standard 2>/dev/null)"
  fi
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    hit=""
    while read -r pat secs _; do
      case "$pat" in ''|'#'*) continue ;; esac
      # shellcheck disable=SC2254
      case "$f" in $pat) hit="${secs:-all}"; break ;; esac
    done <"$map"
    [ -n "$hit" ] || { echo "selftest: --changed: $f is not in selftest.map; running every section" >&2; hit=all; }
    [ "$hit" = all ] && { echo "$SECTIONS"; return 0; }
    [ "$hit" = - ] && continue
    for s in $(st_split "$hit"); do st_has "$s" || st_die "selftest.map: unknown section '$s'"; st_in "$s" "$sel" || sel="$sel $s"; done
  done <<ST_FILES
$files
ST_FILES
  for s in $SECTIONS; do st_in "$s" "$sel" && printf '%s ' "$s"; done; echo
}

ST_OUT=""; ST_PIDS=""
st_cleanup() { local p; for p in $ST_PIDS; do kill "$p" 2>/dev/null; done; [ -z "$ST_OUT" ] || rm -rf "$ST_OUT"; }
st_without() { local w="$1" x; shift; for x in "$@"; do [ "$x" = "$w" ] || printf '%s ' "$x"; done; }
st_words() { echo $#; }

# Run the sections, at most <jobs> at once, each in its own process (`selftest.sh --section <name>`).
st_run() { # <jobs> <section>...
  local jobs="$1"; shift
  local pending="$*" running="" s rc np nf secs fails=0 passes=0 t0 times=""
  ST_OUT="$(mktemp -d "${TMPDIR:-/tmp}/loopkit-selftest-run.XXXXXX")"
  trap st_cleanup EXIT; trap 'exit 130' INT TERM
  t0=$(date +%s)
  echo "selftest: $# section(s), $jobs at a time: $*"
  while [ -n "${pending// /}${running// /}" ]; do
    while [ -n "${pending// /}" ] && [ "$(st_words $running)" -lt "$jobs" ]; do
      set -- $pending; s="$1"; shift; pending="$*"
      date +%s >"$ST_OUT/$s.t0"
      ( bash "$ST_SELF" --section "$s" >"$ST_OUT/$s.out" 2>&1 </dev/null; echo "$?" >"$ST_OUT/$s.rc.t"
        date +%s >"$ST_OUT/$s.t1"; mv "$ST_OUT/$s.rc.t" "$ST_OUT/$s.rc" ) &
      ST_PIDS="$ST_PIDS $!"; running="$running $s"
    done
    for s in $running; do
      [ -f "$ST_OUT/$s.rc" ] || continue
      running="$(st_without "$s" $running)"
      rc="$(cat "$ST_OUT/$s.rc")"; secs=$(( $(cat "$ST_OUT/$s.t1") - $(cat "$ST_OUT/$s.t0") ))
      np="$(grep -c '^PASS  ' "$ST_OUT/$s.out")"; nf="$(grep -c '^FAIL  ' "$ST_OUT/$s.out")"
      echo "== section $s"
      grep -v '^#section-end ' "$ST_OUT/$s.out"
      if ! grep -q "^#section-end $s " "$ST_OUT/$s.out"; then
        echo "FAIL  section $s ended early (exit code $rc) before its last check"; nf=$((nf + 1))
      fi
      echo "== section $s: $np passed, $nf failed, ${secs}s"
      passes=$((passes + np)); fails=$((fails + nf))
      printf '%s\n' "$s ${secs}s" >>"$ST_OUT/times"
    done
    [ -z "${running// /}" ] || sleep 0.2
  done
  for s in $SECTIONS; do times="$times$(grep "^$s " "$ST_OUT/times" 2>/dev/null | sed 's/^/ /;s/ \([0-9]*s\)$/=\1/')"; done
  echo
  echo "selftest: section times:$times"
  echo "selftest: $passes checks passed, $fails failed, $(( $(date +%s) - t0 ))s with $jobs at a time"
  if [ "$fails" -eq 0 ]; then echo "selftest: ALL PASS"; else echo "selftest: $fails FAILED"; fi
  [ "$fails" -le 255 ] || fails=255
  exit "$fails"
}

st_main() {
  local only="" skip="" jobs=1 changed=0 range="" sel="" s
  while [ $# -gt 0 ]; do
    case "$1" in
      --list) for s in $SECTIONS; do printf '%-13s %s\n' "$s" "$(st_desc "$s")"; done; exit 0 ;;
      --only|--skip) [ $# -ge 2 ] || st_die "$1 needs a section list (see --list)"; st_check_names "$2"
        if [ "$1" = --only ]; then only="$only $(st_split "$2")"; else skip="$skip $(st_split "$2")"; fi; shift 2 ;;
      --only=*) st_check_names "${1#*=}"; only="$only $(st_split "${1#*=}")"; shift ;;
      --skip=*) st_check_names "${1#*=}"; skip="$skip $(st_split "${1#*=}")"; shift ;;
      --jobs) [ $# -ge 2 ] || st_die "--jobs needs N or auto"; jobs="$2"; shift 2 ;;
      --jobs=*) jobs="${1#*=}"; shift ;;
      --changed) changed=1; if [ $# -ge 2 ] && [ "${2#-}" = "$2" ]; then range="$2"; shift; fi; shift ;;
      --changed=*) changed=1; range="${1#*=}"; shift ;;
      -h|--help) sed -n '2,15p' "$ST_SELF" | sed 's/^# \{0,1\}//'; exit 0 ;;
      *) st_die "unknown option '$1' (see --help)" ;;
    esac
  done
  case "$jobs" in
    auto) jobs="$(st_cpus)"; case "$jobs" in ''|*[!0-9]*|0) jobs=1 ;; esac; [ "$jobs" -le 4 ] || jobs=4 ;;
    ''|*[!0-9]*|0) st_die "--jobs needs a positive number or auto" ;;
  esac
  local base="$SECTIONS"
  if [ "$changed" = 1 ]; then base="$(st_changed "$range")"; echo "selftest: --changed selects: ${base:-no section}"; fi
  for s in $base; do
    if [ -n "${only// /}" ] && ! st_in "$s" "$only"; then continue; fi
    st_in "$s" "$skip" && continue
    sel="$sel $s"
  done
  if [ -z "${sel// /}" ]; then echo "selftest: no section selected"; echo "selftest: ALL PASS"; exit 0; fi
  st_run "$jobs" $sel
}

if [ "${1:-}" = --section ]; then
  SECTION="${2:-}"; st_has "$SECTION" || { echo "selftest: unknown section '$SECTION'" >&2; exit 64; }
else
  st_main "$@"
fi
# ---- one section, in this process (the driver above starts one process per section) ----
# Physical path (pwd -P): on macOS $TMPDIR lives under /var, a symlink to /private/var, and git and the kit
# print the resolved path, so checks that compare with $PWD or $T would differ.
T="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/loopkit-selftest.XXXXXX")" && pwd -P)"
fails=0
pass() { echo "PASS  $*"; }
fail() { echo "FAIL  $*"; fails=$((fails + 1)); }
check() { local name="$1"; shift; if "$@" >/dev/null 2>&1; then pass "$name"; else fail "$name"; fi; }
# show <file>...: the last 25 lines of each file, indented (a diagnostic after a failed check; CI has no other view)
show() { local f; for f in "$@"; do echo "    --- $f (last 25 lines)"; tail -n 25 "$f" 2>&1 | sed 's/^/    /'; done; }
cleanup() { pkill -f "$T/" >/dev/null 2>&1 || true; rm -rf "$T"; }
trap cleanup EXIT

# Stand-in worker: records whether push works, ticks the first step, commits, prints the marker.
mkdir -p "$T/bin"
cat >"$T/bin/fake-claude" <<'EOF'
#!/usr/bin/env bash
git push origin HEAD >/dev/null 2>&1; echo "push_rc=$?" >>"$FAKE_LOG"
[ -n "${FAKE_SLEEP:-}" ] && sleep "$FAKE_SLEEP"
awk 'BEGIN{d=0} !d && /^- \[ \]/ {sub(/^- \[ \]/,"- [x]"); d=1} {print}' loopster/TASKS.md >loopster/TASKS.md.t && mv loopster/TASKS.md.t loopster/TASKS.md
git add loopster/TASKS.md && git commit -qm step
if grep -q '^- \[ \]' loopster/TASKS.md; then echo STEP_DONE; else echo ALL_TASKS_COMPLETE; fi
EOF
chmod +x "$T/bin/fake-claude"
export LOOPSTER_CLAUDE_BIN="$T/bin/fake-claude" FAKE_LOG="$T/fake.log" PAUSE_SECONDS=0
# A loop worker running this self-test has the runner's worker keys in its environment: never inherit them.
unset LOOPSTER_TURN_BUDGET LOOPSTER_MAX_CONTINUES LOOPSTER_TURN_STATE LOOPSTER_STEP_ID LOOPSTER_WORKER_LEAN LOOPSTER_WORKER_MCP LOOPSTER_WORKER_CLAUDEAI LOOPSTER_WORKER_MEMORY LOOPSTER_WORKER_HOOKS LOOPSTER_WORKER_PLUGINS_DROP
# … nor the watchdog's flag (a runner the watchdog started passed it on before 4.12 S015a; start.sh then never clears
# the stop flag), nor the old LOOP_* names, which lib.sh would map back to the new ones
unset LOOPSTER_FROM_WATCHDOG LOOP_FROM_WATCHDOG LOOP_TURN_BUDGET LOOP_MAX_CONTINUES LOOP_TURN_STATE LOOP_STEP_ID
# Nor the Claude Code session keys (a lean worker has CLAUDE_CODE_DISABLE_AUTO_MEMORY=1), as selftest.ps1 strips them.
for _k in $(compgen -e | grep '^CLAUDE_CODE_'); do unset "$_k"; done; unset _k
# Nor any old LOOP_* name: lib.sh would read it as its LOOPSTER_* name (RENAME.md § 5).  names: old
for _k in $(compgen -e | grep '^LOOP_'); do unset "$_k"; done; unset _k  # names: old
# --status reads the crontab: never the real one (3e and later use a stand-in).
export LOOPSTER_CRONTAB_BIN="$T/no-crontab"
# Every 3.7 runner reads the machine policy (CONTROLS § 5): never the real ~/.claude/loop-kit/policy.json or slots.
export LOOPSTER_POLICY="$T/no-policy.json"
# Kit 4.0 machine config (GENERALIZE § 2): never the real <kit home>/config.env.
export LOOPSTER_CONFIG="$T/no-config.env"
# Kit 4.7 (OWNER-UX § 6d.3): no daily sign-in check against the stand-in claude (section signin turns it on).
export SIGNIN_CHECK=0
# Kit 4.10 (FEATURES § 22): adoption off, so every section keeps its 4.9 programs and log; section adopt turns it on.
export LOOPSTER_ADOPT=off
# Kit 4.13 (CAPACITY.md § 8): a register of its own and a large made-up computer, so a busy machine changes no result
# and no job lands in the real register. cap_use <cpus> <load> <total MB> <free MB> makes up another one.
export LOOPSTER_CAPACITY_DIR="$T/capacity" LOOPSTER_CAPACITY_FIGURES="$T/figures.json"
unset LOOPSTER_HEAVY_JOB
cap_use() { printf '{"cpus": %s, "load1": %s, "mem_total_mb": %s, "mem_free_mb": %s}\n' "$@" >"$T/figures.json.t" && mv -f "$T/figures.json.t" "$T/figures.json"; }
cap_use 32 3.0 131072 110000

# Each repo pushes to a local bare remote, so a push WOULD succeed unless the runner blocks it.
newrepo() { mkdir -p "$1" && git init -q --bare "$1.remote.git" && (cd "$1" && git init -q && git config user.email selftest@example.invalid \
  && git config user.name selftest && git remote add origin "$1.remote.git" && echo x >f && git add f && git commit -qm init); }
program() { printf '# Loop tasks — %s\n\n## Context loading\n- none\n\n## T1 — test\n\n- [ ] **S001** one. Verify: true\n- [ ] **S002** two. Verify: true\n' "$1" >"$T/$1.md"; }


# ---- fixtures and helpers shared by several sections (each section process builds its own) ----
# Stand-in tmux (no server): new-session runs its command detached, every other call fails.
# Every start.sh test uses it, so no test ever starts a session on the real tmux server.
mkdir -p "$T/tmuxbin"
cat >"$T/tmuxbin/tmux" <<'EOF'
#!/usr/bin/env bash
[ "${1:-}" = new-session ] || exit 1
shift; dir=.
while [ $# -gt 1 ]; do case "$1" in -c) dir="$2"; shift 2 ;; -s|-t) shift 2 ;; *) shift ;; esac; done
cd "$dir" || exit 1
nohup bash -c "$1" </dev/null >/dev/null 2>&1 &
EOF
chmod +x "$T/tmuxbin/tmux"
# JSON stand-in: logs its arguments, ticks the first step, commits, prints what `claude -p --output-format
# stream-json --verbose` prints: an init event, assistant/user events (one message in two events), the result.
cat >"$T/bin/json-claude" <<'EOF'
#!/usr/bin/env bash
echo "ARGS: ${*:3}" >>"$FAKE_ARGS"
printf '{"type":"system","subtype":"init","session_id":"sess-%s","model":"m-main"}\n' "$$"
printf '{"type":"assistant","message":{"id":"msg_a%s","model":"m-main","content":[{"type":"text","text":"STEP_DONE"}],"usage":{"input_tokens":10,"output_tokens":1,"cache_creation_input_tokens":30,"cache_read_input_tokens":40}},"parent_tool_use_id":null}\n' "$$"
printf '{"type":"assistant","message":{"id":"msg_a%s","model":"m-main","content":[{"type":"tool_use","id":"tu1","name":"Bash","input":{}}],"usage":{"input_tokens":10,"output_tokens":20,"cache_creation_input_tokens":30,"cache_read_input_tokens":40}},"parent_tool_use_id":null}\n' "$$"
printf '{"type":"user","message":{"role":"user","content":[{"type":"tool_result","tool_use_id":"tu1","content":"You have hit your usage limit"}]},"parent_tool_use_id":null}\n'
awk 'BEGIN{d=0} !d && /^- \[ \]/ {sub(/^- \[ \]/,"- [x]"); d=1} {print}' loopster/TASKS.md >loopster/TASKS.md.t && mv loopster/TASKS.md.t loopster/TASKS.md
git add loopster/TASKS.md && git commit -qm step
if grep -q '^- \[ \]' loopster/TASKS.md; then m=STEP_DONE; else m=ALL_TASKS_COMPLETE; fi
printf '{"type":"assistant","message":{"id":"msg_b%s","model":"m-sub","content":[],"usage":{"input_tokens":1,"output_tokens":2,"cache_creation_input_tokens":4,"cache_read_input_tokens":3}},"parent_tool_use_id":"tu1"}\n' "$$"
printf '{"type":"result","subtype":"success","is_error":false,"num_turns":3,"result":"did it\\n%s","session_id":"sess-%s","total_cost_usd":0.5,"usage":{"input_tokens":10,"output_tokens":20,"cache_creation_input_tokens":30,"cache_read_input_tokens":40},"modelUsage":{"m-main":{"inputTokens":10,"outputTokens":20,"cacheReadInputTokens":40,"cacheCreationInputTokens":30,"costUSD":0.4},"m-sub":{"inputTokens":1,"outputTokens":2,"cacheReadInputTokens":3,"cacheCreationInputTokens":4,"costUSD":0.1}}}\n' "$m" "$$"
EOF
chmod +x "$T/bin/json-claude"
mkdir -p "$T/cronbin"
cat >"$T/cronbin/crontab" <<'EOF'
#!/usr/bin/env bash
[ -n "${FAKE_CRONTAB:-}" ] || { echo "stand-in crontab: FAKE_CRONTAB unset" >&2; exit 1; }
case "${1:-}" in
  -l) [ -f "$FAKE_CRONTAB" ] || { echo "no crontab for selftest" >&2; exit 1; }; cat "$FAKE_CRONTAB" ;;
  -) cat >"$FAKE_CRONTAB" ;;
  *) cat "$1" >"$FAKE_CRONTAB" ;;
esac
EOF
chmod +x "$T/cronbin/crontab"
# Stand-in: never ticks $FAKE_NEVER (with FAKE_HEALS=1: only until its dx step is ticked; FAKE_MARK is
# printed on each failure; FAKE_WAITING=1 commits a WAITING entry instead); ticks every other step; a
# diagnose step <id>dx also adds "  - Dependents: $FAKE_DEPS" under <id>. Logs "<step> <args>".
cat >"$T/bin/never-claude" <<'EOF'
#!/usr/bin/env bash
id="$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')"
echo "$id ${*:3}" >>"$FAKE_ARGS"
if [ "$id" = "$FAKE_NEVER" ] && ! { [ -n "${FAKE_HEALS:-}" ] && grep -q "^- \[x\] \*\*${id}dx\*\*" loopster/TASKS.md; }; then
  if [ -n "${FAKE_WAITING:-}" ]; then
    printf '\n### %s — WAITING — now\n- Did: started a job\n' "$id" >>loopster/PROGRESS.md
    git add loopster/PROGRESS.md && git commit -qm "handoff $id" -- loopster/PROGRESS.md
  fi
  [ -n "${FAKE_MARK:-}" ] && echo "$FAKE_MARK"
  echo "STEP_INCOMPLETE $id"; exit 0
fi
awk -v id="$id" -v deps="${FAKE_DEPS:-none}" '
  !d && index($0, "- [ ] **" id "**") == 1 { sub(/^- \[ \]/, "- [x]"); print; d = 1; if (id ~ /dx$/) dx = substr(id, 1, length(id) - 2); next }
  dx != "" && index($0, "- [ ] **" dx "**") == 1 { print; print "  - Dependents: " deps; dx = ""; next }
  { print }' loopster/TASKS.md >loopster/TASKS.md.t && mv loopster/TASKS.md.t loopster/TASKS.md
git add loopster/TASKS.md && git commit -qm "step $id" -- loopster/TASKS.md
echo "STEP_DONE $id"
EOF
chmod +x "$T/bin/never-claude"
has() { local f="$1" l; shift; for l in "$@"; do grep -qxF -- "$l" "$f" || return 1; done; }
js() { python3 -c "import json,sys; d=json.load(open('$T/st.json')); sys.exit(0 if ($1) else 1)"; }
ovrepo() { newrepo "$1"; "$KIT/install.sh" "$1" >/dev/null 2>&1; (cd "$1" && sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md); }
waitfor() { local n=$(( $1 * 5 )); shift; while [ "$n" -gt 0 ]; do "$@" && return 0; sleep 0.2; n=$((n - 1)); done; return 1; }
kcur() { sed -n "s/^$1=//p" loopster/.state/current 2>/dev/null | tail -n 1; }
okill() { printf 'program=%s\nstep=%s\nstarted=%s\nmode=%s\nby=selftest\nt=%s\n' "$(kcur program)" "$(kcur step)" "${2:-$(kcur started)}" "$1" "$(date +%s)" >loopster/.state/owner_kill.tmp && mv -f loopster/.state/owner_kill.tmp loopster/.state/owner_kill; }
# Lean worker fixtures (5a3; the sandbox section reuses them): lean-claude, a fixture HOME, project settings, lean_run.
lean_fixtures() {
cat >"$T/bin/lean-claude" <<'EOF'
#!/usr/bin/env bash
if [ "$1" = plugin ]; then echo x >>"$FAKE_PLIST"; echo '[{"id":"cc-plugin-extra@builtin","enabled":true},{"id":"alpha@mk","enabled":true}]'; exit 0; fi
n=$(( $(cat "$FAKE_N" 2>/dev/null || echo 0) + 1 )); echo $n >"$FAKE_N"
printf '<%s>' "${@:3}" >>"$FAKE_ARGS"; echo >>"$FAKE_ARGS"
[ "$n" -le "${FAKE_SBX_FAILS:-0}" ] && { echo "Error: sandbox required but unavailable: sandbox is enabled but dependencies are missing: bubblewrap (bwrap) not installed" >&2; echo "Refusing to start without a working sandbox (see sandbox.failIfUnavailable)." >&2; exit 1; }
echo "memory=${CLAUDE_CODE_DISABLE_AUTO_MEMORY-unset} budget=${LOOPSTER_TURN_BUDGET-unset}" >>"$FAKE_ENV"
prev=""; for a in "$@"; do [ "$prev" = --settings ] && cp "$a" "$FAKE_SET.$n"; [ "$prev" = --mcp-config ] && cp "$a" "$FAKE_SET.mcp.$n"; prev="$a"; done
FAKE_ARGS=/dev/null exec "$JSON_CLAUDE" "$@"
EOF
chmod +x "$T/bin/lean-claude"
LH="$T/leanhome"; mkdir -p "$LH/.claude" .claude
printf '{"hooks":{"SessionStart":[{"hooks":[{"type":"command","command":"user-hook.sh"}]}]},"env":{"FOO":"bar"},"statusLine":{"type":"command","command":"sl.sh"},"enabledPlugins":{"alpha@mk":true,"beta@mk2":true},"permissions":{"allow":["Bash(ls)"]}}\n' >"$LH/.claude/settings.json"
printf '{"permissions":{"allow":["Bash(git status)"]},"hooks":{"Stop":[{"hooks":[{"type":"command","command":"proj-hook.sh"}]}]}}\n' >.claude/settings.json
git add .claude/settings.json && git commit -qm 'project settings' -- .claude/settings.json
lean_run() { # <program> <steps> <log copy> [env …]: run a program of <steps> sonnet-high steps with lean-claude and HOME=$LH
  { printf '# Loop tasks — %s\n\n## Context loading\n- none\n\n## T1\n\n' "$1"; for i in $(seq 1 "$2"); do printf -- '- [ ] **S00%s** {rung:sonnet-high} Step. Verify: true\n' "$i"; done; } >"$T/$1.md"
  loopster/new_program.sh "$1" "$T/$1.md" --no-start >/dev/null 2>&1
  : >"$FAKE_ARGS"; : >"$FAKE_ENV"; : >"$FAKE_PLIST"; rm -f "$T/lean.n" "$FAKE_SET".*; local n0; n0="$(wc -l <loopster/loopster.log)"
  env "${@:4}" HOME="$LH" LOOPSTER_CLAUDE_BIN="$T/bin/lean-claude" JSON_CLAUDE="$T/bin/json-claude" FAKE_N="$T/lean.n" loopster/runner.sh >/dev/null 2>&1; rc=$?
  tail -n +$((n0 + 1)) loopster/loopster.log >"$3"
}
export FAKE_SET="$T/lean.set" FAKE_PLIST="$T/lean.plist"
}

# ---- per-section setup ----
# An installed repository in $T/a/app as the working directory: in the one long script of 3.x most checks started
# there, and several end with `cd "$T/a/app"`.
base_repo() { newrepo "$T/a/app" && "$KIT/install.sh" "$T/a/app" >/dev/null 2>&1; cd "$T/a/app" || exit 1; }
# The repository of the kit 2.0 checks (5) and the sections that ran in it: project specifics filled in, no S000.
c_repo() { newrepo "$T/c/app"; "$KIT/install.sh" "$T/c/app" >/dev/null 2>&1; cd "$T/c/app" || exit 1
  sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md; }
# The exported environment a section starts with: what the sections before it in the one long script of 3.x had
# exported or unset by then, so a section run alone sees what it saw there. <level>: 1 after 5a (FAKE_ARGS, FAKE_ENV),
# 2 after 5a3, 3 after 3e (no LOOPSTER_CRONTAB_BIN), 4 after 3f, 5 after 3g, 6 after 3i (stand-in crontab).
section_env() {
  [ "$1" -ge 1 ] && export FAKE_ARGS="$T/args.log" FAKE_ENV="$T/tb.env"
  [ "$1" -ge 2 ] && export FAKE_SET="$T/lean.set" FAKE_PLIST="$T/lean.plist"
  [ "$1" -ge 3 ] && unset LOOPSTER_CRONTAB_BIN
  [ "$1" -ge 4 ] && export FAKE_N="$T/rs.n" FAKE_PIDS="$T/rs.pids" FAKE_OVERLAP="$T/rs.overlap" FAKE_NOTE="$T/rs.note"
  [ "$1" -ge 5 ] && export FAKE_CLAUDE="$T/bin/fake-claude"
  [ "$1" -ge 6 ] && export LOOPSTER_CRONTAB_BIN="$T/cronbin/crontab" FAKE_CRONTAB="$T/st-crontab.txt"
  return 0
}
st_section() { # <name>: run one section, then print the end marker the driver looks for
  "sec_$(echo "$1" | tr - _)"
  cd / || true
  echo "#section-end $1 $fails"
  [ "$fails" -le 255 ] || fails=255
  exit "$fails"
}

# ==== section install: install, controls.py and KIT_VERSION, new_program, queue, archive, push guard, platform segregation (1, 1b, 2, 4)
sec_install() {
# 1. install refuses a non-repo, installs into a repo, is idempotent
mkdir -p "$T/nogit"
check "install refuses a directory that is not a git repo" bash -c "! '$KIT/install.sh' '$T/nogit'"
newrepo "$T/a/app"
check "install into a repo" "$KIT/install.sh" "$T/a/app"
check "install is idempotent" bash -c "'$KIT/install.sh' '$T/a/app' | grep -q 'already up to date'"
check "rules start with project specifics pending" grep -q PROJECT-SPECIFICS-PENDING "$T/a/app/loopster/RULES.md"

# 1b. kit 3.7 core (CONTROLS § 1.7): controls.py and KIT_VERSION are installed and committed; the queue
# folders and loopster/.state/ are ignored; start.sh --controls lists the keys, none set by env or overlay.
kv="$(cat "$KIT/VERSION" 2>/dev/null || cat "$KIT/../VERSION")"
check "install ships controls.py and KIT_VERSION, committed" bash -c "cd '$T/a/app' && git ls-files --error-unmatch loopster/controls.py loopster/KIT_VERSION && [ \"\$(cat loopster/KIT_VERSION)\" = '$kv' ] && [ -z \"\$(git status --short)\" ]"
check "install ships the agent adapters (loopster/engine/agents/), committed, cli.py runs and leaves the tree clean" bash -c "cd '$T/a/app' && git ls-files --error-unmatch loopster/engine/agents/__init__.py loopster/engine/agents/base.py loopster/engine/agents/claude.py loopster/engine/agents/cli.py loopster/engine/agents/codex.py loopster/engine/agents/gemini.py loopster/engine/agents/qwen.py loopster/engine/agents/custom.py loopster/engine/fallback.py loopster/engine/notify.py >/dev/null && python3 loopster/engine/agents/cli.py rung codex:gpt-6.2-sol-high --json | grep -q '\"effort\": \"high\"' && [ -z \"\$(git status --short)\" ]"
check "install ignores the overlay and the queue folders" bash -c "cd '$T/a/app' && git check-ignore -q loopster/.state/controls.json && git check-ignore -q loopster/queue/held/x.md && git check-ignore -q loopster/queue/removed/x.md"
env -i HOME="$T/a" PATH="$PATH" LOOPSTER_CLAUDE_BIN=false "$T/a/app/loopster/start.sh" --controls >"$T/controls.out" 2>&1
# 4.10: a setting with a label prints "Label (KEY)" first (controls.display_name); every other row starts with its key
check "start.sh --controls lists the keys with source default" bash -c "grep -Eq '^MAX_ITERATIONS +default ' '$T/controls.out' && grep -Eq '^PAUSE_SECONDS +default ' '$T/controls.out' && grep -Eq '^LOOPSTER_LADDER +models\.conf ' '$T/controls.out' && grep -Eq '^Live screen \(LOOPSTER_LIVE_VIEW\) +default ' '$T/controls.out' && ! grep -Evq '^([A-Za-z][A-Za-z ]* \()?[A-Za-z_][A-Za-z0-9_.]*\)? +(default|models\.conf)( |\$)' '$T/controls.out'"

# 1c. kit 4.13 (CAPACITY.md § 5.7): the gate for heavy jobs is shipped; a project's own heavy.sh is kept once, committed
check "install ships heavy.sh, executable and committed" bash -c "cd '$T/a/app' && [ -x loopster/heavy.sh ] && git ls-files --error-unmatch loopster/heavy.sh && [ ! -e loopster/heavy.project.sh ]"
newrepo "$T/own/app"; "$KIT/install.sh" "$T/own/app" >/dev/null 2>&1
own_put() { printf '#!/bin/sh\necho own %s\n' "$1" >"$T/own/app/loopster/heavy.sh"; }
own_ok() { # <file> <text>: kept, committed, the kit's file in place, clean tree
  (cd "$T/own/app" && grep -qx "echo own $2" "loopster/$1" && git ls-files --error-unmatch "loopster/$1" && cmp -s loopster/heavy.sh "$KIT/heavy.sh" &&
    grep -qxF "kept your own loopster/heavy.sh as loopster/$1; Loopster's heavy.sh replaces it (same command form)" "$T/own.out" && [ -z "$(git status --short)" ]); }
(cd "$T/own/app" && git rm -q --cached loopster/heavy.sh && git commit -qm untrack && echo loopster/heavy.sh >>.git/info/exclude); own_put one
"$KIT/install.sh" "$T/own/app" >"$T/own.out" 2>&1
check "install keeps a project's own heavy.sh (never tracked) as heavy.project.sh and says so" own_ok heavy.project.sh one
"$KIT/install.sh" "$T/own/app" >"$T/own.out" 2>&1
check "a second install changes nothing" bash -c "grep -q 'already up to date' '$T/own.out' && ! grep -q 'kept your own' '$T/own.out' && [ \"\$(ls '$T/own/app/loopster' | grep -c '^heavy\.')\" = 3 ]"
own_put two; "$KIT/install.sh" "$T/own/app" >"$T/own.out" 2>&1
check "another own heavy.sh becomes heavy.project.2.sh" own_ok heavy.project.2.sh two
own_put one; "$KIT/install.sh" "$T/own/app" >"$T/own.out" 2>&1
check "an identical copy is not made twice" bash -c "! [ -e '$T/own/app/loopster/heavy.project.3.sh' ] && cmp -s '$T/own/app/loopster/heavy.sh' '$KIT/heavy.sh'"

# 1d. CAPACITY.md § 9: the upgrade from a Loopster without automatic steps says so once, not to a project with its own number
auto_up() { # [<its own number>]: the installed copy becomes an older one, then an upgrade and one more install
  (cd "$T/own/app" && sed 's/"auto_int"/"int"/' loopster/controls.py >"$T/c.py" && cat "$T/c.py" >loopster/controls.py && git commit -qam older
   if [ -n "${1:-}" ]; then echo "LOOPSTER_PARALLEL=$1" >>loopster/models.conf; git commit -qam number; fi)
  for i in 1 2; do env -u LOOPSTER_PARALLEL "$KIT/install.sh" "$T/own/app" >"$T/auto$i.out" 2>&1; done
}
AUTO_SAYS="Steps that do not depend on each other now run side by side when this computer has room. To keep one at a time: python3 loopster/controls.py set LOOPSTER_PARALLEL 1"
auto_up; check "the upgrade to automatic steps says so once" bash -c "grep -qxF '$AUTO_SAYS' '$T/auto1.out' && ! grep -q 'side by side' '$T/auto2.out'"
auto_up 2; check "a project with its own number hears nothing and keeps it" bash -c "! grep -q 'side by side' '$T/auto1.out' '$T/auto2.out' && cd '$T/own/app' && [ \"\$(env -u LOOPSTER_PARALLEL python3 -B loopster/controls.py get LOOPSTER_PARALLEL)\" = 2 ]"

# 2. validation, S000 insertion, queueing, running, archive, push guard
cd "$T/a/app" || exit 1
printf '## Context loading\n- [ ] **S001** no verify clause\n' >"$T/bad.md"
check "new_program rejects a step without Verify" bash -c "! loopster/new_program.sh bad '$T/bad.md' --no-start"
program alpha; program beta
# the header quotes the step format (kit/TASKS.template.md does): S000 must still be inserted
sed -i.bak 's/^- none$/- format: `- [ ] **S000** {rung:opus-medium} What to do. Verify: true`/' "$T/alpha.md" && rm -f "$T/alpha.md.bak"
check "new_program installs the first program" loopster/new_program.sh alpha "$T/alpha.md" --no-start
check "first program gets S000 (project specifics), even with a step-format example in its header" grep -q '^\- \[ \] \*\*S000\*\*' loopster/TASKS.md
check "second program is queued" bash -c "loopster/new_program.sh beta '$T/beta.md' --no-start | grep -q queued"
loopster/runner.sh >/dev/null 2>&1; rc=$?
check "runner exits 0 when everything is done (rc=$rc)" test "$rc" -eq 0
check "both programs archived" test "$(ls loopster/archive | wc -l | tr -d ' ')" -eq 2
check "queued program started automatically" grep -q 'started program beta' loopster/loopster.log
check "push was refused while the loop ran" bash -c "grep -q 'push_rc=[1-9]' '$FAKE_LOG' && ! grep -q 'push_rc=0' '$FAKE_LOG'"
check "push setting restored after the run" bash -c "[ -z \"\$(git config --get remote.origin.pushurl)\" ]"
check "working tree clean after the run" bash -c "[ -z \"\$(git status --short)\" ]"

# 4. platform segregation: same folder name, different paths
newrepo "$T/b/app"; "$KIT/install.sh" "$T/b/app" >/dev/null 2>&1
na="$(bash -c ". '$T/a/app/loopster/lib.sh'; path_hash '$T/a/app'")"; nb="$(bash -c ". '$T/b/app/loopster/lib.sh'; path_hash '$T/b/app'")"
check "same-named platforms get different runner ids" test "$na" != "$nb"
check "each platform has its own rules file" bash -c "[ -f '$T/a/app/loopster/RULES.md' ] && [ -f '$T/b/app/loopster/RULES.md' ] && ! [ '$T/a/app/loopster/RULES.md' -ef '$T/b/app/loopster/RULES.md' ]"

}

# ==== section runner: one runner per repo, LOOPSTER_BLOCKED, stuck, time limits, stop flag, detach, usage-limit wait (3, 3a-3c)
sec_runner() {
base_repo
# 3. one runner per repo; markers
program gamma; loopster/new_program.sh gamma "$T/gamma.md" --no-start >/dev/null
FAKE_SLEEP=4 "$PWD/loopster/detach.sh" runner "$PWD/loopster/runner.sh" >/dev/null
for _ in 1 2 3 4 5 6 7 8 9 10; do bash -c '. loopster/lib.sh; loop_runner_active' && break; sleep 1; done
check "a second runner in the same repo is refused" bash -c "loopster/runner.sh >/dev/null 2>&1; [ \$? -eq 5 ]"
check "waitpid sees the runner finish" loopster/waitpid.sh runner 60
printf '# Loop tasks — blk\n\n## Context loading\n- none\n\n- [ ] **S001** x. Verify: true\n' >"$T/blk.md"
loopster/new_program.sh blk "$T/blk.md" --no-start >/dev/null
# A legacy LOOPSTER_BLOCKED (pre-3.0 worker) is a failed attempt: the next attempt escalates, nothing stops (kit 3.0).
cat >"$T/bin/blocked-claude" <<'EOF2'
#!/usr/bin/env bash
echo "$*" | grep -o -- '--model [^ ]* --effort [^ ]*' >>"$T/blocked-models"
if [ ! -f "$T/blocked-once" ]; then : >"$T/blocked-once"; echo LOOPSTER_BLOCKED; exit 0; fi
exec "$T/bin/fake-claude" "$@"
EOF2
sed -i.bak "s|\$T|$T|g" "$T/bin/blocked-claude" && rm -f "$T/bin/blocked-claude.bak"; chmod +x "$T/bin/blocked-claude"
LOOPSTER_CLAUDE_BIN="$T/bin/blocked-claude" loopster/runner.sh >/dev/null 2>&1; rc=$?
check "legacy LOOPSTER_BLOCKED is a failed attempt, never a stop: program finishes (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q 'legacy LOOPSTER_BLOCKED at blk step S000; counted as a failed attempt' loopster/loopster.log && grep -q 'archived program blk' loopster/loopster.log && ! grep -q 'LOOPSTER_BLOCKED.*Stopping' loopster/loopster.log"
check "the attempt after LOOPSTER_BLOCKED runs one rung higher" bash -c "grep -q 'step S000 not finished on .*; next attempt escalates to' loopster/loopster.log && [ \"\$(sed -n 1p '$T/blocked-models')\" != \"\$(sed -n 2p '$T/blocked-models')\" ]"
printf '# Loop tasks — stk\n\n## Context loading\n- none\n\n- [ ] **S001** x. Verify: true\n' >"$T/stk.md"
loopster/new_program.sh stk "$T/stk.md" --no-start >/dev/null
printf '#!/usr/bin/env bash\necho STEP_INCOMPLETE\n' >"$T/bin/stuck-claude"; chmod +x "$T/bin/stuck-claude"
LOOPSTER_CLAUDE_BIN="$T/bin/stuck-claude" STALL_LIMIT=2 loopster/runner.sh >/dev/null 2>&1; rc=$?
check "no progress never stops the runner: S000 stuck → S000dx → both deferred with S001 (a barrier program: every later step depends on S000), no exit 4 (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q 'step S000 stuck (2 attempts without progress); inserted S000dx before it' loopster/loopster.log && grep -q 'step S000 stuck (.*): diagnosis S000dx stuck' loopster/loopster.log && grep -qx '\[[^]]*\] deferred: S000 S000dx S001' loopster/loopster.log && ! grep -q 'S001 stuck' loopster/loopster.log && ! grep -q Stalled loopster/loopster.log"
check "a program whose steps are all deferred is archived (exit 0) with its record" bash -c "git log --format=%s | grep -qx 'chore(loopster): archive program stk (deferred: S000dx S000 S001)' && grep -q '^### stk — ARCHIVED WITH DEFERRED STEPS — ' loopster/archive/*-stk/PROGRESS.md && grep -A1 '^- \[~\] \*\*S001\*\*' loopster/archive/*-stk/TASKS.md | grep -qE '^  - Deferred [0-9-]{10}: depends on deferred S000\$' && ! grep -q S001dx loopster/archive/*-stk/TASKS.md && [ ! -f loopster/TASKS.md ]"
check "the deferred step has one owner-queue line naming its dependents, committed" bash -c "[ \"\$(grep -c ' · stk S00[01] · owner: review the deferred step' loopster/OWNER_QUEUE.md)\" -eq 1 ] && grep -q ' · stk S000 · owner: review the deferred step, its diagnosis S000dx and dependents S001 · ' loopster/OWNER_QUEUE.md && head -n 1 loopster/OWNER_QUEUE.md | grep -qx '# Owner queue' && git ls-files --error-unmatch loopster/OWNER_QUEUE.md && [ -z \"\$(git status --short)\" ]"
printf '#!/usr/bin/env bash\nsleep 30\n' >"$T/bin/slow-claude"; chmod +x "$T/bin/slow-claude"
printf '# Loop tasks — slow\n\n## Context loading\n- none\n\n- [ ] **S001** x. Verify: true\n' >"$T/slow.md"
loopster/new_program.sh slow "$T/slow.md" --no-start >/dev/null
LOOPSTER_CLAUDE_BIN="$T/bin/slow-claude" ITERATION_TIMEOUT=2s STALL_LIMIT=1 loopster/runner.sh >/dev/null 2>&1
check "a session over the time limit is killed" grep -q 'hit the 2s limit' loopster/loopster.log
check "the killed attempt's metrics record ends safety-cap (kit 4.5 end)" python3 -c "
import json,glob; r=[json.loads(l) for f in glob.glob('loopster/archive/*-slow/metrics.jsonl')+glob.glob('loopster/metrics.jsonl') for l in open(f) if l.strip()]
assert any(x.get('program')=='slow' and x.get('outcome')=='killed' and x.get('end')=='safety-cap' for x in r), [x for x in r if x.get('program')=='slow']"
program soft; loopster/new_program.sh soft "$T/soft.md" --no-start >/dev/null
FAKE_SLEEP=3 SOFT_LIMIT=1s ITERATION_TIMEOUT=60s loopster/runner.sh >/dev/null 2>&1; rc=$?
check "a session past the soft limit is not killed and finishes (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q 'still running after 1s; letting it finish' loopster/loopster.log && ! grep -q 'hit the 60s limit' loopster/loopster.log"
check "every finished step logs progress with a percentage" grep -qE 'step done: S00[12] \[soft\] — [0-9]+/[0-9]+ steps \([0-9]+%\)' loopster/loopster.log
program halt; loopster/new_program.sh halt "$T/halt.md" --no-start >/dev/null
# stop only once the worker runs: a flag or signal that lands before the first step stops with none done
# (a runner that merely holds the lock has not started a step yet; CI on ubuntu and macOS hit that race)
iterwait() { waitfor 20 bash -c "tail -n +$(($1 + 1)) loopster/loopster.log | grep -q -- '--- iteration '"; }
n0="$(wc -l <loopster/loopster.log)"
FAKE_SLEEP=3 "$PWD/loopster/detach.sh" runner "$PWD/loopster/runner.sh" >/dev/null
iterwait "$n0"
loopster/start.sh --stop >/dev/null
loopster/waitpid.sh runner 60 >/dev/null
check "graceful stop finishes the current step, then stops" bash -c "grep -q 'stop requested by stop flag: stopping after the finished step' loopster/loopster.log && [ \"\$(grep -c '^- \\[x\\]' loopster/TASKS.md)\" -eq 1 ] && [ -z \"\$(git status --short)\" ]"
# 3a. the stop flag persists until a hand-run loopster/start.sh clears it (kit 3.0)
SF="$(git rev-parse --absolute-git-dir)/loop-stop"
check "the runner leaves the stop flag set" test -f "$SF"
loopster/runner.sh >/dev/null 2>&1; rc=$?
check "a runner started with the flag set exits 7 before any worker runs (rc=$rc)" bash -c "[ $rc -eq 7 ] && [ \"\$(grep -c '^- \\[x\\]' loopster/TASKS.md)\" -eq 1 ] && [ -f '$SF' ]"
check "--status prints stop flag: set" bash -c "loopster/start.sh --status | grep -qx 'stop flag: set'"
program sig
check "new_program with the flag set queues but starts nothing" bash -c "PATH='$T/tmuxbin':\$PATH loopster/new_program.sh sig '$T/sig.md' | grep -q 'stop flag set: run loopster/start.sh to resume' && [ -f '$SF' ] && ! bash -c '. loopster/lib.sh; loop_runner_active'"
rm -f "$SF"; n0="$(wc -l <loopster/loopster.log)"
FAKE_SLEEP=3 "$PWD/loopster/detach.sh" runner "$PWD/loopster/runner.sh" >/dev/null
iterwait "$n0"
kill -TERM "$(cat loopster/runner.pid)"
loopster/waitpid.sh runner 60 >/dev/null
f0=$fails
check "SIGTERM stops after the current step and sets no flag" bash -c "tail -n +$((n0 + 1)) loopster/loopster.log | grep -q 'stop requested by signal: stopping after the finished step' && [ \"\$(grep -c '^- \\[x\\]' loopster/TASKS.md)\" -eq 2 ] && [ ! -e '$SF' ]"
[ "$fails" -gt "$f0" ] && show loopster/loopster.log loopster/runner.log
check "start.sh --stop sets the flag with no runner active" bash -c "loopster/start.sh --stop | grep -q 'stop flag set: no runner active' && [ -f '$SF' ]"
check "start.sh from the watchdog keeps the flag and starts nothing" bash -c "LOOPSTER_FROM_WATCHDOG=1 PATH='$T/tmuxbin':\$PATH loopster/start.sh | grep -q 'stop flag set' && [ -f '$SF' ] && ! bash -c '. loopster/lib.sh; loop_runner_active'"
check "start.sh clears the flag and starts a runner" bash -c "FAKE_SLEEP=2 PATH='$T/tmuxbin':\$PATH loopster/start.sh | grep -q 'Loopster started' && [ ! -e '$SF' ]"
for _ in $(seq 1 60); do bash -c '. loopster/lib.sh; loop_runner_active' || break; sleep 1; done
check "the started runner finishes the queued work" bash -c "! grep -q '^- \\[ \\]' loopster/TASKS.md && [ -z \"\$(ls loopster/queue/*.md 2>/dev/null)\" ]"
loopster/runner.sh >/dev/null 2>&1

# 3b. detach.sh records the real job (own session), and notes under steps do not disturb the runner
loopster/detach.sh probe sleep 6 >/dev/null
ppid_="$(cat loopster/probe.pid)"
check "detach.sh pid file names the running job itself" bash -c "ps -o args= -p '$ppid_' | grep -q 'sleep 6'"
# os.getsid, not `ps -o sid=`: macOS ps has no sid keyword (both sides printed nothing)
check "detached job runs in its own session" python3 -c "import os, sys; a, b = os.getsid(int(sys.argv[1])), os.getsid(0); sys.exit(a == b)" "$ppid_"
check "waitpid reports a still-running job with 124" bash -c "loopster/waitpid.sh probe 1 >/dev/null; [ \$? -eq 124 ]"
printf '# Loop tasks — notes\n\n## Context loading\n- none\n- Note from S000: applies to all steps\n\n## T1\n\n- [ ] **S001** one. Verify: true\n  - Note from S000: do it differently\n- [ ] **S002** two. Verify: true\n' >"$T/notes.md"
check "new_program accepts steps carrying Note lines" loopster/new_program.sh notes "$T/notes.md" --no-start
loopster/runner.sh >/dev/null 2>&1; rc=$?
check "runner completes a program whose steps carry Note lines (rc=$rc)" test "$rc" -eq 0
check "Note lines are kept in the archived program" bash -c "grep -q '  - Note from S000: do it differently' loopster/archive/*-notes/TASKS.md"

# 3c. an account usage limit makes the runner wait and retry the same step, never a stall
program lim; loopster/new_program.sh lim "$T/lim.md" --no-start >/dev/null
cat >"$T/bin/limited-claude" <<'EOF'
#!/usr/bin/env bash
n=$(( $(cat "$FAKE_LIMIT_COUNT" 2>/dev/null || echo 0) + 1 )); echo "$n" >"$FAKE_LIMIT_COUNT"
if [ "$n" -le 3 ]; then echo "You've hit your usage limit"; exit 1; fi
exec "$FAKE_CLAUDE" "$@"
EOF
chmod +x "$T/bin/limited-claude"
LOOPSTER_CLAUDE_BIN="$T/bin/limited-claude" FAKE_CLAUDE="$T/bin/fake-claude" FAKE_LIMIT_COUNT="$T/limit.count" \
  STALL_LIMIT=1 LIMIT_FALLBACK_WAIT=1s loopster/runner.sh >/dev/null 2>&1; rc=$?
check "usage limit: runner waits, retries and finishes (rc=$rc)" test "$rc" -eq 0
check "usage limit: waits are logged, no stall counted" bash -c "sed -n '/started program lim /,\$p' loopster/loopster.log >'$T/lim.log'; [ \"\$(grep -c 'account usage limit reached' '$T/lim.log')\" -ge 3 ] && ! grep -q 'no progress' '$T/lim.log'"
check "usage limit: S000's metrics records end limit, limit, limit, then ticked (kit 4.5 end)" python3 -c "
import json,glob; r=[json.loads(l) for l in open(glob.glob('loopster/archive/*-lim/metrics.jsonl')[0])]
e=[x.get('end') for x in r if not x.get('kind') and x.get('step')=='S000']; assert e[-1]=='ticked' and e[:-1] and set(e[:-1])=={'limit'}, r"
program lim2; loopster/new_program.sh lim2 "$T/lim2.md" --no-start >/dev/null; rm -f "$T/limit.count"
LOOPSTER_CLAUDE_BIN="$T/bin/limited-claude" FAKE_CLAUDE="$T/bin/fake-claude" FAKE_LIMIT_COUNT="$T/limit.count" \
  LIMIT_FALLBACK_WAIT=0s LIMIT_MAX_WAITS=2 loopster/runner.sh >/dev/null 2>&1; rc=$?
check "usage limit that never lifts stops with exit 6 (rc=$rc)" test "$rc" -eq 6
# default LIMIT_MAX_WAITS=0: no cap on waits; only the stop flag ends them (exit 7)
printf '#!/usr/bin/env bash\necho "You'"'"'ve hit your usage limit"; exit 1\n' >"$T/bin/always-limited"; chmod +x "$T/bin/always-limited"
n0=$(wc -l <loopster/loopster.log)
( unset LIMIT_MAX_WAITS MAX_ITERATIONS; LOOPSTER_CLAUDE_BIN="$T/bin/always-limited" LIMIT_FALLBACK_WAIT=0s loopster/runner.sh >/dev/null 2>&1 ) & lpid=$!
for _ in $(seq 1 300); do [ "$(tail -n +$((n0 + 1)) loopster/loopster.log | grep -c 'account usage limit reached')" -ge 14 ] && break; sleep 0.1; done
touch "$SF"; wait "$lpid"; rc=$?; rm -f "$SF"
check "usage limit, default: waits uncapped until the stop flag ends them (rc=$rc)" bash -c "[ $rc -eq 7 ] && tail -n +$((n0 + 1)) loopster/loopster.log >'$T/nocap.log' && [ \"\$(grep -c 'account usage limit reached' '$T/nocap.log')\" -ge 14 ] && ! grep -q 'still in force' '$T/nocap.log' && grep -q 'stop requested by stop flag' '$T/nocap.log'"

}

# ==== section escalation: model ladder, metrics, escalation, Fable fallback, turn budget, rung trials (5, 5a, 5a2*)
sec_escalation() {
base_repo
# 5. kit 2.0: model ladder, metrics, escalation, Fable fallback, status table (new repo, no S000)
newrepo "$T/c/app"; "$KIT/install.sh" "$T/c/app" >/dev/null 2>&1; cd "$T/c/app" || exit 1
sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md
check "install creates loopster/models.conf and ignores runtime metrics" bash -c "[ -f loopster/models.conf ] && grep -qx '/loopster/metrics.jsonl' .gitignore && grep -qx '/loopster/.state/' .gitignore && grep -qx '/loopster/__pycache__/' .gitignore"
export FAKE_ARGS="$T/args.log"
printf '# Loop tasks — ladder\n\n## Context loading\n- none\n\n## T1 — Ladder area\n\n- [ ] **S001** {rung:haiku-low est:2m tok:100k} Tagged step. Verify: true\n- [ ] **S002** Untagged step. Verify: true\n' >"$T/ladder.md"
printf '## Context loading\n- [ ] **S001** {rung:opus-max} x. Verify: true\n' >"$T/maxrung.md"
check "new_program rejects a rung that is not on the ladder (max effort)" bash -c "! loopster/new_program.sh maxrung '$T/maxrung.md' --no-start"
check "new_program accepts tagged and untagged steps" loopster/new_program.sh ladder "$T/ladder.md" --no-start
: >"$FAKE_ARGS"; LOOPSTER_CLAUDE_BIN="$T/bin/json-claude" loopster/runner.sh >/dev/null 2>&1; rc=$?
check "ladder program runs to the end (rc=$rc)" test "$rc" -eq 0
check "tagged step runs on its rung (--model haiku --effort low)" bash -c "sed -n 1p '$FAKE_ARGS' | grep -q -- '--output-format stream-json --verbose --model haiku --effort low'"
check "untagged step runs on the default rung (opus-medium)" bash -c "sed -n 2p '$FAKE_ARGS' | grep -q -- '--model opus --effort medium'"
check "Live screen: no partial messages by default (LOOPSTER_LIVE_PARTIAL=off) (4.5 S009e)" bash -c "[ -s '$FAKE_ARGS' ] && ! grep -q -- '--include-partial-messages' '$FAKE_ARGS'"
check "worker stream-json is reduced to the result text for markers and the log" bash -c "grep -q '^did it$' loopster/loopster.log && ! grep -qE '\"type\":\"(result|system|assistant|user)\"' loopster/loopster.log"
am="$(ls -d loopster/archive/*-ladder)/metrics.jsonl"
check "attempt metrics archived with the program (committed)" bash -c "[ \"\$(wc -l <'$am' | tr -d ' ')\" -eq 2 ] && git ls-files --error-unmatch '$am' && [ ! -s loopster/metrics.jsonl ]"
check "work view: each attempt's stream kept gzipped with a summary; the archive carries activity.json (committed) (4.5 S008)" python3 -c "
import gzip, json, os, subprocess, sys
d = 'loopster/.state/activity/ladder'
for s in ('S001', 'S002'):
    body = gzip.decompress(open(os.path.join(d, s + '-a1.jsonl.gz'), 'rb').read()).decode()
    assert '\"type\":\"result\"' in body.replace(' ', ''), (s, body[:200])
    m = json.load(open(os.path.join(d, s + '-a1.json')))
    assert m['step'] == s and m['attempt'] == 1 and m['program'] == 'ladder' and m['tools'] == {'Bash': 1} and m['outcome'] == 'ok', m
assert json.load(open(os.path.join(d, 'S001-a1.json')))['rung'] == 'haiku-low'
a = json.load(open(sys.argv[1]))
assert a['program'] == 'ladder' and [r['step'] for r in a['attempts']] == ['S001', 'S002'], a
subprocess.check_call(['git', 'ls-files', '--error-unmatch', sys.argv[1]], stdout=subprocess.DEVNULL)" "$(dirname "$am")/activity.json"
check "metrics: every attempt line the runner wrote carries the reading and working fields (4.2 S044)" python3 -c "
import json, sys
rows = [json.loads(l) for l in open(sys.argv[1]) if l.strip()]
sys.exit(0 if rows and all(r.get('rw_source') in ('transcript', 'stream', 'none') and 'read_secs' in r for r in rows) else 1)" "$am"
check "metrics: tokens summed over every model, rung and estimate recorded" python3 -c "
import json,sys; r=[json.loads(l) for l in open('$am')]
assert r[0]['tokens_total']==110 and r[0]['tokens_source']=='result' and r[0]['rung']=='haiku-low' and r[0]['outcome']=='done', r[0]
assert r[0]['est_secs']==120 and r[0]['est_tokens']==100000 and r[0]['est_source']=='tag', r[0]
assert r[1]['rung']=='opus-medium' and r[1]['est_source']=='default' and abs(r[1]['cost_usd']-0.5)<1e-9, r[1]
assert set(r[0]['per_model'])=={'m-main','m-sub'}"
python3 loopster/status.py --program ladder >"$T/status.txt" 2>&1
check "status table: steps, time progress, pace, per model · effort" bash -c "grep -q 'Steps done | 2 / 2 (100.0%)' '$T/status.txt' && grep -q 'Progress by expected time | 100.0%' '$T/status.txt' && grep -q 'Pace (expected' '$T/status.txt' && grep -q '^| claude | haiku · low | 1 | 1 |' '$T/status.txt' && grep -q '^| claude | opus · medium | 1 | 1 |' '$T/status.txt'"
check "start.sh --table passes its options to status.py" bash -c "loopster/start.sh --table --program ladder --all-steps --build '' >'$T/table.txt' && grep -qxF '**Done steps**' '$T/table.txt' && grep -q '^| S001 | T1 — Ladder area | Tagged step | haiku · low |' '$T/table.txt' && ! grep -qxF '**Build**' '$T/table.txt'"
check "status JSON has the same numbers" python3 -c "
import json,subprocess; d=json.loads(subprocess.check_output(['python3','loopster/status.py','--program','ladder','--json']))
assert d['steps_done']==2 and d['done_tokens']==220 and d['done_tokens_expected']==2100000 and d['remaining_steps']==0, d"

# escalation: a no-progress attempt retries one rung higher
printf '#!/usr/bin/env bash\necho "ARGS: ${*:3}" >>"$FAKE_ARGS"\nn=$(( $(cat "$FAKE_N" 2>/dev/null || echo 0) + 1 )); echo $n >"$FAKE_N"\nif [ $n -eq 1 ]; then echo STEP_INCOMPLETE; exit 0; fi\nFAKE_ARGS=/dev/null exec "$T/bin/json-claude" "$@"\n' | sed "s|\$T|$T|" >"$T/bin/esc-claude"; chmod +x "$T/bin/esc-claude"
printf '# Loop tasks — esc\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:opus-high} Hard step. Verify: true\n' >"$T/esc.md"
loopster/new_program.sh esc "$T/esc.md" --no-start >/dev/null 2>&1
: >"$FAKE_ARGS"; rm -f "$T/esc.n"; LOOPSTER_LIVE_PARTIAL=on LOOPSTER_CLAUDE_BIN="$T/bin/esc-claude" FAKE_N="$T/esc.n" loopster/runner.sh >/dev/null 2>&1; rc=$?
check "Live screen: LOOPSTER_LIVE_PARTIAL=on adds --include-partial-messages to every attempt (4.5 S009e)" bash -c "[ \"\$(grep -c -- '--output-format stream-json --verbose --include-partial-messages' '$FAKE_ARGS')\" -eq 2 ]"
check "escalation: retry runs one rung higher (opus-high, then opus-xhigh) (rc=$rc)" bash -c "[ $rc -eq 0 ] && sed -n 1p '$FAKE_ARGS' | grep -q -- '--model opus --effort high' && sed -n 2p '$FAKE_ARGS' | grep -q -- '--model opus --effort xhigh' && grep -q 'next attempt escalates to opus-xhigh' loopster/loopster.log"
check "escalation: both attempts recorded (no_progress, then done)" python3 -c "
import json,glob; r=[json.loads(l) for l in open(glob.glob('loopster/archive/*-esc/metrics.jsonl')[0])]
assert [x['outcome'] for x in r]==['no_progress','done'] and [x['attempt'] for x in r]==[1,2] and r[1]['base_rung']=='opus-high', r"
printf '# Loop tasks — son\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:sonnet-high} Careful step. Verify: true\n' >"$T/son.md"
loopster/new_program.sh son "$T/son.md" --no-start >/dev/null 2>&1
: >"$FAKE_ARGS"; rm -f "$T/son.n"; LOOPSTER_CLAUDE_BIN="$T/bin/esc-claude" FAKE_N="$T/son.n" loopster/runner.sh >/dev/null 2>&1; rc=$?
check "escalation: sonnet-high retries on sonnet-xhigh (rc=$rc)" bash -c "[ $rc -eq 0 ] && sed -n 1p '$FAKE_ARGS' | grep -q -- '--model sonnet --effort high' && sed -n 2p '$FAKE_ARGS' | grep -q -- '--model sonnet --effort xhigh' && grep -q 'next attempt escalates to sonnet-xhigh' loopster/loopster.log"

# Fable limit mid-step: the same session continues at once on opus-xhigh; Fable is skipped until its reset
cat >"$T/bin/fable-claude" <<'EOF'
#!/usr/bin/env bash
echo "ARGS: ${*:3}" >>"$FAKE_ARGS"
case " $* " in *" --model fable "*)
  [ -n "${LOOPSTER_TURN_STATE:-}" ] && printf 'turns=9\ntold=1\n' >"$LOOPSTER_TURN_STATE"
  printf '{"type":"system","subtype":"init","session_id":"sess-fable-1"}\n'
  printf '{"type":"assistant","message":{"id":"msg_f1","model":"<synthetic>","content":[{"type":"text","text":"You have hit your Fable usage limit"}],"usage":{"input_tokens":5,"output_tokens":5,"cache_creation_input_tokens":0,"cache_read_input_tokens":0}}}\n'
  printf '{"type":"result","subtype":"error","is_error":true,"num_turns":5,"result":"You have hit your Fable usage limit · resets 11:59pm (UTC)","session_id":"sess-fable-1","total_cost_usd":0.2,"usage":{"input_tokens":5,"output_tokens":5,"cache_creation_input_tokens":0,"cache_read_input_tokens":0},"modelUsage":{}}\n'
  exit 1;;
esac
[ -n "${FAKE_TBSTATE:-}" ] && { grep -qx 'told=1' loopster/.state/turn-budget 2>/dev/null && echo told || echo fresh; } >>"$FAKE_TBSTATE"
FAKE_ARGS=/dev/null exec "$JSON_CLAUDE" "$@"
EOF
chmod +x "$T/bin/fable-claude"
printf '# Loop tasks — fab\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:fable-high} Hardest. Verify: true\n- [ ] **S002** {rung:fable-high} Hardest too. Verify: true\n' >"$T/fab.md"
loopster/new_program.sh fab "$T/fab.md" --no-start >/dev/null 2>&1
: >"$FAKE_ARGS"; rm -f "$T/fab.tbstate"; LOOPSTER_CLAUDE_BIN="$T/bin/fable-claude" JSON_CLAUDE="$T/bin/json-claude" FAKE_TBSTATE="$T/fab.tbstate" LIMIT_FALLBACK_WAIT=30m loopster/runner.sh >/dev/null 2>&1; rc=$?
check "Fable limit: runner finishes without waiting (rc=$rc)" bash -c "[ $rc -eq 0 ] && ! grep -q 'account usage limit reached' loopster/loopster.log"
check "Fable limit: same session resumed on opus-xhigh" bash -c "sed -n 2p '$FAKE_ARGS' | grep -q -- '--resume sess-fable-1 --output-format stream-json --verbose --model opus --effort xhigh'"
check "Fable limit: Fable skipped for the next step until its reset" bash -c "[ \"\$(grep -c -- '--model fable' '$FAKE_ARGS')\" -eq 1 ] && sed -n 3p '$FAKE_ARGS' | grep -q -- '--model opus --effort xhigh' && [ \"\$(cat loopster/.state/fable-blocked-until)\" -gt \"\$(date +%s)\" ]"
rm -f loopster/.state/fable-blocked-until
check "Fable limit: the resumed session keeps the same --settings (turn budget)" bash -c "s1=\$(sed -n 1p '$FAKE_ARGS' | grep -o -- '--settings [^ ]*'); [ -n \"\$s1\" ] && [ \"\$s1\" = \"\$(sed -n 2p '$FAKE_ARGS' | grep -o -- '--settings [^ ]*')\" ]"
check "Fable limit: the resumed session keeps the told turn-budget state; the next fresh step starts without it" bash -c "[ \"\$(tr '\\n' ' ' <'$T/fab.tbstate')\" = 'told fresh ' ]"

# 5a. kit 3.1 turn budget launch (S002b): the default budget registers the kit hook through --settings
# and exports the hook's environment; budget 0 = today's command line; models.conf beats the
# environment and is re-read every iteration; a stale state file is gone before a fresh attempt.
cat >"$T/bin/tb-claude" <<'EOF'
#!/usr/bin/env bash
echo "ARGS: ${*:3}" >>"$FAKE_ARGS"
echo "budget=${LOOPSTER_TURN_BUDGET-unset} state=${LOOPSTER_TURN_STATE-unset} step=${LOOPSTER_STEP_ID-unset} stale=$([ -e loopster/.state/turn-budget ] && echo yes || echo no)" >>"$FAKE_ENV"
n=$(( $(cat "$FAKE_N" 2>/dev/null || echo 0) + 1 )); echo $n >"$FAKE_N"
[ -n "${FAKE_CONF_LINE:-}" ] && [ $n -eq 1 ] && echo "$FAKE_CONF_LINE" >>loopster/models.conf
FAKE_ARGS=/dev/null exec "$JSON_CLAUDE" "$@"
EOF
chmod +x "$T/bin/tb-claude"
printf '# Loop tasks — tb1\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:sonnet-high} One. Verify: true\n' >"$T/tb1.md"
loopster/new_program.sh tb1 "$T/tb1.md" --no-start >/dev/null 2>&1
mkdir -p loopster/.state; printf 'turns=60\ntold=1\n' >loopster/.state/turn-budget
: >"$FAKE_ARGS"; export FAKE_ENV="$T/tb.env"; : >"$FAKE_ENV"; rm -f "$T/tb.n"
LOOPSTER_CLAUDE_BIN="$T/bin/tb-claude" JSON_CLAUDE="$T/bin/json-claude" FAKE_N="$T/tb.n" loopster/runner.sh >/dev/null 2>&1; rc=$?
check "turn budget: default budget passes --settings <loop>/.state/worker-settings.json (rc=$rc)" bash -c "[ $rc -eq 0 ] && sed -n 1p '$FAKE_ARGS' | grep -qF -- '--settings $PWD/loopster/.state/worker-settings.json'"
check "turn budget: worker settings hold a PostToolUse hook on loopster/turn_budget.sh" python3 -c "
import json; d=json.load(open('loopster/.state/worker-settings.json')); h=d['hooks']['PostToolUse']
assert any('$PWD/loopster/turn_budget.sh' in c['command'] and c['type']=='command' for e in h for c in e['hooks']), d"
check "turn budget: worker gets LOOPSTER_TURN_BUDGET=50, LOOPSTER_TURN_STATE, LOOPSTER_STEP_ID" grep -qxF "budget=50 state=$PWD/loopster/.state/turn-budget step=S001 stale=no" "$FAKE_ENV"
check "turn budget: a stale loopster/.state/turn-budget is removed before a fresh attempt" bash -c "grep -q 'stale=no' '$FAKE_ENV' && ! grep -q 'stale=yes' '$FAKE_ENV'"
printf '# Loop tasks — tb2\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:sonnet-high} One. Verify: true\n- [ ] **S002** {rung:sonnet-high} Two. Verify: true\n' >"$T/tb2.md"
loopster/new_program.sh tb2 "$T/tb2.md" --no-start >/dev/null 2>&1
cp loopster/models.conf "$T/models.conf.bak"
: >"$FAKE_ARGS"; : >"$FAKE_ENV"; rm -f "$T/tb.n"
LOOPSTER_GUARD=0 LOOPSTER_TURN_BUDGET=0 FAKE_CONF_LINE="LOOPSTER_TURN_BUDGET=7" LOOPSTER_CLAUDE_BIN="$T/bin/tb-claude" JSON_CLAUDE="$T/bin/json-claude" FAKE_N="$T/tb.n" loopster/runner.sh >/dev/null 2>&1; rc=$?
cp "$T/models.conf.bak" loopster/models.conf
check "turn budget: LOOPSTER_TURN_BUDGET=0 keeps today's argv (no --settings) and env (rc=$rc)" bash -c "[ $rc -eq 0 ] && ! sed -n 1p '$FAKE_ARGS' | grep -q -- '--settings' && sed -n 1p '$FAKE_ARGS' | grep -q -- '--verbose --model sonnet --effort high\$' && sed -n 1p '$FAKE_ENV' | grep -q '^budget=0 state=unset step=unset'"
check "turn budget: models.conf beats the environment and is re-read every iteration" bash -c "sed -n 2p '$FAKE_ARGS' | grep -q -- '--settings ' && sed -n 2p '$FAKE_ENV' | grep -q '^budget=7 .* step=S002 '"
chmod -x loopster/turn_budget.sh
printf '# Loop tasks — tb3\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:sonnet-high} One. Verify: true\n- [ ] **S002** {rung:sonnet-high} Two. Verify: true\n' >"$T/tb3.md"
loopster/new_program.sh tb3 "$T/tb3.md" --no-start >/dev/null 2>&1
: >"$FAKE_ARGS"; : >"$FAKE_ENV"; rm -f "$T/tb.n"; n0="$(wc -l <loopster/loopster.log)"
LOOPSTER_GUARD=0 LOOPSTER_CLAUDE_BIN="$T/bin/tb-claude" JSON_CLAUDE="$T/bin/json-claude" FAKE_N="$T/tb.n" loopster/runner.sh >/dev/null 2>&1; rc=$?
chmod +x loopster/turn_budget.sh
check "turn budget: hook not executable → logged once, no --settings, no budget env (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(tail -n +$((n0 + 1)) loopster/loopster.log | grep -c 'turn budget: .*turn_budget.sh missing or not executable; running without the budget')\" -eq 1 ] && [ \"\$(wc -l <'$FAKE_ARGS')\" -eq 2 ] && ! grep -q -- '--settings' '$FAKE_ARGS' && [ \"\$(grep -c '^budget=unset state=unset step=unset' '$FAKE_ENV')\" -eq 2 ]"

# 5a2. kit 3.1 turn budget outcome (S002c): a told worker's CONTINUE gets a fresh session on the same
# rung (no escalation, no count); an untold STEP_CONTINUE escalates like INCOMPLETE; LOOPSTER_MAX_CONTINUES caps it.
cat >"$T/bin/cont-claude" <<'EOF'
#!/usr/bin/env bash
echo "ARGS: ${*:3}" >>"$FAKE_ARGS"
n=$(( $(cat "$FAKE_N" 2>/dev/null || echo 0) + 1 )); echo $n >"$FAKE_N"
if [ "$n" -le "${FAKE_CONTS:-1}" ]; then
  [ "${FAKE_TOLD:-1}" = 1 ] && printf 'turns=9\ntold=1\n' >"$LOOPSTER_TURN_STATE"
  printf '\n### %s — %s — 2026-11-29 00:00 UTC\n- Did: half\n' "$LOOPSTER_STEP_ID" "${FAKE_STATUS:-CONTINUE}" >>loopster/PROGRESS.md
  git add loopster/PROGRESS.md && git commit -qm "chore(loopster): continue $LOOPSTER_STEP_ID"
  printf '{"type":"system","subtype":"init","session_id":"sess-c%s"}\n' "$$"
  printf '{"type":"result","subtype":"success","is_error":%s,"num_turns":7,"result":"handing off\\nSTEP_CONTINUE %s","session_id":"sess-c%s","total_cost_usd":0.1,"usage":{"input_tokens":1,"output_tokens":1,"cache_creation_input_tokens":0,"cache_read_input_tokens":0},"modelUsage":{}}\n' "${FAKE_ISERR:-false}" "$LOOPSTER_STEP_ID" "$$"
  exit "${FAKE_RC:-0}"
fi
FAKE_ARGS=/dev/null exec "$JSON_CLAUDE" "$@"
EOF
chmod +x "$T/bin/cont-claude"
cont_run() { # <program> <log copy> [env …]: one program with one sonnet-high step, run by cont-claude
  printf '# Loop tasks — %s\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:sonnet-high} Long. Verify: true\n' "$1" >"$T/$1.md"
  loopster/new_program.sh "$1" "$T/$1.md" --no-start >/dev/null 2>&1
  : >"$FAKE_ARGS"; rm -f "$T/cont.n"; local n0; n0="$(wc -l <loopster/loopster.log)"
  env "${@:3}" LOOPSTER_CLAUDE_BIN="$T/bin/cont-claude" JSON_CLAUDE="$T/bin/json-claude" FAKE_N="$T/cont.n" loopster/runner.sh >/dev/null 2>&1; rc=$?
  tail -n +$((n0 + 1)) loopster/loopster.log >"$2"
}
cont_run cont1 "$T/cont1.log"
check "continue: told worker's CONTINUE logs 'continue: S001 after 7 turns — fresh session on sonnet-high' (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q 'continue: S001 after 7 turns — fresh session on sonnet-high' '$T/cont1.log'"
check "continue: both sessions on the same --model/--effort, no escalation, step done" bash -c "[ \"\$(wc -l <'$FAKE_ARGS')\" -eq 2 ] && [ \"\$(grep -c -- '--model sonnet --effort high' '$FAKE_ARGS')\" -eq 2 ] && ! grep -q escalates '$T/cont1.log' && grep -q 'step done: S001 \[cont1\]' '$T/cont1.log'"
check "continue: metrics rows are continue, then done, both attempt 1" python3 -c "
import json,glob; r=[json.loads(l) for l in open(glob.glob('loopster/archive/*-cont1/metrics.jsonl')[0])]
assert [x['outcome'] for x in r]==['continue','done'] and [x['attempt'] for x in r]==[1,1] and r[0]['turns']==7, r"
check "continue: runner records continues (before the attempt) on every row: 0, then 1" python3 -c "
import json,glob; r=[json.loads(l) for l in open(glob.glob('loopster/archive/*-cont1/metrics.jsonl')[0])]
assert [x.get('continues') for x in r]==[0,1], r"
cont_run cont2 "$T/cont2.log" FAKE_TOLD=0
check "continue: STEP_CONTINUE without told=1 escalates like INCOMPLETE (rc=$rc)" bash -c "[ $rc -eq 0 ] && ! grep -q 'continue: S001 after' '$T/cont2.log' && grep -q 'next attempt escalates to sonnet-xhigh' '$T/cont2.log' && sed -n 2p '$FAKE_ARGS' | grep -q -- '--model sonnet --effort xhigh'"
cont_run cont3 "$T/cont3.log" FAKE_CONTS=2 LOOPSTER_MAX_CONTINUES=1
check "continue: LOOPSTER_MAX_CONTINUES=1, second continue logs the limit and escalates (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(grep -c 'continue: S001 after' '$T/cont3.log')\" -eq 1 ] && grep -q 'continue: S001 limit LOOPSTER_MAX_CONTINUES=1 reached; counted as INCOMPLETE' '$T/cont3.log' && grep -q 'next attempt escalates to sonnet-xhigh' '$T/cont3.log' && sed -n 2p '$FAKE_ARGS' | grep -q -- '--effort high' && sed -n 3p '$FAKE_ARGS' | grep -q -- '--effort xhigh'"
check "continue: metrics outcomes continue, handoff, done" python3 -c "
import json,glob; r=[json.loads(l) for l in open(glob.glob('loopster/archive/*-cont3/metrics.jsonl')[0])]
assert [x['outcome'] for x in r]==['continue','handoff','done'], r"
check "attempt end: an unexplained CONTINUE handoff ends handoff with its escalation target, then ticked (kit 4.5)" python3 -c "
import json,glob; r=[json.loads(l) for l in open(glob.glob('loopster/archive/*-cont2/metrics.jsonl')[0])]
assert [x['end'] for x in r]==['handoff','ticked'] and r[0]['escalate_to']=='sonnet-xhigh' and 'escalate_to' not in r[1], r"
cont_run cont6 "$T/cont6.log" FAKE_TOLD=0 FAKE_STATUS=INCOMPLETE
check "attempt end: an INCOMPLETE entry ends incomplete and escalates to sonnet-xhigh (rc=$rc)" python3 -c "
import json,glob; r=[json.loads(l) for l in open(glob.glob('loopster/archive/*-cont6/metrics.jsonl')[0])]
assert [x['outcome'] for x in r]==['handoff','done'] and [x['end'] for x in r]==['incomplete','ticked'], r
assert r[0]['escalate_to']=='sonnet-xhigh' and 'entry_status' not in r[0], r"
cont_run cont4 "$T/cont4.log" FAKE_ISERR=true FAKE_RC=1
check "continue: a told CONTINUE from a failed session (exit 1, is_error) is counted and escalates (rc=$rc)" bash -c "[ $rc -eq 0 ] && ! grep -q 'continue: S001 after' '$T/cont4.log' && grep -q 'next attempt escalates to sonnet-xhigh' '$T/cont4.log' && sed -n 2p '$FAKE_ARGS' | grep -q -- '--model sonnet --effort xhigh'"
cont_run cont5 "$T/cont5.log" FAKE_STATUS=WAITING
check "continue: a told worker's WAITING entry takes the WAITING path (same rung, no continue) (rc=$rc)" bash -c "[ $rc -eq 0 ] && ! grep -q 'continue: S001' '$T/cont5.log' && ! grep -q escalates '$T/cont5.log' && [ \"\$(grep -c -- '--model sonnet --effort high' '$FAKE_ARGS')\" -eq 2 ] && python3 -c \"
import json,glob; r=[json.loads(l) for l in open(glob.glob('loopster/archive/*-cont5/metrics.jsonl')[0])]
assert [x['outcome'] for x in r]==['waiting','done'], r\""
check "trial off (default): metrics rows carry tag_rung and trial_arm off, no trial state" python3 -c "
import json,glob,os; r=[json.loads(l) for l in open(glob.glob('loopster/archive/*-cont1/metrics.jsonl')[0])]
assert all(x.get('tag_rung')=='sonnet-high' and x.get('trial_arm')=='off' for x in r), r
assert not os.path.exists('loopster/.state/trial') and not os.path.exists('loopster/.state/trial-seq')"

# 5a2t. kit 3.1 rung trial selection (S002m): alternate shifts every second eligible step one rung down
# (never below the floor); pinned steps (tag word pin, default regex) keep their tag; the arm and the
# alternate counter survive a runner restart; a failed shifted step retries on its tagged rung.
printf '# Loop tasks — trial1\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:opus-high est:5m} Alpha. Verify: true\n- [ ] **S002** {rung:opus-high} Beta. Verify: true\n- [ ] **S003** {rung:sonnet-high pin est:5m} Gamma. Verify: true\n- [ ] **S004** {rung:opus-medium} Review of alpha. Verify: true\n- [ ] **S005** {rung:sonnet-medium} Delta. Verify: true\n- [ ] **S006** {rung:sonnet-high} Epsilon. Verify: true\n' >"$T/trial1.md"
check "new_program accepts a tag carrying the word pin" loopster/new_program.sh trial1 "$T/trial1.md" --no-start
: >"$FAKE_ARGS"; n0="$(wc -l <loopster/loopster.log)"
LOOPSTER_RUNG_TRIAL=alternate MAX_ITERATIONS=1 LOOPSTER_CLAUDE_BIN="$T/bin/json-claude" loopster/runner.sh >/dev/null 2>&1; rc1=$?
LOOPSTER_RUNG_TRIAL=alternate LOOPSTER_CLAUDE_BIN="$T/bin/json-claude" loopster/runner.sh >/dev/null 2>&1; rc=$?
tail -n +$((n0 + 1)) loopster/loopster.log >"$T/trial1.log"
check "trial alternate: runner stopped after one step (rc=$rc1), restarted and finished (rc=$rc)" bash -c "[ $rc1 -eq 3 ] && [ $rc -eq 0 ] && grep -q 'archived program trial1' '$T/trial1.log'"
check "trial alternate: rungs shifted, control, pinned (tag), pinned (regex), off (floor), shifted" bash -c "sed -n 's/.*--model \\([a-z]*\\) --effort \\([a-z]*\\).*/\\1-\\2/p' '$FAKE_ARGS' | tr '\\n' ' ' | grep -qx 'opus-medium opus-high sonnet-high opus-medium sonnet-medium sonnet-medium '"
check "trial alternate: trial: log lines for the shifted steps only" bash -c "grep -q 'trial: S001 shifted opus-high -> opus-medium' '$T/trial1.log' && grep -q 'trial: S006 shifted sonnet-high -> sonnet-medium' '$T/trial1.log' && [ \"\$(grep -c 'trial: S00' '$T/trial1.log')\" -eq 2 ]"
check "trial alternate: arms stored in loopster/.state/trial, counter persisted (3 eligible steps)" bash -c "grep -qx 'trial1 S001 shifted opus-high' loopster/.state/trial && grep -qx 'trial1 S002 control opus-high' loopster/.state/trial && grep -qx 'trial1 S004 pinned opus-medium' loopster/.state/trial && [ \"\$(cat loopster/.state/trial-seq)\" = 3 ]"
check "trial alternate: metrics rows carry tag_rung and trial_arm" python3 -c "
import json,glob; r=[json.loads(l) for l in open(glob.glob('loopster/archive/*-trial1/metrics.jsonl')[0])]
got=[(x['step'],x['rung'],x['tag_rung'],x['trial_arm']) for x in r]
assert got==[('S001','opus-medium','opus-high','shifted'),('S002','opus-high','opus-high','control'),('S003','sonnet-high','sonnet-high','pinned'),('S004','opus-medium','opus-medium','pinned'),('S005','sonnet-medium','sonnet-medium','off'),('S006','sonnet-medium','sonnet-high','shifted')], got"
check "trial: status counts no escalation for shifted steps run on their shifted rung" bash -c "python3 loopster/status.py trial1 --json | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d[\"escalations\"]==0, d[\"escalations\"]'"
cont_run trial2 "$T/trial2.log" FAKE_TOLD=0 LOOPSTER_RUNG_TRIAL=all
check "trial: a failed shifted step retries on its tagged rung (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q 'trial: S001 shifted sonnet-high -> sonnet-medium' '$T/trial2.log' && grep -q 'next attempt escalates to sonnet-high' '$T/trial2.log' && sed -n 1p '$FAKE_ARGS' | grep -q -- '--model sonnet --effort medium' && sed -n 2p '$FAKE_ARGS' | grep -q -- '--model sonnet --effort high'"
check "trial: both attempts of the shifted step keep arm shifted" python3 -c "
import json,glob; r=[json.loads(l) for l in open(glob.glob('loopster/archive/*-trial2/metrics.jsonl')[0])]
assert [(x['rung'],x['tag_rung'],x['trial_arm']) for x in r]==[('sonnet-medium','sonnet-high','shifted'),('sonnet-high','sonnet-high','shifted')], r"
check "trial: status counts the retry from the shifted rung back to the tagged rung as one escalation" bash -c "python3 loopster/status.py trial2 --json | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d[\"escalations\"]==1, d[\"escalations\"]'"

# 5a2s. kit 3.1 rung trial safety stop (S002o): after a `step done:` the runner runs trial-check; past the
# threshold it sets LOOPSTER_RUNG_TRIAL="off" in loopster/models.conf, adds an owner-queue line, commits both as
# "chore(loopster): stop rung trial" and logs "trial stopped: <why>"; the next step runs on its tagged rung.
# Fixture: an archived program "hist" with 20 shifted steps (<sd> defects) and 20 steps before the trial (2
# defects, the control arm with mode all). Run: mode all, two opus-high steps. sd=5: after S001 (shifted)
# 5/21 vs 2/20 -> stop. sd=3: 3/21 is not 50% over 2/20 -> nothing; both steps shifted.
stop_run() { # <dir> <shifted defects> <models.conf line or ""> [env …]
  local d="$1" sd="$2" line="$3"; shift 3
  newrepo "$d" && "$KIT/install.sh" "$d" >/dev/null 2>&1
  ( cd "$d" || exit 1
    sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak
    [ -n "$line" ] && echo "$line" >>loopster/models.conf
    h=loopster/archive/2026-01-01-hist; mkdir -p "$h"
    python3 - "$h" "$sd" <<'PY'
import json, sys
d, sd = sys.argv[1], int(sys.argv[2])
rows = [{"program": "hist", "step": "S%d" % i, "rung": "opus-medium", "outcome": "done", "trial_arm": "shifted", "tag_rung": "opus-high"} for i in range(1, 21)]
rows += [{"program": "hist", "step": "S%d" % i, "rung": "opus-high", "outcome": "done"} for i in range(21, 41)]
open(d + "/metrics.jsonl", "w").write("".join(json.dumps(r) + "\n" for r in rows))
open(d + "/TASKS.md", "w").write("<!-- program: hist -->\n# Loop tasks — hist\n\n## T1\n\n" + "".join("- [x] **S%d** {rung:opus-high} Build %d. Verify: true\n" % (i, i) for i in range(1, 41)))
open(d + "/PROGRESS.md", "w").write("# Loop progress log\n\n" + "".join("- Defect: important in S%d — x\n" % i for i in [21, 22] + list(range(1, sd + 1))))
PY
    git add loopster && git commit -qm fixture
    printf '# Loop tasks — tstop\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:opus-high} Alpha. Verify: true\n- [ ] **S002** {rung:opus-high} Beta. Verify: true\n' >"$T/tstop.md"
    loopster/new_program.sh tstop "$T/tstop.md" --no-start >/dev/null 2>&1
    : >"$d.args"
    env "$@" FAKE_ARGS="$d.args" LOOPSTER_CLAUDE_BIN="$T/bin/json-claude" loopster/runner.sh >/dev/null 2>&1 )
}
TS="$T/tstop1"; stop_run "$TS" 5 'LOOPSTER_RUNG_TRIAL=all'; rc=$?
check "trial stop: runner finishes (rc=$rc), loopster.log has 'trial stopped: shifted 2.4/10 vs control 1.0/10 over 21/20 steps' after S001's step done" bash -c "[ $rc -eq 0 ] && grep -A3 'step done: S001' '$TS/loopster/loopster.log' | grep -q 'trial stopped: shifted 2.4/10 vs control 1.0/10 over 21/20 steps' && [ \"\$(grep -c 'trial stopped:' '$TS/loopster/loopster.log')\" -eq 1 ]"
check "trial stop: models.conf line replaced by LOOPSTER_RUNG_TRIAL=\"off\" (the only uncommented one)" bash -c "grep -E '^[[:space:]]*(export[[:space:]]+)?LOOPSTER_RUNG_TRIAL=' '$TS/loopster/models.conf' | grep -qx 'LOOPSTER_RUNG_TRIAL=\"off\"' && [ \"\$(grep -cE '^[[:space:]]*(export[[:space:]]+)?LOOPSTER_RUNG_TRIAL=' '$TS/loopster/models.conf')\" -eq 1 ] && grep -q '^# LOOPSTER_RUNG_TRIAL=off' '$TS/loopster/models.conf'"
check "trial stop: owner-queue line" bash -c "grep -q '^- [0-9-]* · rung trial stopped · tstop · owner: shifted 2.4/10 vs control 1.0/10 over 21/20 steps; review the Quality and Trial tables, set LOOPSTER_RUNG_TRIAL in loopster/models.conf to resume · meanwhile: every step runs on its tagged rung\$' '$TS/loopster/OWNER_QUEUE.md'"
check "trial stop: one commit 'chore(loopster): stop rung trial' with models.conf and the owner queue, clean tree" bash -c "cd '$TS' && [ \"\$(git log --format=%s | grep -cx 'chore(loopster): stop rung trial')\" -eq 1 ] && git show --name-only --format= \"\$(git log --format=%h --grep='stop rung trial' -1)\" | LC_ALL=C sort | tr '\\n' ' ' | grep -qx 'loopster/OWNER_QUEUE.md loopster/models.conf ' && [ -z \"\$(git status --short)\" ] && [ ! -f loopster/.state/runner-commit ]"
check "trial stop: S001 ran shifted (opus-medium), S002 on its tagged rung (opus-high)" bash -c "sed -n 's/.*--model \\([a-z]*\\) --effort \\([a-z]*\\).*/\\1-\\2/p' '$TS.args' | tr '\\n' ' ' | grep -qx 'opus-medium opus-high '"
TS="$T/tstop2"; stop_run "$TS" 5 '' LOOPSTER_RUNG_TRIAL=all; rc=$?
check "trial stop: appends LOOPSTER_RUNG_TRIAL=\"off\" when models.conf has no uncommented line (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q 'trial stopped: shifted' '$TS/loopster/loopster.log' && tail -n 1 '$TS/loopster/models.conf' | grep -qx 'LOOPSTER_RUNG_TRIAL=\"off\"' && [ -z \"\$(cd '$TS' && git status --short)\" ]"
TS="$T/tstop3"; stop_run "$TS" 3 'LOOPSTER_RUNG_TRIAL=all'; rc=$?
check "trial stop: under the threshold nothing changes (rc=$rc): no log line, no queue, no commit, both steps shifted" bash -c "[ $rc -eq 0 ] && ! grep -q 'trial stopped' '$TS/loopster/loopster.log' && [ ! -f '$TS/loopster/OWNER_QUEUE.md' ] && ! (cd '$TS' && git log --format=%s | grep -q 'stop rung trial') && tail -n 1 '$TS/loopster/models.conf' | grep -qx 'LOOPSTER_RUNG_TRIAL=all' && sed -n 's/.*--model \\([a-z]*\\) --effort \\([a-z]*\\).*/\\1-\\2/p' '$TS.args' | tr '\\n' ' ' | grep -qx 'opus-medium opus-medium '"

}

# ==== section lean: lean worker keys, MCP allow-list, lean_settings.py (5a3-5a5)
sec_lean() {
base_repo
section_env 1
c_repo
# 5a3. kit 3.1 lean worker keys except MCP (S002e): fixture HOME with a user hook, env, statusLine and
# two enabled plugins; a project settings file. LEAN=0 changes nothing; each lean key adds its switch.
lean_fixtures
lean_run lean0 1 "$T/lean0.log" LOOPSTER_GUARD=0 LOOPSTER_WORKER_LEAN=0 LOOPSTER_TURN_BUDGET=0 LOOPSTER_WORKER_CLAUDEAI=0 LOOPSTER_WORKER_MEMORY=0 LOOPSTER_WORKER_HOOKS=0 LOOPSTER_WORKER_PLUGINS_DROP=alpha LOOPSTER_WORKER_MCP=alpha
check "lean: LOOPSTER_WORKER_LEAN=0 with the other keys set keeps today's argv and env (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -qx '<--dangerously-skip-permissions><--output-format><stream-json><--verbose><--model><sonnet><--effort><high>' '$FAKE_ARGS' && grep -qx 'memory=unset budget=0' '$FAKE_ENV' && [ ! -s '$FAKE_PLIST' ]"
lean_run lean1 2 "$T/lean1.log" LOOPSTER_WORKER_LEAN=1 LOOPSTER_WORKER_CLAUDEAI=0 LOOPSTER_WORKER_MEMORY=0 LOOPSTER_WORKER_HOOKS=0 LOOPSTER_WORKER_PLUGINS_DROP="alpha nosuch cc-plugin-extra"
check "lean: CLAUDEAI=0 puts disableClaudeAiConnectors:true and syncClaudeAiSkills:false in the settings file (rc=$rc)" python3 -c "
import json; d=json.load(open('$FAKE_SET.1'))
assert $rc==0 and d['disableClaudeAiConnectors'] is True and d['syncClaudeAiSkills'] is False, d"
check "lean: MEMORY=0 exports CLAUDE_CODE_DISABLE_AUTO_MEMORY=1" grep -qx 'memory=1 budget=50' "$FAKE_ENV"
check "lean: HOOKS=0 passes --setting-sources \"\" and --settings" bash -c "[ \"\$(grep -c -- '<--setting-sources><><--settings><$PWD/loopster/.state/worker-settings.json>' '$FAKE_ARGS')\" -eq 2 ]"
check "lean: HOOKS=0 settings are user < project merged without hooks or statusLine, plus the kit hooks (turn budget, loop guard)" python3 -c "
import json; d=json.load(open('$FAKE_SET.1')); s=json.dumps(d)
assert 'user-hook.sh' not in s and 'proj-hook.sh' not in s and 'statusLine' not in d and 'disableAllHooks' not in d, d
assert d['env']=={'FOO':'bar'} and d['permissions']['allow']==['Bash(ls)','Bash(git status)'], d
h=d['hooks']['PostToolUse']; assert list(d['hooks'])==['PostToolUse','PostToolUseFailure'] and '$PWD/loopster/turn_budget.sh' in h[0]['hooks'][0]['command'], d
assert '$PWD/loopster/guard.sh' in h[0]['hooks'][1]['command'] and '$PWD/loopster/guard.sh' in d['hooks']['PostToolUseFailure'][0]['hooks'][0]['command'], d"
check "lean: PLUGINS_DROP sets the named plugins false (settings and claude plugin list), keeps the others" python3 -c "
import json; d=json.load(open('$FAKE_SET.1'))['enabledPlugins']
assert d=={'alpha@mk':False,'beta@mk2':True,'cc-plugin-extra@builtin':False}, d"
check "lean: an unknown plugin name is logged once; claude plugin list runs once per runner" bash -c "[ \"\$(grep -c 'lean worker: plugin nosuch not enabled; ignored' '$T/lean1.log')\" -eq 1 ] && [ \"\$(wc -l <'$FAKE_PLIST')\" -eq 1 ] && [ -s '$FAKE_SET.2' ]"
lean_run lean2 1 "$T/lean2.log" LOOPSTER_GUARD=0 LOOPSTER_WORKER_LEAN=1 LOOPSTER_WORKER_HOOKS=0 LOOPSTER_TURN_BUDGET=0
check "lean: HOOKS=0 with LOOPSTER_TURN_BUDGET=0 and LOOPSTER_GUARD=0 adds disableAllHooks:true and no hooks; CLAUDEAI=1 adds nothing (rc=$rc)" python3 -c "
import json; d=json.load(open('$FAKE_SET.1'))
assert $rc==0 and d['disableAllHooks'] is True and 'hooks' not in d and 'disableClaudeAiConnectors' not in d and 'syncClaudeAiSkills' not in d, d"
lean_run lean3 1 "$T/lean3.log" LOOPSTER_WORKER_LEAN=1
check "lean: LEAN=1 alone = the kit hook only, no --setting-sources, memory kept (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -qx '<--dangerously-skip-permissions><--output-format><stream-json><--verbose><--model><sonnet><--effort><high><--settings><$PWD/loopster/.state/worker-settings.json>' '$FAKE_ARGS' && grep -qx 'memory=unset budget=50' '$FAKE_ENV' && python3 -c \"import json; d=json.load(open('$FAKE_SET.1')); assert list(d)==['hooks'], d\""

# 5a4. kit 3.1 lean MCP allow-list (S002f): fixture ~/.claude.json (user alpha, beta; project entry gamma)
# and a repo .mcp.json (delta). CLAUDEAI=0 = strict MCP config with only the kept servers; CLAUDEAI=1 =
# deniedMcpServers for the others plus enabledMcpjsonServers for kept .mcp.json servers.
printf '{"mcpServers":{"alpha":{"command":"a-srv"},"beta":{"command":"b-srv"}},"projects":{"%s":{"mcpServers":{"gamma":{"command":"g-srv"}}}}}\n' "$PWD" >"$LH/.claude.json"
printf '{"mcpServers":{"delta":{"command":"d-srv","args":["x"]}}}\n' >.mcp.json
git add .mcp.json && git commit -qm 'project mcp' -- .mcp.json
lean_run mcp1 2 "$T/mcp1.log" LOOPSTER_WORKER_LEAN=1 LOOPSTER_WORKER_CLAUDEAI=0 LOOPSTER_WORKER_MCP="alpha delta nosuch"
check "lean mcp: CLAUDEAI=0 passes --strict-mcp-config --mcp-config worker-mcp.json with only alpha and delta (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(grep -c -- '<--strict-mcp-config><--mcp-config><$PWD/loopster/.state/worker-mcp.json>' '$FAKE_ARGS')\" -eq 2 ] && python3 -c \"
import json; d=json.load(open('$FAKE_SET.mcp.1'))
assert d=={'mcpServers':{'alpha':{'command':'a-srv'},'delta':{'command':'d-srv','args':['x']}}}, d
s=json.load(open('$FAKE_SET.1')); assert 'deniedMcpServers' not in s and 'enabledMcpjsonServers' not in s, s\""
check "lean mcp: an unknown server name is logged once" bash -c "[ \"\$(grep -c 'lean worker: MCP server nosuch not configured; ignored' '$T/mcp1.log')\" -eq 1 ]"
check "lean: worker settings and MCP config (copies of user config, may hold tokens) are mode 600 (S005)" bash -c "[ -n \"\$(find loopster/.state/worker-settings.json -perm 0600)\" ] && [ -n \"\$(find loopster/.state/worker-mcp.json -perm 0600)\" ]"
lean_run mcp2 1 "$T/mcp2.log" LOOPSTER_WORKER_LEAN=1 LOOPSTER_WORKER_MCP="alpha delta nosuch"
check "lean mcp: CLAUDEAI=1 denies beta and gamma, enables delta, no strict config (rc=$rc)" bash -c "[ $rc -eq 0 ] && ! grep -q -- '--strict-mcp-config' '$FAKE_ARGS' && python3 -c \"
import json; d=json.load(open('$FAKE_SET.1'))
assert sorted(x['serverName'] for x in d['deniedMcpServers'])==['beta','gamma'] and d['enabledMcpjsonServers']==['delta'], d\""
lean_run mcp3 1 "$T/mcp3.log" LOOPSTER_WORKER_LEAN=1 LOOPSTER_WORKER_CLAUDEAI=0 LOOPSTER_WORKER_MCP=""
check "lean mcp: empty list with CLAUDEAI=0 gives {\"mcpServers\":{}} (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q -- '<--strict-mcp-config><--mcp-config>' '$FAKE_ARGS' && python3 -c \"import json; d=json.load(open('$FAKE_SET.mcp.1')); assert d=={'mcpServers':{}}, d\""
lean_run mcp4 1 "$T/mcp4.log" LOOPSTER_WORKER_LEAN=0 LOOPSTER_TURN_BUDGET=0 LOOPSTER_WORKER_CLAUDEAI=0 LOOPSTER_WORKER_MCP="alpha"
check "lean mcp: LEAN=0 adds no MCP flags (rc=$rc)" bash -c "[ $rc -eq 0 ] && ! grep -q -- 'mcp' '$FAKE_ARGS'"
rm -f "$LH/.claude.json"; git rm -q .mcp.json && git commit -qm 'drop project mcp' -- .mcp.json

# 5a5. kit 4.0 lean_settings.py (S002c): the lean worker's settings writer moved out of runner.sh's
# here-doc into a file both runners call. Fixed fixture, four argument sets: settings file, MCP config
# and messages must stay byte-identical to the here-doc's output (sha256 recorded from it before the move).
LS="$T/lsfix"; mkdir -p "$LS/home/.claude" "$LS/cfg" "$LS/repo/.claude"
printf '{"hooks":{"Stop":[{"hooks":[{"type":"command","command":"u.sh"}]}]},"env":{"A":"1"},"statusLine":{"type":"command","command":"sl"},"enabledPlugins":{"alpha@mk":true,"beta@mk2":true,"off@mk":false},"permissions":{"allow":["Bash(ls)"]},"deniedMcpServers":[{"serverName":"zeta"}]}\n' >"$LS/home/.claude/settings.json"
printf '{"permissions":{"allow":["Bash(ls)","Bash(git status)"]},"env":{"B":"2"}}\n' >"$LS/repo/.claude/settings.json"
printf '{"env":{"A":"3"},"enabledMcpjsonServers":["delta"],"hooks":{"PreToolUse":[]}}\n' >"$LS/repo/.claude/settings.local.json"
printf '{"mcpServers":{"alpha":{"command":"a"},"beta":{"command":"b"}},"projects":{"%s":{"mcpServers":{"gamma":{"command":"g"},"alpha":{"command":"a2"}}}}}\n' "$LS/repo" >"$LS/home/.claude.json"
printf '{"mcpServers":{"delta":{"command":"d","args":["x"]},"beta":{"command":"b-proj"}}}\n' >"$LS/repo/.mcp.json"
printf '{"enabledPlugins":{"gamma@mk":true}}\n' >"$LS/cfg/settings.json"
printf '{"mcpServers":{"omega":{"command":"o"}}}\n' >"$LS/cfg/.claude.json"
printf '[{"id":"cc-plugin-extra@builtin","enabled":true},{"id":"alpha@other","enabled":true},{"id":"off2@mk","enabled":false}]\n' >"$LS/plist.json"
ls_case() { # <python file> <case> <cfg dir or ''> <hook> <claudeai> <hooks> <drop> <plist> <keep>: prints the case's sha256
  local d="$LS/out.$2"; rm -rf "$d"; mkdir -p "$d"
  ( unset CLAUDE_CONFIG_DIR; [ -n "$3" ] && export CLAUDE_CONFIG_DIR="$3"
    HOME="$LS/home" python3 "$1" "$d/s.json" "$LS/repo" "$4" "$5" "$6" "$7" "$8" "$d/m.json" "$9" >"$d/msg" 2>&1 )
  { cat "$d/s.json" 2>/dev/null; echo ---; cat "$d/m.json" 2>/dev/null; echo ---; cat "$d/msg"; } | sha256sum | cut -c1-64
}
ls_all() { # <python file>: the four cases' hashes, one per line
  ls_case "$1" a "" '"/k/turn_budget.sh"' 0 0 "alpha nosuch cc-plugin-extra" "$LS/plist.json" "alpha delta nosuch"
  ls_case "$1" b "" '' 1 1 "" "" "alpha delta"
  ls_case "$1" c "" '' 1 0 "beta off" "" ""
  ls_case "$1" d "$LS/cfg" '"/k/turn_budget.sh"' 0 1 "gamma" "" "omega alpha"
}
check "lean_settings.py: four argument sets give byte-identical settings, MCP config and messages to the runner.sh here-doc" \
  bash -c "[ \"\$(printf '%s\n' \$*)\" = '929cbea9a7fe158fb848ef6f302803ac5145bbb3f2d6c7478d63121f301a392a
163364790970390faccdd1463bf8aef66273d6d4b5b45a33fa227cbdfc7e0932
ec379c97047dcdb626a00754b8320a0f01cc7a298c34d7ba69330eec80c8a5eb
98b276069bb302b73f34c4a817940eac68d53f649c3d5427ea3ab55829a486c8' ]" _ $(ls_all "$KIT/lean_settings.py")
check "lean_settings.py: runner.sh calls the file (no here-doc left), install.sh copies it" bash -c "grep -q 'lean_settings.py' '$KIT/runner.sh' && ! grep -q \"<<'PY'\" '$KIT/runner.sh' && [ -x loopster/lean_settings.py ]"
d="$LS/out.e"; mkdir -p "$d"
python3 "$KIT/lean_settings.py" "$d/s.json" "$LS/repo" '& pwsh -File x.ps1' 1 1 "" "" "$d/m.json" "" powershell >/dev/null 2>&1
check "lean_settings.py: an optional 10th argument sets the hook's shell (runner.ps1: powershell)" python3 -c "
import json; h=json.load(open('$d/s.json'))['hooks']['PostToolUse'][0]['hooks'][0]
assert h=={'type':'command','command':'& pwsh -File x.ps1','shell':'powershell'}, h"

}

# ==== section sandbox: sandboxed workers in runner.sh (5a6)
sec_sandbox() {
base_repo
section_env 1
c_repo
lean_fixtures
# 5a6. kit 4.0 sandbox in runner.sh (S027, FEATURES § 1.8): off = the 3.x argv byte for byte and no sandbox.py
# call; repo = the real loopster/engine/sandbox.py (fake bwrap/socat, stand-in claude --version) drops
# --dangerously-skip-permissions, adds --permission-mode dontAsk and merges its settings into the one --settings
# file; a failing check logs the wait, adds one owner-queue line and starts no worker until it passes.
mkdir -p "$T/sbin"
printf '#!/usr/bin/env bash\nc=%q\nn=$(( $(cat "$c" 2>/dev/null || echo 0) + 1 )); echo $n >"$c"\n[ "$n" -le "${FAKE_BWRAP_FAILS:-0}" ] && { echo "bwrap: setting up uid map: Permission denied" >&2; exit 1; }\nexit 0\n' "$T/sbin/bwrap.n" >"$T/sbin/bwrap"
printf '#!/usr/bin/env bash\nexit 0\n' >"$T/sbin/socat"; chmod +x "$T/sbin/bwrap" "$T/sbin/socat"
sed -i.bak 's|^if \[ "\$1" = plugin \]|[ "$1" = --version ] \&\& { echo "2.1.400 (Claude Code)"; exit 0; }\nif [ "$1" = plugin ]|' "$T/bin/lean-claude" && rm -f "$T/bin/lean-claude.bak"
lean_run sbx0 1 "$T/sbx0.log" LOOPSTER_SANDBOX=off LOOPSTER_TURN_BUDGET=0 LOOPSTER_GUARD=0
check "sandbox off: worker argv byte-identical to 3.x, no sandbox line in the log (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -qx '<--dangerously-skip-permissions><--output-format><stream-json><--verbose><--model><sonnet><--effort><high>' '$FAKE_ARGS' && [ \"\$(wc -l <'$FAKE_ARGS')\" -eq 1 ] && ! grep -q 'sandbox' '$T/sbx0.log'"
lean_run sbx3 1 "$T/sbx3.log" LOOPSTER_SANDBOX=off LOOPSTER_TURN_BUDGET=0 FAKE_SBX_FAILS=2 ENV_BACKOFF_MAX=1s
check "sandbox start refused by Claude Code (S028a): environment fault of kind sandbox per refusal, then the step runs (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(grep -c 'environment fault (sandbox: sandbox required but unavailable: sandbox is enabled' '$T/sbx3.log')\" -eq 2 ] && [ \"\$(wc -l <'$FAKE_ARGS')\" -eq 3 ] && grep -q 'step done: S001 \\[sbx3\\]' '$T/sbx3.log'"
check "sandbox start refused: metrics show 2 env_fault attempts of kind sandbox and no failed attempt" python3 -c "
import glob, json
r=[json.loads(l) for f in glob.glob('loopster/archive/*-sbx3/metrics.jsonl') for l in open(f) if l.strip()]
r=[x for x in r if x.get('step')=='S001']
assert [x.get('env_kind') for x in r if x.get('outcome')=='env_fault']==['sandbox','sandbox'], r
assert not [x for x in r if x.get('outcome') not in ('env_fault','done')], r"
check "sandbox: install.sh ships loopster/engine/ (sandbox.py, common.py, __init__.py)" bash -c "[ -f loopster/engine/sandbox.py ] && [ -f loopster/engine/common.py ] && [ -f loopster/engine/__init__.py ]"
if [ "$(uname -s)" = Linux ]; then
  rm -f "$T/sbin/bwrap.n"
  lean_run sbx1 1 "$T/sbx1.log" PATH="$T/sbin:$PATH" LOOPSTER_SANDBOX=repo LOOPSTER_SANDBOX_NET=github.com
  check "sandbox repo: no --dangerously-skip-permissions, --permission-mode dontAsk, exactly one --settings (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(wc -l <'$FAKE_ARGS')\" -eq 1 ] && ! grep -q 'dangerously' '$FAKE_ARGS' && grep -q '<--permission-mode><dontAsk>' '$FAKE_ARGS' && [ \"\$(grep -o '<--settings>' '$FAKE_ARGS' | wc -l)\" -eq 1 ] && grep -q 'sandbox: repo\$' '$T/sbx1.log'"
  check "sandbox repo: the --settings file holds sandbox, permissions and the turn-budget hook" python3 -c "
import json; d=json.load(open('$FAKE_SET.1'))
assert d['sandbox']['enabled'] is True and d['sandbox']['network']['allowedDomains']==['github.com'], d
assert 'Bash' in d['permissions']['allow'] and 'Agent' in d['permissions']['deny'], d
assert 'PostToolUse' in d['hooks'], d"
  check "sandbox repo: metrics record the mode" bash -c "cat loopster/archive/*-sbx1/metrics.jsonl | grep '\"step\": *\"S001\"' | grep -q '\"sandbox\": *\"repo\"'"
  rm -f "$T/sbin/bwrap.n"
  lean_run sbx2 1 "$T/sbx2.log" PATH="$T/sbin:$PATH" LOOPSTER_SANDBOX=repo FAKE_BWRAP_FAILS=3 ENV_BACKOFF_MAX=1s
  check "sandbox check failing: one 'unavailable … waiting' line, the 3.x wait line per wait, no worker until it passes (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(grep -c 'sandbox: unavailable (bubblewrap cannot start a sandbox (bwrap: setting up uid map: Permission denied; ' '$T/sbx2.log')\" -eq 1 ] && [ \"\$(grep -c 'environment fault (sandbox: bubblewrap cannot start' '$T/sbx2.log')\" -eq 3 ] && grep -A3 'wait 3)' '$T/sbx2.log' | grep -q 'sandbox: repo' && [ \"\$(wc -l <'$FAKE_ARGS')\" -eq 1 ] && grep -q 'step done: S001 \\[sbx2\\]' '$T/sbx2.log'"
  check "sandbox check failing: one owner-queue line naming the mode and reason" bash -c "[ \"\$(grep -c '· sandbox repo unavailable: bubblewrap cannot start a sandbox .* · sbx2 · owner: install what is missing or set LOOPSTER_SANDBOX=off · meanwhile: nothing runs\$' loopster/OWNER_QUEUE.md)\" -eq 1 ]"
  check "sandbox check failing: the runner commits the owner-queue line (clean tree)" bash -c "git log --format=%s -- loopster/OWNER_QUEUE.md | grep -qx 'chore(loopster): sandbox repo unavailable \\[sbx2\\]' && [ -z \"\$(git status --short -- loopster/OWNER_QUEUE.md)\" ]"
fi

}

# ==== section metrics: worker stream, metrics, calibration, rung trial tables (5b, 5c)
sec_metrics() {
base_repo
section_env 2
c_repo
# 5b. kit 3.0: the worker streams (stream-json). A recorded stream of one run and the json form of the same
# run: extract gives the same text and info; `live` sums tokens so far (deduplicated by message.id, last
# usage wins, subagents included); a stream without a result event (killed worker) records the live sum.
SJ="$T/sj"; mkdir -p "$SJ/m-live" "$SJ/m-res"
RES='{"type":"result","subtype":"success","is_error":false,"num_turns":4,"result":"did it\nSTEP_DONE S001","session_id":"sess-sj","total_cost_usd":0.5,"usage":{"input_tokens":10,"output_tokens":20,"cache_creation_input_tokens":30,"cache_read_input_tokens":40},"modelUsage":{"m-main":{"inputTokens":10,"outputTokens":20,"cacheReadInputTokens":40,"cacheCreationInputTokens":30,"costUSD":0.4},"m-sub":{"inputTokens":1,"outputTokens":2,"cacheReadInputTokens":3,"cacheCreationInputTokens":4,"costUSD":0.1}}}'
cat >"$SJ/events" <<'EOF'
{"type":"system","subtype":"init","session_id":"sess-sj","model":"m-main","tools":[]}
{"type":"assistant","message":{"id":"msg_1","model":"m-main","role":"assistant","content":[{"type":"text","text":"working"}],"usage":{"input_tokens":5,"output_tokens":1,"cache_creation_input_tokens":10,"cache_read_input_tokens":0}},"parent_tool_use_id":null,"session_id":"sess-sj"}
{"type":"assistant","message":{"id":"msg_1","model":"m-main","role":"assistant","content":[{"type":"tool_use","id":"tu1","name":"Task","input":{}}],"usage":{"input_tokens":5,"output_tokens":7,"cache_creation_input_tokens":10,"cache_read_input_tokens":0}},"parent_tool_use_id":null,"session_id":"sess-sj"}
{"type":"stream_event","event":{"type":"message_start"},"session_id":"sess-sj"}
{"type":"assistant","message":{"id":"msg_2","model":"m-sub","role":"assistant","content":[{"type":"text","text":"sub"}],"usage":{"input_tokens":1,"output_tokens":2,"cache_creation_input_tokens":4,"cache_read_input_tokens":3}},"parent_tool_use_id":"tu1","session_id":"sess-sj"}
warning: a line on stderr
{"type":"user","message":{"role":"user","content":[{"type":"tool_result","tool_use_id":"tu1","content":"API Error: 529 overloaded. You have hit your usage limit · resets 3pm"}]},"parent_tool_use_id":null,"session_id":"sess-sj"}
{"type":"assistant","message":{"id":"msg_3","model":"m-main","role":"assistant","content":[{"type":"text","text":"done"}],"usage":{"input_tokens":2,"output_tokens":3,"cache_creation_input_tokens":0,"cache_read_input_tokens":20}},"parent_tool_use_id":null,"session_id":"sess-sj"}
EOF
{ cat "$SJ/events"; printf '%s\n' "$RES"; } >"$SJ/stream.raw"
{ echo 'warning: a line on stderr'; printf '%s\n' "$RES"; } >"$SJ/json.raw"
cp "$SJ/events" "$SJ/killed.raw"
{ cat "$SJ/events"; printf '%s\n' "$RES" | sed -e 's/"is_error":false/"is_error":true/' -e 's/"result":"[^"]*"/"result":"You have hit your usage limit · resets 11:59pm (UTC)"/'; } >"$SJ/limit.raw"
for f in stream json killed limit; do python3 loopster/metrics.py extract "$SJ/$f.raw" "$SJ/$f.txt" "$SJ/$f.info"; done
check "stream-json: extract gives the same text and info as the json form of the same run" bash -c "cmp -s '$SJ/stream.txt' '$SJ/json.txt' && cmp -s <(grep -v '^base_context=\|^rw_json=' '$SJ/stream.info') <(grep -v '^rw_json=' '$SJ/json.info') && [ \"\$(cat '$SJ/stream.txt')\" = \"\$(printf 'warning: a line on stderr\\ndid it\\nSTEP_DONE S001')\" ] && grep -qx 'tokens_total=110' '$SJ/stream.info' && grep -qx 'session_id=sess-sj' '$SJ/stream.info'"
check "readwork: extract writes rw_json (stream turns without a transcript: rw_source stream; json form and killed-without-events: none) (4.2 S041)" bash -c "CLAUDE_CONFIG_DIR='$SJ/no-cfg' python3 loopster/metrics.py extract '$SJ/stream.raw' '$SJ/rw.txt' '$SJ/rw.info' && grep -q '^rw_json={.*\"rw_source\":\"stream\"' '$SJ/rw.info' && grep -q '^rw_json={.*\"rw_source\":\"none\"' '$SJ/json.info' && grep -q '^rw_json=' '$SJ/killed.info' && [ -f loopster/engine/readwork.py ]"
check "stream-json: live sums tokens so far, deduplicated by message.id (last usage wins), subagents included" bash -c "[ \"\$(python3 loopster/metrics.py live '$SJ/stream.raw')\" = '57 m-main,m-sub' ] && [ \"\$(python3 loopster/metrics.py live '$SJ/killed.raw')\" = '57 m-main,m-sub' ] && [ \"\$(python3 loopster/metrics.py live '$SJ/json.raw')\" = '0 -' ] && [ \"\$(python3 loopster/metrics.py live '$SJ/missing.raw')\" = '0 -' ]"
python3 loopster/metrics.py record "$SJ/m-live" "$SJ/killed.info" step=S001 outcome=killed rc=124
python3 loopster/metrics.py record "$SJ/m-res" "$SJ/stream.info" step=S001 outcome=done rc=0
check "stream-json: killed worker (no result event) → text only non-JSON lines; live sum recorded, tokens_source=live" python3 -c "
import json; t=open('$SJ/killed.txt').read(); assert t=='warning: a line on stderr\n', repr(t)
assert 'json=0' in open('$SJ/killed.info').read().split()
r=json.loads(open('$SJ/m-live/metrics.jsonl').read()); assert r['tokens_total']==57 and r['tokens_source']=='live' and r['cost_usd'] is None, r
assert r['per_model']['m-main']['total']==47 and r['per_model']['m-sub']['total']==10 and r['tokens']['cache_read']==23, r
q=json.loads(open('$SJ/m-res/metrics.jsonl').read()); assert q['tokens_total']==110 and q['tokens_source']=='result' and q['session_id']=='sess-sj', q"
# 5c. kit 3.1 metrics (S002g): base_context = input + cache creation + cache read of the first assistant
# event (result and live paths; none without assistant events); record keeps base_context and continues as ints
check "metrics: extract writes base_context of the first assistant event (5+10+0), also for a killed worker" bash -c "grep -qx 'base_context=15' '$SJ/stream.info' && grep -qx 'base_context=15' '$SJ/killed.info' && ! grep -q '^base_context=' '$SJ/json.info'"
mkdir -p "$SJ/m-bc"; python3 loopster/metrics.py record "$SJ/m-bc" "$SJ/stream.info" step=S001 outcome=done continues=2
python3 loopster/metrics.py record "$SJ/m-bc" "$SJ/json.info" step=S001 outcome=done continues=x
check "metrics: record stores base_context and continues as ints (absent base_context not written)" python3 -c "
import json; r=[json.loads(l) for l in open('$SJ/m-bc/metrics.jsonl')]
assert r[0]['base_context']==15 and r[0]['continues']==2, r[0]
assert 'base_context' not in r[1] and r[1]['continues'] is None, r[1]
q=json.loads(open('$SJ/m-live/metrics.jsonl').read()); assert q['base_context']==15, q"
check "stream-json: a usage limit in the result is still detected; limit or API-error text inside events is not" bash -c "tail -n 5 '$SJ/limit.txt' | grep -qiE '(hit|reached|exceeded) your .*limit|usage limit|rate limit' && grep -qx 'is_error=1' '$SJ/limit.info' && ! grep -qiE 'limit|API Error' '$SJ/killed.txt' '$SJ/stream.txt'"
# end to end: the runner names the raw file in loopster/.state/current (out=); a worker killed at the safety
# cap records the live sum (tokens_source=live), the finished retry the result's (tokens_source=result)
cat >"$T/bin/skill-claude" <<'EOF'
#!/usr/bin/env bash
n=$(( $(cat "$FAKE_N" 2>/dev/null || echo 0) + 1 )); echo "$n" >"$FAKE_N"
if [ "$n" -eq 1 ]; then
  printf '{"type":"system","subtype":"init","session_id":"sess-k"}\n'
  printf '{"type":"assistant","message":{"id":"msg_k1","model":"m-main","usage":{"input_tokens":1,"output_tokens":1,"cache_creation_input_tokens":0,"cache_read_input_tokens":0}}}\n'
  printf '{"type":"assistant","message":{"id":"msg_k1","model":"m-main","usage":{"input_tokens":1,"output_tokens":9,"cache_creation_input_tokens":0,"cache_read_input_tokens":200}}}\n'
  o="$(sed -n 's/^out=//p' loopster/.state/current)"
  { [ -f "$o" ] && echo "out=ok"; python3 loopster/metrics.py live "$o"; } >"$FAKE_LIVE" 2>&1
  sleep 30
fi
FAKE_ARGS=/dev/null exec "$JSON_CLAUDE" "$@"
EOF
chmod +x "$T/bin/skill-claude"
printf '# Loop tasks — skl\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:opus-high} Killed once. Verify: true\n' >"$T/skl.md"
loopster/new_program.sh skl "$T/skl.md" --no-start >/dev/null 2>&1; rm -f "$T/skl.n"
LOOPSTER_CLAUDE_BIN="$T/bin/skill-claude" JSON_CLAUDE="$T/bin/json-claude" FAKE_N="$T/skl.n" FAKE_LIVE="$T/skl.live" ITERATION_TIMEOUT=3s loopster/runner.sh >/dev/null 2>&1; rc=$?
check "stream-json: current names the running attempt's raw file (out=); live reads it mid-run" bash -c "[ \"\$(cat '$T/skl.live')\" = \"\$(printf 'out=ok\\n210 m-main')\" ]"
check "stream-json: safety-cap kill records the live sum, the retry the result (rc=$rc)" python3 -c "
import json,glob; r=[json.loads(l) for l in open(glob.glob('loopster/archive/*-skl/metrics.jsonl')[0])]
assert [(x['outcome'],x['tokens_total'],x['tokens_source']) for x in r]==[('killed',210,'live'),('done',110,'result')], r"

# estimates: tag beats calibration beats defaults; calibration after 5 finished samples
mkdir -p "$T/cal"; for i in 1 2 3 4 5; do echo '{"rung":"sonnet-medium","outcome":"done","secs":100,"tokens_total":1000}' >>"$T/cal/metrics.jsonl"; done
check "estimate: calibrated median after 5 samples" bash -c "[ \"\$(python3 loopster/metrics.py estimate '$T/cal' sonnet-medium)\" = '100 1000 calibrated(5)' ]"
check "estimate: step tag overrides calibration" bash -c "[ \"\$(python3 loopster/metrics.py estimate '$T/cal' sonnet-medium '{rung:sonnet-medium est:3m tok:2M}')\" = '180 2000000 tag' ]"
check "estimate: default guess for an uncalibrated rung" bash -c "python3 loopster/metrics.py estimate '$T/cal' opus-high | grep -q ' default$'"
# calibration table (S002h): unit = done row + its continue rows (same program, step, attempt); other outcomes
# ignored; active + archived metrics; p75 = statistics.quantiles inclusive; few data under 5 done steps
CB="$T/calib/loopster"; mkdir -p "$CB/archive/2026-01-01-p0"; cp loopster/status.py loopster/metrics.py loopster/os_compat.py "$CB/"; cp -r loopster/engine "$CB/"
cbrow() { printf '{"program":"%s","step":"%s","attempt":%s,"rung":"%s","outcome":"%s","secs":%s,"tokens_total":%s,"num_turns":%s}\n' "$@"; }
{ cbrow p1 S1 1 opus-high done 600 1000000 10; cbrow p1 S1 1 opus-high continue 120 500000 5
  cbrow p1 S2 1 opus-high done 300 2000000 20; cbrow p1 S2 2 opus-high continue 9999 9000000 99
  cbrow p1 S3 0 opus-high failed 5000 7000000 70; cbrow p1 S3 1 opus-high done 900 3000000 30
  cbrow p1 S4 1 opus-high done 1200 4000000 40; } >"$CB/metrics.jsonl"
{ cbrow p0 S5 1 opus-high done 480 5000000 52; cbrow p0 S6 1 opus-high done 720 6000000 61
  cbrow p0 S7 1 sonnet-high done 300 0 0; cbrow p0 S8 1 sonnet-high done 600 2000000 8; } >"$CB/archive/2026-01-01-p0/metrics.jsonl"
(cd "$T/calib" && python3 loopster/status.py --calibration --json >"$T/calib.json" 2>&1; python3 loopster/status.py --calibration >"$T/calib.md" 2>&1)
check "calibration JSON: medians and p75 per rung, continue joined, failed and unjoined rows ignored, few data" python3 -c "
import json; d=json.load(open('$T/calib.json'))
assert [r['rung'] for r in d]==['sonnet-high','opus-high'], d
s,o=d
assert o=={'rung':'opus-high','provider':'claude','model':'opus','effort':'high','tier':'t5','done':6,'minutes_median':12.0,'minutes_p75':14.25,'tokens_median':3500000,'tokens_p75':4750000,'turns_median':35,'turns_p75':49,'cost_median':None,'few_data':False}, o
assert s=={'rung':'sonnet-high','provider':'claude','model':'sonnet','effort':'high','tier':'t3','done':2,'minutes_median':7.5,'minutes_p75':8.75,'tokens_median':2000000,'tokens_p75':2000000,'turns_median':8,'turns_p75':8,'cost_median':None,'few_data':True}, s"
check "calibration Markdown: header columns and rows" bash -c "grep -qxF '| Rung | Tier | Done | Min median | Min p75 | Tokens median | Tokens p75 | Turns median | Turns p75 | Cost | Note |' '$T/calib.md' && grep -qxF '| opus · high | t5 | 6 | 12.0 | 14.2 | 3.5M | 4.8M | 35 | 49 | n/a |  |' '$T/calib.md' && grep -qxF '| sonnet · high | t3 | 2 | 7.5 | 8.8 | 2.0M | 2.0M | 8 | 8 | n/a | few data |' '$T/calib.md'"
rm -f "$CB/metrics.jsonl"; rm -rf "$CB/archive"
check "calibration without data: the no-data line" bash -c "(cd '$T/calib' && python3 loopster/status.py --calibration) | grep -qxF 'no finished steps yet: use the defaults in loopster/TASKS.template.md'"

# Quality table (S002l, docs/lean-workers.md § Quality): active + archived PROGRESS/metrics/TASKS; a defect counts
# against the named step of the same program, through the rung of its done row; unknown / unfinished -> totals line.
# Hand computation: opus-high done p1 S1,S2 (retry: S1 handoff) -> 50.0%, crit 1 -> 5.0, imp 1 -> 5.0;
# sonnet-medium done p1 S2a, p0 S1,S2 (retries: S2a killed, p0 S2 no_progress; continue/limit not) -> 66.7%,
# crit 0 -> 0.0, imp 2 (p1 S2a, p0 S1) -> 6.7; not attributed 2 (unknown, unfinished S3); follow-ups 1 (S2a; not S4a:
# S4 mentions review steps but its name, the text before the first ": ", is not a review).
QB="$T/qual/loopster"; mkdir -p "$QB/archive/2026-01-01-0001-p0"; cp loopster/status.py loopster/metrics.py loopster/os_compat.py "$QB/"
qrow() { printf '{"program":"%s","step":"%s","rung":"%s","outcome":"%s","secs":60,"tokens_total":1000}\n' "$@"; }
{ qrow p1 S1 sonnet-high handoff; qrow p1 S1 opus-high done; qrow p1 S2 opus-high done
  qrow p1 S2a sonnet-medium killed; qrow p1 S2a sonnet-medium continue; qrow p1 S2a sonnet-medium limit
  qrow p1 S2a sonnet-medium done; qrow p1 S3 sonnet-medium blocked; } >"$QB/metrics.jsonl"
printf '<!-- program: p1 -->\n# Loop tasks — p1\n\n## T1 — Work\n\n- [x] **S1** {rung:opus-high} Build a. Verify: true\n- [x] **S2** {rung:opus-high} Review the a work. Verify: true\n- [x] **S2a** {rung:sonnet-medium} Fix the finding. Verify: true\n- [ ] **S3** {rung:sonnet-medium} Build c. Verify: true\n- [ ] **S4** {rung:opus-high} Design x: expand into steps, then review steps. Verify: true\n- [ ] **S4a** {rung:sonnet-high} Build x. Verify: true\n' >"$QB/TASKS.md"
printf '# Loop progress log\n\n```\n- Defect: <critical|important> in <step id> — <one line>\n```\n\n### S2 — DONE\n- Defect: critical in S1 — wrong total\n- Defect: Important in S1 - missing check\n- Defect: important in unknown — old bug\n### S3 — INCOMPLETE\n- Defect: critical in S3 — half done\n### S2a — DONE\n- Defect: important in S2a — typo in fix\n' >"$QB/PROGRESS.md"
{ qrow p0 S1 sonnet-medium done; qrow p0 S2 sonnet-medium no_progress; qrow p0 S2 sonnet-medium done; } >"$QB/archive/2026-01-01-0001-p0/metrics.jsonl"
printf '<!-- program: p0 -->\n# Loop tasks — p0\n\n## T1\n\n- [x] **S1** {rung:sonnet-medium} Build b. Verify: true\n- [x] **S2** {rung:sonnet-medium} Build d. Verify: true\n' >"$QB/archive/2026-01-01-0001-p0/TASKS.md"
printf '# Loop progress log\n\n### S2 — DONE\n- Defect: important in S1 — off by one\n' >"$QB/archive/2026-01-01-0001-p0/PROGRESS.md"
(cd "$T/qual" && python3 loopster/status.py --json >"$T/qual.json" 2>&1; python3 loopster/status.py >"$T/qual.md" 2>&1)
check "quality JSON: retry rate, Critical /10, Important /10 per rung; unattributed defects and review follow-ups" python3 -c "
import json; q=json.load(open('$T/qual.json'))['quality']
assert q['rows']==[{'rung':'sonnet-medium','done':3,'retries':2,'retry_rate':66.7,'critical':0,'important':2,'critical_per_10':0.0,'important_per_10':6.7},
 {'rung':'opus-high','done':2,'retries':1,'retry_rate':50.0,'critical':1,'important':1,'critical_per_10':5.0,'important_per_10':5.0}], q
assert q['defects_unattributed']==2 and q['followups_by_reviews']==1, q"
check "quality Markdown: heading, rows and totals line" bash -c "grep -qxF '**Quality**' '$T/qual.md' && grep -qxF '| Rung | Done | Retry rate | Critical /10 | Important /10 |' '$T/qual.md' && grep -qxF '| sonnet · medium | 3 | 66.7% | 0.0 | 6.7 |' '$T/qual.md' && grep -qxF '| opus · high | 2 | 50.0% | 5.0 | 5.0 |' '$T/qual.md' && grep -qF 'defects not attributed: 2 (unknown or unfinished steps)' '$T/qual.md' && grep -qF 'follow-ups inserted by reviews: 1' '$T/qual.md'"

# Trial table and trial check (S002n, docs/lean-workers.md § Rung trial): per arm of the step's done row (rows
# without trial_arm = off); per-step tokens / cost = sums over all the step's rows; defects through the done row.
# Hand computation: shifted S1..S20 (S1 = handoff 500 + done 1000 -> 1500, $0.15; Si = 1000*i, $0.1*i) -> done 20,
# retries 1 = 5.0%, median tokens (10000+11000)/2 = 10500, median cost (1.0+1.1)/2 = 1.05; control S21..S40 (2000,
# $0.5) -> median 2000, $0.5; off S41 (3000, $0.3). Defects: control 2 -> 1.0/10; shifted 5 -> 2.5/10 > 1.5 x 1.0 and
# 5 - 0.1 x 20 = 3 >= 2 -> stop; shifted 3 -> 1.5/10, not more than 50% over -> nothing.
TB="$T/trialt/loopster"; mkdir -p "$TB"; cp loopster/status.py loopster/metrics.py loopster/os_compat.py "$TB/"
python3 - "$TB" <<'PY'
import json, sys
d = sys.argv[1]
rows = [{"program": "p1", "step": "S1", "rung": "sonnet-high", "outcome": "handoff", "tokens_total": 500, "cost_usd": 0.05, "trial_arm": "shifted", "tag_rung": "opus-medium"}]
for i in range(1, 21):
    rows.append({"program": "p1", "step": "S%d" % i, "rung": "sonnet-high", "outcome": "done", "tokens_total": 1000 * i, "cost_usd": round(0.1 * i, 2), "trial_arm": "shifted", "tag_rung": "opus-medium"})
    rows.append({"program": "p1", "step": "S%d" % (i + 20), "rung": "opus-medium", "outcome": "done", "tokens_total": 2000, "cost_usd": 0.5, "trial_arm": "control", "tag_rung": "opus-medium"})
rows.append({"program": "p1", "step": "S41", "rung": "opus-high", "outcome": "done", "tokens_total": 3000, "cost_usd": 0.3})
open(d + "/metrics.jsonl", "w").write("".join(json.dumps(r) + "\n" for r in rows))
steps = ["S%d" % i for i in range(1, 42)]
open(d + "/TASKS.md", "w").write("<!-- program: p1 -->\n# Loop tasks — p1\n\n## T1\n\n" + "".join("- [x] **%s** {rung:opus-medium} Build %s. Verify: true\n" % (s, s) for s in steps))
PY
trial_progress() { { printf '# Loop progress log\n\n### S21 — DONE\n- Defect: critical in S21 — a\n- Defect: important in S22 — b\n'
  for i in $(seq 1 "$1"); do printf -- '- Defect: important in S%s — c\n' "$i"; done; } >"$TB/PROGRESS.md"; }
trial_progress 5
(cd "$T/trialt" && python3 loopster/status.py --json >"$T/trial.json" 2>&1; python3 loopster/status.py >"$T/trial.md" 2>&1)
check "trial JSON: per arm done, retry rate, Crit+Imp /10, median tokens and cost per step" python3 -c "
import json; t=json.load(open('$T/trial.json'))['trial']
assert t['rows']==[{'arm':'shifted','done':20,'retries':1,'retry_rate':5.0,'defects':5,'defects_per_10':2.5,'median_tokens':10500,'median_cost':1.05},
 {'arm':'control','done':20,'retries':0,'retry_rate':0.0,'defects':2,'defects_per_10':1.0,'median_tokens':2000,'median_cost':0.5},
 {'arm':'off','done':1,'retries':0,'retry_rate':0.0,'defects':0,'defects_per_10':0.0,'median_tokens':3000,'median_cost':0.3}], t"
check "trial Markdown: heading and rows" bash -c "grep -qxF '**Trial**' '$T/trial.md' && grep -qxF '| Arm | Done | Retry rate | Crit+Imp /10 | Median tokens / step | Median cost / step |' '$T/trial.md' && grep -qxF '| shifted | 20 | 5.0% | 2.5 | 10k | \$1.05 |' '$T/trial.md' && grep -qxF '| control | 20 | 0.0% | 1.0 | 2k | \$0.50 |' '$T/trial.md'"
check "trial-check past the threshold prints stop <why>" bash -c "[ \"\$(LOOPSTER_RUNG_TRIAL= python3 '$TB/metrics.py' trial-check '$TB' alternate)\" = 'stop shifted 2.5/10 vs control 1.0/10 over 20/20 steps' ]"
trial_progress 3
check "trial-check just under the threshold prints nothing" bash -c "out=\$(python3 '$TB/metrics.py' trial-check '$TB' alternate) && [ -z \"\$out\" ]"
trial_progress 5; grep -v '"step": "S40"' "$TB/metrics.jsonl" >"$TB/m2"; mv "$TB/m2" "$TB/metrics.jsonl"
check "trial-check with fewer than 20 control steps prints nothing" bash -c "out=\$(python3 '$TB/metrics.py' trial-check '$TB' alternate) && [ -z \"\$out\" ]"

# current step in the table while a step runs
printf '# Loop tasks — cur\n\n## Context loading\n- none\n\n## T7 — Current area\n\n- [ ] **S001** {rung:sonnet-medium est:10m tok:1M} First thing to do. Verify: true\n- [ ] **S002** Second. Verify: true\n' >"$T/cur.md"
loopster/new_program.sh cur "$T/cur.md" --no-start >/dev/null 2>&1
mkdir -p loopster/.state; printf 'program=cur\nstep=S001\nrung=sonnet-high\nbase_rung=sonnet-medium\nattempt=2\nresumed=0\nstarted=%s\n' $(( $(date +%s) - 300 )) >loopster/.state/current
(exec 9>loopster/.lock; flock 9; exec sleep 60) & hold=$!; sleep 1
python3 loopster/status.py >"$T/cur.txt" 2>&1
python3 loopster/status.py --steps >"$T/steps.txt" 2>&1; loopster/start.sh --steps --all-steps >"$T/steps-all.txt" 2>&1
NO_COLOR=1 python3 loopster/dashboard.py --once >"$T/dash.txt" 2>&1
NO_COLOR=1 python3 loopster/dashboard.py --once --pending >"$T/dash-pending.txt" 2>&1
python3 loopster/status.py --json >"$T/cur.json" 2>&1
(cd loopster && python3 -B -c "
import dashboard as d, json, os
st = json.load(open('$T/cur.json'))
old = {'remaining_list': [{k: v for k, v in x.items() if k not in ('est_tokens', 'section')} for x in st['remaining_list']]}
print(json.dumps(d.pending_steps(os.path.dirname(os.getcwd()), old)))
" >"$T/dash-fallback.json" 2>&1)
kill "$hold" 2>/dev/null; wait "$hold" 2>/dev/null
check "status --steps: steps finished, the running step, the remaining steps" bash -c "grep -qE '^- \\*\\*Finished:\\*\\* (0 / 2 \\(0%\\)|[0-9]+ / [0-9]+ steps of the build .* this program \\([0-9]+ of [0-9]+\\): 0 / 2 \\(0%\\))$' '$T/steps.txt' && grep -qxF -- '- **Running:** S001 — First thing to do · sonnet · high, attempt 2 · 5m of ~10m [retry]' '$T/steps.txt' && grep -qE '^- \\*\\*Remaining:\\*\\* 1 (in this program )?after the running step' '$T/steps.txt' && grep -q '^  - S002 — Second (opus · medium, ~' '$T/steps.txt' && ! grep -qxF '**Done**' '$T/steps.txt'"
check "dashboard --once: header, running program, running step with its clock, completion" bash -c "grep -q 'LOOPSTER  ·  .* DASHBOARD' '$T/dash.txt' && grep -q 'runner running' '$T/dash.txt' && grep -qE '5  Step +S001 · First thing to do' '$T/dash.txt' && grep -qE '6  Step time +[0-9]{2}:[0-9]{2}:[0-9]{2}' '$T/dash.txt' && grep -qE '4  Program completion .* 0 / 2 steps' '$T/dash.txt' && grep -q '^TOKENS' '$T/dash.txt' && grep -qE '12 Spent in total' '$T/dash.txt' && ! grep -q Traceback '$T/dash.txt'"
check "dashboard --once: panel 21 lists the pending step with model, effort, expected time, tokens and phase heading" bash -c "grep -qE '21 Pending steps +1 steps +expected [0-9]' '$T/dash.txt' && grep -qxF '  ── T7 — Current area' '$T/dash.txt' && grep -qE '^  S002 +opus +medium +[0-9hm ]+ +[0-9.]+[kMB]? +Second \\[todo\\]$' '$T/dash.txt' && grep -q 'p lists every pending step' '$T/dash.txt'"
check "dashboard --once --pending: the pending-steps view" bash -c "grep -qE '^  S002 +opus +medium ' '$T/dash-pending.txt' && grep -q 'p back' '$T/dash-pending.txt' && ! grep -q '^TOKENS' '$T/dash-pending.txt' && ! grep -q Traceback '$T/dash-pending.txt'"
check "status --json: remaining_list carries est_tokens and section" python3 -c "
import json; r=json.load(open('$T/cur.json'))['remaining_list']
assert len(r)==1 and r[0]['id']=='S002' and r[0]['est_tokens'] > 0 and r[0]['section']=='T7 — Current area', r"
check "dashboard fallback for an older status.py: tokens and section from TASKS.md and metrics" python3 -c "
import json; r=json.load(open('$T/dash-fallback.json')); c=json.load(open('$T/cur.json'))['remaining_list']
assert r[0]['section']=='T7 — Current area' and r[0]['est_tokens']==c[0]['est_tokens'], (r, c)"
check "statusline.py saves rate_limits and prints the plan line" bash -c "echo '{\"rate_limits\":{\"five_hour\":{\"used_percentage\":23.5,\"resets_at\":2000000000},\"seven_day\":{\"used_percentage\":41,\"resets_at\":2000000000}}}' | LOOPSTER_PLAN_USAGE='$T/pu.json' python3 '$KIT/statusline.py' | grep -q '5h 24% · week 41%' && grep -q '\"seven_day\"' '$T/pu.json'"
# the 4.11 machine line comes and goes with this computer's load between the two runs: left out of the comparison
check "start.sh --steps passes its options to status.py --steps" bash -c "diff <(sed 1d '$T/steps.txt' | grep -v '^Machine: very busy' | cat -s) <(sed 1d '$T/steps-all.txt' | grep -v '^Machine: very busy' | cat -s)"
check "status table: current step with topic, title, rung, attempt, elapsed vs expected" bash -c "grep -q '^| S001 | T7 — Current area | First thing to do | sonnet · high (planned sonnet · medium), attempt 2 |' '$T/cur.txt' && grep -q '| 5m | 10m | 50% |' '$T/cur.txt'"
check "status table: remaining steps with expected and projected time" bash -c "grep -q '^| 2 | ' '$T/cur.txt' && grep -qxF '**Remaining by model · effort**' '$T/cur.txt' && grep -q '^| sonnet · medium | 1 |' '$T/cur.txt' && grep -q '^| opus · medium | 1 |' '$T/cur.txt'"
rm -f loopster/.state/current
check "status.py leaves no __pycache__ in loopster/" test ! -e loopster/__pycache__
LOOPSTER_CLAUDE_BIN="$T/bin/json-claude" loopster/runner.sh >/dev/null 2>&1
check "working tree clean after the 2.0 programs" bash -c "[ -z \"\$(git status --short)\" ]"
cd "$T/a/app" || exit 1

}

# ==== section watchdog: watchdog.sh starts the runner only when needed (3d)
sec_watchdog() {
base_repo
section_env 2
# 3d. kit 3.0: loopster/watchdog.sh starts this repo's runner only when there is work, no flag, no runner.
# Always with the stand-in tmux first on PATH (never the real tmux server).
newrepo "$T/w/app"; "$KIT/install.sh" "$T/w/app" >/dev/null 2>&1; cd "$T/w/app" || exit 1
WP="$T/tmuxbin:$PATH"; WSF="$(git rev-parse --absolute-git-dir)/loop-stop"
wd_active() { bash -c '. loopster/lib.sh; loop_runner_active'; }
wd_wait_idle() { for _ in $(seq 1 60); do wd_active || return 0; sleep 1; done; return 1; }
wd_lines() { grep -c 'watchdog: started runner' loopster/loopster.log 2>/dev/null || true; }
check "install copies watchdog.sh, executable" test -x loopster/watchdog.sh
PATH="$WP" loopster/watchdog.sh >/dev/null 2>&1; rc=$?
check "watchdog: no work → exit 0, no runner, nothing logged (rc=$rc)" bash -c "[ $rc -eq 0 ] && ! grep -qs watchdog: loopster/loopster.log && ! bash -c '. loopster/lib.sh; loop_runner_active'"
program wd1; loopster/new_program.sh wd1 "$T/wd1.md" --no-start >/dev/null
touch "$WSF"; PATH="$WP" loopster/watchdog.sh >/dev/null 2>&1
check "watchdog: stop flag set → no start, flag kept" bash -c "[ -f '$WSF' ] && ! grep -qs 'watchdog: started' loopster/loopster.log && ! bash -c '. loopster/lib.sh; loop_runner_active'"
rm -f "$WSF"
FAKE_SLEEP=4 "$PWD/loopster/detach.sh" runner "$PWD/loopster/runner.sh" >/dev/null
for _ in 1 2 3 4 5 6 7 8 9 10; do wd_active && break; sleep 1; done
rpid="$(cat loopster/runner.pid)"; PATH="$WP" loopster/watchdog.sh >/dev/null 2>&1
check "watchdog: runner active → no second runner, the first keeps running" bash -c "kill -0 '$rpid' && [ \"\$(grep -c 'watchdog: started runner' loopster/loopster.log)\" -eq 0 ]"
loopster/waitpid.sh runner 60 >/dev/null
program wd2; loopster/new_program.sh wd2 "$T/wd2.md" --no-start >/dev/null
FAKE_SLEEP=1 PATH="$WP" loopster/watchdog.sh >/dev/null 2>&1; wd_wait_idle
check "watchdog: work → starts the runner, which finishes it" bash -c "[ \"\$(grep -c 'watchdog: started runner' loopster/loopster.log)\" -eq 1 ] && ! grep -q '^- \\[ \\]' loopster/TASKS.md && [ -z \"\$(git status --short)\" ]"
program wd3; loopster/new_program.sh wd3 "$T/wd3.md" --no-start >/dev/null; n0="$(wd_lines)"
FAKE_SLEEP=2 PATH="$WP" loopster/watchdog.sh >/dev/null 2>&1 & w1=$!
FAKE_SLEEP=2 PATH="$WP" loopster/watchdog.sh >/dev/null 2>&1 & w2=$!
wait "$w1" "$w2"; wd_wait_idle
check "watchdog: two at once → one start" bash -c "[ \$(( \$(grep -c 'watchdog: started runner' loopster/loopster.log) - $n0 )) -eq 1 ] && [ \$(grep -c 'started program wd3' loopster/loopster.log) -eq 1 ] && ! grep -q '^- \\[ \\]' loopster/TASKS.md"
printf '#!/usr/bin/env bash\necho "on_boot ran ${WD_ENV_MARK:-noenv}"\necho "${WD_ENV_MARK:-noenv}" >"%s"\n' "$T/boot.marker" >loopster/on_boot.sh
chmod +x loopster/on_boot.sh; git add loopster/on_boot.sh && git commit -qm hook -- loopster/on_boot.sh
mkdir -p loopster/.state; printf "export WD_ENV_MARK='fromenv'\n" >loopster/.state/env
PATH="$WP" loopster/watchdog.sh --boot >/dev/null 2>&1
check "watchdog --boot, no work: hook not run, one line says why" bash -c "[ ! -e '$T/boot.marker' ] && grep -q 'watchdog: boot: no work' loopster/loopster.log"
program wd4; loopster/new_program.sh wd4 "$T/wd4.md" --no-start >/dev/null; n0="$(wd_lines)"
FAKE_SLEEP=1 PATH="$WP" loopster/watchdog.sh --boot >/dev/null 2>&1; wd_wait_idle
check "watchdog --boot: sources .state/env, runs the hook (output in loopster.log), then starts" bash -c "[ \"\$(cat '$T/boot.marker')\" = fromenv ] && grep -q 'on_boot ran fromenv' loopster/loopster.log && grep -q 'watchdog: on_boot.sh exited 0' loopster/loopster.log && [ \$(( \$(grep -c 'watchdog: started runner' loopster/loopster.log) - $n0 )) -eq 1 ] && ! grep -q '^- \\[ \\]' loopster/TASKS.md"
rm -f "$T/boot.marker" loopster/.state/env; chmod -x loopster/on_boot.sh; git commit -qm nohook -- loopster/on_boot.sh
program wd5; loopster/new_program.sh wd5 "$T/wd5.md" --no-start >/dev/null; n0="$(wd_lines)"
FAKE_SLEEP=2 PATH="$WP" loopster/watchdog.sh --boot >/dev/null 2>&1
check "watchdog: the started runner holds neither the watchdog nor the start lock" bash -c "bash -c '. loopster/lib.sh; loop_runner_active' && flock -n loopster/.state/watchdog.lock true && flock -n loopster/.state/start.lock true"
wd_wait_idle
check "watchdog --boot: a non-executable hook is not run; the runner starts" bash -c "[ ! -e '$T/boot.marker' ] && [ \$(( \$(grep -c 'watchdog: started runner' loopster/loopster.log) - $n0 )) -eq 1 ]"
# S006: a plain (*/5) watchdog that runs first after a reboot runs the hook too (cron may fire it
# before `@reboot sleep 60 && … --boot`, which then sees the runner active and skips the hook).
chmod +x loopster/on_boot.sh; git commit -qm hook2 -- loopster/on_boot.sh
program wd6; loopster/new_program.sh wd6 "$T/wd6.md" --no-start >/dev/null; n0="$(wd_lines)"
LOOPSTER_BOOT_ID=selftest-boot-1 FAKE_SLEEP=1 PATH="$WP" loopster/watchdog.sh >/dev/null 2>&1; wd_wait_idle
check "watchdog: first plain run after a boot runs the hook, then starts" bash -c "[ -e '$T/boot.marker' ] && grep -q 'watchdog: first run since boot' loopster/loopster.log && [ \$(( \$(grep -c 'watchdog: started runner' loopster/loopster.log) - $n0 )) -eq 1 ] && ! grep -q '^- \\[ \\]' loopster/TASKS.md"
rm -f "$T/boot.marker"
program wd7; loopster/new_program.sh wd7 "$T/wd7.md" --no-start >/dev/null; n0="$(wd_lines)"
LOOPSTER_BOOT_ID=selftest-boot-1 FAKE_SLEEP=1 PATH="$WP" loopster/watchdog.sh >/dev/null 2>&1; wd_wait_idle
check "watchdog: later plain runs in the same boot do not rerun the hook" bash -c "[ ! -e '$T/boot.marker' ] && [ \$(( \$(grep -c 'watchdog: started runner' loopster/loopster.log) - $n0 )) -eq 1 ]"
chmod -x loopster/on_boot.sh; git commit -qm nohook2 -- loopster/on_boot.sh
# S006: the same with the mkdir/pid fallback for every lock (no flock): two watchdogs → one start.
export LOOPSTER_NO_FLOCK=1
program wd8; loopster/new_program.sh wd8 "$T/wd8.md" --no-start >/dev/null; n0="$(wd_lines)"
FAKE_SLEEP=2 PATH="$WP" loopster/watchdog.sh >/dev/null 2>&1 & w1=$!
FAKE_SLEEP=2 PATH="$WP" loopster/watchdog.sh >/dev/null 2>&1 & w2=$!
wait "$w1" "$w2"; wd_wait_idle
check "watchdog without flock: two at once → one start, work done, no lock dir left" bash -c "[ \$(( \$(grep -c 'watchdog: started runner' loopster/loopster.log) - $n0 )) -eq 1 ] && [ \$(grep -c 'started program wd8' loopster/loopster.log) -eq 1 ] && ! grep -q '^- \\[ \\]' loopster/TASKS.md && [ ! -e loopster/.lock.d ] && [ ! -e loopster/.state/watchdog.lock.d ] && [ ! -e loopster/.state/start.lock.d ]"
unset LOOPSTER_NO_FLOCK
sleep 300 & spid=$!; mkdir -p "$T/pdl.d"; echo "$spid" >"$T/pdl.d/pid"
check "pid-dir lock: a live pid of another program is stale (pid reuse)" bash -c ". loopster/lib.sh; pid_dir_lock '$T/pdl.d' 0 watchdog.sh && [ \"\$(cat '$T/pdl.d/pid')\" = \$\$ ]"
kill "$spid" 2>/dev/null; wait "$spid" 2>/dev/null
check "watchdog tests leave the tree clean" bash -c "[ -z \"\$(git status --short)\" ]"

}

# ==== section autostart: autostart.sh manages only this repo's crontab lines (3e)
sec_autostart() {
base_repo
section_env 2
# 3e. kit 3.0: loopster/autostart.sh manages only this repo's crontab lines. Always with a stand-in
# crontab first on PATH that reads/writes $FAKE_CRONTAB (never the real user crontab).
unset LOOPSTER_CRONTAB_BIN
CP="$T/cronbin:$PATH"; export FAKE_CRONTAB="$T/crontab.txt"; WH="$(bash -c '. loopster/lib.sh; path_hash "$REPO_ROOT"')"
ours() { grep -c "# loopster $WH $PWD\$" "$FAKE_CRONTAB" 2>/dev/null || true; }
check "install copies autostart.sh, executable" test -x loopster/autostart.sh
PATH="$CP" loopster/autostart.sh status >"$T/as.out" 2>&1; rc=$?
check "autostart status, no crontab yet: disabled (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q '^autostart: disabled' '$T/as.out'"
printf '%s\n' 'MAILTO=""' '0 3 * * * /usr/bin/backup  # a user line' "*/5 * * * * '/elsewhere/app/loopster/watchdog.sh' >/dev/null 2>&1 # loop-kit abcdef /elsewhere/app" >"$FAKE_CRONTAB"
cp "$FAKE_CRONTAB" "$T/crontab.orig"
echo "*/5 * * * * '$PWD/loop/watchdog.sh' >/dev/null 2>&1 # loop-kit $WH $PWD" >>"$FAKE_CRONTAB"  # names: old
PATH="$CP" loopster/autostart.sh status >"$T/as.out" 2>&1
check "autostart status: a 4.x line (old tag) counts as ours: enabled, lines differ" grep -q '^autostart: enabled (lines differ' "$T/as.out"
PATH="$CP" loopster/autostart.sh enable >/dev/null 2>&1; rc1=$?
check "autostart enable replaces the 4.x line (old tag) with the new lines" bash -c "! grep -qF '# loop-kit $WH' '$FAKE_CRONTAB'"  # names: old
PATH="$CP" loopster/autostart.sh enable >/dev/null 2>&1; rc2=$?
check "autostart enable twice → exit 0, our two lines once (rc=$rc1/$rc2)" bash -c "[ $rc1 -eq 0 ] && [ $rc2 -eq 0 ] && [ \"\$(grep -c '# loopster $WH $PWD\$' '$FAKE_CRONTAB')\" -eq 2 ]"
check "autostart: @reboot line runs watchdog --boot after a delay" grep -qxF "@reboot sleep 60 && '$PWD/loopster/watchdog.sh' --boot >/dev/null 2>&1 # loopster $WH $PWD" "$FAKE_CRONTAB"
check "autostart: */5 line runs the watchdog" grep -qxF "*/5 * * * * '$PWD/loopster/watchdog.sh' >/dev/null 2>&1 # loopster $WH $PWD" "$FAKE_CRONTAB"
check "autostart: the user's and another repo's lines kept byte for byte" bash -c "grep -vF '# loopster $WH $PWD' '$FAKE_CRONTAB' | cmp -s - '$T/crontab.orig'"
check "autostart: .state/env holds only PATH and HOME exports" bash -c "f=loopster/.state/env; [ -f \$f ] && grep -q \"^export PATH='\" \$f && grep -q \"^export HOME='\" \$f && [ \"\$(grep -v '^#' \$f | grep -cv '^export \\(PATH\\|HOME\\)=')\" -eq 0 ]"
check "autostart: .state/env PATH has git's directory and the system dirs" bash -c ". loopster/.state/env; for d in \"\$(dirname \"\$(command -v git)\")\" /usr/local/bin /usr/bin /bin; do case \":\$PATH:\" in *\":\$d:\"*) ;; *) exit 1 ;; esac; done"
mkdir -p "$T/projtool" "$T/later"
PATH="$CP:$T/projtool" loopster/autostart.sh enable >/dev/null 2>&1
check "autostart: .state/env keeps the enabling shell's PATH dirs (project toolchains)" bash -c "PATH=/usr/bin:/bin; . loopster/.state/env; case \":\$PATH:\" in *':$T/projtool:'*) ;; *) exit 1 ;; esac"
check "autostart: sourcing .state/env keeps the caller's own PATH dirs" bash -c "PATH='$T/later':/usr/bin:/bin; . loopster/.state/env; case \":\$PATH:\" in *':$T/later:'*) ;; *) exit 1 ;; esac"
check "autostart: .state/env never copies ANTHROPIC_API_KEY" bash -c "ANTHROPIC_API_KEY=sk-selftest-secret PATH='$CP' loopster/autostart.sh enable 2>&1 | grep -q ANTHROPIC_API_KEY && ! grep -q sk-selftest-secret loopster/.state/env"
PATH="$CP" loopster/autostart.sh status >"$T/as.out" 2>&1
check "autostart status: enabled, shows our lines" bash -c "grep -q '^autostart: enabled' '$T/as.out' && [ \"\$(grep -c 'loopster $WH' '$T/as.out')\" -eq 2 ]"
PATH="$CP" loopster/autostart.sh disable >/dev/null 2>&1; rc=$?
check "autostart disable removes only our lines (rc=$rc)" bash -c "[ $rc -eq 0 ] && cmp -s '$FAKE_CRONTAB' '$T/crontab.orig'"
PATH="$CP" loopster/autostart.sh status >"$T/as.out" 2>&1
check "autostart status after disable: disabled" grep -q '^autostart: disabled' "$T/as.out"
rm -f "$FAKE_CRONTAB"; PATH="$CP" loopster/autostart.sh disable >/dev/null 2>&1; rc=$?
check "autostart disable with no crontab at all → exit 0 (rc=$rc)" test "$rc" -eq 0
LOOPSTER_CRONTAB_BIN="$T/no-such-crontab" PATH="$CP" loopster/autostart.sh enable >"$T/as.out" 2>&1; rc=$?
check "autostart: crontab missing → exit 3 with guidance (rc=$rc)" bash -c "[ $rc -eq 3 ] && grep -qi 'install' '$T/as.out'"
PATH="$CP" loopster/autostart.sh bogus >/dev/null 2>&1; rc=$?
check "autostart: unknown command → usage, non-zero (rc=$rc)" test "$rc" -ne 0
newrepo "$T/s p/app"; "$KIT/install.sh" "$T/s p/app" >/dev/null 2>&1
(cd "$T/s p/app" && PATH="$CP" loopster/autostart.sh enable >/dev/null 2>&1); rc=$?
check "autostart: a repo path with a space is quoted (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -qF \"*/5 * * * * '$T/s p/app/loopster/watchdog.sh' >/dev/null 2>&1 # loopster\" '$FAKE_CRONTAB'"
newrepo "$T/pct%x/app"; "$KIT/install.sh" "$T/pct%x/app" >/dev/null 2>&1
cp "$FAKE_CRONTAB" "$T/crontab.before"
(cd "$T/pct%x/app" && PATH="$CP" loopster/autostart.sh enable >/dev/null 2>&1); rc=$?
check "autostart: a repo path with % is refused, crontab untouched (rc=$rc)" bash -c "[ $rc -eq 2 ] && cmp -s '$FAKE_CRONTAB' '$T/crontab.before'"
unset FAKE_CRONTAB
check "autostart tests leave the tree clean" bash -c "[ -z \"\$(git status --short)\" ]"
cd "$T/a/app" || exit 1

}

# ==== section migrate: install.sh moves a 4.x platform's loop/ to loopster/ (RENAME.md 6.1)  # names: old
sec_migrate() {
section_env 2
unset LOOPSTER_CRONTAB_BIN
CP="$T/cronbin:$PATH"; export FAKE_CRONTAB="$T/mig-crontab.txt"
# mk48 <dir>: a scratch 4.8 platform: one program with S000 done, an archive, a queued program with a brief,
# knowledge, metrics, .state, the old folder, file names, .gitignore/.gitattributes lines, setting keys and
# a parked branch (names: old throughout).
mk48() {
  newrepo "$1"; "$KIT/install.sh" "$1" >/dev/null 2>&1; cd "$1" || exit 1
  program mig1; program mig2
  loopster/new_program.sh mig1 "$T/mig1.md" --no-start >/dev/null 2>&1
  MAX_ITERATIONS=1 loopster/runner.sh >/dev/null 2>&1
  mkdir -p loopster/archive/old-prog loopster/briefs loopster/knowledge loopster/queue
  echo '# archived program' >loopster/archive/old-prog/TASKS.md; echo '# brief' >loopster/briefs/mig2.md
  echo '# facts' >loopster/knowledge/facts.md; cp "$T/mig2.md" loopster/queue/001-mig2.md
  printf 'LOOP_TZ=UTC\nLOOP_TESTS=fast  # a comment\n' >>loopster/models.conf  # names: old
  printf '{"version": 1, "updated": 0, "values": {"LOOP_PAUSE_ALERT": "on"}, "overrides": {}, "tests_overrides": {}}\n' >loopster/.state/controls.json  # names: old
  git add loopster >/dev/null; git commit -qm "test: platform files"
  git mv loopster loop  # names: old
  for p in runner.sh:run_loop.sh runner.ps1:run_loop.ps1 guard.sh:loop_guard.sh guard.ps1:loop_guard.ps1 metrics.py:loop_metrics.py config.py:loop_config.py os_compat.py:loop_os.py; do git mv "loop/${p%%:*}" "loop/${p#*:}"; done  # names: old
  mv loop/loopster.log loop/loop.log; echo 4.8.0 >loop/KIT_VERSION  # names: old
  sed -i 's|^/loopster/|/loop/|; s|^# --- Loopster runtime files ---$|# --- autonomous loop runtime files ---|' .gitignore  # names: old
  sed -i 's|^loopster/\*\* text eol=lf$|loop/** text eol=lf|; s|^# loopster: Loopster files are LF on every OS$|# loop-kit: loop files are LF on every OS|' .gitattributes  # names: old
  echo 'build/loop/cache' >>.gitignore  # names: old
  git add -A . >/dev/null; git commit -qm "test: a 4.8 platform"
  git branch loop/parked/S002  # names: old
  for f in TASKS.md PROGRESS.md RULES.md archive/old-prog/TASKS.md briefs/mig2.md knowledge/facts.md queue/001-mig2.md metrics.jsonl; do
    mkdir -p "$1.before/$(dirname "$f")"; cp "loop/$f" "$1.before/$f"; done  # names: old
}
WH() { bash -c ". '$KIT/lib.sh' >/dev/null 2>&1; path_hash '$1'"; }
M="$T/mig/app"; mk48 "$M"
check "migrate fixture: a 4.8 platform (loop/, run_loop.sh, S000 done, queued program)" bash -c "[ -f loop/run_loop.sh ] && [ ! -e loopster ] && grep -q '^- \[x\] \*\*S000' loop/TASKS.md && [ -z \"\$(git status --short)\" ]"  # names: old
printf '%s\n' '0 3 * * * /usr/bin/backup  # a user line' "*/5 * * * * '$M/loop/watchdog.sh' >/dev/null 2>&1 # loop-kit $(WH "$M") $M" >"$FAKE_CRONTAB"  # names: old
flock -n loop/.lock -c "PATH='$CP' '$KIT/install.sh' '$M'" >"$T/mig.out" 2>&1; rc=$?  # names: old
check "migrate refuses while the runner holds the lock: exit 4, stop the runner first, nothing moved (rc=$rc)" bash -c "[ $rc -eq 4 ] && grep -q 'stop the runner first' '$T/mig.out' && [ -d loop ] && [ ! -L loop ] && [ ! -e loopster ]"  # names: old
# A leftover tmux window blocks install only while a runner still runs in it (4.10.1): a stand-in tmux whose one
# session's pane is a given pid. Live: the pane's child is run_loop.sh. Finished: the pane only names it and waits.
mkdir -p "$T/tmuxpane"; printf '#!/usr/bin/env bash\nsleep 60\n' >"$T/tmuxpane/run_loop.sh"; chmod +x "$T/tmuxpane/run_loop.sh"  # names: old
cat >"$T/tmuxpane/tmux" <<'EOF'
#!/usr/bin/env bash
case "$1" in has-session) [ -s "$TP_PANE" ] ;; list-panes) [ -s "$TP_PANE" ] && cat "$TP_PANE" ;; kill-session) : >"$TP_PANE" ;; *) exit 1 ;; esac
EOF
chmod +x "$T/tmuxpane/tmux"
bash -c "'$T/tmuxpane/run_loop.sh'; echo; echo 'Loopster exited — press Enter to close'; read -r _" </dev/null >/dev/null 2>&1 & tp_live=$!  # names: old
bash -c "true '$T/tmuxpane/run_loop.sh'; echo; echo 'Loopster exited — press Enter to close'; sleep 60 # read -r _" </dev/null >/dev/null 2>&1 & tp_idle=$!  # names: old
waitfor 10 bash -c "ps -A -o ppid=,args= | grep -q '^ *$tp_live .*run_loop.sh'"  # names: old
echo "$tp_live" >"$T/tmuxpane/pane"
TP_PANE="$T/tmuxpane/pane" PATH="$T/tmuxpane:$CP" "$KIT/install.sh" "$M" >"$T/mig.out" 2>&1; rc=$?
check "migrate refuses while a runner still runs in its tmux session: exit 4, nothing moved (rc=$rc)" bash -c "[ $rc -eq 4 ] && grep -q 'stop the runner first' '$T/mig.out' && [ -d loop ] && [ ! -L loop ] && [ ! -e loopster ]"  # names: old
check "tmux_close_idle leaves a session with a live runner alone" bash -c "! TP_PANE='$T/tmuxpane/pane' PATH=\"$T/tmuxpane:\$PATH\" bash -c '. \"$KIT/lib.sh\" >/dev/null 2>&1; tmux_close_idle x' && [ -s '$T/tmuxpane/pane' ]"
echo "$tp_idle" >"$T/tmuxpane/pane"
echo '# changed' >>loop/RULES.md  # names: old
TP_PANE="$T/tmuxpane/pane" PATH="$T/tmuxpane:$CP" "$KIT/install.sh" "$M" >"$T/mig.out" 2>&1; rc=$?
check "migrate: a finished runner's leftover tmux window does not block install (exit 5 for the changed file, not 4; rc=$rc)" bash -c "[ $rc -eq 5 ] && ! grep -q 'stop the runner first' '$T/mig.out'"
check "tmux_close_idle closes the finished runner's leftover session" bash -c "TP_PANE='$T/tmuxpane/pane' PATH=\"$T/tmuxpane:\$PATH\" bash -c '. \"$KIT/lib.sh\" >/dev/null 2>&1; tmux_close_idle x' && [ ! -s '$T/tmuxpane/pane' ]"
kill "$tp_live" "$tp_idle" 2>/dev/null; pkill -f "$T/tmuxpane/run_loop.sh" 2>/dev/null || true  # names: old
git checkout -q -- loop/OWNER_QUEUE.md 2>/dev/null || rm -f loop/OWNER_QUEUE.md  # names: old
PATH="$CP" "$KIT/install.sh" "$M" >"$T/mig.out" 2>&1; rc=$?
check "migrate refuses changes in a moved file: exit 5, owner-queue line, nothing moved (rc=$rc)" bash -c "[ $rc -eq 5 ] && grep -q 'loop/RULES.md' loop/OWNER_QUEUE.md && [ ! -e loopster ]"  # names: old
git checkout -q -- loop/RULES.md; git checkout -q -- loop/OWNER_QUEUE.md 2>/dev/null || rm -f loop/OWNER_QUEUE.md  # names: old
head0="$(git rev-parse HEAD)"
PATH="$CP" "$KIT/install.sh" "$M" >"$T/mig.out" 2>&1; rc=$?
check "migrate: install exits 0, one commit 'chore(loopster): move loop/ to loopster/' (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(git rev-parse HEAD~1)\" = '$head0' ] && [ \"\$(git log -1 --format=%s)\" = 'chore(loopster): move loop/ to loopster/' ]"  # names: old
check "migrate: loop is a symlink to loopster, untracked and ignored; the tree is clean" bash -c "[ -L loop ] && [ \"\$(readlink loop)\" = loopster ] && git check-ignore -q loop && [ -z \"\$(git status --short)\" ] && [ -z \"\$(git ls-files loop)\" ]"  # names: old
check "migrate: TASKS, PROGRESS, RULES, archive, brief, knowledge, queue and metrics unchanged byte for byte" bash -c "cd '$M.before' && for f in \$(find . -type f); do cmp -s \"\$f\" '$M/loopster/'\"\$f\" || exit 1; done"
check "migrate: the moved tracked files are renames in the commit (content kept)" bash -c "git diff --name-status -M HEAD~1 HEAD | grep -q '^R100.loop/TASKS.md.loopster/TASKS.md' && git diff --name-status -M HEAD~1 HEAD | grep -q '^R100.loop/archive/old-prog/TASKS.md'"  # names: old
check "migrate: .state arrived (attempts, controls overlay), old kit files gone, new ones in place" bash -c "[ -d loopster/.state ] && [ -f loopster/.state/controls.json ] && [ ! -e loopster/run_loop.sh ] && [ ! -e loopster/loop_os.py ] && [ -x loopster/runner.sh ] && [ -f loopster/os_compat.py ] && [ ! -e loopster/run_loop.ps1 ]"  # names: old
check "migrate: loop.log renamed loopster.log with its lines" bash -c "[ ! -e loopster/loop.log ] && grep -q 'started' loopster/loopster.log"  # names: old
check "migrate: .gitignore kit lines rewritten, /loop added, the user's line kept and reported" bash -c "grep -qx '# --- Loopster runtime files ---' .gitignore && grep -qx '/loopster/.state/' .gitignore && ! grep -q '^/loop/' .gitignore && grep -qx '/loop' .gitignore && grep -qx 'build/loop/cache' .gitignore && grep -q 'build/loopster/cache' loopster/OWNER_QUEUE.md"  # names: old
check "migrate: .gitattributes line rewritten" bash -c "grep -qx 'loopster/\*\* text eol=lf' .gitattributes && ! grep -q '^loop/' .gitattributes"  # names: old
check "migrate: setting keys renamed in models.conf (values, comments kept) and the overlay" bash -c "grep -qx 'LOOPSTER_TZ=UTC' loopster/models.conf && grep -qx 'LOOPSTER_TESTS=fast  # a comment' loopster/models.conf && ! grep -q '^LOOP_' loopster/models.conf && grep -q '\"LOOPSTER_PAUSE_ALERT\": \"on\"' loopster/.state/controls.json"  # names: old
check "migrate: parked branch renamed loopster/parked/S002" bash -c "git rev-parse -q --verify refs/heads/loopster/parked/S002 && ! git rev-parse -q --verify refs/heads/loop/parked/S002"  # names: old
check "migrate: the crontab line rewritten (new tag, loopster/watchdog.sh), the user's line kept" bash -c "! grep -q 'loop-kit' '$FAKE_CRONTAB' && [ \"\$(grep -c '# loopster $(WH "$M") $M\$' '$FAKE_CRONTAB')\" -eq 2 ] && grep -q \"'$M/loopster/watchdog.sh'\" '$FAKE_CRONTAB' && grep -qx '0 3 \* \* \* /usr/bin/backup  # a user line' '$FAKE_CRONTAB'"  # names: old
check "migrate: progress file says finished" python3 -c "import json,sys; d=json.load(open('loopster/.state/migration.json')); sys.exit(0 if d['finished'] and 'link' in d['done'] else 1)"
head1="$(git rev-parse HEAD)"
PATH="$CP" "$KIT/install.sh" "$M" >"$T/mig.out" 2>&1; rc=$?
check "migrate: a second install is a no-op (already up to date, no commit) (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q 'already up to date' '$T/mig.out' && [ \"\$(git rev-parse HEAD)\" = '$head1' ] && ! grep -q '^migration:' '$T/mig.out'"
check "migrate: start.sh through the old link reports the moved program" bash -c "LOOPSTER_CLAUDE_BIN=false loop/start.sh --status 2>&1 | grep -q 'mig1'"  # names: old
loopster/runner.sh >/dev/null 2>&1; rc=$?
check "migrate: the runner resumes the program after the move and finishes both (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(ls loopster/archive | grep -vc old-prog)\" -eq 2 ] && ls loopster/archive | grep -q 'mig1\$' && grep -q 'No unchecked steps and no queued program' loopster/loopster.log && [ -z \"\$(git status --short)\" ]"
# An interrupted migration (the folder moved, no commit, no link) resumes at the next install.
I="$T/mig2/app"; mk48 "$I"; : >"$FAKE_CRONTAB"
python3 -B "$KIT/engine/migrate.py" pre --repo "$I" >/dev/null 2>&1
check "migrate interrupted after the move: loopster/ there, no link, nothing committed" bash -c "[ -d loopster ] && [ ! -e loop ] && [ \"\$(git log -1 --format=%s)\" = 'test: a 4.8 platform' ]"  # names: old
PATH="$CP" "$KIT/install.sh" "$I" >"$T/mig.out" 2>&1; rc=$?
check "migrate resumes: one move commit, link, clean tree, content kept (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(git log -1 --format=%s)\" = 'chore(loopster): move loop/ to loopster/' ] && [ -L loop ] && [ -z \"\$(git status --short)\" ] && cmp -s '$I.before/TASKS.md' loopster/TASKS.md && [ ! -e loopster/run_loop.sh ]"  # names: old
unset FAKE_CRONTAB
cd "$T/a/app" 2>/dev/null || cd "$T" || exit 1
}

# ==== section resume: resume of an interrupted attempt (3f)
sec_resume() {
base_repo
section_env 3
# 3f. kit 3.0: resume of an interrupted attempt (runner and/or worker killed mid-step). A foreign dirty
# file (the owner's work in progress, dirty before any program) must survive every case untouched.
newrepo "$T/r/app"; "$KIT/install.sh" "$T/r/app" >/dev/null 2>&1; cd "$T/r/app" || exit 1
sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md
echo "owner's work in progress" >>f; cp f "$T/f.before"
# Stand-in: runs 1..FAKE_HANG_RUNS write an attempt file and hang (the test kills them); a later run
# copies the resume note, discards its attempt files (as a worker may), ticks, commits. Every run
# records an overlap when an earlier run is still alive.
cat >"$T/bin/resume-claude" <<'EOF'
#!/usr/bin/env bash
n=$(( $(cat "$FAKE_N" 2>/dev/null || echo 0) + 1 )); echo "$n" >"$FAKE_N"
for p in $(cat "$FAKE_PIDS" 2>/dev/null); do kill -0 "$p" 2>/dev/null && echo "overlap with $p" >>"$FAKE_OVERLAP"; done
echo "$$" >>"$FAKE_PIDS"; echo "ARGS: ${*:3}" >>"$FAKE_ARGS"
if [ "$n" -le "${FAKE_HANG_RUNS:-1}" ]; then
  printf '{"type":"assistant","message":{"id":"msg_r%s","model":"m-main","usage":{"input_tokens":1,"output_tokens":2,"cache_creation_input_tokens":3,"cache_read_input_tokens":4}}}\n' "$n"
  echo "half $n" >"attempt-$n.txt"; trap 'exit 143' TERM; sleep 120 & wait $!; exit 1
fi
cp loopster/.state/resume-note "$FAKE_NOTE" 2>/dev/null || echo none >"$FAKE_NOTE"
rm -f attempt-*.txt
awk 'BEGIN{d=0} !d && /^- \[ \]/ {sub(/^- \[ \]/,"- [x]"); d=1} {print}' loopster/TASKS.md >loopster/TASKS.md.t && mv loopster/TASKS.md.t loopster/TASKS.md
git add loopster/TASKS.md && git commit -qm step -- loopster/TASKS.md
if grep -q '^- \[ \]' loopster/TASKS.md; then echo STEP_DONE; else echo ALL_TASKS_COMPLETE; fi
EOF
chmod +x "$T/bin/resume-claude"
export FAKE_N="$T/rs.n" FAKE_PIDS="$T/rs.pids" FAKE_OVERLAP="$T/rs.overlap" FAKE_NOTE="$T/rs.note"
rs_prog() { printf '# Loop tasks — %s\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:opus-high} Interrupted step. Verify: true\n' "$1" >"$T/$1.md"
  loopster/new_program.sh "$1" "$T/$1.md" --no-start >/dev/null; rm -f "$FAKE_N" "$FAKE_PIDS" "$FAKE_OVERLAP" "$FAKE_NOTE"; : >"$FAKE_ARGS"; }
rs_start() { LOOPSTER_CLAUDE_BIN="$T/bin/resume-claude" "$PWD/loopster/detach.sh" runner "$PWD/loopster/runner.sh" >/dev/null; }
rs_wait_worker() { for _ in $(seq 1 100); do [ "$(wc -l 2>/dev/null <"$FAKE_PIDS" || echo 0)" -ge "$1" ] && grep -q '^worker_pid=' loopster/.state/current 2>/dev/null && return 0; sleep 0.1; done; return 1; }
rs_worker() { sed -n 's/^worker_pid=//p' loopster/.state/current; }
rs_kill_all() { local w; w="$(rs_worker)"; kill -9 -- "-$(cat loopster/runner.pid)" 2>/dev/null; kill -9 -- "-$w" 2>/dev/null; loopster/waitpid.sh runner 20 >/dev/null; }
rs_run() { LOOPSTER_CLAUDE_BIN="$T/bin/resume-claude" loopster/runner.sh >/dev/null 2>&1; }
foreign_ok() { cmp -s f "$T/f.before" && git diff --cached --quiet -- f && [ "$(git log --format=%h -- f | wc -l | tr -d ' ')" -eq 1 ]; }
note_section() { awk -v h="$1" 'index($0, h) == 1 {on=1; next} /^[A-Za-z][A-Za-z ]*( \(.*\))?:$/ {on=0} on' "$FAKE_NOTE"; }
# A: kill -9 of the runner and the worker; a stale index.lock from the killed git
rs_prog rsa; rs_start; rs_wait_worker 1; rs_kill_all
check "resume: kill -9 mid-step leaves loopster/.state/current with the worker pid and boot id" bash -c "grep -q '^step=S001' loopster/.state/current && grep -q '^worker_pid=[0-9]' loopster/.state/current && grep -q '^boot_id=' loopster/.state/current && [ -e attempt-1.txt ]"
touch -d '2 minutes ago' "$(git rev-parse --git-dir)/index.lock"
n0="$(wc -l <loopster/loopster.log)"; rs_run; rc=$?; tail -n +$((n0 + 1)) loopster/loopster.log >"$T/rsa.log"
check "resume: restart logs resuming step S001 (interrupted at …), step completes (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -qE 'resuming step S001 \\(interrupted at [0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2} UTC\\)' '$T/rsa.log' && grep -q 'step done: S001 \\[rsa\\]' '$T/rsa.log'"
check "resume: a stale index.lock (older than 60 s) is removed" bash -c "grep -q 'removed stale git lock index.lock' '$T/rsa.log' && [ ! -e \"\$(git rev-parse --git-dir)/index.lock\" ]"
note_section 'attempt files' >"$T/rsa.af"; note_section 'dirty before the step' >"$T/rsa.db"
check "resume: the note lists the attempt file, and the foreign file as dirty before" bash -c "grep -q '^step=S001' '$FAKE_NOTE' && grep -q '^reason=interrupted' '$FAKE_NOTE' && grep -qx '?? attempt-1.txt' '$T/rsa.af' && grep -qx ' M f' '$T/rsa.db' && ! grep -q ' f\$' '$T/rsa.af'"
check "resume: not counted — same rung (opus-high), attempt 1, no escalation" bash -c "sed -n 2p '$FAKE_ARGS' | grep -q -- '--model opus --effort high' && grep -q 'step S001 (1 unchecked) on opus-high, attempt 1' '$T/rsa.log' && ! grep -q escalates '$T/rsa.log'"
check "resume: no resume note, current or baseline left after the step" bash -c "[ ! -e loopster/.state/resume-note ] && [ ! -e loopster/.state/current ] && [ ! -e loopster/.state/baseline.dirty ]"
check "resume: the foreign dirty file survives byte for byte, never staged or committed" foreign_ok
# B: kill -9 of the runner only: the orphan worker is killed before the step runs again
rs_prog rsb; rs_start; rs_wait_worker 1; w="$(rs_worker)"; kill -9 -- "-$(cat loopster/runner.pid)"; loopster/waitpid.sh runner 20 >/dev/null
check "resume: the worker outlives a kill -9 of its runner (orphan)" kill -0 "$w"
n0="$(wc -l <loopster/loopster.log)"; rs_run; rc=$?; tail -n +$((n0 + 1)) loopster/loopster.log >"$T/rsb.log"
check "resume: the orphan worker is killed first; never two workers at once (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q 'killed orphan worker $w of step S001' '$T/rsb.log' && ! kill -0 '$w' 2>/dev/null && [ ! -s '$FAKE_OVERLAP' ] && grep -q 'step done: S001 \\[rsb\\]' '$T/rsb.log'"
# C: the second interruption of the same step counts as a failed attempt (escalates)
rs_prog rsc; export FAKE_HANG_RUNS=2
rs_start; rs_wait_worker 1; rs_kill_all; rs_start; rs_wait_worker 2; rs_kill_all
n0="$(wc -l <loopster/loopster.log)"; rs_run; rc=$?; tail -n +$((n0 + 1)) loopster/loopster.log >"$T/rsc.log"; unset FAKE_HANG_RUNS
check "resume: first interruption free, the second counts and escalates (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q 'step S001 interrupted 2 times: this interruption counts as a failed attempt; next attempt escalates to opus-xhigh' '$T/rsc.log' && sed -n 2p '$FAKE_ARGS' | grep -q -- '--effort high' && sed -n 3p '$FAKE_ARGS' | grep -q -- '--model opus --effort xhigh'"
check "resume: the counted interruption records its live tokens (tokens_source=live)" python3 -c "
import json,glob; r=[json.loads(l) for l in open(glob.glob('loopster/archive/*-rsc/metrics.jsonl')[0])]
i=[(x['tokens_total'],x.get('tokens_source')) for x in r if x['outcome']=='interrupted']; assert i==[(10,'live')], r"
# D: SIGTERM to the runner and the worker (shutdown) → exit 7, current kept, nothing counted; resumes
rs_prog rsd; rs_start; rs_wait_worker 1; w="$(rs_worker)"
n0="$(wc -l <loopster/loopster.log)"; kill -TERM "$(cat loopster/runner.pid)"; kill -TERM -- "-$w"; loopster/waitpid.sh runner 30 >/dev/null
check "resume: SIGTERM mid-step → stop, current kept, nothing counted" bash -c "tail -n +$((n0 + 1)) loopster/loopster.log | grep -q 'step S001 interrupted by signal; it resumes on the next start' && [ -f loopster/.state/current ] && [ ! -s loopster/.state/attempts ] && ! tail -n +$((n0 + 1)) loopster/loopster.log | grep -q escalates"
n0="$(wc -l <loopster/loopster.log)"; rs_run; rc=$?
check "resume: after a SIGTERM stop the next start resumes on the same rung (rc=$rc)" bash -c "[ $rc -eq 0 ] && tail -n +$((n0 + 1)) loopster/loopster.log | grep -q 'resuming step S001' && sed -n 2p '$FAKE_ARGS' | grep -q -- '--effort high'"
check "resume: the foreign file survives every resume case untouched" foreign_ok
# E: a tick that was never committed (worker killed at the safety cap after ticking, a failed commit
# hook) is not done: the runner un-ticks it and counts the attempt; the retry gets the leftovers as
# attempt files and finishes the step.
cat >"$T/bin/nocommit-claude" <<'EOF'
#!/usr/bin/env bash
n=$(( $(cat "$FAKE_N" 2>/dev/null || echo 0) + 1 )); echo "$n" >"$FAKE_N"; echo "ARGS: ${*:3}" >>"$FAKE_ARGS"
if [ "$n" -eq 1 ]; then
  echo half >attempt-nc.txt
  awk 'BEGIN{d=0} !d && /^- \[ \]/ {sub(/^- \[ \]/,"- [x]"); d=1} {print}' loopster/TASKS.md >loopster/TASKS.md.t && mv loopster/TASKS.md.t loopster/TASKS.md
  echo "STEP_DONE S001"; exit 0
fi
cp loopster/.state/resume-note "$FAKE_NOTE" 2>/dev/null || echo none >"$FAKE_NOTE"
rm -f attempt-nc.txt
awk 'BEGIN{d=0} !d && /^- \[ \]/ {sub(/^- \[ \]/,"- [x]"); d=1} {print}' loopster/TASKS.md >loopster/TASKS.md.t && mv loopster/TASKS.md.t loopster/TASKS.md
git add loopster/TASKS.md && git commit -qm step -- loopster/TASKS.md
echo ALL_TASKS_COMPLETE
EOF
chmod +x "$T/bin/nocommit-claude"
rs_prog rse; n0="$(wc -l <loopster/loopster.log)"; LOOPSTER_CLAUDE_BIN="$T/bin/nocommit-claude" loopster/runner.sh >/dev/null 2>&1; rc=$?
tail -n +$((n0 + 1)) loopster/loopster.log >"$T/rse.log"; note_section 'attempt files' >"$T/rse.af"
check "uncommitted tick: un-ticked, counted, retried one rung up, then done once (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q 'un-ticked S001: its tick was never committed' '$T/rse.log' && [ \"\$(cat '$FAKE_N')\" -eq 2 ] && sed -n 2p '$FAKE_ARGS' | grep -q -- '--model opus --effort xhigh' && [ \"\$(grep -c 'step done: S001 \\[rse\\]' '$T/rse.log')\" -eq 1 ] && grep -qx '?? attempt-nc.txt' '$T/rse.af' && [ ! -e attempt-nc.txt ]"
check "uncommitted tick: the foreign file is untouched" foreign_ok
check "PROMPT: attempt files outside the step's own work may be the user's; never discarded" grep -q 'may be the user' "$KIT/PROMPT.md"
# F: loop-owned files (PROGRESS, owner queue) dirty before the step are the loop's, not the owner's:
# never in the baseline, never attempt or foreign files; the note lists them under "Loopster files".
rs_prog rsf; echo "uncommitted entry" >>loopster/PROGRESS.md; echo "- queued line" >>loopster/OWNER_QUEUE.md
rs_start; rs_wait_worker 1; rs_kill_all; rs_run; rc=$?
note_section 'Loopster files' >"$T/rsf.lf"; note_section 'attempt files' >"$T/rsf.af"; note_section 'dirty before the step' >"$T/rsf.db"; note_section 'foreign files changed' >"$T/rsf.fc"
check "loop files: listed only under \"loop files\", attempt file under attempt files, foreign file only dirty before (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -qx ' M loopster/PROGRESS.md' '$T/rsf.lf' && grep -qx '?? loopster/OWNER_QUEUE.md' '$T/rsf.lf' && [ \"\$(wc -l <'$T/rsf.lf')\" -eq 2 ] && grep -qx '?? attempt-1.txt' '$T/rsf.af' && [ \"\$(wc -l <'$T/rsf.af')\" -eq 1 ] && [ \"\$(cat '$T/rsf.db')\" = ' M f' ] && [ ! -s '$T/rsf.fc' ] && [ \"\$(grep -c 'loopster/PROGRESS.md' '$FAKE_NOTE')\" -eq 1 ] && [ \"\$(grep -c 'loopster/OWNER_QUEUE.md' '$FAKE_NOTE')\" -eq 1 ]"
check "loop files: the note's header names the section" grep -q "^Loopster files (Loopster's own; keep their changes and commit them with your step):\$" "$FAKE_NOTE"
echo "another entry" >>loopster/PROGRESS.md; echo "- another line" >>loopster/OWNER_QUEUE.md
check "loop files: loop_dirty_list holds them; step_dirty_list, attempt_files and a snapshot do not" bash -c ". loopster/lib.sh; BASELINE_FILE=/dev/null; [ \"\$(loop_dirty_list | wc -l)\" -eq 2 ] && ! step_dirty_list | grep -q loopster/ && ! attempt_files | grep -q loopster/ && ! dirty_snapshot | grep -q loopster/"
check "PROMPT: step 5 says loop files are the loop's own and are committed with the step" grep -q 'Loopster files' "$KIT/PROMPT.md"
git add loopster/PROGRESS.md loopster/OWNER_QUEUE.md && git commit -qm "loop files" -- loopster/PROGRESS.md loopster/OWNER_QUEUE.md
git checkout -q -- f 2>/dev/null; cd "$T/a/app" || exit 1

}

# ==== section faults: environment faults (3g)
sec_faults() {
base_repo
section_env 4
# 3g. kit 3.0: environment faults (worker marker, API/network error, claude missing, low disk, probe)
# are waited out with back-off and retried on the same rung: no escalation, no stall, no exit.
newrepo "$T/e/app"; "$KIT/install.sh" "$T/e/app" >/dev/null 2>&1; cd "$T/e/app" || exit 1
sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md
check "env back-off: 1, 2, 4, 8, 16 min, then the 30m cap" bash -c ". loopster/lib.sh; [ \"\$(for n in 1 2 3 4 5 6 7; do env_backoff_secs \$n 1800; done | tr '\\n' ' ')\" = '60 120 240 480 960 1800 1800 ' ] && [ \"\$(env_backoff_secs 40 1800)\" = 1800 ] && [ \"\$(env_backoff_secs 3 1)\" = 1 ]"
check "free_mb reads the free space of the repo's filesystem" bash -c ". loopster/lib.sh; [ \"\$(free_mb .)\" -gt 0 ]"
# Stand-in: run n takes mode n of FAKE_MODES (env = LOOPSTER_ENV_FAULT marker; api = API error exit 1;
# x127 = exit 127; probe = ENV_FAULT entry with a Probe line, committed; ok = do the step).
cat >"$T/bin/env-claude" <<'EOF'
#!/usr/bin/env bash
n=$(( $(cat "$FAKE_N" 2>/dev/null || echo 0) + 1 )); echo "$n" >"$FAKE_N"
echo "ARGS: ${*:3}" >>"$FAKE_ARGS"
step="$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')"
case "$(echo $FAKE_MODES | cut -d' ' -f"$n")" in
  env) echo "database down"; echo LOOPSTER_ENV_FAULT; exit 0 ;;
  api) echo "working"; echo "API Error: 529 {\"type\":\"error\",\"error\":{\"type\":\"overloaded_error\",\"message\":\"Overloaded\"}}"; exit 1 ;;
  x127) exit 127 ;;
  probe) printf '\n### %s — ENV_FAULT — now\n- Error: database down\n- Probe: `%s`\n' "$step" "$FAKE_PROBE" >>loopster/PROGRESS.md
         git add loopster/PROGRESS.md && git commit -qm handoff -- loopster/PROGRESS.md; echo LOOPSTER_ENV_FAULT; exit 0 ;;
esac
exec "$FAKE_CLAUDE" "$@"
EOF
chmod +x "$T/bin/env-claude"
export FAKE_CLAUDE="$T/bin/fake-claude"
env_prog() { printf '# Loop tasks — %s\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:opus-high} One. Verify: true\n- [ ] **S002** {rung:opus-high} Two. Verify: true\n' "$1" >"$T/$1.md"
  loopster/new_program.sh "$1" "$T/$1.md" --no-start >/dev/null; rm -f "$FAKE_N"; : >"$FAKE_ARGS"; rm -f loopster/.state/attempts; }
env_run() { LOOPSTER_CLAUDE_BIN="$T/bin/env-claude" ENV_BACKOFF_MAX=1s STALL_LIMIT=1 FAKE_MODES="$1" loopster/runner.sh >/dev/null 2>&1; }
# A: marker twice, then done; then an API error once on the next step (back-off restarts at wait 1)
env_prog enva; n0="$(wc -l <loopster/loopster.log)"; env_run "env env ok api ok"; rc=$?; tail -n +$((n0 + 1)) loopster/loopster.log >"$T/enva.log"
check "env fault: LOOPSTER_ENV_FAULT twice, then the step completes (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(grep -c 'environment fault (worker' '$T/enva.log')\" -eq 2 ] && grep -q 'step done: S001 \\[enva\\]' '$T/enva.log'"
check "env fault: same rung every retry, no escalation, no stall, no attempt counted" bash -c "[ \"\$(sed -n 1,3p '$FAKE_ARGS' | sort -u | wc -l)\" -eq 1 ] && sed -n 1p '$FAKE_ARGS' | grep -q -- '--model opus --effort high' && ! grep -qE 'escalates|no progress|Stalled' '$T/enva.log' && [ ! -s loopster/.state/attempts ]"
check "env fault: one log line per wait with the shared waiting phrase" grep -qE 'environment fault \(worker: [^)]*\); waiting 1 min \(until [0-9]{2}:[0-9]{2} UTC\), then retrying step S001 on opus-high \(wait 2\)' "$T/enva.log"
check "env fault: API error on a failed session → wait, retry, done; back-off reset (wait 1)" bash -c "grep -qE 'environment fault \\(api: .*Overloaded.*\\); waiting 1 min .*step S002 on opus-high \\(wait 1\\)' '$T/enva.log' && grep -q 'step done: S002 \\[enva\\]' '$T/enva.log' && [ \"\$(wc -l <'$FAKE_ARGS')\" -eq 5 ]"
# B: claude missing or mid-update (exit 127)
env_prog envb; n0="$(wc -l <loopster/loopster.log)"; env_run "x127 ok ok"; rc=$?
check "env fault: claude exit 127 → wait, retry, done (rc=$rc)" bash -c "[ $rc -eq 0 ] && tail -n +$((n0 + 1)) loopster/loopster.log | grep -q 'environment fault (claude: exit 127' && ! tail -n +$((n0 + 1)) loopster/loopster.log | grep -q escalates"
# C: a failed session whose output merely mentions 500 outside the error tail is a normal failure
env_prog envc; printf '#!/usr/bin/env bash\nn=$(( $(cat "$FAKE_N" 2>/dev/null || echo 0) + 1 )); echo $n >"$FAKE_N"\n[ $n -gt 1 ] && exec "$FAKE_CLAUDE"\necho "took 500ms"; echo "status 503 seen earlier"; for i in 1 2 3 4 5; do echo "line $i"; done; exit 1\n' >"$T/bin/err-claude"; chmod +x "$T/bin/err-claude"
n0="$(wc -l <loopster/loopster.log)"; LOOPSTER_CLAUDE_BIN="$T/bin/err-claude" ENV_BACKOFF_MAX=1s loopster/runner.sh >/dev/null 2>&1; rc=$?
check "env fault: error text outside the last 5 lines is not a fault (escalates) (rc=$rc)" bash -c "[ $rc -eq 0 ] && ! tail -n +$((n0 + 1)) loopster/loopster.log | grep -q 'environment fault' && tail -n +$((n0 + 1)) loopster/loopster.log | grep -q 'next attempt escalates'"
# D: a probe in the ENV_FAULT entry gates the retry: fails twice, passes → only one more worker run
env_prog envd; printf '#!/usr/bin/env bash\nn=$(( $(cat "%s" 2>/dev/null || echo 0) + 1 )); echo $n >"%s"; [ $n -ge 3 ]\n' "$T/probe.n" "$T/probe.n" >"$T/bin/probe"; chmod +x "$T/bin/probe"
rm -f "$T/probe.n"; n0="$(wc -l <loopster/loopster.log)"; FAKE_PROBE="$T/bin/probe" env_run "probe ok ok"; rc=$?; tail -n +$((n0 + 1)) loopster/loopster.log >"$T/envd.log"
check "env fault: a failing probe waits again without a worker; one worker run after it passes (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(cat '$T/probe.n')\" -eq 3 ] && [ \"\$(cat '$FAKE_N')\" -eq 3 ] && [ \"\$(grep -c 'environment fault (probe' '$T/envd.log')\" -eq 2 ] && grep -q 'step done: S001 \\[envd\\]' '$T/envd.log'"
# E: free disk below LOOPSTER_MIN_FREE_MB before an iteration: no worker starts; the stop flag ends the wait
env_prog enve; n0="$(wc -l <loopster/loopster.log)"
( LOOPSTER_CLAUDE_BIN="$T/bin/env-claude" ENV_BACKOFF_MAX=1s LOOPSTER_MIN_FREE_MB=999999999 FAKE_MODES="ok ok" loopster/runner.sh >/dev/null 2>&1 ) & lpid=$!
for _ in $(seq 1 100); do [ "$(tail -n +$((n0 + 1)) loopster/loopster.log | grep -c 'environment fault (disk')" -ge 2 ] && break; sleep 0.1; done
touch "$(git rev-parse --absolute-git-dir)/loop-stop"; wait "$lpid"; rc=$?; rm -f "$(git rev-parse --absolute-git-dir)/loop-stop"
check "env fault: low disk waits before any worker starts; the stop flag ends it (rc=$rc)" bash -c "[ $rc -eq 7 ] && [ \"\$(tail -n +$((n0 + 1)) loopster/loopster.log | grep -c 'environment fault (disk: [0-9]* MB free, below 999999999 MB)')\" -ge 2 ] && [ ! -s '$FAKE_ARGS' ] && tail -n +$((n0 + 1)) loopster/loopster.log | grep -q 'stop requested by stop flag'"
LOOPSTER_CLAUDE_BIN="$T/bin/fake-claude" loopster/runner.sh >/dev/null 2>&1
check "env fault: working tree clean after the env programs" bash -c "[ -z \"\$(git status --short)\" ]"
cd "$T/a/app" || exit 1

}

# ==== section blocked: block clock, parking, skip ahead, return and waiting on blocked in runner.sh (4.2 S009-S010)
sec_blocked() {
base_repo
section_env 5
export LOOPSTER_PARALLEL=1   # file order on the main tree (4.13: the default is auto)
# FEATURES §§ 14.2–14.4: S001 faults (LOOPSTER_ENV_FAULT, then a failing probe), S002 after:S001, S003 independent.
# LOOPSTER_BLOCK_AFTER=5s: S001 is blocked, its own file parked on loopster/parked/S001, S003 runs (skip ahead) before
# S001 and S002; the re-check after S003 unblocks S001 and its parked file comes back. LOOPSTER_BLOCK_AFTER=0: the 4.1
# order and no engine state. A connection fault, a usage limit and the step's own WAITING job never block it.
# Only S001 and S002 (S002 after:S001): the loop waits on blocked S001 until its probe passes.
newrepo "$T/bk/app"; "$KIT/install.sh" "$T/bk/app" >/dev/null 2>&1; cd "$T/bk/app" || exit 1
sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md
# Stand-in: does LOOPSTER_STEP_ID (else the first open step). S001 by BK_MODE: fault (default) = while $BK_GATE fails
# (default: $BK_FLAG missing) writes an attempt file and an ENV_FAULT entry with the probe $BK_PROBE; limit = a
# usage limit on its first run; waiting = a WAITING handoff until $BK_UNTIL. S001 copies a restored attempt file
# to $BK_ORDER.restored and commits it. S003 creates $BK_FLAG; every other run ticks. BK_S3=incomplete: S003's first
# run writes s3-work.txt and an INCOMPLETE handoff; its next run copies a restored s3-work.txt to $BK_ORDER.s3restored
# and commits it. S001 and S003 save the tree and the resume note they start with ($BK_ORDER.s1tree, .s1note, …).
cat >"$T/bin/blocked-claude" <<'EOF'
#!/usr/bin/env bash
step="${LOOPSTER_STEP_ID:-$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')}"
echo "$step" >>"$BK_ORDER"
case "$*" in *"Skip-ahead: this session does step $step; steps S001 are set aside (blocked)"*) echo "$step" >>"$BK_ORDER.skip" ;; esac
if [ "$step" = S001 ]; then
  case "${BK_MODE:-fault}" in
    limit) [ -f "$BK_ORDER.lim" ] || { : >"$BK_ORDER.lim"; echo "You've hit your usage limit"; exit 1; } ;;
    waiting) if [ "$(date +%s)" -lt "$BK_UNTIL" ]; then
               printf '\n### S001 — WAITING — now\n- Did: build running\n' >>loopster/PROGRESS.md
               git add loopster/PROGRESS.md && git commit -qm "chore(loopster): waiting S001" -- loopster/PROGRESS.md; echo "STEP_WAITING S001"; exit 0
             fi ;;
    *) if ! bash -c "${BK_GATE:-test -f $BK_FLAG}"; then
         echo "half work" >s1-work.txt
         printf '\n### S001 — ENV_FAULT — now\n- Error: database down\n- Probe: `%s`\n' "$BK_PROBE" >>loopster/PROGRESS.md
         git add loopster/PROGRESS.md && git commit -qm "chore(loopster): env fault S001" -- loopster/PROGRESS.md; echo LOOPSTER_ENV_FAULT; exit 0
       fi ;;
  esac
  git status --short >"$BK_ORDER.s1tree"; cp loopster/.state/resume-note "$BK_ORDER.s1note" 2>/dev/null
  [ -f s1-work.txt ] && { cp s1-work.txt "$BK_ORDER.restored"; git add s1-work.txt; }
fi
[ "$step" = S003 ] && : >"$BK_FLAG"
if [ "$step" = S003 ] && [ "${BK_S3:-}" = incomplete ]; then
  if [ ! -f "$BK_ORDER.s3inc" ]; then
    : >"$BK_ORDER.s3inc"; echo "s3 half" >s3-work.txt; sleep 2
    printf '\n### S003 — INCOMPLETE — now\n- Did: half\n' >>loopster/PROGRESS.md
    git add loopster/PROGRESS.md && git commit -qm "chore(loopster): handoff S003" -- loopster/PROGRESS.md; echo "STEP_INCOMPLETE S003"; exit 0
  fi
  git status --short >"$BK_ORDER.s3tree"; cp loopster/.state/resume-note "$BK_ORDER.s3note" 2>/dev/null
  [ -f s3-work.txt ] && { cp s3-work.txt "$BK_ORDER.s3restored"; git add s3-work.txt; }
fi
sed -i.bak "s/^- \[ \] \*\*$step\*\*/- [x] **$step**/" loopster/TASKS.md && rm -f loopster/TASKS.md.bak
printf '\n### %s — DONE — now\n- Did: stand-in\n' "$step" >>loopster/PROGRESS.md
git add loopster/TASKS.md loopster/PROGRESS.md && git commit -qm "feat: $step [$step]" -- loopster/TASKS.md loopster/PROGRESS.md $([ "$step" = S001 ] && [ -f s1-work.txt ] && echo s1-work.txt) $([ "$step" = S003 ] && [ -f s3-work.txt ] && echo s3-work.txt)
echo "STEP_DONE $step"
EOF
chmod +x "$T/bin/blocked-claude"
printf '#!/usr/bin/env bash\nn=$(( $(cat "%s" 2>/dev/null || echo 0) + 1 )); echo $n >"%s"; [ $n -ge 3 ] && : >"%s"; [ $n -ge 3 ]\n' "$T/bk.pn" "$T/bk.pn" "$T/bk.flag" >"$T/bin/bk-probe"; chmod +x "$T/bin/bk-probe"
# bk_prog <slug> [2]: the 3-step program (2: only S001 and S002); s1-work.txt committed by an earlier case is removed
bk_prog() { printf '# Loop tasks — %s\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:opus-high par} One. Verify: true\n- [ ] **S002** {rung:opus-high after:S001} Two. Verify: true\n' "$1" >"$T/$1.md"
  [ "${2:-3}" = 2 ] || printf -- '- [ ] **S003** {rung:opus-high par} Three. Verify: true\n' >>"$T/$1.md"
  [ -z "$(git ls-files s1-work.txt)" ] || { git rm -q s1-work.txt && git commit -qm "rm s1-work" -- s1-work.txt; }
  [ -z "$(git ls-files s3-work.txt)" ] || { git rm -q s3-work.txt && git commit -qm "rm s3-work" -- s3-work.txt; }
  loopster/new_program.sh "$1" "$T/$1.md" --no-start >/dev/null 2>&1; rm -f "$T"/bk.order* "$T/bk.flag" "$T/bk.pn" loopster/.state/blocked.json loopster/.state/connection.json; }
# the connection check reads a fresh "ok" from its cache (no test opens a real connection)
bk_conn_ok() { printf '{"at": %s, "result": {"ok": true, "kind": "connection", "checks": []}}\n' "$(date +%s)" >loopster/.state/connection.json; }
bk_run() { env BK_ORDER="$T/bk.order" BK_FLAG="$T/bk.flag" LOOPSTER_CLAUDE_BIN="$T/bin/blocked-claude" ENV_BACKOFF_MAX=1s LOOPSTER_CONN_MAX_AGE=86400 "$@" loopster/runner.sh >/dev/null 2>&1; }
# A: LOOPSTER_BLOCK_AFTER=5s, the probe passes only once S003 has run
bk_prog bka; bk_conn_ok; n0="$(wc -l <loopster/loopster.log)"
bk_run LOOPSTER_BLOCK_AFTER=5s BK_PROBE="test -f $T/bk.flag"; rc=$?; tail -n +$((n0 + 1)) loopster/loopster.log >"$T/bka.log"
f0=$fails; check "blocked: S003 runs before S001 and S002 (skip ahead), then S001, then S002 (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(tr '\\n' ' ' <'$T/bk.order')\" = 'S001 S003 S001 S002 ' ]"; [ "$fails" = "$f0" ] || show "$T/bka.log" "$T/bk.order"
check "blocked: the log has blocked:, skip ahead: and unblocked: lines in that order" bash -c "grep -nE 'blocked: S001 — probe: test -f .* exited 1; waited 1 min \\(LOOPSTER_BLOCK_AFTER=5s\\); parked 1 files on loopster/parked/S001\$' '$T/bka.log' | grep -q . && grep -qxE '\\[[^]]*\\] skip ahead: S003 \\(S001 blocked; held up: S002\\)' '$T/bka.log' && grep -qE 'unblocked: S001 — probe passed; runs next' '$T/bka.log' && [ \"\$(grep -nE 'blocked: S001 —|skip ahead: S003|unblocked: S001' '$T/bka.log' | cut -d: -f1 | tr '\\n' ' ')\" = \"\$(grep -nE 'blocked: S001 —|skip ahead: S003|unblocked: S001' '$T/bka.log' | cut -d: -f1 | sort -n | tr '\\n' ' ')\" ]"
f0=$fails; check "blocked: the parked attempt file comes back on S001's return, is committed with it, the branch goes" bash -c "[ \"\$(cat '$T/bk.order.restored')\" = 'half work' ] && grep -qE 'unpark: S001 — restored 1 files from loopster/parked/S001\$' '$T/bka.log' && grep -qE 'parked branch loopster/parked/S001 removed \\(step done\\)\$' '$T/bka.log' && ! git show-ref --verify --quiet refs/heads/loopster/parked/S001 && git log --format=%s -- s1-work.txt | grep -qx 'feat: S001 \\[S001\\]'"; [ "$fails" = "$f0" ] || show "$T/bka.log"
f0=$fails; check "blocked: UNBLOCKED entry committed; the returning attempt's metrics (returned, unparked); step done names S001 next, not S002" bash -c "p=\$(ls -d loopster/archive/*-bka)/PROGRESS.md; grep -qE '^### S001 — UNBLOCKED — ' \$p && grep -qxF -- '- Handoff: runs next; parked files come back first' \$p && git log --format=%s | grep -qx 'chore(loopster): unblocked S001' && grep '\"step\": *\"S001\"' loopster/archive/*-bka/metrics.jsonl | grep '\"returned\": *\"\\{0,1\\}1' | grep -q '\"unparked\": *\"\\{0,1\\}1' && grep -qE 'step done: S003 .*; next: S001\$' '$T/bka.log' && ! grep -q 'waiting on blocked' '$T/bka.log'"; [ "$fails" = "$f0" ] || show loopster/archive/*-bka/metrics.jsonl
f0=$fails; check "blocked: BLOCKED entry and owner-queue line committed by the runner" bash -c "p=\$(ls -d loopster/archive/*-bka)/PROGRESS.md; grep -qE '^### S001 — BLOCKED — ' \$p && grep -qxF -- '- Parked: 1 files on branch loopster/parked/S001 (s1-work.txt)' \$p && grep -qxF -- '- Held up: S002 (they depend on it); next: S003 (skip ahead)' \$p && grep -qF 'bka S001 blocked · owner: fix probe: test -f' loopster/OWNER_QUEUE.md && grep -qF 'its work is on branch loopster/parked/S001' loopster/OWNER_QUEUE.md && git log --format=%s | grep -qx 'chore(loopster): blocked S001'"; [ "$fails" = "$f0" ] || show loopster/archive/*-bka/PROGRESS.md
f0=$fails; check "blocked: the skip-ahead worker got LOOPSTER_STEP_ID and the prompt line; metrics and blocked.json" bash -c "[ \"\$(cat '$T/bk.order.skip')\" = S003 ] && grep '\"step\": *\"S003\"' loopster/archive/*-bka/metrics.jsonl | grep -q '\"skip_ahead\": *\"\\{0,1\\}1' && grep -q '\"blocked\": *\\[\\]' loopster/.state/blocked.json"; [ "$fails" = "$f0" ] || show "$T/bk.order.skip" loopster/archive/*-bka/metrics.jsonl
check "blocked: working tree clean after the run" bash -c "[ -z \"\$(git status --short)\" ]"
# B: LOOPSTER_BLOCK_AFTER=0: 4.1 — S001 waits on its probe (passes on the 3rd run), no engine call, no new lines
bk_prog bkb; n0="$(wc -l <loopster/loopster.log)"
bk_run LOOPSTER_BLOCK_AFTER=0 BK_PROBE="$T/bin/bk-probe"; rc=$?; tail -n +$((n0 + 1)) loopster/loopster.log >"$T/bkb.log"
f0=$fails; check "blocked off (0): the 4.1 order S001 S001 S002 S003, probe waits, no blocked/skip/connection lines (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(tr '\\n' ' ' <'$T/bk.order')\" = 'S001 S001 S002 S003 ' ] && [ \"\$(grep -c 'environment fault (probe' '$T/bkb.log')\" -eq 2 ] && ! grep -qE 'blocked:|skip ahead|unblocked|connection:|same fault' '$T/bkb.log' && [ ! -e loopster/.state/blocked.json ] && [ ! -e loopster/.state/connection.json ] && [ ! -e '$T/bk.order.skip' ]"; [ "$fails" = "$f0" ] || show "$T/bkb.log"
# W: S001 and S002 only: S001 is blocked, nothing is ready, the loop waits on it (re-checks with back-off) until the
# probe passes, then S001 (its parked file back) and S002 run
bk_prog bkw 2; bk_conn_ok; n0="$(wc -l <loopster/loopster.log)"; g="test \$(date +%s) -ge $(( $(date +%s) + 30 ))"
bk_run LOOPSTER_BLOCK_AFTER=5s BK_PROBE="$g" BK_GATE="$g"; rc=$?; tail -n +$((n0 + 1)) loopster/loopster.log >"$T/bkw.log"
f0=$fails; check "waiting on blocked: order S001 S001 S002; wait, failed re-check, unblock and unpark lines (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(tr '\\n' ' ' <'$T/bk.order')\" = 'S001 S001 S002 ' ] && grep -qE 'waiting on blocked: S001 \\(held up: 1\\); next check in 1 min \\(until [0-9]{2}:[0-9]{2} UTC\\)\$' '$T/bkw.log' && grep -qE 'blocked check: S001 — still failing \\(probe test .* exited 1\\)\$' '$T/bkw.log' && grep -qE 'unblocked: S001 — probe passed; runs next\$' '$T/bkw.log' && grep -qE 'unpark: S001 — restored 1 files' '$T/bkw.log' && [ \"\$(cat '$T/bk.order.restored')\" = 'half work' ] && [ ! -e loopster/.state/wait ]"; [ "$fails" = "$f0" ] || show "$T/bkw.log" "$T/bk.order"
check "waiting on blocked: owner-queue line once, committed; the program waited (not archived) until S001 was done" bash -c "[ \"\$(grep -c 'Loopster waits on blocked steps · bkw S001 · owner: fix them, then retry now or mark resolved, or defer them · meanwhile: nothing runs; held up: 1 steps' loopster/OWNER_QUEUE.md)\" -eq 1 ] && git log --format=%s | grep -qx 'chore(loopster): waiting on blocked S001' && [ \"\$(grep -n 'unblocked: S001\\|archived' '$T/bkw.log' | head -n 1 | grep -c unblocked)\" -eq 1 ] && [ -z \"\$(git status --short)\" ]"
# C: the connection is down: the clock does not run, S001 is never blocked (no skip); 4.1 order once the probe passes
bk_prog bkc; printf '{"at": %s, "result": {"ok": false, "kind": "connection", "checks": [{"host": "api.example.test", "check": "dns", "ok": false, "ms": 0, "error": "no route"}]}}\n' "$(date +%s)" >loopster/.state/connection.json
n0="$(wc -l <loopster/loopster.log)"; g="test \$(date +%s) -ge $(( $(date +%s) + 8 ))"
bk_run LOOPSTER_BLOCK_AFTER=5s BK_PROBE="$g" BK_GATE="$g"; rc=$?; tail -n +$((n0 + 1)) loopster/loopster.log >"$T/bkc.log"
f0=$fails; check "connection down: no block, no skip; S001 S001 S002 S003; one connection: down line (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(tr '\\n' ' ' <'$T/bk.order')\" = 'S001 S001 S002 S003 ' ] && [ \"\$(grep -c 'connection: down (api.example.test dns: no route); Loopster waits, no step is blocked' '$T/bkc.log')\" -eq 1 ] && ! grep -qE 'blocked:|skip ahead|unblocked' '$T/bkc.log'"; [ "$fails" = "$f0" ] || show "$T/bkc.log"
# L: a usage limit wait (15 s here) is longer than LOOPSTER_BLOCK_AFTER and never blocks
bk_prog bkl; bk_conn_ok; n0="$(wc -l <loopster/loopster.log)"
bk_run LOOPSTER_BLOCK_AFTER=5s BK_MODE=limit LIMIT_FALLBACK_WAIT=6s; rc=$?; tail -n +$((n0 + 1)) loopster/loopster.log >"$T/bkl.log"
f0=$fails; check "usage limit: no block, no skip; S001 S001 S002 S003 (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(tr '\\n' ' ' <'$T/bk.order')\" = 'S001 S001 S002 S003 ' ] && grep -q 'account usage limit reached' '$T/bkl.log' && ! grep -qE 'blocked:|skip ahead|unblocked' '$T/bkl.log'"; [ "$fails" = "$f0" ] || show "$T/bkl.log"
# J: the step's own WAITING job for longer than LOOPSTER_BLOCK_AFTER: it is progressing, never blocked
bk_prog bkj; bk_conn_ok; n0="$(wc -l <loopster/loopster.log)"
bk_run LOOPSTER_BLOCK_AFTER=5s BK_MODE=waiting BK_UNTIL="$(( $(date +%s) + 7 ))"; rc=$?; tail -n +$((n0 + 1)) loopster/loopster.log >"$T/bkj.log"
f0=$fails; check "own WAITING job: no block, no skip; S001 until done, then S002 S003 (rc=$rc)" bash -c "[ $rc -eq 0 ] && tr '\\n' ' ' <'$T/bk.order' | grep -qE '^(S001 ){3,}S002 S003 \$' && ! grep -qE 'blocked:|skip ahead|unblocked' '$T/bkj.log'"; [ "$fails" = "$f0" ] || show "$T/bkj.log" "$T/bk.order"
# Z: LOOPSTER_BLOCK_AFTER set to 0 while S001 is blocked: it is unblocked at once and the 4.1 order runs
bk_prog bkz; python3 -B loopster/engine/blocked.py mark --step S001 --kind owner --reason "set aside" --state loopster/.state/blocked.json --program bkz >/dev/null
n0="$(wc -l <loopster/loopster.log)"; bk_run LOOPSTER_BLOCK_AFTER=0 BK_GATE=true; rc=$?; tail -n +$((n0 + 1)) loopster/loopster.log >"$T/bkz.log"
f0=$fails; check "LOOPSTER_BLOCK_AFTER=0 with a blocked step: unblocked (LOOPSTER_BLOCK_AFTER=0), then S001 S002 S003 (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(tr '\\n' ' ' <'$T/bk.order')\" = 'S001 S002 S003 ' ] && grep -qE 'unblocked: S001 — LOOPSTER_BLOCK_AFTER=0; runs next\$' '$T/bkz.log' && grep -q '\"blocked\": *\\[\\]' loopster/.state/blocked.json"; [ "$fails" = "$f0" ] || show "$T/bkz.log"
# H (S013a): S003 (skip ahead) ends INCOMPLETE with a new file while S001 is blocked; S001's probe then passes: S003's
# half-work is set aside on loopster/parked/S003 (kind switch), S001 starts on a clean tree with nothing "dirty before the
# step", S003 later gets its file back. Metrics: env_fault rows carry fault_scope and block_secs (none at 0, case B).
bk_prog bkh; bk_conn_ok; n0="$(wc -l <loopster/loopster.log)"
bk_run LOOPSTER_BLOCK_AFTER=5s BK_PROBE="test -f $T/bk.flag" BK_S3=incomplete; rc=$?; tail -n +$((n0 + 1)) loopster/loopster.log >"$T/bkh.log"
f0=$fails; check "switch: order S001 S003 S001 S002 S003; S003's half-work set aside before S001 runs (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(tr '\\n' ' ' <'$T/bk.order')\" = 'S001 S003 S001 S002 S003 ' ] && grep -qE 'set aside: S003 — 1 files parked on loopster/parked/S003 \\(S001 runs first\\)\$' '$T/bkh.log' && [ \"\$(grep -nE 'unblocked: S001|set aside: S003|unpark: S001' '$T/bkh.log' | cut -d: -f1 | tr '\\n' ' ')\" = \"\$(grep -nE 'unblocked: S001|set aside: S003|unpark: S001' '$T/bkh.log' | cut -d: -f1 | sort -n | tr '\\n' ' ')\" ]"; [ "$fails" = "$f0" ] || show "$T/bkh.log" "$T/bk.order"
f0=$fails; check "switch: S001 starts with only its own restored file; nothing dirty before the step" bash -c "[ \"\$(cat '$T/bk.order.s1tree')\" = '?? s1-work.txt' ] && [ \"\$(sed -n '/^dirty before the step/,/^dirty now/p' '$T/bk.order.s1note' | wc -l)\" -eq 2 ] && grep -qx 's1-work.txt' <(sed -n '/^attempt files/,/^foreign/p' '$T/bk.order.s1note' | cut -c4-)"; [ "$fails" = "$f0" ] || show "$T/bk.order.s1tree" "$T/bk.order.s1note"
f0=$fails; check "switch: S003 gets its file back (resume note says why), commits it; branch removed" bash -c "[ \"\$(cat '$T/bk.order.s3restored')\" = 's3 half' ] && [ \"\$(cat '$T/bk.order.s3tree')\" = '?? s3-work.txt' ] && grep -qxF 'reason=parked work restored from loopster/parked/S003 (the step was set aside: switch: set aside: S001 runs first)' '$T/bk.order.s3note' && [ \"\$(sed -n '/^dirty before the step/,/^dirty now/p' '$T/bk.order.s3note' | wc -l)\" -eq 2 ] && grep -qE 'unpark: S003 — restored 1 files from loopster/parked/S003\$' '$T/bkh.log' && git log --format=%s -- s3-work.txt | grep -qx 'feat: S003 \\[S003\\]' && ! git show-ref --verify --quiet refs/heads/loopster/parked/S003"; [ "$fails" = "$f0" ] || show "$T/bkh.log" "$T/bk.order.s3note"
f0=$fails; check "env_fault rows: fault_scope=step and block_secs at 5s; neither at LOOPSTER_BLOCK_AFTER=0" bash -c "r=\$(grep '\"outcome\": *\"env_fault\"' loopster/archive/*-bkh/metrics.jsonl | grep '\"step\": *\"S001\"'); [ -n \"\$r\" ] && printf '%s\\n' \"\$r\" | grep -q '\"fault_scope\": *\"step\"' && printf '%s\\n' \"\$r\" | grep -qE '\"block_secs\": *\"?[1-9][0-9]*' && grep -q '\"outcome\": *\"env_fault\"' loopster/archive/*-bkb/metrics.jsonl && ! grep -qE 'fault_scope|block_secs' loopster/archive/*-bkb/metrics.jsonl"; [ "$fails" = "$f0" ] || show loopster/archive/*-bkh/metrics.jsonl
# O (S016, § 14.7): the owner's skip of S001 (queued before the start) sets it aside at once (kind owner, nothing to
# park), S003 runs (skip ahead); S003 queues the owner's resolve of S001, which the runner applies next: S001, S002.
bk_prog bko; bk_conn_ok; n0="$(wc -l <loopster/loopster.log)"
python3 -B loopster/controls.py --loop-dir loopster request skip --step S001 --reason "needs the owner" --actor selftest --no-apply >/dev/null
printf '#!/usr/bin/env bash\n[ "${LOOPSTER_STEP_ID:-}" = S003 ] && python3 -B loopster/controls.py --loop-dir loopster request resolve --step S001 --reason "db is back" --actor selftest --no-apply >/dev/null\nexec "%s" "$@"\n' "$T/bin/blocked-claude" >"$T/bin/bko-claude"; chmod +x "$T/bin/bko-claude"
env BK_ORDER="$T/bk.order" BK_FLAG="$T/bk.flag" LOOPSTER_CLAUDE_BIN="$T/bin/bko-claude" ENV_BACKOFF_MAX=1s LOOPSTER_CONN_MAX_AGE=86400 LOOPSTER_BLOCK_AFTER=5m BK_GATE=true loopster/runner.sh >/dev/null 2>&1; rc=$?; tail -n +$((n0 + 1)) loopster/loopster.log >"$T/bko.log"
f0=$fails; check "owner skip + resolve: S003 S001 S002; blocked (owner), skip ahead, unblocked (owner resolved) in order (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(tr '\\n' ' ' <'$T/bk.order')\" = 'S003 S001 S002 ' ] && grep -qE 'blocked: S001 — owner: needs the owner; set aside by selftest \\(skip\\); nothing to park\$' '$T/bko.log' && grep -qE 'skip ahead: S003 \\(S001 blocked; held up: S002\\)' '$T/bko.log' && grep -qE 'unblocked: S001 — owner resolved: db is back; runs next\$' '$T/bko.log' && [ \"\$(grep -nE 'blocked: S001 —|skip ahead: S003|unblocked: S001' '$T/bko.log' | cut -d: -f1 | tr '\\n' ' ')\" = \"\$(grep -nE 'blocked: S001 —|skip ahead: S003|unblocked: S001' '$T/bko.log' | cut -d: -f1 | sort -n | tr '\\n' ' ')\" ]"; [ "$fails" = "$f0" ] || show "$T/bko.log" "$T/bk.order"
f0=$fails; check "owner skip + resolve: BLOCKED (owner) and UNBLOCKED entries committed, audit lines applied, tree clean" bash -c "p=\$(ls -d loopster/archive/*-bko)/PROGRESS.md; grep -qxF -- '- Did: owner set the step aside (skip, by selftest): needs the owner' \$p && grep -qxF -- '- Did: owner resolved: db is back' \$p && [ \"\$(grep -c '\"kind\": \"apply\"' loopster/.state/controls.log)\" -ge 2 ] && [ ! -s loopster/.state/problem-actions ] && [ -z \"\$(git status --short)\" ]"; [ "$fails" = "$f0" ] || show loopster/archive/*-bko/PROGRESS.md "$T/bko.log"
# P (S013c, § 14.5 LOOPSTER_PARALLEL > 1): S001 par faults in its worktree (half-work s1-work.txt, ENV_FAULT handoff with
# a probe that passes once S003 is done), S002 after:S001, S003 par sleeps 12 s. S001's clock runs during the dispatch
# hold; at 5 s it is blocked with no parking (worktree and branch loopster/S001 kept), S003 finishes, the re-check after it
# unblocks S001, which gets the next slot in its kept worktree (its half-work still there), then S002 runs.
cat >"$T/bin/bkpar-claude" <<'EOF'
#!/usr/bin/env bash
id="${LOOPSTER_STEP_ID:-$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')}"
echo "$id" >>"$BK_ORDER"; echo "$id $PWD" >>"$BK_ORDER.cwd"
mkdir -p loopster/.state/handoff
if [ "$id" = S001 ] && [ ! -f "$BK_FLAG" ]; then
  echo "half work" >s1-work.txt
  printf 'status: ENV_FAULT\nmarker: LOOPSTER_ENV_FAULT\n--- progress\n### S001 — ENV_FAULT — now\n- Error: database down\n- Probe: `test -f %s`\n--- probe\ntest -f %s\n' "$BK_FLAG" "$BK_FLAG" >loopster/.state/handoff/S001.md
  echo LOOPSTER_ENV_FAULT; exit 0
fi
if [ "$id" = S003 ]; then
  sleep 12; cp "$BK_MAIN/loopster/.state/blocked.json" "$BK_ORDER.bj" 2>/dev/null
  [ -d "$BK_MAIN/loopster/.worktrees/S001" ] && git -C "$BK_MAIN" show-ref --verify --quiet refs/heads/loopster/S001 && : >"$BK_ORDER.kept"
  : >"$BK_FLAG"
fi
[ "$id" = S001 ] && [ -f s1-work.txt ] && cp s1-work.txt "$BK_ORDER.restored"
echo "$id" >"out-$id.txt"; git add "out-$id.txt" $([ "$id" = S001 ] && [ -f s1-work.txt ] && echo s1-work.txt) && git commit -qm "feat: $id [$id]"
printf 'status: DONE\nmarker: STEP_DONE %s\n--- progress\n### %s — DONE — now\n- Did: stand-in\n' "$id" "$id" >"loopster/.state/handoff/$id.md"
echo "STEP_DONE $id"
EOF
chmod +x "$T/bin/bkpar-claude"
bk_prog bkp; bk_conn_ok; n0="$(wc -l <loopster/loopster.log)"
bk_run LOOPSTER_PARALLEL=2 LOOPSTER_BLOCK_AFTER=5s BK_MAIN="$PWD" LOOPSTER_CLAUDE_BIN="$T/bin/bkpar-claude"; rc=$?; tail -n +$((n0 + 1)) loopster/loopster.log >"$T/bkp.log"
f0=$fails; check "parallel blocked: S001 and S003 run, S001 is blocked (work kept in its worktree), returns first, then S002 (rc=$rc)" bash -c "[ $rc -eq 0 ] && tr '\\n' ' ' <'$T/bk.order' | grep -qxE '(S001 S003|S003 S001) S001 S002 ' && grep -qE 'blocked: S001 — worker: worker reported LOOPSTER_ENV_FAULT, see the handoff; waited 1 min \\(LOOPSTER_BLOCK_AFTER=5s\\); work kept in worktree loopster/.worktrees/S001\$' '$T/bkp.log' && grep -qE 'unblocked: S001 — probe passed; runs next\$' '$T/bkp.log' && [ \"\$(grep -nE 'blocked: S001 —|step done: S003|unblocked: S001|dispatch: S001|dispatch: S002' '$T/bkp.log' | sed 's/^[0-9]*:\\[[^]]*\\] //; s/ —.*//; s/ \\[.*//; s/ →.*//' | tr '\\n' ',')\" = 'dispatch: S001,blocked: S001,step done: S003,unblocked: S001,dispatch: S001,dispatch: S002,' ]"; [ "$fails" = "$f0" ] || show "$T/bkp.log" "$T/bk.order"
f0=$fails; check "parallel blocked: no parking; worktree and branch loopster/S001 kept while blocked (blocked.json names it); S001 ran again in it with its half-work" bash -c "[ -e '$T/bk.order.kept' ] && grep -q '\"worktree\": *\"loopster/.worktrees/S001\"' '$T/bk.order.bj' && ! grep -q '\"ref\"' '$T/bk.order.bj' && [ \"\$(cat '$T/bk.order.restored')\" = 'half work' ] && [ \"\$(grep -c '^S001 $PWD/loopster/.worktrees/S001\$' '$T/bk.order.cwd')\" -eq 2 ] && [ -z \"\$(git for-each-ref refs/heads/loopster/parked/)\" ] && git log --format=%s -- s1-work.txt | grep -qx 'feat: S001 \\[S001\\]'"; [ "$fails" = "$f0" ] || show "$T/bkp.log" "$T/bk.order.bj" "$T/bk.order.cwd"
f0=$fails; check "parallel blocked: BLOCKED entry, owner-queue line, runner commit; metrics (fault_scope, returned); worktrees gone, tree clean" bash -c "p=\$(ls -d loopster/archive/*-bkp)/PROGRESS.md; grep -qE '^### S001 — BLOCKED — ' \$p && grep -qxF -- '- Parked: work kept in worktree loopster/.worktrees/S001 (branch loopster/S001)' \$p && grep -qF 'bkp S001 blocked · owner: fix worker: worker reported LOOPSTER_ENV_FAULT, see the handoff, then retry now' loopster/OWNER_QUEUE.md && git log --format=%s | grep -qx 'chore(loopster): blocked S001' && git log --format=%s | grep -qx 'chore(loopster): unblocked S001' && grep '\"outcome\": *\"env_fault\"' loopster/archive/*-bkp/metrics.jsonl | grep -q '\"fault_scope\": *\"step\"' && grep '\"step\": *\"S001\"' loopster/archive/*-bkp/metrics.jsonl | grep '\"outcome\": *\"done\"' | grep -q '\"returned\": *\"\\{0,1\\}1' && [ ! -e loopster/.worktrees/S001 ] && ! git show-ref --verify --quiet refs/heads/loopster/S001 && [ -z \"\$(git status --short)\" ]"; [ "$fails" = "$f0" ] || show loopster/archive/*-bkp/PROGRESS.md loopster/archive/*-bkp/metrics.jsonl
check "blocked: working tree clean after every case" bash -c "[ -z \"\$(git status --short)\" ]"
cd "$T/a/app" || exit 1
}

# ==== section skipahead: skip-ahead integration on a 6-step program: diamond, independent branch (4.2 S012)
sec_skipahead() {
section_env 5
export LOOPSTER_PARALLEL=1   # file order on the main tree (4.13: the default is auto)
# FEATURES §§ 14.2–14.5 end to end. S001 (top of a diamond S001 → S002, S003 → S004) faults with a probe that
# passes only once S006 has run; S005 → S006 is an independent branch. LOOPSTER_BLOCK_AFTER=5s: S001 is blocked and
# its two attempt files parked, S005 and S006 run (skip ahead), the re-check after S006 unblocks S001, its files
# come back, then S002, S003, S004. An owner's dirty tracked file and untracked file never move. A recording
# stand-in for loopster/engine/notify.py captures the notify events.
newrepo "$T/sa/app"; "$KIT/install.sh" "$T/sa/app" >/dev/null 2>&1; cd "$T/sa/app" || exit 1
sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md
printf 'app v1\n' >app.txt; printf 'notes v1\n' >notes.txt; git add app.txt notes.txt; git commit -qm "app" -- app.txt notes.txt
printf '# Loop tasks — sad\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:opus-high par} Top. Verify: true\n- [ ] **S002** {rung:opus-high after:S001} Left. Verify: true\n- [ ] **S003** {rung:opus-high after:S001} Right. Verify: true\n- [ ] **S004** {rung:opus-high after:S002,S003} Bottom. Verify: true\n- [ ] **S005** {rung:opus-high par} Branch. Verify: true\n- [ ] **S006** {rung:opus-high after:S005} Branch end. Verify: true\n' >"$T/sad.md"
loopster/new_program.sh sad "$T/sad.md" --no-start >/dev/null 2>&1
# Stand-in: does LOOPSTER_STEP_ID (else the first open step). S001 while $SA_FLAG is missing: writes s1-work.txt and
# changes app.txt, then an ENV_FAULT entry with the probe; once it passes it records and commits both files. S005
# records the tree, blocked.json, the parked branch (parking.py list, its diff and contents). S006 creates the flag.
cat >"$T/bin/sa-claude" <<'EOF'
#!/usr/bin/env bash
step="${LOOPSTER_STEP_ID:-$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')}"
echo "$step" >>"$SA"
case "$*" in *"Skip-ahead: this session does step $step; steps S001 are set aside (blocked)"*) echo "$step" >>"$SA.skip" ;; esac
files=""
if [ "$step" = S001 ]; then
  if [ ! -f "$SA_FLAG" ]; then
    echo "half work" >s1-work.txt; echo "app v2" >app.txt
    printf '\n### S001 — ENV_FAULT — now\n- Error: database down\n- Probe: `test -f %s`\n' "$SA_FLAG" >>loopster/PROGRESS.md
    git add loopster/PROGRESS.md && git commit -qm "chore(loopster): env fault S001" -- loopster/PROGRESS.md; echo LOOPSTER_ENV_FAULT; exit 0
  fi
  cat s1-work.txt app.txt >"$SA.restored" 2>&1; git status --short >"$SA.st1"; files="s1-work.txt app.txt"; git add $files
fi
if [ "$step" = S005 ]; then
  git status --short >"$SA.st5"; cp loopster/.state/blocked.json "$SA.bj"
  python3 -B loopster/engine/parking.py list --json >"$SA.pl"
  git diff --name-only loopster/parked/S001^ loopster/parked/S001 >"$SA.pd"
  { git show loopster/parked/S001:s1-work.txt; git show loopster/parked/S001:app.txt; } >"$SA.pk" 2>&1
fi
[ "$step" = S006 ] && : >"$SA_FLAG"
sed -i.bak "s/^- \[ \] \*\*$step\*\*/- [x] **$step**/" loopster/TASKS.md && rm -f loopster/TASKS.md.bak
printf '\n### %s — DONE — now\n- Did: stand-in\n' "$step" >>loopster/PROGRESS.md
git add loopster/TASKS.md loopster/PROGRESS.md && git commit -qm "feat: $step [$step]" -- loopster/TASKS.md loopster/PROGRESS.md $files
echo "STEP_DONE $step"
EOF
chmod +x "$T/bin/sa-claude"
cat >"$T/sa_check.py" <<'EOF'
import json, sys
mode, path = sys.argv[1], sys.argv[2]
if mode == "bj":  # blocked.json while S005 ran
    d = json.load(open(path)); b = d["blocked"]
    assert d["program"] == "sad" and len(b) == 1, d
    b = b[0]; p = b["parked"]
    assert (b["step"], b["kind"], b["by"], b["probe"]) == ("S001", "probe", "runner", "test -f " + sys.argv[3]), b
    assert b["held_up"] == ["S002", "S003", "S004"], b["held_up"]
    assert p["ref"] == "loopster/parked/S001" and sorted(p["files"]) == ["app.txt", "s1-work.txt"], p
    assert b["since"] >= b["clock_started"] and b["waited"] >= 5, b
elif mode == "end":  # blocked.json after the run
    d = json.load(open(path))
    assert d["blocked"] == [] and d["clocks"] == {} and d["history"]["S001"]["blocks"] == 1, d
elif mode == "pl":  # parking.py list --json while S005 ran
    rows = json.load(open(path))["parked"]
    assert [(r["branch"], sorted(r["files"]), r["state"]) for r in rows] == [("loopster/parked/S001", ["app.txt", "s1-work.txt"], "parked")], rows
elif mode == "metrics":
    rows = [json.loads(l) for l in open(path) if l.strip()]
    att = [r for r in rows if r.get("step")]
    one = lambda v: str(v) == "1"
    for s in ("S005", "S006"):
        r = [x for x in att if x["step"] == s]
        assert len(r) == 1 and one(r[0].get("skip_ahead")) and r[0].get("blocked_by") == "S001", r
    for s in ("S002", "S003", "S004"):
        assert all("skip_ahead" not in x and "returned" not in x for x in att if x["step"] == s), s
    ret = [x for x in att if x["step"] == "S001" and one(x.get("returned"))]
    assert len(ret) == 1 and str(ret[0].get("unparked")) == "2" and int(ret[0].get("blocked_secs")) > 0, ret
    assert "parked_conflict" not in ret[0], ret
else:
    sys.exit("unknown mode")
EOF
# The owner's own changes, dirty before every step: a modified tracked file and an untracked file
printf 'owner edit\n' >>notes.txt; printf 'owner draft\n' >owner-draft.txt; git status --short >"$T/sa.st0"
cp loopster/engine/notify.py "$T/sa-notify.keep"; export SA_NOTIFY="$T/sa.notify"; : >"$SA_NOTIFY"
printf 'import os, sys\nwith open(os.environ["SA_NOTIFY"], "a") as f:\n    f.write(" ".join(sys.argv[1:]) + "\\n")\n' >loopster/engine/notify.py
printf '{"at": %s, "result": {"ok": true, "kind": "connection", "checks": []}}\n' "$(date +%s)" >loopster/.state/connection.json
n0="$(wc -l <loopster/loopster.log)"
env SA="$T/sa.order" SA_FLAG="$T/sa.flag" LOOPSTER_CLAUDE_BIN="$T/bin/sa-claude" ENV_BACKOFF_MAX=1s LOOPSTER_CONN_MAX_AGE=86400 \
  LOOPSTER_BLOCK_AFTER=5s LOOPSTER_NOTIFY=on loopster/runner.sh >/dev/null 2>&1; rc=$?
tail -n +$((n0 + 1)) loopster/loopster.log >"$T/sa.log"
for i in $(seq 1 50); do grep -q -- '--event unblocked' "$SA_NOTIFY" && break; sleep 0.2; done
cp "$T/sa-notify.keep" loopster/engine/notify.py
A="$(ls -d loopster/archive/*-sad 2>/dev/null | head -n 1)"
f0=$fails; check "skip ahead: order S001 S005 S006 S001 S002 S003 S004; S005 and S006 got the skip-ahead prompt (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(tr '\\n' ' ' <'$T/sa.order')\" = 'S001 S005 S006 S001 S002 S003 S004 ' ] && [ \"\$(tr '\\n' ' ' <'$T/sa.order.skip')\" = 'S005 S006 ' ]"; [ "$fails" = "$f0" ] || show "$T/sa.log" "$T/sa.order"
f0=$fails; check "skip ahead: log lines blocked, skip ahead S005, failed re-check (after S005; one before it is optional, timing), skip ahead S006, unblocked, unpark, branch removed, in order" bash -c "
  grep -qE 'blocked: S001 — probe: test -f .* exited 1; waited 1 min \\(LOOPSTER_BLOCK_AFTER=5s\\); parked 2 files on loopster/parked/S001\$' '$T/sa.log' &&
  grep -qE 'skip ahead: S005 \\(S001 blocked; held up: S002, S003, S004\\)\$' '$T/sa.log' &&
  grep -qE 'blocked check: S001 — still failing \\(probe test -f .* exited 1\\)\$' '$T/sa.log' &&
  grep -qE 'skip ahead: S006 \\(S001 blocked; held up: S002, S003, S004\\)\$' '$T/sa.log' &&
  grep -qE 'unblocked: S001 — probe passed; runs next\$' '$T/sa.log' &&
  grep -qE 'unpark: S001 — restored 2 files from loopster/parked/S001\$' '$T/sa.log' &&
  grep -qE 'parked branch loopster/parked/S001 removed \\(step done\\)\$' '$T/sa.log' &&
  ! grep -qE 'waiting on blocked|park failed|unpark conflict|same fault' '$T/sa.log' &&
  o=\"\$(grep -nE 'blocked: S001 —|skip ahead: S00[56]|blocked check: S001|unblocked: S001|unpark: S001|parked branch loopster/parked/S001' '$T/sa.log' | sed -E 's/^[0-9]+:\\[[^]]*\\] (blocked: S001 —|skip ahead: S00[56]|blocked check|unblocked|unpark:|parked branch).*/\\1/' | tr '\\n' '|')\" && o=\"\${o/#blocked: S001 —|blocked check|/blocked: S001 —|}\" &&
  [ \"\$o\" = 'blocked: S001 —|skip ahead: S005|blocked check|skip ahead: S006|unblocked|unpark:|parked branch|' ]"; [ "$fails" = "$f0" ] || { grep -E 'blocked|skip ahead|unpark|parked branch' "$T/sa.log" >"$T/sa.key"; show "$T/sa.key"; }
f0=$fails; check "skip ahead: while S005 ran, loopster/parked/S001 held exactly the 2 attempt files, they were gone from the tree, blocked.json had S001" bash -c "python3 -B '$T/sa_check.py' pl '$T/sa.order.pl' && [ \"\$(sort '$T/sa.order.pd' | tr '\\n' ' ')\" = 'app.txt s1-work.txt ' ] && [ \"\$(tr '\\n' ' ' <'$T/sa.order.pk')\" = 'half work app v2 ' ] && ! grep -qE 's1-work.txt|app.txt' '$T/sa.order.st5' && python3 -B '$T/sa_check.py' bj '$T/sa.order.bj' '$T/sa.flag'"; [ "$fails" = "$f0" ] || show "$T/sa.order.bj" "$T/sa.order.pl" "$T/sa.order.st5"
f0=$fails; check "skip ahead: S001's parked files came back on its return and are committed with it; the branch is gone; blocked.json is empty" bash -c "[ \"\$(tr '\\n' ' ' <'$T/sa.order.restored')\" = 'half work app v2 ' ] && grep -qx ' M app.txt' '$T/sa.order.st1' && grep -qx '?? s1-work.txt' '$T/sa.order.st1' && c=\$(git log --format=%h --grep='^feat: S001 \\[S001\\]\$') && [ \"\$(git show \$c:s1-work.txt)\" = 'half work' ] && [ \"\$(git show \$c:app.txt)\" = 'app v2' ] && ! git show-ref --verify --quiet refs/heads/loopster/parked/S001 && [ -z \"\$(git for-each-ref refs/heads/loopster/parked)\" ] && python3 -B '$T/sa_check.py' end loopster/.state/blocked.json"; [ "$fails" = "$f0" ] || show "$T/sa.order.restored" "$T/sa.order.st1" loopster/.state/blocked.json
f0=$fails; check "skip ahead: BLOCKED and UNBLOCKED entries, runner commits, one owner-queue line naming the parked branch" bash -c "[ -n '$A' ] && p='$A/PROGRESS.md' && [ \"\$(grep -cE '^### S001 — BLOCKED — ' \$p)\" -eq 1 ] && grep -qxF -- '- Parked: 2 files on branch loopster/parked/S001 (app.txt, s1-work.txt)' \$p && grep -qxF -- '- Held up: S002, S003, S004 (they depend on it); next: S005 (skip ahead)' \$p && [ \"\$(grep -cE '^### S001 — UNBLOCKED — ' \$p)\" -eq 1 ] && grep -qxF -- '- Did: probe passed' \$p && git log --format=%s | grep -qx 'chore(loopster): blocked S001' && git log --format=%s | grep -qx 'chore(loopster): unblocked S001' && [ \"\$(grep -c 'sad S001 blocked · owner: fix probe: test -f' loopster/OWNER_QUEUE.md)\" -eq 1 ] && grep -qF 'meanwhile: steps that do not depend on it run; held up: S002, S003, S004; its work is on branch loopster/parked/S001' loopster/OWNER_QUEUE.md && ! grep -q 'waits on blocked steps' loopster/OWNER_QUEUE.md"; [ "$fails" = "$f0" ] || { show "$A/PROGRESS.md" loopster/OWNER_QUEUE.md; }
f0=$fails; check "skip ahead: metrics: S005 and S006 skip_ahead=1 blocked_by=S001; S001's return returned=1 unparked=2 blocked_secs>0" python3 -B "$T/sa_check.py" metrics "$A/metrics.jsonl"; [ "$fails" = "$f0" ] || show "$A/metrics.jsonl"
f0=$fails; check "skip ahead: notify events blocked S001, skip_ahead S005 and S006, unblocked S001" bash -c "
  grep -q -- 'emit --event blocked --program sad --step S001 --detail S001 probe; held up: 3\$' '$SA_NOTIFY' &&
  grep -q -- 'emit --event skip_ahead --program sad --step S005 --detail S005; blocked: S001; held up: 3\$' '$SA_NOTIFY' &&
  grep -q -- 'emit --event skip_ahead --program sad --step S006 --detail S006; blocked: S001; held up: 3\$' '$SA_NOTIFY' &&
  grep -q -- 'emit --event unblocked --program sad --step S001 --detail S001; probe passed\$' '$SA_NOTIFY' &&
  ! grep -q -- '--event waiting_blocked' '$SA_NOTIFY'"; [ "$fails" = "$f0" ] || show "$SA_NOTIFY"
f0=$fails; check "skip ahead: no foreign file moved: the owner's notes.txt and owner-draft.txt keep content and status, never parked" bash -c "[ \"\$(git status --short)\" = \"\$(cat '$T/sa.st0')\" ] && [ \"\$(cat notes.txt)\" = \"\$(printf 'notes v1\\nowner edit')\" ] && [ \"\$(cat owner-draft.txt)\" = 'owner draft' ] && grep -qx ' M notes.txt' '$T/sa.order.st5' && grep -qx '?? owner-draft.txt' '$T/sa.order.st5' && ! grep -qE 'notes.txt|owner-draft' '$T/sa.order.pd' && [ \"\$(git log --format=%s -- notes.txt | tr '\\n' ' ')\" = 'app ' ] && [ -z \"\$(git log --all --format=%h -- owner-draft.txt)\" ]"; [ "$fails" = "$f0" ] || { git status --short; cat "$T/sa.st0"; }
cd "$T" || exit 1
}

# ==== section owneraction: owner-action faults (OWNER-UX § 6d.1, 4.7 S005)
sec_owneraction() {
section_env 5
export LOOPSTER_PARALLEL=1   # file order on the main tree (4.13: the default is auto)
# S001 reports an ENV_FAULT with `Kind: owner` and a probe: the runner sets it aside at once (LOOPSTER_BLOCK_AFTER=1h, so
# no clock could have done it), parks its attempt file, holds S002 (after:S001) and runs S003 and S004 (skip ahead).
# The probe passes only after S004 has run and one re-check has failed: the loop then has nothing ready, holds with
# `waiting for owner:` and re-probes; the probe passes, S001 runs next with its parked file, then S002.
newrepo "$T/oa/app"; "$KIT/install.sh" "$T/oa/app" >/dev/null 2>&1; cd "$T/oa/app" || exit 1
sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md
printf '# Loop tasks — oad\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:opus-high par} Needs the widget. Verify: true\n- [ ] **S002** {rung:opus-high after:S001} Uses it. Verify: true\n- [ ] **S003** {rung:opus-high par} Other. Verify: true\n- [ ] **S004** {rung:opus-high after:S003} Other end. Verify: true\n' >"$T/oad.md"
loopster/new_program.sh oad "$T/oad.md" --no-start >/dev/null 2>&1
# the probe: fails until S004 has run, then fails once more (the re-check after S004), then passes
printf '#!/bin/sh\n[ -f "%s" ] || exit 1\n[ -f "%s.seen" ] && exit 0\n: >"%s.seen"; exit 1\n' "$T/oa.flag" "$T/oa.flag" "$T/oa.flag" >"$T/oa-probe.sh"
cat >"$T/bin/oa-claude" <<'EOF'
#!/usr/bin/env bash
step="${LOOPSTER_STEP_ID:-$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')}"
echo "$step" >>"$OA"
files=""
if [ "$step" = S001 ]; then
  if [ ! -f "$OA.first" ]; then
    : >"$OA.first"; echo "half work" >s1-work.txt
    printf '\n### S001 — ENV_FAULT — now\n- Error: widget missing\n- Kind: owner — install the widget: sudo apt install widget\n- Fault scope: step\n- Probe: `sh %s`\n' "$OA_PROBE" >>loopster/PROGRESS.md
    git add loopster/PROGRESS.md && git commit -qm "chore(loopster): env fault S001" -- loopster/PROGRESS.md; echo LOOPSTER_ENV_FAULT; exit 0
  fi
  cat s1-work.txt >"$OA.restored" 2>&1; files="s1-work.txt"; git add $files
fi
[ "$step" = S003 ] && cp loopster/.state/blocked.json "$OA.bj"
[ "$step" = S004 ] && : >"$OA_FLAG"
sed -i.bak "s/^- \[ \] \*\*$step\*\*/- [x] **$step**/" loopster/TASKS.md && rm -f loopster/TASKS.md.bak
printf '\n### %s — DONE — now\n- Did: stand-in\n' "$step" >>loopster/PROGRESS.md
git add loopster/TASKS.md loopster/PROGRESS.md && git commit -qm "feat: $step [$step]" -- loopster/TASKS.md loopster/PROGRESS.md $files
echo "STEP_DONE $step"
EOF
chmod +x "$T/bin/oa-claude"
cat >"$T/oa_check.py" <<'EOF'
import json, sys
mode, path = sys.argv[1], sys.argv[2]
if mode == "bj":  # blocked.json while S003 ran
    b = json.load(open(path))["blocked"]
    assert len(b) == 1, b
    b = b[0]
    assert (b["step"], b["kind"], b["reason"], b["waited"]) == ("S001", "owner_action", "owner:install the widget: sudo apt install widget", 0), b
    assert b["probe"] == "sh " + sys.argv[3] and b["held_up"] == ["S002"] and b["parked"]["files"] == ["s1-work.txt"], b
elif mode == "metrics":
    att = [json.loads(l) for l in open(path) if l.strip()]
    att = [r for r in att if r.get("step")]
    s1 = [r for r in att if r["step"] == "S001"]
    assert [r.get("outcome") for r in s1] == ["env_fault", "done"], s1
    assert s1[0].get("env_kind") == "owner_action" and s1[0].get("fault_scope") == "step", s1[0]
    assert str(s1[1].get("returned")) == "1" and str(s1[1].get("unparked")) == "1", s1[1]
else:
    sys.exit("unknown mode")
EOF
cp loopster/engine/notify.py "$T/oa-notify.keep"; export OA_NOTIFY="$T/oa.notify"; : >"$OA_NOTIFY"
printf 'import os, sys\nwith open(os.environ["OA_NOTIFY"], "a") as f:\n    f.write(" ".join(sys.argv[1:]) + "\\n")\n' >loopster/engine/notify.py
printf '{"at": %s, "result": {"ok": true, "kind": "connection", "checks": []}}\n' "$(date +%s)" >loopster/.state/connection.json
n0="$(wc -l <loopster/loopster.log)"
env OA="$T/oa.order" OA_FLAG="$T/oa.flag" OA_PROBE="$T/oa-probe.sh" LOOPSTER_CLAUDE_BIN="$T/bin/oa-claude" ENV_BACKOFF_MAX=1s \
  LOOPSTER_CONN_MAX_AGE=86400 LOOPSTER_BLOCK_AFTER=1h LOOPSTER_NOTIFY=on loopster/runner.sh >/dev/null 2>&1; rc=$?
tail -n +$((n0 + 1)) loopster/loopster.log >"$T/oa.log"
for i in $(seq 1 50); do grep -q -- '--event unblocked' "$OA_NOTIFY" && break; sleep 0.2; done
cp "$T/oa-notify.keep" loopster/engine/notify.py
A="$(ls -d loopster/archive/*-oad 2>/dev/null | head -n 1)"
f0=$fails; check "owner action: order S001 S003 S004 S001 S002; the parked step ran next once its probe passed (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(tr '\\n' ' ' <'$T/oa.order')\" = 'S001 S003 S004 S001 S002 ' ] && [ \"\$(cat '$T/oa.order.restored')\" = 'half work' ]"; [ "$fails" = "$f0" ] || show "$T/oa.log" "$T/oa.order"
f0=$fails; check "owner action: set aside at once (no back-off wait, no clock), skip ahead, waiting for owner, unblocked, unpark, in order" bash -c "
  grep -qE 'blocked: S001 — owner action: install the widget: sudo apt install widget; set aside at once \\(Kind: owner\\); parked 1 files on loopster/parked/S001\$' '$T/oa.log' &&
  grep -qE 'skip ahead: S003 \\(S001 blocked; held up: S002\\)\$' '$T/oa.log' &&
  grep -qE 'blocked check: S001 — still failing \\(waits for the owner; probe sh .* exited 1\\)\$' '$T/oa.log' &&
  grep -qE 'waiting for owner: S001 \\(install the widget: sudo apt install widget\\)\$' '$T/oa.log' &&
  grep -qE 'unblocked: S001 — probe passed; runs next\$' '$T/oa.log' &&
  grep -qE 'unpark: S001 — restored 1 files from loopster/parked/S001\$' '$T/oa.log' &&
  ! grep -qE 'environment fault \\(worker|park failed|same fault' '$T/oa.log' &&
  o=\"\$(grep -nE 'blocked: S001 —|skip ahead: S003|waiting for owner: S001|unblocked: S001|unpark: S001' '$T/oa.log' | sed -E 's/^[0-9]+:\\[[^]]*\\] (blocked: S001|skip ahead|waiting for owner|unblocked|unpark).*/\\1/' | tr '\\n' '|')\" &&
  [ \"\$o\" = 'blocked: S001|skip ahead|waiting for owner|unblocked|unpark|' ]"; [ "$fails" = "$f0" ] || { grep -E 'blocked|skip ahead|owner|unpark|fault' "$T/oa.log" >"$T/oa.key"; show "$T/oa.key"; }
f0=$fails; check "owner action: blocked.json while S003 ran: kind owner_action, reason owner:<what>, the entry's probe, held up S002, 1 parked file" python3 -B "$T/oa_check.py" bj "$T/oa.order.bj" "$T/oa-probe.sh"; [ "$fails" = "$f0" ] || show "$T/oa.order.bj"
f0=$fails; check "owner action: BLOCKED entry says set aside at once; owner-queue line names the action and the probe; notify owner_action (not blocked)" bash -c "[ -n '$A' ] && p='$A/PROGRESS.md' && grep -qxF -- '- Did: runner set the step aside at once: the worker reported an action only the owner can take (Kind: owner): install the widget: sudo apt install widget' \$p && grep -qxF -- '- Held up: S002 (they depend on it); next: S003 (skip ahead)' \$p && [ \"\$(grep -c 'oad S001 owner action · owner: install the widget: sudo apt install widget (Loopster runs it again by itself once \`sh ' loopster/OWNER_QUEUE.md)\" -eq 1 ] && grep -q -- 'emit --event owner_action --program oad --step S001 --detail S001 owner action; held up: 1\$' '$OA_NOTIFY' && ! grep -q -- '--event blocked ' '$OA_NOTIFY'"; [ "$fails" = "$f0" ] || show "$A/PROGRESS.md" loopster/OWNER_QUEUE.md "$OA_NOTIFY"
f0=$fails; check "owner action: metrics: S001 env_fault env_kind=owner_action fault_scope=step, then its return done returned=1 unparked=1" python3 -B "$T/oa_check.py" metrics "$A/metrics.jsonl"; [ "$fails" = "$f0" ] || show "$A/metrics.jsonl"
cd "$T" || exit 1
# -- LOOPSTER_PARALLEL=2 (review S009, 4.7 S009a): S001 and S003 (par) run on workers. S001's handoff is ENV_FAULT with
# `- Kind: owner — …` and its probe in the `--- probe` section, half work left in its worktree: par_finish sets it
# aside at once (kind owner_action, worktree kept, no clock), S002 (after:S001) is held, S003 runs on. S003 waits
# for the block, snapshots blocked.json and the kept worktree, then makes the probe pass. After S003 the re-check
# unblocks S001: it returns on its kept worktree (the half work is there) and finishes, then S002.
cat >"$T/bin/op-claude" <<'EOF'
#!/usr/bin/env bash
step="${LOOPSTER_STEP_ID:-$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')}"
echo "$step" >>"$OP"
if [ "${LOOPSTER_PARALLEL_WORKER:-}" = 1 ]; then
  echo "$step $PWD" >>"$OP.wt"; mkdir -p loopster/.state/handoff
  if [ "$step" = S001 ] && [ ! -f "$OP.first" ]; then
    : >"$OP.first"; echo "half work" >s1-work.txt
    printf 'status: ENV_FAULT\nmarker: LOOPSTER_ENV_FAULT\n--- progress\n### S001 — ENV_FAULT — 2026-12-07 10:00 UTC\n- Did: nothing yet\n- Error: widget missing\n- Kind: owner — install the widget: sudo apt install widget\n- Fault scope: step\n--- probe\nsh %s\n' "$OP_PROBE" >loopster/.state/handoff/S001.md
    echo LOOPSTER_ENV_FAULT; exit 0
  fi
  files="out-$step.txt"; echo "$step" >"out-$step.txt"
  [ "$step" = S001 ] && { cat s1-work.txt >"$OP.restored" 2>&1; files="$files s1-work.txt"; }
  if [ "$step" = S003 ]; then
    for i in $(seq 1 150); do grep -q '"owner_action"' "$OP_MAIN/loopster/.state/blocked.json" 2>/dev/null && break; sleep 0.2; done
    cp "$OP_MAIN/loopster/.state/blocked.json" "$OP.bj" 2>/dev/null; cat "$OP_MAIN/loopster/.worktrees/S001/s1-work.txt" >"$OP.kept" 2>&1; : >"$OP_FLAG"
  fi
  git add $files && git commit -qm "feat: $step [$step]"
  printf 'status: DONE\nmarker: STEP_DONE %s\n--- progress\n### %s — DONE — 2026-12-07 10:00 UTC\n- Did: stand-in\n- Verified: true\n- Commit: see git log\n- Handoff: none\n' "$step" "$step" >"loopster/.state/handoff/$step.md"
else
  sed -i.bak "s/^- \[ \] \*\*$step\*\*/- [x] **$step**/" loopster/TASKS.md && rm -f loopster/TASKS.md.bak
  printf '\n### %s — DONE — now\n- Did: stand-in\n' "$step" >>loopster/PROGRESS.md
  git add loopster/TASKS.md loopster/PROGRESS.md && git commit -qm "feat: $step [$step]" -- loopster/TASKS.md loopster/PROGRESS.md
fi
echo "STEP_DONE $step"
EOF
chmod +x "$T/bin/op-claude"
cat >"$T/op_check.py" <<'EOF'
import json, sys
mode, path = sys.argv[1], sys.argv[2]
if mode == "bj":  # blocked.json while S003 ran
    b = json.load(open(path))["blocked"]
    assert len(b) == 1, b
    b = b[0]
    assert (b["step"], b["kind"], b["reason"], b["waited"]) == ("S001", "owner_action", "owner:install the widget: sudo apt install widget", 0), b
    assert b["probe"] == "sh " + sys.argv[3] and b["held_up"] == ["S002"], b
    assert b["parked"] == {"worktree": "loopster/.worktrees/S001"}, b
elif mode == "metrics":
    att = [json.loads(l) for l in open(path) if l.strip()]
    s1 = [r for r in att if r.get("step") == "S001"]
    assert [r.get("outcome") for r in s1] == ["env_fault", "done"], s1
    assert s1[0].get("env_kind") == "owner_action" and s1[0].get("fault_scope") == "step", s1[0]
    assert s1[0].get("worker") in ("w1", "w2") and s1[0].get("worktree") is True, s1[0]
    assert str(s1[1].get("returned")) == "1" and s1[1].get("worker") in ("w1", "w2") and s1[1].get("merge") == "ff", s1[1]
else:
    sys.exit("unknown mode")
EOF
newrepo "$T/op/app"; "$KIT/install.sh" "$T/op/app" >/dev/null 2>&1; cd "$T/op/app" || exit 1
sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md
printf '# Loop tasks — opp\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:opus-high par} Needs the widget. Verify: true\n- [ ] **S002** {rung:opus-high after:S001} Uses it. Verify: true\n- [ ] **S003** {rung:opus-high par} Other. Verify: true\n' >"$T/opp.md"
loopster/new_program.sh opp "$T/opp.md" --no-start >/dev/null 2>&1
printf '#!/bin/sh\n[ -f "%s" ]\n' "$T/op.flag" >"$T/op-probe.sh"
cp loopster/engine/notify.py "$T/op-notify.keep"; export OP_NOTIFY="$T/op.notify"; : >"$OP_NOTIFY"
printf 'import os, sys\nwith open(os.environ["OP_NOTIFY"], "a") as f:\n    f.write(" ".join(sys.argv[1:]) + "\\n")\n' >loopster/engine/notify.py
printf '{"at": %s, "result": {"ok": true, "kind": "connection", "checks": []}}\n' "$(date +%s)" >loopster/.state/connection.json
n0="$(wc -l <loopster/loopster.log)"
env OP="$T/op.order" OP_MAIN="$T/op/app" OP_FLAG="$T/op.flag" OP_PROBE="$T/op-probe.sh" LOOPSTER_CLAUDE_BIN="$T/bin/op-claude" LOOPSTER_PARALLEL=2 \
  ENV_BACKOFF_MAX=1s LOOPSTER_CONN_MAX_AGE=86400 LOOPSTER_BLOCK_AFTER=1h LOOPSTER_NOTIFY=on timeout 180 loopster/runner.sh >/dev/null 2>&1; rc=$?
tail -n +$((n0 + 1)) loopster/loopster.log >"$T/op.log"
for i in $(seq 1 50); do grep -q -- '--event unblocked' "$OP_NOTIFY" && break; sleep 0.2; done
cp "$T/op-notify.keep" loopster/engine/notify.py
A="$(ls -d loopster/archive/*-opp 2>/dev/null | head -n 1)"
f0=$fails; check "owner action, parallel: S001 and S003 on workers, S001 returns on its kept worktree with its half work, then S002 (rc=$rc)" bash -c "[ $rc -eq 0 ] &&
  [ \"\$(head -n 2 '$T/op.order' | sort | paste -sd' ' -)\" = 'S001 S003' ] && [ \"\$(tail -n +3 '$T/op.order' | paste -sd' ' -)\" = 'S001 S002' ] &&
  [ \"\$(grep -c '^S001 $T/op/app/loopster/.worktrees/S001\$' '$T/op.order.wt')\" -eq 2 ] && [ \"\$(cat '$T/op.order.restored')\" = 'half work' ] && [ \"\$(cat '$T/op.order.kept')\" = 'half work' ]"; [ "$fails" = "$f0" ] || show "$T/op.log" "$T/op.order" "$T/op.order.wt"
f0=$fails; check "owner action, parallel: set aside at once with the worktree kept (no clock, no dispatch hold), unblocked by the probe, dispatched again, in order" bash -c "
  grep -qE 'blocked: S001 — owner action: install the widget: sudo apt install widget; set aside at once \\(Kind: owner\\); work kept in worktree loopster/.worktrees/S001\$' '$T/op.log' &&
  grep -qE 'unblocked: S001 — probe passed; runs next\$' '$T/op.log' &&
  ! grep -qE 'environment fault \\(worker|park failed|no new dispatch' '$T/op.log' &&
  o=\"\$(grep -nE 'blocked: S001 —|step done: S003|unblocked: S001|dispatch: S001|dispatch: S002' '$T/op.log' | sed -E 's/^[0-9]+:\\[[^]]*\\] (blocked: S001|step done: S003|unblocked|dispatch: S00[12]).*/\\1/' | tr '\\n' '|')\" &&
  case \"\$o\" in 'dispatch: S001|blocked: S001|step done: S003|unblocked|dispatch: S001|dispatch: S002|') ;; *) echo \"order: \$o\"; exit 1 ;; esac"; [ "$fails" = "$f0" ] || { grep -E 'blocked|dispatch|owner|fault|step done' "$T/op.log" >"$T/op.key"; show "$T/op.key"; }
f0=$fails; check "owner action, parallel: blocked.json while S003 ran: kind owner_action, the handoff's probe, held up S002, the worktree kept" python3 -B "$T/op_check.py" bj "$T/op.order.bj" "$T/op-probe.sh"; [ "$fails" = "$f0" ] || show "$T/op.order.bj"
f0=$fails; check "owner action, parallel: BLOCKED entry and owner-queue line; notify owner_action (not blocked); metrics env_fault owner_action then done returned=1; clean end" bash -c "[ -n '$A' ] && p='$A/PROGRESS.md' &&
  grep -qxF -- '- Did: runner set the step aside at once: the worker reported an action only the owner can take (Kind: owner): install the widget: sudo apt install widget' \$p &&
  grep -qxF -- '- Parked: work kept in worktree loopster/.worktrees/S001 (branch loopster/S001)' \$p &&
  [ \"\$(grep -c 'opp S001 owner action · owner: install the widget: sudo apt install widget' loopster/OWNER_QUEUE.md)\" -eq 1 ] &&
  grep -q -- 'emit --event owner_action --program opp --step S001 ' '$OP_NOTIFY' && ! grep -q -- '--event blocked ' '$OP_NOTIFY' &&
  python3 -B '$T/op_check.py' metrics \"$A/metrics.jsonl\" && grep -q '^- \\[x\\] \\*\\*S002\\*\\*' \"$A/TASKS.md\" &&
  [ -z \"\$(ls -A loopster/.worktrees 2>/dev/null)\" ] && [ -z \"\$(git branch --list 'loopster/*')\" ] && [ -z \"\$(git status --short)\" ]"; [ "$fails" = "$f0" ] || { show "$A/PROGRESS.md" loopster/OWNER_QUEUE.md "$OP_NOTIFY" "$A/metrics.jsonl"; git status --short; git branch --list 'loopster/*'; }
cd "$T" || exit 1
}

# ==== section needs: step prerequisites (OWNER-UX § 6d.2, 4.7 S006)
sec_needs() {
section_env 5
export LOOPSTER_PARALLEL=1   # file order on the main tree (4.13: the default is auto)
# S001 needs file:widget.txt, which is missing: the runner blocks it before any session (kind needs, nothing parked),
# holds S002 (after:S001) and runs S003 (skip ahead), which provides the file. The re-check after S003 runs the
# needs check (the block's probe): it passes, S001 runs, then S002. S001 gets exactly one session.
newrepo "$T/nd/app"; "$KIT/install.sh" "$T/nd/app" >/dev/null 2>&1; cd "$T/nd/app" || exit 1
sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md
printf '# Loop tasks — ndp\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:opus-high par needs:file:widget.txt} Needs the widget. Verify: true\n- [ ] **S002** {rung:opus-high after:S001} Uses it. Verify: true\n- [ ] **S003** {rung:opus-high par} Provides it. Verify: true\n' >"$T/ndp.md"
loopster/new_program.sh ndp "$T/ndp.md" --no-start >"$T/nd.np" 2>&1
cat >"$T/bin/nd-claude" <<'EOF'
#!/usr/bin/env bash
step="${LOOPSTER_STEP_ID:-$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')}"
echo "$step" >>"$ND"
files=""
[ "$step" = S003 ] && { cp loopster/.state/blocked.json "$ND.bj"; echo widget >widget.txt; files=widget.txt; git add widget.txt; }
sed -i.bak "s/^- \[ \] \*\*$step\*\*/- [x] **$step**/" loopster/TASKS.md && rm -f loopster/TASKS.md.bak
printf '\n### %s — DONE — now\n- Did: stand-in\n' "$step" >>loopster/PROGRESS.md
git add loopster/TASKS.md loopster/PROGRESS.md && git commit -qm "feat: $step [$step]" -- loopster/TASKS.md loopster/PROGRESS.md $files
echo "STEP_DONE $step"
EOF
chmod +x "$T/bin/nd-claude"
cp loopster/engine/notify.py "$T/nd-notify.keep"; export ND_NOTIFY="$T/nd.notify"; : >"$ND_NOTIFY"
printf 'import os, sys\nwith open(os.environ["ND_NOTIFY"], "a") as f:\n    f.write(" ".join(sys.argv[1:]) + "\\n")\n' >loopster/engine/notify.py
printf '{"at": %s, "result": {"ok": true, "kind": "connection", "checks": []}}\n' "$(date +%s)" >loopster/.state/connection.json
n0="$(wc -l <loopster/loopster.log)"
env ND="$T/nd.order" LOOPSTER_CLAUDE_BIN="$T/bin/nd-claude" ENV_BACKOFF_MAX=1s LOOPSTER_CONN_MAX_AGE=86400 LOOPSTER_BLOCK_AFTER=1h \
  LOOPSTER_NOTIFY=on loopster/runner.sh >/dev/null 2>&1; rc=$?
tail -n +$((n0 + 1)) loopster/loopster.log >"$T/nd.log"
cp "$T/nd-notify.keep" loopster/engine/notify.py
A="$(ls -d loopster/archive/*-ndp 2>/dev/null | head -n 1)"
f0=$fails; check "needs: plan checker lists the step's needs at install" grep -q 'plan_lint: note S001: needs: file:widget.txt' "$T/nd.np"; [ "$fails" = "$f0" ] || show "$T/nd.np"
f0=$fails; check "needs: order S003 S001 S002 (no session for S001 while unmet; rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(tr '\\n' ' ' <'$T/nd.order')\" = 'S003 S001 S002 ' ]"; [ "$fails" = "$f0" ] || show "$T/nd.log" "$T/nd.order"
f0=$fails; check "needs: blocked before any session, skip ahead, unblocked by the needs check, in order" bash -c "
  grep -qE 'blocked: S001 — needs: file:widget.txt: widget.txt is missing — fix: provide widget.txt; set aside before any session; nothing to park\$' '$T/nd.log' &&
  grep -qE 'skip ahead: S003 \\(S001 blocked; held up: S002\\)\$' '$T/nd.log' &&
  grep -qE 'unblocked: S001 — needs met; runs next\$' '$T/nd.log' &&
  o=\"\$(grep -nE 'blocked: S001 —|skip ahead: S003|unblocked: S001' '$T/nd.log' | sed -E 's/^[0-9]+:\\[[^]]*\\] (blocked: S001|skip ahead|unblocked).*/\\1/' | tr '\\n' '|')\" &&
  [ \"\$o\" = 'blocked: S001|skip ahead|unblocked|' ]"; [ "$fails" = "$f0" ] || { grep -E 'blocked|skip ahead|needs|fault' "$T/nd.log" >"$T/nd.key"; show "$T/nd.key"; }
f0=$fails; check "needs: blocked.json while S003 ran: kind needs, the needs check as probe, held up S002, nothing parked" python3 -B -c "
import json, sys
b = json.load(open(sys.argv[1]))['blocked']
assert len(b) == 1 and b[0]['step'] == 'S001' and b[0]['kind'] == 'needs', b
assert b[0]['reason'].startswith('needs:file:widget.txt: widget.txt is missing'), b
assert b[0]['probe'] == 'python3 -B loopster/engine/needs.py check --tasks loopster/TASKS.md --step S001', b
assert b[0]['held_up'] == ['S002'] and not b[0].get('parked'), b
" "$T/nd.order.bj"; [ "$fails" = "$f0" ] || show "$T/nd.order.bj"
f0=$fails; check "needs: BLOCKED entry, owner-queue line with the fix, notify owner_action" bash -c "[ -n '$A' ] && p='$A/PROGRESS.md' && grep -qxF -- '- Did: runner set the step aside before starting it: its needs: prerequisites are missing: file:widget.txt: widget.txt is missing — fix: provide widget.txt' \$p && [ \"\$(grep -c 'ndp S001 needs · owner: provide file:widget.txt: widget.txt is missing — fix: provide widget.txt (Loopster runs it by itself once ' loopster/OWNER_QUEUE.md)\" -eq 1 ] && grep -q -- 'emit --event owner_action --program ndp --step S001 ' '$ND_NOTIFY'"; [ "$fails" = "$f0" ] || show "$A/PROGRESS.md" loopster/OWNER_QUEUE.md "$ND_NOTIFY"
cd "$T" || exit 1
}

# ==== section tests: the tests level of each step (OWNER-UX § 6n, 4.7 S008)
sec_tests() {
section_env 5
# Four steps, one per level, LOOPSTER_TESTS=fast: S001 (no tag) fast from LOOPSTER_TESTS, S002 {tests:off} and S003
# {tests:smart} from the tag but `changed` from an owner override (S008a, § 6n.1: `controls.py override set --tests`
# wins over the tag), S004 (a review step) full from LOOPSTER_TESTS_AT_REVIEW. The stand-in claude records the prompt's
# "Tests for this step:" line, LOOPSTER_TESTS_LEVEL and the current file's tests= line; the metrics lines carry
# tests= and tests_from=.
newrepo "$T/tl/app"; "$KIT/install.sh" "$T/tl/app" >/dev/null 2>&1; cd "$T/tl/app" || exit 1
sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md
printf '# Loop tasks — tlp\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:opus-high} Plain. Verify: true\n- [ ] **S002** {rung:opus-high tests:off} Label. Verify: true\n- [ ] **S003** {rung:opus-high tests:smart} Code. Verify: true\n- [ ] **S004** {rung:opus-high} T1 review: read the diff. May insert follow-up steps. Verify: true\n' >"$T/tlp.md"
loopster/new_program.sh tlp "$T/tlp.md" --no-start >"$T/tl.np" 2>&1
python3 -B loopster/controls.py --loop-dir loopster override set --program tlp --target S003 --tests changed >"$T/tl.ov" 2>&1
cat >"$T/bin/tl-claude" <<'EOF'
#!/usr/bin/env bash
step="$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')"
line="$(printf '%s\n' "$*" | grep -o 'Tests for this step: [a-z]* (set by [A-Z_a-z0-9:]*)' | head -n 1)"
echo "$step|$line|${LOOPSTER_TESTS_LEVEL:-}|$(printf '%s\n' "$*" | grep -c '^Tests for this step: ')|$(grep '^tests=' loopster/.state/current)" >>"$TL"
sed -i.bak "s/^- \[ \] \*\*$step\*\*/- [x] **$step**/" loopster/TASKS.md && rm -f loopster/TASKS.md.bak
printf '\n### %s — DONE — now\n- Did: stand-in\n' "$step" >>loopster/PROGRESS.md
git add loopster/TASKS.md loopster/PROGRESS.md && git commit -qm "feat: $step [$step]" -- loopster/TASKS.md loopster/PROGRESS.md
echo "STEP_DONE $step"
EOF
chmod +x "$T/bin/tl-claude"
env TL="$T/tl.out" LOOPSTER_CLAUDE_BIN="$T/bin/tl-claude" LOOPSTER_TESTS=fast loopster/runner.sh >/dev/null 2>&1; rc=$?
printf 'S001|Tests for this step: fast (set by LOOPSTER_TESTS)|fast|1|tests=fast\nS002|Tests for this step: off (set by tag)|off|1|tests=off\nS003|Tests for this step: changed (set by override:S003)|changed|1|tests=changed\nS004|Tests for this step: full (set by LOOPSTER_TESTS_AT_REVIEW)|full|1|tests=full\n' >"$T/tl.want"
f0=$fails; check "tests: the plan checker accepts {tests:off} and {tests:smart}" bash -c "! grep -q 'plan_lint: error' '$T/tl.np'"; [ "$fails" = "$f0" ] || show "$T/tl.np"
f0=$fails; check "tests: each step's prompt line, LOOPSTER_TESTS_LEVEL and current file: fast from LOOPSTER_TESTS, off from the tag, changed from an override over the tag, full at review (rc=$rc)" bash -c "[ $rc -eq 0 ] && cmp -s '$T/tl.out' '$T/tl.want'"; [ "$fails" = "$f0" ] || show "$T/tl.out" "$T/tl.np" "$T/tl.ov"
f0=$fails; check "tests: the metrics lines record the level and its source (tests, tests_from)" python3 -B -c "
import json,glob; r={x.get('step'): x for f in glob.glob('loopster/archive/*-tlp/metrics.jsonl')+glob.glob('loopster/metrics.jsonl') for x in map(json.loads, filter(str.strip, open(f)))}
assert (r['S003']['tests'], r['S003']['tests_from']) == ('changed', 'override:S003'), r.get('S003')
assert (r['S001']['tests'], r['S001']['tests_from']) == ('fast', 'LOOPSTER_TESTS'), r.get('S001')"; [ "$fails" = "$f0" ] || show loopster/archive/*-tlp/metrics.jsonl
# Scheduled full test (4.7 S008b, OWNER-UX § 6n.1 item 5): LOOPSTER_TESTS_FINAL=program puts S002ft before the release
# topic of the installed program; build inserts one into a program queued while the queue is empty and none into
# the next; a program that already has one gets no second.
printf '# Loop tasks — ftp\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:opus-high} One. Verify: true\n- [ ] **S002** {rung:opus-high} Two. Verify: true\n\n## T2 — Release\n\n- [ ] **S003** {rung:opus-high} Ship. Verify: true\n' >"$T/ftp.md"
printf '# Loop tasks — ftq\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:opus-high} One. Verify: true\n' >"$T/ftq.md"
env LOOPSTER_TESTS_FINAL=program LOOPSTER_TESTS_FINAL_RUNG=opus-xhigh loopster/new_program.sh ftp "$T/ftp.md" --no-start >"$T/ft.np" 2>&1
env LOOPSTER_TESTS_FINAL=build loopster/new_program.sh ftq "$T/ftq.md" --no-start >>"$T/ft.np" 2>&1
env LOOPSTER_TESTS_FINAL=build loopster/new_program.sh ftr "$T/ftq.md" --no-start >>"$T/ft.np" 2>&1
{ cat "$T/ftq.md"; printf -- '- [ ] **S001ft** {rung:opus-high} Full test. Verify: true\n'; } >"$T/fts.md"
env LOOPSTER_TESTS_FINAL=program loopster/new_program.sh fts "$T/fts.md" --no-start >>"$T/ft.np" 2>&1
f0=$fails; check "tests: LOOPSTER_TESTS_FINAL=program puts S002ft on its rung before the release topic" python3 -B -c "
import re; t=open('loopster/TASKS.md', encoding='utf-8').read()
ids=re.findall(r'(?m)^(?:- \\[ \\] \\*\\*(S[0-9a-z]+)\\*\\*|## (T2) )', t)
assert [a or b for a, b in ids] == ['S001', 'S002', 'S002ft', 'T2', 'S003'], ids
assert '**S002ft** {rung:opus-xhigh ' in t and t.count('ft**') == 1"; [ "$fails" = "$f0" ] || show loopster/TASKS.md "$T/ft.np"
f0=$fails; check "tests: LOOPSTER_TESTS_FINAL=build: one full test in the program queued while the queue is empty, none in the next, no second in a program that has one" python3 -B -c "
import glob; q=lambda s: open(glob.glob('loopster/queue/*-'+s+'.md')[0], encoding='utf-8').read()
assert q('ftq').count('**S001ft**') == 1 and 'ft**' not in q('ftr') and q('fts').count('ft**') == 1"; [ "$fails" = "$f0" ] || { show "$T/ft.np"; ls loopster/queue; }
cd "$T" || exit 1
}

# ==== section signin: daily Claude Code sign-in expiry check in the bash runner (OWNER-UX § 6d.3, 4.7 S007)
sec_signin() {
section_env 5
# A stand-in claude whose `auth status` prints an expiry warning (2 days): the runner logs `sign-in expiring:`,
# commits one owner-queue line, sends signin_expiring and writes loopster/.state/signin.json; a second program run the
# same day does not check again (one auth status call in all).
newrepo "$T/si/app"; "$KIT/install.sh" "$T/si/app" >/dev/null 2>&1; cd "$T/si/app" || exit 1
sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md
cat >"$T/bin/si-claude" <<'EOF'
#!/usr/bin/env bash
if [ "$1 $2" = "auth status" ]; then echo auth >>"$SI.auth"; echo "Logged in. Warning: your sign-in expires in 2 days"; exit 0; fi
step="$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')"
sed -i.bak "s/^- \[ \] \*\*$step\*\*/- [x] **$step**/" loopster/TASKS.md && rm -f loopster/TASKS.md.bak
printf '\n### %s — DONE — now\n- Did: stand-in\n' "$step" >>loopster/PROGRESS.md
git add loopster/TASKS.md loopster/PROGRESS.md && git commit -qm "feat: $step [$step]" -- loopster/TASKS.md loopster/PROGRESS.md
echo "STEP_DONE $step"
EOF
chmod +x "$T/bin/si-claude"
cp loopster/engine/notify.py "$T/si-notify.keep"; export SI_NOTIFY="$T/si.notify"; : >"$SI_NOTIFY"
printf 'import os, sys\nwith open(os.environ["SI_NOTIFY"], "a") as f:\n    f.write(" ".join(sys.argv[1:]) + "\\n")\n' >loopster/engine/notify.py
for prog in sia sib; do
  printf '# Loop tasks — %s\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:opus-high} One. Verify: true\n' "$prog" >"$T/$prog.md"
  loopster/new_program.sh "$prog" "$T/$prog.md" --no-start >/dev/null 2>&1
  env SI="$T/si" SIGNIN_CHECK=1 LOOPSTER_CLAUDE_BIN="$T/bin/si-claude" LOOPSTER_NOTIFY=on loopster/runner.sh >/dev/null 2>&1
done
cp "$T/si-notify.keep" loopster/engine/notify.py
f0=$fails; check "signin: log line names the expiry and claude setup-token, once" bash -c "[ \"\$(grep -c 'sign-in expiring: Claude Code sign-in expires .* (in 2 days); run claude setup-token' loopster/loopster.log)\" -eq 1 ]"; [ "$fails" = "$f0" ] || show loopster/loopster.log
f0=$fails; check "signin: one committed owner-queue line, tree clean" bash -c "[ \"\$(grep -c '· Claude Code sign-in expires .* · sia sign-in · owner: run .claude setup-token.' loopster/OWNER_QUEUE.md)\" -eq 1 ] && git log --format=%s | grep -qx 'chore(loopster): sign-in expiring' && [ -z \"\$(git status --short)\" ]"; [ "$fails" = "$f0" ] || { git status --short; show loopster/OWNER_QUEUE.md; }
f0=$fails; check "signin: signin_expiring event sent once; state file; claude auth status ran once in two runs" bash -c "[ \"\$(grep -c -- '--event signin_expiring' '$SI_NOTIFY')\" -eq 1 ] && grep -q '\"status\": \"expiring\"' loopster/.state/signin.json && [ \"\$(wc -l <'$T/si.auth')\" -eq 1 ]"; [ "$fails" = "$f0" ] || show "$SI_NOTIFY" "$T/si.auth" loopster/loopster.log
cd "$T" || exit 1
}

# ==== section health: the runner marker of an unexpected stop in the bash runner (4.11)
sec_health() {
section_env 5
# One program of five steps: S001 ends on the stop flag; S002 is killed (kill -9) mid-step; the next start resumes
# it, logs and notifies the unexpected stop once and stops on the flag; S003 ends on a TERM without the flag
# (why=signal), which start.sh --stop clears; S004-S005 run to "nothing left". notify.py is a stand-in that logs.
newrepo "$T/he/app"; "$KIT/install.sh" "$T/he/app" >/dev/null 2>&1; cd "$T/he/app" || exit 1
sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md
cat >"$T/bin/he-claude" <<'EOF'
#!/usr/bin/env bash
cp loopster/.state/runner-alive "$HE_ALIVE" 2>/dev/null
[ -n "${HE_STOP:-}" ] && : >"$(git rev-parse --absolute-git-dir)/loop-stop"
exec "$HE_FAKE" "$@"
EOF
chmod +x "$T/bin/he-claude"
export HE_FAKE="$T/bin/fake-claude" HE_ALIVE="$T/he.alive" LOOPSTER_CLAUDE_BIN="$T/bin/he-claude" LOOPSTER_BOOT_ID=he-boot-1 LOOPSTER_NOTIFY=on
cp loopster/engine/notify.py "$T/he-notify.keep"; export HE_NOTIFY="$T/he.notify"; : >"$HE_NOTIFY"
printf 'import os, sys\nwith open(os.environ["HE_NOTIFY"], "a") as f:\n    f.write(" ".join(sys.argv[1:]) + "\\n")\n' >loopster/engine/notify.py
printf '# Loop tasks — hea\n\n## Context loading\n- none\n\n## T1\n\n' >"$T/hea.md"
for i in 1 2 3 4 5; do printf -- '- [ ] **S00%s** {rung:opus-high} Step %s. Verify: true\n' "$i" "$i" >>"$T/hea.md"; done
loopster/new_program.sh hea "$T/hea.md" --no-start >/dev/null 2>&1
STOPF="$(git rev-parse --absolute-git-dir)/loop-stop"
he_state() { python3 -B loopster/engine/health.py runner --loop loopster --json 2>/dev/null; }
he_marker() { [ -f loopster/.state/runner-alive ]; }
# stop flag
HE_STOP=1 loopster/runner.sh >/dev/null 2>&1; rc=$?
f0=$fails; check "health: a stop-flag exit (rc=$rc) leaves no marker and no alert" bash -c "[ $rc -eq 7 ] && [ ! -e loopster/.state/runner-alive ] && [ \"\$(python3 -B loopster/engine/health.py runner --loop loopster --json)\" = null ]"; [ "$fails" = "$f0" ] || show loopster/loopster.log
check "health: the marker while the runner works holds pid, boot, started and kit" bash -c "grep -q '^pid=[0-9]' '$HE_ALIVE' && grep -qx 'boot=he-boot-1' '$HE_ALIVE' && grep -q '^started=[0-9]' '$HE_ALIVE' && grep -q '^kit=' '$HE_ALIVE' && ! grep -q '^ended=' '$HE_ALIVE'"
rm -f "$STOPF"
# kill -9 of the runner and its worker mid-step
FAKE_SLEEP=60 "$PWD/loopster/detach.sh" runner "$PWD/loopster/runner.sh" >/dev/null
waitfor 20 grep -qs '^worker_pid=[0-9]' loopster/.state/current; w="$(sed -n 's/^worker_pid=//p' loopster/.state/current)"
kill -9 -- "-$(cat loopster/runner.pid)" 2>/dev/null; kill -9 -- "-$w" 2>/dev/null; kill -9 "$w" 2>/dev/null; loopster/waitpid.sh runner 20 >/dev/null
f0=$fails; check "health: a killed runner leaves its marker: stopped unexpectedly, cause gone" bash -c "he_marker() { [ -f loopster/.state/runner-alive ]; }; he_marker && python3 -B loopster/engine/health.py runner --loop loopster --json | grep -q '\"cause\": \"gone\"' && python3 -B loopster/engine/health.py runner --loop loopster | grep -q 'Runner: stopped unexpectedly at .*(it was killed or crashed)'"; [ "$fails" = "$f0" ] || { cat loopster/.state/runner-alive; he_state; }
check "health: the same marker read on another boot says the computer restarted" bash -c "LOOPSTER_BOOT_ID=he-boot-2 python3 -B loopster/engine/health.py runner --loop loopster --json | grep -q '\"cause\": \"reboot\"'"
# the next start: one log line, one event, a fresh marker, no alert
: >"$HE_ALIVE"; n0="$(wc -l <loopster/loopster.log)"
HE_STOP=1 loopster/runner.sh >/dev/null 2>&1; rc=$?; tail -n +$((n0 + 1)) loopster/loopster.log >"$T/he-b.log"
f0=$fails; check "health: the next start logs the unexpected stop once (rc=$rc)" bash -c "[ \"\$(grep -c 'health: the runner stopped unexpectedly (last seen .*; it was killed or crashed); started again' '$T/he-b.log')\" -eq 1 ]"; [ "$fails" = "$f0" ] || show "$T/he-b.log"
f0=$fails; check "health: one stopped_unexpectedly event with its detail" waitfor 10 bash -c "[ \"\$(grep -c -- '--event stopped_unexpectedly' '$HE_NOTIFY')\" -eq 1 ] && grep -q -- '--detail runner stopped at .*: it was killed or crashed; started again' '$HE_NOTIFY'"; [ "$fails" = "$f0" ] || show "$HE_NOTIFY"
check "health: the new run wrote a fresh marker (its own pid, no exit lines), and its flag exit removed it" bash -c "grep -q '^pid=[0-9]' '$HE_ALIVE' && ! grep -q '^ended=\\|^why=' '$HE_ALIVE' && [ ! -e loopster/.state/runner-alive ] && [ \"\$(python3 -B loopster/engine/health.py runner --loop loopster --json)\" = null ]"
rm -f "$STOPF"
# TERM without the stop flag: the runner finishes the step, exits 7, and leaves why=signal
FAKE_SLEEP=3 "$PWD/loopster/detach.sh" runner "$PWD/loopster/runner.sh" >/dev/null
waitfor 20 grep -qs '^worker_pid=[0-9]' loopster/.state/current; kill -TERM "$(cat loopster/runner.pid)"; loopster/waitpid.sh runner 30 >/dev/null
f0=$fails; check "health: TERM without the stop flag leaves the marker with exit=7, why=signal" bash -c "grep -qx 'exit=7' loopster/.state/runner-alive && grep -qx 'why=signal' loopster/.state/runner-alive && python3 -B loopster/engine/health.py runner --loop loopster --json | grep -q '\"cause\": \"signal\"'"; [ "$fails" = "$f0" ] || { cat loopster/.state/runner-alive; show loopster/loopster.log; }
# start.sh --stop with no runner clears the stale marker
out="$(PATH="$T/tmuxbin:$PATH" loopster/start.sh --stop 2>&1)"
check "health: start.sh --stop with no runner clears a stale marker and says so" bash -c "[ ! -e loopster/.state/runner-alive ] && printf '%s' '$out' | grep -q 'the unexpected stop at .* is cleared: the runner stays stopped, as you asked'"
rm -f "$STOPF"
# nothing left: exit 0 removes the marker; no second event
loopster/runner.sh >/dev/null 2>&1; rc=$?
f0=$fails; check "health: nothing left (rc=$rc) leaves no marker; still one event in all" bash -c "[ $rc -eq 0 ] && [ ! -e loopster/.state/runner-alive ] && [ \"\$(grep -c 'stopped_unexpectedly' '$HE_NOTIFY')\" -eq 1 ] && ! grep -q '^- \\[ \\]' loopster/archive/*-hea/TASKS.md"; [ "$fails" = "$f0" ] || { show loopster/loopster.log "$HE_NOTIFY"; ls loopster/archive; }
cp "$T/he-notify.keep" loopster/engine/notify.py
unset HE_FAKE HE_ALIVE LOOPSTER_BOOT_ID LOOPSTER_NOTIFY HE_NOTIFY; export LOOPSTER_CLAUDE_BIN="$T/bin/fake-claude"
cd "$T" || exit 1
}

# ==== section pitfalls: learned pitfalls in the bash runner — the miner after each attempt, `pitfall learned:` and its commit, LOOPSTER_PITFALLS=off, a dirty facts.md (4.7 S016)
sec_pitfalls() {
section_env 5
# Three earlier attempts (metrics lines + transcripts in a stand-in Claude config folder) failed on `pytest: command
# not found` and passed with `python3 -m pytest`. After the stand-in worker's attempt, the runner's miner learns the
# pitfall: log line, notify event, facts.md entry and owner-queue line in one runner commit, tree clean.
cat >"$T/bin/pit-claude" <<'EOF'
#!/usr/bin/env bash
step="$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')"
sed -i.bak "s/^- \[ \] \*\*$step\*\*/- [x] **$step**/" loopster/TASKS.md && rm -f loopster/TASKS.md.bak
printf '\n### %s — DONE — now\n- Did: stand-in\n' "$step" >>loopster/PROGRESS.md
git add loopster/TASKS.md loopster/PROGRESS.md && git commit -qm "feat: $step [$step]" -- loopster/TASKS.md loopster/PROGRESS.md
echo "STEP_DONE $step"
EOF
chmod +x "$T/bin/pit-claude"
cat >"$T/pit-seed.py" <<'EOF'
import datetime, json, os, sys, time
repo, cfg = sys.argv[1], sys.argv[2]
os.makedirs(os.path.join(cfg, "projects", "p"), exist_ok=True)
iso = lambda t: datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
t = int(time.time()) - 3600
for n, step in enumerate(("S101", "S102", "S103"), 1):
    sid, start, rows = f"pit-{n}", t, []
    rows.append({"type": "user", "timestamp": iso(t), "message": {"role": "user", "content": "go"}})
    for i, (cmd, err) in enumerate([("pytest -q tests/", "Exit code 127\n/bin/bash: line 1: pytest: command not found"),
                                    ("python3 -m pytest -q tests/", None)]):
        t += 2
        rows.append({"type": "assistant", "timestamp": iso(t), "message": {"id": f"m{n}{i}", "role": "assistant",
                     "content": [{"type": "tool_use", "id": f"t{n}{i}", "name": "Bash", "input": {"command": cmd}}]}})
        res = {"type": "tool_result", "tool_use_id": f"t{n}{i}", "content": err or "ok"}
        if err:
            res["is_error"] = True
        rows.append({"type": "user", "timestamp": iso(t + 1), "message": {"role": "user", "content": [res]}})
    with open(os.path.join(cfg, "projects", "p", sid + ".jsonl"), "w") as f:
        f.write("".join(json.dumps(r) + "\n" for r in rows))
    with open(os.path.join(repo, "loopster", "metrics.jsonl"), "a") as f:
        f.write(json.dumps({"program": "pit-old", "step": step, "attempt": 1, "started": start, "ended": t + 5,
                            "outcome": "done", "session_id": sid}) + "\n")
    t += 60
EOF
pit_repo() { # <name>: a repository with knowledge files, the seeded attempts and one program `pit`
  newrepo "$T/pit/$1"; "$KIT/install.sh" "$T/pit/$1" >/dev/null 2>&1; cd "$T/pit/$1" || exit 1
  sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak
  python3 -B loopster/engine/knowledge.py skeleton --repo . >/dev/null
  git add loopster/RULES.md loopster/knowledge && git commit -qm "rules, knowledge" -- loopster/RULES.md loopster/knowledge
  python3 -B "$T/pit-seed.py" . "$T/pit/$1.cfg"
  printf '# Loop tasks — pit\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:opus-high} One. Verify: true\n' >"$T/pit.md"
  loopster/new_program.sh pit "$T/pit.md" --no-start >/dev/null 2>&1
  : >"$T/pit/$1.notify"
}
pit_run() { # <name> [VAR=value…]: one runner run with the stand-in claude and a recording notify.py, then the real one back
  local n="$1"; shift
  cp loopster/engine/notify.py "$T/pit-notify.keep"
  printf 'import os, sys\nwith open(os.environ["PIT_NOTIFY"], "a") as f:\n    f.write(" ".join(sys.argv[1:]) + "\\n")\n' >loopster/engine/notify.py
  env CLAUDE_CONFIG_DIR="$T/pit/$n.cfg" PIT_NOTIFY="$T/pit/$n.notify" LOOPSTER_CLAUDE_BIN="$T/bin/pit-claude" LOOPSTER_NOTIFY=on "$@" \
    loopster/runner.sh >/dev/null 2>&1
  cp "$T/pit-notify.keep" loopster/engine/notify.py
}
pit_repo on; pit_run on
f0=$fails; check "pitfalls: log line \`pitfall learned: <anchor> — <title> (3 confirmations: …)\`" bash -c "grep -Eq 'pitfall learned: k-pit-[0-9a-f]{8} — .pytest. not found → .python3 -m pytest. \(3 confirmations: pit-old S101/1, pit-old S102/1, pit-old S103/1\)' loopster/loopster.log"; [ "$fails" = "$f0" ] || show loopster/loopster.log
f0=$fails; check "pitfalls: one runner commit of facts.md and the owner queue, tree clean" bash -c "c=\$(git log --format='%H %s' | grep -E '^[0-9a-f]+ chore\(loopster\): pitfall learned k-pit-[0-9a-f]{8} \[S001\]\$' | cut -d' ' -f1) && [ -n \"\$c\" ] && [ \"\$(git diff-tree --no-commit-id --name-only -r \$c | LC_ALL=C sort | tr '\n' ' ')\" = 'loopster/OWNER_QUEUE.md loopster/knowledge/facts.md ' ] && grep -q '{#k-pitfalls}' loopster/knowledge/facts.md && grep -q '^- Do instead: .python3 -m pytest.\.' loopster/knowledge/facts.md && grep -q '· pitfall learned: .pytest. not found → .python3 -m pytest. · pit S001 · owner: keep it, or drop it with loopster pitfalls drop k-pit-' loopster/OWNER_QUEUE.md && [ -z \"\$(git status --short)\" ] && ! python3 -B loopster/engine/knowledge.py check 2>&1 | grep -qi 'pit'"; [ "$fails" = "$f0" ] || { git status --short; git log -3 --format=%s; show loopster/OWNER_QUEUE.md loopster/knowledge/facts.md; }
f0=$fails; check "pitfalls: pitfall_learned event sent; the owner-queue line is not sent again as owner_queue" bash -c "[ \"\$(grep -c -- '--event pitfall_learned' '$T/pit/on.notify')\" -eq 1 ] && ! grep -q -- '--event owner_queue' '$T/pit/on.notify'"; [ "$fails" = "$f0" ] || show "$T/pit/on.notify"
cd "$T" || exit 1
# LOOPSTER_PITFALLS=off: the runner never calls the miner (no log line, no state file, no commit)
pit_repo off; pit_run off LOOPSTER_PITFALLS=off
f0=$fails; check "pitfalls: LOOPSTER_PITFALLS=off gives no call: no pitfall line, no state file, facts.md unchanged" bash -c "! grep -q 'pitfall' loopster/loopster.log && [ ! -e loopster/.state/pitfalls.json ] && ! grep -q 'k-pitfalls' loopster/knowledge/facts.md && grep -q 'step done: S001' loopster/loopster.log"; [ "$fails" = "$f0" ] || show loopster/loopster.log
cd "$T" || exit 1
# a facts.md with someone else's uncommitted change is left alone; the pitfall waits in the miner's state
pit_repo dirty; printf '\nsomeone else\n' >>loopster/knowledge/facts.md; cp loopster/knowledge/facts.md "$T/pit-dirty.keep"
pit_run dirty
f0=$fails; check "pitfalls: a dirty facts.md is not touched or committed; one log line says so" bash -c "cmp -s loopster/knowledge/facts.md '$T/pit-dirty.keep' && [ \"\$(grep -c 'pitfalls: facts.md has uncommitted changes; not written' loopster/loopster.log)\" -eq 1 ] && ! grep -q 'pitfall learned' loopster/loopster.log && ! git log --format=%s | grep -q 'pitfall' && [ \"\$(git status --short)\" = ' M loopster/knowledge/facts.md' ]"; [ "$fails" = "$f0" ] || { git status --short; show loopster/loopster.log; }
git checkout -q -- loopster/knowledge/facts.md
loopster/new_program.sh pit2 "$T/pit.md" --no-start >/dev/null 2>&1
pit_run dirty
f0=$fails; check "pitfalls: once facts.md is clean, the next attempt writes and commits the pitfall" bash -c "grep -q 'pitfall learned: k-pit-' loopster/loopster.log && git log --format=%s | grep -q 'chore(loopster): pitfall learned k-pit-.* \[S001\]' && [ -z \"\$(git status --short)\" ]"; [ "$fails" = "$f0" ] || { git status --short; show loopster/loopster.log; }
cd "$T" || exit 1
}

# ==== section guard: the in-session loop guard in the bash runner — both hooks in the worker settings (normal and lean), LOOPSTER_GUARD=0 = the 4.6 argv, settings and env, a looping worker: one redirect, log line, event, metrics fields, the retry's prompt line (4.7 S017)
sec_guard() {
section_env 5
# FEATURES § 18.2 (4.7 S017). The stand-in worker records its argv, environment, settings file and prompt; with
# GD_LOOP=1 its first attempt feeds the registered guard hook (read from the settings file) four identical failed
# Bash calls, outlives two watchdog polls and ends without progress; every other attempt does the step.
cat >"$T/bin/guard-claude" <<'EOF'
#!/usr/bin/env bash
n=$(( $(cat "$GD/n" 2>/dev/null || echo 0) + 1 )); echo $n >"$GD/n"
prev=""; for a in "$@"; do [ "$prev" = --settings ] && cp "$a" "$GD/set.$n"; [ "$prev" = -p ] && printf '%s\n' "$a" >"$GD/prompt.$n"; prev="$a"; done
printf '<%s>' "$@" >"$GD/args.$n"; echo >>"$GD/args.$n"
env | grep -E '^LOOPSTER_(GUARD_|STEP_ID=)' | LC_ALL=C sort >"$GD/env.$n"
step="$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')"
if [ "${GD_LOOP:-0}" = 1 ] && [ "$n" = 1 ]; then
  hook="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["hooks"]["PostToolUseFailure"][0]["hooks"][0]["command"])' "$GD/set.$n")"
  in='{"hook_event_name":"PostToolUseFailure","tool_name":"Bash","tool_input":{"command":"pytest -q tests"},"error":"Exit code 127\n/bin/bash: line 1: pytest: command not found"}'
  for i in 1 2 3 4; do printf '%s' "$in" | eval "$hook" >>"$GD/hook.out"; done
  sleep 5
  echo "no progress"; exit 0
fi
sed -i.bak "s/^- \[ \] \*\*$step\*\*/- [x] **$step**/" loopster/TASKS.md && rm -f loopster/TASKS.md.bak
printf '\n### %s — DONE — now\n- Did: stand-in\n' "$step" >>loopster/PROGRESS.md
git add loopster/TASKS.md loopster/PROGRESS.md && git commit -qm "feat: $step [$step]" -- loopster/TASKS.md loopster/PROGRESS.md
echo "STEP_DONE $step"
EOF
chmod +x "$T/bin/guard-claude"
gd_run() { # <name> [VAR=value…]: a fresh repository, one program of one step, one runner run with a recording notify.py
  local n="$1"; shift
  export GD="$T/gd/$n"; mkdir -p "$GD"; newrepo "$T/gd/$n.repo"; "$KIT/install.sh" "$T/gd/$n.repo" >/dev/null 2>&1
  cd "$T/gd/$n.repo" || exit 1
  sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md
  printf '# Loop tasks — gd\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:sonnet-high} One. Verify: true\n' >"$T/gd.md"
  loopster/new_program.sh gd "$T/gd.md" --no-start >/dev/null 2>&1
  printf 'import os, sys\nwith open(os.environ["GD"] + "/notify", "a") as f:\n    f.write(" ".join(sys.argv[1:]) + "\\n")\n' >loopster/engine/notify.py
  env LOOPSTER_CLAUDE_BIN="$T/bin/guard-claude" LOOPSTER_NOTIFY=on "$@" loopster/runner.sh >/dev/null 2>&1
  git checkout -q -- loopster/engine/notify.py 2>/dev/null || true
}
gd_metrics() { python3 -c "import json,sys; rows=[json.loads(l) for l in open(sys.argv[1]) if l.strip()]; rows=[r for r in rows if r.get('step')=='S001' and not r.get('kind')]; sys.exit(0 if ($1) else 1)" "$(ls loopster/archive/*-gd/metrics.jsonl 2>/dev/null | head -1)"; }
# 1. A looping first attempt (defaults: 3 repeats, 1 nudge, stop off), then a retry that does the step.
gd_run loop GD_LOOP=1
f0=$fails; check "guard: the worker settings hold the turn-budget and guard hooks on PostToolUse and the guard hook on PostToolUseFailure" python3 -c "
import json; d=json.load(open('$GD/set.1'))['hooks']; L='$PWD/loopster/'
assert sorted(d)==['PostToolUse','PostToolUseFailure'], d
assert [h['command'] for h in d['PostToolUse'][0]['hooks']]==['\"'+L+'turn_budget.sh\"','\"'+L+'guard.sh\"'], d
assert [h['command'] for h in d['PostToolUseFailure'][0]['hooks']]==['\"'+L+'guard.sh\"'], d"; [ "$fails" = "$f0" ] || show "$GD/set.1"
f0=$fails; check "guard: the worker gets LOOPSTER_GUARD_STATE=<loop>/.state/guard.json, LOOPSTER_GUARD_REPEATS=3, LOOPSTER_GUARD_NUDGES=1, LOOPSTER_GUARD_STOP=off, LOOPSTER_STEP_ID" bash -c "printf 'LOOPSTER_GUARD_NUDGES=1\nLOOPSTER_GUARD_REPEATS=3\nLOOPSTER_GUARD_STATE=$PWD/loopster/.state/guard.json\nLOOPSTER_GUARD_STOP=off\nLOOPSTER_STEP_ID=S001\n' | cmp -s - '$GD/env.1'"; [ "$fails" = "$f0" ] || show "$GD/env.1"
f0=$fails; check "guard: four identical failures get exactly one redirect note (additionalContext on PostToolUseFailure)" bash -c "[ \"\$(grep -c 'REPEAT GUARD: you are repeating yourself: the command .pytest -q tests. failed the same way (3 times)' '$GD/hook.out')\" -eq 1 ] && [ \"\$(grep -c 'hookEventName.: .PostToolUseFailure' '$GD/hook.out')\" -eq 1 ]"; [ "$fails" = "$f0" ] || show "$GD/hook.out"
f0=$fails; check "guard: log line \`repeat guard: S001 repeating (repeat: pytest, 4 times; 1 redirect)\` once; the looping event sent" bash -c "[ \"\$(grep -c 'repeat guard: S001 repeating (repeat: pytest, 4 times; 1 redirect)\$' loopster/loopster.log)\" -eq 1 ] && [ \"\$(grep -c -- '--event looping' '$GD/notify')\" -eq 1 ] && ! grep -q 'pytest -q tests' '$GD/notify'"; [ "$fails" = "$f0" ] || { show loopster/loopster.log "$GD/notify"; }
f0=$fails; check "guard: attempt 1's metrics line has guard_nudges 1, guard_trigger repeat, guard_looping 1; the retry's has no guard field" gd_metrics "len(rows)==2 and rows[0].get('guard_nudges')==1 and rows[0].get('guard_trigger')=='repeat' and rows[0].get('guard_looping')==1 and 'guard_stop' not in rows[0] and not [k for k in rows[1] if k.startswith('guard_')]"; [ "$fails" = "$f0" ] || cat loopster/archive/*-gd/metrics.jsonl
f0=$fails; check "guard: the retry's prompt says the previous attempt was repeating (repeat guard: repeat on pytest); the first prompt does not" bash -c "grep -qF 'The previous attempt of this step was repeating (repeat guard: repeat on pytest): do not repeat it; read its PROGRESS entry and take a different approach.' '$GD/prompt.2' && ! grep -q 'previous attempt of this step was repeating' '$GD/prompt.1' && grep -q 'step done: S001' loopster/loopster.log"; [ "$fails" = "$f0" ] || tail -n 5 "$GD/prompt.2"
f0=$fails; check "guard: the state holds no command text or error text" bash -c "! grep -q 'pytest -q\|command not found' loopster/.state/guard.json 2>/dev/null"
cd "$T" || exit 1
# 2. Lean workers get both hooks in the one settings file.
gd_run lean LOOPSTER_WORKER_LEAN=1
f0=$fails; check "guard: a lean worker's settings file holds both hooks (turn budget + guard on PostToolUse, guard on PostToolUseFailure)" python3 -c "
import json; d=json.load(open('$GD/set.1'))['hooks']
assert sorted(d)==['PostToolUse','PostToolUseFailure'] and len(d['PostToolUse'][0]['hooks'])==2 and 'guard.sh' in d['PostToolUseFailure'][0]['hooks'][0]['command'], d"; [ "$fails" = "$f0" ] || show "$GD/set.1"
cd "$T" || exit 1
# 3. LOOPSTER_GUARD=0 = the 4.6 worker: the turn-budget settings file byte for byte, no guard variable, no log line, no field;
# with LOOPSTER_TURN_BUDGET=0 too, no --settings at all.
gd_run off0 LOOPSTER_GUARD=0 GD_LOOP=1
f0=$fails; check "guard: LOOPSTER_GUARD=0 writes the 4.6 settings file (the turn-budget hook only), no LOOPSTER_GUARD_* variable, no guard line or field" bash -c "printf '{\"hooks\":{\"PostToolUse\":[{\"matcher\":\"*\",\"hooks\":[{\"type\":\"command\",\"command\":\"\\\\\"%s/loopster/turn_budget.sh\\\\\"\"}]}]}}\n' '$PWD' | cmp -s - '$GD/set.1' && ! grep -q '^LOOPSTER_GUARD' '$GD/env.1' && ! grep -qE '(repeat|loop) guard' loopster/loopster.log && ! grep -q guard_ loopster/archive/*-gd/metrics.jsonl && [ ! -e loopster/.state/guard.json ]"; [ "$fails" = "$f0" ] || show "$GD/set.1" "$GD/env.1"
cd "$T" || exit 1
gd_run off1 LOOPSTER_GUARD=0 LOOPSTER_TURN_BUDGET=0
f0=$fails; check "guard: LOOPSTER_GUARD=0 with LOOPSTER_TURN_BUDGET=0 keeps the 4.6 argv (no --settings) and env (no LOOPSTER_STEP_ID)" bash -c "! grep -q -- '<--settings>' '$GD/args.1' && grep -q -- '<--verbose><--model><sonnet><--effort><high>\$' '$GD/args.1' && [ ! -s '$GD/env.1' ]"; [ "$fails" = "$f0" ] || show "$GD/args.1" "$GD/env.1"
cd "$T" || exit 1
}

# ==== section guardpit: learned pitfalls and the loop guard end to end — a looping worker (one redirect, looping in loop-kit problems and the web), LOOPSTER_GUARD_STOP=on ends it and escalates, three attempts learn a pitfall and a fourth drops it, a red-green cycle fires nothing, no transcript text stored (4.7 S019)
sec_guardpit() {
section_env 5
# FEATURES § 18.3 "End to end" (4.7 S019). One Python stand-in worker (the twin of selftest.ps1 'guardpit') feeds the
# registered guard hook (parsed from its settings file) recorded tool calls and writes Claude Code transcripts into a
# stand-in config folder; a marker string is planted in every command, error, tool output and message it writes.
# GX_MODE=looping: attempt 1 fails `pytest` four times, then reads `loop-kit problems --json` and the web's
# /api/problems (server.py on a free port) while the attempt is live, and ends without progress.
# GX_MODE=stop (LOOPSTER_GUARD_STOP=on): attempt 1 fails until the hook answers {"continue": false}, then ends.
# GX_MODE=pit: each attempt replays a red-green cycle through the hook and writes a transcript: S001-S003 fail on
# `pytest: command not found` and pass with `python3 -m pytest`, S004 runs `pytest` fine (the contradiction).
cat >"$T/gx_claude.py" <<'EOF'
import datetime, json, os, re, subprocess, sys, time, urllib.request
gx, mode, MARK = os.environ["GX"], os.environ.get("GX_MODE", ""), os.environ["GX_MARK"]
if os.environ.get("GX_STDIN") == "1":
    sys.stdin.read()
p = lambda name: os.path.join(gx, name)
n = (int(open(p("n")).read()) if os.path.exists(p("n")) else 0) + 1
open(p("n"), "w").write(str(n))
a = sys.argv[1:]
open(p("args.%d" % n), "w", encoding="utf-8").write(json.dumps(a))
hooks = json.load(open(a[a.index("--settings") + 1], encoding="utf-8")).get("hooks", {}) if "--settings" in a else {}
tp, pp = os.path.join("loopster", "TASKS.md"), os.path.join("loopster", "PROGRESS.md")
m = re.search(r"(?m)^- \[ \] \*\*(S[0-9a-z]*)\*\*", open(tp, encoding="utf-8").read())
step = m.group(1) if m else "-"
sid = "gx-%s-%d" % (mode, n)
FAIL = "pytest -q tests/ --rootdir=" + MARK
ERR = "Exit code 127\n/bin/bash: line 1: pytest: command not found\n" + MARK

def hook(ev, tool, inp, **kw):
    cmd = next((h.get("command", "") for e in hooks.get(ev, []) for h in e.get("hooks", [])
                if "guard" in h.get("command", "")), "")
    if not cmd:
        return ""
    data = json.dumps(dict(kw, hook_event_name=ev, session_id=sid, cwd=os.getcwd(), tool_name=tool, tool_input=inp))
    ps = re.fullmatch(r"& '((?:[^']|'')*)' -NoProfile -NonInteractive -ExecutionPolicy Bypass -File '((?:[^']|'')*)'", cmd)
    if ps:
        exe, script = (g.replace("''", "'") for g in ps.groups())
        argv, sh = [exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", script], False
    else:
        argv, sh = cmd, True
    out = subprocess.run(argv, shell=sh, input=data, capture_output=True, text=True, encoding="utf-8").stdout.strip()
    with open(p("hook.out"), "a", encoding="utf-8", newline="\n") as f:
        f.write("%d %s %s\n" % (n, ev, out.replace("\n", " ")))
    return out

def fail():
    return hook("PostToolUseFailure", "Bash", {"command": FAIL}, error=ERR, is_interrupt=False, tool_use_id="t")

def wait_log(text, secs=30):
    end = time.time() + secs
    while time.time() < end:
        if os.path.exists("loopster/loopster.log") and text in open("loopster/loopster.log", encoding="utf-8").read():
            return True
        time.sleep(0.2)
    return False

def web_problems():
    state = p("webstate.%d" % n)
    os.makedirs(state, exist_ok=True)
    srv = subprocess.Popen([sys.executable, "-B", os.path.join(os.environ["GX_KIT"], "web", "server.py"), "--port", "0",
                            "--root", os.getcwd(), "--pid-file", os.path.join(state, "pid")],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=dict(os.environ, LOOPSTER_WEB_STATE=state))
    try:
        end, port = time.time() + 30, 0
        while not port and time.time() < end and srv.poll() is None:
            try:
                port = int(open(os.path.join(state, "pid")).read().split()[1])
            except (OSError, IndexError, ValueError):
                time.sleep(0.1)
        get = lambda path: urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=20).read().decode("utf-8")
        root = os.path.realpath(os.getcwd())
        pid = [x["id"] for x in json.loads(get("/api/platforms")) if os.path.realpath(x["root"]) == root][0]
        return get("/api/problems?p=%s" % pid)
    except Exception as e:  # noqa: BLE001 — the check reports it
        return json.dumps({"error": str(e)})
    finally:
        srv.terminate()
        try:
            srv.wait(10)
        except subprocess.TimeoutExpired:
            srv.kill()

def transcript(calls):
    cfg = os.environ.get("CLAUDE_CONFIG_DIR", "")
    if not cfg:
        return
    os.makedirs(os.path.join(cfg, "projects", "p"), exist_ok=True)
    iso = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    rows = [{"type": "user", "timestamp": iso(), "message": {"role": "user", "content": "do it " + MARK}},
            {"type": "assistant", "timestamp": iso(), "message": {"id": "m0", "role": "assistant",
                                                                  "content": [{"type": "text", "text": "thinking " + MARK}]}}]
    for i, (cmd, err) in enumerate(calls):
        rows.append({"type": "assistant", "timestamp": iso(), "message": {"id": "m%d" % (i + 1), "role": "assistant",
                     "content": [{"type": "tool_use", "id": "t%d" % i, "name": "Bash", "input": {"command": cmd}}]}})
        res = {"type": "tool_result", "tool_use_id": "t%d" % i, "content": err or ("1 passed " + MARK)}
        if err:
            res["is_error"] = True
        rows.append({"type": "user", "timestamp": iso(), "message": {"role": "user", "content": [res]}})
        time.sleep(0.05)
    with open(os.path.join(cfg, "projects", "p", sid + ".jsonl"), "w", encoding="utf-8", newline="\n") as f:
        f.write("".join(json.dumps(r) + "\n" for r in rows))

def result(text):
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "result": text,
                      "session_id": sid, "total_cost_usd": 0.01, "usage": {"input_tokens": 1, "output_tokens": 2}}))
    sys.stdout.flush()

if mode == "looping" and n == 1:
    for i in range(4):
        fail()
    wait_log("repeat guard: %s repeating" % step)
    r = subprocess.run([sys.executable, "-B", os.path.join(os.environ["GX_KIT"], "engine", "cli.py"), "problems", "--json"],
                       capture_output=True, text=True, encoding="utf-8")
    open(p("problems.json"), "w", encoding="utf-8").write(r.stdout)
    open(p("web.json"), "w", encoding="utf-8").write(web_problems())
    result("no progress")
    sys.exit(0)
if mode == "stop" and n == 1:
    for i in range(1, 13):
        if '"continue": false' in fail():
            open(p("ended_at"), "w").write(str(i))
            break
    wait_log("repeat guard: %s ending the attempt" % step)
    result("stopped")
    sys.exit(0)
if mode == "pit":
    if n == 1:   # a red-green cycle: run, fail, change, run, fail, change, run, fail, change, run, pass
        f = os.path.join(os.getcwd(), "src", "calc.py")
        for i in range(3):
            hook("PostToolUseFailure", "Bash", {"command": "python3 -m pytest -q tests/test_calc.py"},
                 error="Exit code 1\nFAILED tests/test_calc.py::test_add - assert 3 == 4\n" + MARK, is_interrupt=False)
            hook("PostToolUse", "Edit", {"file_path": f, "old_string": "x = %d # %s" % (i, MARK), "new_string": "x = %d # %s" % (i + 1, MARK)},
                 tool_response={"filePath": f})
        hook("PostToolUse", "Bash", {"command": "python3 -m pytest -q tests/test_calc.py"},
             tool_response={"stdout": "1 passed " + MARK, "stderr": "", "interrupted": False})
    if step == "S004":
        transcript([("pytest -q tests/", None)])
    else:
        transcript([("pytest -q tests/", ERR), ("python3 -m pytest -q tests/", None)])

def git(*args):
    subprocess.run(["git"] + list(args), stdout=subprocess.DEVNULL, check=True)
s = open(tp, encoding="utf-8", newline="").read()
open(tp, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \] \*\*%s\*\*" % step, "- [x] **%s**" % step, s, count=1))
with open(pp, "a", encoding="utf-8", newline="\n") as f:
    f.write("\n### %s — DONE — now\n- Did: stand-in\n" % step)
git("add", tp, pp)
git("commit", "-qm", "feat: %s [%s]" % (step, step), "--", tp, pp)
result("STEP_DONE " + step)
EOF
printf '#!/usr/bin/env bash\nexec python3 %q "$@"\n' "$T/gx_claude.py" >"$T/bin/gx-claude"; chmod +x "$T/bin/gx-claude"
export GX_MARK="PLANTED-MARK-5f2c9e" GX_KIT="$KIT"
gx_run() { # <name> <steps> [VAR=value…]: a fresh repository with knowledge files, one program of <steps> steps, one runner run
  local n="$1" k="$2" i; shift 2
  export GX="$T/gx/$n"; mkdir -p "$GX"; newrepo "$T/gx/$n.repo"; "$KIT/install.sh" "$T/gx/$n.repo" >/dev/null 2>&1
  cd "$T/gx/$n.repo" || exit 1
  sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak
  python3 -B loopster/engine/knowledge.py skeleton --repo . >/dev/null
  git add loopster/RULES.md loopster/knowledge && git commit -qm "rules, knowledge" -- loopster/RULES.md loopster/knowledge
  { printf '# Loop tasks — gx\n\n## Context loading\n- none\n\n## T1\n\n'
    for i in $(seq 1 "$k"); do printf -- '- [ ] **S00%s** {rung:sonnet-high} Step %s. Verify: true\n' "$i" "$i"; done; } >"$T/gx.md"
  loopster/new_program.sh gx "$T/gx.md" --no-start >/dev/null 2>&1
  printf 'import os, sys\nwith open(os.environ["GX"] + "/notify", "a") as f:\n    f.write(" ".join(sys.argv[1:]) + "\\n")\n' >loopster/engine/notify.py
  env CLAUDE_CONFIG_DIR="$GX/cfg" LOOPSTER_CLAUDE_BIN="$T/bin/gx-claude" LOOPSTER_NOTIFY=on GX_MODE="$n" "$@" loopster/runner.sh >/dev/null 2>&1
  git checkout -q -- loopster/engine/notify.py 2>/dev/null || true
}
gx_py() { # <python condition over prob (loop-kit problems), web (/api/problems), rows (S001 metrics lines), hook (hook.out lines)>
  python3 -c "
import glob, json, os, sys
gx = os.environ['GX']; rd = lambda n: open(os.path.join(gx, n), encoding='utf-8').read() if os.path.exists(os.path.join(gx, n)) else ''
ld = lambda s: json.loads(s) if s.strip() else {}
prob, web = ld(rd('problems.json')), ld(rd('web.json'))
ids = lambda d: [x.get('id') for x in d.get('problems', [])]
one = lambda d, i: [x for x in d.get('problems', []) if x.get('id') == i]
rows = [json.loads(l) for f in glob.glob('loopster/archive/*-gx/metrics.jsonl') for l in open(f) if l.strip()]
rows = [r for r in rows if r.get('step') == 'S001' and not r.get('kind')]
hook = rd('hook.out').splitlines()
sys.exit(0 if ($1) else 1)"; }
# 1. A looping attempt (defaults: 3 repeats, 1 nudge, stop off): one redirect; looping in loop-kit problems and the web.
gx_run looping 1
f0=$fails; check "guardpit: four identical failed runs get exactly one redirect note and no stop note" gx_py "len(hook)==4 and sum('REPEAT GUARD: you are repeating yourself' in h for h in hook)==1 and not [h for h in hook if 'REPEAT GUARD STOP' in h or 'continue' in h]"; [ "$fails" = "$f0" ] || show "$GX/hook.out"
f0=$fails; check "guardpit: the live attempt shows as looping in \`loop-kit problems --json\` (looping:S001, amber)" gx_py "[x.get('severity') for x in one(prob, 'looping:S001')]==['amber']"; [ "$fails" = "$f0" ] || show "$GX/problems.json"
f0=$fails; check "guardpit: and in the web (/api/problems of server.py on a free port)" gx_py "len(one(web, 'looping:S001'))==1"; [ "$fails" = "$f0" ] || show "$GX/web.json"
f0=$fails; check "guardpit: one looping log line; the retry does the step" bash -c "[ \"\$(grep -c 'repeat guard: S001 repeating (repeat: pytest, 4 times; 1 redirect)\$' loopster/loopster.log)\" -eq 1 ] && grep -q 'step done: S001' loopster/loopster.log"; [ "$fails" = "$f0" ] || show loopster/loopster.log
gx_loop="$PWD"; cd "$T" || exit 1
# 2. LOOPSTER_GUARD_STOP=on: the stop note at the 4th failure, the end at the 5th; the runner escalates the retry.
gx_run stop 1 LOOPSTER_GUARD_STOP=on
f0=$fails; check "guardpit: with LOOPSTER_GUARD_STOP=on the hook ends the session at the 5th of 12 planned calls (redirect, stop note, continue:false)" gx_py "rd('ended_at')=='5' and len(hook)==5 and 'REPEAT GUARD: you are repeating' in hook[2] and 'REPEAT GUARD STOP' in hook[3] and '\"continue\": false' in hook[4] and 'repeat guard: repeat' in hook[4]"; [ "$fails" = "$f0" ] || show "$GX/hook.out"
esc="$(sed -n 's/.*step S001 not finished on sonnet-high; next attempt escalates to \([a-z0-9-]*\)\.$/\1/p' loopster/loopster.log | head -n 1)"
f0=$fails; check "guardpit: the runner logs the end, escalates (sonnet-high → ${esc:-?}) and the retry runs on the stronger rung" bash -c "grep -q 'repeat guard: S001 ending the attempt (repeat)' loopster/loopster.log && [ -n '$esc' ] && [ '$esc' != sonnet-high ] && grep -qF '\"--model\", \"${esc%-*}\", \"--effort\", \"${esc##*-}\"' '$GX/args.2' && grep -q 'step done: S001' loopster/loopster.log"; [ "$fails" = "$f0" ] || { show loopster/loopster.log; cat "$GX/args.2"; }
f0=$fails; check "guardpit: attempt 1's metrics line: guard_stop ended, guard_looping 1, not done" gx_py "len(rows)==2 and rows[0].get('guard_stop')=='ended' and rows[0].get('guard_looping')==1 and rows[0].get('outcome')!='done'"; [ "$fails" = "$f0" ] || cat loopster/archive/*-gx/metrics.jsonl
gx_stop="$PWD"; cd "$T" || exit 1
# 3. Pitfalls: S001-S003 learn `pytest` not found → `python3 -m pytest`, S004 (pytest runs) drops it; a red-green cycle fires nothing.
gx_run pit 4
f0=$fails; check "guardpit: a red-green cycle (fail, edit, fail, edit, fail, edit, pass) gets no hook output and no guard line or field" bash -c "[ \"\$(grep -c '^1 ' '$GX/hook.out')\" -eq 7 ] && ! grep -qv '^1 Post[A-Za-z]* *\$' '$GX/hook.out' && ! grep -qE '(repeat|loop) guard' loopster/loopster.log && ! grep -q guard_ loopster/archive/*-gx/metrics.jsonl"; [ "$fails" = "$f0" ] || show "$GX/hook.out"
f0=$fails; check "guardpit: three attempts learn one pitfall (3 confirmations: gx S001/1, S002/1, S003/1), committed in facts.md" bash -c "[ \"\$(grep -c 'pitfall learned: ' loopster/loopster.log)\" -eq 1 ] && grep -Eq 'pitfall learned: k-pit-[0-9a-f]{8} — .pytest. not found → .python3 -m pytest. \(3 confirmations: gx S001/1, gx S002/1, gx S003/1\)' loopster/loopster.log && c=\$(git log --format=%H --grep='pitfall learned k-pit-' | head -n 1) && [ -n \"\$c\" ] && [ \"\$(git show \$c:loopster/knowledge/facts.md | grep -c '^Learned:')\" -eq 1 ]"; [ "$fails" = "$f0" ] || { show loopster/loopster.log; git log --format=%s | head -n 12; }
f0=$fails; check "guardpit: the fourth attempt contradicts it: \`pitfall dropped: … (contradicted by gx S004/1)\`, facts.md without it, committed, tree clean" bash -c "a=\$(sed -n 's/.*pitfall learned: \(k-pit-[0-9a-f]*\) .*/\1/p' loopster/loopster.log) && [ -n \"\$a\" ] && grep -q \"pitfall dropped: \$a — .*(contradicted by gx S004/1)\" loopster/loopster.log && ! grep -q \"\$a\\|^Learned:\" loopster/knowledge/facts.md && git log --format=%s | grep -q \"pitfall dropped \$a\" && ! python3 -B loopster/engine/knowledge.py check 2>&1 | grep -qi pit && [ -z \"\$(git status --short)\" ]"; [ "$fails" = "$f0" ] || { show loopster/loopster.log loopster/knowledge/facts.md; git log --format=%s | head -n 12; git status --short; }
gx_pit="$PWD"; cd "$T" || exit 1
# 4. Privacy: the marker planted in commands, errors, outputs, edits and messages is stored nowhere: not in the
# loops (state, metrics, log, knowledge, owner queue, archives), their git history, the notifications or the views.
f0=$fails; check "guardpit: the planted marker appears in no loop file, commit, notification, problems or web answer" bash -c "grep -q '$GX_MARK' '$T/gx/pit/cfg/projects/p/gx-pit-1.jsonl' && ! grep -rqF '$GX_MARK' '$gx_loop/loopster' '$gx_stop/loopster' '$gx_pit/loopster' '$T/gx/loopster/problems.json' '$T/gx/loopster/web.json' '$T/gx/loopster/notify' '$T/gx/stop/notify' && for r in '$gx_loop' '$gx_stop' '$gx_pit'; do ! git -C \"\$r\" log -p --all | grep -qF '$GX_MARK' || exit 1; done"; [ "$fails" = "$f0" ] || grep -rlF "$GX_MARK" "$gx_loop/loopster" "$gx_stop/loopster" "$gx_pit/loopster" "$T/gx/loopster" "$T/gx/stop" 2>/dev/null | head
cd "$T" || exit 1
}

# ==== section gates: stage gates in the bash runner — wait-then-default, wait, continue; new_program refuses gates on a loop older than 4.7 (4.7 S002)
sec_gates() {
section_env 5
export LOOPSTER_PARALLEL=1   # file order on the main tree (4.13: the default is auto)
# OWNER-UX § 6.4 (4.7 S002): stage gates in the bash runner with a stand-in claude, one repository per strategy.
# Each program: S001, the gate S002 (Q1 affects S003), S003, S004 (independent), S005 (barrier). No worker session
# ever runs S002. wait-then-default: a helper moves the default time to the past once the runner waits (wait kind
# gate); wait: a helper answers with gates.py answer; continue: S004 runs as a skip-ahead step and answers the gate.
# Also: new_program refuses gate steps on a loop older than 4.7.
cat >"$T/bin/gt-claude" <<'EOF'
#!/usr/bin/env bash
step="${LOOPSTER_STEP_ID:-$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')}"
echo "$step" >>"$GT"
case "$*" in *"Skip-ahead: this session does step $step; steps S003, S005 wait for answers at stage gate S002 and are not yours."*) echo "$step" >>"$GT.skip" ;; esac
if [ "$step" = S004 ] && [ -n "${GT_ANSWER:-}" ]; then
  python3 -B loopster/engine/gates.py answer --tasks loopster/TASKS.md --step S002 Q1=2 --source chat >>"$GT.ans" 2>&1
fi
[ "$step" = S003 ] && grep -A3 '^- \[ \] \*\*S003\*\*' loopster/TASKS.md >"$GT.s3"
sed -i.bak "s/^- \[ \] \*\*$step\*\*/- [x] **$step**/" loopster/TASKS.md && rm -f loopster/TASKS.md.bak
printf '\n### %s — DONE — now\n- Did: stand-in\n' "$step" >>loopster/PROGRESS.md
git add loopster/TASKS.md loopster/PROGRESS.md && git commit -qm "feat: $step [$step]" -- loopster/TASKS.md loopster/PROGRESS.md
echo "STEP_DONE $step"
EOF
chmod +x "$T/bin/gt-claude"
cat >"$T/gt-help.py" <<'EOF'
import json, os, subprocess, sys, time
mode, out = sys.argv[1], sys.argv[2]
st, wf = "loopster/.state/gates/S002.json", "loopster/.state/wait"
end = time.time() + 60
while time.time() < end:
    try:
        w = open(wf).read()
    except OSError:
        w = ""
    if os.path.exists(st) and "kind=gate" in w:
        break
    time.sleep(0.2)
open(out, "w").write(w)
if mode == "default":
    d = json.load(open(st)); d["default_at"] = int(time.time()) - 1
    with open(st + ".tmp", "w") as f:
        json.dump(d, f)
    os.replace(st + ".tmp", st)
elif mode == "answer":
    subprocess.run([sys.executable, "-B", "loopster/engine/gates.py", "answer", "--tasks", "loopster/TASKS.md", "--step", "S002",
                    "Q1=2", "--source", "cli"], check=False)
EOF
gt_prog() { # <strategy>: the steps file
  printf '# Loop tasks — gt\n\nGate strategy: %s\nGate timeout: 1h\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:opus-high} First. Verify: true\n- [ ] **S002** {gate} Stage gate for T1.\n  - Q1: Which database? | options: SQLite (recommended) / PostgreSQL | affects: S003\n- [ ] **S003** {rung:opus-high after:S001} Store. Verify: true\n- [ ] **S004** {rung:opus-high after:S001} Independent. Verify: true\n- [ ] **S005** {rung:opus-high} Record. Verify: true\n' "$1"
}
gt_repo() { # <dir> <strategy>: a repository with the gate program installed (kit 4.7 stamped)
  newrepo "$1"; "$KIT/install.sh" "$1" >/dev/null 2>&1; cd "$1" || exit 1
  sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak
  echo 4.7.0 >loopster/KIT_VERSION; git commit -qm rules -- loopster/RULES.md loopster/KIT_VERSION
  gt_prog "$2" >"$T/gt-$2.md"; loopster/new_program.sh gt "$T/gt-$2.md" --no-start >"$T/gt-$2.np" 2>&1
}
# -- new_program refuses gates on an older loop
gt_repo "$T/gt/old" wait; echo 4.6.0 >loopster/KIT_VERSION
loopster/new_program.sh gt2 "$T/gt-wait.md" --no-start >"$T/gt-old.out" 2>&1; rc=$?
check "gates: new_program refuses gate steps on a loop older than 4.7 (exit 65), accepts them on 4.7" bash -c "[ $rc -eq 65 ] && grep -q 'need Loopster kit 4.7 or newer; this project.s Loopster has 4.6.0' '$T/gt-old.out' && grep -q '^<!-- program: gt -->' loopster/TASKS.md && ! grep -q 'without a {rung' '$T/gt-wait.np'" || show "$T/gt-old.out" "$T/gt-wait.np"
git checkout -q -- loopster/KIT_VERSION; cd "$T" || exit 1
# -- wait-then-default
gt_repo "$T/gt/wtd" wait-then-default
cp loopster/engine/notify.py "$T/gt-notify.keep"; export GT_NOTIFY="$T/gt.notify"; : >"$GT_NOTIFY"
printf 'import os, sys\nwith open(os.environ["GT_NOTIFY"], "a") as f:\n    f.write(" ".join(sys.argv[1:]) + "\\n")\n' >loopster/engine/notify.py
n0="$(wc -l <loopster/loopster.log)"
python3 -B "$T/gt-help.py" default "$T/gt-wtd.wait" & hp=$!
env GT="$T/gt-wtd.order" LOOPSTER_CLAUDE_BIN="$T/bin/gt-claude" LOOPSTER_NOTIFY=on loopster/runner.sh >/dev/null 2>&1; rc=$?
wait "$hp"; tail -n +$((n0 + 1)) loopster/loopster.log >"$T/gt-wtd.log"
for i in $(seq 1 50); do grep -q -- '--event gate_default' "$GT_NOTIFY" && break; sleep 0.2; done
cp "$T/gt-notify.keep" loopster/engine/notify.py
A="$(ls -d loopster/archive/*-gt 2>/dev/null | head -n 1)"
f0=$fails; check "gates: wait-then-default: no session for S002, order S001 S003 S004 S005; the runner waited with kind=gate (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(tr '\\n' ' ' <'$T/gt-wtd.order')\" = 'S001 S003 S004 S005 ' ] && grep -qx 'kind=gate' '$T/gt-wtd.wait' && grep -qx 'reason=waiting for answers to stage gate S002' '$T/gt-wtd.wait'"; [ "$fails" = "$f0" ] || show "$T/gt-wtd.log" "$T/gt-wtd.order" "$T/gt-wtd.wait"
f0=$fails; check "gates: wait-then-default: log gate open / gate default taken, commits, note under S003, owner-queue lines, metrics kind=gate" bash -c "
  grep -qE 'gate open: S002 — 1 question \\(wait-then-default; default at [0-9]{2}:[0-9]{2} UTC\\); affects S003\$' '$T/gt-wtd.log' &&
  grep -qE 'gate default taken: S002 — after 1h; Q1=SQLite\$' '$T/gt-wtd.log' &&
  git log --format=%s | grep -qx 'chore(loopster): gate S002 open' && git log --format=%s | grep -qx 'chore(loopster): gate S002 default taken' &&
  grep -qxF '  - Note from owner (gate S002, default taken after 1h): Which database? = SQLite' '$T/gt-wtd.order.s3' &&
  grep -qF 'stage gate S002 (T1): 1 question · gt S002' loopster/OWNER_QUEUE.md && grep -qF 'Which database? = SQLite (default after 1h) · gt S002' loopster/OWNER_QUEUE.md &&
  grep -q '^### S002 — DONE — ' '$A/PROGRESS.md' && grep -q '\"kind\": \"gate\"' '$A/metrics.jsonl' && ! grep -q '\"step\": \"S002\", \"rung\"' '$A/metrics.jsonl' && [ -z \"\$(git status --short)\" ]"; [ "$fails" = "$f0" ] || { show "$T/gt-wtd.log" loopster/OWNER_QUEUE.md "$T/gt-wtd.order.s3"; git status --short; }
f0=$fails; check "gates: wait-then-default: notify events gate_open and gate_default" bash -c "grep -q -- 'emit --event gate_open --program gt --step S002 --until [0-9]* --detail 1 question\$' '$GT_NOTIFY' && grep -q -- 'emit --event gate_default --program gt --step S002 --detail Q1=SQLite\$' '$GT_NOTIFY'"; [ "$fails" = "$f0" ] || show "$GT_NOTIFY"
cd "$T" || exit 1
# -- wait
gt_repo "$T/gt/wait" wait
n0="$(wc -l <loopster/loopster.log)"
python3 -B "$T/gt-help.py" answer "$T/gt-wait.wait" & hp=$!
env GT="$T/gt-wait.order" LOOPSTER_CLAUDE_BIN="$T/bin/gt-claude" loopster/runner.sh >/dev/null 2>&1; rc=$?
wait "$hp"; tail -n +$((n0 + 1)) loopster/loopster.log >"$T/gt-wait.log"
f0=$fails; check "gates: wait: held with kind=gate and no default time until answered; gate answered line, commit, note; order S001 S003 S004 S005 (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(tr '\\n' ' ' <'$T/gt-wait.order')\" = 'S001 S003 S004 S005 ' ] && grep -qx 'kind=gate' '$T/gt-wait.wait' && grep -qx 'until=0' '$T/gt-wait.wait' &&
  grep -qE 'gate open: S002 — 1 question \\(wait\\); affects S003\$' '$T/gt-wait.log' && grep -qE 'gate answered: S002 — Q1=PostgreSQL \\(by cli\\)\$' '$T/gt-wait.log' &&
  git log --format=%s | grep -qx 'chore(loopster): gate S002 answered' && grep -qxF '  - Note from owner (gate S002): Which database? = PostgreSQL' '$T/gt-wait.order.s3' && [ -z \"\$(git status --short)\" ]"; [ "$fails" = "$f0" ] || show "$T/gt-wait.log" "$T/gt-wait.wait"
cd "$T" || exit 1
# -- continue
gt_repo "$T/gt/cont" continue
n0="$(wc -l <loopster/loopster.log)"
env GT="$T/gt-cont.order" GT_ANSWER=1 LOOPSTER_CLAUDE_BIN="$T/bin/gt-claude" loopster/runner.sh >/dev/null 2>&1; rc=$?
tail -n +$((n0 + 1)) loopster/loopster.log >"$T/gt-cont.log"
f0=$fails; check "gates: continue: S004 runs as skip-ahead with the gate clause while S003, S005 are held; the answer is applied, then S003, S005 (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(tr '\\n' ' ' <'$T/gt-cont.order')\" = 'S001 S004 S003 S005 ' ] && [ \"\$(tr '\\n' ' ' <'$T/gt-cont.order.skip')\" = 'S004 ' ] &&
  grep -qE 'gate open: S002 — 1 question \\(continue\\); affects S003\$' '$T/gt-cont.log' && grep -qE 'gate held: S003, S005 wait for S002 \\(continue\\); next: S004\$' '$T/gt-cont.log' &&
  grep -qE 'gate answered: S002 — Q1=PostgreSQL \\(by chat\\)\$' '$T/gt-cont.log' && ! grep -q 'nothing else to run' '$T/gt-cont.log' &&
  grep -qxF '  - Note from owner (gate S002): Which database? = PostgreSQL' '$T/gt-cont.order.s3' && grep -qF 'meanwhile: steps that do not need the answers run; held: S003, S005' loopster/OWNER_QUEUE.md && [ -z \"\$(git status --short)\" ]"; [ "$fails" = "$f0" ] || show "$T/gt-cont.log" "$T/gt-cont.order"
cd "$T" || exit 1
# -- continue at LOOPSTER_PARALLEL=2 (review S009, 4.7 S009a): S001 and S003 (par) run on workers while the gate S002
# is open; S004 (par, its only affected step) is held. The gate never gets a worker. Once both have finished and
# the runner waits (kind gate), a helper answers with `controls.py gate answer`; then S004 runs, with the note.
cat >"$T/bin/gp-claude" <<'EOF'
#!/usr/bin/env bash
step="${LOOPSTER_STEP_ID:-$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')}"
echo "$step" >>"$GP"
[ "$step" = S004 ] && grep -A3 '^- \[ \] \*\*S004\*\*' loopster/TASKS.md >"$GP.s4"
if [ "${LOOPSTER_PARALLEL_WORKER:-}" = 1 ]; then
  echo "$step $PWD" >>"$GP.wt"; sleep 2
  echo "$step" >"out-$step.txt"; git add "out-$step.txt" && git commit -qm "feat: $step [$step]"
  mkdir -p loopster/.state/handoff
  printf 'status: DONE\nmarker: STEP_DONE %s\n--- progress\n### %s — DONE — 2026-12-07 10:00 UTC\n- Did: stand-in\n- Verified: true\n- Commit: see git log\n- Handoff: none\n' "$step" "$step" >"loopster/.state/handoff/$step.md"
else
  sed -i.bak "s/^- \[ \] \*\*$step\*\*/- [x] **$step**/" loopster/TASKS.md && rm -f loopster/TASKS.md.bak
  printf '\n### %s — DONE — now\n- Did: stand-in\n' "$step" >>loopster/PROGRESS.md
  git add loopster/TASKS.md loopster/PROGRESS.md && git commit -qm "feat: $step [$step]" -- loopster/TASKS.md loopster/PROGRESS.md
fi
echo "STEP_DONE $step"
EOF
chmod +x "$T/bin/gp-claude"
cat >"$T/gp-help.py" <<'EOF'
import os, subprocess, sys, time
order, out = sys.argv[1], sys.argv[2]
end = time.time() + 90
while time.time() < end:
    try:
        w, o = open("loopster/.state/wait").read(), open(order).read().split()
    except OSError:
        w, o = "", []
    if "kind=gate" in w and "S001" in o and "S003" in o:
        break
    time.sleep(0.2)
open(out, "w").write(" ".join(o) + "\n" + w)
subprocess.run([sys.executable, "-B", "loopster/controls.py", "gate", "answer", "S002", "Q1=2"], stdout=open(out + ".ans", "w"),
               stderr=subprocess.STDOUT, check=False)
EOF
newrepo "$T/gt/par"; "$KIT/install.sh" "$T/gt/par" >/dev/null 2>&1; cd "$T/gt/par" || exit 1
sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak
echo 4.7.0 >loopster/KIT_VERSION; git commit -qm rules -- loopster/RULES.md loopster/KIT_VERSION
printf '# Loop tasks — gp\n\nGate strategy: continue\nGate timeout: 1h\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:opus-high par} One. Verify: true\n- [ ] **S002** {gate} Stage gate for T1.\n  - Q1: Which database? | options: SQLite (recommended) / PostgreSQL | affects: S004\n- [ ] **S003** {rung:opus-high par} Independent. Verify: true\n- [ ] **S004** {rung:opus-high par} Store. Verify: true\n' >"$T/gt-par.md"
loopster/new_program.sh gp "$T/gt-par.md" --no-start >"$T/gt-par.np" 2>&1
n0="$(wc -l <loopster/loopster.log)"
python3 -B "$T/gp-help.py" "$T/gt-par.order" "$T/gt-par.snap" & hp=$!
env GP="$T/gt-par.order" LOOPSTER_PARALLEL=2 LOOPSTER_CLAUDE_BIN="$T/bin/gp-claude" timeout 180 loopster/runner.sh >/dev/null 2>&1; rc=$?
wait "$hp"; tail -n +$((n0 + 1)) loopster/loopster.log >"$T/gt-par.log"
A="$(ls -d loopster/archive/*-gp 2>/dev/null | head -n 1)"
f0=$fails; check "gates: parallel continue: S001 and S003 on workers while the gate is open, S004 held until the answer, then run; the gate never dispatched (rc=$rc)" bash -c "[ $rc -eq 0 ] &&
  [ \"\$(head -n 1 '$T/gt-par.snap' | tr ' ' '\\n' | sort | paste -sd' ' -)\" = 'S001 S003' ] && grep -qx 'kind=gate' '$T/gt-par.snap' &&
  [ \"\$(tr '\\n' ' ' <'$T/gt-par.order' | cut -d' ' -f3-)\" = 'S004 ' ] &&
  grep -q '^S001 $T/gt/par/loopster/.worktrees/S001\$' '$T/gt-par.order.wt' && grep -q '^S003 $T/gt/par/loopster/.worktrees/S003\$' '$T/gt-par.order.wt' &&
  grep -qE 'dispatch: S001 → w[12] ' '$T/gt-par.log' && grep -qE 'dispatch: S003 → w[12] ' '$T/gt-par.log' && ! grep -qE 'dispatch: S002' '$T/gt-par.log'"; [ "$fails" = "$f0" ] || show "$T/gt-par.log" "$T/gt-par.order" "$T/gt-par.snap"
f0=$fails; check "gates: parallel continue: gate open, answered by controls.py gate answer, the note under S004, S004 dispatched after the answer; clean tree" bash -c "
  grep -qE 'gate open: S002 — 1 question \\(continue\\); affects S004\$' '$T/gt-par.log' && grep -qE 'gate answered: S002 — Q1=PostgreSQL \\(by cli\\)\$' '$T/gt-par.log' &&
  o=\"\$(grep -nE 'gate open: S002|dispatch: S00[13]|gate answered: S002|dispatch: S004' '$T/gt-par.log' | sed -E 's/^[0-9]+:\\[[^]]*\\] (gate open|gate answered|dispatch: S00[0-9]).*/\\1/' | tr '\\n' '|')\" &&
  case \"\$o\" in 'gate open|dispatch: S001|dispatch: S003|gate answered|dispatch: S004|'|'gate open|dispatch: S003|dispatch: S001|gate answered|dispatch: S004|') ;; *) echo \"order: \$o\"; exit 1 ;; esac &&
  grep -q 'gate-answer S002' '$T/gt-par.snap.ans' && git log --format=%s | grep -qx 'chore(loopster): gate S002 answered' &&
  grep -qxF '  - Note from owner (gate S002): Which database? = PostgreSQL' '$T/gt-par.order.s4' &&
  grep -q '^- \\[x\\] \\*\\*S004\\*\\*' '$A/TASKS.md' && [ -z \"\$(git status --short)\" ]"; [ "$fails" = "$f0" ] || show "$T/gt-par.log" "$T/gt-par.snap.ans" "$T/gt-par.order.s4"
cd "$T" || exit 1
}

# ==== section brief: program briefs: new_program --brief, stale check, prompt and environment, metrics, promotion, archive; knowledge pointers, LOOPSTER_KNOWLEDGE (4.2 S030, S037)
sec_brief() {
section_env 5
# FEATURES § 15.2–15.3. Program bp (brief, two topics) is installed by new_program --brief and bq (brief) queued
# behind it. S001 of bp changes loopster/RULES.md, so S002 runs with a stale brief (report, log, metrics). bq is
# promoted with its brief, both are archived with theirs. Then bn (no brief) and bo (brief) run with LOOPSTER_BRIEF=0.
export CLAUDE_CONFIG_DIR="$T/bf-home"; mkdir -p "$CLAUDE_CONFIG_DIR"
printf '# Owner\n\n- a private line\n\n<!-- loop-kit:begin -->\n## Loop\n\n- Workers follow loopster/PROMPT.md and never ask.\n<!-- loop-kit:end -->\n' >"$CLAUDE_CONFIG_DIR/CLAUDE.md"
newrepo "$T/bf/app"; "$KIT/install.sh" "$T/bf/app" >/dev/null 2>&1; cd "$T/bf/app" || exit 1
sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md
bf_steps() { # <file> <title> <step lines…>
  local f="$1" t="$2"; shift 2
  { printf '# Loop tasks — %s\n\nProgram: brief self-test.\n\n## Context loading\n- none\n' "$t"; printf '%s\n' "$@"; } >"$f"
}
bf_brief() { # <steps file> <slug> <out>: the skeleton with every TODO filled
  python3 -B loopster/engine/brief.py skeleton "$1" --slug "$2" --repo . --out "$3" >/dev/null 2>&1
  python3 -c 'import sys; p = sys.argv[1]; t = open(p).read().split("\n")
out = [(l[:-4] + "not needed by this demo program") if l.startswith("- `") and l.endswith(": TODO") else l.replace("— TODO", "— `a`: what the topic does there") for l in t]
open(p, "w").write("\n".join(out))' "$3"
}
bf_steps "$T/bp.md" bp '' '## T1 — First' '' '- [ ] **S001** {rung:opus-high} One. Verify: true' '' '## T2 — Second' '' '- [ ] **S002** {rung:opus-high} Two. Verify: true'
bf_steps "$T/bq.md" bq '' '## T1 — Only' '' '- [ ] **S001** {rung:opus-high} Q one. Verify: true'
bf_brief "$T/bp.md" bp "$T/bp-brief.md"; bf_brief "$T/bq.md" bq "$T/bq-brief.md"
cp "$T/bp-brief.md" "$T/bad-brief.md"; printf '\nTODO fill this\n' >>"$T/bad-brief.md"
check "brief: the filled skeletons pass brief.py check" bash -c "python3 -B loopster/engine/brief.py check '$T/bp-brief.md' --steps '$T/bp.md' && python3 -B loopster/engine/brief.py check '$T/bq-brief.md' --steps '$T/bq.md'"
loopster/new_program.sh --check "$T/bp.md" --brief "$T/bad-brief.md" >"$T/bf-bad.out" 2>&1; rc1=$?
loopster/new_program.sh bx "$T/bp.md" --no-start --brief "$T/bp-brief.md" >"$T/bf-slug.out" 2>&1; rc2=$?
loopster/new_program.sh --check "$T/bp.md" --brief "$T/bp-brief.md" >"$T/bf-ok.out" 2>&1; rc3=$?
f0=$fails; check "brief: --check with a failing brief exits 65, a brief titled for another slug exits 65, nothing installed; --check with a good one says ok" bash -c "[ $rc1 -eq 65 ] && grep -q 'brief check found errors' '$T/bf-bad.out' && [ $rc2 -eq 65 ] && grep -q 'does not name the program bx' '$T/bf-slug.out' && [ $rc3 -eq 0 ] && grep -q '^ok: ' '$T/bf-ok.out' && [ ! -e loopster/TASKS.md ] && [ ! -e loopster/briefs ] && [ ! -e loopster/queue/briefs ]"; [ "$fails" = "$f0" ] || show "$T/bf-bad.out" "$T/bf-slug.out" "$T/bf-ok.out"
loopster/new_program.sh bp "$T/bp.md" --no-start --brief "$T/bp-brief.md" >/dev/null 2>&1
loopster/new_program.sh bq "$T/bq.md" --brief "$T/bq-brief.md" --no-start >/dev/null 2>&1
f0=$fails; check "brief: installed: loopster/briefs/bp.md in the start commit, Brief: line after the title (no Spec / plan line) in the header, snapshots written; bq's brief queued by slug" bash -c "
  [ \"\$(git log -1 --format=%s -- loopster/briefs/bp.md)\" = 'chore(loopster): start program bp' ] && cmp -s loopster/briefs/bp.md '$T/bp-brief.md' &&
  [ \"\$(sed -n 3p loopster/TASKS.md)\" = '# Loop tasks — bp' ] && [ \"\$(sed -n 4p loopster/TASKS.md)\" = 'Brief: \`loopster/briefs/bp.md\` (compiled view; loopster/RULES.md, CLAUDE.md and the spec stay the source of truth)' ] &&
  [ \"\$(grep -c '^Brief: ' loopster/TASKS.md)\" -eq 1 ] && ls loopster/.state/brief-snap/bp/rules.txt && cmp -s loopster/queue/briefs/bq.md '$T/bq-brief.md' && [ \"\$(ls loopster/queue/*.md | wc -l)\" -eq 1 ]"; [ "$fails" = "$f0" ] || { sed -n 1,8p loopster/TASKS.md; ls -R loopster/.state/brief-snap loopster/queue; }
cat >"$T/bin/bf-claude" <<'EOF'
#!/usr/bin/env bash
step="$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')"; p="$(sed -n 's/^<!-- program: \(.*\) -->$/\1/p' loopster/TASKS.md)"
o="$BF.$p.$step"
case "$*" in *"Brief mode: this program has a brief (loopster/briefs/$p.md). In procedure step 2, run \`python3 -B loopster/engine/brief.py topic <step id>\`"*) echo yes ;; *) echo no ;; esac >"$o.prompt"
case "$*" in *"instead of reading loopster/RULES.md and the TASKS header"*) echo yes ;; *) echo no ;; esac >"$o.any" # the runner paragraph, not PROMPT.md's "Brief mode" section
printf '%s|%s|%s\n' "${LOOPSTER_BRIEF_FILE-unset}" "${LOOPSTER_BRIEF_TOPIC-unset}" "$(env | grep -c '^LOOPSTER_BRIEF_')" >"$o.env"
printf '%s\n' "${LOOPSTER_KNOWLEDGE-unset}" >"$o.know"
printf '%s|%s|%s\n' "${LOOP_STEP_ID-unset}" "${LOOP_BRIEF_FILE-unset}" "${LOOPSTER_STEP_ID-unset}" >"$o.inh"
cp loopster/.state/brief-stale "$o.stale" 2>/dev/null
[ -f loopster/briefs/$p.md ] && python3 -B loopster/engine/brief.py topic "$step" >"$o.topic" 2>&1
files=""
if [ "$p:$step" = bp:S001 ]; then printf '\n- A rule added by S001.\n' >>loopster/RULES.md; files=loopster/RULES.md; fi
if [ "$p:$step" = bk:S001 ]; then printf 'def two():\n    return 2\n' >>app.py; files=app.py; fi
sed -i.bak "s/^- \[ \] \*\*$step\*\*/- [x] **$step**/" loopster/TASKS.md && rm -f loopster/TASKS.md.bak
printf '\n### %s — DONE — now\n- Did: stand-in\n' "$step" >>loopster/PROGRESS.md
git add loopster/TASKS.md loopster/PROGRESS.md $files && git commit -qm "feat: $step [$step]" -- loopster/TASKS.md loopster/PROGRESS.md $files
echo "STEP_DONE $step"
EOF
chmod +x "$T/bin/bf-claude"
cat >"$T/bf_check.py" <<'EOF'
import json, sys
rows = [json.loads(l) for l in open(sys.argv[2]) if l.strip()]
att = [(r["step"], r.get("brief", "-")) for r in rows if r.get("step")]
want = [tuple(x.split(":")) for x in sys.argv[3:]]
assert att == want, (att, want)
EOF
n0="$(wc -l <loopster/loopster.log)"
env BF="$T/bf" LOOPSTER_CLAUDE_BIN="$T/bin/bf-claude" loopster/runner.sh >/dev/null 2>&1; rc=$?
tail -n +$((n0 + 1)) loopster/loopster.log >"$T/bf.log"
AP="$(ls -d loopster/archive/*-bp 2>/dev/null | head -n 1)"; AQ="$(ls -d loopster/archive/*-bq 2>/dev/null | head -n 1)"
f0=$fails; check "brief: workers got the Brief mode paragraph and LOOPSTER_BRIEF_FILE/LOOPSTER_BRIEF_TOPIC of their topic (rc=$rc)" bash -c "[ $rc -eq 0 ] &&
  [ \"\$(cat '$T/bf.bp.S001.prompt' '$T/bf.bp.S002.prompt' '$T/bf.bq.S001.prompt' | tr '\\n' ' ')\" = 'yes yes yes ' ] &&
  [ \"\$(cat '$T/bf.bp.S001.env')\" = 'loopster/briefs/bp.md|T1|2' ] && [ \"\$(cat '$T/bf.bp.S002.env')\" = 'loopster/briefs/bp.md|T2|2' ] && [ \"\$(cat '$T/bf.bq.S001.env')\" = 'loopster/briefs/bq.md|T1|2' ]"; [ "$fails" = "$f0" ] || show "$T/bf.log" "$T/bf.bp.S001.env" "$T/bf.bp.S002.env"
f0=$fails; check "brief: S001 fresh (no report); S002 saw the stale report with the added RULES line, and brief.py topic gave its T2 section and the report" bash -c "[ ! -e '$T/bf.bp.S001.stale' ] &&
  grep -q '^Brief stale: 1 of ' '$T/bf.bp.S002.stale' && grep -qxF -- '- rules (loopster/RULES.md, whole): changed' '$T/bf.bp.S002.stale' && grep -qxF -- '  + - A rule added by S001.' '$T/bf.bp.S002.stale' &&
  grep -q '^## Topic T2' '$T/bf.bp.S002.topic' && ! grep -q '^## Topic T1' '$T/bf.bp.S002.topic' && grep -q '^Brief stale: 1 of ' '$T/bf.bp.S002.topic' && grep -q '^## Topic T1' '$T/bf.bp.S001.topic'"; [ "$fails" = "$f0" ] || show "$T/bf.bp.S002.stale" "$T/bf.bp.S002.topic"
f0=$fails; check "brief: log: brief: stale S002 (rules) once for bp and once for bq, nothing else about briefs" bash -c "
  [ \"\$(grep -c 'brief: ' '$T/bf.log')\" -eq 2 ] && [ \"\$(grep -cE '\\] brief: stale S002 \\(rules\\)\$' '$T/bf.log')\" -eq 1 ] && [ \"\$(grep -cE '\\] brief: stale S001 \\(rules\\)\$' '$T/bf.log')\" -eq 1 ]"; [ "$fails" = "$f0" ] || show "$T/bf.log"
f0=$fails; check "brief: metrics brief=on, stale, stale; bq's brief moved to loopster/briefs/ in its start commit; both archived with brief.md; snapshots gone" bash -c "
  python3 -B '$T/bf_check.py' x '$AP/metrics.jsonl' S001:on S002:stale && python3 -B '$T/bf_check.py' x '$AQ/metrics.jsonl' S001:stale &&
  git show --name-only --format= \"\$(git log --format=%h --grep='^chore(loopster): start program bq\$')\" | grep -qx loopster/briefs/bq.md &&
  cmp -s '$AP/brief.md' '$T/bp-brief.md' && cmp -s '$AQ/brief.md' '$T/bq-brief.md' && [ -z \"\$(git ls-files loopster/briefs)\" ] && [ ! -e loopster/queue/briefs/bq.md ] &&
  [ -n \"\$(git ls-files '$AP/brief.md')\" ] && [ ! -e loopster/.state/brief-snap/bp ] && [ ! -e loopster/.state/brief-snap/bq ] && [ ! -e loopster/.state/brief-stale ] && [ -z \"\$(git status --short)\" ]"; [ "$fails" = "$f0" ] || { show "$AP/metrics.jsonl" "$AQ/metrics.jsonl"; git status --short; }
# A program without a brief runs as in 4.1; LOOPSTER_BRIEF=0 turns a brief off (no paragraph, no environment, brief=off)
bf_steps "$T/bn.md" bn '' '## T1 — N' '' '- [ ] **S001** {rung:opus-high} N one. Verify: true'
bf_steps "$T/bo.md" bo '' '## T1 — O' '' '- [ ] **S001** {rung:opus-high} O one. Verify: true'
bf_brief "$T/bo.md" bo "$T/bo-brief.md"
loopster/new_program.sh bn "$T/bn.md" --no-start >/dev/null 2>&1; loopster/new_program.sh bo "$T/bo.md" --no-start --brief "$T/bo-brief.md" >/dev/null 2>&1
n0="$(wc -l <loopster/loopster.log)"
# started as if inside a worker session (4.12 S015a): the runner drops a worker's own per-step variables, both names
# (the worker then gets the runner's own LOOPSTER_STEP_ID under its old name LOOP_STEP_ID too, RENAME.md § 5)
env BF="$T/bf" LOOPSTER_CLAUDE_BIN="$T/bin/bf-claude" LOOPSTER_BRIEF=0 LOOPSTER_BRIEF_FILE=/x LOOPSTER_BRIEF_TOPIC=T9 LOOP_BRIEF_FILE=/y \
  LOOP_STEP_ID=S9 LOOPSTER_TESTS_LEVEL=full LOOPSTER_GUARD_STATE=/g LOOPSTER_TURN_STATE=/t LOOPSTER_PARALLEL_WORKER=1 LOOPSTER_WORKTREE=/w \
  loopster/runner.sh >/dev/null 2>&1; rc=$?
tail -n +$((n0 + 1)) loopster/loopster.log >"$T/bf2.log"
AN="$(ls -d loopster/archive/*-bn 2>/dev/null | head -n 1)"; AO="$(ls -d loopster/archive/*-bo 2>/dev/null | head -n 1)"
f0=$fails; check "brief: a runner started with a worker's LOOPSTER_BRIEF_FILE=/x LOOP_STEP_ID=S9 (and the other per-step variables) gives its stub worker neither (rc=$rc)" bash -c "[ $rc -eq 0 ] &&
  [ \"\$(cat '$T/bf.bn.S001.inh')\" = 'S001|unset|S001' ] && [ \"\$(cat '$T/bf.bo.S001.inh')\" = 'S001|unset|S001' ]"; [ "$fails" = "$f0" ] || show "$T/bf.bn.S001.inh" "$T/bf.bo.S001.inh"
f0=$fails; check "brief: no brief: no paragraph, no LOOPSTER_BRIEF_* variable, no brief field, no Brief line; LOOPSTER_BRIEF=0: none either, brief=off; no brief log line (rc=$rc)" bash -c "[ $rc -eq 0 ] &&
  [ \"\$(cat '$T/bf.bn.S001.any' '$T/bf.bo.S001.any' | tr '\\n' ' ')\" = 'no no ' ] && [ \"\$(cat '$T/bf.bn.S001.env')\" = 'unset|unset|0' ] && [ \"\$(cat '$T/bf.bo.S001.env')\" = 'unset|unset|0' ] &&
  python3 -B '$T/bf_check.py' x '$AN/metrics.jsonl' S001:- && python3 -B '$T/bf_check.py' x '$AO/metrics.jsonl' S001:off && ! grep -q '^Brief:' '$AN/TASKS.md' && [ ! -e '$AN/brief.md' ] && [ -e '$AO/brief.md' ] &&
  ! grep -q 'brief' '$T/bf2.log'"; [ "$fails" = "$f0" ] || { show "$T/bf2.log" "$AN/metrics.jsonl" "$AO/metrics.jsonl"; head -n 3 "$T"/bf.b[no].S001.any "$T"/bf.b[no].S001.env "$AN/TASKS.md"; ls "$AN" "$AO"; }
# Knowledge files (4.2 S037, FEATURES § 16.4–16.5). The project gets loopster/knowledge/map.md with an entry for app.py
# (stamped, committed). Program bk's brief points its topic to map.md#k-app-py; bk S001 changes app.py, so S002 gets
# the Knowledge stale block (the brief's own sources are fresh), the log names the anchor, metrics say stale, and
# brief.py topic inlines the section; the worker has no LOOPSTER_KNOWLEDGE. bl (same pointer, entry still stale) runs
# with LOOPSTER_KNOWLEDGE=0 in models.conf: --no-knowledge, no report, brief=on, the worker gets LOOPSTER_KNOWLEDGE=0, no block.
# A kit re-install, new_program and the archive leave loopster/knowledge/ as it was.
printf 'def one():\n    return 1\n' >app.py; mkdir -p loopster/knowledge
{ printf '<!-- loop-%s: 1 -->\n' knowledge   # the marker, built so this file holds no marker line (privacy_scan)
  printf '# Knowledge map: app\n\n## Code {#k-code}\n\nThe code.\n\n### `app.py` — the app {#k-app-py}\n\nSources: `app.py` @000000000000\n\n- For: the demo app.\n'
} >loopster/knowledge/map.md
python3 -B loopster/engine/knowledge.py stamp --all >/dev/null 2>&1; git add app.py loopster/knowledge/map.md; git commit -qm knowledge -- app.py loopster/knowledge/map.md
cp loopster/knowledge/map.md "$T/bk-map.md"
bk_point() { # <brief>: a knowledge pointer line under the first topic's ### Files
  python3 -c 'import sys; p = sys.argv[1]; t = open(p).read().split("\n"); i = t.index("### Files", next(n for n, l in enumerate(t) if l.startswith("## Topic ")))
t.insert(i + 2, "- knowledge: map.md#k-app-py — the app this topic changes"); open(p, "w").write("\n".join(t))' "$1"
}
bf_steps "$T/bk.md" bk '' '## T1 — K' '' '- [ ] **S001** {rung:opus-high} K one. Verify: true' '- [ ] **S002** {rung:opus-high} K two. Verify: true'
bf_steps "$T/bl.md" bl '' '## T1 — L' '' '- [ ] **S001** {rung:opus-high} L one. Verify: true'
bf_brief "$T/bk.md" bk "$T/bk-brief.md"; bf_brief "$T/bl.md" bl "$T/bl-brief.md"; bk_point "$T/bk-brief.md"; bk_point "$T/bl-brief.md"
check "knowledge: briefs with a knowledge pointer pass brief.py check" bash -c "python3 -B loopster/engine/brief.py check '$T/bk-brief.md' --steps '$T/bk.md' && python3 -B loopster/engine/brief.py check '$T/bl-brief.md' --steps '$T/bl.md'"
loopster/new_program.sh bk "$T/bk.md" --no-start --brief "$T/bk-brief.md" >/dev/null 2>&1
n0="$(wc -l <loopster/loopster.log)"
env BF="$T/bf" LOOPSTER_CLAUDE_BIN="$T/bin/bf-claude" loopster/runner.sh >/dev/null 2>&1; rc=$?
tail -n +$((n0 + 1)) loopster/loopster.log >"$T/bf3.log"
AK="$(ls -d loopster/archive/*-bk 2>/dev/null | head -n 1)"
f0=$fails; check "knowledge: S001 fresh; S002's report has only the Knowledge stale block for map.md#k-app-py; brief.py topic inlined the section; no LOOPSTER_KNOWLEDGE for the worker (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ ! -e '$T/bf.bk.S001.stale' ] &&
  [ \"\$(head -n 1 '$T/bf.bk.S002.stale')\" = 'Knowledge stale: 1 of 1 sections this step reads have changed sources.' ] && grep -qxF -- '- map.md#k-app-py: app.py changed' '$T/bf.bk.S002.stale' && ! grep -q '^Brief stale' '$T/bf.bk.S002.stale' &&
  grep -qxF '## Knowledge (inlined from loopster/knowledge/)' '$T/bf.bk.S002.topic' && grep -qxF '<!-- map.md#k-app-py -->' '$T/bf.bk.S002.topic' && grep -q 'the demo app' '$T/bf.bk.S002.topic' &&
  [ \"\$(cat '$T/bf.bk.S001.know' '$T/bf.bk.S002.know' | tr '\\n' ' ')\" = 'unset unset ' ]"; [ "$fails" = "$f0" ] || show "$T/bf3.log" "$T/bf.bk.S002.stale" "$T/bf.bk.S002.topic" "$T/bf.bk.S002.know"
f0=$fails; check "knowledge: log brief: stale S002 (map.md#k-app-py) once, nothing else about briefs; metrics brief=on, stale" bash -c "
  [ \"\$(grep -c 'brief: ' '$T/bf3.log')\" -eq 1 ] && grep -qE '\\] brief: stale S002 \\(map\\.md#k-app-py\\)\$' '$T/bf3.log' && python3 -B '$T/bf_check.py' x '$AK/metrics.jsonl' S001:on S002:stale"; [ "$fails" = "$f0" ] || show "$T/bf3.log" "$AK/metrics.jsonl"
loopster/new_program.sh bl "$T/bl.md" --no-start --brief "$T/bl-brief.md" >/dev/null 2>&1
echo 'LOOPSTER_KNOWLEDGE=0' >>loopster/models.conf; git commit -qm 'knowledge off' -- loopster/models.conf   # not exported: the runner passes it
env BF="$T/bf" LOOPSTER_CLAUDE_BIN="$T/bin/bf-claude" loopster/runner.sh >/dev/null 2>&1; rc=$?
AL="$(ls -d loopster/archive/*-bl 2>/dev/null | head -n 1)"
f0=$fails; check "knowledge: LOOPSTER_KNOWLEDGE=0: no report, brief=on, the worker got LOOPSTER_KNOWLEDGE=0 and no inlined block (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ ! -e '$T/bf.bl.S001.stale' ] &&
  python3 -B '$T/bf_check.py' x '$AL/metrics.jsonl' S001:on && [ \"\$(cat '$T/bf.bl.S001.know')\" = 0 ] &&
  ! grep -q '^## Knowledge' '$T/bf.bl.S001.topic' && grep -qF -- '- knowledge: map.md#k-app-py' '$T/bf.bl.S001.topic'"; [ "$fails" = "$f0" ] || show "$T/bf.bl.S001.know" "$T/bf.bl.S001.topic" "$AL/metrics.jsonl"
"$KIT/install.sh" "$T/bf/app" >"$T/bk-install.out" 2>&1; rc=$?
f0=$fails; check "knowledge: a kit re-install, new_program and two archives left loopster/knowledge/ as it was: same bytes, one commit, not ignored (rc=$rc)" bash -c "[ $rc -eq 0 ] &&
  cmp -s loopster/knowledge/map.md '$T/bk-map.md' && [ \"\$(ls -A loopster/knowledge)\" = map.md ] && [ \"\$(git log --format=%s -- loopster/knowledge | tr '\\n' ' ')\" = 'knowledge ' ] &&
  [ -z \"\$(git status --short -- loopster/knowledge)\" ] && ! git check-ignore -q loopster/knowledge/map.md && ! grep -q knowledge .gitignore"; [ "$fails" = "$f0" ] || { show "$T/bk-install.out"; git log --format=%s -- loopster/knowledge; git status --short; }
cd "$T" || exit 1
}

# ==== section stuck: stuck steps, diagnose, defer (3h)
sec_stuck() {
base_repo
section_env 5
export LOOPSTER_PARALLEL=1   # file order on the main tree (4.13: the default is auto)
# 3h. kit 3.0: stuck steps, part 1. A step that still fails on the top rung, has STALL_LIMIT attempts
# without progress, or whose worker prints LOOPSTER_STUCK gets a diagnose step <id>dx (top rung) inserted
# directly before it; after the diagnosis it gets one more attempt on the top rung. No exit 4.
newrepo "$T/k/app"; "$KIT/install.sh" "$T/k/app" >/dev/null 2>&1; cd "$T/k/app" || exit 1
sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md
stk_prog() { printf '# Loop tasks — %s\n\n## Context loading\n- none\n\n## T1\n\n%s' "$1" "$2" >"$T/$1.md"
  loopster/new_program.sh "$1" "$T/$1.md" --no-start >/dev/null; : >"$FAKE_ARGS"; }
# A: S002 never ticks: opus-xhigh, then fable-high (top) → stuck → S002dx inserted and run on the top
# rung → S002 retried on the top rung, still fails → S002 and its dependents deferred (kit 4.2, § 14.1:
# S003 through the old Dependents line S002dx writes, S005 through the graph, after:S003); S004 runs;
# the program is archived and the queued program stka2 runs (exit 0)
stk_prog stka '- [ ] **S001** {rung:haiku-low} One. Verify: true
- [ ] **S002** {rung:opus-xhigh after:S001} Two does the thing. Verify: true
- [ ] **S003** {rung:haiku-low after:S001} Three. Verify: true
- [ ] **S004** {rung:haiku-low after:S001} Four. Verify: true
- [ ] **S005** {rung:haiku-low after:S003} Five. Verify: true
'
stk_prog stka2 '- [ ] **S001** {rung:haiku-low} Next program. Verify: true
'
n0="$(wc -l <loopster/loopster.log)"
LOOPSTER_CLAUDE_BIN="$T/bin/never-claude" FAKE_NEVER=S002 FAKE_DEPS=S003 loopster/runner.sh >/dev/null 2>&1; rc=$?
tail -n +$((n0 + 1)) loopster/loopster.log >"$T/stka.log"; AT="$(ls -d loopster/archive/*-stka)/TASKS.md"
check "stuck: top-rung failure inserts S002dx directly before S002 (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -B1 '^- \\[~\\] \\*\\*S002\\*\\*' '$AT' | head -n 1 | grep -qF -- '- [x] **S002dx** {rung:fable-high est:30m tok:4M} Diagnose and fix why S002 keeps failing: read every PROGRESS entry and loopster.log excerpt for S002;' && grep -q 'step S002 stuck (failed on the top rung fable-high); inserted S002dx before it' '$T/stka.log'"
check "stuck: the insertion is committed as chore(loopster): diagnose S002" bash -c "git log --format=%s | grep -qx 'chore(loopster): diagnose S002' && git show --stat --format= \"\$(git log --format=%h --grep='^chore(loopster): diagnose S002\$')\" | grep -q 'loopster/TASKS.md'"
check "stuck: S002 opus-xhigh, fable-high, S002dx and S002 on the top rung, then S004 and the next program" bash -c "[ \"\$(cut -d' ' -f1 '$FAKE_ARGS' | tr '\\n' ' ')\" = 'S001 S002 S002 S002dx S002 S004 S001 ' ] && sed -n 2p '$FAKE_ARGS' | grep -q -- '--model opus --effort xhigh' && sed -n 3,5p '$FAKE_ARGS' | grep -c -- '--model fable --effort high' | grep -qx 3"
check "defer: S002 failing after its diagnosis is deferred with its dependents S003 (Dependents line) and S005 (graph)" bash -c "grep -q 'step S002 stuck (.*): stuck after diagnosis (S002dx)' '$T/stka.log' && grep -q 'deferred: S002 S003 S005' '$T/stka.log' && grep -A3 '^- \\[~\\] \\*\\*S002\\*\\*' '$AT' | grep -qE '^  - Deferred [0-9-]{10}: stuck after diagnosis \\(S002dx\\)' && grep -A1 '^- \\[~\\] \\*\\*S003\\*\\*' '$AT' | grep -qE '^  - Deferred [0-9-]{10}: depends on deferred S002' && grep -A1 '^- \\[~\\] \\*\\*S005\\*\\*' '$AT' | grep -qE '^  - Deferred [0-9-]{10}: depends on deferred S002' && grep -q '^  - Dependents: S003' '$AT' && grep -q '^- \\[x\\] \\*\\*S004\\*\\*' '$AT' && [ \"\$(grep -c '^- \\[.\\] \\*\\*S002dx\\*\\*' '$AT')\" -eq 1 ]"
check "defer: progress lines count deferred steps" grep -qF 'step done: S004 [stka] — 3/6 steps (50%), 3 deferred' "$T/stka.log"
check "defer: committed with the owner-queue line" bash -c "git show --stat --format= \"\$(git log --format=%h --grep='^chore(loopster): defer S002\$')\" | grep -q OWNER_QUEUE.md && [ \"\$(grep -c ' · stka S002 · ' loopster/OWNER_QUEUE.md)\" -eq 1 ] && grep -qE '^- [0-9-]{10} · Two does the thing\\. Verify: true · stka S002 · owner: review the deferred step, its diagnosis S002dx and dependents S003 S005 · meanwhile: 2/6 steps of stka completed; the runner moved on\$' loopster/OWNER_QUEUE.md"
check "defer: the program is archived with its record and the queued program runs" bash -c "git log --format=%s | grep -qx 'chore(loopster): archive program stka (deferred: S002 S003 S005)' && grep -q '^### stka — ARCHIVED WITH DEFERRED STEPS — ' \"\$(dirname '$AT')/PROGRESS.md\" && grep -q 'step done: S001 \\[stka2\\]' '$T/stka.log' && [ -z \"\$(git status --short)\" ]"
# B: the worker prints LOOPSTER_STUCK (attempt cap) on a low rung → stuck at once; heals after the diagnosis
stk_prog stkb '- [ ] **S001** {rung:haiku-low} One. Verify: true
'
n0="$(wc -l <loopster/loopster.log)"
LOOPSTER_CLAUDE_BIN="$T/bin/never-claude" FAKE_NEVER=S001 FAKE_HEALS=1 FAKE_MARK=LOOPSTER_STUCK MAX_ITERATIONS=5 loopster/runner.sh >/dev/null 2>&1; rc=$?
tail -n +$((n0 + 1)) loopster/loopster.log >"$T/stkb.log"
check "stuck: LOOPSTER_STUCK inserts S001dx; after it S001 runs on the top rung and finishes (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q 'step S001 stuck (worker printed LOOPSTER_STUCK); inserted S001dx before it' '$T/stkb.log' && [ \"\$(cut -d' ' -f1 '$FAKE_ARGS' | tr '\\n' ' ')\" = 'S001 S001dx S001 ' ] && sed -n 3p '$FAKE_ARGS' | grep -q -- '--model fable --effort high' && grep -q 'step done: S001 \\[stkb\\]' '$T/stkb.log'"
# C: escalation off (models.conf): STALL_LIMIT counted attempts → stuck, never escalated
stk_prog stkc '- [ ] **S001** {rung:haiku-low} One. Verify: true
'
n0="$(wc -l <loopster/loopster.log)"
sed -i.bak 's/^LOOPSTER_ESCALATE=1/LOOPSTER_ESCALATE=0/' loopster/models.conf && rm -f loopster/models.conf.bak
LOOPSTER_CLAUDE_BIN="$T/bin/never-claude" FAKE_NEVER=S001 FAKE_HEALS=1 STALL_LIMIT=2 MAX_ITERATIONS=6 loopster/runner.sh >/dev/null 2>&1; rc=$?
git checkout -q -- loopster/models.conf; tail -n +$((n0 + 1)) loopster/loopster.log >"$T/stkc.log"
check "stuck: escalation off → stuck after STALL_LIMIT attempts (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -qE 'step S001 stuck \\(2 attempts (without progress|and escalation is off)\\); inserted S001dx' '$T/stkc.log' && [ \"\$(cut -d' ' -f1 '$FAKE_ARGS' | tr '\\n' ' ')\" = 'S001 S001 S001dx S001 ' ] && sed -n 2p '$FAKE_ARGS' | grep -q -- '--model haiku --effort low'"
# D: more than 8 WAITING outcomes (runner-side backstop for the worker's cap) → stuck
stk_prog stkd '- [ ] **S001** {rung:haiku-low} One. Verify: true
'
n0="$(wc -l <loopster/loopster.log)"
LOOPSTER_CLAUDE_BIN="$T/bin/never-claude" FAKE_NEVER=S001 FAKE_HEALS=1 FAKE_WAITING=1 MAX_ITERATIONS=12 loopster/runner.sh >/dev/null 2>&1; rc=$?
tail -n +$((n0 + 1)) loopster/loopster.log >"$T/stkd.log"
check "stuck: more than 8 WAITING outcomes → stuck, never escalated (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q 'step S001 stuck (9 WAITING outcomes); inserted S001dx' '$T/stkd.log' && [ \"\$(grep -c '^S001 ' '$FAKE_ARGS')\" -eq 10 ] && sed -n 9p '$FAKE_ARGS' | grep -q -- '--model haiku --effort low' && ! grep -q escalates '$T/stkd.log'"
check "stuck: working tree clean after the stuck programs" bash -c "[ -z \"\$(git status --short)\" ]"
printf '# t\n- [x] **S001** a\n- [~] **S002** b\n  - Deferred 2026-01-01: x\n- [ ] **S003** c\n- [x] **S004** d\n' >"$T/prog.md"
check "progress_of counts deferred steps in the total and names them" bash -c ". loopster/lib.sh; [ \"\$(progress_of '$T/prog.md')\" = '2/4 steps (50%), 1 deferred' ] && [ \"\$(unchecked_in '$T/prog.md')\" -eq 1 ]"
printf '# t\n\n## Context loading\n- none\n\n- [~] **S001** a. Verify: true\n- [ ] **S001** b. Verify: true\n' >"$T/dupdef.md"
check "new_program rejects a duplicate id when one copy is deferred" bash -c "loopster/new_program.sh dupdef '$T/dupdef.md' --no-start 2>&1 | grep -q 'duplicate step ids: S001'"
cd "$T/a/app" || exit 1

}

# ==== section status: start.sh --status and status.py facts (3i)
sec_status() {
base_repo
section_env 5
# 3i. kit 3.0: start.sh --status and status.py show the stop flag, autostart, deferred steps, the current
# wait, the owner queue and an interrupted attempt.
newrepo "$T/st/app"; "$KIT/install.sh" "$T/st/app" >/dev/null 2>&1; cd "$T/st/app" || exit 1
export LOOPSTER_CRONTAB_BIN="$T/cronbin/crontab" FAKE_CRONTAB="$T/st-crontab.txt"
printf '<!-- program: st -->\n# Loop tasks — st\n\n## T1\n\n- [x] **S001** a. Verify: true\n- [~] **S002** b. Verify: true\n- [~] **S003** c. Verify: true\n- [ ] **S004** d. Verify: true\n' >loopster/TASKS.md
stat_all() { loopster/start.sh --status >"$T/st.out" 2>&1; python3 loopster/status.py >"$T/stpy.out" 2>&1; python3 loopster/status.py --json >"$T/st.json" 2>&1; }
stat_all
check "--status, idle: flag, autostart, deferred, owner queue; no wait, no interrupted" bash -c "$(declare -f has); has '$T/st.out' 'stop flag: not set' 'autostart: disabled' 'deferred: 2 (S002 S003)' 'owner queue: 0 line(s)' && ! grep -qE '^(waiting|interrupted):' '$T/st.out'"
check "status.py table, idle: the same rows" bash -c "$(declare -f has); has '$T/stpy.out' '| Stop flag | not set |' '| Autostart | disabled |' '| Deferred steps | 2 (S002 S003) |' '| Owner queue | 0 line(s) |' && ! grep -qE '^\| (Waiting|Interrupted) ' '$T/stpy.out'"
check "status.py JSON, idle: the same values" js "d['stop_flag'] is False and d['autostart']=='disabled' and d['deferred_count']==2 and d['deferred_ids']==['S002','S003'] and d['wait'] is None and d['owner_queue_lines']==0 and d['interrupted'] is None"
loopster/autostart.sh enable >/dev/null 2>&1; loopster/start.sh --stop >/dev/null
printf '# Owner queue\nItems.\n- one\n- two\n' >loopster/OWNER_QUEUE.md
mkdir -p loopster/.state; printf 'program=st\nstep=S004\nrung=opus-medium\nbase_rung=opus-medium\nattempt=1\nresumed=0\nstarted=%s\n' "$(date +%s)" >loopster/.state/current
printf '[2026-01-01 00:00:00 UTC] account usage limit reached; waiting 5 min (until 00:05 UTC), then retrying step S004 (wait 1).\n' >>loopster/loopster.log
stat_all
check "--status, stopped mid-step: flag set, autostart enabled, queue count, interrupted, no current/wait" bash -c "$(declare -f has); has '$T/st.out' 'stop flag: set' 'autostart: enabled' 'owner queue: 2 line(s)' 'interrupted: S004 (resumes on the next start)' && ! grep -qE '^(waiting|current):' '$T/st.out'"
check "status.py, stopped mid-step: interrupted, no running step, no wait" bash -c "$(declare -f has); has '$T/stpy.out' '| Stop flag | set |' '| Autostart | enabled |' '| Owner queue | 2 line(s) |' '| Interrupted | S004 (resumes on the next start) |' && grep -q '^No step is running' '$T/stpy.out'"
check "status.py JSON, stopped mid-step" js "d['stop_flag'] is True and d['autostart']=='enabled' and d['interrupted']=='S004' and d['current'] is None and d['wait'] is None and d['owner_queue_lines']==2"
rm -f loopster/.state/current "$(git rev-parse --absolute-git-dir)/loop-stop"
(exec 9>loopster/.lock; flock 9; exec sleep 600) & hold=$!; sleep 1  # killed below; 60 s ran out on a busy machine
stat_all
check "--status shows a usage-limit wait" has "$T/st.out" 'waiting: usage limit until 00:05 UTC'
check "status.py shows a usage-limit wait" bash -c "grep -qxF '| Waiting | usage limit until 00:05 UTC |' '$T/stpy.out' && grep -q 'runner waiting: usage limit until 00:05 UTC' '$T/stpy.out'"
printf '[2026-01-01 00:06:00 UTC] --- iteration 2: S004\n[2026-01-01 00:07:00 UTC] environment fault (api: API Error (500) waiting 9 min (until never)); waiting 1 min (until 00:08 UTC), then retrying step S004 on opus-medium (wait 1).\n' >>loopster/loopster.log
stat_all
check "--status shows an environment-fault wait with its kind" has "$T/st.out" 'waiting: environment fault (api) until 00:08 UTC'
# kit 3.7: waiting_until is an epoch from .state/wait (dashboard.at(), app.js); a log-only wait has none
check "status.py JSON: environment-fault wait" js "d['wait']=='environment fault (api) until 00:08 UTC' and d['waiting_until'] is None and d['controls']['wait'] is None"
printf '[2026-01-01 00:09:00 UTC] --- iteration 3: S004\n' >>loopster/loopster.log
stat_all
check "a wait is gone once the next iteration starts" bash -c "! grep -q '^waiting:' '$T/st.out' && ! grep -q '^| Waiting ' '$T/stpy.out'"
# kit 3.1 turn budget status (S002d): the budget line, continue <k>/<max> on the current step, worker contract
check "--status prints the default turn budget" grep -qxF 'turn budget: 50 turns (max 4 continues)' "$T/st.out"
printf 'program=st\nstep=S004\nrung=opus-medium\nbase_rung=opus-medium\nattempt=1\nresumed=0\nstarted=%s\n' "$(date +%s)" >loopster/.state/current
echo 'st S004 0 - 0 0 0' >loopster/.state/attempts
stat_all
check "status.py current step without continues says nothing about them" bash -c "grep -q '^| S004 .*attempt 1 |' '$T/stpy.out' && ! grep -q 'continue [0-9]' '$T/stpy.out'"
echo 'st S004 0 - 0 0 2' >loopster/.state/attempts
stat_all
check "status.py current step shows continue 2/4" bash -c "grep -q '^| S004 .*attempt 1, continue 2/4 |' '$T/stpy.out'"
check "status.py JSON: current continues and max" js "d['current']['continues']==2 and d['current']['max_continues']==4"
cp loopster/models.conf "$T/st-models.bak"
printf 'LOOPSTER_TURN_BUDGET=30\nLOOPSTER_MAX_CONTINUES=6   # more\n' >>loopster/models.conf
stat_all
check "--status and status.py take budget and max continues from loopster/models.conf" bash -c "grep -qxF 'turn budget: 30 turns (max 6 continues)' '$T/st.out' && grep -q 'continue 2/6 |' '$T/stpy.out'"
echo 'LOOPSTER_TURN_BUDGET=0' >>loopster/models.conf
stat_all
check "--status prints turn budget: off for budget 0" grep -qxF 'turn budget: off' "$T/st.out"
cp "$T/st-models.bak" loopster/models.conf; rm -f loopster/.state/current loopster/.state/attempts
stat_all
# kit 3.1 lean worker status (S002e)
check "--status prints lean worker: off by default" grep -qxF 'lean worker: off' "$T/st.out"
LOOPSTER_WORKER_LEAN=1 LOOPSTER_WORKER_CLAUDEAI=0 LOOPSTER_WORKER_MEMORY=0 LOOPSTER_WORKER_HOOKS=0 LOOPSTER_WORKER_PLUGINS_DROP="caveman x" loopster/start.sh --status >"$T/st-lean.out" 2>&1
check "--status prints lean worker: on (…) and the plugin-hooks-kept line" bash -c "grep -qxF 'lean worker: on (mcp: none; claude.ai: off; memory: off; hooks: off; plugins dropped: caveman x)' '$T/st-lean.out' && grep -qxF 'plugin hooks: kept (the turn budget needs hooks); drop the plugin with LOOPSTER_WORKER_PLUGINS_DROP to remove its hook' '$T/st-lean.out'"
LOOPSTER_WORKER_LEAN=1 LOOPSTER_TURN_BUDGET=0 LOOPSTER_WORKER_HOOKS=0 loopster/start.sh --status >"$T/st-lean.out" 2>&1
check "--status: lean defaults, no plugin-hooks line when the budget is off" bash -c "grep -qxF 'lean worker: on (mcp: none; claude.ai: on; memory: on; hooks: off; plugins dropped: none)' '$T/st-lean.out' && ! grep -q '^plugin hooks:' '$T/st-lean.out'"
# 4.2 S015: the controls overlay wins in --status, as in the runner (lean worker set through controls)
python3 -B loopster/controls.py --loop-dir loopster set LOOPSTER_WORKER_LEAN 1 >/dev/null 2>&1
loopster/start.sh --status >"$T/st-lean-ov.out" 2>&1
python3 -B loopster/controls.py --loop-dir loopster unset LOOPSTER_WORKER_LEAN >/dev/null 2>&1
check "--status reads lean worker from the controls overlay" grep -q '^lean worker: on (' "$T/st-lean-ov.out"
# kit 3.1 rung trial status (S002n)
check "--status prints rung trial: off by default" grep -qxF 'rung trial: off' "$T/st.out"
cp loopster/models.conf "$T/st-trial.bak"; echo 'LOOPSTER_RUNG_TRIAL=alternate' >>loopster/models.conf
printf 'st S001 shifted opus-high\nst S002 control opus-high\nst S003 pinned opus-high\nst S004 shifted opus-medium\n' >loopster/.state/trial
loopster/start.sh --status >"$T/st-trial.out" 2>&1
check "--status prints rung trial: <mode> (floor; shifted, control so far)" grep -qxF 'rung trial: alternate (floor sonnet-medium; 2 shifted, 1 control so far)' "$T/st-trial.out"
cp "$T/st-trial.bak" loopster/models.conf; rm -f loopster/.state/trial
check "PROMPT.md has the Turn budget handoff contract" bash -c "grep -qxF '## Turn budget handoff' '$KIT/PROMPT.md' && grep -qF 'STEP_CONTINUE <step id>' '$KIT/PROMPT.md' && grep -qF 'do not count toward the attempt cap' '$KIT/PROMPT.md'"
check "PROGRESS.template.md lists CONTINUE" grep -q '^### <step id> — <.*CONTINUE.*>' "$KIT/PROGRESS.template.md"
kill "$hold" 2>/dev/null; wait "$hold" 2>/dev/null
printf 'LOOPSTER_OWNER_QUEUE="docs/queue.md"\n' >>loopster/models.conf; mkdir -p docs; printf '# q\n- a\n- b\n- c\n' >docs/queue.md
for o in env_fault no_progress; do echo '{"program":"st","step":"S004","rung":"opus-medium","base_rung":"sonnet-high","outcome":"'$o'","secs":10}' >>loopster/metrics.jsonl; done
stat_all
check "owner queue path comes from loopster/models.conf" bash -c "grep -qxF 'owner queue: 3 line(s)' '$T/st.out' && grep -qxF '| Owner queue | 3 line(s) |' '$T/stpy.out'"
check "env_fault records are not attempts, retries or escalations" js "d['rungs']['opus-medium']['attempts']==1 and d['retries']==1 and d['escalations']==1"
cd "$T/a/app" || exit 1

}

# ==== section markers: runner-commit marker, tick detection (3j, 3k, 3k2)
sec_markers() {
base_repo
section_env 6
# 3j. kit 3.0: runner-commit marker. The runner writes loopster/.state/runner-commit before its own edits
# (archive, install, diagnose, defer) and deletes it after the commit; a leftover marker at start means
# it died in between: the start commits exactly the marker's paths. Loop files are never committed
# without a marker (an uncommitted tick of a killed worker stays uncommitted).
newrepo "$T/m/app"; "$KIT/install.sh" "$T/m/app" >/dev/null 2>&1; cd "$T/m/app" || exit 1
sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md
program rcm; loopster/new_program.sh rcm "$T/rcm.md" --no-start >/dev/null
echo "owner's work in progress" >>f; cp f "$T/mf.before"
SFm="$(git rev-parse --absolute-git-dir)/loop-stop"
# A: the runner deferred S001 (TASKS edit + new owner-queue file) and died before its commit
sed -i.bak 's/^- \[ \] \*\*S001\*\*/- [~] **S001**/' loopster/TASKS.md && rm -f loopster/TASKS.md.bak
printf '# Owner queue\n\n- 2026-01-01 · one · rcm S001 · owner: review · meanwhile: none\n' >loopster/OWNER_QUEUE.md
printf 'msg=chore(loopster): defer S001\npath=loopster/TASKS.md\npath=loopster/OWNER_QUEUE.md\n' >loopster/.state/runner-commit
h0="$(git rev-parse HEAD)"; touch "$SFm"; n0="$(wc -l <loopster/loopster.log)"
loopster/runner.sh >/dev/null 2>&1; rc=$?
check "runner-commit marker: the next start commits the marker's paths with that message (rc=$rc)" bash -c "[ $rc -eq 7 ] && [ \"\$(git log --format=%s $h0..HEAD)\" = 'chore(loopster): complete interrupted runner commit (chore(loopster): defer S001)' ] && tail -n +$((n0 + 1)) loopster/loopster.log | grep -q 'completed an interrupted runner commit'"
check "runner-commit marker: exactly TASKS.md and the owner queue, nothing else" bash -c "[ \"\$(git show --name-only --format= HEAD | sort | tr '\n' ' ')\" = 'loopster/OWNER_QUEUE.md loopster/TASKS.md ' ] && git diff --quiet HEAD -- loopster/TASKS.md loopster/OWNER_QUEUE.md"
check "runner-commit marker: deleted after the commit" test ! -e loopster/.state/runner-commit
check "runner-commit marker: a dirty foreign file stays dirty, unstaged" bash -c "cmp -s f '$T/mf.before' && git diff --cached --quiet -- f && ! git diff --quiet -- f"
# B: no marker: a dirty loopster/TASKS.md (e.g. a killed worker's uncommitted edit) is not committed by the runner
sed -i.bak 's/^- \[ \] \*\*S002\*\*/- [~] **S002**/' loopster/TASKS.md && rm -f loopster/TASKS.md.bak
h0="$(git rev-parse HEAD)"; loopster/runner.sh >/dev/null 2>&1; rc=$?
check "no marker: dirty loopster/TASKS.md is not committed by the runner (rc=$rc)" bash -c "[ $rc -eq 7 ] && [ \"\$(git rev-parse HEAD)\" = '$h0' ] && ! git diff --quiet -- loopster/TASKS.md"
sed -i.bak 's/^- \[~\] \*\*S002\*\*/- [ ] **S002**/' loopster/TASKS.md && rm -f loopster/TASKS.md.bak
# C: a marker whose commit already happened (runner died before deleting it): nothing to commit, marker dropped
printf 'msg=chore(loopster): diagnose S002\npath=loopster/TASKS.md\n' >loopster/.state/runner-commit
h0="$(git rev-parse HEAD)"; n0="$(wc -l <loopster/loopster.log)"; loopster/runner.sh >/dev/null 2>&1; rc=$?
check "runner-commit marker with nothing left to commit: no commit, marker dropped (rc=$rc)" bash -c "[ $rc -eq 7 ] && [ \"\$(git rev-parse HEAD)\" = '$h0' ] && [ ! -e loopster/.state/runner-commit ] && tail -n +$((n0 + 1)) loopster/loopster.log | grep -q 'nothing left to commit'"
# D: a normal run: the runner's own commits (archive) leave no marker behind
rm -f "$SFm"; loopster/runner.sh >/dev/null 2>&1; rc=$?
check "normal run: program archived, no runner-commit marker left (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q 'archived program rcm' loopster/loopster.log && [ ! -e loopster/.state/runner-commit ] && [ \"\$(git status --short | grep -v '^ M f\$')\" = '' ]"

# 3k. kit 3.0: a step is done when its own line is ticked, whatever the unchecked count: a step that
# ticks itself and inserts steps (expansion, review follow-ups) is done, not a handoff.
cat >"$T/bin/insert-claude" <<'EOF2'
#!/usr/bin/env bash
id="$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')"; echo "$id" >>"$FAKE_ARGS"
if [ "$id" = S002 ]; then
  awk '/^- \[ \] \*\*S002\*\*/ { sub(/^- \[ \]/, "- [x]"); print; print "- [ ] **S002a** inserted a. Verify: true"; print "- [ ] **S002b** inserted b. Verify: true"; next } {print}' loopster/TASKS.md >loopster/TASKS.md.t
else
  awk -v id="$id" 'index($0, "- [ ] **" id "**") == 1 { sub(/^- \[ \]/, "- [x]") } {print}' loopster/TASKS.md >loopster/TASKS.md.t
fi
mv loopster/TASKS.md.t loopster/TASKS.md && git add loopster/TASKS.md && git commit -qm "step $id" -- loopster/TASKS.md
if grep -q '^- \[ \]' loopster/TASKS.md; then echo "STEP_DONE $id"; else echo ALL_TASKS_COMPLETE; fi
EOF2
chmod +x "$T/bin/insert-claude"
newrepo "$T/ins/app"; "$KIT/install.sh" "$T/ins/app" >/dev/null 2>&1; cd "$T/ins/app" || exit 1
sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md
printf '# Loop tasks — ins\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S002** {rung:opus-high} expand. Verify: true\n' >"$T/ins.md"
loopster/new_program.sh ins "$T/ins.md" --no-start >/dev/null; : >"$FAKE_ARGS"
LOOPSTER_CLAUDE_BIN="$T/bin/insert-claude" loopster/runner.sh >/dev/null 2>&1; rc=$?
check "tick + inserted steps: step done: S002, no escalation, no stall line, S002a runs next (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q 'step done: S002 \\[ins\\]' loopster/loopster.log && ! grep -q 'escalates' loopster/loopster.log && ! grep -q 'no progress this iteration' loopster/loopster.log && [ \"\$(tr '\\n' ' ' <'$FAKE_ARGS')\" = 'S002 S002a S002b ' ]"
check "tick + inserted steps: metrics outcome done for S002, no handoff" python3 -c "
import json,glob; r=[json.loads(l) for l in open(glob.glob('loopster/archive/*-ins/metrics.jsonl')[0])]
s=[x['outcome'] for x in r if x['step']=='S002']; assert s==['done'], s"
# 3k2. a committed tick in a TASKS.md larger than the pipe buffer is committed (pipefail + grep -q once
# made `git show | grep -q` fail there, so every finished step of a large program was un-ticked).
newrepo "$T/big/app"; "$KIT/install.sh" "$T/big/app" >/dev/null 2>&1; cd "$T/big/app" || exit 1
sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md
{ printf '# Loop tasks — big\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:opus-high} first. Verify: true\n'
  for i in $(seq 1 4000); do printf '  - Note %04d: padding so that git show writes far more than one pipe buffer after the S001 line.\n' "$i"; done
  printf -- '- [ ] **S005** {rung:opus-high} second. Verify: true\n'; } >"$T/big.md"
loopster/new_program.sh big "$T/big.md" --no-start >/dev/null; : >"$FAKE_ARGS"
LOOPSTER_CLAUDE_BIN="$T/bin/insert-claude" loopster/runner.sh >/dev/null 2>&1; rc=$?
check "large TASKS.md: committed ticks are committed (no un-tick, no escalation), both steps done once (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \$(wc -c <'$T/big.md') -gt 200000 ] && ! grep -q 'un-ticked' loopster/loopster.log && ! grep -q 'escalates' loopster/loopster.log && grep -q 'step done: S001 \\[big\\]' loopster/loopster.log && grep -q 'step done: S005 \\[big\\]' loopster/loopster.log && [ \"\$(tr '\\n' ' ' <'$FAKE_ARGS')\" = 'S001 S005 ' ]"
cd "$T/a/app" || exit 1

}

# ==== section status-data: status data, Markdown table, step names (3l-3o)
sec_status_data() {
base_repo
section_env 6
# 3l. kit 3.0 status data (S018): per-rung done/remaining, done_steps rows, the current step's live tokens and
# projection, summary wording; every number checked against a hand computation on a fixture.
SX="$T/sx/loopster"; mkdir -p "$SX/.state"; cp "$KIT/status.py" "$KIT/metrics.py" "$KIT/os_compat.py" "$KIT/lib.sh" "$SX/"
printf 'LOOPSTER_LADDER="haiku-low sonnet-high opus-high"\nLOOPSTER_DEFAULT_RUNG="sonnet-high"\n' >"$SX/models.conf"
cat >"$SX/TASKS.md" <<'EOF'
<!-- program: fx -->
# Loop tasks — fx

## Context loading
- none

## T1 — Alpha

- [x] **S001** {rung:haiku-low est:10m tok:1M} First step title. More text. Verify: true
- [x] **S002** {rung:sonnet-high est:20m tok:2M} Second step whose title is clearly longer than seventy characters and must never be cut. Verify: true
- [~] **S003** {rung:opus-high est:30m tok:3M} Deferred one. Verify: true

## T2 — Beta

- [ ] **S004** {rung:opus-high est:40m tok:4M} Current step. Verify: true
- [ ] **S005** {est:5m tok:500k} Untagged rung. Verify: true
EOF
cat >"$SX/metrics.jsonl" <<'EOF'
{"program":"fx","step":"S001","attempt":1,"rung":"haiku-low","base_rung":"haiku-low","outcome":"done","secs":300,"est_secs":600,"est_tokens":1000000,"tokens_total":500000,"cost_usd":1.0}
{"program":"fx","step":"S002","attempt":1,"rung":"sonnet-high","base_rung":"sonnet-high","outcome":"no_progress","secs":600,"est_secs":1200,"est_tokens":2000000,"tokens_total":1000000,"cost_usd":2.0}
{"program":"fx","step":"S002","attempt":2,"rung":"opus-high","base_rung":"sonnet-high","outcome":"limit","secs":0,"est_secs":1200,"est_tokens":2000000,"tokens_total":null,"cost_usd":null}
{"program":"fx","step":"S002","attempt":2,"rung":"opus-high","base_rung":"sonnet-high","outcome":"done","secs":1200,"est_secs":1200,"est_tokens":2000000,"tokens_total":2000000,"cost_usd":6.0}
{"program":"fx","step":"S003","attempt":1,"rung":"opus-high","base_rung":"opus-high","outcome":"no_progress","secs":900,"est_secs":1800,"est_tokens":3000000,"tokens_total":1500000,"cost_usd":3.0}
{"program":"fx","step":"S004","attempt":1,"rung":"opus-high","base_rung":"opus-high","outcome":"handoff","secs":600,"est_secs":2400,"est_tokens":4000000,"tokens_total":1000000,"cost_usd":2.0}
{"program":"other","step":"S001","attempt":1,"rung":"opus-high","base_rung":"opus-high","outcome":"done","secs":99,"tokens_total":99,"cost_usd":9.0}
EOF
# raw stream of the running attempt: msg a streamed twice (last usage wins), msg b once → 1150 + 250 = 1400
cat >"$SX/raw.out" <<'EOF'
{"type":"system","subtype":"init","session_id":"s"}
{"type":"assistant","message":{"id":"a","model":"m-main","usage":{"input_tokens":100,"output_tokens":10}}}
{"type":"assistant","message":{"id":"a","model":"m-main","usage":{"input_tokens":100,"output_tokens":50,"cache_read_input_tokens":1000}}}
{"type":"assistant","message":{"id":"b","model":"m-sub","usage":{"input_tokens":200,"output_tokens":20,"cache_creation_input_tokens":30}}}
EOF
cat >"$T/sx/unit.py" <<'EOF'
import json, sys
sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[1])
import status as S
NOW = 1_800_000_000
S.time.time = lambda: NOW
S.runner_active = lambda *a: True
S.status_facts = lambda *a: {}
open(sys.argv[1] + "/.state/current", "w").write(
    "program=fx\nstep=S004\nrung=opus-xhigh\nbase_rung=opus-high\nattempt=2\nresumed=0\nstarted=%d\nout=%s/raw.out\nworker_pid=1\n" % (NOW - 600, sys.argv[1]))
which = sys.argv[2]
if which == "no_out":
    import os; os.remove(sys.argv[1] + "/raw.out")
d = json.loads(json.dumps(S.compute(), default=str))
ap = lambda a, b: abs(a - b) < 1e-6
if which == "rungs":
    r = d["rungs"]
    assert list(r) == ["haiku-low", "sonnet-high", "opus-high"], list(r)
    h, s, o = r["haiku-low"], r["sonnet-high"], r["opus-high"]
    assert (h["attempts"], h["done"], h["secs"], h["tokens"]) == (1, 1, 300, 500000), h
    assert (s["attempts"], s["done"], s["secs"], s["tokens"]) == (1, 0, 600, 1000000), s
    assert (o["attempts"], o["done"], o["secs"], o["tokens"]) == (3, 1, 2700, 4500000), o
    assert ap(h["cost"], 1.0) and ap(s["cost"], 2.0) and ap(o["cost"], 11.0)
    assert ap(h["pct_tokens"], 500000 / 6e6) and ap(s["pct_tokens"], 1 / 6) and ap(o["pct_tokens"], 0.75)
    assert ap(h["pct_cost"], 1 / 14) and ap(s["pct_cost"], 2 / 14) and ap(o["pct_cost"], 11 / 14)
    assert d["tokens_all"] == 6000000 and ap(d["cost_all"], 14.0)
    hr, sr, orr = h["remaining"], s["remaining"], o["remaining"]
    assert (hr["steps"], hr["expected_secs"], hr["expected_tokens"], hr["pct_tokens"]) == (0, 0, 0, 0), hr
    assert (sr["steps"], sr["expected_secs"], sr["expected_tokens"]) == (1, 300, 500000) and ap(sr["pct_tokens"], 0.5 / 4.5), sr
    assert (orr["steps"], orr["expected_secs"], orr["expected_tokens"]) == (1, 2400, 4000000) and ap(orr["pct_tokens"], 4 / 4.5), orr
elif which == "done_steps":
    rows = d["done_steps"]
    assert [x["id"] for x in rows] == ["S001", "S002", "S003"], rows
    a, b, c = rows
    assert a["topic"] == "T1 — Alpha" and a["title"] == "First step title" and a["rung"] == "haiku-low" and a["rungs_tried"] == ["haiku-low"], a
    assert (a["attempts"], a["secs"], a["est_secs"], a["tokens"], a["est_tokens"], a["outcome"]) == (1, 300, 600, 500000, 1000000, "done"), a
    assert ap(a["pace"], 2.0) and ap(a["token_ratio"], 0.5) and ap(a["cost"], 1.0), a
    assert b["title"] == "Second step whose title is clearly longer than seventy characters and must never be cut", b["title"]
    assert b["rung"] == "opus-high" and b["rungs_tried"] == ["sonnet-high", "opus-high"], b
    assert (b["attempts"], b["secs"], b["est_secs"], b["tokens"], b["est_tokens"], b["outcome"]) == (2, 1800, 1200, 3000000, 2000000, "done"), b
    assert ap(b["pace"], 1200 / 1800) and ap(b["token_ratio"], 1.5) and ap(b["cost"], 8.0), b
    assert c["outcome"] == "deferred" and c["rung"] == "opus-high" and c["rungs_tried"] == ["opus-high"], c
    assert (c["attempts"], c["secs"], c["est_secs"], c["tokens"]) == (1, 900, 1800, 1500000) and ap(c["pace"], 2.0) and ap(c["token_ratio"], 0.5), c
elif which == "current":
    c = d["current"]
    assert c["id"] == "S004" and c["section"] == "T2 — Beta" and c["topic"] == "T2 — Beta" and c["full_title"] == "Current step", c
    assert c["attempt"] == "2" and c["rungs_tried"] == ["opus-high", "opus-xhigh"] and c["elapsed"] == 600, c
    assert c["tokens_so_far"] == 1400 and c["models_so_far"] == ["m-main", "m-sub"] and ap(c["pct_expected_tokens"], 1400 / 4e6), c
    pace = 1800 / 2100; ratio = 3.5e6 / 3e6
    assert ap(c["projected_secs"], 2400 / pace) and ap(c["projected_tokens"], 4e6 * ratio), c
    assert c["projected_end"] == NOW - 600 + 2800 and c["projected_rest_secs"] == 2200, c
elif which == "summary":
    assert ap(d["pace"], 1800 / 2100) and ap(d["token_ratio"], 3.5e6 / 3e6), d
    assert ap(d["pace_pct"], (1800 / 2100 - 1) * 100) and ap(d["tokens_pct"], (3.5 / 3 - 1) * 100), d
    assert d["pace_text"] == "0.86x (14% slower than expected)", d["pace_text"]
    assert d["tokens_text"] == "117% of expected (17% over expected)", d["tokens_text"]
    assert d["deferred_count"] == 1 and d["deferred_ids"] == ["S003"] and d["steps_done"] == 2, d
    for k in ("program", "steps_total", "progress_steps", "progress_time", "done_tokens", "retries", "escalations", "remaining_steps", "remaining_by_rung", "next_steps", "current"):
        assert k in d, k
elif which == "counts":
    # S021: a limit wait, an env-fault wait and a Fable fallback resume are not escalations; a finished
    # orphan counts as done; env-fault waits are counted; a bad value in a record or state file never fails
    orig = S.lm.load_records
    extra = [{"program": "fx", "step": "S004", "attempt": 2, "rung": "fable-xhigh", "base_rung": "fable-xhigh", "outcome": "limit_fable", "secs": 60},
             {"program": "fx", "step": "S004", "attempt": 2, "rung": "opus-xhigh", "base_rung": "fable-xhigh", "resumed": "1", "outcome": "handoff", "secs": 60},
             {"program": "fx", "step": "S004", "attempt": 2, "rung": "opus-high", "base_rung": "opus-high", "outcome": "env_fault", "secs": 5},
             {"program": "fx", "step": "S004", "attempt": 2, "rung": "opus-high", "base_rung": "opus-high", "outcome": "env_fault", "secs": "x", "tokens_total": "x", "cost_usd": "x"}]
    def lr(paths, kinds=False):
        rs = [dict(r, outcome="done_orphan") if r.get("step") == "S001" and r.get("program") == "fx" else r for r in orig(paths, kinds)]
        return rs + extra if rs else rs
    S.lm.load_records = lr
    d = S.compute()
    assert d["escalations"] == 1 and d["fable_fallbacks"] == 1 and d["env_faults"] == 2 and d["retries"] == 4, d
    assert d["rungs"]["haiku-low"]["done"] == 1 and d["done_steps"][0]["rung"] == "haiku-low", d["rungs"]
    assert "| Environment-fault waits | 2 |" in S.render(d), S.render(d)
    open(sys.argv[1] + "/.state/current", "w").write("program=fx\nstep=S004\nrung=opus-high\nstarted=17000\nout=%s/raw.out\n" % sys.argv[1])
    open(sys.argv[1] + "/.state/current", "a").write("started=garb")
    c = S.compute()["current"]
    assert c["elapsed"] is None and c["projected_end"] is None, c
    S.render(S.compute())
elif which == "no_out":
    # a missing raw file (attempt just ended) gives zero live tokens, never an error
    c = d["current"]
    assert c["tokens_so_far"] == 0 and c["pct_expected_tokens"] == 0, c
EOF
for part in rungs done_steps current summary counts no_out; do
  check "status data (S018): $part matches the hand-computed fixture" python3 "$T/sx/unit.py" "$SX" "$part"
done
check "status data (S018): status.py renders the fixture without error" bash -c "python3 '$SX/status.py' >/dev/null && python3 '$SX/status.py' --json >/dev/null"

# 3m. kit 3.0 status data (S019): `remaining` (left, % of all, projections, finish) and `build` (active +
# queued + archived programs sharing the prefix), on the §3l fixture plus an archive and a queue.
SB="$T/sb/loopster"; mkdir -p "$T/sb"; cp -r "$SX" "$SB"; rm -f "$SB/.state/current"; cp "$KIT/status.py" "$SB/"
# the running attempt's raw stream (§3l's no_out case removed its copy): 1150 + 250 = 1400 tokens so far
cat >"$SB/raw.out" <<'EOF'
{"type":"assistant","message":{"id":"a","model":"m-main","usage":{"input_tokens":100,"output_tokens":50,"cache_read_input_tokens":1000}}}
{"type":"assistant","message":{"id":"b","model":"m-sub","usage":{"input_tokens":200,"output_tokens":20,"cache_creation_input_tokens":30}}}
EOF
mkdir -p "$SB/archive/20261101-1000-fx-a" "$SB/archive/20261101-1100-other-b" "$SB/archive/20261101-1200-fxz" "$SB/queue"
printf '<!-- program: fx-a -->\n# a\n\n## T\n\n- [x] **S001** {rung:haiku-low est:10m tok:1M} A one. Verify: true\n- [x] **S002** {rung:haiku-low est:10m tok:1M} A two. Verify: true\n' >"$SB/archive/20261101-1000-fx-a/TASKS.md"
cat >"$SB/archive/20261101-1000-fx-a/metrics.jsonl" <<'EOF'
{"program":"fx-a","step":"S001","attempt":1,"rung":"haiku-low","base_rung":"haiku-low","outcome":"done","secs":600,"est_secs":600,"est_tokens":1000000,"tokens_total":1000000,"cost_usd":1.0}
{"program":"fx-a","step":"S002","attempt":1,"rung":"haiku-low","base_rung":"haiku-low","outcome":"done","secs":1200,"est_secs":600,"est_tokens":1000000,"tokens_total":1000000,"cost_usd":1.0}
EOF
printf '<!-- program: other-b -->\n# b\n\n## T\n\n- [x] **S001** {rung:haiku-low est:10m tok:1M} B one. Verify: true\n' >"$SB/archive/20261101-1100-other-b/TASKS.md"
# pre-2.0 archive (no metrics) whose slug does not share the prefix "fx-"
printf '<!-- program: fxz -->\n# z\n\n## T\n\n- [x] **S001** {rung:haiku-low est:10m tok:1M} Z one. Verify: true\n' >"$SB/archive/20261101-1200-fxz/TASKS.md"
printf '<!-- program: fx-c -->\n# c\n\n## T\n\n- [ ] **S001** {rung:sonnet-high est:30m tok:2M} C one. Verify: true\n- [ ] **S002** {est:15m tok:1M} C two. Verify: true\n' >"$SB/queue/20261102000000-fx-c.md"
cat >"$T/sb/unit.py" <<'EOF'
import json, sys
sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[1])
import status as S
NOW = 1_800_000_000
S.time.time = lambda: NOW
S.runner_active = lambda *a: True
S.status_facts = lambda *a: {}
open(sys.argv[1] + "/.state/current", "w").write(
    "program=fx\nstep=S004\nrung=opus-xhigh\nbase_rung=opus-high\nattempt=2\nresumed=0\nstarted=%d\nout=%s/raw.out\nworker_pid=1\n" % (NOW - 600, sys.argv[1]))
which = sys.argv[2]
ap = lambda a, b: abs(a - b) < 1e-6
pace, ratio = 1800 / 2100, 3.5e6 / 3e6
if which == "remaining":
    d = json.loads(json.dumps(S.compute(), default=str))
    r = d["remaining"]
    assert r["steps"] == 2 and ap(r["pct_steps"], 2 / 5), r
    # S005 in full (300 s) + the rest of S004 (2400 - 600 elapsed); all expected time 6300 s
    assert r["expected_secs"] == 2100 and ap(r["pct_expected_secs"], 2100 / 6300), r
    assert r["expected_tokens"] == 500000 + 4000000 - 1400 and ap(r["pct_expected_tokens"], 4498600 / 10.5e6), r
    # current: projected 2800 s from its start, 2200 s left; S005 at the pace: 350 s
    assert ap(r["projected_secs"], 2200 + 300 / pace), r
    assert ap(r["projected_tokens"], 500000 * ratio + 4e6 * ratio - 1400), r
    assert r["projected_finish"] == NOW + 2550, r
    assert list(r["by_rung"]) == ["haiku-low", "sonnet-high", "opus-high"], r["by_rung"]
    assert r["by_rung"]["sonnet-high"]["steps"] == 1 and r["by_rung"]["opus-high"]["expected_tokens"] == 4000000, r["by_rung"]
    assert ap(d["remaining_projected_secs"], r["projected_secs"]) and d["eta_busy"] == r["projected_finish"], d
elif which == "remaining_idle":
    S.runner_active = lambda *a: False
    r = S.compute()["remaining"]
    assert r["expected_secs"] == 2700 and r["expected_tokens"] == 4500000, r
    assert ap(r["projected_secs"], 2700 / pace) and ap(r["projected_tokens"], 4.5e6 * ratio), r
    assert r["projected_finish"] == NOW + int(round(2700 / pace)), r
elif which == "build":
    b = json.loads(json.dumps(S.compute(build="fx-"), default=str))["build"]
    assert b["prefix"] == "fx-", b
    assert [(p["slug"], p["state"]) for p in b["programs"]] == [("fx-a", "done"), ("fx", "active"), ("fx-c", "queued")], b["programs"]
    assert (b["programs_done"], b["programs_active"], b["programs_queued"], b["programs_total"]) == (1, 1, 1, 3), b
    assert (b["steps_done"], b["steps_total"], b["steps_deferred"]) == (4, 9, 1), b
    assert b["expected_secs_left"] == 2100 + 2700 and b["expected_tokens_left"] == 4498600 + 3000000, b
    bpace, bratio = 3000 / 3900, 5.5e6 / 5e6
    assert ap(b["pace"], bpace) and ap(b["token_ratio"], bratio), b
    assert ap(b["projected_secs_left"], 4800 / bpace) and ap(b["projected_tokens_left"], 7498600 * bratio), b
    assert b["projected_finish"] == NOW + int(round(4800 / bpace)), b
    assert "inserted" in b["note"], b["note"]
elif which == "build_default":
    # "fx" has no "-": no archived program joins; "" turns the archive part off; the queue always counts
    for arg in (None, ""):
        b = S.compute(build=arg)["build"]
        assert [p["slug"] for p in b["programs"]] == ["fx", "fx-c"] and b["programs_total"] == 2, b
    b = S.compute(build="other-")["build"]
    assert [p["slug"] for p in b["programs"]] == ["other-b", "fx", "fx-c"] and b["steps_total"] == 8, b
elif which == "cli":
    import subprocess
    out = subprocess.run([sys.executable, sys.argv[1] + "/status.py", "--json", "--build", "fx-"], capture_output=True, text=True).stdout
    b = json.loads(out)["build"]
    assert b["prefix"] == "fx-" and b["programs_total"] == 3, b
    out = subprocess.run([sys.executable, sys.argv[1] + "/status.py", "--json", "--build", ""], capture_output=True, text=True).stdout
    assert json.loads(out)["build"]["programs_total"] == 2
EOF
for part in remaining remaining_idle build build_default cli; do
  check "status data (S019): $part matches the hand-computed fixture" python3 "$T/sb/unit.py" "$SB" "$part"
done
check "status data (S019): status.py renders the build fixture without error" bash -c "python3 '$SB/status.py' --build fx- >/dev/null && python3 '$SB/status.py' --json --build fx- >/dev/null"
# web dashboard (S002): collect(loop_dir, …) is the dict `status.py --json` prints; `--loop DIR` reads
# another loop (here the kit's own status.py on the fixture). One `now` per collect: the CLI's
# `generated` is passed back, so every time field must match too.
cat >"$T/sb/collect.py" <<'EOF'
import json, subprocess, sys
kit, loop = sys.argv[1], sys.argv[2]
sys.path.insert(0, kit)
import status as S
for args, build in (([], None), (["--build", "fx-"], "fx-"), (["--program", "fx-a"], None)):
    # the loop's own copy only when it has engine/ beside it (without it, it shows the 3.x figures by design)
    import os
    for cmd in ([kit + "/status.py", "--loop", loop], [loop + "/status.py"])[:2 if os.path.isdir(loop + "/engine") else 1]:
        cli = json.loads(subprocess.run([sys.executable] + cmd + ["--json"] + args, capture_output=True, text=True).stdout)
        cli.pop("warnings", None)   # § 6k.2: the CLI's own field (main() adds it; collect() stays cheap for the server)
        cli.pop("capacity_lines", None)   # 4.13, CAPACITY.md § 7.3: the same
        for x in cli.get("done_steps") or ():  # § 6f.1: main() attaches the step reports; collect() does not
            x.pop("report", None)
            x.pop("how", None)
        prog = args[1] if args[:1] == ["--program"] else None
        d = json.loads(json.dumps(S.collect(loop, prog, build, now=cli["generated"]), indent=1, default=str))
        assert d == cli, (cmd, args, [k for k in cli if d.get(k) != cli[k]])
EOF
check "web (S002): collect() on the fixture equals status.py --json and --loop DIR" python3 -B "$T/sb/collect.py" "$KIT" "$SB"

# 3n. kit 3.0 status Markdown (S020): sections in order, every value of the S018/S019 data, every ladder
# rung, the last 15 done steps (--all-steps: all), no title ever cut. Fixture = §3m (archive fx-a, active
# fx, queue fx-c) plus an unused ladder rung.
SM="$T/sm/loopster"; mkdir -p "$T/sm"; cp -r "$SB" "$SM"; cp "$KIT/status.py" "$SM/"
printf 'LOOPSTER_LADDER="haiku-low sonnet-high opus-high fable-high"\nLOOPSTER_DEFAULT_RUNG="sonnet-high"\n' >"$SM/models.conf"
LONG='An extremely long pending title with a | pipe that goes far beyond seventy characters and stays whole'
sed -i.bak "s/Untagged rung/$LONG/" "$SM/TASKS.md" && rm -f "$SM/TASKS.md.bak"
cat >"$T/sm/unit.py" <<'EOF'
import sys
sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[1])
import status as S
NOW = 1_800_000_000
S.time.time = lambda: NOW
S.runner_active = lambda *a: True
S.status_facts = lambda *a: {}
open(sys.argv[1] + "/.state/current", "w").write(
    "program=fx\nstep=S004\nrung=opus-xhigh\nbase_rung=opus-high\nattempt=2\nresumed=0\nstarted=%d\nout=%s/raw.out\nworker_pid=1\n" % (NOW - 600, sys.argv[1]))
which = sys.argv[2]
text = S.render(S.compute(build="fx-"))
lines = text.splitlines()
def has(*want):
    for w in want:
        assert w in lines, "missing line: %s\n%s" % (w, text)
LONG = "An extremely long pending title with a \\| pipe that goes far beyond seventy characters and stays whole"
HEADS = ["**Build**", "**Done**", "**Done by provider · model · effort**", "**Done steps**", "**Current step**", "**Remaining**",
         "**Remaining by model · effort**", "**Quality**", "**Trial**"]
if which == "sections":
    assert [x for x in lines if x.startswith("**") and x.endswith("**") and not x.startswith("**Loop")] == HEADS, text
    assert lines[-1].startswith("Expected values from: recorded, tag."), lines[-1]
    assert "…" not in text and "Second step whose title is clearly longer than seventy characters and must never be cut" in text, text
    assert LONG.replace("\\|", "|") in text, text
elif which == "done":
    has("| Steps done | 2 / 5 (40.0%) |", "| Progress by expected time | 28.6% (done steps counted at their expected time) |",
        "| Done steps: actual time | 35m |", "| Done steps: expected time | 30m |",
        "| Pace (expected ÷ actual) | 0.86x (14% slower than expected) |", "| Done steps: tokens | 3.5M (cost $9.00) |",
        "| Done steps: expected tokens | 3.0M |", "| Tokens vs expected | 117% of expected (17% over expected) |",
        "| Usage-limit waits | 1 (0s) |", "| Deferred steps | 1 (S003) |",
        "| claude | haiku · low | 1 | 1 | 100.0% | 0.0% | 5m | 500k | 8.3% | $1.00 | 7.1% | – | n/a | n/a | n/a |", "| claude | sonnet · high | 1 | 0 | 0.0% | n/a | 10m | 1.0M | 16.7% | $2.00 | 14.3% | – | n/a | n/a | n/a |",
        "| claude | opus · high | 3 | 1 | 33.3% | 100.0% | 45m | 4.5M | 75.0% | $11.00* | 78.6% | – | n/a | n/a | n/a |", "| claude | fable · high | 0 | 0 | n/a | n/a | 0s | 0 | 0.0% | $0.00 | 0.0% | – | n/a | n/a | n/a |",
        "| S001 | T1 — Alpha | First step title | haiku · low | haiku · low | 1 | 5m | 10m | 2.00x | 500k | n/a | n/a | n/a | 1.0M | 50% | $1.00 | – | — | — | done |",
        "| S002 | T1 — Alpha | Second step whose title is clearly longer than seventy characters and must never be cut | opus · high | sonnet · high, opus · high | 2 | 30m | 20m | 0.67x | 3.0M | n/a | n/a | n/a | 2.0M | 150% | $8.00* | – | — | — | done |",
        "| S003 | T1 — Alpha | Deferred one | opus · high | opus · high | 1 | 15m | 30m | 2.00x | 1.5M | n/a | n/a | n/a | 3.0M | 50% | $3.00 | – | — | — | deferred |")
    assert any(x.startswith("| Retries · escalations · Fable fallbacks | 3 · ") for x in lines), text
elif which == "current":
    started = S.time.strftime("%H:%M UTC", S.time.gmtime(NOW - 600))
    has("| S004 | T2 — Beta | Current step | opus · xhigh (planned opus · high), attempt 2 | %s | 10m | 40m | 25%% | 4.0M |" % started,
        "| 1k | 0.0%% | opus · high, opus · xhigh | m-main, m-sub | 46m | 4.7M | 36m | %s |" % S.utc(NOW + 2200),
        "Earlier attempts at this step: 10m, 1.0M tokens.")
elif which == "remaining":
    has("| 2 | 40.0%% | 35m | 33.3%% | 42m | 4.5M | 42.8%% | 5.2M | %s |" % S.utc(NOW + 2550),
        "| haiku · low | 0 | 0s | 0 | 0.0% |", "| sonnet · high | 1 | 5m | 500k | 11.1% |",
        "| opus · high | 1 | 40m | 4.0M | 88.9% |", "| fable · high | 0 | 0s | 0 | 0.0% |",
        "Next: S005 (sonnet · high, ~5m) " + LONG.replace("\\|", "|"))
elif which == "build":
    has("| Programs: done · active · queued · total | 1 · 1 · 1 · 3 |", "| Steps done | 4 / 9 (44.4%) |",
        "| Steps left · deferred | 4 · 1 |", "| Expected time left | 1h 20m |", "| Projected time left at the build's pace | 1h 44m |",
        "| Build pace (expected ÷ actual) | 0.77x (23% slower than expected) |",
        "| Build tokens vs expected | 110% of expected (10% over expected) |", "| Expected tokens left | 7.5M |",
        "| Projected tokens left | 8.2M |", "| Projected finish | %s |" % S.utc(NOW + 6240),
        "| fx-a | done | 2 / 2 | 0 | 0 | 0s | 0 | n/a |", "| fx | active | 2 / 5 | 2 | 1 | 35m | 4.5M | n/a |",
        "| fx-c | queued | 0 / 2 | 2 | 0 | 45m | 3.0M | n/a |")
    assert "`fx-`" in text and "inserted at run time" in text, text
EOF
for part in sections done current remaining build; do
  check "status Markdown (S020): $part" python3 "$T/sm/unit.py" "$SM" "$part"
done
# one program in the build → no Build section; 20 done steps → the last 15 rows, --all-steps → all 20
SL="$T/sl/loopster"; mkdir -p "$SL"; cp "$KIT/status.py" "$KIT/metrics.py" "$KIT/os_compat.py" "$KIT/lib.sh" "$SL/"
{ printf '<!-- program: long -->\n# l\n\n## T\n\n'; for i in $(seq -w 1 20); do printf -- '- [x] **S0%s** Step %s. Verify: true\n' "$i" "$i"; done; } >"$SL/TASKS.md"
sed -i.bak 's/Step 20\./Step 20 a | b./' "$SL/TASKS.md" && rm -f "$SL/TASKS.md.bak"
python3 "$SL/status.py" >"$T/sl/short.md" 2>&1; python3 "$SL/status.py" --all-steps >"$T/sl/all.md" 2>&1
check "status Markdown (S020): one program, no Build section; every other section" bash -c "! grep -qxF '**Build**' '$T/sl/short.md' && for h in Done 'Done by provider · model · effort' 'Done steps' 'Current step' Remaining 'Remaining by model · effort'; do grep -qxF \"**\$h**\" '$T/sl/short.md' || exit 1; done"
check "status Markdown (S020): done steps show the last 15 rows" bash -c "[ \"\$(grep -c '^| S0[0-9][0-9] |' '$T/sl/short.md')\" -eq 15 ] && ! grep -q '^| S005 |' '$T/sl/short.md' && grep -q '^| S006 |' '$T/sl/short.md' && grep -q 'last 15 of 20' '$T/sl/short.md' && grep -q -- '--all-steps' '$T/sl/short.md'"
check "status Markdown (S020): a | in a title does not split its row" grep -qF '| S020 | T | Step 20 a \| b |' "$T/sl/short.md"
check "status Markdown (S020): --all-steps shows every row" bash -c "[ \"\$(grep -c '^| S0[0-9][0-9] |' '$T/sl/all.md')\" -eq 20 ] && ! grep -q 'last 15 of' '$T/sl/all.md'"
# base context and continues in the tables (S002g): Base ctx = median base_context over non-resumed rows
# (per rung and per step, – when none); the Retries row adds ", <k> continues" when k > 0
SG="$T/sg/loopster"; mkdir -p "$SG"; cp "$KIT/status.py" "$KIT/metrics.py" "$KIT/os_compat.py" "$KIT/lib.sh" "$SG/"
printf '<!-- program: bc -->\n# b\n\n## T\n\n- [x] **S001** One. Verify: true\n- [x] **S002** Two. Verify: true\n- [x] **S003** Three. Verify: true\n- [ ] **S004** Four. Verify: true\n' >"$SG/TASKS.md"
cat >"$SG/metrics.jsonl" <<'EOF'
{"program":"bc","step":"S001","rung":"opus-medium","resumed":"0","outcome":"continue","secs":10,"base_context":100,"continues":0}
{"program":"bc","step":"S001","rung":"opus-medium","resumed":"0","outcome":"continue","secs":10,"base_context":300,"continues":1}
{"program":"bc","step":"S001","rung":"opus-medium","resumed":"0","outcome":"done","secs":10,"base_context":200,"continues":2}
{"program":"bc","step":"S002","rung":"sonnet-high","resumed":"0","outcome":"handoff","secs":10,"base_context":40000,"continues":0}
{"program":"bc","step":"S002","rung":"opus-medium","resumed":"1","outcome":"done","secs":10,"base_context":900000,"continues":0}
{"program":"bc","step":"S003","rung":"haiku-low","resumed":"0","outcome":"done","secs":10}
EOF
python3 "$SG/status.py" >"$T/sg/out.md" 2>&1; python3 "$SG/status.py" --json >"$T/sg/out.json" 2>&1
check "status (S002g): Base ctx column per rung and per step (median of non-resumed rows, – when none)" bash -c "grep -q '^| Provider | Model · effort | .* | Base ctx | Reading | Working | Read % |\$' '$T/sg/out.md' && grep -q '^| claude | opus · medium | .* | 200 | n/a | n/a | n/a |\$' '$T/sg/out.md' && grep -q '^| claude | sonnet · high | .* | 40k | n/a | n/a | n/a |\$' '$T/sg/out.md' && grep -q '^| claude | haiku · low | .* | – | n/a | n/a | n/a |\$' '$T/sg/out.md' && grep -q '^| Step | .* | Base ctx | Tests | Finished | Outcome |\$' '$T/sg/out.md' && grep -q '^| S001 | .* | 200 | [^|]* | [^|]* | done |\$' '$T/sg/out.md' && grep -q '^| S002 | .* | 40k | [^|]* | [^|]* | done |\$' '$T/sg/out.md' && grep -q '^| S003 | .* | – | [^|]* | [^|]* | done |\$' '$T/sg/out.md'"
check "status (S002g): retries row adds ', 2 continues'" grep -qxF '| Retries · escalations · Fable fallbacks | 1 · 0 · 0, 2 continues |' "$T/sg/out.md"
check "status (S002g): --json has base_context_median and continues" python3 -c "
import json; d=json.load(open('$T/sg/out.json')); s={x['id']:x for x in d['done_steps']}
assert d['continues']==2 and d['rungs']['opus-medium']['base_context_median']==200 and d['rungs']['sonnet-high']['base_context_median']==40000 and d['rungs']['haiku-low']['base_context_median'] is None, d['rungs']
assert s['S001']['base_context_median']==200 and s['S001']['continues']==2 and s['S002']['base_context_median']==40000 and s['S002']['continues']==0 and s['S003']['base_context_median'] is None, s"

# 3o. kit 3.0 step names (S022): the text after the tag up to the first ": " (else the first ". "), never
# cut with "…"; the Files:/Verify: trailers are not part of a name. --json keeps the full text and adds name.
SN="$T/sn/loopster"; mkdir -p "$SN/.state"; cp "$KIT/status.py" "$KIT/metrics.py" "$KIT/os_compat.py" "$KIT/lib.sh" "$SN/"
cat >"$SN/TASKS.md" <<'EOF'
<!-- program: names -->
# Loop tasks — names

## T

- [x] **S001** [r1] {rung:haiku-low est:10m tok:1M} Stuck steps, part 1 (requirement 6): insert the diagnose step. Then more. Files: a. Verify: true
- [x] **S002** {rung:haiku-low est:10m tok:1M} A name without any colon that is far longer than seventy characters and must stay whole. The second sentence. Files: a. Verify: true
- [ ] **S003** {rung:haiku-low est:10m tok:1M} `kit/autostart.sh enable|disable|status` per the fixed `key: value` interface: write it. Verify: true
- [ ] **S004** {rung:haiku-low est:10m tok:1M} Record the `{rung:…}` tags. Verify: true
EOF
cat >"$T/sn/unit.py" <<'EOF'
import json, sys
sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[1])
import status as S
S.runner_active = lambda *a: True
S.status_facts = lambda *a: {}
open(sys.argv[1] + "/.state/current", "w").write("program=names\nstep=S003\nrung=haiku-low\nbase_rung=haiku-low\nattempt=1\n")
d = json.loads(json.dumps(S.compute(), default=str))
text = S.render(d)
A = "Stuck steps, part 1 (requirement 6)"
B = "A name without any colon that is far longer than seventy characters and must stay whole"
C = "`kit/autostart.sh enable|disable|status` per the fixed `key: value` interface"
D = "Record the `{rung:…}` tags"
if sys.argv[2] == "json":
    assert [x["name"] for x in d["done_steps"]] == [A, B], d["done_steps"]
    assert d["current"]["name"] == C, d["current"]
    assert [x["name"] for x in d["next_steps"]] == [D], d["next_steps"]
    assert d["done_steps"][0]["title"].startswith(A + ": insert the diagnose step"), d["done_steps"][0]
    assert d["current"]["full_title"].startswith(C + ": write it") and d["next_steps"][0]["full_title"].startswith("Record the"), d
else:
    c = C.replace("|", "\\|")
    for want in ("| S001 | T | %s | " % A, "| S002 | T | %s | " % B, "| S003 | T | %s | " % c):
        assert any(x.startswith(want) for x in text.splitlines()), "missing: %s\n%s" % (want, text)
    assert "Next: S004 (haiku · low, ~10m) " + D in text.splitlines(), text
    assert "insert the diagnose" not in text and "second sentence" not in text.lower() and "write it" not in text, text
EOF
for part in json markdown; do
  check "status step names (S022): $part" python3 "$T/sn/unit.py" "$SN" "$part"
done

}

# ==== section texts: turn budget hook, planner, hygiene and Defect texts, review diff base (3p-3t)
sec_texts() {
base_repo
section_env 6
# 3p. kit 3.1 turn budget hook (S002a): turns = distinct msg_ ids in the transcript; tells once at the budget.
TB="$T/tb"; mkdir -p "$TB"
for i in 1 1 2 3 3 3 4; do printf '{"type":"assistant","message":{"id":"msg_0%s","content":[]}}\n' "$i"; done >"$TB/t.jsonl"
printf '{"session_id":"x","transcript_path":"%s","hook_event_name":"PostToolUse"}' "$TB/t.jsonl" >"$TB/in.json"
tbrun() { LOOPSTER_TURN_BUDGET="$1" LOOPSTER_TURN_STATE="$TB/state" LOOPSTER_STEP_ID="S9x" bash "$KIT/turn_budget.sh" <"${2:-$TB/in.json}"; }
check "turn budget: hook below the budget is silent and writes turns= (4 distinct ids)" bash -c "$(declare -f tbrun); TB='$TB' KIT='$KIT'; rm -f '$TB/state'; out=\$(tbrun 5); rc=\$?; [ \$rc -eq 0 ] && [ -z \"\$out\" ] && grep -qx 'turns=4' '$TB/state' && ! grep -q told '$TB/state'"
check "turn budget: at the budget it tells once (JSON additionalContext, LOOP TURN BUDGET, step id)" bash -c "$(declare -f tbrun); TB='$TB' KIT='$KIT'; rm -f '$TB/state'; out=\$(tbrun 4) && printf '%s' \"\$out\" | python3 -c 'import json,sys; d=json.load(sys.stdin)[\"hookSpecificOutput\"]; assert d[\"hookEventName\"]==\"PostToolUse\"; c=d[\"additionalContext\"]; assert c.startswith(\"LOOP TURN BUDGET: this session has used 4 turns (budget 4).\"), c; assert \"chore(loopster): continue S9x\" in c and \"STEP_CONTINUE S9x\" in c, c' && grep -qx 'told=1' '$TB/state'"
check "turn budget: silent on the second call after telling" bash -c "$(declare -f tbrun); TB='$TB' KIT='$KIT'; out=\$(tbrun 4); [ \$? -eq 0 ] && [ -z \"\$out\" ] && grep -qx 'told=1' '$TB/state' && grep -qx 'turns=4' '$TB/state'"
check "turn budget: budget 0 → exit 0, no output, no state" bash -c "$(declare -f tbrun); TB='$TB' KIT='$KIT'; rm -f '$TB/state'; out=\$(tbrun 0); [ \$? -eq 0 ] && [ -z \"\$out\" ] && [ ! -e '$TB/state' ]"
printf '{"transcript_path":"%s"}' "$TB/missing.jsonl" >"$TB/in2.json"
check "turn budget: missing transcript → exit 0, no output" bash -c "$(declare -f tbrun); TB='$TB' KIT='$KIT'; rm -f '$TB/state'; out=\$(tbrun 1 '$TB/in2.json'); [ \$? -eq 0 ] && [ -z \"\$out\" ]"
check "turn budget: install ships an executable loopster/turn_budget.sh" test -x "$T/a/app/loopster/turn_budget.sh"

# 3q. kit 3.1 planner text (S002i): tags come from status.py --calibration.
check "planner text: TASKS template, RULES template and the program skill name --calibration" bash -c "grep -q -- '--calibration' '$KIT/TASKS.template.md' && grep -q -- '--calibration' '$KIT/RULES.template.md' && grep -q -- '--calibration' '$KIT/../skills/program/SKILL.md'"

# 3r. kit 3.1 context hygiene text (S002j): worker prompt section and planner bullet.
check "hygiene text: PROMPT has the context section after Procedure, RULES template the grep -n anchors bullet" bash -c "[ \"\$(grep -x -A1000 '## Procedure' '$KIT/PROMPT.md' | grep '^## ' | sed -n 2p)\" = '## Keep your context small' ] && grep -q 'grep -n. anchors' '$KIT/RULES.template.md'"

# 3s. kit 3.1 Defect line text (S002k): workers and review steps record Critical/Important findings.
check "Defect line text: PROMPT, RULES template and PROGRESS template" bash -c "for f in PROMPT.md RULES.template.md PROGRESS.template.md; do grep -qF -- '- Defect: <critical|important> in' '$KIT/'\$f || exit 1; done"

# 3t. review diff base (S005): with an archived program the command must start at THIS program's first step.
RD="$T/review-base"; mkdir -p "$RD" && ( cd "$RD" && git init -q && git config user.email t@t && git config user.name t
  for m in 'chore(loopster): start program one' 'feat: a [S001]' 'feat: b [S002]' 'chore(loopster): start program two' 'feat: c [S001]' 'feat: d [S002]'; do
    git commit -q --allow-empty -m "$m"; done ) >/dev/null 2>&1
review_cmd="$(grep -o '`b="$(git log -1[^`]*`' "$KIT/RULES.template.md" | tr -d '`' | sed 's/<first step id>/S001/; s/git diff /echo /')"
check "review diff command starts at the current program's first step, not an archived one's" bash -c "cd '$RD' && [ -n \"\$1\" ] && [ \"\$(eval \"\$1\")\" = \"\$(git log -1 --format=%h --grep='c \\[S001\\]')^ HEAD\" ]" _ "$review_cmd"

}

# ==== section web: web dashboard: unit tests and a real server (3u)
sec_web() {
base_repo
section_env 6
# 3u. kit 3.6 web dashboard (S018): unit tests, then a real server (foreground, free port, --root = a
# fixture platform; never --start/--stop: they own the machine-wide tmux session `loopster-web`). setup.sh
# installs web/ without tests/, and the one-file bootstrap installer has no web/ at all: skip what is absent.
# kit 3.8 (S024): the chart module's JS tests (only with `node`), /charts.js with the CSP header, /api/series.
if [ -d "$KIT/web/tests" ]; then
  # Its output goes to a file; on a failure the failing tests are shown (the check alone hid them, 4.10 S016f2).
  # Without the LOOPSTER_ADOPT=off every section gets (top of this file): test_adopt and test_doctor expect the default.
  if env -u LOOPSTER_ADOPT python3 -B -m unittest discover -s "$KIT/web/tests" >"$T/web-unit.log" 2>&1; then pass "web: unit tests (kit/web/tests)"
  else fail "web: unit tests (kit/web/tests)"; grep -A25 '^ERROR:\|^FAIL:' "$T/web-unit.log" | head -n 80 | sed 's/^/    /'; tail -n 3 "$T/web-unit.log" | sed 's/^/    /'; fi
  if command -v node >/dev/null 2>&1; then
    check "web: JS tests (node --test kit/web/tests)" node --test "$KIT"/web/tests/*.test.mjs
  else
    echo "SKIP  web: JS tests (node not found)"
  fi
fi
if [ -f "$KIT/web/server.py" ]; then
  WR="$T/web/plat"; newrepo "$WR"; "$KIT/install.sh" "$WR" >/dev/null 2>&1
  printf '# Loop tasks — webfx\n\n## Context loading\n- none\n\n## T1 — test\n\n- [ ] **S001** one. Verify: true\n- [ ] **S002** two. Verify: true\n' >"$WR/loopster/TASKS.md"
  mkdir -p "$T/web/state"
  cat >"$T/web/probe.py" <<'PY'
import hashlib, http.client, json, os, subprocess, sys, time
kit, root, state = sys.argv[1:]
root = os.path.realpath(root)


def listing():  # every file and directory of the platform outside .git, files with a content hash
    out = {}
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x != ".git"]
        for x in dirs:
            out[os.path.relpath(os.path.join(d, x), root) + "/"] = ""
        for f in files:
            with open(os.path.join(d, f), "rb") as fh:
                out[os.path.relpath(os.path.join(d, f), root)] = hashlib.sha1(fh.read()).hexdigest()
    return out


def result(name, ok):
    print("%s %s" % ("ok" if ok else "bad", name), flush=True)


def open_(method, path, host=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    c.putrequest(method, path, skip_host=True)
    c.putheader("Host", host or "127.0.0.1:%d" % port)
    c.endheaders()
    return c, c.getresponse()


def status(method, path, host=None):
    c, r = open_(method, path, host)
    body = r.read()
    c.close()
    return r.status, body


def snapshot(r):  # the next `snapshot` event of the stream
    event = None
    while True:
        line = r.readline().decode()
        assert line, "stream closed"
        if line.startswith("event: "):
            event = line[7:].strip()
        elif line.startswith("data: ") and event == "snapshot":
            return json.loads(line[6:])


before = listing()
pid_file = os.path.join(state, "pid")
srv = subprocess.Popen([sys.executable, "-B", os.path.join(kit, "web", "server.py"), "--port", "0",
                        "--root", root, "--pid-file", pid_file], stdout=subprocess.DEVNULL,
                       env=dict(os.environ, LOOPSTER_WEB_STATE=state))
try:
    end, port = time.time() + 30, 0
    while not port:
        assert srv.poll() is None and time.time() < end, "server did not start"
        try:
            with open(pid_file) as f:
                port = int(f.read().split()[1])
        except (OSError, IndexError, ValueError):
            time.sleep(0.1)

    code, body = status("GET", "/api/platforms")
    found = [p for p in json.loads(body) if os.path.realpath(p["root"]) == root] if code == 200 else []
    result("platforms", len(found) == 1)
    result("host", status("GET", "/api/platforms", "evil.example")[0] == 403)
    result("post", status("POST", "/api/platforms")[0] == 405)

    c, r = open_("GET", "/charts.js")
    js = r.read()
    with open(os.path.join(kit, "web", "charts.js"), "rb") as f:
        result("charts", r.status == 200 and js == f.read()
               and "default-src 'self'" in (r.getheader("Content-Security-Policy") or ""))
    c.close()
    code, body = status("GET", "/api/series?p=%s&level=step&key=build&unit=steps" % found[0]["id"])
    d = json.loads(body) if code == 200 else {}
    result("series", d.get("level") == "step" and bool(d.get("series")))

    c, r = open_("GET", "/events?p=%s" % found[0]["id"])
    first = snapshot(r).get("steps_done")
    result("readonly", listing() == before)
    time.sleep(1.5)
    tasks = os.path.join(root, "loopster", "TASKS.md")  # the fixture change: tick S001
    with open(tasks) as f:
        text = f.read()
    with open(tasks, "w") as f:
        f.write(text.replace("- [ ] **S001**", "- [x] **S001**"))
    changed = listing()
    end, new = time.time() + 30, first
    while new != 1 and time.time() < end:
        new = snapshot(r).get("steps_done")
    result("sse", first == 0 and new == 1)
    result("readonly-after", listing() == changed)
    c.close()
finally:
    srv.terminate()
    srv.wait(10)
PY
  timeout 120 python3 -B "$T/web/probe.py" "$KIT" "$WR" "$T/web/state" >"$T/web/probe.out" 2>"$T/web/probe.err"
  webok() { grep -qx "ok $1" "$T/web/probe.out"; }
  check "web: /api/platforms lists the fixture platform" webok platforms
  webok platforms || show "$T/web/probe.out" "$T/web/probe.err"
  check "web: a bad Host header gets 403" webok host
  check "web: POST gets 405" webok post
  check "web: /charts.js is served with the CSP header" webok charts
  check "web: /api/series answers on the fixture platform" webok series
  check "web: a fixture file change arrives as an SSE snapshot" webok sse
  check "web: the server wrote nothing in the fixture platform" bash -c "grep -qx 'ok readonly' '$T/web/probe.out' && grep -qx 'ok readonly-after' '$T/web/probe.out'"
fi

}

# ==== section controls: runner reads the controls, owner holds, model policy, budget guards (3.7a-3.7d)
sec_controls() {
base_repo
section_env 6
export LOOPSTER_PARALLEL=1   # file order on the main tree (4.13: the default is auto)
# 3.7a. kit 3.7 runner reads the controls (S009, CONTROLS § 2.1): before every attempt the runner takes its
# values from `controls.py env` (default < env < models.conf < overlay), so an overlay change made during
# attempt 1 drives attempt 2; an empty overlay decides exactly as a runner without controls.py; owner
# requests are applied and committed by the runner between attempts; without python3 one log line, and
# environment < models.conf as in 3.6.
cat >"$T/bin/ov-claude" <<'EOF'
#!/usr/bin/env bash
echo "ARGS: ${*:3}" >>"$FAKE_ARGS"
echo "budget=${LOOPSTER_TURN_BUDGET-unset}" >>"$FAKE_N.env"
n=$(( $(cat "$FAKE_N" 2>/dev/null || echo 0) + 1 )); echo $n >"$FAKE_N"
if [ $n -eq 1 ] && [ -n "${OV_INCOMPLETE:-}" ]; then echo STEP_INCOMPLETE; exit 0; fi
o="$(FAKE_ARGS=/dev/null "$JSON_CLAUDE" "$@")"
if [ $n -eq 1 ] && [ -n "${OV_HOOK:-}" ]; then bash -c "$OV_HOOK" >>"$FAKE_N.hook" 2>&1; fi
printf '%s\n' "$o"
EOF
chmod +x "$T/bin/ov-claude"
printf '# Loop tasks — ov\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:opus-high} Hard step. Verify: true\n- [ ] **S002** Plain step. Verify: true\n' >"$T/ov.md"
ovrun() { (cd "$1" && rm -f "$T/ov.n" "$T/ov.n.hook" "$T/ov.n.env" && : >"$FAKE_ARGS" && loopster/new_program.sh ov "$T/ov.md" --no-start >/dev/null 2>&1 \
  && env "${@:2}" LOOPSTER_CLAUDE_BIN="$T/bin/ov-claude" JSON_CLAUDE="$T/bin/json-claude" FAKE_N="$T/ov.n" loopster/runner.sh >/dev/null 2>&1); }
# runner decisions: the rung of every attempt and the log without timestamps, digits and controls lines
ovdecisions() { { cat "$FAKE_ARGS"; sed 's/^\[[^]]*\] //' "$1/loopster/loopster.log" | grep -v -e '^controls: ' -e '^machine policy: '; } | sed -E 's/[0-9a-f]{7,40}/H/g; s/[0-9]+/N/g'; }
ovrepo "$T/o1/app"; ovrepo "$T/o2/app"; (cd "$T/o2/app" && git rm -q loopster/controls.py && git commit -qm "no controls")
ovrun "$T/o1/app" OV_INCOMPLETE=1; rc1=$?; ovdecisions "$T/o1/app" >"$T/ov1.dec"
ovrun "$T/o2/app" OV_INCOMPLETE=1; rc2=$?; ovdecisions "$T/o2/app" >"$T/ov2.dec"
check "controls: an empty overlay gives byte-identical runner decisions (rc=$rc1/$rc2)" bash -c "[ $rc1 -eq 0 ] && [ $rc2 -eq 0 ] && grep -q -- '--model opus --effort xhigh' '$T/ov1.dec' && cmp -s '$T/ov1.dec' '$T/ov2.dec'"
check "controls: a platform without controls.py logs it once" bash -c "[ \"\$(grep -c 'controls: loopster/controls.py missing; overlay ignored' '$T/o2/app/loopster/loopster.log')\" -eq 1 ] && ! grep -q 'controls:' '$T/o1/app/loopster/loopster.log'"
check "controls: the runner wrote loopster/.state/env-defaults (catalogue keys of its start environment)" bash -c "grep -qx 'PAUSE_SECONDS=0' '$T/o1/app/loopster/.state/env-defaults' && ! grep -q '^SOFT_LIMIT=' '$T/o1/app/loopster/.state/env-defaults'"
ovrepo "$T/o3/app"
ovrun "$T/o3/app" OV_HOOK="python3 -B loopster/controls.py set LOOPSTER_DEFAULT_RUNG sonnet-high && python3 -B loopster/controls.py set LOOPSTER_TURN_BUDGET 30 && python3 -B loopster/controls.py request note --step S002 --text 'owner hint'"; rc=$?
check "controls: an overlay change during attempt 1 takes effect on attempt 2 (rc=$rc)" bash -c "[ $rc -eq 0 ] && sed -n 1p '$FAKE_ARGS' | grep -q -- '--model opus --effort high' && sed -n 2p '$FAKE_ARGS' | grep -q -- '--model sonnet --effort high'"
check "controls: a worker key from the overlay reaches attempt 2" bash -c "[ \"\$(tr '\\n' ' ' <'$T/ov.n.env')\" = 'budget=50 budget=30 ' ]"
check "controls: a request made during attempt 1 is applied and committed by the runner before attempt 2" bash -c "cd '$T/o3/app' && grep -q 'pending 1' '$T/ov.n.hook' && git log --format=%s | grep -n . | grep -E ':chore\\(loopster\\): owner note via cli\$' | grep -q '^[0-9]*:' && [ \"\$(git log --format=%s | grep -n 'owner note via cli' | cut -d: -f1)\" -gt \"\$(git log --format=%s | grep -n -m1 '^step\$' | cut -d: -f1)\" ] && grep -q 'Note from owner ([0-9-]*): owner hint' loopster/archive/*-ov/TASKS.md && ls loopster/.state/requests/done/*.json && grep -q 'controls: applied 1' loopster/loopster.log && [ -z \"\$(git status --short)\" ]"
ovrepo "$T/o4/app"; (cd "$T/o4/app" && python3 -B loopster/controls.py set LOOPSTER_DEFAULT_RUNG sonnet-high >/dev/null && echo 'LOOPSTER_DEFAULT_RUNG=haiku-low' >>loopster/models.conf && git commit -qm conf -- loopster/models.conf)
mkdir -p "$T/nopy"; IFS=: read -ra ovdirs <<<"$PATH"
for d in "${ovdirs[@]}"; do for f in "$d"/*; do b="${f##*/}"; case "$b" in python*) continue ;; esac; [ -x "$f" ] && [ ! -e "$T/nopy/$b" ] && ln -s "$f" "$T/nopy/$b"; done; done
ovrun "$T/o4/app" PATH="$T/nopy" SOFT_LIMIT=25m; rc=$?
check "controls: without python3 one log line, overlay ignored, environment < models.conf kept (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(grep -c 'controls: python3 missing; overlay ignored' '$T/o4/app/loopster/loopster.log')\" -eq 1 ] && sed -n 2p '$FAKE_ARGS' | grep -q -- '--model haiku --effort low' && grep -q 'soft limit=25m' '$T/o4/app/loopster/loopster.log'"

# 3.7b. owner holds before an attempt (S010, CONTROLS §§ 1.5, 2.2, 2.4): stop after the current program
# (exit 7 once it is archived, the next queued program not installed); pause until a time or until released
# (.state/wait kind hold, one log line, ends early when the hold file changes); run windows in a time zone
# (no new attempt outside them, the running one finishes, an overlay change wakes the wait).
wn() { python3 -B "$T/o1/app/loopster/controls.py" --loop-dir "$T/o1/app/loopster" window-next --tz Etc/GMT-3 --now "$2" --windows "$1" 2>&1; }
wn_ok() { [ "$(wn 'mon 14:00-16:00' 1796040000)" = 0 ] && [ "$(wn 'mon 16:00-17:00' 1796040000)" = 1796043600 ] \
  && [ "$(wn 'sun 22:00-02:00' 1795989600)" = 0 ] && [ "$(wn 'sat,sun 10:00-11:00' 1796040000)" = 1796454000 ] \
  && [ "$(wn 'mon-fri 09:00-24:00' 1796040000)" = 0 ] && [ "$(wn '' 1796040000)" = 0 ] && ! wn 'mon 25:00-26:00' 1796040000 >/dev/null; }
check "holds: window-next reads the grammar in zone Etc/GMT-3 (inside → 0, else the next start; across midnight)" wn_ok
ovrepo "$T/h1/app"; cd "$T/h1/app" || exit 1
program sa1; program sa2; loopster/new_program.sh sa1 "$T/sa1.md" --no-start >/dev/null 2>&1; loopster/new_program.sh sa2 "$T/sa2.md" --no-start >/dev/null 2>&1
mkdir -p loopster/.state; printf 'program=sa1\nby=cli\n' >loopster/.state/owner_stop_after_program
loopster/runner.sh >/dev/null 2>&1; rc=$?
check "holds: stop after program exits 7 once it is archived; the next queued program is not installed (rc=$rc)" bash -c "[ $rc -eq 7 ] && grep -q 'archived program sa1' loopster/loopster.log && grep -q 'stop after program sa1' loopster/loopster.log && ! grep -q 'started program sa2' loopster/loopster.log && ls loopster/queue/*-sa2.md && [ ! -f loopster/TASKS.md ] && [ ! -e loopster/.state/owner_stop_after_program ] && tail -n 1 loopster/loopster.log | grep -q '=== Loopster end ===' && [ -z \"\$(git status --short)\" ]"
ovrepo "$T/h1s/app"; cd "$T/h1s/app" || exit 1
program sa1; program sa2; loopster/new_program.sh sa1 "$T/sa1.md" --no-start >/dev/null 2>&1; loopster/new_program.sh sa2 "$T/sa2.md" --no-start >/dev/null 2>&1
python3 -B loopster/controls.py stop-after-program --stay >/dev/null 2>&1; grep -q '^stay=1$' loopster/.state/owner_stop_after_program; src=$?
H1SF="$(git rev-parse --absolute-git-dir)/loop-stop"; rm -f "$H1SF"
loopster/runner.sh >/dev/null 2>&1; rc=$?
check "holds: stop after program --stay exits 7 and leaves the stop flag set, so the watchdog does not restart it (rc=$rc)" bash -c "[ $src -eq 0 ] && [ $rc -eq 7 ] && [ -e '$H1SF' ] && grep -q 'stays stopped' loopster/loopster.log && ! grep -q 'started program sa2' loopster/loopster.log && [ ! -e loopster/.state/owner_stop_after_program ]"
rm -f "$H1SF"
ovrepo "$T/h2/app"; cd "$T/h2/app" || exit 1
program hd; loopster/new_program.sh hd "$T/hd.md" --no-start >/dev/null 2>&1; mkdir -p loopster/.state
t0=$(date +%s); printf 'until=%s\nreason=dentist\nby=cli\nt=%s\n' $((t0 + 5)) "$t0" >loopster/.state/owner_hold
(loopster/runner.sh >/dev/null 2>&1; echo $? >"$T/h2.rc") & hpid=$!
waitfor 10 test -f loopster/.state/wait; cp loopster/.state/wait "$T/h2.wait" 2>/dev/null; loopster/start.sh --status >"$T/h2.st" 2>&1
wait "$hpid"; t1=$(date +%s)
check "holds: pause until now+5 s waits (.state/wait kind hold), logs once, then resumes (rc=$(cat "$T/h2.rc"), $((t1 - t0)) s)" bash -c "[ \"\$(cat '$T/h2.rc')\" = 0 ] && [ $((t1 - t0)) -ge 5 ] && grep -qx kind=hold '$T/h2.wait' && grep -qx 'until=$((t0 + 5))' '$T/h2.wait' && grep -qx 'reason=owner hold (dentist)' '$T/h2.wait' && grep -q '^since=[0-9]' '$T/h2.wait' && [ \"\$(grep -c 'owner hold (dentist) until ' loopster/loopster.log)\" -eq 1 ] && grep -q 'owner hold expired' loopster/loopster.log && [ ! -e loopster/.state/owner_hold ] && [ ! -e loopster/.state/wait ] && grep -q 'archived program hd' loopster/loopster.log"
check "holds: start.sh --status shows the hold with its reason and until" grep -q 'waiting: owner hold (dentist) until [0-9-]* [0-9:]* UTC' "$T/h2.st"
ovrepo "$T/h3/app"; cd "$T/h3/app" || exit 1
program hr; loopster/new_program.sh hr "$T/hr.md" --no-start >/dev/null 2>&1; mkdir -p loopster/.state; printf 'until=0\nby=cli\n' >loopster/.state/owner_hold
(loopster/runner.sh >/dev/null 2>&1; echo $? >"$T/h3.rc") & hpid=$!
waitfor 10 test -f loopster/.state/wait; sleep 2; cp loopster/.state/wait "$T/h3.wait" 2>/dev/null
t0=$(date +%s); rm -f loopster/.state/owner_hold; wait "$hpid"; t1=$(date +%s)
check "holds: a hold until released waits (until=0) and wakes within seconds of its release (rc=$(cat "$T/h3.rc"), $((t1 - t0)) s)" bash -c "[ \"\$(cat '$T/h3.rc')\" = 0 ] && grep -qx until=0 '$T/h3.wait' && [ $((t1 - t0)) -le 8 ] && [ \"\$(grep -c 'owner hold until released' loopster/loopster.log)\" -eq 1 ] && grep -q 'archived program hr' loopster/loopster.log"
ovrepo "$T/h4/app"; cd "$T/h4/app" || exit 1
hh="$(python3 -c 'import datetime,zoneinfo; print(datetime.datetime.now(zoneinfo.ZoneInfo("Etc/GMT-3")).hour)')"
hs=$(( (hh + 2) % 24 )); win="$(printf 'daily %02d:00-%02d:00' "$hs" $((hs + 1)))"
loopster/new_program.sh ov "$T/ov.md" --no-start >/dev/null 2>&1; rm -f "$T/ov.n" "$T/ov.n.hook" "$T/ov.n.env"; : >"$FAKE_ARGS"
(env OV_HOOK="python3 -B loopster/controls.py set LOOPSTER_RUN_TZ Etc/GMT-3 && python3 -B loopster/controls.py set LOOPSTER_RUN_WINDOWS '$win'" \
  LOOPSTER_CLAUDE_BIN="$T/bin/ov-claude" JSON_CLAUDE="$T/bin/json-claude" FAKE_N="$T/ov.n" loopster/runner.sh >/dev/null 2>&1; echo $? >"$T/h4.rc") & hpid=$!
waitfor 30 grep -qx kind=window loopster/.state/wait; sleep 2; cp loopster/.state/wait "$T/h4.wait" 2>/dev/null
python3 -B loopster/controls.py window-next >"$T/h4.next" 2>&1; h4n="$(cat "$T/ov.n" 2>/dev/null)"; h4t="$(grep -c '^- \[x\]' loopster/TASKS.md)"
t0=$(date +%s); python3 -B loopster/controls.py unset LOOPSTER_RUN_WINDOWS >/dev/null; wait "$hpid"; t1=$(date +%s)
check "holds: outside the run window ($win, Etc/GMT-3) the running attempt finishes and no new one starts" bash -c "[ '$h4n' = 1 ] && [ '$h4t' = 1 ] && grep -qx kind=window '$T/h4.wait' && grep -qx \"until=\$(cat '$T/h4.next')\" '$T/h4.wait' && [ \"\$(grep -c 'outside run window, next start ' loopster/loopster.log)\" -eq 1 ]"
check "holds: an overlay change wakes the window wait at once and the program finishes (rc=$(cat "$T/h4.rc"), $((t1 - t0)) s)" bash -c "[ \"\$(cat '$T/h4.rc')\" = 0 ] && [ $((t1 - t0)) -le 8 ] && [ \"\$(cat '$T/ov.n')\" = 2 ] && grep -q 'archived program ov' loopster/loopster.log && [ -z \"\$(git status --short)\" ]"

# 3.7c. model policy in the rung choice (S011, CONTROLS § 2.3): `controls.py rung` applies, in order, the
# override (step > phase > tag), the auto-downgrade (fresh plan-usage only, never for diagnose steps), the
# allowed rungs (map up, else down), the floor, the ceiling, the trial shift, the escalation (by 1 or 2,
# skipping disallowed rungs, never above the ceiling), the effective top for diagnosed steps and the Fable
# fallback; the runner logs each change with its reason. At the ceiling a failing step takes the stuck
# path; LOOPSTER_DIAGNOSE=0 defers a stuck step instead of inserting <id>dx.
ovrepo "$T/p1/app"
# par: no step depends on S001, so deferring it (kit 4.2: with its graph dependents) leaves S002 and S003 to run
printf '# Loop tasks — pol\n\n## Context loading\n- none\n\n## T1 — one\n\n- [ ] **S001** {rung:opus-high par} One. Verify: true\n- [ ] **S002** {rung:opus-high par} Two. Verify: true\n\n## T2 — two\n\n- [ ] **S003** {rung:sonnet-medium par} Three. Verify: true\n' >"$T/pol.md"
(cd "$T/p1/app" && loopster/new_program.sh pol "$T/pol.md" --no-start >/dev/null 2>&1)
PU="$T/plan-usage.json"
pu() { printf '{"updated": %s, "seven_day": {"used_percentage": %s}}\n' "$(( $(date +%s) - $2 ))" "$1" >"$PU"; }
pc() { (cd "$T/p1/app" && python3 -B loopster/controls.py "$@" >/dev/null 2>&1); }
# pr <field> <args…>: one field of `controls.py rung` for program pol
pr() { local f="$1"; shift; (cd "$T/p1/app" && LOOPSTER_PLAN_USAGE="$PU" python3 -B loopster/controls.py rung --program pol "$@" 2>&1 | sed -n "s/^$f=//p" | tr '\n' '|'); }
prset() { pc reset; pc override clear --all; for kv in "$@"; do pc set "${kv%%=*}" "${kv#*=}"; done; }
prset
check "policy: an empty overlay keeps the tag, the ladder top and the Fable fallback" bash -c "[ '$(pr planned --step S001 --tag opus-high)' = 'opus-high|' ] && [ '$(pr top --step S001 --tag opus-high)' = 'fable-high|' ] && [ '$(pr rung --step S001 --tag fable-high --fable-blocked 1)' = 'opus-xhigh|' ] && [ -z '$(pr log --step S001 --tag opus-high)' ]"
pc override set --program pol --target T1 --rung sonnet-high; pc override set --program pol --target S001 --rung haiku-low
check "policy: a step override wins over a phase override, and both win over the tag" bash -c "[ '$(pr planned --step S001 --tag opus-high)' = 'haiku-low|' ] && [ '$(pr planned --step S002 --tag opus-high)' = 'sonnet-high|' ] && [ '$(pr planned --step S003 --tag sonnet-medium)' = 'sonnet-medium|' ] && [ '$(pr log --step S002 --tag opus-high)' = 'S002 override opus-high -> sonnet-high (phase T1 override)|' ]"
prset LOOPSTER_DOWNGRADE_AT=80; pu 85 60
d1="$(pr planned --step S001 --tag opus-high)"; l1="$(pr log --step S001 --tag opus-high)"; d2="$(pr planned --step S001dx --tag fable-high)"; pu 85 7200; d3="$(pr planned --step S001 --tag opus-high)"; l3="$(pr log --step S001 --tag opus-high)"; pu 50 60; d4="$(pr planned --step S001 --tag opus-high)"
check "policy: weekly plan usage at the threshold downgrades one rung (not a diagnose step); stale data or usage below it does not" bash -c "[ '$d1' = 'opus-medium|' ] && [ '$l1' = 'S001 downgraded opus-high -> opus-medium (weekly plan usage 85% >= 80%)|' ] && [ '$d2' = 'fable-high|' ] && [ '$d3' = 'opus-high|' ] && echo '$l3' | grep -q 'plan-usage data is 120 min old: downgrade ignored' && [ '$d4' = 'opus-high|' ]"
prset 'LOOPSTER_ALLOWED_RUNGS=sonnet-medium opus-xhigh'; a1="$(pr planned --step S001 --tag opus-high)"; prset 'LOOPSTER_ALLOWED_RUNGS=haiku-low sonnet-high'; a2="$(pr planned --step S001 --tag opus-high)"; a2l="$(pr log --step S001 --tag opus-high)"
check "policy: a disallowed rung maps to the next allowed rung up, else down" bash -c "[ '$a1' = 'opus-xhigh|' ] && [ '$a2' = 'sonnet-high|' ] && [ '$a2l' = 'S001 allowed opus-high -> sonnet-high (not in LOOPSTER_ALLOWED_RUNGS)|' ]"
prset LOOPSTER_FLOOR_RUNG=opus-xhigh; f1="$(pr planned --step S003 --tag sonnet-medium)"; prset LOOPSTER_CEILING_RUNG=opus-medium; c1="$(pr planned --step S001 --tag opus-xhigh)"; c2="$(pr top --step S001 --tag opus-xhigh)"; c3="$(pr rung --step S001 --tag opus-medium --diagnosed 1)"; c4="$(pr fallback --step S001 --tag opus-medium)"
check "policy: the floor raises, the ceiling clamps the rung, the top, a diagnosed step and the Fable fallback" bash -c "[ '$f1' = 'opus-xhigh|' ] && [ '$c1' = 'opus-medium|' ] && [ '$c2' = 'opus-medium|' ] && [ '$c3' = 'opus-medium|' ] && [ '$c4' = 'opus-medium|' ]"
prset 'LOOPSTER_ALLOWED_RUNGS=sonnet-medium sonnet-xhigh opus-high opus-xhigh'; e1="$(pr planned --step S003 --tag sonnet-medium --counted 1 --last sonnet-medium)"
prset 'LOOPSTER_ALLOWED_RUNGS=sonnet-medium sonnet-xhigh opus-high opus-xhigh' LOOPSTER_ESCALATE_BY=2; e2="$(pr planned --step S003 --tag sonnet-medium --counted 1 --last sonnet-medium)"; e2u="$(pr up --step S003 --tag sonnet-medium --up sonnet-medium)"
prset LOOPSTER_ESCALATE_BY=2 LOOPSTER_CEILING_RUNG=opus-high; e3="$(pr planned --step S001 --tag opus-medium --counted 1 --last opus-medium)"; e4="$(pr up --step S001 --tag opus-medium --up opus-high)"
prset LOOPSTER_ESCALATE=0; e5="$(pr planned --step S003 --tag sonnet-medium --counted 1 --last sonnet-medium)"
check "policy: escalation by 1 and 2 skips disallowed rungs, never passes the ceiling, and is off with LOOPSTER_ESCALATE=0" bash -c "[ '$e1' = 'sonnet-xhigh|' ] && [ '$e2' = 'opus-high|' ] && [ '$e2u' = 'opus-high|' ] && [ '$e3' = 'opus-high|' ] && [ '$e4' = 'opus-high|' ] && [ '$e5' = 'sonnet-medium|' ]"
prset LOOPSTER_DOWNGRADE_AT=80 'LOOPSTER_ALLOWED_RUNGS=sonnet-high opus-high' LOOPSTER_CEILING_RUNG=sonnet-high; pc override set --program pol --target S001 --rung fable-high; pu 90 60
o1="$(pr planned --step S001 --tag opus-high)"; o1l="$(pr log --step S001 --tag opus-high)"
check "policy: the rules apply in order override, downgrade, allowed, ceiling, each logged with its reason" bash -c "[ '$o1' = 'sonnet-high|' ] && [ '$o1l' = 'S001 override opus-high -> fable-high (step override)|S001 downgraded fable-high -> opus-xhigh (weekly plan usage 90% >= 80%)|S001 allowed opus-xhigh -> opus-high (not in LOOPSTER_ALLOWED_RUNGS)|S001 ceiling opus-high -> sonnet-high (LOOPSTER_CEILING_RUNG sonnet-high)|' ]"
prset; pc override clear --all
# the runner: an override reaches the worker and is logged; at the ceiling a failing step takes the stuck
# path (its dx on the ceiling rung); LOOPSTER_DIAGNOSE=0 defers the stuck step at once
(cd "$T/p1/app" && python3 -B loopster/controls.py override set --program pol --target S002 --rung sonnet-high >/dev/null && python3 -B loopster/controls.py set LOOPSTER_CEILING_RUNG opus-high >/dev/null && : >"$FAKE_ARGS" \
  && LOOPSTER_CLAUDE_BIN="$T/bin/never-claude" FAKE_NEVER=S001 loopster/runner.sh >/dev/null 2>&1); rc=$?
PA="$(ls -d "$T"/p1/app/loopster/archive/*-pol 2>/dev/null)/TASKS.md"
check "policy runner: an override reaches the worker and the log names it (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q '^S002 .*--model sonnet --effort high' '$FAKE_ARGS' && grep -q 'rung policy: S002 override opus-high -> sonnet-high (step override)' '$T/p1/app/loopster/loopster.log'"
check "policy runner: a step failing at the ceiling takes the stuck path; its dx runs on the ceiling rung" bash -c "grep -q 'step S001 stuck (failed on the top rung opus-high); inserted S001dx before it' '$T/p1/app/loopster/loopster.log' && grep -qF -- '- [x] **S001dx** {rung:opus-high ' '$PA' && grep -q '^S001dx .*--model opus --effort high' '$FAKE_ARGS' && ! grep -q -- '--effort xhigh' '$FAKE_ARGS' && grep -qF -- '- [~] **S001**' '$PA'"
ovrepo "$T/p2/app"
(cd "$T/p2/app" && loopster/new_program.sh pol "$T/pol.md" --no-start >/dev/null 2>&1 && python3 -B loopster/controls.py set LOOPSTER_DIAGNOSE 0 >/dev/null && python3 -B loopster/controls.py set LOOPSTER_CEILING_RUNG opus-high >/dev/null && : >"$FAKE_ARGS" \
  && LOOPSTER_CLAUDE_BIN="$T/bin/never-claude" FAKE_NEVER=S001 loopster/runner.sh >/dev/null 2>&1); rc=$?
PA2="$(ls -d "$T"/p2/app/loopster/archive/*-pol 2>/dev/null)/TASKS.md"
check "policy runner: LOOPSTER_DIAGNOSE=0 defers a stuck step without inserting a diagnose step (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -qF -- '- [~] **S001**' '$PA2' && ! grep -q 'S001dx' '$PA2' && grep -q 'step S001 stuck (failed on the top rung opus-high): stuck, diagnose step off (LOOPSTER_DIAGNOSE=0)' '$T/p2/app/loopster/loopster.log' && [ \"\$(grep -c '^S001 ' '$FAKE_ARGS')\" -eq 1 ]"
cd "$T" || exit 1

# 3.7d. budget guards before an attempt (S012, CONTROLS § 2.2 checks 4-6): `metrics.py guard` sums the
# active program's metrics.jsonl (token and cost budget, no until), the last 24 h of every metrics.jsonl
# (until = when enough of the oldest records have left the window) and reads plan-usage.json (weekly / 5-hour
# guard, until = that window's resets_at; stale or missing data ignored with a warning). The runner waits
# (kind budget or guard), adds one owner-queue line per trip, logs `guard:` lines and resumes when the limit
# is raised or the condition clears.
GN=1796040000; G0="$T/g0/loopster"; mkdir -p "$G0/archive/x"
printf '%s\n' "{\"program\":\"gp\",\"tokens_total\":600000,\"cost_usd\":1.5,\"ended\":$((GN - 90000))}" \
  "{\"program\":\"gp\",\"tokens_total\":700000,\"cost_usd\":2.0,\"ended\":$((GN - 80000))}" \
  "{\"program\":\"other\",\"tokens_total\":500000,\"cost_usd\":null,\"ended\":$((GN - 3600))}" >"$G0/metrics.jsonl"
printf '%s\n' "{\"program\":\"old\",\"tokens_total\":400000,\"cost_usd\":1.0,\"ended\":$((GN - 7200))}" >"$G0/archive/x/metrics.jsonl"
printf '{"updated": %s, "seven_day": {"used_percentage": 90, "resets_at": %s}, "five_hour": {"used_percentage": 50, "resets_at": %s}}\n' $((GN - 60)) $((GN + 3600)) $((GN + 600)) >"$T/g0.pu"
printf '{"updated": %s, "seven_day": {"used_percentage": 99, "resets_at": %s}}\n' $((GN - 7200)) $((GN + 3600)) >"$T/g0.stale"
gg() { python3 -B "$KIT/metrics.py" guard "$G0" gp "now=$GN" "usage=$T/g0.pu" "$@" 2>&1 | tr '\n' '|'; }
check "guards: program token / cost budget sum only the active program's records" test \
  "$(gg LOOPSTER_PROGRAM_TOKEN_BUDGET=1M)$(gg LOOPSTER_PROGRAM_TOKEN_BUDGET=2M)$(gg LOOPSTER_PROGRAM_COST_BUDGET=3.50)$(gg LOOPSTER_PROGRAM_COST_BUDGET=3.51)" = \
  'wait budget 0 LOOPSTER_PROGRAM_TOKEN_BUDGET program token budget 1M reached (1.3M used by gp)|ok|wait budget 0 LOOPSTER_PROGRAM_COST_BUDGET program cost budget $3.50 reached ($3.50 used by gp)|ok|'
check "guards: the 24-hour cap sums the last day over active and archived records; until = when it drops below the cap" test \
  "$(gg LOOPSTER_DAY_TOKEN_CAP=1.5M)$(gg LOOPSTER_DAY_TOKEN_CAP=600k)$(gg LOOPSTER_DAY_TOKEN_CAP=1.7M)$(gg LOOPSTER_DAY_COST_CAP=3)" = \
  "wait budget $((GN + 6400)) LOOPSTER_DAY_TOKEN_CAP 24-hour tokens cap 1.5M reached (1.6M in the last 24 h)|wait budget $((GN + 79200)) LOOPSTER_DAY_TOKEN_CAP 24-hour tokens cap 600k reached (1.6M in the last 24 h)|ok|wait budget $((GN + 6400)) LOOPSTER_DAY_COST_CAP 24-hour cost cap \$3.00 reached (\$3.00 in the last 24 h)|"
check "guards: the weekly / 5-hour plan guard waits until that window's resets_at; below both it passes" test \
  "$(gg LOOPSTER_GUARD_WEEKLY=85)$(gg LOOPSTER_GUARD_5H=40)$(gg LOOPSTER_GUARD_WEEKLY=95 LOOPSTER_GUARD_5H=60)" = \
  "wait guard $((GN + 3600)) LOOPSTER_GUARD_WEEKLY weekly plan usage 90% >= 85% (LOOPSTER_GUARD_WEEKLY)|wait guard $((GN + 600)) LOOPSTER_GUARD_5H 5-hour plan usage 50% >= 40% (LOOPSTER_GUARD_5H)|ok|"
check "guards: stale or missing plan-usage data is ignored with a warning" test \
  "$(gg LOOPSTER_GUARD_WEEKLY=50 "usage=$T/g0.stale")$(gg LOOPSTER_GUARD_WEEKLY=50 LOOPSTER_GUARD_MAX_AGE=3h "usage=$T/g0.stale")$(gg LOOPSTER_GUARD_5H=10 "usage=$T/none.json")" = \
  "warn stale plan-usage guard ignored: plan-usage data is 120 min old (LOOPSTER_GUARD_MAX_AGE 30m)|ok|wait guard $((GN + 3600)) LOOPSTER_GUARD_WEEKLY weekly plan usage 99% >= 50% (LOOPSTER_GUARD_WEEKLY)|warn nodata plan-usage guard ignored: no plan-usage data ($T/none.json)|ok|"
# runner: a program token budget trips before attempt 1, one owner-queue line (committed) while the owner
# raises it to a still-reached value, released by raising it above the usage
ovrepo "$T/g1/app"; cd "$T/g1/app" || exit 1
loopster/new_program.sh ov "$T/ov.md" --no-start >/dev/null 2>&1; rm -f "$T/ov.n" "$T/ov.n.hook" "$T/ov.n.env"; : >"$FAKE_ARGS"
printf '{"program":"ov","tokens_total":5000000,"cost_usd":4.0,"ended":%s}\n' "$(date +%s)" >loopster/metrics.jsonl
python3 -B loopster/controls.py set LOOPSTER_PROGRAM_TOKEN_BUDGET 1M >/dev/null
(LOOPSTER_CLAUDE_BIN="$T/bin/ov-claude" JSON_CLAUDE="$T/bin/json-claude" FAKE_N="$T/ov.n" loopster/runner.sh >/dev/null 2>&1; echo $? >"$T/g1.rc") & hpid=$!
waitfor 20 grep -qx kind=budget loopster/.state/wait; cp loopster/.state/wait "$T/g1.wait" 2>/dev/null; loopster/start.sh --status >"$T/g1.st" 2>&1
python3 -B loopster/controls.py set LOOPSTER_PROGRAM_TOKEN_BUDGET 3M >/dev/null; waitfor 10 grep -q 'program token budget 3M reached' loopster/loopster.log; sleep 1
g1q="$(grep -c 'program token budget' loopster/OWNER_QUEUE.md 2>/dev/null)"; g1n="$(cat "$T/ov.n" 2>/dev/null)"; cp loopster/.state/guard-tripped "$T/g1.trip" 2>/dev/null
t0=$(date +%s); python3 -B loopster/controls.py set LOOPSTER_PROGRAM_TOKEN_BUDGET 10M >/dev/null; wait "$hpid"; t1=$(date +%s)
check "guards runner: a reached program token budget holds before the attempt (kind budget, no until) with one guard log line" bash -c "[ -z '$g1n' ] && grep -qx kind=budget '$T/g1.wait' && grep -qx until=0 '$T/g1.wait' && grep -qx 'reason=program token budget 1M reached (5M used by ov)' '$T/g1.wait' && [ \"\$(grep -c 'guard: program token budget 1M reached (5M used by ov); waiting until the owner raises or clears LOOPSTER_PROGRAM_TOKEN_BUDGET' loopster/loopster.log)\" -eq 1 ] && grep -q 'waiting: program token budget 1M reached (5M used by ov) (no end time)' '$T/g1.st'"
check "guards runner: one owner-queue line per trip, committed, not repeated when the owner raises the limit to a still-reached value" bash -c "[ '$g1q' = 1 ] && [ \"\$(grep -c 'program token budget' loopster/OWNER_QUEUE.md)\" -eq 1 ] && grep -qx key=LOOPSTER_PROGRAM_TOKEN_BUDGET '$T/g1.trip' && [ \"\$(git log --format=%s | grep -c '^chore(loopster): guard LOOPSTER_PROGRAM_TOKEN_BUDGET tripped\$')\" -eq 1 ] && git log -1 --format=%s -- loopster/OWNER_QUEUE.md | grep -q 'guard LOOPSTER_PROGRAM_TOKEN_BUDGET tripped'"
check "guards runner: raising the budget above the usage releases the wait at once and the program finishes (rc=$(cat "$T/g1.rc"), $((t1 - t0)) s)" bash -c "[ \"\$(cat '$T/g1.rc')\" = 0 ] && [ $((t1 - t0)) -le 10 ] && grep -q 'guard: LOOPSTER_PROGRAM_TOKEN_BUDGET cleared; resuming' loopster/loopster.log && grep -q 'archived program ov' loopster/loopster.log && [ ! -e loopster/.state/guard-tripped ] && [ ! -e loopster/.state/wait ] && [ -z \"\$(git status --short)\" ]"
# runner: the 5-hour plan guard waits until resets_at and wakes when plan-usage.json shows usage below it
ovrepo "$T/g2/app"; cd "$T/g2/app" || exit 1
loopster/new_program.sh ov "$T/ov.md" --no-start >/dev/null 2>&1; rm -f "$T/ov.n" "$T/ov.n.hook" "$T/ov.n.env"; : >"$FAKE_ARGS"
gr=$(( $(date +%s) + 3600 )); printf '{"updated": %s, "five_hour": {"used_percentage": 95, "resets_at": %s}}\n' "$(date +%s)" "$gr" >"$T/g2.pu"
python3 -B loopster/controls.py set LOOPSTER_GUARD_5H 90 >/dev/null
(LOOPSTER_PLAN_USAGE="$T/g2.pu" LOOPSTER_CLAUDE_BIN="$T/bin/ov-claude" JSON_CLAUDE="$T/bin/json-claude" FAKE_N="$T/ov.n" loopster/runner.sh >/dev/null 2>&1; echo $? >"$T/g2.rc") & hpid=$!
waitfor 20 grep -qx kind=guard loopster/.state/wait; cp loopster/.state/wait "$T/g2.wait" 2>/dev/null; sleep 1
t0=$(date +%s); printf '{"updated": %s, "five_hour": {"used_percentage": 10, "resets_at": %s}}\n' "$(date +%s)" "$gr" >"$T/g2.pu.tmp"; mv -f "$T/g2.pu.tmp" "$T/g2.pu"; wait "$hpid"; t1=$(date +%s)
check "guards runner: the 5-hour plan guard waits (kind guard, until resets_at), then resumes when usage drops (rc=$(cat "$T/g2.rc"), $((t1 - t0)) s)" bash -c "[ \"\$(cat '$T/g2.rc')\" = 0 ] && grep -qx kind=guard '$T/g2.wait' && grep -qx 'until=$gr' '$T/g2.wait' && [ $((t1 - t0)) -le 10 ] && [ \"\$(grep -c 'guard: 5-hour plan usage 95% >= 90% (LOOPSTER_GUARD_5H); waiting until ' loopster/loopster.log)\" -eq 1 ] && grep -q 'guard: LOOPSTER_GUARD_5H cleared' loopster/loopster.log && grep -q 'archived program ov' loopster/loopster.log && [ \"\$(grep -c '5-hour plan usage' loopster/OWNER_QUEUE.md)\" -eq 1 ] && [ -z \"\$(git status --short)\" ]"
# runner: stale plan-usage data is ignored with one warning over the whole program (two attempts)
ovrepo "$T/g3/app"; cd "$T/g3/app" || exit 1
loopster/new_program.sh ov "$T/ov.md" --no-start >/dev/null 2>&1; rm -f "$T/ov.n" "$T/ov.n.hook" "$T/ov.n.env"; : >"$FAKE_ARGS"
printf '{"updated": %s, "seven_day": {"used_percentage": 99, "resets_at": %s}}\n' $(( $(date +%s) - 7200 )) $(( $(date +%s) + 3600 )) >"$T/g3.pu"
python3 -B loopster/controls.py set LOOPSTER_GUARD_WEEKLY 50 >/dev/null
LOOPSTER_PLAN_USAGE="$T/g3.pu" LOOPSTER_CLAUDE_BIN="$T/bin/ov-claude" JSON_CLAUDE="$T/bin/json-claude" FAKE_N="$T/ov.n" loopster/runner.sh >/dev/null 2>&1; rc=$?
check "guards runner: stale plan-usage data never holds and is warned about once (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(cat '$T/ov.n')\" = 2 ] && [ \"\$(grep -c 'plan-usage guard ignored: plan-usage data is 120 min old' loopster/loopster.log)\" -eq 1 ] && ! grep -q 'guard: ' loopster/loopster.log && { [ ! -e loopster/OWNER_QUEUE.md ] || ! grep -q 'plan usage' loopster/OWNER_QUEUE.md; }"
cd "$T" || exit 1


}

# ==== section kill: attempt watchdog: kill now / after the step (3.7e)
sec_kill() {
base_repo
section_env 6
export LOOPSTER_PARALLEL=1   # file order on the main tree (4.13: the default is auto)
# 3.7e. attempt watchdog (S013, CONTROLS §§ 2.5, 3): kill now (`.state/owner_kill` naming the running attempt,
# mode retry|escalate|defer|stop), the relative cap (k x the step's expected time, floor) and the per-step
# token cap (N x expected tokens, from `metrics.py live`) kill the worker's whole tree; the outcome is
# recorded in metrics.jsonl and the log; retry keeps the rung uncounted, escalate / caps count and escalate,
# defer marks the step [~] with an owner-queue line, stop sets the stop flag. No stand-in process survives.
# Stand-in: mode n of KC_MODES (sleep = an attempt file, a child process, then sleep; tok = the same after an
# assistant event of 5001 tokens; nap = sleep 5 s, then the step; ok = the step). It copies the resume note.
cat >"$T/bin/kill-claude" <<'EOF'
#!/usr/bin/env bash
n=$(( $(cat "$FAKE_N" 2>/dev/null || echo 0) + 1 )); echo $n >"$FAKE_N"
cp loopster/.state/resume-note "$FAKE_N.note$n" 2>/dev/null
mode="$(printf '%s\n' $KC_MODES | sed -n "${n}p")"
case "${mode:-ok}" in
  sleep|tok)
    echo "ARGS: ${*:3}" >>"$FAKE_ARGS"
    printf '{"type":"system","subtype":"init","session_id":"sess-%s","model":"m-main"}\n' "$$"
    [ "$mode" = tok ] && printf '{"type":"assistant","message":{"id":"msg_k%s","model":"m-main","content":[],"usage":{"input_tokens":5000,"output_tokens":1,"cache_creation_input_tokens":0,"cache_read_input_tokens":0}},"parent_tool_use_id":null}\n' "$$"
    echo half >"half-$n.txt"
    bash -c 'sleep 120; : kill-claude-child' &
    sleep 120 ;;
  nap) sleep 5; FAKE_ARGS="$FAKE_ARGS" exec "$JSON_CLAUDE" "$@" ;;
  *) exec "$JSON_CLAUDE" "$@" ;;
esac
EOF
chmod +x "$T/bin/kill-claude"
# par: S002 does not depend on S001, so a kill in mode defer (kit 4.2: S001 with its graph dependents) leaves S002 to run
printf '# Loop tasks — kp\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:opus-high est:3s tok:1k par} Long step. Verify: true\n- [ ] **S002** {rung:opus-high par} Next step. Verify: true\n' >"$T/kp.md"
kc_orphans() { ps -A -o stat=,args= | awk '$1 !~ /^Z/' | grep -c '[k]ill-claude' || true; }   # zombies are not alive
kc_metric() { python3 -c "import json,glob,sys; f=sorted(glob.glob('loopster/archive/*-kp/metrics.jsonl'))+glob.glob('loopster/metrics.jsonl'); r=[json.loads(l) for p in f for l in open(p) if l.strip()]; print(' '.join('%s/%s/%s' % (x['outcome'], x.get('kill_mode') or '-', x['rung']) for x in r))"; }
export -f kc_metric kc_orphans
# kc_run <dir> <modes> <kill mode|""> [env …]: run program kp in a new repo; with a kill mode, kill the
# first attempt once its worker runs. Result: $T/kc.rc, args in $FAKE_ARGS.
kc_run() {
  local d="$1" modes="$2" km="$3"; shift 3
  ovrepo "$d"; cd "$d" || exit 1
  loopster/new_program.sh kp "$T/kp.md" --no-start >/dev/null 2>&1; rm -f "$T/kc.n"*; : >"$FAKE_ARGS"
  (env "$@" KC_MODES="$modes" LOOPSTER_CLAUDE_BIN="$T/bin/kill-claude" JSON_CLAUDE="$T/bin/json-claude" FAKE_N="$T/kc.n" loopster/runner.sh >/dev/null 2>&1; echo $? >"$T/kc.rc") & kpid=$!
  if [ -n "$km" ]; then waitfor 20 grep -qs '^worker_pid=' loopster/.state/current && waitfor 10 test -f half-1.txt; okill "$km"; fi
  wait "$kpid"
}
kc_run "$T/k1/app" "sleep ok ok" retry; t1=$(cat "$T/kc.rc")
check "watchdog: kill retry runs the step again on the same rung, not counted (rc=$t1; $(kc_metric))" bash -c "[ '$t1' = 0 ] && [ \"\$(sed -n 's/.*--model \\([a-z]*\\) --effort \\([a-z]*\\).*/\\1-\\2/p' '$FAKE_ARGS' | tr '\\n' ' ')\" = 'opus-high opus-high opus-high ' ] && [ \"\$(kc_metric)\" = 'owner_kill/retry/opus-high done/-/opus-high done/-/opus-high' ] && grep -q 'owner kill (mode retry): step S001 runs again on opus-high (not counted)' loopster/loopster.log && ! grep -q 'escalates' loopster/loopster.log"
check "watchdog: the retry's resume note names the kill and the attempt file" bash -c "grep -qx 'reason=killed by the owner (mode retry)' '$T/kc.n.note2' && grep -qx '?? half-1.txt' '$T/kc.n.note2'"
check "watchdog: kill files removed, no stand-in process left ($(kc_orphans))" bash -c "[ ! -e loopster/.state/owner_kill ] && [ ! -e loopster/.state/kill-reason ] && [ \"\$(kc_orphans)\" = 0 ]"
kc_run "$T/k2/app" "sleep ok ok" escalate; t1=$(cat "$T/kc.rc")
check "watchdog: kill escalate counts the attempt and escalates (rc=$t1; $(kc_metric))" bash -c "[ '$t1' = 0 ] && [ \"\$(kc_metric)\" = 'owner_kill/escalate/opus-high done/-/opus-xhigh done/-/opus-high' ] && grep -q 'next attempt escalates to opus-xhigh' loopster/loopster.log && [ \"\$(kc_orphans)\" = 0 ]"
kc_run "$T/k3/app" "sleep ok" defer; t1=$(cat "$T/kc.rc")
check "watchdog: kill defer marks the step [~], one owner-queue line naming the attempt file, committed (rc=$t1; $(kc_metric))" bash -c "[ '$t1' = 0 ] && [ \"\$(kc_metric)\" = 'owner_kill/defer/opus-high done/-/opus-high' ] && grep -q '^- \\[~\\] \\*\\*S001\\*\\*' loopster/archive/*-kp/TASKS.md && [ \"\$(grep -c 'kp S001 · owner: review the deferred step.*attempt files left in the tree: half-1.txt' loopster/OWNER_QUEUE.md)\" -eq 1 ] && git log --format=%s | grep -qx 'chore(loopster): defer S001' && [ \"\$(kc_orphans)\" = 0 ]"
kc_run "$T/k4/app" "sleep ok ok" stop; t1=$(cat "$T/kc.rc"); kc4="$(kc_metric)"; kca="$(cat loopster/.state/attempts 2>/dev/null)"
check "watchdog: kill stop sets the stop flag, exit 7, nothing counted (rc=$t1; $kc4)" bash -c "[ '$t1' = 7 ] && [ -f .git/loop-stop ] && [ '$kc4' = 'owner_kill/stop/opus-high' ] && grep -q '^- \\[ \\] \\*\\*S001\\*\\*' loopster/TASKS.md && ! grep -q 'S001 [1-9]' <<<'$kca' && [ ! -e loopster/.state/current ] && [ \"\$(kc_orphans)\" = 0 ]"
rm -f .git/loop-stop; KC_MODES="x ok ok" LOOPSTER_CLAUDE_BIN="$T/bin/kill-claude" JSON_CLAUDE="$T/bin/json-claude" FAKE_N="$T/kc.n" loopster/runner.sh >/dev/null 2>&1; rc=$?
check "watchdog: after a kill stop the next start runs the step again on the same rung (rc=$rc)" bash -c "[ $rc = 0 ] && [ \"\$(sed -n 2p '$FAKE_ARGS' | sed 's/.*--model \\([a-z]*\\) --effort \\([a-z]*\\).*/\\1-\\2/')\" = opus-high ]"
kc_run "$T/k5/app" "sleep ok ok" "" LOOPSTER_RELATIVE_CAP=1 LOOPSTER_RELATIVE_CAP_FLOOR=2s; t1=$(cat "$T/kc.rc")
check "watchdog: the relative cap (1 x est 3s, floor 2s) kills, records relative_cap and escalates (rc=$t1; $(kc_metric))" bash -c "[ '$t1' = 0 ] && [ \"\$(kc_metric)\" = 'relative_cap/-/opus-high done/-/opus-xhigh done/-/opus-high' ] && grep -q 'attempt watchdog: relative cap 3s reached' loopster/loopster.log && grep -qx 'reason=killed at the relative cap (k × the step.s expected time)' '$T/kc.n.note2' && [ \"\$(kc_orphans)\" = 0 ]"
kc_run "$T/k6/app" "tok ok ok" "" LOOPSTER_STEP_TOKEN_CAP=1 LOOPSTER_TOKEN_CAP_EVERY=1; t1=$(cat "$T/kc.rc")
check "watchdog: the token cap (1 x 1k) kills on the live token count, records token_cap and escalates (rc=$t1; $(kc_metric))" bash -c "[ '$t1' = 0 ] && [ \"\$(kc_metric)\" = 'token_cap/-/opus-high done/-/opus-xhigh done/-/opus-high' ] && grep -q 'attempt watchdog: token cap 1000 reached (5001 tokens so far)' loopster/loopster.log && [ \"\$(kc_orphans)\" = 0 ]"
ovrepo "$T/k7/app"; cd "$T/k7/app" || exit 1
loopster/new_program.sh kp "$T/kp.md" --no-start >/dev/null 2>&1; rm -f "$T/kc.n"*; : >"$FAKE_ARGS"
(KC_MODES="nap ok" LOOPSTER_CLAUDE_BIN="$T/bin/kill-claude" JSON_CLAUDE="$T/bin/json-claude" FAKE_N="$T/kc.n" loopster/runner.sh >/dev/null 2>&1; echo $? >"$T/kc.rc") & kpid=$!
waitfor 20 grep -qs '^worker_pid=' loopster/.state/current; okill retry 12345; wait "$kpid"; t1=$(cat "$T/kc.rc")
check "watchdog: an owner_kill for another attempt is ignored and removed later (rc=$t1; $(kc_metric))" bash -c "[ '$t1' = 0 ] && [ \"\$(kc_metric)\" = 'done/-/opus-high done/-/opus-high' ] && ! grep -q 'owner kill' loopster/loopster.log && [ ! -e loopster/.state/owner_kill ]"
# kill_tree on the no-timeout path: the worker shares its caller's process group; the group is never signalled
kt_out="$(bash -c '. "$1/loopster/lib.sh"; bash -c "sleep 60 & sleep 60; : kt-marker" & p=$!; sleep 0.5; t="$(proc_tree $p | tr "\n" " ")"
  KILL_TREE_GRACE=5 kill_tree $p; n=0; for q in $t; do proc_alive $q && n=$((n + 1)); done; echo "tree=$(echo $t | wc -w | tr -d " ") alive=$n"' _ "$T/k7/app" 2>&1)"
check "watchdog: kill_tree without a process group of its own ends the worker and its children, not the caller ($kt_out)" test "$kt_out" = "tree=3 alive=0"
cd "$T" || exit 1

}

# ==== section fullcap: full-test time limit (4.12.1 S002, FULL-TEST-CAP.md § 7)
sec_fullcap() {
section_env 6
export LOOPSTER_PARALLEL=1   # file order on the main tree (4.13: the default is auto)
# An attempt whose tests level is full gets LOOPSTER_FULL_TEST_TIMEOUT as its safety cap (never below
# ITERATION_TIMEOUT); the relative cap and the token cap per step leave it alone; every other attempt keeps
# ITERATION_TIMEOUT. Values: ITERATION_TIMEOUT=2s, LOOPSTER_FULL_TEST_TIMEOUT=6s. The stand-in sleeps FC_SLEEP s on
# the first attempt of each step only (a retry after a kill finishes at once), records "<id> <n> <level> <cap line>",
# then finishes the step (serial: the JSON stand-in; parallel: a commit and the handoff file).
cat >"$T/bin/fc-claude" <<'EOF'
#!/usr/bin/env bash
id="${LOOPSTER_STEP_ID:-$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o 'S[0-9a-z]*' | head -n 1)}"
n=$(( $(cat "$FC_DIR/n-$id" 2>/dev/null || echo 0) + 1 )); echo $n >"$FC_DIR/n-$id"
if [ "${LOOPSTER_PARALLEL_WORKER:-}" = 1 ]; then
  cap="$(for f in "$LOOPSTER_WORKTREE"/../../.state/workers/w*; do grep -qx "step=$id" "$f" 2>/dev/null && grep '^cap=' "$f"; done)"
else cap="$(grep '^cap=' loopster/.state/current)"; fi
echo "$id $n ${LOOPSTER_TESTS_LEVEL:-} $cap" >>"$FC_DIR/args"
[ -n "${FC_TOK:-}" ] && printf '{"type":"assistant","message":{"id":"msg_f%s","model":"m-main","content":[],"usage":{"input_tokens":5000,"output_tokens":1,"cache_creation_input_tokens":0,"cache_read_input_tokens":0}},"parent_tool_use_id":null}\n' "$$"
[ "$n" = 1 ] && sleep "${FC_SLEEP:-0}"
if [ "${LOOPSTER_PARALLEL_WORKER:-}" = 1 ]; then
  echo "$id" >"out-$id.txt"; git add "out-$id.txt" && git commit -qm "feat: $id [$id]"
  mkdir -p loopster/.state/handoff
  printf 'status: DONE\nmarker: STEP_DONE %s\n--- progress\n### %s — DONE — 2026-12-13 10:12 UTC\n- Did: out-%s.txt\n- Verified: true\n- Commit: see git log\n- Handoff: none\n' "$id" "$id" "$id" >"loopster/.state/handoff/$id.md"
  echo "STEP_DONE $id"; exit 0
fi
exec "$JSON_CLAUDE" "$@"
EOF
chmod +x "$T/bin/fc-claude"
# fc_run <dir> <tasks lines> [env …]: a new repository with program fc (the given step lines), the runner run with
# the stand-in and the given environment. Result: $T/<dir>.rc, the log in <dir>/loopster/loopster.log.
fc_run() {
  local d="$T/$1" steps="$2"; shift 2
  ovrepo "$d"; mkdir -p "$d.fc"
  printf '# Loop tasks — fc\n\n## Context loading\n- none\n\n## T1\n\n%s\n' "$steps" >"$d.md"
  (cd "$d" && loopster/new_program.sh fc "$d.md" --no-start >/dev/null 2>&1
   env -u LOOPSTER_FULL_TEST_TIMEOUT -u LOOPSTER_TESTS_AT_REVIEW LOOPSTER_TESTS=changed ITERATION_TIMEOUT=2s \
     LOOPSTER_CLAUDE_BIN="$T/bin/fc-claude" JSON_CLAUDE="$T/bin/json-claude" FC_DIR="$d.fc" FC_SLEEP=4 "$@" \
     loopster/runner.sh >/dev/null 2>&1; echo $? >"$d.rc")
}
fc_log() { cat "$T/$1/loopster/loopster.log" 2>/dev/null; }
# 1. a {tests:full} step runs past ITERATION_TIMEOUT and finishes under the full-test cap
fc_run f1 '- [ ] **S001** {rung:opus-high tests:full} Full test. Verify: true' LOOPSTER_FULL_TEST_TIMEOUT=6s
f0=$fails; check "fullcap: a full-test step runs past the 2s cap and finishes under its 6s cap, one attempt, cap=6s in the state file (rc=$(cat "$T/f1.rc"))" bash -c "[ \"\$(cat '$T/f1.rc')\" = 0 ] && grep -q 'full-test step S001: safety cap 6s (LOOPSTER_FULL_TEST_TIMEOUT)' '$T/f1/loopster/loopster.log' && ! grep -q 'hit the' '$T/f1/loopster/loopster.log' && [ \"\$(cat '$T/f1.fc/args')\" = 'S001 1 full cap=6s' ]"; [ "$fails" = "$f0" ] || show "$T/f1/loopster/loopster.log" "$T/f1.fc/args"
check "fullcap: the start line names the full-test cap" grep -q 'safety cap=2s, full-test cap=6s' "$T/f1/loopster/loopster.log"
# 2. an ordinary step keeps ITERATION_TIMEOUT: killed at 2s, the kill line unchanged, then done on the retry
fc_run f2 '- [ ] **S001** {rung:opus-high} Ordinary. Verify: true' LOOPSTER_FULL_TEST_TIMEOUT=6s
f0=$fails; check "fullcap: an ordinary step is killed at the 2s cap, the kill line unchanged (rc=$(cat "$T/f2.rc"))" bash -c "[ \"\$(cat '$T/f2.rc')\" = 0 ] && grep -q 'hit the 2s limit (safety cap; session killed)' '$T/f2/loopster/loopster.log' && ! grep -q 'full-test step' '$T/f2/loopster/loopster.log' && head -n 1 '$T/f2.fc/args' | grep -qx 'S001 1 changed cap=2s'"; [ "$fails" = "$f0" ] || show "$T/f2/loopster/loopster.log" "$T/f2.fc/args"
# 3. the setting empty: a full-test step is killed at ITERATION_TIMEOUT as before
fc_run f3 '- [ ] **S001** {rung:opus-high tests:full} Full test. Verify: true'
f0=$fails; check "fullcap: without the setting a full-test step is killed at the 2s cap, no full-test line (rc=$(cat "$T/f3.rc"))" bash -c "[ \"\$(cat '$T/f3.rc')\" = 0 ] && grep -q 'hit the 2s limit (safety cap; session killed)' '$T/f3/loopster/loopster.log' && ! grep -q 'full-test' '$T/f3/loopster/loopster.log'"; [ "$fails" = "$f0" ] || show "$T/f3/loopster/loopster.log"
# 4. a full-test step past its own cap is killed, and the kill line names the full-test cap
fc_run f4 '- [ ] **S001** {rung:opus-high tests:full} Full test. Verify: true' LOOPSTER_FULL_TEST_TIMEOUT=4s FC_SLEEP=8
f0=$fails; check "fullcap: a full-test step past its 4s cap is killed, the line names the full-test cap (rc=$(cat "$T/f4.rc"))" bash -c "[ \"\$(cat '$T/f4.rc')\" = 0 ] && grep -q 'hit the 4s limit (safety cap LOOPSTER_FULL_TEST_TIMEOUT; session killed)' '$T/f4/loopster/loopster.log'"; [ "$fails" = "$f0" ] || show "$T/f4/loopster/loopster.log"
# 5. the relative cap and the token cap per step leave a full-test attempt alone (est 1s, 1k tokens, the stand-in
#    reports 5001 tokens and sleeps 4s; an ordinary step would be killed by either cap)
fc_run f5 '- [ ] **S001** {rung:opus-high tests:full est:1s tok:1k} Full test. Verify: true' LOOPSTER_FULL_TEST_TIMEOUT=6s \
  LOOPSTER_RELATIVE_CAP=1 LOOPSTER_RELATIVE_CAP_FLOOR=1s LOOPSTER_STEP_TOKEN_CAP=1 LOOPSTER_TOKEN_CAP_EVERY=1 FC_TOK=1
f0=$fails; check "fullcap: the relative cap and the token cap do not stop a full-test attempt (rc=$(cat "$T/f5.rc"))" bash -c "[ \"\$(cat '$T/f5.rc')\" = 0 ] && ! grep -qE 'relative cap .*reached|token cap .*reached|hit the' '$T/f5/loopster/loopster.log' && [ \"\$(wc -l <'$T/f5.fc/args')\" -eq 1 ]"; [ "$fails" = "$f0" ] || show "$T/f5/loopster/loopster.log"
# 6. parallel: each dispatch resolves its own cap; the full one finishes, the other is killed at 2s
fc_run f6 '- [ ] **S001** {rung:opus-high tests:full par} Full test. Verify: true
- [ ] **S002** {rung:opus-high par} Ordinary. Verify: true' LOOPSTER_FULL_TEST_TIMEOUT=6s LOOPSTER_PARALLEL=2
f0=$fails; check "fullcap: parallel: the full-test worker finishes under 6s, the other is killed at 2s, each worker file names its cap (rc=$(cat "$T/f6.rc"))" bash -c "L='$T/f6/loopster/loopster.log'; [ \"\$(cat '$T/f6.rc')\" = 0 ] && grep -q 'full-test step S001: safety cap 6s (LOOPSTER_FULL_TEST_TIMEOUT) · worker=w' \"\$L\" && grep -q 'hit the 2s limit (safety cap; session killed) after .* · worker=w' \"\$L\" && [ \"\$(grep -c 'hit the' \"\$L\")\" -eq 1 ] && grep -qx 'S001 1 full cap=6s' '$T/f6.fc/args' && grep -qx 'S002 1 changed cap=2s' '$T/f6.fc/args'"; [ "$fails" = "$f0" ] || show "$T/f6/loopster/loopster.log" "$T/f6.fc/args"
# The bash watchdog (no GNU timeout on PATH) is not forced here: it sleeps ATTEMPT_CAP_SECS, checked by reading.
cd "$T" || exit 1
}

# ==== section upgrade: upgrade at a step or program boundary (3.7f)
sec_upgrade() {
base_repo
section_env 6
# 3.7f. upgrade at a boundary (S014, CONTROLS § 4): `.state/owner_upgrade` (at=step|program) makes the runner
# hand over at that boundary: one log line, `.state/upgrade-pending`, a detached copy of loopster/upgrade_helper.sh,
# exit 9. The helper waits for the lock, runs ~/.claude/loop-kit/install.sh <repo> only when that kit is newer
# than loopster/KIT_VERSION (install.sh stages in loopster/.state/kit-new/ first, so a failed install leaves the old kit
# whole and adds an owner-queue line), then restarts with LOOPSTER_FROM_WATCHDOG=1 loopster/start.sh. A fresh
# upgrade-pending keeps the watchdog from starting the old runner; a stale one is removed. HOME is a temp
# directory holding a fake newer kit: the real ~/.claude/loop-kit is never read or written.
ukv="$(cat "$KIT/VERSION" 2>/dev/null || cat "$KIT/../VERSION")"  # own copy: prset (3.7c) reuses the global kv as a loop variable
real_kh="${LOOPSTER_HOME:-${CLAUDE_CONFIG_DIR:-$HOME/.claude}/loop-kit}"  # the real kit home, as the resolver finds it (lib.sh loop_kit_home)
real_kv0="$(cat "$real_kh/VERSION" 2>/dev/null || echo none)"
UH="$T/uh"; UK="$UH/.claude/loop-kit"; mkdir -p "$UK"
cp -R "$KIT/." "$UK/"; rm -rf "$UK/__pycache__"; echo '# fake-new-kit' >>"$UK/runner.sh"
cat >"$T/bin/ug-claude" <<'EOF'
#!/usr/bin/env bash
if [ -n "${UG_AT:-}" ] && [ ! -e "$UG_DONE" ]; then
  printf 'at=%s\nby=selftest\nt=%s\n' "$UG_AT" "$(date +%s)" >loopster/.state/owner_upgrade; : >"$UG_DONE"
fi
exec "$UG_NEXT" "$@"
EOF
chmod +x "$T/bin/ug-claude"
printf '# Loop tasks — ug\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** one. Verify: true\n- [ ] **S002** two. Verify: true\n- [ ] **S003** three. Verify: true\n' >"$T/ug.md"
ug_idle() { [ "$(grep -c '=== Loopster end ===' loopster/loopster.log 2>/dev/null)" -ge 2 ] && grep -q 'upgrade: restart:' loopster/loopster.log && ! bash -c '. loopster/lib.sh; loop_runner_active'; }
ug_at() { awk -v b="upgrade requested at $1 boundary" '/step done:/ {n++} index($0, b) {print n + 0; exit}' loopster/loopster.log; }
export -f ug_at
# ug_run <dir> <at> <fake kit version>: S001's worker asks for the upgrade; the runner runs with the temp HOME
# and the stand-in tmux; waits until the restarted runner has ended and the helper logged its restart (start.sh
# waits up to 10 s for a runner that ends at once). Result: $T/ug.rc.
ug_run() {
  ovrepo "$1"; cd "$1" || exit 1; echo "$3" >"$UK/VERSION"
  loopster/new_program.sh ug "$T/ug.md" --no-start >/dev/null 2>&1; rm -f "$T/ug.done"
  env HOME="$UH" PATH="$T/tmuxbin:$PATH" UG_AT="$2" UG_DONE="$T/ug.done" UG_NEXT="$T/bin/fake-claude" LOOPSTER_CLAUDE_BIN="$T/bin/ug-claude" \
    loopster/runner.sh >/dev/null 2>&1; echo $? >"$T/ug.rc"
  waitfor 60 ug_idle
}
ug_run "$T/u1/app" step 9.9.9; t1=$(cat "$T/ug.rc")
check "upgrade: at the step boundary the runner hands over after S001 and exits 9 (rc=$t1; after $(ug_at step) steps)" bash -c "[ '$t1' = 9 ] && [ \"\$(ug_at step)\" = 1 ] && grep -q 'upgrade requested at step boundary: $ukv -> 9.9.9' loopster/loopster.log && [ ! -e loopster/.state/owner_upgrade ]"
check "upgrade: the helper installs the newer kit (KIT_VERSION 9.9.9, new scripts, upgrade_helper.sh shipped, committed)" bash -c "[ \"\$(cat loopster/KIT_VERSION)\" = 9.9.9 ] && grep -q fake-new-kit loopster/runner.sh && git ls-files --error-unmatch loopster/upgrade_helper.sh && [ -x loopster/upgrade_helper.sh ] && grep -q 'upgrade: kit $ukv -> 9.9.9 installed' loopster/loopster.log && [ ! -d loopster/.state/kit-new ]"
check "upgrade: the helper restarts the runner, which finishes the program; nothing pending, tree clean" bash -c "grep -q 'upgrade: restart: Loopster started' loopster/loopster.log && [ \"\$(grep -c '=== Loopster start' loopster/loopster.log)\" -eq 2 ] && [ \"\$(grep -c '^- \\[x\\]' loopster/archive/*-ug/TASKS.md)\" -eq 3 ] && [ ! -e loopster/.state/upgrade-pending ] && [ -z \"\$(git status --short)\" ]"
ug_run "$T/u2/app" program "$ukv"; t1=$(cat "$T/ug.rc")
check "upgrade: at the program boundary, kit current: hands over after the last step, no install, restart (rc=$t1; after $(ug_at program) steps)" bash -c "[ '$t1' = 9 ] && [ \"\$(ug_at program)\" = 3 ] && grep -q 'upgrade: kit already current ($ukv)' loopster/loopster.log && ! grep -q fake-new-kit loopster/runner.sh && [ \"\$(git log --format=%s | grep -c 'install Loopster')\" -eq 1 ] && [ \"\$(grep -c '=== Loopster start' loopster/loopster.log)\" -eq 2 ] && [ -d loopster/archive ] && [ -z \"\$(git status --short)\" ]"
mv "$UK/dashboard.py" "$T/dashboard.py.away"
ug_run "$T/u3/app" step 9.9.9; t1=$(cat "$T/ug.rc")
mv "$T/dashboard.py.away" "$UK/dashboard.py"
check "upgrade: a failing install leaves the old kit whole (rc=$t1)" bash -c "[ '$t1' = 9 ] && [ \"\$(cat loopster/KIT_VERSION)\" = '$ukv' ] && ! grep -q fake-new-kit loopster/runner.sh && [ ! -d loopster/.state/kit-new ] && grep -q 'upgrade: install failed' loopster/loopster.log"
check "upgrade: a failing install adds one committed owner-queue line, restarts on the old kit, which finishes" bash -c "[ \"\$(grep -c 'kit upgrade $ukv -> 9.9.9 failed · ug · owner: read loopster/loopster.log' loopster/OWNER_QUEUE.md)\" -eq 1 ] && git log --format=%s | grep -qx 'chore(loopster): kit upgrade failed' && grep -q 'upgrade: restart: Loopster started' loopster/loopster.log && [ \"\$(grep -c '^- \\[x\\]' loopster/archive/*-ug/TASKS.md)\" -eq 3 ] && [ -z \"\$(git status --short)\" ]"
ovrepo "$T/u4/app"; cd "$T/u4/app" || exit 1; loopster/new_program.sh ug "$T/ug.md" --no-start >/dev/null 2>&1
printf 'from=%s\nto=9.9.9\nt=%s\n' "$ukv" "$(date +%s)" >loopster/.state/upgrade-pending
PATH="$T/tmuxbin:$PATH" loopster/watchdog.sh >/dev/null 2>&1; ug_ws="$(LOOPSTER_FROM_WATCHDOG=1 PATH="$T/tmuxbin:$PATH" loopster/start.sh 2>&1 | head -n 1)"
check "upgrade: a fresh upgrade-pending keeps the watchdog and start.sh from the watchdog from starting ($ug_ws)" bash -c "! bash -c '. loopster/lib.sh; loop_runner_active' && [ -e loopster/.state/upgrade-pending ] && ! grep -qs 'watchdog: started' loopster/loopster.log && [ '$ug_ws' = 'kit upgrade in progress (loopster/.state/upgrade-pending): not starting' ]"
printf 'from=%s\nto=9.9.9\nt=%s\n' "$ukv" "$(( $(date +%s) - 1000 ))" >loopster/.state/upgrade-pending
PATH="$T/tmuxbin:$PATH" loopster/watchdog.sh >/dev/null 2>&1; waitfor 30 bash -c "grep -q '=== Loopster end ===' loopster/loopster.log && ! bash -c '. loopster/lib.sh; loop_runner_active'"
check "upgrade: a stale upgrade-pending (> 15 min) is removed and the watchdog starts the runner" bash -c "[ ! -e loopster/.state/upgrade-pending ] && grep -q 'watchdog: started runner' loopster/loopster.log"
check "upgrade: the real kit home VERSION is unchanged ($real_kv0)" test "$(cat "$real_kh/VERSION" 2>/dev/null || echo none)" = "$real_kv0"
cd "$T" || exit 1
}

# ==== section policy: machine policy and worker slots (3.7g)
sec_policy() {
base_repo
section_env 6
# 3.7g. machine policy (S015, CONTROLS § 5): `controls.py policy` validates, writes (atomic, flock) and audits
# policy.json (LOOPSTER_POLICY: always a temp path here). max_active_workers N = N flock slots next to it: a runner
# takes one before an attempt and releases it when the worker ends; while it waits it refreshes
# slots/waiting/<platform id> and leaves a free slot to a better-ranked waiter whose heartbeat is fresh; stale
# heartbeats are ignored; plan_guard joins the platform guard (stricter wins); missing or invalid = no limits.
PP="$T/mp/policy.json"; mkdir -p "$T/mp"
mpc() { LOOPSTER_POLICY="$PP" LOOPSTER_WEB_STATE="$T/mp/web" LOOPSTER_WEB_ROOTS="$T/mp/roots" python3 -B "$KIT/controls.py" --loop-dir "$T/mp" policy "$@"; }
mp_val() { mpc set max_active_workers 1 >/dev/null 2>&1 && ! mpc set max_active_workers 33 >/dev/null 2>&1 && ! mpc set plan_guard.weekly 101 >/dev/null 2>&1 \
  && ! mpc set priority a-111111 a-111111 >/dev/null 2>&1 && ! mpc set priority 'bad id' >/dev/null 2>&1 && ! mpc set colour blue >/dev/null 2>&1 \
  && mpc set priority a-111111 b-222222 2>&1 | grep -q 'warning: priority: unknown platform id(s) kept: a-111111, b-222222' \
  && mpc set --object '{"plan_guard": {"weekly": 80, "five_hour": 70}}' >/dev/null && mpc set --object '{"plan_guard": {"five_hour": null}, "priority": null}' >/dev/null \
  && [ "$(python3 -c "import json; print(json.dumps(json.load(open('$PP')), sort_keys=True))")" = '{"max_active_workers": 1, "plan_guard": {"weekly": 80}, "version": 1}' ] \
  && [ "$(mpc runner --platform b-222222 | tr '\n' ' ')" = 'valid=1 max=1 rank=0 weekly=80 five_hour=0 ' ] \
  && [ "$(grep -c '"kind": "policy"' "$T/mp/web/policy.log")" -eq 5 ] && mpc log | grep -q 'max_active_workers  null -> 1' \
  && echo '{"max_active_workers": "lots"}' >"$PP" && mpc runner --platform x | grep -qx valid=0; }
check "policy: controls.py policy set validates (range, duplicates, id shape, unknown key), merges, removes with null, audits to policy.log" mp_val
cat >"$T/bin/sl-claude" <<'EOF'
#!/usr/bin/env bash
mkdir "$SL_DIR/active" 2>/dev/null || echo "overlap $PWD" >>"$SL_DIR/overlap"
echo "start $(date +%s.%N) $(basename "$(dirname "$PWD")")" >>"$SL_DIR/times"
sleep "${SL_SLEEP:-2}"
echo "end $(date +%s.%N) $(basename "$(dirname "$PWD")")" >>"$SL_DIR/times"
rmdir "$SL_DIR/active" 2>/dev/null
exec "$SL_NEXT" "$@"
EOF
chmod +x "$T/bin/sl-claude"
printf '# Loop tasks — sl\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** one. Verify: true\n- [ ] **S002** two. Verify: true\n' >"$T/sl.md"
printf '# Loop tasks — sl\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** one. Verify: true\n' >"$T/sl1.md"
# sl_repo <dir> <steps file>: a fixture platform with program sl. sl_id <dir>: its platform id.
sl_repo() { ovrepo "$1"; (cd "$1" && loopster/new_program.sh sl "$2" --no-start >/dev/null 2>&1); }
sl_id() { (cd "$1" && bash -c '. loopster/lib.sh; platform_id "$REPO_ROOT"'); }
# sl_start <dir> <policy> [env …]: the runner in the background ($! = its subshell), exit status in <dir>.rc
sl_start() { local d="$1" pol="$2"; shift 2; (cd "$d" && env "$@" LOOPSTER_POLICY="$pol" LOOPSTER_SLOT_POLL=1 SL_DIR="$T/sl" SL_NEXT="$T/bin/fake-claude" \
  LOOPSTER_CLAUDE_BIN="$T/bin/sl-claude" loopster/runner.sh >/dev/null 2>&1; echo $? >"$d.rc") & }
# sl_slots <log>…: taken/released intervals from the runners' own log timestamps; fails when two overlap
sl_slots() { python3 -c '
import re, sys, datetime
iv = []
for f in sys.argv[1:]:
    t0 = None
    for line in open(f):
        m = re.match(r"\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) UTC\] machine slot \d+ (of \d+ taken|released)", line)
        if not m:
            continue
        t = datetime.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
        if "taken" in m.group(2):
            t0 = t
        elif t0 is not None:
            iv.append((t0, t)); t0 = None
iv.sort()
sys.exit(0 if len(iv) >= 4 and all(b[0] >= a[1] for a, b in zip(iv, iv[1:])) else 1)
' "$@"; }
export -f sl_slots
mkdir -p "$T/sl" "$T/sl1"; echo '{"version": 1, "max_active_workers": 1}' >"$T/sl1/policy.json"
sl_repo "$T/s1/app" "$T/sl.md"; sl_repo "$T/s2/app" "$T/sl.md"
sl_start "$T/s1/app" "$T/sl1/policy.json"; sp1=$!; sl_start "$T/s2/app" "$T/sl1/policy.json"; sp2=$!
waitfor 20 bash -c "grep -qsx kind=slot '$T/s1/app/loopster/.state/wait' || grep -qsx kind=slot '$T/s2/app/loopster/.state/wait'"; cat "$T"/s[12]/app/loopster/.state/wait >"$T/sl1.wait" 2>/dev/null
wait "$sp1" "$sp2"; slr="$(cat "$T/s1/app.rc" "$T/s2/app.rc" | tr '\n' ' ')"
check "policy: with max_active_workers 1 two runners never overlap (worker start/end and the runners' log timestamps; rc $slr)" bash -c "[ '$slr' = '0 0 ' ] && [ ! -e '$T/sl/overlap' ] && [ \"\$(grep -c '^start' '$T/sl/times')\" -eq 4 ] && sort -k2,2n '$T/sl/times' | awk '\$1==\"start\" {if (busy) exit 1; busy=1} \$1==\"end\" {busy=0}' && sl_slots '$T/s1/app/loopster/loopster.log' '$T/s2/app/loopster/loopster.log'"
check "policy: the waiting runner shows kind slot in .state/wait and logs the wait; both finish, no heartbeat or wait file left" bash -c "grep -qx kind=slot '$T/sl1.wait' && grep -qx 'reason=waiting for a machine slot (1 of 1 busy)' '$T/sl1.wait' && cat '$T'/s[12]/app/loopster/loopster.log | grep -q 'waiting for a machine slot (1 of 1 busy); rank 0 in the machine policy' && cat '$T'/s[12]/app/loopster/loopster.log | grep -q 'machine slot 0 of 1 taken after waiting' && [ -z \"\$(ls -A '$T/sl1/slots/waiting')\" ] && [ ! -e '$T/s1/app/loopster/.state/wait' ] && [ ! -e '$T/s2/app/loopster/.state/wait' ] && [ \"\$(cat '$T'/s[12]/app/loopster/archive/*-sl/TASKS.md | grep -c '^- \\[x\\]')\" -eq 4 ]"
# priority: slot 0 held by an outside holder; the low-ranked runner waits first, the high-ranked one later; on
# release the high-ranked one gets the slot
rm -f "$T/sl/times"; mkdir -p "$T/sl2/slots"
sl_repo "$T/s3/app" "$T/sl1.md"; sl_repo "$T/s4/app" "$T/sl1.md"; slo="$(sl_id "$T/s3/app")"; shi="$(sl_id "$T/s4/app")"
printf '{"version": 1, "max_active_workers": 1, "priority": ["%s", "%s"]}\n' "$shi" "$slo" >"$T/sl2/policy.json"
flock "$T/sl2/slots/slot-0.lock" bash -c "while [ ! -e '$T/sl2/release' ]; do sleep 0.2; done" & shold=$!
sleep 0.5; sl_start "$T/s3/app" "$T/sl2/policy.json"; sp1=$!
waitfor 20 grep -q 'waiting for a machine slot (1 of 1 busy); rank 1' "$T/s3/app/loopster/loopster.log"
sl_start "$T/s4/app" "$T/sl2/policy.json"; sp2=$!
waitfor 20 grep -q 'waiting for a machine slot (1 of 1 busy); rank 0' "$T/s4/app/loopster/loopster.log"; sleep 1.5
touch "$T/sl2/release"; wait "$shold"; wait "$sp1" "$sp2"; slr="$(cat "$T/s3/app.rc" "$T/s4/app.rc" | tr '\n' ' ')"
check "policy: priority: the better-ranked waiting runner gets the freed slot first (rc $slr; order $(awk '$1=="start" {printf "%s ", $3}' "$T/sl/times"))" bash -c "[ '$slr' = '0 0 ' ] && [ \"\$(awk '\$1==\"start\" {printf \"%s \", \$3}' '$T/sl/times')\" = 's4 s3 ' ] && grep -q 'machine policy: max_active_workers=1, rank 1 ($slo)' '$T/s3/app/loopster/loopster.log'"
# a fresh heartbeat of a better-ranked live runner holds; once stale (> 2 min) it is ignored
mkdir -p "$T/sl3/slots/waiting"; sl_repo "$T/s5/app" "$T/sl1.md"; s5id="$(sl_id "$T/s5/app")"
printf '{"version": 1, "max_active_workers": 1, "priority": ["zz-better", "%s"]}\n' "$s5id" >"$T/sl3/policy.json"
bash -c 'sleep 60; :' runner.sh & sdum=$!
printf 'pid=%s\nrepo=/nowhere\nsince=%s\nrank=0\n' "$sdum" "$(date +%s)" >"$T/sl3/slots/waiting/zz-better"
sl_start "$T/s5/app" "$T/sl3/policy.json"; sp1=$!
waitfor 20 grep -qsx 'reason=waiting for a machine slot (zz-better ranks higher)' "$T/s5/app/loopster/.state/wait"; cp "$T/s5/app/loopster/.state/wait" "$T/sl3.wait" 2>/dev/null
sleep 1; sl3n="$(grep -c '^start' "$T/sl/times")"; touch -d '3 minutes ago' "$T/sl3/slots/waiting/zz-better"; wait "$sp1"; kill "$sdum" 2>/dev/null
check "policy: a fresh better-ranked heartbeat holds the runner (kind slot); a stale one is ignored, the program finishes (rc $(cat "$T/s5/app.rc"))" bash -c "[ \"\$(cat '$T/s5/app.rc')\" = 0 ] && [ '$sl3n' = 2 ] && grep -qx kind=slot '$T/sl3.wait' && grep -q 'machine slot 0 of 1 taken after waiting' '$T/s5/app/loopster/loopster.log' && [ -e '$T/sl3/slots/waiting/zz-better' ] && [ ! -e '$T/sl3/slots/waiting/$s5id' ]"
# an invalid policy: no limits, one log line over two attempts
mkdir -p "$T/sl4"; echo '{"max_active_workers": "lots"}' >"$T/sl4/policy.json"; sl_repo "$T/s6/app" "$T/sl.md"
(cd "$T/s6/app" && LOOPSTER_POLICY="$T/sl4/policy.json" SL_DIR="$T/sl" SL_SLEEP=0 SL_NEXT="$T/bin/fake-claude" LOOPSTER_CLAUDE_BIN="$T/bin/sl-claude" loopster/runner.sh >/dev/null 2>&1); rc=$?
check "policy: an invalid policy means no limits, with one log line (rc $rc)" bash -c "[ $rc = 0 ] && [ \"\$(grep -c 'machine policy: .*invalid: max_active_workers: not a whole number' '$T/s6/app/loopster/loopster.log')\" -eq 1 ] && ! grep -q 'machine slot' '$T/s6/app/loopster/loopster.log' && [ ! -e '$T/sl4/slots' ]"
# a kill releases the slot (flock), and the pid-dir fallback (no flock) leaves no slot dir behind
mkdir -p "$T/sl5"; echo '{"version": 1, "max_active_workers": 1}' >"$T/sl5/policy.json"; sl_repo "$T/s7/app" "$T/sl.md"; cd "$T/s7/app" || exit 1
sl_start "$T/s7/app" "$T/sl5/policy.json" SL_SLEEP=30; sp1=$!
waitfor 20 grep -qs '^worker_pid=' loopster/.state/current && waitfor 10 grep -q 'machine slot 0 of 1 taken' loopster/loopster.log; okill stop; wait "$sp1"
check "policy: an owner kill (stop) releases the slot: free at once, no stand-in left (rc $(cat "$T/s7/app.rc"))" bash -c "[ \"\$(cat '$T/s7/app.rc')\" = 7 ] && flock -n '$T/sl5/slots/slot-0.lock' true && grep -q 'machine slot 0 released' loopster/loopster.log && [ \"\$(ps -A -o args= | grep -c '[s]l-claude')\" = 0 ]"
sl_repo "$T/s8/app" "$T/sl.md"; cd "$T/s8/app" || exit 1
(LOOPSTER_NO_FLOCK=1 LOOPSTER_POLICY="$T/sl5/policy.json" SL_DIR="$T/sl" SL_SLEEP=0 SL_NEXT="$T/bin/fake-claude" LOOPSTER_CLAUDE_BIN="$T/bin/sl-claude" loopster/runner.sh >/dev/null 2>&1); rc=$?
check "policy: without flock(1) a slot is a pid dir, released after each attempt (rc $rc)" bash -c "[ $rc = 0 ] && [ \"\$(grep -c 'machine slot 0 of 1 taken' loopster/loopster.log)\" -eq 2 ] && [ ! -e '$T/sl5/slots/slot-0.d' ]"
# the machine plan_guard joins the platform guard: the stricter (lower) threshold wins
mkdir -p "$T/sl6"; echo '{"version": 1, "plan_guard": {"weekly": 50}}' >"$T/sl6/policy.json"; sl_repo "$T/s9/app" "$T/sl1.md"; cd "$T/s9/app" || exit 1
python3 -B loopster/controls.py set LOOPSTER_GUARD_WEEKLY 70 >/dev/null
printf '{"updated": %s, "seven_day": {"used_percentage": 60, "resets_at": %s}}\n' "$(date +%s)" $(( $(date +%s) + 3600 )) >"$T/sl6/pu.json"
sl_start "$T/s9/app" "$T/sl6/policy.json" LOOPSTER_PLAN_USAGE="$T/sl6/pu.json" SL_SLEEP=0; sp1=$!
waitfor 20 grep -qsx kind=guard loopster/.state/wait; cp loopster/.state/wait "$T/sl6.wait" 2>/dev/null
LOOPSTER_POLICY="$T/sl6/policy.json" LOOPSTER_WEB_STATE="$T/sl6/web" python3 -B loopster/controls.py policy unset plan_guard.weekly >/dev/null; wait "$sp1"
check "policy: machine plan_guard 50 is stricter than the platform's 70: holds (kind guard), the owner-queue line names the policy; unset resumes (rc $(cat "$T/s9/app.rc"))" bash -c "[ \"\$(cat '$T/s9/app.rc')\" = 0 ] && grep -qx kind=guard '$T/sl6.wait' && grep -q 'guard: weekly plan usage 60% >= 50% (machine policy plan_guard.weekly); waiting until' loopster/loopster.log && grep -q \"owner: raise or clear the machine policy's plan_guard.weekly (loopster/controls.py policy set|unset plan_guard.weekly\" loopster/OWNER_QUEUE.md && grep -q 'guard: policy:plan_guard.weekly cleared; resuming' loopster/loopster.log && grep -q 'archived program sl' loopster/loopster.log && [ -z \"\$(git status --short)\" ]"
cd "$T" || exit 1
# the environment probe runs while the runner holds its machine slot (fd 6): a process the probe leaves behind
# (e.g. a database it starts) must not inherit fd 6, or it holds the slot after the runner released it (S017)
pk_out="$(bash -c 'cd "$1" || exit 2; . loopster/lib.sh; eval "$(sed -n "/^env_precheck() {/,/^}/p" loopster/runner.sh)"
  TIMEOUT_BIN=timeout; LOOPSTER_MIN_FREE_MB=0; next_step=S001; ENV_PROBE_STEP=S001
  ENV_PROBE="sleep 20 >/dev/null 2>&1 & echo \$! >\"$2.pid\""
  exec 6>>"$2"; flock -n 6 || exit 3; env_precheck >/dev/null 2>&1; exec 6>&-
  if flock -n "$2" true; then echo free; else echo held; fi; kill "$(cat "$2.pid")" 2>/dev/null' _ "$T/s9/app" "$T/pk.lock" 2>&1)"
check "policy: a process the environment probe leaves running does not hold the machine slot ($pk_out)" test "$pk_out" = free
}

# ==== section web-server: server.py server integration against fixture roots (6)
sec_web_server() {
base_repo
section_env 6
# 6. kit 3.7 server integration (S032): server.py on a free port against fixture roots (LOOPSTER_WEB_ROOTS).
# Writes need the token and a local Origin; a set reaches the overlay and the runner's next attempt; an old-kit
# platform refuses a model change (409); --read-only has no write route (405). Never the real tmux or crontab.
mkdir -p "$T/webbin" "$T/w"; printf '#!/usr/bin/env bash\nexit 1\n' >"$T/webbin/crontab"; chmod +x "$T/webbin/crontab"
cat >"$T/webpost.py" <<'EOF'
import json, sys, urllib.request, urllib.error
url, origin, token, body = sys.argv[1:5]
req = urllib.request.Request(url, data=body.encode(), method="POST", headers={"Content-Type": "application/json"})
if origin: req.add_header("Origin", origin)
if token: req.add_header("X-Loop-Token", token)
try:
    with urllib.request.urlopen(req, timeout=20) as r: print(r.status)
except urllib.error.HTTPError as e: print(e.code)
except Exception as e: print("ERR %s" % type(e).__name__)
EOF
for w in new old; do newrepo "$T/w/$w"; "$KIT/install.sh" "$T/w/$w" >/dev/null 2>&1
  (cd "$T/w/$w" && sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md); done
echo 3.6.0 >"$T/w/old/loopster/KIT_VERSION"; (cd "$T/w/old" && git commit -qm old-kit -- loopster/KIT_VERSION)
printf '# Loop tasks — web\n\n## Context loading\n- none\n\n## T1 — test\n\n- [ ] **S001** Untagged step. Verify: true\n' >"$T/web.md"
(cd "$T/w/new" && loopster/new_program.sh web "$T/web.md" --no-start >/dev/null 2>&1)
wid() { python3 -c "import hashlib,os,sys;r=os.path.realpath(sys.argv[1]);print('%s-%s'%(os.path.basename(r),hashlib.sha1(r.encode()).hexdigest()[:6]))" "$1"; }
wnew="$(wid "$T/w/new")"; wold="$(wid "$T/w/old")"
wport() { python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])'; }
wserve() { env PATH="$T/webbin:$T/tmuxbin:$PATH" LOOPSTER_WEB_ROOTS="$T/w" LOOPSTER_WEB_STATE="$T/web-state" \
  python3 -B "$KIT/web/server.py" --port "$@" >"$T/web.$1.out" 2>&1 & echo $! >"$T/web.$1.pid"; }
wp1="$(wport)"; wserve "$wp1"; waitfor 15 grep -q 'loopster web: http' "$T/web.$wp1.out"
wtok="$(sed -n 's/.*#token=\([A-Za-z0-9_-]*\).*/\1/p' "$T/web.$wp1.out" | head -n 1)"
wurl="http://127.0.0.1:$wp1"; worg="$wurl"
wset() { python3 -I "$T/webpost.py" "$wurl/api/control" "$1" "$2" "{\"p\": \"$3\", \"op\": \"set\", \"key\": \"LOOPSTER_DEFAULT_RUNG\", \"value\": \"haiku-low\"}"; }
check "web: the server prints a token URL on a free port" test -n "$wtok"
[ -n "$wtok" ] || show "$T/web.$wp1.out"
wr1="$(wset "$worg" '' "$wnew")"; wr2="$(wset http://evil.example "$wtok" "$wnew")"; wr3="$(wset '' "$wtok" "$wnew")"
check "web: a POST without a token gets 401 and changes nothing ($wr1)" bash -c "[ '$wr1' = 401 ] && [ ! -e '$T/w/new/loopster/.state/controls.json' ]"
check "web: a POST with a foreign or missing Origin gets 403 ($wr2 $wr3)" bash -c "[ '$wr2' = 403 ] && [ '$wr3' = 403 ] && [ ! -e '$T/w/new/loopster/.state/controls.json' ]"
wr4="$(wset "$worg" "$wtok" "$wnew")"; wr5="$(wset "$worg" "$wtok" "$wold")"
check "web: set with token and Origin gives 200 and reaches the overlay ($wr4)" bash -c "[ '$wr4' = 200 ] && python3 -c 'import json,sys;d=json.load(open(sys.argv[1]));sys.exit(0 if \"haiku-low\" in json.dumps(d) and \"LOOPSTER_DEFAULT_RUNG\" in json.dumps(d) else 1)' '$T/w/new/loopster/.state/controls.json'"
check "web: an old-kit platform refuses a model change with 409 (needs kit 3.7) ($wr5)" bash -c "[ '$wr5' = 409 ] && [ ! -e '$T/w/old/loopster/.state/controls.json' ]"
cd "$T/w/new" || exit 1
: >"$T/web.args"; FAKE_ARGS="$T/web.args" LOOPSTER_CLAUDE_BIN="$T/bin/json-claude" loopster/runner.sh >/dev/null 2>&1; rc=$?
check "web: the fixture runner's next attempt runs on the rung set through the API (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q -- '--model haiku --effort low' '$T/web.args'"
cd "$T" || exit 1
wp2="$(wport)"; wserve "$wp2" --read-only; waitfor 15 grep -q 'loopster web: http' "$T/web.$wp2.out"
check "web: --read-only prints no token and gives 405 on POST" bash -c "! grep -q '#token=' '$T/web.$wp2.out' && [ \"\$(python3 -I '$T/webpost.py' 'http://127.0.0.1:$wp2/api/control' 'http://127.0.0.1:$wp2' '$wtok' '{\"p\": \"$wnew\", \"op\": \"set\", \"key\": \"LOOPSTER_DEFAULT_RUNG\", \"value\": \"opus-high\"}')\" = 405 ]"
for w in "$wp1" "$wp2"; do kill "$(cat "$T/web.$w.pid")" 2>/dev/null; done
waitfor 10 bash -c "! kill -0 $(cat "$T/web.$wp1.pid") 2>/dev/null && ! kill -0 $(cat "$T/web.$wp2.pid") 2>/dev/null"
check "web: both servers stopped (no leftover process)" bash -c "! kill -0 $(cat "$T/web.$wp1.pid") 2>/dev/null && ! kill -0 $(cat "$T/web.$wp2.pid") 2>/dev/null"
}

# ==== section config: kit 4.0 machine config: parsed, never run; setup --dry-run (5 config)
sec_config() {
base_repo
section_env 6
# 5. kit 4.0 machine config (GENERALIZE §§ 2-4): parsed, never run; the environment wins over the file.
printf '# c\nLOOPSTER_WEB_PORT=9123\r\nLOOPSTER_SSH_HINT="me@box"\nLOOPSTER_PERF_ROOT=$(touch %s/cfg-pwn)\n' "$T" >"$T/cfg.env"
cv="$(LOOPSTER_DIR="$T" LOOPSTER_CONFIG="$T/cfg.env" bash -c ". '$KIT/lib.sh'; loop_config_get LOOPSTER_WEB_PORT 1; loop_config_get LOOPSTER_SSH_HINT; loop_config_get LOOPSTER_NONE dflt; LOOPSTER_WEB_PORT=7 loop_config_get LOOPSTER_WEB_PORT 1; loop_config_get LOOPSTER_PERF_ROOT")"
check "config: loop_config_get reads the file, the environment wins, defaults apply" bash -c "[ \"\$(printf '%s\n' \"\$1\" | head -n 4 | tr '\n' ' ')\" = '9123 me@box dflt 7 ' ]" _ "$cv"
check "config: a \$(...) value is a literal and never runs" bash -c "[ ! -e '$T/cfg-pwn' ] && printf '%s\n' \"\$1\" | tail -n 1 | grep -qF '\$(touch'" _ "$cv"
check "config: config.py agrees with lib.sh" bash -c "[ \"\$(LOOPSTER_CONFIG='$T/cfg.env' python3 -B '$KIT/config.py' LOOPSTER_WEB_PORT LOOPSTER_SSH_HINT)\" = \"\$(printf 'LOOPSTER_WEB_PORT=9123\nLOOPSTER_SSH_HINT=me@box')\" ]"
# setup.sh (source tree only): --dry-run writes nothing; an upgrade from 3.x writes config.env 0600 once; fresh gets none
if [ -f "$KIT/../setup.sh" ] && [ -f "$KIT/../claude-md/loopster-block.md" ]; then
  sh_home="$T/cfg-home"; mkdir -p "$sh_home/loop-kit"; echo 3.9.0 >"$sh_home/loop-kit/VERSION"
  printf '# mine\n' >"$sh_home/CLAUDE.md"; cp "$sh_home/CLAUDE.md" "$T/cfg-md.before"
  (unset LOOPSTER_CONFIG LOOPSTER_HOME LOOP_CONFIG LOOP_KIT_HOME; LOOPSTER_BIN_DIR="$T/cfg-bin" CLAUDE_CONFIG_DIR="$sh_home" "$KIT/../setup.sh" --dry-run) >"$T/cfg-dry.out" 2>&1  # names: old
  check "config: setup --dry-run prints LOOPSTER_TZ=+3, the kit home move and the block diff, writes nothing" bash -c "grep -qx 'LOOPSTER_TZ=+3' '$T/cfg-dry.out' && grep -q '^kit home: would move ' '$T/cfg-dry.out' && grep -q '^+<!-- loopster:begin -->' '$T/cfg-dry.out' && [ ! -e '$sh_home/loop-kit/config.env' ] && [ ! -e '$sh_home/loopster' ] && cmp -s '$sh_home/CLAUDE.md' '$T/cfg-md.before' && [ \"\$(ls '$sh_home/loop-kit')\" = VERSION ]"
  (unset LOOPSTER_CONFIG LOOPSTER_HOME LOOP_CONFIG LOOP_KIT_HOME; LOOPSTER_BIN_DIR="$T/cfg-bin" CLAUDE_CONFIG_DIR="$sh_home" "$KIT/../setup.sh" --no-test) >"$T/cfg-setup1.out" 2>&1  # names: old
  check "config: setup over 3.x writes config.env 0600 with only LOOPSTER_TZ=+3" bash -c "[ \"\$(stat -c %a '$sh_home/loopster/config.env' 2>/dev/null || stat -f %Lp '$sh_home/loopster/config.env')\" = 600 ] && [ \"\$(grep -v '^#' '$sh_home/loopster/config.env')\" = 'LOOPSTER_TZ=+3' ] && [ -f '$sh_home/loopster/config.env.example' ] && [ -f '$sh_home/loopster/config.py' ]"
  check "setup: an old kit home moves to <claude home>/loopster and the old path is a link to it" bash -c "[ -L '$sh_home/loop-kit' ] && [ \"\$(readlink '$sh_home/loop-kit')\" = loopster ] && [ -d '$sh_home/loopster' ] && [ ! -L '$sh_home/loopster' ] && grep -q '^moved .*loop-kit to ' '$T/cfg-setup1.out'"
  echo 'LOOP_TZ=+5' >"$sh_home/loopster/config.env"; echo 3.9.0 >"$sh_home/loopster/VERSION"  # names: old (a 4.8 config.env)
  printf '# mine\n\nUse the loop-status skill.\n\n<!-- loop-kit:begin -->\nold block\n<!-- loop-kit:end -->\n' >"$sh_home/CLAUDE.md"  # names: old (a 4.8 block)
  (unset LOOPSTER_CONFIG LOOPSTER_HOME LOOP_CONFIG LOOP_KIT_HOME; LOOPSTER_BIN_DIR="$T/cfg-bin" CLAUDE_CONFIG_DIR="$sh_home" "$KIT/../setup.sh" --no-test) >"$T/cfg-setup2.out" 2>&1  # names: old
  check "setup: a 4.8 <!-- loop-kit:begin --> block becomes the Loopster block; an old skill name outside it is left and reported with the new line" bash -c "[ \"\$(grep -c '^<!-- loopster:begin -->\$' '$sh_home/CLAUDE.md')\" = 1 ] && ! grep -q 'loop-kit:begin\|^old block' '$sh_home/CLAUDE.md' && grep -qx 'Use the loop-status skill.' '$sh_home/CLAUDE.md' && grep -qF 'CLAUDE.md line 3 names the old \"loop-status\"' '$T/cfg-setup2.out' && grep -qF 'replace that line with: Use the loopster-status skill.' '$T/cfg-setup2.out'"  # names: old
  check "config: a second setup keeps config.env (old LOOP_* keys renamed, before kept as .bak) and the kit home link (no second move)" bash -c "[ \"\$(cat '$sh_home/loopster/config.env')\" = 'LOOPSTER_TZ=+5' ] && [ \"\$(cat '$sh_home/loopster/config.env.bak')\" = 'LOOP_TZ=+5' ] && grep -q '^config.env: old LOOP_' '$T/cfg-setup2.out' && [ -L '$sh_home/loop-kit' ] && ! grep -q '^moved ' '$T/cfg-setup2.out' && ! grep -q 'both exist' '$T/cfg-setup2.out'"
  mkdir -p "$T/cfg-fresh" "$T/cfg-bin"; ln -s /nowhere "$T/cfg-bin/loop-kit"   # an earlier install's old-name link
  (unset LOOPSTER_CONFIG LOOPSTER_HOME LOOP_CONFIG LOOP_KIT_HOME; LOOPSTER_BIN_DIR="$T/cfg-bin" CLAUDE_CONFIG_DIR="$T/cfg-fresh" "$KIT/../setup.sh" --no-test) >"$T/cfg-setup3.out" 2>&1  # names: old
  check "setup: loopster linked into LOOPSTER_BIN_DIR, SOURCE recorded, PATH hint printed" bash -c "[ \"\$(readlink '$T/cfg-bin/loopster')\" = '$T/cfg-fresh/loopster/bin/loopster' ] && [ \"\$(cat '$T/cfg-fresh/loopster/SOURCE')\" = \"\$(cd '$KIT/..' && pwd)\" ] && grep -qF 'is not on your PATH' '$T/cfg-setup3.out' && '$T/cfg-bin/loopster' --help | grep -q '^  uninstall' && [ ! -e '$T/cfg-fresh/loop-kit' ]"
  check "setup: the old loop-kit link runs the alias launcher: same help, one notice a day" bash -c "[ \"\$(readlink '$T/cfg-bin/loop-kit')\" = '$T/cfg-fresh/loopster/bin/loop-kit' ] && env -u LOOPSTER_HOME -u LOOP_KIT_HOME CLAUDE_CONFIG_DIR='$T/cfg-fresh' '$T/cfg-bin/loop-kit' --help 2>'$T/cfg-alias1.err' | grep -q '^  uninstall' && grep -qx 'Loopster: \"loop-kit\" is now \"loopster\"; the old name works until Loopster 5.0.' '$T/cfg-alias1.err' && env -u LOOPSTER_HOME -u LOOP_KIT_HOME CLAUDE_CONFIG_DIR='$T/cfg-fresh' '$T/cfg-bin/loop-kit' --help 2>&1 >/dev/null | wc -c | grep -qx 0"
  check "setup: skills loopster-program and loopster-status (name lines rewritten), the old names as redirect skills, the <!-- loopster:begin --> block" bash -c "grep -qx 'name: loopster-program' '$T/cfg-fresh/skills/loopster-program/SKILL.md' && grep -qx 'name: loopster-status' '$T/cfg-fresh/skills/loopster-status/SKILL.md' && grep -q 'names: old-file' '$T/cfg-fresh/skills/loop-program/SKILL.md' && grep -q 'names: old-file' '$T/cfg-fresh/skills/loop-status/SKILL.md' && grep -qx '<!-- loopster:begin -->' '$T/cfg-fresh/CLAUDE.md' && ! grep -q 'loop-kit:begin' '$T/cfg-fresh/CLAUDE.md'"  # names: old
  check "config: a fresh install gets no config.env, only the example" bash -c "[ -f '$T/cfg-fresh/loopster/VERSION' ] && [ ! -e '$T/cfg-fresh/loopster/config.env' ] && [ -f '$T/cfg-fresh/loopster/config.env.example' ]"
  # OWNER-UX § 6g: the Docs viewer's pages are exactly the export allowlist's public pages plus images/, never
  # docs/release, docs/web or docs/reviews (nor a docs page the allowlist leaves out)
  if [ -f "$KIT/../tools/export_manifest.txt" ]; then
    { sed -n 's|^+ docs/\([A-Za-z0-9_-]*\.md\)$|\1|p' "$KIT/../tools/export_manifest.txt"; echo images; } | LC_ALL=C sort >"$T/cfg-docs.want"
    (cd "$T/cfg-fresh/loopster/docs" 2>/dev/null && ls -A) | LC_ALL=C sort >"$T/cfg-docs.got"
    check "setup: <kit home>/docs holds the allowlisted public pages and images only" bash -c "cmp -s '$T/cfg-docs.want' '$T/cfg-docs.got' && [ -f '$T/cfg-fresh/loopster/docs/README.md' ] && [ ! -e '$T/cfg-fresh/loopster/docs/release' ]"
  fi
  (unset LOOPSTER_CONFIG LOOPSTER_HOME LOOP_CONFIG LOOP_KIT_HOME; LOOPSTER_BIN_DIR="$T/cfg-bin" CLAUDE_CONFIG_DIR="$T/cfg-fresh" "$KIT/../setup.sh" --no-test --from-plugin) >"$T/cfg-setup4.out" 2>&1  # names: old
  check "setup --from-plugin: kit and block installed, script-installed skills removed (the plugin provides them)" bash -c "grep -q 'skills: from the plugin' '$T/cfg-setup4.out' && [ ! -e '$T/cfg-fresh/skills/loopster-program' ] && [ ! -e '$T/cfg-fresh/skills/loopster-status' ] && [ ! -e '$T/cfg-fresh/skills/loop-program' ] && grep -qF 'loopster:program' '$T/cfg-fresh/CLAUDE.md'"
fi
# 4.9 settings rename (RENAME.md §§ 4-5): an old LOOP_* name keeps working until 5.0 (old only, new only, both: new
# wins, unset), in the environment (lib.sh), in models.conf (loopster_conf_text) and in config.env (loop_config_get);
# workers get each LOOPSTER_* variable under its old name too (loopster_old_env).  names: old (the whole block)
cf_env() { env -u LOOP_TZ -u LOOPSTER_TZ -u LOOPSTER_ALIAS_LOG LOOPSTER_DIR="$T" LOOPSTER_HOME="$T/cf-kh" LOOPSTER_CONFIG="$T/cf.env" "$@" bash -c ". '$KIT/lib.sh'; printf '%s|' \"\${LOOPSTER_TZ-unset}\"; loop_config_get LOOPSTER_TZ none" 2>"$T/cf.err"; }
mkdir -p "$T/cf-kh"; : >"$T/cf.env"
cv="$(cf_env LOOP_TZ=+1; cf_env LOOPSTER_TZ=+2; cf_env LOOP_TZ=+1 LOOPSTER_TZ=+2; cf_env)"
check "settings: environment, old only / new only / both (new wins) / unset" bash -c "[ \"\$(printf '%s' \"\$1\" | tr '\n' ' ')\" = '+1|+1 +2|+2 +2|+2 unset|none' ]" _ "$cv"
rm -f "$T/cf-kh/alias-notices.json"; cf_env LOOP_TZ=+1 >/dev/null
check "settings: an old environment variable prints the rename notice once a day" bash -c "grep -qx 'Loopster: \"LOOP_TZ\" is now \"LOOPSTER_TZ\"; the old name works until Loopster 5.0.' '$T/cf.err' && grep -q '\"LOOP_TZ\"' '$T/cf-kh/alias-notices.json' && { env LOOP_TZ=+1 LOOPSTER_HOME='$T/cf-kh' bash -c \". '$KIT/lib.sh'\" 2>&1 | wc -c | grep -qx 0; }"
cv=""; for t in 'LOOP_TZ=+1' 'LOOPSTER_TZ=+2' 'LOOP_TZ=+1\nLOOPSTER_TZ=+2' '# none'; do printf "$t\n" >"$T/cf.env"; cv="$cv$(cf_env)"$'\n'; done
check "settings: config.env, old only / new only / both (new wins) / unset" bash -c "[ \"\$(printf '%s' \"\$1\" | tr '\n' ' ')\" = 'unset|+1 unset|+2 unset|+2 unset|none ' ]" _ "$cv"
cv=""; for t in 'LOOP_SELFTEST_M=4' 'export LOOPSTER_SELFTEST_M=5' 'LOOP_SELFTEST_M=4\nLOOPSTER_SELFTEST_M=5' '# none'; do
  printf "$t\n" >"$T/cf.conf"; cv="$cv$(env -u LOOP_SELFTEST_M -u LOOPSTER_SELFTEST_M bash -c ". '$KIT/aliases.sh'; eval \"\$(loopster_conf_text '$T/cf.conf')\"; echo \"\${LOOPSTER_SELFTEST_M-unset} \${LOOP_SELFTEST_M-unset}\"")"$'\n'
done
check "settings: models.conf, old only / new only / both (new wins) / unset" bash -c "[ \"\$(printf '%s' \"\$1\" | tr '\n' ',')\" = '4 unset,5 unset,5 unset,unset unset,' ]" _ "$cv"
cv="$(bash -c ". '$KIT/aliases.sh'; loopster_old_env LOOPSTER_STEP_ID=S001 LOOPSTER_HOME=/kh OTHER=1; printf '%s ' \"\${LOOPSTER_OLD_ENV[@]}\"; loopster_setting_new LOOP_ENV_FAULT; loopster_setting_new SOFT_LIMIT || echo none")"
check "settings: workers get the old names too; the rule and its exceptions" bash -c "[ \"\$(printf '%s' \"\$1\" | tr '\n' ' ')\" = 'LOOP_STEP_ID=S001 LOOP_KIT_HOME=/kh LOOPSTER_ENV_FAULT none' ]" _ "$cv"

}

# ==== section verification: runner verification: Verify: commands, [~] and steps ticked by another worker (5b verify)
sec_verification() {
base_repo
section_env 6
# 5b. kit 4.0 runner verification in runner.sh (S030, FEATURES § 2.7): a worker that weakens its Verify: to
# `true` and ticks a step whose original command check fails → the runner reopens it (runner commit, note,
# FAILED entry, verify_failed attempt, escalation, owner-queue line for the changed wording, no `step done:`);
# the retry passes; a prose clause whose verifier session gives no verdict → `verify error:` and the step stays done.
cat >"$T/bin/vfy-claude" <<'EOF'
#!/usr/bin/env bash
case " $* " in *" --tools "*) echo "I looked around."; exit 0 ;; esac
n=$(( $(cat "$VFY_N" 2>/dev/null || echo 0) + 1 )); echo $n >"$VFY_N"
if [ $n -eq 1 ]; then sed 's/Verify: `test -f done1` passes/Verify: `true`/' loopster/TASKS.md >loopster/TASKS.md.t && mv loopster/TASKS.md.t loopster/TASKS.md; fi
if [ $n -ge 2 ]; then echo ok >done1; git add done1; fi
exec "$FAKE_CLAUDE" "$@"
EOF
chmod +x "$T/bin/vfy-claude"
newrepo "$T/vfy/app"; "$KIT/install.sh" "$T/vfy/app" >/dev/null 2>&1
(cd "$T/vfy/app" && sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md)
printf '# Loop tasks — vfy\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:sonnet-medium} One. Verify: `test -f done1` passes\n- [ ] **S002** {rung:sonnet-medium} Two. Verify: the docs say so\n' >"$T/vfy.md"
(cd "$T/vfy/app" && loopster/new_program.sh vfy "$T/vfy.md" --no-start >/dev/null 2>&1 \
  && LOOPSTER_VERIFY=full LOOPSTER_CLAUDE_BIN="$T/bin/vfy-claude" FAKE_CLAUDE="$T/bin/fake-claude" VFY_N="$T/vfy.n" loopster/runner.sh >/dev/null 2>&1); rc=$?
VL="$T/vfy/app/loopster/loopster.log"; VA="$(ls -d "$T"/vfy/app/loopster/archive/*-vfy 2>/dev/null | head -n 1)"
check "verify: install.sh ships loopster/engine/verify.py and loopster/VERIFY_PROMPT.md" bash -c "[ -f '$T/vfy/app/loopster/engine/verify.py' ] && [ -f '$T/vfy/app/loopster/VERIFY_PROMPT.md' ]"
check "verify: a failed check reopens the step: 'verify failed:', escalation, no step done: before the retry passes (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(cat '$T/vfy.n')\" -eq 3 ] && grep -q 'verify failed: S001 — \`test -f done1\` → .*; reopened' '$VL' && grep -q 'step S001 not finished on sonnet-medium; next attempt escalates to' '$VL' && [ \"\$(grep -c 'step done: S001 ' '$VL')\" -eq 1 ] && awk '/verify failed: S001/{f=1} /verify passed: S001 — 1 checks/{p=f} /step done: S001 /{d=p} END{exit !d}' '$VL'"
check "verify: one runner commit unticks S001 with the verifier note and a FAILED PROGRESS entry" bash -c "cd '$T/vfy/app' && [ \"\$(git log --format=%s | grep -cx 'chore(loopster): verifier reopened S001 \\[S001\\]')\" -eq 1 ] && git show \$(git log --format=%h --grep='verifier reopened S001' | head -n 1) -- loopster/TASKS.md | grep -q '^-- \\[x\\] \\*\\*S001\\*\\*' && grep -q '^  - Note from verifier (.*): \`test -f done1\` → .*; output in loopster/.state/verify/S001.log\$' '$VA/TASKS.md' && grep -q '^### S001 — FAILED — ' '$VA/PROGRESS.md'"
check "verify: the worker's reworded Verify: is ignored, logged and queued for the owner" bash -c "grep -q 'verify: S001 wording changed by the worker; the original wording is used' '$VL' && grep -q '· S001 Verify: wording changed by the worker · vfy S001 · owner:' '$T/vfy/app/loopster/OWNER_QUEUE.md'"
check "verify: a verifier session with no verdict is 'verify error:' and the step stays done" bash -c "grep -q 'verify error: S002 — ' '$VL' && grep -q 'step done: S002 ' '$VL' && grep -q '^- \\[x\\] \\*\\*S002\\*\\*' '$VA/TASKS.md' && [ -z \"\$(cd '$T/vfy/app' && git status --short)\" ]"
check "verify: metrics record verify_failed/pass/error attempts and one kind=verify session record" python3 -c "
import json; r=[json.loads(l) for l in open('$VA/metrics.jsonl')]
a=[(x['step'],x['outcome'],x.get('verify')) for x in r if not x.get('kind')]
assert a==[('S001','verify_failed','fail'),('S001','done','pass'),('S002','done','error')], a
k=[x for x in r if x.get('kind')]
assert len(k)==1 and k[0]['kind']=='verify' and k[0]['step']=='S002' and k[0]['result']=='error', k"
check "verify: status.py shows the verify marks per attempt" bash -c "cd '$T/vfy/app' && python3 loopster/status.py --all-steps 2>/dev/null | grep -E '^\| *S001 ' | grep -q 'done ✗✓'"

# 5b (S035b). A worker cannot skip its check through loopster/TASKS.md: attempt 1 marks its own step `[~]` with a
# failing check (verified and reopened like `[x]`); attempt 2 does S001 and also ticks S002 (S002 unticked in
# its own runner commit with a Note from verifier, then run and verified on its own attempt).
cat >"$T/bin/vtk-claude" <<'EOF'
#!/usr/bin/env bash
case " $* " in *" --tools "*) echo "I looked around."; exit 0 ;; esac
n=$(( $(cat "$VTK_N" 2>/dev/null || echo 0) + 1 )); echo $n >"$VTK_N"
if [ $n -eq 1 ]; then
  sed 's/^- \[ \] \*\*S001\*\*/- [~] **S001**/' loopster/TASKS.md >loopster/TASKS.md.t && mv loopster/TASKS.md.t loopster/TASKS.md
  git commit -qm defer -- loopster/TASKS.md; echo STEP_DONE; exit 0
fi
if [ $n -eq 2 ]; then
  echo ok >d1; git add d1
  sed 's/^- \[ \] \*\*S002\*\*/- [x] **S002**/' loopster/TASKS.md >loopster/TASKS.md.t && mv loopster/TASKS.md.t loopster/TASKS.md
fi
if [ $n -ge 3 ]; then echo ok >d2; git add d2; fi
exec "$FAKE_CLAUDE" "$@"
EOF
chmod +x "$T/bin/vtk-claude"
newrepo "$T/vtk/app"; "$KIT/install.sh" "$T/vtk/app" >/dev/null 2>&1
(cd "$T/vtk/app" && sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md)
printf '# Loop tasks — vtk\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:sonnet-medium} One. Verify: `test -f d1` passes\n- [ ] **S002** {rung:sonnet-medium} Two. Verify: `test -f d2` passes\n- [ ] **S003** {rung:sonnet-medium} Three. Verify: `true`\n' >"$T/vtk.md"
(cd "$T/vtk/app" && loopster/new_program.sh vtk "$T/vtk.md" --no-start >/dev/null 2>&1 \
  && LOOPSTER_VERIFY=commands LOOPSTER_CLAUDE_BIN="$T/bin/vtk-claude" FAKE_CLAUDE="$T/bin/fake-claude" VTK_N="$T/vtk.n" loopster/runner.sh >/dev/null 2>&1); rc=$?
KL="$T/vtk/app/loopster/loopster.log"; KA="$(ls -d "$T"/vtk/app/loopster/archive/*-vtk 2>/dev/null | head -n 1)"
check "verify: a worker-written [~] with a failing check is verified and reopened (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q 'verify failed: S001 — \`test -f d1\` → .*; reopened' '$KL' && cd '$T/vtk/app' && git show \$(git log --format=%h --grep='verifier reopened S001 \\[S001\\]' | head -n 1) -- loopster/TASKS.md | grep -q '^-- \\[~\\] \\*\\*S001\\*\\*'"
check "verify: a step ticked by another step's worker is unticked in a runner commit with a note" bash -c "grep -q \"verify: S002 ticked by S001's worker; reopened\" '$KL' && cd '$T/vtk/app' && [ \"\$(git log --format=%s | grep -cx 'chore(loopster): verifier reopened S002 \\[S001\\]')\" -eq 1 ] && grep -q \"^  - Note from verifier (.*): ticked during S001's attempt, not verified\$\" '$KA/TASKS.md'"
check "verify: the unticked step then runs and is verified on its own attempt" bash -c "[ \"\$(cat '$T/vtk.n')\" -eq 4 ] && awk '/ticked by S001.s worker; reopened/{f=1} /verify passed: S002 — 1 checks/{p=f} /step done: S002 /{d=p} END{exit !d}' '$KL' && [ \"\$(grep -c 'step done: S002 ' '$KL')\" -eq 1 ] && grep -q '^- \\[x\\] \\*\\*S003\\*\\*' '$KA/TASKS.md' && [ -z \"\$(cd '$T/vtk/app' && git status --short)\" ]"

}

# ==== section parallel: parallel steps in worktrees: dispatch, handoff records, per-worker caps (5c parallel)
sec_parallel() {
base_repo
section_env 6
# 5c. kit 4.1 parallel mode in runner.sh (S003, FEATURES § 5.6, § 5.7): with LOOPSTER_PARALLEL=2 two `par` steps run
# at once, each in its worktree, told its step and worktree in the prompt and the environment; the runner records each
# handoff in a `chore(loopster): record <id> [<id>]` commit, logs `dispatch:` and ` · worker=w<n>` lines and writes the
# worker fields into metrics; a barrier then runs alone on the main tree. Each worker has its own safety cap. At the
# LOOPSTER_PARALLEL=1 the same program runs in 3.x order: no dispatch line, no worker suffix, no worktree.
cat >"$T/bin/par-claude" <<'EOF'
#!/usr/bin/env bash
if [ "${LOOPSTER_PARALLEL_WORKER:-}" != 1 ]; then echo "serial $(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o 'S[0-9]*' | head -n 1)" >>"$FAKE_ARGS"; v="FAKE_SECS_$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o 'S[0-9]*' | head -n 1)"; [ -n "${!v:-${FAKE_STEP_SECS:-}}" ] && sleep "${!v:-$FAKE_STEP_SECS}"; exec "$FAKE_CLAUDE" "$@"; fi
id="$LOOPSTER_STEP_ID"; p=0; case "$2" in *"Parallel mode"*"step $id"*"$LOOPSTER_WORKTREE"*) p=1 ;; esac
echo "$id start $(date +%s) cwd=$PWD wt=$LOOPSTER_WORKTREE prompt=$p" >>"$FAKE_ARGS"
[ "$id" = "${FAKE_LIMIT:-}" ] && [ ! -f "$FAKE_LIMIT_DONE" ] && { : >"$FAKE_LIMIT_DONE"; echo "You've hit your limit"; exit 1; }
if [ "$id" = "${FAKE_SLOW:-}" ] && [ ! -f "$FAKE_SLOW_DONE" ]; then : >"$FAKE_SLOW_DONE"; sleep 30; fi
v="FAKE_SECS_$id"; sleep "${!v:-${FAKE_STEP_SECS:-2}}"; [ "$id" = "${FAKE_LATE:-}" ] && sleep 3
[ -n "${FAKE_SHARED:-}" ] && { echo "$id" >shared.txt; git add shared.txt; }
[ "$id" = "${FAKE_TASKS_EDIT:-}" ] && { echo '- [ ] **S099** sneaked in' >>loopster/TASKS.md; git add loopster/TASKS.md; }
echo "$id" >"out-$id.txt"; git add "out-$id.txt" && git commit -qm "feat: $id [$id]"
mkdir -p loopster/.state/handoff
printf 'status: DONE\nmarker: STEP_DONE %s\n--- progress\n### %s — DONE — 2026-12-05 10:12 UTC\n- Did: out-%s.txt\n- Verified: true\n- Commit: see git log\n- Handoff: none\n' "$id" "$id" "$id" >"loopster/.state/handoff/$id.md"
echo "STEP_DONE $id"
EOF
chmod +x "$T/bin/par-claude"
par_repo() { # <dir> <program> [<S002 Verify: clause>]: an installed repository with two `par` steps and a barrier, the program installed
  newrepo "$1"; "$KIT/install.sh" "$1" >/dev/null 2>&1
  (cd "$1" && sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md)
  printf '# Loop tasks — %s\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:sonnet-high est:1m par} One. Verify: true\n- [ ] **S002** {rung:sonnet-high est:1m par} Two. Verify: %s\n- [ ] **S003** {rung:sonnet-high est:1m} Three. Verify: true\n' "$2" "${3:-true}" >"$T/$2.md"
  (cd "$1" && loopster/new_program.sh "$2" "$T/$2.md" --no-start >/dev/null 2>&1)
}
met() { python3 -c "import json,sys; r=[json.loads(l) for l in open(sys.argv[1]) if l.strip()]; sys.exit(0 if ($2) else 1)" "$1"; }
par_repo "$T/par/app" par
: >"$FAKE_ARGS"
(cd "$T/par/app" && LOOPSTER_PARALLEL=2 LOOPSTER_CLAUDE_BIN="$T/bin/par-claude" loopster/runner.sh >/dev/null 2>&1); rc=$?
PL="$T/par/app/loopster/loopster.log"; PA="$(ls -d "$T"/par/app/loopster/archive/*-par 2>/dev/null | head -n 1)"; PM="$PA/metrics.jsonl"; [ -f "$PM" ] || PM="$T/par/app/loopster/metrics.jsonl"
check "parallel: two par steps dispatched to two workers, then the barrier alone (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q 'dispatch: S001 → w1 (sonnet-high)' '$PL' && grep -q 'dispatch: S002 → w2 (sonnet-high)' '$PL' && ! grep -q 'dispatch: S003' '$PL' && grep -qx 'serial S003' '$FAKE_ARGS'" || show "$PL" "$FAKE_ARGS"
check "parallel: each worker ran in its worktree, told its step and worktree in the prompt" bash -c "grep -q '^S001 start .* cwd=$T/par/app/loopster/.worktrees/S001 wt=$T/par/app/loopster/.worktrees/S001 prompt=1\$' '$FAKE_ARGS' && grep -q '^S002 start .* cwd=$T/par/app/loopster/.worktrees/S002 wt=$T/par/app/loopster/.worktrees/S002 prompt=1\$' '$FAKE_ARGS'" || show "$FAKE_ARGS"
check "parallel: the two attempts overlapped and carry worker, parallel, worktree and merge in metrics" met "$PM" "len([x for x in r if x.get('outcome')=='done'])==3 and (lambda a,b: a['started']<b['ended'] and b['started']<a['ended'])(*[x for x in r if x['step'] in ('S001','S002')]) and sorted(x.get('worker') for x in r if x['step']!='S003')==['w1','w2'] and all(x.get('parallel')==2 and x.get('worktree') is True and x.get('merge')=='ff' for x in r if x['step']!='S003') and not any('worker' in x for x in r if x['step']=='S003')" || show "$PM"
check "parallel: the runner records each handoff in its own commit; the code landed; worktrees and branches gone" bash -c "cd '$T/par/app' && [ \"\$(git log --format=%s | grep -cx 'chore(loopster): record S00[12] \\[S00[12]\\]')\" -eq 2 ] && test -f out-S001.txt && test -f out-S002.txt && grep -q '^### S001 — DONE — ' '$PA/PROGRESS.md' && grep -q '^- \\[x\\] \\*\\*S002\\*\\*' '$PA/TASKS.md' && [ -z \"\$(git branch --list 'loopster/*')\" ] && [ -z \"\$(ls -A loopster/.worktrees 2>/dev/null)\" ] && [ -z \"\$(git status --short)\" ] && [ -z \"\$(ls -A loopster/.state/workers 2>/dev/null)\" ]" || show "$PL"
check "parallel: attempt lines carry the worker suffix; the barrier's lines do not" bash -c "grep -q 'step done: S001 \\[par\\] — .* · worker=w1\$' '$PL' && grep -q 'step done: S002 \\[par\\] — .* · worker=w2\$' '$PL' && grep 'step done: S003 ' '$PL' | grep -vq 'worker='" || show "$PL"
# per-worker safety cap: S002's first attempt sleeps past a 6 s cap and is killed; S001 finishes meanwhile; S002 runs again
par_repo "$T/pcap/app" pcap
: >"$FAKE_ARGS"
(cd "$T/pcap/app" && LOOPSTER_PARALLEL=2 ITERATION_TIMEOUT=6s FAKE_SLOW=S002 FAKE_SLOW_DONE="$T/pcap.slow" LOOPSTER_CLAUDE_BIN="$T/bin/par-claude" loopster/runner.sh >/dev/null 2>&1); rc=$?
CL="$T/pcap/app/loopster/loopster.log"; CA="$(ls -d "$T"/pcap/app/loopster/archive/*-pcap 2>/dev/null | head -n 1)"; CM="$CA/metrics.jsonl"
check "parallel: the safety cap kills one worker only; its step runs again and finishes (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q 'hit the 6s limit (safety cap; session killed) after .* · worker=w2\$' '$CL' && grep -q 'step done: S001 .* · worker=w1\$' '$CL' && [ \"\$(grep -c '^S002 start' '$FAKE_ARGS')\" -eq 2 ] && grep -q '^- \\[x\\] \\*\\*S003\\*\\*' '$CA/TASKS.md'" || show "$CL"
check "parallel: the killed attempt is recorded for its worker" met "$CM" "any(x['step']=='S002' and x['outcome']=='killed' and x.get('worker')=='w2' for x in r) and [x['outcome'] for x in r if x['step']=='S002'][-1]=='done'" || show "$CM"
# LOOPSTER_PARALLEL=1: par tags ignored, 3.x order, no new line, field or file
par_repo "$T/pser/app" pser
: >"$FAKE_ARGS"
(cd "$T/pser/app" && LOOPSTER_PARALLEL=1 LOOPSTER_CLAUDE_BIN="$T/bin/par-claude" loopster/runner.sh >/dev/null 2>&1); rc=$?
SL="$T/pser/app/loopster/loopster.log"; SA="$(ls -d "$T"/pser/app/loopster/archive/*-pser 2>/dev/null | head -n 1)"
check "parallel: LOOPSTER_PARALLEL=1 runs par steps in 3.x order with no dispatch, worker suffix, field or worktree (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ \"\$(cat '$FAKE_ARGS' | tr '\n' ' ')\" = 'serial S001 serial S002 serial S003 ' ] && ! grep -qE 'dispatch:|worker=|record S00|parallel steps run|no more steps|room again' '$SL' && ! grep -q '\"worker\"' '$SA/metrics.jsonl' && [ ! -e '$T/pser/app/loopster/.worktrees' ] && [ ! -e '$T/pser/app/loopster/.state/workers' ]" || show "$SL" "$FAKE_ARGS"
# merge-back (S004, FEATURES § 5.5): a forced conflict (both steps write shared.txt; S002 lands second) aborts S002's
# rebase, logs `merge conflict:`, keeps loopster/conflict/S002, adds the runner's note in its own commit and re-runs S002
# alone on the main tree; the merge_conflict outcome is not a counted attempt.
par_repo "$T/pconf/app" pconf
: >"$FAKE_ARGS"
(cd "$T/pconf/app" && LOOPSTER_PARALLEL=2 FAKE_SHARED=1 FAKE_LATE=S002 LOOPSTER_CLAUDE_BIN="$T/bin/par-claude" loopster/runner.sh >/dev/null 2>&1); rc=$?
FL="$T/pconf/app/loopster/loopster.log"; FA="$(ls -d "$T"/pconf/app/loopster/archive/*-pconf 2>/dev/null | head -n 1)"
check "parallel: a forced conflict aborts the merge, logs it and re-runs the step alone on the main tree (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q 'merge: S001 fast-forwarded (.*) · worker=w1\$' '$FL' && grep -q 'merge conflict: S002 — shared.txt; re-queued to run alone · worker=w2\$' '$FL' && grep -qx 'serial S002' '$FAKE_ARGS' && grep -q '^- \\[x\\] \\*\\*S002\\*\\*' '$FA/TASKS.md' && grep -q '^- \\[x\\] \\*\\*S003\\*\\*' '$FA/TASKS.md'" || show "$FL" "$FAKE_ARGS"
check "parallel: the conflict note sits under the step in its own runner commit; work kept on loopster/conflict/<id>" bash -c "cd '$T/pconf/app' && grep -A1 '^- \\[x\\] \\*\\*S002\\*\\*' '$FA/TASKS.md' | grep -qx '  - Note from runner: merge conflict with shared.txt; re-run alone on the main tree (earlier work on branch loopster/conflict/S002)' && git log --format=%s | grep -qx 'chore(loopster): merge conflict S002 \\[S002\\]' && [ \"\$(git show loopster/conflict/S002:shared.txt)\" = S002 ] && [ \"\$(git branch --list 'loopster/*' | tr -d ' *')\" = loopster/conflict/S002 ] && [ -z \"\$(ls -A loopster/.worktrees 2>/dev/null)\" ] && [ -z \"\$(git status --short)\" ]" || show "$FL"
check "parallel: the conflict is recorded as merge_conflict for its worker, not as a failed attempt" met "$FA/metrics.jsonl" "[(x['outcome'], x.get('worker'), x.get('merge')) for x in r if x['step']=='S002']==[('merge_conflict','w2','conflict'),('done',None,None)] and not any(x.get('outcome') in ('handoff','no_progress') for x in r)" || show "$FA/metrics.jsonl"
# a worker whose branch edits loopster/TASKS.md is refused as a conflict: the main tree never gets the edit
par_repo "$T/ptask/app" ptask
: >"$FAKE_ARGS"
(cd "$T/ptask/app" && LOOPSTER_PARALLEL=2 FAKE_TASKS_EDIT=S001 LOOPSTER_CLAUDE_BIN="$T/bin/par-claude" loopster/runner.sh >/dev/null 2>&1); rc=$?
KL2="$T/ptask/app/loopster/loopster.log"; KA2="$(ls -d "$T"/ptask/app/loopster/archive/*-ptask 2>/dev/null | head -n 1)"
check "parallel: a branch that edits loopster/TASKS.md is treated as a conflict and the step re-run alone (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q 'merge conflict: S001 — loopster/TASKS.md; re-queued to run alone · worker=w1\$' '$KL2' && grep -q 'merge: S002 fast-forwarded' '$KL2' && grep -qx 'serial S001' '$FAKE_ARGS' && ! grep -q 'S099' '$KA2/TASKS.md' && grep -q '^- \\[x\\] \\*\\*S003\\*\\*' '$KA2/TASKS.md'" || show "$KL2" "$FAKE_ARGS"
# crash recovery and verification (§ 5.3, § 5.5 step 3): a worktree left with a DONE handoff merges back when the
# runner starts, without a new attempt; with LOOPSTER_VERIFY=commands each DONE branch is verified in its rebased
# worktree; S002's check fails once: reopened in a runner commit, not merged, work kept on loopster/stale/S002-<epoch>.
par_repo "$T/prec/app" prec "\`test -e $T/prec.v || ! touch $T/prec.v\`"
(cd "$T/prec/app" && W="$(python3 -B loopster/engine/worktrees.py create --repo . --step S001)" && cd "$W" && echo S001 >out-S001.txt && git add out-S001.txt && git commit -qm 'feat: S001 [S001]' && mkdir -p loopster/.state/handoff \
  && printf 'status: DONE\nmarker: STEP_DONE S001\n--- progress\n### S001 — DONE — 2026-12-05 10:12 UTC\n- Did: out-S001.txt\n- Verified: true\n- Commit: see git log\n- Handoff: none\n' >loopster/.state/handoff/S001.md)
: >"$FAKE_ARGS"
(cd "$T/prec/app" && LOOPSTER_PARALLEL=2 LOOPSTER_VERIFY=commands LOOPSTER_CLAUDE_BIN="$T/bin/par-claude" FAKE_CLAUDE="$T/bin/fake-claude" loopster/runner.sh >/dev/null 2>&1); rc=$?
RL="$T/prec/app/loopster/loopster.log"; RA="$(ls -d "$T"/prec/app/loopster/archive/*-prec 2>/dev/null | head -n 1)"
check "parallel: a DONE worktree left by a crash merges back at start, recorded, without a new attempt (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q 'recover: S001 merged after a restart; recorded' '$RL' && ! grep -q '^S001 start' '$FAKE_ARGS' && cd '$T/prec/app' && test -f out-S001.txt && git log --format=%s | grep -qx 'chore(loopster): record S001 \\[S001\\]' && grep -q '^### S001 — DONE — ' '$RA/PROGRESS.md'" || show "$RL" "$FAKE_ARGS"
check "parallel: a failed check in the rebased worktree reopens the step unmerged; the retry passes and merges" bash -c "grep -q 'verify failed: S002 — .*; reopened, not merged (work kept on branch loopster/stale/S002-[0-9]*) · worker=w1\$' '$RL' && grep -q 'verify passed: S002 — 1 checks, .* · worker=w1\$' '$RL' && [ \"\$(grep -c '^S002 start' '$FAKE_ARGS')\" -eq 2 ] && cd '$T/prec/app' && git log --format=%s | grep -qx 'chore(loopster): verifier reopened S002 \\[S002\\]' && [ -n \"\$(git branch --list 'loopster/stale/S002-*')\" ] && grep -q '^### S002 — FAILED — ' '$RA/PROGRESS.md' && grep -q '^- \\[x\\] \\*\\*S003\\*\\*' '$RA/TASKS.md' && [ -z \"\$(git status --short)\" ]" || show "$RL" "$FAKE_ARGS"
check "parallel: the verify_failed attempt is counted for its worker with the verify fields" met "$RA/metrics.jsonl" "[(x['outcome'], x.get('worker'), x.get('verify')) for x in r if x['step']=='S002']==[('verify_failed','w1','fail'),('done','w1','pass')]" || show "$RA/metrics.jsonl"
# dispatch hold (S012a): a worker's usage limit holds new dispatch for LIMIT_FALLBACK_WAIT (20 s here); with no worker
# running, par_run waits inside its own loop (1 s ticks, no engine calls) instead of returning to the main loop, which
# re-ran crash recovery, controls, the gate and the scheduler every round. A PATH-first python3 wrapper logs the
# `worktrees.py recover` and `create` calls: between S002's two dispatches at most 2 recover calls (dozens before).
# The step runs again after the hold, and the stop flag ends a long hold at once.
mkdir -p "$T/pybin"; RPY="$(command -v python3)"
printf '#!/usr/bin/env bash
case " $* " in *"/worktrees.py recover "*) echo recover >>"$PY_CALLS" ;; *"/worktrees.py create "*) echo "create $*" >>"$PY_CALLS" ;; esac
exec %s "$@"
' "$RPY" >"$T/pybin/python3"
chmod +x "$T/pybin/python3"
par_repo "$T/phold/app" phold
: >"$FAKE_ARGS"; : >"$T/phold.calls"; rm -f "$T/phold.lim"; t0=$(date +%s)
(cd "$T/phold/app" && PATH="$T/pybin:$PATH" PY_CALLS="$T/phold.calls" LOOPSTER_PARALLEL=2 LIMIT_FALLBACK_WAIT=20s FAKE_LIMIT=S002 FAKE_LIMIT_DONE="$T/phold.lim" \
  LOOPSTER_CLAUDE_BIN="$T/bin/par-claude" loopster/runner.sh >/dev/null 2>&1); rc=$?
THD=$(( $(date +%s) - t0 )); HL="$T/phold/app/loopster/loopster.log"; HA="$(ls -d "$T"/phold/app/loopster/archive/*-phold 2>/dev/null | head -n 1)"
HRC="$(awk '/^create .*--step S002/{n++; next} n==1 && $0=="recover"{c++} END{print c+0}' "$T/phold.calls")"
check "parallel: a usage-limit hold with no worker running waits inside par_run: $HRC recover calls during the hold (at most 2)" bash -c "[ \"\$(grep -c '^create .*--step S002' '$T/phold.calls')\" -eq 2 ] && [ $HRC -le 2 ]" || show "$T/phold.calls" "$HL"
check "parallel: after the hold the limited step runs again and the program finishes (rc=$rc, ${THD}s)" bash -c "[ $rc -eq 0 ] && [ $THD -ge 19 ] && grep -q 'account usage limit reached; waiting 1 min (until .*), then retrying step S002 (no new dispatch meanwhile). · worker=w2\$' '$HL' && [ \"\$(grep -c '^S002 start' '$FAKE_ARGS')\" -eq 2 ] && grep -q '^- \\[x\\] \\*\\*S003\\*\\*' '$HA/TASKS.md'" || show "$HL" "$FAKE_ARGS"
par_repo "$T/phst/app" phst
: >"$FAKE_ARGS"; rm -f "$T/phst.lim"
( cd "$T/phst/app" && LOOPSTER_PARALLEL=2 LIMIT_FALLBACK_WAIT=10m FAKE_LIMIT=S002 FAKE_LIMIT_DONE="$T/phst.lim" LOOPSTER_CLAUDE_BIN="$T/bin/par-claude" loopster/runner.sh >/dev/null 2>&1 ) & hpid=$!
HSL="$T/phst/app/loopster/loopster.log"; i=0
while [ "$i" -lt 60 ] && ! grep -q 'account usage limit reached' "$HSL" 2>/dev/null; do sleep 1; i=$((i + 1)); done
sleep 3; t0=$(date +%s); touch "$T/phst/app/.git/loop-stop"; wait "$hpid"; rc=$?; THS=$(( $(date +%s) - t0 ))
check "parallel: the stop flag ends a dispatch hold at once (rc=$rc, ${THS}s)" bash -c "[ $rc -eq 7 ] && [ $THS -le 5 ] && [ \"\$(grep -c '^S002 start' '$FAKE_ARGS')\" -eq 1 ]" || show "$HSL"
# integration (S007, FEATURES § 5.9): a diamond program (S001 → S002 ‖ S003 → S004, written with `after:` as the
# loop-program skill writes it) runs with LOOPSTER_PARALLEL=2 faster than the same program serially (on both paths the
# stub's base and join steps take 1 s, the two middle steps 40 s each: the gain must outweigh the worktree, merge and
# record overhead of parallel mode, 10–30 s depending on the load), and with a forced conflict between the two middle
# steps it still finishes: the later one is re-run alone on the main tree, then the join step runs.
dia_repo() { # <dir> <program>: an installed repository holding the diamond program
  newrepo "$1"; "$KIT/install.sh" "$1" >/dev/null 2>&1
  (cd "$1" && sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md)
  printf '# Loop tasks — %s\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:sonnet-high est:1m} Base. Files: base.txt. Verify: true\n- [ ] **S002** {rung:sonnet-high est:1m after:S001} Left. Files: left.txt. Verify: true\n- [ ] **S003** {rung:sonnet-high est:1m after:S001} Right. Files: right.txt. Verify: true\n- [ ] **S004** {rung:sonnet-high est:1m after:S002,S003} Join and record. Files: join.txt. Verify: true\n' "$2" >"$T/$2.md"
  (cd "$1" && loopster/new_program.sh "$2" "$T/$2.md" --no-start >/dev/null 2>&1)
}
dia_repo "$T/dser/app" dser
: >"$FAKE_ARGS"; t0=$(date +%s)
(cd "$T/dser/app" && LOOPSTER_PARALLEL=1 FAKE_STEP_SECS=1 FAKE_SECS_S002=40 FAKE_SECS_S003=40 LOOPSTER_CLAUDE_BIN="$T/bin/par-claude" loopster/runner.sh >/dev/null 2>&1); rc=$?
TS=$(( $(date +%s) - t0 )); DSA="$(cat "$FAKE_ARGS" | tr '\n' ' ')"
check "integration: the diamond runs serially in file order at LOOPSTER_PARALLEL=1 (rc=$rc, ${TS}s)" bash -c "[ $rc -eq 0 ] && [ '$DSA' = 'serial S001 serial S002 serial S003 serial S004 ' ]" || show "$T/dser/app/loopster/loopster.log" "$FAKE_ARGS"
dia_repo "$T/dpar/app" dpar
: >"$FAKE_ARGS"; t0=$(date +%s)
(cd "$T/dpar/app" && LOOPSTER_PARALLEL=2 FAKE_STEP_SECS=1 FAKE_SECS_S002=40 FAKE_SECS_S003=40 LOOPSTER_CLAUDE_BIN="$T/bin/par-claude" loopster/runner.sh >/dev/null 2>&1); rc=$?
TP=$(( $(date +%s) - t0 )); DL="$T/dpar/app/loopster/loopster.log"; DA="$(ls -d "$T"/dpar/app/loopster/archive/*-dpar 2>/dev/null | head -n 1)"
check "integration: with LOOPSTER_PARALLEL=2 the base runs alone, the two middle steps on two workers, the join after both merged (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -qx 'serial S001' '$FAKE_ARGS' && grep -q 'dispatch: S002 → w1 (sonnet-high)' '$DL' && grep -q 'dispatch: S003 → w2 (sonnet-high)' '$DL' && ! grep -q 'dispatch: S001' '$DL' && j=\$(grep -n 'dispatch: S004 ' '$DL' | cut -d: -f1) && m2=\$(grep -n 'merge: S002 fast-forwarded' '$DL' | cut -d: -f1) && m3=\$(grep -n 'merge: S003 fast-forwarded' '$DL' | cut -d: -f1) && [ \"\$j\" -gt \"\$m2\" ] && [ \"\$j\" -gt \"\$m3\" ] && [ \"\$(grep -c '^- \\[x\\]' '$DA/TASKS.md')\" -eq 4 ] && cd '$T/dpar/app' && test -f out-S002.txt && test -f out-S003.txt && test -f out-S004.txt && [ -z \"\$(git status --short)\" ] && [ -z \"\$(git branch --list 'loopster/*')\" ]" || show "$DL" "$FAKE_ARGS"
check "integration: the middle steps overlapped and the diamond finished faster than serial (${TP}s < ${TS}s)" bash -c "[ $TP -lt $TS ] && python3 -c \"import json,sys; r=[json.loads(l) for l in open(sys.argv[1]) if l.strip()]; a,b=[x for x in r if x['step'] in ('S002','S003')]; sys.exit(0 if a['started']<b['ended'] and b['started']<a['ended'] else 1)\" '$DA/metrics.jsonl'" || show "$DA/metrics.jsonl"
dia_repo "$T/dconf/app" dconf
: >"$FAKE_ARGS"
(cd "$T/dconf/app" && LOOPSTER_PARALLEL=2 FAKE_SHARED=1 FAKE_LATE=S003 LOOPSTER_CLAUDE_BIN="$T/bin/par-claude" loopster/runner.sh >/dev/null 2>&1); rc=$?
DCL="$T/dconf/app/loopster/loopster.log"; DCA="$(ls -d "$T"/dconf/app/loopster/archive/*-dconf 2>/dev/null | head -n 1)"
check "integration: a forced conflict in the diamond is recovered: the later middle step re-runs alone, then the join (rc=$rc)" bash -c "[ $rc -eq 0 ] && grep -q 'merge: S002 fast-forwarded (.*) · worker=w1\$' '$DCL' && grep -q 'merge conflict: S003 — shared.txt; re-queued to run alone · worker=w2\$' '$DCL' && [ \"\$(grep -E '^(serial|S004 start)' '$FAKE_ARGS' | cut -d' ' -f1-2 | tr '\n' ' ')\" = 'serial S001 serial S003 S004 start ' ] && [ \"\$(grep -c '^- \\[x\\]' '$DCA/TASKS.md')\" -eq 4 ] && grep -A1 '^- \\[x\\] \\*\\*S003\\*\\*' '$DCA/TASKS.md' | grep -q 'Note from runner: merge conflict with shared.txt' && cd '$T/dconf/app' && [ -z \"\$(git status --short)\" ]" || show "$DCL" "$FAKE_ARGS"
check "integration: the conflict is a merge_conflict outcome, not a failed attempt; every step ends done" met "$DCA/metrics.jsonl" "[x['outcome'] for x in r if x['step']=='S003']==['merge_conflict','done'] and all([x['outcome'] for x in r if x['step']==s][-1]=='done' for s in ('S001','S002','S003','S004')) and not any(x.get('outcome') in ('handoff','no_progress') for x in r)" || show "$DCA/metrics.jsonl"
}

sec_agents() {
c_repo
section_env 6
# 5d. kit 4.1 other agents (S011, FEATURES §§ 6.4–6.7): a stub custom agent in a temporary <kit home>/agents.conf.
# With LOOPSTER_LIMIT_FALLBACK set, a Claude usage limit sends the next eligible step to the fallback agent (verification
# forced to commands, `limit fallback:` logged, ` · agent=stub` on `step done:`); a pinned step waits for Claude; a
# failed fallback attempt writes fallback-skip and the step runs on its planned Claude rung after the wait (no
# escalation). A mixed ladder escalates from the stub agent's rung to a Claude rung. Empty LOOPSTER_LIMIT_FALLBACK: 3.x.
export LOOPSTER_HOME="$T/kh"; mkdir -p "$LOOPSTER_HOME"
printf '[stub]\ntype    = custom\ncommand = %s {prompt_file} {model}\nversion = %s --version\n' "$T/bin/stub-agent" "$T/bin/stub-agent" >"$LOOPSTER_HOME/agents.conf"
cat >"$T/bin/stub-agent" <<'EOF'
#!/usr/bin/env bash
[ "$1" = --version ] && { echo "stub-agent 1.0"; exit 0; }
id="$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')"
p=noprompt; grep -q 'STEP_DONE' "$1" 2>/dev/null && p=prompt
echo "stub $id $2 $p" >>"$FAKE_ARGS"
[ "$id" = "${FAKE_AGENT_FAIL:-}" ] && { echo "STEP_INCOMPLETE $id"; exit 0; }
awk 'BEGIN{d=0} !d && /^- \[ \]/ {sub(/^- \[ \]/,"- [x]"); d=1} {print}' loopster/TASKS.md >loopster/TASKS.md.t && mv loopster/TASKS.md.t loopster/TASKS.md
git add loopster/TASKS.md && git commit -qm "step $id [$id]" -- loopster/TASKS.md
echo "STEP_DONE $id"
EOF
cat >"$T/bin/ag-claude" <<'EOF'
#!/usr/bin/env bash
n=$(( $(cat "$FAKE_N" 2>/dev/null || echo 0) + 1 )); echo "$n" >"$FAKE_N"
id="$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')"
echo "claude $id ${*:3}" >>"$FAKE_ARGS"
[ -n "${FAKE_ACC_LOG:-}" ] && echo "acc cfg=${CLAUDE_CONFIG_DIR:-} key=$([ -n "${ANTHROPIC_API_KEY:-}" ] && [ "$ANTHROPIC_API_KEY" = "${ACC_KEY_B:-}" ] && echo copied || echo none)" >>"$FAKE_ACC_LOG"
case " ${FAKE_LIMIT_AT:-} " in *" $n "*) echo "You've hit your usage limit"; exit 1 ;; esac
awk 'BEGIN{d=0} !d && /^- \[ \]/ {sub(/^- \[ \]/,"- [x]"); d=1} {print}' loopster/TASKS.md >loopster/TASKS.md.t && mv loopster/TASKS.md.t loopster/TASKS.md
git add loopster/TASKS.md && git commit -qm "step $id [$id]" -- loopster/TASKS.md
echo "STEP_DONE $id"
EOF
chmod +x "$T/bin/stub-agent" "$T/bin/ag-claude"
agmet() { python3 -c "import json,sys; r=[json.loads(l) for l in open(sys.argv[1]) if l.strip()]; sys.exit(0 if ($2) else 1)" "$1"; }
ag_run() { # <program> <log copy> [env …]: run the program in $T/<program>.md with the stub Claude
  loopster/new_program.sh "$1" "$T/$1.md" --no-start >/dev/null 2>&1
  : >"$FAKE_ARGS"; rm -f "$T/ag.n"; local n0; n0="$(wc -l <loopster/loopster.log)"
  env "${@:3}" LOOPSTER_CLAUDE_BIN="$T/bin/ag-claude" FAKE_N="$T/ag.n" STALL_LIMIT=9 loopster/runner.sh >/dev/null 2>&1; rc=$?
  tail -n +$((n0 + 1)) loopster/loopster.log >"$2"
}
printf '# Loop tasks — agfb\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:sonnet-medium est:1m tok:1k} Cheap. Verify: `true` exits 0.\n- [ ] **S002** {rung:sonnet-medium pin est:1m tok:1k} Pinned. Verify: `true` exits 0.\n- [ ] **S003** {rung:sonnet-medium est:1m tok:1k} Fails on the fallback. Verify: `true` exits 0.\n' >"$T/agfb.md"
ag_run agfb "$T/agfb.log" LOOPSTER_LIMIT_FALLBACK=stub:m1 FAKE_LIMIT_AT="1 3" FAKE_AGENT_FAIL=S003 LIMIT_FALLBACK_WAIT=12s
AGM="$(ls -d loopster/archive/*-agfb 2>/dev/null | tail -n 1)/metrics.jsonl"
check "limit fallback: the program finishes (rc=$rc)" test "$rc" -eq 0 || show "$T/agfb.log"
check "limit fallback: Claude's limit sends S001 to the stub agent with the prompt file; S002 (pinned) and S003's retry wait for Claude on the planned rung" \
  bash -c "[ \"\$(cut -d' ' -f1-2 '$FAKE_ARGS' | tr '\n' ' ')\" = 'claude S001 stub S001 claude S002 claude S003 stub S003 claude S003 ' ] && grep -q '^stub S001 m1 prompt\$' '$FAKE_ARGS' && [ \"\$(grep -c -- '--model sonnet --effort medium' '$FAKE_ARGS')\" -eq 4 ]" || show "$FAKE_ARGS" "$T/agfb.log"
check "limit fallback: log lines (limit fallback:, step done … · agent=stub, the 3.x wait line for the pinned step, one try for S003)" \
  bash -c "grep -q 'limit fallback: S001 on stub:m1 while Claude waits (until ' '$T/agfb.log' && grep -q 'step done: S001 .* · agent=stub\$' '$T/agfb.log' && ! grep -q 'limit fallback: S002 on' '$T/agfb.log' && grep -q 'account usage limit reached; waiting 1 min (until .*), then retrying step S002 (wait 1)\\.' '$T/agfb.log' && grep -q 'limit fallback: S003 not finished on stub:m1; it waits for Claude (one try) · agent=stub' '$T/agfb.log' && [ \"\$(grep -c 'limit fallback: S003 on' '$T/agfb.log')\" -eq 1 ] && ! grep -q 'escalates' '$T/agfb.log'" || show "$T/agfb.log"
check "limit fallback: metrics carry agent and fallback; the forced verification passed; the failed fallback is not counted" \
  agmet "$AGM" "[(x['step'],x['outcome'],x.get('agent'),x.get('fallback')) for x in r]==[('S001','limit','claude',None),('S001','done','stub',True),('S002','done','claude',None),('S003','limit','claude',None),('S003','fallback_failed','stub',True),('S003','done','claude',None)] and r[1].get('verify')=='pass' and r[-1]['attempt']==1 and r[1]['model']=='m1' and r[1].get('cost_source')=='none'" || show "$AGM"
check "limit fallback: fallback-skip cleared once the step is done; tree clean" bash -c "[ ! -e loopster/.state/fallback-skip/S003 ] && [ -z \"\$(git status --short)\" ]"
# default LOOPSTER_LIMIT_FALLBACK="": a Claude limit is waited out as in 3.x, the stub agent never runs
printf '# Loop tasks — agoff\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:sonnet-medium est:1m tok:1k} Cheap. Verify: `true` exits 0.\n' >"$T/agoff.md"
ag_run agoff "$T/agoff.log" FAKE_LIMIT_AT=1 LIMIT_FALLBACK_WAIT=1s
check "limit fallback off (default): Claude's limit is waited out, no fallback line, no agent (rc=$rc)" \
  bash -c "[ $rc -eq 0 ] && [ \"\$(cut -d' ' -f1-2 '$FAKE_ARGS' | tr '\n' ' ')\" = 'claude S001 claude S001 ' ] && grep -q 'account usage limit reached; waiting 1 min' '$T/agoff.log' && ! grep -qE 'limit fallback|agent=' '$T/agoff.log' && [ ! -d loopster/.state/fallback-skip ] && [ ! -d loopster/.state/agents ]" || show "$T/agoff.log"
# mixed ladder: a step tagged with the stub agent's rung escalates to the next (Claude) rung
cp loopster/models.conf "$T/models.conf.keep"
printf 'LOOPSTER_LADDER="stub:m1 sonnet-medium opus-high opus-xhigh"\nLOOPSTER_DEFAULT_RUNG="sonnet-medium"\n' >>loopster/models.conf
printf '# Loop tasks — agmix\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:stub:m1 est:1m tok:1k} On the stub. Verify: `true` exits 0.\n' >"$T/agmix.md"
ag_run agmix "$T/agmix.log" FAKE_AGENT_FAIL=S001
check "mixed ladder: the stub agent's rung runs first and escalates to sonnet-medium (rc=$rc)" \
  bash -c "[ $rc -eq 0 ] && [ \"\$(cut -d' ' -f1-3 '$FAKE_ARGS' | tr '\n' ' ')\" = 'stub S001 m1 claude S001 --dangerously-skip-permissions ' ] && sed -n 2p '$FAKE_ARGS' | grep -q -- '--model sonnet --effort medium' && ! grep -q 'rung policy: controls.py rung failed' '$T/agmix.log' && grep -q 'not finished on stub:m1; next attempt escalates to sonnet-medium' '$T/agmix.log' && grep -q '\"rung\":\"stub:m1\"' loopster/archive/*-agmix/metrics.jsonl" || show "$FAKE_ARGS" "$T/agmix.log"
cp "$T/models.conf.keep" loopster/models.conf
# 4.8 S004 (FEATURES § 20.3): LOOPSTER_ACCOUNTS=claude=work starts Claude with the account's CLAUDE_CONFIG_DIR and copies
# its key_env into ANTHROPIC_API_KEY in the worker only; the metrics line names the account; the key value is in
# no file under the repository or the kit home. Empty LOOPSTER_ACCOUNTS (every run above): the environment unchanged.
mkdir -p "$T/claude-work"
printf '[work]\nconfig_dir = %s\nkey_env = ACC_KEY_B\n' "$T/claude-work" >"$LOOPSTER_HOME/accounts.conf"; chmod 600 "$LOOPSTER_HOME/accounts.conf"
printf '# Loop tasks — agacc\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:sonnet-medium est:1m tok:1k} On the work account. Verify: `true` exits 0.\n' >"$T/agacc.md"
: >"$T/acc.log"
ag_run agacc "$T/agacc.log" LOOPSTER_ACCOUNTS=claude=work ACC_KEY_B=sk-SENTINEL-acc-7c3e FAKE_ACC_LOG="$T/acc.log"  # gitleaks:allow (synthetic sentinel)
check "accounts: LOOPSTER_ACCOUNTS=claude=work runs Claude with the account's folder and copied key; metrics account=work; the key is in no file (rc=$rc)" \
  bash -c "[ $rc -eq 0 ] && [ \"\$(cat '$T/acc.log')\" = 'acc cfg=$T/claude-work key=copied' ] && grep -q '\"account\": *\"work\"' loopster/archive/*-agacc/metrics.jsonl && ! grep -rqs 'sk-SENTINEL-acc-7c3e' . '$LOOPSTER_HOME'" || show "$T/acc.log" "$T/agacc.log"
rm -f "$LOOPSTER_HOME/accounts.conf"
# 4.8 S006 (FEATURES § 20.5): a fake `qwen` behind an agents.conf section of type qwen (OpenAI-compatible mode). The
# runner starts it with --auth-type openai, OPENAI_BASE_URL / OPENAI_MODEL from the section and the rung, and the
# section's key_env copied into OPENAI_API_KEY in the worker only (LOOPSTER_ACCOUNTS empty); the Claude-style stream-json
# gives the metrics line agent, provider and tokens; the key value is in no file.
cat >"$T/bin/fake-qwen" <<'EOF'
#!/usr/bin/env bash
[ "$1" = --version ] && { echo "0.29.6"; exit 0; }
id="$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')"
p=noprompt; grep -q 'STEP_DONE' - && p=prompt
echo "qwen $id $* $p url=$OPENAI_BASE_URL model=$OPENAI_MODEL key=$([ -n "${OPENAI_API_KEY:-}" ] && [ "$OPENAI_API_KEY" = "${QW_TEST_KEY:-}" ] && echo copied || echo none)" >>"$FAKE_ARGS"
awk 'BEGIN{d=0} !d && /^- \[ \]/ {sub(/^- \[ \]/,"- [x]"); d=1} {print}' loopster/TASKS.md >loopster/TASKS.md.t && mv loopster/TASKS.md.t loopster/TASKS.md
git add loopster/TASKS.md && git commit -qm "step $id [$id]" -- loopster/TASKS.md
echo '{"type":"system","subtype":"init","session_id":"q-1","model":"deepseek-chat","qwen_code_version":"0.29.6"}'
echo "{\"type\":\"assistant\",\"session_id\":\"q-1\",\"message\":{\"model\":\"deepseek-chat\",\"content\":[{\"type\":\"text\",\"text\":\"STEP_DONE $id\"}]}}"
echo "{\"type\":\"result\",\"subtype\":\"success\",\"session_id\":\"q-1\",\"is_error\":false,\"num_turns\":2,\"result\":\"STEP_DONE $id\",\"usage\":{\"input_tokens\":1200,\"output_tokens\":300,\"cache_read_input_tokens\":200,\"total_tokens\":1500}}"
EOF
chmod +x "$T/bin/fake-qwen"
printf '[dsq]\ntype     = qwen\nprovider = deepseek\ncommand  = %s\nbase_url = https://api.deepseek.com\nkey_env  = QW_TEST_KEY\n' "$T/bin/fake-qwen" >>"$LOOPSTER_HOME/agents.conf"
printf '# Loop tasks — agqw\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:dsq:deepseek-chat est:1m tok:1k} On Qwen Code. Verify: `true` exits 0.\n' >"$T/agqw.md"
printf 'LOOPSTER_LADDER="dsq:deepseek-chat sonnet-medium opus-high opus-xhigh"\nLOOPSTER_DEFAULT_RUNG="sonnet-medium"\n' >>loopster/models.conf
ag_run agqw "$T/agqw.log" QW_TEST_KEY=sk-SENTINEL-qwen-91b4  # gitleaks:allow (synthetic sentinel)
cp "$T/models.conf.keep" loopster/models.conf
f0=$fails; check "qwen agent: a type qwen section runs the fake qwen with --auth-type openai, base URL, model and the copied key; the step is done (rc=$rc)" \
  bash -c "[ $rc -eq 0 ] && [ \"\$(cat '$FAKE_ARGS')\" = 'qwen S001 -o stream-json --approval-mode yolo --auth-type openai -m deepseek-chat -p Follow the Loopster worker instructions given on standard input. prompt url=https://api.deepseek.com model=deepseek-chat key=copied' ]"; [ "$fails" = "$f0" ] || show "$FAKE_ARGS" "$T/agqw.log"
f0=$fails; check "qwen agent: the metrics line has agent dsq, provider deepseek, model deepseek-chat and the stream's 1500 tokens; the key is in no file" \
  bash -c "agm=\$(ls -d loopster/archive/*-agqw | tail -n 1)/metrics.jsonl; python3 -c \"import json,sys; r=[json.loads(l) for l in open(sys.argv[1]) if l.strip()]; x=r[-1]; sys.exit(0 if (x['agent'],x['provider'],x['model'],x['outcome'],x['tokens_total'])==('dsq','deepseek','deepseek-chat','done',1500) else 1)\" \"\$agm\" && ! grep -rqs 'sk-SENTINEL-qwen-91b4' . '$LOOPSTER_HOME'"; [ "$fails" = "$f0" ] || show "$T/agqw.log" "$(ls -d loopster/archive/*-agqw | tail -n 1)/metrics.jsonl"
unset LOOPSTER_HOME
}

# ==== section billing: an API-key agent out of credits (4.11 S018)
sec_billing() {
c_repo
section_env 6
export LOOPSTER_PARALLEL=1   # file order on the main tree (4.13: the default is auto)
# A stub custom agent rung (mixed ladder). S001 on it prints OpenRouter's documented 402 "Insufficient credits" text and
# exits 1: the runner sets S001 aside at once as an owner action ("top up credits for stub"), one owner-queue line,
# no escalation, no failed attempt, no usage-limit wait. S002 (skip ahead) fails on the stub with a text no pattern
# knows: a masked sample is kept in loopster/.state/agent-errors/stub.txt, the step escalates to Claude as before,
# and Claude's attempt sets the stop flag so the runner ends while S001 waits for the owner.
export LOOPSTER_HOME="$T/kbh"; mkdir -p "$LOOPSTER_HOME"
printf '[stub]\ntype    = custom\ncommand = %s {prompt_file} {model}\nversion = %s --version\n' "$T/bin/bl-stub" "$T/bin/bl-stub" >"$LOOPSTER_HOME/agents.conf"
cat >"$T/bin/bl-stub" <<'EOF2'
#!/usr/bin/env bash
[ "$1" = --version ] && { echo "bl-stub 1.0"; exit 0; }
id="${LOOPSTER_STEP_ID:-$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')}"
echo "stub $id" >>"$FAKE_ARGS"
if [ "$id" = S001 ]; then
  echo 'API Error: 402 {"error":{"code":402,"message":"Insufficient credits. Add more using https://openrouter.ai/settings/credits"}}'
else echo "frobnicator exploded: widget 7 (key sk-or-v1-SENTINELbl4e2a90c1d7)"; fi  # gitleaks:allow (synthetic sentinel)
exit 1
EOF2
cat >"$T/bin/bl-claude" <<'EOF2'
#!/usr/bin/env bash
id="${LOOPSTER_STEP_ID:-$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')}"
echo "claude $id" >>"$FAKE_ARGS"
sed -i.bak "s/^- \[ \] \*\*$id\*\*/- [x] **$id**/" loopster/TASKS.md && rm -f loopster/TASKS.md.bak
git add loopster/TASKS.md && git commit -qm "step $id [$id]" -- loopster/TASKS.md
touch "$(git rev-parse --absolute-git-dir)/loop-stop"
echo "STEP_DONE $id"
EOF2
chmod +x "$T/bin/bl-stub" "$T/bin/bl-claude"
printf 'LOOPSTER_LADDER="stub:m1 sonnet-medium opus-high opus-xhigh"\nLOOPSTER_DEFAULT_RUNG="sonnet-medium"\n' >>loopster/models.conf
git commit -qm ladder -- loopster/models.conf
printf '# Loop tasks — blp\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:stub:m1 par est:1m tok:1k} Out of credits. Verify: `true` exits 0.\n- [ ] **S002** {rung:stub:m1 par est:1m tok:1k} Odd failure. Verify: `true` exits 0.\n' >"$T/blp.md"
loopster/new_program.sh blp "$T/blp.md" --no-start >/dev/null 2>&1
: >"$FAKE_ARGS"; n0="$(wc -l <loopster/loopster.log)"
LOOPSTER_BLOCK_AFTER=1h LOOPSTER_CLAUDE_BIN="$T/bin/bl-claude" STALL_LIMIT=9 timeout 120 loopster/runner.sh >/dev/null 2>&1; rc=$?
tail -n +$((n0 + 1)) loopster/loopster.log >"$T/blp.log"
blmet() { python3 -c "import json,sys; r=[json.loads(l) for l in open(sys.argv[1]) if l.strip()]; sys.exit(0 if ($2) else 1)" "$1"; }
BLM="$(ls -d loopster/archive/*-blp 2>/dev/null | tail -n 1)/metrics.jsonl"; [ -f "$BLM" ] || BLM=loopster/metrics.jsonl
check "billing: the stub ran S001 once, then S002 on the stub and on Claude (skip ahead); the runner stopped on the flag (rc=$rc)" \
  bash -c "[ \"\$(tr '\n' ' ' <'$FAKE_ARGS')\" = 'stub S001 stub S002 claude S002 ' ] && grep -q '^- \[ \] \*\*S001\*\*' loopster/TASKS.md && grep -q '^- \[x\] \*\*S002\*\*' loopster/TASKS.md" || show "$FAKE_ARGS" "$T/blp.log"
check "billing: S001 is set aside at once as an owner action (top up credits for stub), not escalated, not waited out as a limit" \
  bash -c "grep -q 'agent: stub is out of credits or its billing is off (openrouter); this is an owner action' '$T/blp.log' && grep -q 'blocked: S001 — owner action: top up credits for stub (openrouter account); set aside at once' '$T/blp.log' && ! grep -q 'S001.*escalates' '$T/blp.log' && ! grep -qE 'usage limit|environment fault' '$T/blp.log' && grep -q 'not finished on stub:m1; next attempt escalates to sonnet-medium' '$T/blp.log'" || show "$T/blp.log"
check "billing: the BLOCKED entry and log line say the agent is out of credits, not that the worker reported it" \
  bash -c "grep -qxF -- '- Did: runner set the step aside at once: stub is out of credits or its billing is off (openrouter); only the owner can fix it: top up credits for stub (openrouter account)' loopster/PROGRESS.md && ! grep -q 'worker reported an action' loopster/PROGRESS.md && grep -q 'blocked: S001 — owner action: top up credits for stub (openrouter account); set aside at once (out of credits)' '$T/blp.log'" || show loopster/PROGRESS.md "$T/blp.log"
check "billing: exactly one owner-queue line for S001 (owner action: top up credits for stub)" \
  bash -c "[ \"\$(grep -c 'blp S001 owner action · owner: top up credits for stub (openrouter account), then retry now' loopster/OWNER_QUEUE.md)\" -eq 1 ] && [ \"\$(grep -c 'S001' loopster/OWNER_QUEUE.md)\" -eq 1 ]" || show loopster/OWNER_QUEUE.md
check "billing: S001's attempt is an owner-action fault, never a failed attempt" \
  blmet "$BLM" "[(x['outcome'],x.get('env_kind')) for x in r if x['step']=='S001']==[('env_fault','owner_action')]" || show "$BLM"
check "billing: the unrecognised failure of S002 is kept once, masked; the 402 of S001 is not a sample" \
  bash -c "f=loopster/.state/agent-errors/stub.txt; grep -q 'frobnicator exploded' \$f && ! grep -q 'sk-or-v1-SENTINELbl4e2a90c1d7' \$f && ! grep -q 'Insufficient credits' \$f && grep -q 'agent error kept: stub' '$T/blp.log' && [ \"\$(ls loopster/.state/agent-errors | wc -l)\" -eq 1 ]" || show "$T/blp.log"
rm -f "$(git rev-parse --absolute-git-dir)/loop-stop"
unset LOOPSTER_HOME
}

# ==== section vendors: vendor-neutral mapping in the runner (4.8 S022, FEATURES § 21.3–21.4)
sec_vendors() {
export LOOPSTER_PARALLEL=1   # file order on the main tree (4.13: the default is auto)
# A fake Claude and a fake local agent `stub` (agents.conf, cost = local, caps = browser) behind a tier map with
# stub second in t2 and t4. Under LOOPSTER_VENDOR_POLICY=switch-first: S001 (tier:t2 vendors:stub) starts on stub:m1
# (vendor switch, not allowed: vendors); S002 (caps:images) fits no candidate: blocked at once, owner-queue line,
# probe `tiers.py can-run`; S003 (Claude, after:S001: skip ahead) adds images to stub, the probe passes and S002 runs on stub; S004 fails
# on Claude and its retry switches to stub:m2; S005 meets Claude's usage limit and the chain sends it to stub:m2.
# Then the golden run: no tiers.conf, default policy, rung tags: the same rungs, escalation and log lines as 4.7.
newrepo "$T/vd/app"; "$KIT/install.sh" "$T/vd/app" >/dev/null 2>&1; cd "$T/vd/app" || exit 1
sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md
export LOOPSTER_HOME="$T/vdkh" VD="$T/vd.args"; mkdir -p "$LOOPSTER_HOME"; : >"$VD"
printf '[stub]\ntype    = custom\ncommand = %s {prompt_file} {model}\nversion = %s --version\ncost    = local\ncaps    = browser\n' \
  "$T/bin/vd-stub" "$T/bin/vd-stub" >"$LOOPSTER_HOME/agents.conf"
cat >"$T/bin/vd-stub" <<'EOF'
#!/usr/bin/env bash
[ "$1" = --version ] && { echo "vd-stub 1.0"; exit 0; }
step="${LOOPSTER_STEP_ID:-$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')}"
echo "stub $step $2" >>"$VD"
case " ${VD_SFAIL:-} " in *" $step "*) [ -e "$VD.s$step" ] || { touch "$VD.s$step"; echo "STEP_INCOMPLETE $step"; exit 0; } ;; esac
sed -i.bak "s/^- \[ \] \*\*$step\*\*/- [x] **$step**/" loopster/TASKS.md && rm -f loopster/TASKS.md.bak
git add loopster/TASKS.md && git commit -qm "feat: $step [$step]" -- loopster/TASKS.md
echo "STEP_DONE $step"
EOF
cat >"$T/bin/vd-claude" <<'EOF'
#!/usr/bin/env bash
step="${LOOPSTER_STEP_ID:-$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')}"
sk="$(grep -o 'this session does step S[0-9a-z]*' <<<"$2" | head -n 1)"; [ -n "$sk" ] && step="${sk##* }"
m=""; e=""; prev=""; for a in "$@"; do case "$prev" in --model) m="$a" ;; --effort) e="$a" ;; esac; prev="$a"; done
echo "claude $step $m $e" >>"$VD"
case " ${VD_FAIL:-} " in *" $step "*) [ -e "$VD.$step" ] || { touch "$VD.$step"; echo "STEP_INCOMPLETE $step"; exit 0; } ;; esac
case " ${VD_LIMIT:-} " in *" $step "*) [ -e "$VD.l$step" ] || { touch "$VD.l$step"; echo "You've hit your usage limit"; exit 1; } ;; esac
[ "$step" = S003 ] && sed -i.bak 's/^caps    = browser$/caps    = browser images/' "$LOOPSTER_HOME/agents.conf"
sed -i.bak "s/^- \[ \] \*\*$step\*\*/- [x] **$step**/" loopster/TASKS.md && rm -f loopster/TASKS.md.bak
git add loopster/TASKS.md && git commit -qm "feat: $step [$step]" -- loopster/TASKS.md
echo "STEP_DONE $step"
EOF
chmod +x "$T/bin/vd-stub" "$T/bin/vd-claude"
printf 't2 = claude:sonnet-medium stub:m1\nt4 = claude:opus-medium stub:m2\n' >loopster/tiers.conf
git add loopster/tiers.conf && git commit -qm tiers -- loopster/tiers.conf
printf '# Loop tasks — vdp\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {tier:t2 vendors:stub est:1m tok:1k} Local. Verify: `true` exits 0.\n- [ ] **S002** {tier:t2 vendors:stub caps:images est:1m tok:1k after:S001} Images. Verify: `true` exits 0.\n- [ ] **S003** {rung:sonnet-medium est:1m tok:1k after:S001} Claude. Verify: `true` exits 0.\n- [ ] **S004** {tier:t4 est:1m tok:1k after:S003} Fails once. Verify: `true` exits 0.\n- [ ] **S005** {tier:t4 est:1m tok:1k after:S004} Limit. Verify: `true` exits 0.\n' >"$T/vdp.md"
# plan_lint E13 refuses caps:images while no candidate declares it: declare it for the plan check only, the run sees `browser`
sed -i.bak 's/^caps    = browser$/caps    = browser images/' "$LOOPSTER_HOME/agents.conf"
loopster/new_program.sh vdp "$T/vdp.md" --no-start >/dev/null 2>&1
sed -i.bak 's/^caps    = browser images$/caps    = browser/' "$LOOPSTER_HOME/agents.conf"; rm -f "$LOOPSTER_HOME/agents.conf.bak"
n0="$(wc -l <loopster/loopster.log)"
env LOOPSTER_CLAUDE_BIN="$T/bin/vd-claude" LOOPSTER_VENDOR_POLICY=switch-first VD_FAIL=S004 VD_LIMIT=S005 STALL_LIMIT=9 \
  LIMIT_FALLBACK_WAIT=12s LOOPSTER_BLOCK_AFTER=1h ENV_BACKOFF_MAX=1s loopster/runner.sh >/dev/null 2>&1; rc=$?
tail -n +$((n0 + 1)) loopster/loopster.log >"$T/vd.log"
VM="$(ls -d loopster/archive/*-vdp 2>/dev/null | tail -n 1)/metrics.jsonl"
f0=$fails; check "vendors: the program finishes (rc=$rc)" test "$rc" -eq 0
[ "$fails" -gt "$f0" ] && show "$T/vd.log"
f0=$fails; check "vendors: attempts land on stub:m1, Claude, stub:m1 after the probe, Claude then stub:m2 (switch-first), Claude then stub:m2 (limit chain)" \
  bash -c "[ \"\$(tr '\n' ' ' <'$VD')\" = 'stub S001 m1 claude S003 sonnet medium stub S002 m1 claude S004 opus medium stub S004 m2 claude S005 opus medium stub S005 m2 ' ]"
[ "$fails" -gt "$f0" ] && show "$VD" "$T/vd.log"
f0=$fails; check "vendors: log lines (vendor switch with its reason, fits no candidate, step done · agent=stub · tier=t2)" \
  bash -c "grep -q 'vendor switch: S001 sonnet-medium → stub:m1 (not allowed: vendors)\$' '$T/vd.log' && grep -q 'vendor: S002 fits no candidate (vendors:stub caps:images)\$' '$T/vd.log' && grep -q 'vendor switch: S004 opus-medium → stub:m2 (retry, switch-first)\$' '$T/vd.log' && grep -q 'vendor switch: S005 opus-medium → stub:m2 (usage limit)\$' '$T/vd.log' && grep -q 'step done: S001 .* · agent=stub · tier=t2\$' '$T/vd.log' && grep -q 'step done: S003 .*[0-9]\$' '$T/vd.log'"
[ "$fails" -gt "$f0" ] && show "$T/vd.log"
f0=$fails; check "vendors: S002 blocked as an owner action with the can-run probe and an owner-queue line" \
  bash -c "grep -q 'S002 — BLOCKED' \"$(dirname "$VM")/PROGRESS.md\" && grep -q 'S002 fits no candidate (vendors:stub caps:images): add a candidate to loopster/tiers.conf' loopster/OWNER_QUEUE.md && grep -q 'tiers.py can-run S002' loopster/OWNER_QUEUE.md"
[ "$fails" -gt "$f0" ] && show loopster/OWNER_QUEUE.md "$(dirname "$VM")/PROGRESS.md" "$T/vd.log"
f0=$fails; check "vendors: metrics record agent, rung and tier per attempt; the rung-tagged step has no tier" \
  python3 -c "
import json,sys; r=[json.loads(l) for l in open(sys.argv[1]) if l.strip()]; r=[x for x in r if x.get('kind','attempt')=='attempt']
got=[(x['step'],x.get('agent','claude'),x['rung'],x.get('tier'),x['outcome']) for x in r]
want=[('S001','stub','stub:m1','t2','done'),('S003','claude','sonnet-medium',None,'done'),('S002','stub','stub:m1','t2','done'),('S004','claude','opus-medium','t4','no_progress'),('S004','stub','stub:m2','t4','done'),('S005','claude','opus-medium','t4','limit'),('S005','stub','stub:m2','t4','done')]
sys.exit(0 if got==want else print(got) or 1)" "$VM"
[ "$fails" -gt "$f0" ] && show "$VM"
f0=$fails; check "vendors: tree clean" test -z "$(git status --short)"
# the golden run: no tiers.conf, default policy, a rung tag that fails once and a t4 tag: exactly the 4.7 rungs and lines
git rm -q loopster/tiers.conf && git commit -qm "no tiers" -- loopster/tiers.conf
: >"$VD"
printf '# Loop tasks — vdg\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:sonnet-xhigh est:1m tok:1k} Fails once. Verify: `true` exits 0.\n- [ ] **S002** {tier:t4 est:1m tok:1k} Tier. Verify: `true` exits 0.\n' >"$T/vdg.md"
loopster/new_program.sh vdg "$T/vdg.md" --no-start >/dev/null 2>&1
n0="$(wc -l <loopster/loopster.log)"
env LOOPSTER_CLAUDE_BIN="$T/bin/vd-claude" VD_FAIL=S001 STALL_LIMIT=9 VD="$T/vd.g" loopster/runner.sh >/dev/null 2>&1; rc=$?
tail -n +$((n0 + 1)) loopster/loopster.log >"$T/vdg.log"
VG="$(ls -d loopster/archive/*-vdg 2>/dev/null | tail -n 1)/metrics.jsonl"
check "vendors golden: the default map and policy escalate as 4.7 (sonnet-xhigh → opus-medium), the t4 step runs opus-medium, no vendor line (rc=$rc)" \
  bash -c "[ $rc -eq 0 ] && [ \"\$(tr '\n' ' ' <'$T/vd.g')\" = 'claude S001 sonnet xhigh claude S001 opus medium claude S002 opus medium ' ] && grep -q 'step S001 not finished on sonnet-xhigh; next attempt escalates to opus-medium\.' '$T/vdg.log' && ! grep -q 'vendor' '$T/vdg.log' && grep -q 'step done: S001 .*[0-9]\$' '$T/vdg.log' && grep -q 'step done: S002 .* · tier=t4\$' '$T/vdg.log'"
[ "$fails" -gt "$f0" ] && show "$T/vd.g" "$T/vdg.log"
f0=$fails; check "vendors golden: rung-tagged attempts carry no tier field; the t4 step's line has tier t4" \
  python3 -c "
import json,sys; r=[json.loads(l) for l in open(sys.argv[1]) if l.strip()]; r=[x for x in r if x.get('kind','attempt')=='attempt']
got=[(x['step'],x['rung'],x.get('tier')) for x in r]
sys.exit(0 if got==[('S001','sonnet-xhigh',None),('S001','opus-medium',None),('S002','opus-medium','t4')] else print(got) or 1)" "$VG"
[ "$fails" -gt "$f0" ] && show "$VG"
# the rung trial across vendors (4.8 S016a, § 21.5): LOOPSTER_RUNG_TRIAL=all with LOOPSTER_RUNG_TRIAL_VENDORS=1 runs the shifted
# arm on the tier's stub candidate (trial: "vendor"); S002 fails there and retries on the tier's first candidate (no
# escalation); the pinned review step stays on Claude. Then LOOPSTER_RUNG_TRIAL_VENDORS=0: the 4.7 shift one rung down.
printf 't4 = claude:opus-medium stub:m2\n' >loopster/tiers.conf
git add loopster/tiers.conf && git commit -qm tiers -- loopster/tiers.conf
: >"$T/vd.t"
printf '# Loop tasks — vdt\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {tier:t4 est:1m tok:1k} Vendor trial. Verify: `true` exits 0.\n- [ ] **S002** {tier:t4 est:1m tok:1k} Fails on stub. Verify: `true` exits 0.\n- [ ] **S003** {tier:t4 est:1m tok:1k} Review. Verify: `true` exits 0.\n' >"$T/vdt.md"
loopster/new_program.sh vdt "$T/vdt.md" --no-start >/dev/null 2>&1
n0="$(wc -l <loopster/loopster.log)"
env LOOPSTER_CLAUDE_BIN="$T/bin/vd-claude" LOOPSTER_RUNG_TRIAL=all LOOPSTER_RUNG_TRIAL_VENDORS=1 VD_SFAIL=S002 STALL_LIMIT=9 VD="$T/vd.t" \
  loopster/runner.sh >/dev/null 2>&1; rc=$?
tail -n +$((n0 + 1)) loopster/loopster.log >"$T/vdt.log"
VT="$(ls -d loopster/archive/*-vdt 2>/dev/null | tail -n 1)/metrics.jsonl"
f0=$fails; check "vendors trial: shifted steps run on stub:m2, the failed trial retries on opus-medium, the pinned step on Claude (rc=$rc)" \
  bash -c "[ $rc -eq 0 ] && [ \"\$(tr '\n' ' ' <'$T/vd.t')\" = 'stub S001 m2 stub S002 m2 claude S002 opus medium claude S003 opus medium ' ] && grep -q 'trial: S001 vendor opus-medium -> stub:m2\$' '$T/vdt.log' && grep -q 'vendor switch: S002 stub:m2 → opus-medium (rung trial failed)\$' '$T/vdt.log' && grep -qx 'vdt S001 shifted opus-medium stub:m2 t4' loopster/.state/trial && grep -qx 'vdt S003 pinned opus-medium' loopster/.state/trial"
[ "$fails" -gt "$f0" ] && show "$T/vd.t" "$T/vdt.log" loopster/.state/trial
f0=$fails; check "vendors trial: metrics carry trial vendor on the trial attempts only, trial_arm and tier" \
  python3 -c "
import json,sys; r=[json.loads(l) for l in open(sys.argv[1]) if l.strip()]; r=[x for x in r if x.get('kind','attempt')=='attempt']
got=[(x['step'],x['rung'],x.get('trial'),x.get('trial_arm'),x.get('tier')) for x in r]
want=[('S001','stub:m2','vendor','shifted','t4'),('S002','stub:m2','vendor','shifted','t4'),('S002','opus-medium',None,'shifted','t4'),('S003','opus-medium',None,'pinned','t4')]
sys.exit(0 if got==want else print(got) or 1)" "$VT"
[ "$fails" -gt "$f0" ] && show "$VT"
: >"$T/vd.t0"
printf '# Loop tasks — vdt0\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {tier:t4 est:1m tok:1k} Shift. Verify: `true` exits 0.\n' >"$T/vdt0.md"
loopster/new_program.sh vdt0 "$T/vdt0.md" --no-start >/dev/null 2>&1
n0="$(wc -l <loopster/loopster.log)"
env LOOPSTER_CLAUDE_BIN="$T/bin/vd-claude" LOOPSTER_RUNG_TRIAL=all LOOPSTER_RUNG_TRIAL_VENDORS=0 STALL_LIMIT=9 VD="$T/vd.t0" loopster/runner.sh >/dev/null 2>&1; rc=$?
tail -n +$((n0 + 1)) loopster/loopster.log >"$T/vdt0.log"
f0=$fails; check "vendors trial off: LOOPSTER_RUNG_TRIAL_VENDORS=0 keeps the 4.7 shift one rung down on Claude (rc=$rc)" \
  bash -c "[ $rc -eq 0 ] && [ \"\$(tr '\n' ' ' <'$T/vd.t0')\" = 'claude S001 sonnet xhigh ' ] && grep -q 'trial: S001 shifted opus-medium -> sonnet-xhigh\$' '$T/vdt0.log' && ! grep -q 'vendor' '$T/vdt0.log' && grep -qx 'vdt0 S001 shifted opus-medium' loopster/.state/trial"
[ "$fails" -gt "$f0" ] && show "$T/vd.t0" "$T/vdt0.log"
# 4.8 S016b: the usage-limit chain keeps § 6.5 guard 3: S001 (prose-only Verify:) meets Claude's limit and waits for
# Claude (no switch to stub:m2); S002 runs on a Qwen Code agent `qw` whose effort a system settings file refuses:
# the adapter's note is logged as `effort: S002 …`.
cat >"$T/bin/vd-qwen" <<'EOF'
#!/usr/bin/env bash
[ "$1" = --version ] && { echo "0.29.6"; exit 0; }
step="${LOOPSTER_STEP_ID:-$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')}"
echo "qwen $step" >>"$VD"
sed -i.bak "s/^- \[ \] \*\*$step\*\*/- [x] **$step**/" loopster/TASKS.md && rm -f loopster/TASKS.md.bak
git add loopster/TASKS.md && git commit -qm "feat: $step [$step]" -- loopster/TASKS.md
echo '{"type":"system","subtype":"init","session_id":"q-1","model":"m3"}'
echo "{\"type\":\"result\",\"subtype\":\"success\",\"session_id\":\"q-1\",\"is_error\":false,\"num_turns\":1,\"result\":\"STEP_DONE $step\",\"usage\":{\"input_tokens\":10,\"output_tokens\":5,\"total_tokens\":15}}"
EOF
chmod +x "$T/bin/vd-qwen"
printf '\n[qw]\ntype    = qwen\ncommand = %s\n' "$T/bin/vd-qwen" >>"$LOOPSTER_HOME/agents.conf"
printf 't4 = claude:opus-medium stub:m2 qw:m3-high\n' >loopster/tiers.conf
git add loopster/tiers.conf && git commit -qm tiers -- loopster/tiers.conf
: >"$T/vd.x"
printf '# Loop tasks — vdx\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {tier:t4 est:1m tok:1k} Prose. Verify: the page reads well.\n- [ ] **S002** {tier:t4 vendors:qw est:1m tok:1k after:S001} Qwen. Verify: `true` exits 0.\n' >"$T/vdx.md"
loopster/new_program.sh vdx "$T/vdx.md" --no-start >/dev/null 2>&1
n0="$(wc -l <loopster/loopster.log)"
env LOOPSTER_CLAUDE_BIN="$T/bin/vd-claude" VD_LIMIT=S001 LIMIT_FALLBACK_WAIT=5s STALL_LIMIT=9 VD="$T/vd.x" \
  QWEN_CODE_SYSTEM_SETTINGS_PATH="$T/qw-system.json" loopster/runner.sh >/dev/null 2>&1; rc=$?
tail -n +$((n0 + 1)) loopster/loopster.log >"$T/vdx.log"
f0=$fails; check "vendors guard 3: a prose-only Verify: waits for Claude in the usage limit, no chain attempt (rc=$rc)" \
  bash -c "[ $rc -eq 0 ] && [ \"\$(tr '\n' ' ' <'$T/vd.x')\" = 'claude S001 opus medium claude S001 opus medium qwen S002 ' ] && grep -q 'vendor: S001 waits for Claude in the usage limit (its Verify: clause has no command check)\$' '$T/vdx.log' && ! grep -q 'vendor switch: S001' '$T/vdx.log'"
[ "$fails" -gt "$f0" ] && show "$T/vd.x" "$T/vdx.log"
f0=$fails; check "vendors effort: the adapter's note is logged as an effort: line for the step" \
  grep -q 'effort: S002 qw:m3 not applied (a system settings file exists)$' "$T/vdx.log"
[ "$fails" -gt "$f0" ] && show "$T/vdx.log"
f0=$fails; check "vendors switch-first: the not-finished line points at the vendor switch, never at a rung the retry does not use" \
  bash -c "grep -q 'step S004 not finished on opus-medium; next attempt: see vendor switch\.\$' '$T/vd.log' && ! grep -q 'S004 not finished.*escalates to' '$T/vd.log'"
[ "$fails" -gt "$f0" ] && show "$T/vd.log"
unset LOOPSTER_HOME
}

# ==== section providers: provider-neutral data end to end: fake Claude, Codex, Gemini and Qwen CLIs, costs, people, no key value anywhere (4.8 providers)
sec_providers() {
c_repo
section_env 6
# 4.8 S007 (FEATURES § 20.1–20.5): one scratch program of four steps, each on another agent: Claude (json-claude,
# reported cost), Codex (fake codex, account cx-team whose key_env is copied into CODEX_API_KEY), Gemini (fake
# gemini on an unpriced model, account gm-home whose folder goes into GEMINI_CLI_HOME) and Qwen Code (a type qwen
# section for DeepSeek, its own key_env). Every metrics line has provider, model, model_id, effort, agent, account
# and actor = the program's Queued-by:; costs come out per provider ("n/a" = null for the unpriced model);
# status.py --json, people.py and /api/snapshot carry them; no sentinel key value is in any file, log or page.
export LOOPSTER_HOME="$T/kh"; mkdir -p "$LOOPSTER_HOME" "$T/gemhome"
PV_KEY_CX=sk-SENTINEL-pv-codex-5d1a PV_KEY_QW=sk-SENTINEL-pv-qwen-3f7b  # gitleaks:allow (synthetic sentinel)
# one stand-in for the three other CLIs: ticks the first step, commits, logs what it got, prints the agent's stream
cat >"$T/bin/pv-agent" <<'EOF'
#!/usr/bin/env bash
kind="$1"; shift
[ "${1:-}" = --version ] && { echo "$kind 9.9.9"; exit 0; }
id="$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')"
p=noprompt; grep -q 'STEP_DONE' - && p=prompt
case "$kind" in
  codex) k=$([ -n "${CODEX_API_KEY:-}" ] && [ "$CODEX_API_KEY" = "${PV_CX:-}" ] && echo copied || echo none) ;;
  gemini) k="home=${GEMINI_CLI_HOME:-none}" ;;
  qwen) k=$([ -n "${OPENAI_API_KEY:-}" ] && [ "$OPENAI_API_KEY" = "${PV_QW:-}" ] && echo copied || echo none) ;;
esac
echo "$kind $id $p $k" >>"$FAKE_ARGS"
awk 'BEGIN{d=0} !d && /^- \[ \]/ {sub(/^- \[ \]/,"- [x]"); d=1} {print}' loopster/TASKS.md >loopster/TASKS.md.t && mv loopster/TASKS.md.t loopster/TASKS.md
git add loopster/TASKS.md && git commit -qm "step $id [$id]" -- loopster/TASKS.md
case "$kind" in
  codex)
    echo '{"type":"thread.started","thread_id":"th-1"}'
    echo '{"type":"turn.started"}'
    echo "{\"type\":\"item.completed\",\"item\":{\"id\":\"i1\",\"type\":\"agent_message\",\"text\":\"STEP_DONE $id\"}}"
    echo '{"type":"turn.completed","usage":{"input_tokens":1000,"cached_input_tokens":200,"output_tokens":100,"reasoning_output_tokens":10}}' ;;
  gemini)
    echo '{"type":"init","session_id":"g-1","model":"gemini-9-exp"}'
    echo "{\"type\":\"message\",\"role\":\"assistant\",\"content\":\"STEP_DONE $id\",\"delta\":true}"
    echo '{"type":"result","status":"success","stats":{"total_tokens":900,"input_tokens":800,"output_tokens":100,"cached":0,"input":800,"duration_ms":10,"tool_calls":0,"models":{"gemini-9-exp":{"total_tokens":900,"input_tokens":800,"output_tokens":100,"cached":0,"input":800}}}}' ;;
  qwen)
    echo '{"type":"system","subtype":"init","session_id":"q-1","model":"deepseek-chat","qwen_code_version":"0.29.6"}'
    echo "{\"type\":\"assistant\",\"session_id\":\"q-1\",\"message\":{\"model\":\"deepseek-chat\",\"content\":[{\"type\":\"text\",\"text\":\"STEP_DONE $id\"}]}}"
    echo "{\"type\":\"result\",\"subtype\":\"success\",\"session_id\":\"q-1\",\"is_error\":false,\"num_turns\":2,\"result\":\"STEP_DONE $id\",\"usage\":{\"input_tokens\":1200,\"output_tokens\":300,\"cache_read_input_tokens\":200,\"total_tokens\":1500}}" ;;
esac
EOF
chmod +x "$T/bin/pv-agent"
printf '[codex]\ntype    = codex\ncommand = %s codex\n\n[gemini]\ntype    = gemini\ncommand = %s gemini\n\n[dsq]\ntype     = qwen\nprovider = deepseek\ncommand  = %s qwen\nbase_url = https://api.deepseek.com\nkey_env  = PV_QW\n' \
  "$T/bin/pv-agent" "$T/bin/pv-agent" "$T/bin/pv-agent" >"$LOOPSTER_HOME/agents.conf"
printf '[cx-team]\nagent   = codex\nkey_env = PV_CX\n\n[gm-home]\nagent      = gemini\nconfig_dir = %s\n' "$T/gemhome" >"$LOOPSTER_HOME/accounts.conf"
chmod 600 "$LOOPSTER_HOME/agents.conf" "$LOOPSTER_HOME/accounts.conf"
printf 'LOOPSTER_LADDER="sonnet-medium codex:gpt-5-codex-medium gemini:gemini-9-exp dsq:deepseek-chat opus-high"\nLOOPSTER_DEFAULT_RUNG="sonnet-medium"\n' >>loopster/models.conf
git commit -qm ladder -- loopster/models.conf
printf '# Loop tasks — pvmix\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:sonnet-medium est:1m tok:1k} On Claude. Verify: `true` exits 0.\n- [ ] **S002** {rung:codex:gpt-5-codex-medium est:1m tok:1k} On Codex. Verify: `true` exits 0.\n- [ ] **S003** {rung:gemini:gemini-9-exp est:1m tok:1k} On Gemini. Verify: `true` exits 0.\n- [ ] **S004** {rung:dsq:deepseek-chat est:1m tok:1k} On Qwen Code. Verify: `true` exits 0.\n' >"$T/pvmix.md"
LOOPSTER_CONTROLS_ACTOR=pv-owner loopster/new_program.sh pvmix "$T/pvmix.md" --no-start >/dev/null 2>&1
: >"$FAKE_ARGS"
env LOOPSTER_ACCOUNTS="codex=cx-team gemini=gm-home" PV_CX="$PV_KEY_CX" PV_QW="$PV_KEY_QW" LOOPSTER_CLAUDE_BIN="$T/bin/json-claude" \
  STALL_LIMIT=9 loopster/runner.sh >"$T/pv.out" 2>&1; rc=$?
PVM="$(ls -d loopster/archive/*-pvmix 2>/dev/null | tail -n 1)/metrics.jsonl"
pvmet() { python3 -c "import json,sys; r=[json.loads(l) for l in open(sys.argv[1]) if l.strip()]; a=[x for x in r if not x.get('kind')]; sys.exit(0 if ($1) else 1)" "$PVM"; }
f0=$fails; check "providers: the four-agent program finishes, each step on its own agent (rc=$rc)" \
  bash -c "[ $rc -eq 0 ] && grep -q '^Queued-by: pv-owner\$' loopster/archive/*-pvmix/TASKS.md && [ \"\$(cut -d' ' -f1-4 '$FAKE_ARGS' | grep -v '^ARGS' | tr '\n' '|')\" = 'codex S002 prompt copied|gemini S003 prompt home=$T/gemhome|qwen S004 prompt copied|' ]"; [ "$fails" = "$f0" ] || show "$FAKE_ARGS" loopster/loopster.log
f0=$fails; check "providers: every metrics line has agent, provider, model, model_id, effort, account and actor (Queued-by)" \
  pvmet "len(a)==4 and all(all(k in x for k in ('agent','provider','model','model_id','effort','account','actor')) and x['actor']=='pv-owner' for x in r) and [(x['step'],x['agent'],x['provider'],x['model'],x['effort'],x['account']) for x in a]==[('S001','claude','claude','sonnet','medium','default'),('S002','codex','openai','gpt-5-codex','medium','cx-team'),('S003','gemini','google','gemini-9-exp',None,'gm-home'),('S004','dsq','deepseek','deepseek-chat',None,'default')] and a[2]['model_id']=='gemini-9-exp'"; [ "$fails" = "$f0" ] || show "$PVM"
# costs per provider through the one cost definition (engine/prices.cost_of): Claude reported, Codex and DeepSeek
# priced from the built-in table with its date, the unpriced Gemini model null ("n/a")
python3 -B - "$PVM" "$KIT" >"$T/pv.cost" 2>&1 <<'EOF'
import json, sys
sys.path.insert(0, sys.argv[2] + "/engine")
import prices
for l in open(sys.argv[1]):
    r = json.loads(l)
    if not r.get("kind"):
        c = prices.cost_of(r)
        print(r["step"], r["provider"], c["source"], "none" if c["usd"] is None else ("%.6f" % c["usd"]), c["price_date"] or "-", r.get("price_date") or "-")
print("sum", prices.sum_costs([json.loads(l) for l in open(sys.argv[1]) if not json.loads(l).get("kind")])["text"])
EOF
f0=$fails; check "providers: cost per provider (Claude reported, Codex and DeepSeek priced with a price date, Gemini n/a, sum partial *)" \
  bash -c "grep -q '^S001 claude reported 0.500000 ' '$T/pv.cost' && grep -Eq '^S002 openai priced 0\\.00[0-9]+ [0-9]{4}-[0-9]{2}-[0-9]{2} ' '$T/pv.cost' && grep -q '^S003 google none none - -\$' '$T/pv.cost' && grep -Eq '^S004 deepseek priced 0\\.000[0-9]+ [0-9]{4}-' '$T/pv.cost' && grep -Eq '^sum \\\$0\\.50[0-9]*\\*\$' '$T/pv.cost'"; [ "$fails" = "$f0" ] || show "$T/pv.cost"
# launch-env hands the runners variable NAMES only (env_from), never a value
env PV_CX="$PV_KEY_CX" python3 -B loopster/engine/accounts.py launch-env --agent codex --choice "codex=cx-team" >"$T/pv.le" 2>&1; lrc=$?
f0=$fails; check "providers: accounts launch-env gives env_from CODEX_API_KEY PV_CX (a name), never the value (rc=$lrc)" \
  bash -c "[ $lrc -eq 0 ] && grep -qx 'account=cx-team' '$T/pv.le' && grep -qx 'env_from CODEX_API_KEY PV_CX' '$T/pv.le' && ! grep -q SENTINEL '$T/pv.le'"; [ "$fails" = "$f0" ] || show "$T/pv.le"
python3 -B loopster/status.py --json >"$T/pv.st.json" 2>"$T/pv.st.err"
f0=$fails; check "providers: status.py --json carries each rung's agent and cost (Gemini null = n/a; the total counts the priced ones)" \
  python3 -c "import json,sys; d=json.load(open(sys.argv[1])); g=d['rungs']; sys.exit(0 if g['sonnet-medium']['agent']=='claude' and abs(g['sonnet-medium']['cost']-0.5)<1e-9 and g['codex:gpt-5-codex-medium']['agent']=='codex' and g['codex:gpt-5-codex-medium']['cost']>0 and g['gemini:gemini-9-exp']['cost'] is None and g['dsq:deepseek-chat']['agent']=='dsq' and g['dsq:deepseek-chat']['cost']>0 and d['cost_all']>0.5 else 1)" "$T/pv.st.json"; [ "$fails" = "$f0" ] || show "$T/pv.st.json" "$T/pv.st.err"
# 4.8 S014 (FEATURES § 19.4): status.py --json rows per provider, account and person; rungs carry provider, model, effort
f0=$fails; check "providers: status.py --json has Done by provider / account / person rows (claude reported, openai and deepseek priced, google n/a; cx-team, gm-home; pv-owner 4)" \
  python3 -c "import json,sys; d=json.load(open(sys.argv[1])); pv={r['provider']: r['cost_usd'] for r in d['providers']}; ac={r['label'] for r in d['accounts']}; pp={r['actor']: r['attempts'] for r in d['people']}; g=d['rungs']['codex:gpt-5-codex-medium']; sys.exit(0 if abs(pv['claude']-0.5)<1e-9 and pv['openai']>0 and pv['deepseek']>0 and pv['google'] is None and {'default','cx-team','gm-home'}<=ac and pp.get('pv-owner')==4 and (g['provider'],g['model'],g['effort'])==('openai','gpt-5-codex','medium') else 1)" "$T/pv.st.json"; [ "$fails" = "$f0" ] || python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print(json.dumps({k: d.get(k) for k in ('providers','accounts','people')})[:1500])" "$T/pv.st.json"
python3 -B loopster/engine/people.py --loop loopster --json >"$T/pv.people.json" 2>&1
f0=$fails; check "providers: people.py lists pv-owner with the program's four attempts" \
  python3 -c "import json,sys; d=json.load(open(sys.argv[1])); rows=d if isinstance(d,list) else (d.get('people') or d.get('rows') or []); p=[x for x in rows if x.get('actor')=='pv-owner']; sys.exit(0 if len(p)==1 and p[0].get('attempts')==4 else 1)" "$T/pv.people.json"; [ "$fails" = "$f0" ] || show "$T/pv.people.json"
# the web: /api/snapshot of a test server on a free port (never 8765) carries the agents and costs; no page has a key
python3 -B - "$KIT" "$T/pvweb" "$T/pv.snap.json" >"$T/pv.web" 2>&1 <<'EOF'
import json, os, subprocess, sys, time, urllib.request
kit, state, out = sys.argv[1:4]
os.makedirs(state, exist_ok=True)
log = open(os.path.join(state, "web.out"), "w")
srv = subprocess.Popen([sys.executable, "-B", os.path.join(kit, "web", "server.py"), "--port", "0", "--root", os.getcwd(),
                        "--pid-file", os.path.join(state, "pid")], stdout=log, stderr=subprocess.STDOUT,
                       env=dict(os.environ, LOOPSTER_WEB_STATE=state))
try:
    end, port = time.time() + 30, 0
    while not port and time.time() < end and srv.poll() is None:
        try:
            port = int(open(os.path.join(state, "pid")).read().split()[1])
        except (OSError, IndexError, ValueError):
            time.sleep(0.1)
    tok = open(os.path.join(state, "token")).read().strip()   # the test server's token: read at run time, never printed
    get = lambda path: urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%d%s" % (port, path),
                                              headers={"X-Loop-Token": tok}), timeout=20).read().decode("utf-8")
    root = os.path.realpath(os.getcwd())
    pid = [x["id"] for x in json.loads(get("/api/platforms")) if os.path.realpath(x["root"]) == root][0]
    pages = {p: get(p) for p in ("/", "/sessions", "/api/platforms", "/api/snapshot?p=" + pid, "/api/log?p=" + pid,
                                 "/api/tree?p=" + pid, "/api/accounts", "/api/sessions")}
    open(out, "w").write(pages["/api/snapshot?p=" + pid])
    print("pages", len(pages), "sentinel", sum(1 for v in pages.values() if "SENTINEL" in v))
except Exception as e:  # noqa: BLE001 — the check reports it
    print("error", e)
finally:
    srv.terminate()
    try:
        srv.wait(10)
    except subprocess.TimeoutExpired:
        srv.kill()
EOF
f0=$fails; check "providers: /api/snapshot's token panel costs every provider through the one cost definition (= status.py cost_all) and names the Gemini and DeepSeek models; no page or API answer has a key value" \
  bash -c "grep -qx 'pages 8 sentinel 0' '$T/pv.web' && python3 -c \"import json,sys; d=json.load(open(sys.argv[1]))['tokens']; st=json.load(open(sys.argv[2])); m=dict(d['models']); sys.exit(0 if abs(d['cost']-st['cost_all'])<1e-9 and 0.5<d['cost']<0.51 and d['sessions']==4 and m.get('gemini-9-exp')==900 and m.get('deepseek-chat')==1500 else 1)\" '$T/pv.snap.json' '$T/pv.st.json'"; [ "$fails" = "$f0" ] || { show "$T/pv.web"; python3 -c "import json,sys; print(json.dumps(json.load(open(sys.argv[1])).get('tokens'))[:1500])" "$T/pv.snap.json"; }
# 4.8 S013 (FEATURES § 19.3): the snapshot's providers, models, accounts and people rows (one aggregate with /api/overview)
f0=$fails; check "providers: /api/snapshot carries the project's providers, models, accounts and people rows (one attempt per provider, four for pv-owner)" \
  python3 -c "import json,sys; d=json.load(open(sys.argv[1])); pv={r['provider']: r['attempts'] for r in d['providers']}; pp={r['actor']: r['attempts'] for r in d['people']}; ac={r['label'] for r in d['accounts']}; sys.exit(0 if pv=={'claude':1,'openai':1,'google':1,'deepseek':1} and len(d['models'])==4 and pp.get('pv-owner')==4 and {'cx-team','gm-home'}<=ac else 1)" "$T/pv.snap.json"; [ "$fails" = "$f0" ] || python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print(json.dumps({k: d.get(k) for k in ('providers','accounts','people')})[:1500])" "$T/pv.snap.json"
f0=$fails; check "providers: no key value in any file under the scratch platform, the kit home, the web state or the run's output" \
  bash -c "! grep -rqs SENTINEL . '$LOOPSTER_HOME' '$T/pvweb' '$T/pv.out' '$FAKE_ARGS' && [ -z \"\$(git status --short)\" ]"; [ "$fails" = "$f0" ] || { grep -rls SENTINEL . "$LOOPSTER_HOME" "$T/pvweb" "$T/pv.out" | head; git status --short; }
unset LOOPSTER_HOME
}

# ==== section notify: notification hooks: asynchronous emit, events, LOOPSTER_NOTIFY=off makes no call (5e notify)
sec_notify() {
c_repo
section_env 6
# 5e. kit 4.1 notifications (S015, FEATURES §§ 7.4, 7.10): a fake loopster/engine/notify.py records its argv, then sleeps
# 120 s. With LOOPSTER_NOTIFY=on the runner starts it in the background and never waits (the program still ends at
# once); step_done, program_done, all_done and runner_stopped reach it. LOOPSTER_NOTIFY off (default): never called.
cp loopster/engine/notify.py "$T/notify.py.keep"
export FAKE_NOTIFY="$T/notify.calls"
cat >loopster/engine/notify.py <<'EOF'
import os, sys, time
with open(os.environ["FAKE_NOTIFY"], "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\n")
time.sleep(120)
EOF
cat >"$T/bin/nt-claude" <<'EOF'
#!/usr/bin/env bash
id="$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')"
awk 'BEGIN{d=0} !d && /^- \[ \]/ {sub(/^- \[ \]/,"- [x]"); d=1} {print}' loopster/TASKS.md >loopster/TASKS.md.t && mv loopster/TASKS.md.t loopster/TASKS.md
git add loopster/TASKS.md && git commit -qm "step $id [$id]" -- loopster/TASKS.md
echo "STEP_DONE $id"
EOF
chmod +x "$T/bin/nt-claude"
nt_run() { # <program> [env …]: a two-step program; sets rc and secs
  printf '# Loop tasks — %s\n\n## Context loading\n- none\n\n## T1\n\n- [ ] **S001** {rung:sonnet-medium est:1m tok:1k} One. Verify: `true` exits 0.\n- [ ] **S002** {rung:sonnet-medium est:1m tok:1k} Two. Verify: `true` exits 0.\n' "$1" >"$T/$1.md"
  loopster/new_program.sh "$1" "$T/$1.md" --no-start >/dev/null 2>&1
  : >"$FAKE_NOTIFY"; local t0; t0="$(date +%s)"
  env "${@:2}" LOOPSTER_CLAUDE_BIN="$T/bin/nt-claude" PAUSE_SECONDS=0 loopster/runner.sh >/dev/null 2>&1; rc=$?
  secs=$(( $(date +%s) - t0 ))
}
nt_wait() { local i; for i in $(seq 1 50); do grep -q -- "$1" "$FAKE_NOTIFY" 2>/dev/null && return 0; sleep 0.2; done; return 1; }
nt_run nton LOOPSTER_NOTIFY=on
nt_wait 'emit --event all_done'
check "notify on: a notifier that sleeps 120 s does not delay the runner (rc=$rc, ${secs}s)" bash -c "[ $rc -eq 0 ] && [ $secs -lt 60 ]"
check "notify on: step_done for S001 and S002, program_done and all_done reach notify.py; no runner_stopped" \
  bash -c "grep -q -- '--loop .*/loopster emit --event step_done --program nton --step S001\$' '$FAKE_NOTIFY' && grep -q -- 'emit --event step_done --program nton --step S002\$' '$FAKE_NOTIFY' && grep -q -- 'emit --event program_done --program nton\$' '$FAKE_NOTIFY' && grep -q -- 'emit --event all_done' '$FAKE_NOTIFY' && ! grep -q runner_stopped '$FAKE_NOTIFY'" || show "$FAKE_NOTIFY"
nt_run ntstop LOOPSTER_NOTIFY=on MAX_ITERATIONS=1
nt_wait 'emit --event runner_stopped'
check "notify on: a runner that stops early (MAX_ITERATIONS) sends runner_stopped, not all_done (rc=$rc)" \
  bash -c "[ $rc -eq 3 ] && grep -q -- 'emit --event runner_stopped --program ntstop' '$FAKE_NOTIFY' && ! grep -q -- 'all_done' '$FAKE_NOTIFY'" || show "$FAKE_NOTIFY"
LOOPSTER_CLAUDE_BIN="$T/bin/nt-claude" PAUSE_SECONDS=0 loopster/runner.sh >/dev/null 2>&1   # finish ntstop, notifications off
nt_run ntoff
sleep 1
check "notify off (default): notify.py is never called (rc=$rc)" bash -c "[ $rc -eq 0 ] && [ ! -s '$FAKE_NOTIFY' ]" || show "$FAKE_NOTIFY"
cp "$T/notify.py.keep" loopster/engine/notify.py
check "notify: the tree is clean again" bash -c "[ -z \"\$(git status --short)\" ]"
unset FAKE_NOTIFY
}

# ==== section schedule: scheduled controls in the runner: after-step rules, time rules in a wait (5f schedule)
sec_schedule() {
section_env 6
# 5f. kit 4.1 scheduled controls in the runner (S033, FEATURES § 12.6): stop-after-step and pause-after-step fire
# right after that step is ticked (`schedule fired: <kind> <args> (<rule id>)` follows its `step done:` line); a time
# rule fires inside an owner-hold wait (resume-at releases the hold and starts no second runner); status --steps
# shows the next scheduled action.
ovrepo "$T/sc1/app"; cd "$T/sc1/app" || exit 1
program sc1; loopster/new_program.sh sc1 "$T/sc1.md" --no-start >/dev/null 2>&1
python3 -B loopster/controls.py schedule add stop-after-step S001 >/dev/null 2>&1; arc=$?
python3 -B loopster/status.py --steps >"$T/sc1.steps" 2>&1
SC1F="$(git rev-parse --absolute-git-dir)/loop-stop"; rm -f "$SC1F"
loopster/runner.sh >/dev/null 2>&1; rc=$?
check "schedule: stop-after-step S001 fires right after its tick; the runner exits 7 and the stop flag stays (rc=$arc/$rc)" bash -c "[ $arc -eq 0 ] && [ $rc -eq 7 ] && grep -q '^- \[x\] \*\*S001\*\*' loopster/TASKS.md && grep -q '^- \[ \] \*\*S002\*\*' loopster/TASKS.md && [ -e '$SC1F' ] && sed 's/^\[[^]]*\] //' loopster/loopster.log | grep -A1 '^step done: S001' | grep -qE '^schedule fired: stop-after-step S001 \(r[0-9a-f]{8}\)\$' && grep -q 'stop requested by stop flag' loopster/loopster.log" || show loopster/loopster.log
check "schedule: status --steps showed the next scheduled action; the rule is fired now" bash -c "grep -q 'Next scheduled:\*\* stop after S001' '$T/sc1.steps' && python3 -B loopster/controls.py schedule list --all | grep -q 'fired *stop-after-step S001'" || show "$T/sc1.steps"
rm -f "$SC1F"
ovrepo "$T/sc2/app"; cd "$T/sc2/app" || exit 1
program sc2; loopster/new_program.sh sc2 "$T/sc2.md" --no-start >/dev/null 2>&1
python3 -B loopster/controls.py schedule add pause-after-step S001 >/dev/null 2>&1
(loopster/runner.sh >/dev/null 2>&1; echo $? >"$T/sc2.rc") & spid=$!
waitfor 30 grep -qsx kind=hold loopster/.state/wait; cp loopster/.state/owner_hold "$T/sc2.hold" 2>/dev/null; cp loopster/TASKS.md "$T/sc2.tasks"
python3 -B loopster/controls.py release >/dev/null 2>&1 || rm -f loopster/.state/owner_hold
wait "$spid"
check "schedule: pause-after-step S001 holds the next step (reason schedule <rule id>) until released (rc=$(cat "$T/sc2.rc"))" bash -c "[ \"\$(cat '$T/sc2.rc')\" = 0 ] && grep -qE '^reason=schedule r[0-9a-f]{8}\$' '$T/sc2.hold' && grep -q '^- \[ \] \*\*S002\*\*' '$T/sc2.tasks' && sed 's/^\[[^]]*\] //' loopster/loopster.log | grep -A1 '^step done: S001' | grep -qE '^schedule fired: pause-after-step S001 \(r[0-9a-f]{8}\)\$' && grep -q 'archived program sc2' loopster/loopster.log" || show loopster/loopster.log
ovrepo "$T/sc3/app"; cd "$T/sc3/app" || exit 1
program sc3; loopster/new_program.sh sc3 "$T/sc3.md" --no-start >/dev/null 2>&1; mkdir -p loopster/.state
printf 'until=0\nby=cli\n' >loopster/.state/owner_hold
t0=$(date +%s)
printf '{"version": 1, "rules": [{"id": "r0000abcd", "kind": "resume-at", "at": %s, "state": "pending", "created": %s, "by": "cli", "note": ""}]}\n' $((t0 + 4)) "$t0" >loopster/.state/schedule.json
(loopster/runner.sh >/dev/null 2>&1; echo $? >"$T/sc3.rc") & spid=$!
waitfor 45 test -f "$T/sc3.rc" || rm -f loopster/.state/owner_hold
wait "$spid"; t1=$(date +%s)
check "schedule: resume-at fires inside an owner-hold wait, releases the hold, starts no second runner (rc=$(cat "$T/sc3.rc"), $((t1 - t0)) s)" bash -c "[ \"\$(cat '$T/sc3.rc')\" = 0 ] && [ $((t1 - t0)) -lt 45 ] && grep -qE 'schedule fired: resume-at [0-9-]+ [0-9:]+ .* \(r0000abcd\)' loopster/loopster.log && python3 -B loopster/controls.py schedule list --all --json | grep -q 'runner already active: not started' && grep -q 'archived program sc3' loopster/loopster.log && [ ! -e loopster/.state/owner_hold ]" || show loopster/loopster.log
}

# ==== section tokens: token CLI: create, list, revoke; a revoked token refused by a test server (5h tokens)
sec_tokens() {
# 5h. kit 4.1 scoped tokens (S053, FEATURES § 13): `loop-kit token create|list|revoke` on a temp kit home, and
# server.py on a free port reading the same tokens.json: the scoped token answers 200 on GET /api/token/me
# until it is revoked, then 401 "token revoked". Only hashes on disk; tokens.log lines name cli:<user>.
mkdir -p "$T/tk/home" "$T/tk/roots" || exit 1; cd "$T/tk" || exit 1
tkenv() { env LOOPSTER_HOME="$T/tk/home" LOOPSTER_WEB_STATE="$T/tk/state" LOOPSTER_CONFIG="" LOOPSTER_WEB_ROOTS="$T/tk/roots" "$@"; }
tkcli() { tkenv "$KIT/bin/loop-kit" token "$@"; }
tkcli create --label selftest --preset viewer --expires 7d --json >"$T/tk/create.json" 2>"$T/tk/create.err"; crc=$?
tid="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["token"]["id"])' "$T/tk/create.json" 2>/dev/null)"
tsec="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["secret"])' "$T/tk/create.json" 2>/dev/null)"
check "tokens: create prints the id and the secret once (rc=$crc)" bash -c "[ $crc -eq 0 ] && [[ '$tid' =~ ^t[0-9a-f]{8}\$ ]] && [[ \"\$1\" == lt1.$tid.* ]]" _ "$tsec" || show "$T/tk/create.err"
check "tokens: tokens.json is 0600 and holds the hash, never the secret" bash -c "[ \"\$(stat -c %a '$T/tk/home/tokens.json' 2>/dev/null || stat -f %Lp '$T/tk/home/tokens.json')\" = 600 ] && grep -q 'sha256:' '$T/tk/home/tokens.json' && ! grep -qF \"\$1\" '$T/tk/home/tokens.json'" _ "$tsec"
tkcli list >"$T/tk/list1.out" 2>&1; lrc=$?
check "tokens: list shows the token active (rc=$lrc)" bash -c "[ $lrc -eq 0 ] && grep -E '^$tid ' '$T/tk/list1.out' | grep -q 'selftest' && grep -E '^$tid ' '$T/tk/list1.out' | grep -q 'active'" || show "$T/tk/list1.out"
cat >"$T/tk/me.py" <<'EOF'
import json, sys, urllib.request, urllib.error
req = urllib.request.Request(sys.argv[1] + "/api/token/me", headers={"X-Loop-Token": sys.stdin.read().strip()})
try:
    with urllib.request.urlopen(req, timeout=20) as r: print(r.status, json.load(r).get("id", ""))
except urllib.error.HTTPError as e: print(e.code, e.read().decode("utf-8", "replace").replace("\n", " "))
except Exception as e: print("ERR %s" % type(e).__name__)
EOF
tport="$(python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])')"
tkenv python3 -B "$KIT/web/server.py" --port "$tport" >"$T/tk/web.out" 2>&1 & tpid=$!
waitfor 15 grep -q 'loopster web: http' "$T/tk/web.out"
turl="http://127.0.0.1:$tport"
m1="$(printf '%s' "$tsec" | python3 -I "$T/tk/me.py" "$turl")"
check "tokens: the test server accepts the scoped token ($m1)" bash -c "[ '$m1' = '200 $tid' ]" || show "$T/tk/web.out"
tkcli revoke "$tid" >"$T/tk/revoke.out" 2>&1; rrc=$?
m2="$(printf '%s' "$tsec" | python3 -I "$T/tk/me.py" "$turl")"
check "tokens: revoke, then the same server refuses it at once with 401 token revoked (rc=$rrc; $m2)" bash -c "[ $rrc -eq 0 ] && grep -q \"revoked $tid\" '$T/tk/revoke.out' && [[ \"\$1\" == '401 '*'token revoked'* ]]" _ "$m2"
tkcli list >"$T/tk/list2.out" 2>&1
check "tokens: list shows it revoked; tokens.log has create and revoke by cli:<user>, no secret" bash -c "grep -E '^$tid ' '$T/tk/list2.out' | grep -q revoked && grep -q \" create $tid selftest .* by cli:\" '$T/tk/state/tokens.log' && grep -q \" revoke $tid by cli:\" '$T/tk/state/tokens.log' && ! grep -q 'lt1\\.' '$T/tk/state/tokens.log'" || show "$T/tk/state/tokens.log"
kill "$tpid" 2>/dev/null; waitfor 10 bash -c "! kill -0 $tpid 2>/dev/null"
check "tokens: the test server stopped (no leftover process)" bash -c "! kill -0 $tpid 2>/dev/null"
}

# ==== section adopt: adopting older projects: knowledge bootstrap first, brief step S000b, new_program queues for adoption, LOOPSTER_ADOPT=off (4.10 S005)
sec_adopt() {
section_env 5
# FEATURES § 22.9. Every other section runs with LOOPSTER_ADOPT=off (set at the top); here it is on, the default.
export LOOPSTER_ADOPT=on LOOPSTER_TEMPLATES_DIR="$KIT/templates"
cat >"$T/bin/ad-claude" <<'EOF'
#!/usr/bin/env bash
step="$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*')"; p="$(sed -n 's/^<!-- program: \(.*\) -->$/\1/p' loopster/TASKS.md)"
echo "$p:$step" >>"$AD_ORDER"; files=""
if [ "$p:$step" = knowledge-files:S001 ]; then
  mkdir -p loopster/knowledge; for n in map facts contracts; do printf '# %s\n' "$n" >"loopster/knowledge/$n.md"; done; files=loopster/knowledge
fi
sed -i.bak "s/^- \[ \] \*\*$step\*\*/- [x] **$step**/" loopster/TASKS.md && rm -f loopster/TASKS.md.bak
printf '\n### %s — DONE — now\n- Did: stand-in\n' "$step" >>loopster/PROGRESS.md
git add loopster/TASKS.md loopster/PROGRESS.md $files && git commit -qm "feat: $step [$step]" -- loopster/TASKS.md loopster/PROGRESS.md $files
echo "STEP_DONE $step"
EOF
chmod +x "$T/bin/ad-claude"
mkdir -p "$T/adbin"; printf '#!/usr/bin/env bash\ncase "$*" in *adopt.py*) echo "$*" >>"$AD_PYLOG" ;; esac\nexec "%s" "$@"\n' "$(command -v python3)" >"$T/adbin/python3"; chmod +x "$T/adbin/python3"
ad_prog() { # <file> <title> <open steps> [topic heading]
  local i; { printf '# Loop tasks — %s\n\nProgram: adopt self-test.\n\n## Context loading\n- none\n\n## %s\n\n' "$2" "${4:-T1 — Work}"
    for i in $(seq 1 "$3"); do printf -- '- [ ] **S%03d** {rung:opus-high} Step %d. Verify: true\n' "$i" "$i"; done; } >"$1"
}
ad_repo() { # <dir> <code: 1|0> [keep: leave PROJECT-SPECIFICS-PENDING]
  newrepo "$1"; [ "$2" = 1 ] && (cd "$1" && printf 'def one():\n    return 1\n' >app.py && git add app.py && git commit -qm app)
  "$KIT/install.sh" "$1" >/dev/null 2>&1; cd "$1" || exit 1
  [ -n "${3:-}" ] || { sed -i.bak '/PROJECT-SPECIFICS-PENDING/d' loopster/RULES.md && rm -f loopster/RULES.md.bak && git commit -qm rules -- loopster/RULES.md; }
}
ad_know() { mkdir -p loopster/knowledge; for n in map facts contracts; do printf '# %s\n' "$n" >"loopster/knowledge/$n.md"; done; git add loopster/knowledge && git commit -qm knowledge; }
ad_run() { # <log copy> [env …]: the runner until nothing is left, with the stand-in; AD_RC its exit code
  local n0; n0="$(wc -l <loopster/loopster.log 2>/dev/null || echo 0)"; : >"$T/ad.order"
  env AD_ORDER="$T/ad.order" LOOPSTER_CLAUDE_BIN="$T/bin/ad-claude" "${@:2}" loopster/runner.sh >/dev/null 2>&1; AD_RC=$?
  tail -n +$((n0 + 1)) loopster/loopster.log >"$1"
}
ad_lines() { grep -E '\] (adopt: |started program )' "$1" | sed 's/^\[[^]]*\] //'; }   # <log>
ad_seq() { local p="$1" n="$2" i; for i in $(seq 1 "$n"); do printf '%s:S%03d\n' "$p" "$i"; done; }
ad_arch() { ls -d loopster/archive/*-"$1" 2>/dev/null | head -n 1; }
ad_ticked() { sed 's/^- \[ \]/- [x]/' "$1"; }
ad_start() { git show "$(git log --format=%h --grep="^chore(loopster): start program $1\$" | head -n 1):loopster/TASKS.md"; }

# (1) An older project: no knowledge files, an active program, big (12 open steps) and small (4) queued.
ad_repo "$T/ad/a" 1
ad_prog "$T/act.md" act 10; ad_prog "$T/big.md" big 12; ad_prog "$T/small.md" small 4
LOOPSTER_ADOPT=off loopster/new_program.sh act "$T/act.md" --no-start >/dev/null 2>&1
loopster/new_program.sh big "$T/big.md" --no-start >/dev/null 2>&1; loopster/new_program.sh small "$T/small.md" --no-start >/dev/null 2>&1
cp loopster/TASKS.md "$T/ad-act.before"; cp loopster/queue/*-big.md "$T/ad-big.queued"
ad_run "$T/ad-a.log"
{ ad_seq act 10; ad_seq knowledge-files 6; echo big:S000b; ad_seq big 12; ad_seq small 4; } >"$T/ad-a.want"
printf '%s\n' 'adopt: knowledge files first (missing: map.md, facts.md, contracts.md)' 'started program knowledge-files (6 steps)' \
  'adopt: brief step S000b for big (12 open steps)' 'started program big (13 steps)' 'adopt: no brief step for small (4 open steps < 10)' 'started program small (4 steps)' >"$T/ad-a.lines"
ad_a_order() { [ "$AD_RC" -eq 0 ] && cmp -s "$T/ad.order" "$T/ad-a.want" && cmp -s <(ad_lines "$T/ad-a.log") "$T/ad-a.lines"; }
f0=$fails; check "adopt: older project: the active program runs unedited, then knowledge-files, then big with S000b, then small; log lines as § 22.6 (rc=$AD_RC)" ad_a_order; [ "$fails" = "$f0" ] || { show "$T/ad-a.log"; diff "$T/ad.order" "$T/ad-a.want" | head -n 10; }
ad_a_files() {
  ad_ticked "$T/ad-act.before" | cmp -s - "$(ad_arch act)/TASKS.md" || return 1
  [ -n "$(git log --format=%h --grep='^chore(loopster): start program knowledge-files$')" ] && [ -n "$(ad_arch knowledge-files)" ] || return 1
  [ ! -e loopster/.state/adopt-knowledge.md ] && [ -z "$(ls loopster/queue/*.md 2>/dev/null)" ] && [ -z "$(git status --short)" ] || return 1
  local line; line="$(python3 -B loopster/engine/adopt.py brief-step big --repo .)"
  [ "$(ad_start big | grep -c '\*\*S000b\*\*')" -eq 1 ] && [ "$(ad_start big | grep -B1 -m1 '^- \[ \] \*\*S001\*\*' | head -n 1)" = "$line" ] || return 1
  python3 -B loopster/engine/adopt.py brief-step big --repo . --insert "$T/ad-big.queued" >/dev/null && ad_ticked "$T/ad-big.queued" | cmp -s - "$(ad_arch big)/TASKS.md"
}
f0=$fails; check "adopt: older project: act's TASKS unchanged; knowledge-files started and archived; big's start commit holds the brief-step line once, before S001; queue empty, tree clean" ad_a_files; [ "$fails" = "$f0" ] || { ad_start big | sed -n 1,16p; git status --short; }

# (2) LOOPSTER_ADOPT=off: the same project behaves as 4.9 (no adopt.py call, no log line, the queued bytes installed).
ad_repo "$T/ad/b" 1; export AD_PYLOG="$T/ad-py.log"; : >"$AD_PYLOG"
PATH="$T/adbin:$PATH" LOOPSTER_ADOPT=off loopster/new_program.sh act "$T/act.md" --no-start >/dev/null 2>&1
PATH="$T/adbin:$PATH" LOOPSTER_ADOPT=off loopster/new_program.sh big "$T/big.md" --no-start >/dev/null 2>&1
PATH="$T/adbin:$PATH" LOOPSTER_ADOPT=off loopster/new_program.sh small "$T/small.md" --no-start >/dev/null 2>&1
cp loopster/queue/*-big.md "$T/ad-bigoff.queued"; cp loopster/queue/*-small.md "$T/ad-smalloff.queued"
ad_run "$T/ad-b.log" PATH="$T/adbin:$PATH" LOOPSTER_ADOPT=off
ad_b_off() { [ "$AD_RC" -eq 0 ] && cmp -s "$T/ad.order" <(ad_seq act 10; ad_seq big 12; ad_seq small 4) && ! grep -q 'adopt' "$T/ad-b.log" && [ ! -s "$AD_PYLOG" ] &&
  ad_ticked "$T/ad-bigoff.queued" | cmp -s - "$(ad_arch big)/TASKS.md" && ad_ticked "$T/ad-smalloff.queued" | cmp -s - "$(ad_arch small)/TASKS.md" && [ -z "$(ad_arch knowledge-files)" ] && [ ! -e loopster/OWNER_QUEUE.md ]; }
f0=$fails; check "adopt: off: no adopt.py call, no adopt log line, no bootstrap; the queued files run byte for byte as 4.9 (rc=$AD_RC)" ad_b_off; [ "$fails" = "$f0" ] || { show "$T/ad-b.log" "$AD_PYLOG"; }

# (3) new_program, no active program, no runner: adoption work → queued, then adopted at the runner start, in the
# order S000, S000r, S000b (PROJECT-SPECIFICS-PENDING kept, plan review on); no work → installed directly as 4.9.
ad_repo "$T/ad/c" 1 keep; ad_know
LOOPSTER_PLAN_REVIEW=on loopster/new_program.sh big "$T/big.md" --no-start >"$T/ad-c.out" 2>&1
ad_c_queued() { grep -qE '^queued: .*/loopster/queue/[0-9]{14}-big\.md \(Loopster adopts it when the runner starts it: brief step S000b\)$' "$T/ad-c.out" && [ ! -e loopster/TASKS.md ]; }
f0=$fails; check "adopt: new_program with no runner queues a program adoption will change and says why" ad_c_queued; [ "$fails" = "$f0" ] || show "$T/ad-c.out"
ad_run "$T/ad-c.log" MAX_ITERATIONS=1
ad_c_order() { [ "$(ad_start big | grep -o '^- \[ \] \*\*S[0-9a-z]*\*\*' | head -n 4 | sed 's/.*\*\*\(S[0-9a-z]*\)\*\*/\1/' | tr '\n' ' ')" = 'S000 S000r S000b S001 ' ] &&
  grep -qF 'adopt: brief step S000b for big (13 open steps)' "$T/ad-c.log" && [ "$(ad_start big | grep -c '\*\*S000b\*\*')" -eq 1 ]; }
f0=$fails; check "adopt: the runner start adopts it: S000, S000r, S000b, then the program's steps" ad_c_order; [ "$fails" = "$f0" ] || { show "$T/ad-c.log"; ad_start big | grep '^- \['; }

# (4) Knowledge present: small installs directly; queued behind it: qb (a queued brief), pre (S000b already in the
# queued file: a second promotion) and small2 (with LOOPSTER_ADOPT_BRIEF_MIN=0).
ad_repo "$T/ad/d" 1; ad_know
loopster/new_program.sh small "$T/small.md" --no-start >"$T/ad-d.out" 2>&1
ad_d_direct() { grep -qx 'installed as loopster/TASKS.md (4 steps)' "$T/ad-d.out" && ! grep -q 'S000b' loopster/TASKS.md; }
f0=$fails; check "adopt: new_program with nothing to adopt installs directly, as 4.9" ad_d_direct; [ "$fails" = "$f0" ] || show "$T/ad-d.out"
ad_prog "$T/qb.md" qb 2; ad_prog "$T/pre.md" pre 2; ad_prog "$T/small2.md" small2 4
mkdir -p loopster/queue/briefs; { echo '<!-- program: qb -->'; cat "$T/qb.md"; } >loopster/queue/20200101000001-qb.md; printf '# Brief: qb\n' >loopster/queue/briefs/qb.md
{ echo '<!-- program: pre -->'; cat "$T/pre.md"; } >loopster/queue/20200101000002-pre.md
python3 -B loopster/engine/adopt.py brief-step pre --repo . --insert loopster/queue/20200101000002-pre.md >/dev/null
loopster/new_program.sh small2 "$T/small2.md" --no-start >/dev/null 2>&1
ad_run "$T/ad-d.log" LOOPSTER_ADOPT_BRIEF_MIN=0
ad_d_run() { [ "$AD_RC" -eq 0 ] && cmp -s <(ad_lines "$T/ad-d.log") <(printf '%s\n' 'started program qb (2 steps)' 'started program pre (3 steps)' 'adopt: brief step S000b for small2 (4 open steps)' 'started program small2 (5 steps)') &&
  [ "$(ad_start pre | grep -c '\*\*S000b\*\*')" -eq 1 ] && ! ad_start qb | grep -q 'S000b' && git show --name-only --format= "$(git log --format=%h --grep='^chore(loopster): start program qb$')" | grep -qx loopster/briefs/qb.md; }
f0=$fails; check "adopt: a queued brief installs as 4.9 (no S000b); a file already holding S000b gets no second one; BRIEF_MIN=0 gives a 4-step program S000b (rc=$AD_RC)" ad_d_run; [ "$fails" = "$f0" ] || show "$T/ad-d.log"

# (5) knowledge-files ran before and files are still missing: no second bootstrap, the log line at each start, one
# owner-queue line (in the start commit); then adopt.py exiting 4: skipped once, the program starts as 4.9.
ad_repo "$T/ad/e" 1; mkdir -p loopster/archive/20260101-0000-knowledge-files; echo x >loopster/archive/20260101-0000-knowledge-files/TASKS.md
git add loopster/archive && git commit -qm 'old bootstrap'
mkdir -p loopster/queue
ad_prog "$T/e1.md" e1 2; ad_prog "$T/e2.md" e2 2
for e in e1 e2; do { echo "<!-- program: $e -->"; cat "$T/$e.md"; } >"loopster/queue/2020010100000${e#e}-$e.md"; done
ad_run "$T/ad-e.log"
ad_e_run() { local m='adopt: knowledge files still missing after knowledge-files (missing: map.md, facts.md, contracts.md); not run again'
  [ "$AD_RC" -eq 0 ] && cmp -s <(ad_lines "$T/ad-e.log") <(printf '%s\n' "$m" 'adopt: no brief step for e1 (2 open steps < 10)' 'started program e1 (2 steps)' "$m" 'adopt: no brief step for e2 (2 open steps < 10)' 'started program e2 (2 steps)') &&
  [ "$(grep -c '· knowledge files still missing after the knowledge-files program (missing: map.md, facts.md, contracts.md) · e1 adopt · owner: build them by hand' loopster/OWNER_QUEUE.md)" -eq 1 ] &&
  [ "$(grep -c 'knowledge files still missing' loopster/OWNER_QUEUE.md)" -eq 1 ] && [ "$(git log -1 --format=%s -- loopster/OWNER_QUEUE.md)" = 'chore(loopster): start program e1' ] && [ -z "$(git status --short)" ]; }
f0=$fails; check "adopt: bootstrap ran before: not run again, the log line at each start, one owner-queue line committed with the start (rc=$AD_RC)" ad_e_run; [ "$fails" = "$f0" ] || { show "$T/ad-e.log" loopster/OWNER_QUEUE.md; git status --short; }
printf 'import sys\nsys.exit(4)\n' >loopster/engine/adopt.py; ad_prog "$T/e3.md" e3 12; { echo '<!-- program: e3 -->'; cat "$T/e3.md"; } >loopster/queue/20200101000003-e3.md
ad_run "$T/ad-e2.log"
ad_e_fail() { [ "$AD_RC" -eq 0 ] && cmp -s <(ad_lines "$T/ad-e2.log") <(printf '%s\n' 'adopt: skipped for e3 (adopt.py exit 4)' 'started program e3 (12 steps)') && ! grep -q 'S000b' "$(ad_arch e3)/TASKS.md"; }
f0=$fails; check "adopt: adopt.py exit 4: adopt: skipped once, the program starts as 4.9 (rc=$AD_RC)" ad_e_fail; [ "$fails" = "$f0" ] || show "$T/ad-e2.log"

# (6) An empty project (nothing to map) and a program with its own Knowledge files topic.
ad_repo "$T/ad/g" 0
loopster/new_program.sh big "$T/big.md" --no-start >"$T/ad-g.out" 2>&1
ad_prog "$T/kt.md" kt 15 'T1 — Knowledge files'
loopster/new_program.sh kt "$T/kt.md" --no-start >"$T/ad-g2.out" 2>&1
ad_g() { grep -q '(Loopster adopts it when the runner starts it: brief step S000b)$' "$T/ad-g.out" &&
  python3 -B loopster/engine/adopt.py plan --repo . --program-file "$(ls loopster/queue/*-big.md)" | grep -qx 'knowledge: not needed (nothing-to-map)' &&
  grep -qx 'installed as loopster/TASKS.md (15 steps)' "$T/ad-g2.out" && ! grep -q 'S000b' loopster/TASKS.md && [ ! -e loopster/knowledge ]; }
f0=$fails; check "adopt: empty project: no bootstrap (nothing-to-map), big still gets its brief step; a program with its own Knowledge files topic installs directly (no bootstrap, no S000b)" ad_g; [ "$fails" = "$f0" ] || show "$T/ad-g.out" "$T/ad-g2.out"
# (7) Upgrade notice (§ 22.7): install over an existing loop prints it and changes nothing else (TASKS, PROGRESS,
# queue, RULES); a fresh install and LOOPSTER_ADOPT=off print none.
ad_repo "$T/ad/h" 1
LOOPSTER_ADOPT=off loopster/new_program.sh act "$T/act.md" --no-start >/dev/null 2>&1
loopster/new_program.sh big "$T/big.md" --no-start >/dev/null 2>&1
ad_h_sum() { cat loopster/TASKS.md loopster/RULES.md loopster/queue/*.md loopster/PROGRESS.md 2>/dev/null | cksum; }
h0="$(ad_h_sum)"; "$KIT/install.sh" . >"$T/ad-h.out" 2>&1; h1="$(ad_h_sum)"
LOOPSTER_ADOPT=off "$KIT/install.sh" . >"$T/ad-h2.out" 2>&1
newrepo "$T/ad/h3"; "$KIT/install.sh" "$T/ad/h3" >"$T/ad-h3.out" 2>&1; cd "$T/ad/h" || exit 1
ad_h() { grep -qx 'Adoption (Loopster 4.10, LOOPSTER_ADOPT=on): at the next program start' "$T/ad-h.out" &&
  grep -qx -- '- knowledge files: missing map.md, facts.md, contracts.md; a generated program "knowledge-files" runs first' "$T/ad-h.out" &&
  grep -q '^The active program is not changed\. Details: loopster adopt plan\.' "$T/ad-h.out" && [ "$h0" = "$h1" ] && [ ! -e loopster/knowledge ] &&
  ! grep -q 'Adoption' "$T/ad-h2.out" && ! grep -q 'Adoption' "$T/ad-h3.out"; }
f0=$fails; check "adopt: install over an existing loop prints the read-only notice; TASKS, RULES, PROGRESS and the queue unchanged; none when off or fresh" ad_h; [ "$fails" = "$f0" ] || show "$T/ad-h.out" "$T/ad-h2.out" "$T/ad-h3.out"
unset AD_PYLOG
}

# ==== section heavy: heavy.sh, the gate for big jobs (4.13 S005, CAPACITY.md § 5)
sec_heavy() {
c_repo; hv="$T/c/app/loopster/heavy.sh"
hv_jobs() { ls "$T/capacity/jobs" 2>/dev/null | wc -l | tr -d ' '; }
hv_state() { cat "$T"/capacity/jobs/* 2>/dev/null | grep -qx "$1"; }
# hv_hold <name> <heavy.sh words…>: a job in the background that runs until the file <name>.go exists (or 60 s).
# Each call takes a new <name>.
hv_hold() { local n="$1"; shift
  "$@" sh -c 'echo >"$0.up"; i=0; while [ ! -e "$0.go" ] && [ $i -lt 600 ]; do sleep 0.1; i=$((i + 1)); done' "$T/$n" 2>"$T/$n.err" & hold=$!
  waitfor 20 test -e "$T/$n.up"; }
hv_free() { : >"$T/$1.go"; wait "$hold"; }

# the command's own input, output and exit code
hv_pass() { [ "$(echo in | "$hv" shared sh -c 'cat; echo err >&2' 2>"$T/h.err")" = in ] && [ "$(cat "$T/h.err")" = err ] &&
  "$hv" solo true; [ $? = 0 ] || return 1
  "$hv" shared sh -c 'exit 3'; [ $? = 3 ] || return 1
  "$hv" shared sh -c 'kill -TERM $$'; [ $? = 143 ] || return 1
  "$hv" shared no-such-command-here 2>/dev/null; [ $? = 127 ] || return 1
  [ "$("$hv" shared printf '%s|' '$HOME' 'a  b' '')" = '$HOME|a  b||' ] || return 1
  "$hv" both true 2>/dev/null; [ $? = 64 ] && [ "$(hv_jobs)" = 0 ]; }
check "heavy: input, output and exit code (0, 3, a signal, 127, 64) pass through, nothing stays registered" hv_pass

# a computer with room for one: the second waits, then starts
cap_use 8 1.6 15474 9200
hv_hold a "$hv" --name first shared
"$hv" -w 1 shared touch "$T/no" 2>"$T/h75.err"; rc=$?
check "heavy: no room within -w gives 75 and starts nothing (rc=$rc)" bash -c "[ $rc = 75 ] && [ ! -e '$T/no' ] && grep -qxF 'heavy: waiting for room: memory allows no more (1 heavy job running)' '$T/h75.err' && grep -qxF 'heavy: no room after 1 s: memory allows no more. Nothing was started.' '$T/h75.err'" || show "$T/h75.err"
"$hv" shared touch "$T/yes" 2>/dev/null & second=$!
waitfor 20 hv_state state=waiting; w1=$?; [ -e "$T/yes" ]; w2=$?
hv_free a; wait "$second"; rc=$?
check "heavy: the second job waits and starts after the first" bash -c "[ $w1 = 0 ] && [ $w2 = 1 ] && [ $rc = 0 ] && [ -e '$T/yes' ]"

# solo: one per project, two projects together
cap_use 32 3.0 131072 110000
hv_hold b "$hv" solo
"$hv" -w 1 solo true 2>"$T/hsolo.err"; r1=$?; "$hv" -w 0 shared true; r2=$?
newrepo "$T/c/two"; "$KIT/install.sh" "$T/c/two" >/dev/null 2>&1
"$T/c/two/loopster/heavy.sh" -w 0 solo true; r3=$?
check "heavy: one solo job per project ($r1), a shared job beside it ($r2), another project's solo beside it ($r3)" bash -c "[ $r1 = 75 ] && [ $r2 = 0 ] && [ $r3 = 0 ] && grep -qxF 'heavy: waiting for its turn: another solo job of this project is running' '$T/hsolo.err'" || show "$T/hsolo.err"
# a worktree has the same turn as its main checkout
git worktree add -q "$T/c/wt" >/dev/null 2>&1
"$T/c/wt/loopster/heavy.sh" -w 0 solo true 2>/dev/null; r1=$?; hv_free b
"$T/c/wt/loopster/heavy.sh" -w 0 solo true; r2=$?
check "heavy: a worktree shares the turn of its main checkout (held $r1, free $r2)" bash -c "[ $r1 = 75 ] && [ $r2 = 0 ] && [ ! -e '$T/c/wt/loopster/.state/heavy.lock' ]"

# nested calls run at once, on a computer with room for one
cap_use 8 1.0 15474 3300
hv_nest() { local o i; for o in shared solo; do for i in shared solo; do
  [ "$("$hv" "$o" "$hv" -w 0 "$i" echo in 2>&1)" = in ] || { echo "$o $i"; return 1; }; done; done; }
check "heavy: a call inside a heavy job runs at once (shared and solo, both ways)" hv_nest
cap_use 32 3.0 131072 110000

# a process the job leaves behind
left="$("$hv" solo sh -c 'sleep 60 >/dev/null 2>&1 & echo $!')"; "$hv" -w 0 solo true; rc=$?; kill "$left" 2>/dev/null
check "heavy: a process the job leaves behind does not hold the turn (rc=$rc)" test "$rc" = 0

# its own scope, where systemd-run works
if [ "$(systemd-run --user --scope --quiet --collect -- echo ok 2>/dev/null)" = ok ]; then
  check "heavy: the job runs in a scope of its own" bash -c "'$hv' shared cat /proc/self/cgroup | grep -q '/loopster-heavy-shared-[0-9-]*\.scope\$'"
else echo "skip: systemd-run --user --scope does not work here"; fi

# without Python: one at a time, shared and solo alike; a nested call still runs
mkdir -p "$T/nopy"
for c in bash sh env git flock dirname basename uname mkdir rm cat sleep nice echo true touch date ps grep sed awk tr cksum cut; do
  p="$(command -v "$c")"; case "$p" in /*) ln -sf "$p" "$T/nopy/$c" ;; *) ln -sf "/usr/bin/$c" "$T/nopy/$c" ;; esac
done
nopy() { env PATH="$T/nopy" "$@"; }
hv_nopy() { # <name> [LOOPSTER_NO_FLOCK=1]
  local n="$1"; shift
  nopy "$@" "$hv" shared sh -c 'exit 3'; [ $? = 3 ] || return 1
  [ "$(nopy "$@" "$hv" solo "$hv" -w 0 shared echo in 2>&1)" = in ] || return 1
  hv_hold "$n" nopy "$@" "$hv" shared
  nopy "$@" "$hv" -w 1 shared touch "$T/no" 2>"$T/hnopy.err"; r1=$?
  hv_free "$n"
  nopy "$@" "$hv" -w 5 solo true || return 1
  [ "$r1" = 75 ] && [ ! -e "$T/no" ] && grep -qxF 'heavy: Python is missing, so heavy jobs run one at a time' "$T/hnopy.err" &&
    grep -qF 'heavy: no room after 1 s:' "$T/hnopy.err"; }
check "heavy: without Python one heavy job at a time" hv_nopy n1 || show "$T/hnopy.err"
check "heavy: without Python and without flock too" hv_nopy n2 LOOPSTER_NO_FLOCK=1 || show "$T/hnopy.err"
check "heavy: no job stays registered, and the project's tree is clean" bash -c "[ \"\$(ls '$T/capacity/jobs' | wc -l | tr -d ' ')\" = 0 ] && [ -z \"\$(git -C '$T/c/app' status --short)\" ]"
}

# ==== section fit: as many steps at once as fit on this computer (4.13 S006, CAPACITY.md § 4)
sec_fit() {
c_repo
section_env 6
# Stand-in worker: "+ <id>" and "- <id>" in $FIT_LOG around its work (a step on the main tree: "main <id>"). With
# $FIT_GO set it works until the file $FIT_GO or $FIT_GO.<id> exists (or 120 s), then $FIT_SECS more.
cat >"$T/bin/fit-claude" <<'EOS'
#!/usr/bin/env bash
id="${LOOPSTER_STEP_ID:-}"
if [ "${LOOPSTER_PARALLEL_WORKER:-}" != 1 ]; then id="$(grep -m1 '^- \[ \]' loopster/TASKS.md | grep -o 'S[0-9]*' | head -n 1)"; echo "main $id" >>"$FIT_LOG"; exec "$FAKE_CLAUDE" "$@"; fi
echo "+ $id" >>"$FIT_LOG"
i=0; while [ -n "${FIT_GO:-}" ] && [ ! -e "$FIT_GO" ] && [ ! -e "$FIT_GO.$id" ] && [ "$i" -lt 600 ]; do sleep 0.2; i=$((i + 1)); done
sleep "${FIT_SECS:-0}"
echo "$id" >"out-$id.txt"; git add "out-$id.txt" && git commit -qm "feat: $id [$id]"
mkdir -p loopster/.state/handoff
printf 'status: DONE\nmarker: STEP_DONE %s\n--- progress\n### %s — DONE — 2026-12-05 10:12 UTC\n- Did: out-%s.txt\n- Verified: true\n- Commit: see git log\n- Handoff: none\n' "$id" "$id" "$id" >"loopster/.state/handoff/$id.md"
echo "- $id" >>"$FIT_LOG"
echo "STEP_DONE $id"
EOS
chmod +x "$T/bin/fit-claude"
# fit_repo <name> <tag of step 1> <tag of step 2> …: a copy of the installed repository with one step per tag
fit_repo() { local n="$1" i=0 t; shift
  mkdir -p "$T/$n" && cp -R "$T/c/app" "$T/$n/app"
  { printf '# Loop tasks — %s\n\n## Context loading\n- none\n\n## T1\n\n' "$n"
    for t in "$@"; do i=$((i + 1)); printf -- '- [ ] **S%03d** {rung:sonnet-high est:1m%s} Work. Verify: true\n' "$i" "${t:+ $t}"; done; } >"$T/$n.md"
  cd "$T/$n/app" && loopster/new_program.sh "$n" "$T/$n.md" --no-start >/dev/null 2>&1
  FL="$T/$n/app/loopster/loopster.log"; FIT_LOG="$T/$n.fit"; : >"$FIT_LOG"; export FIT_LOG; }
fit_run() { env "$@" LOOPSTER_CLAUDE_BIN="$T/bin/fit-claude" timeout 400 loopster/runner.sh >/dev/null 2>&1; }
fit_most() { awk '$1=="+"{n++; if (n>m) m=n} $1=="-"{n--} END{print m+0}' "$FIT_LOG"; }   # the most workers at one time
fit_started() { [ "$(grep -c '^+' "$FIT_LOG")" -ge "$1" ]; }
fit_done() { [ "$(cat loopster/archive/*/TASKS.md | grep -c '^- \[x\]')" = "$1" ] && [ -z "$(git status --short)" ]; }
fit_empty() { [ -z "$(ls -A "$T/capacity/jobs" 2>/dev/null)" ]; }
fit_lines() { grep -oE 'parallel steps run; .*|no more steps start for now: .*|room again: .*' "$FL" | paste -sd '|' -; }
fit_check() { local f0=$fails; check "$@"; [ "$fails" = "$f0" ] || show "$FL" "$FIT_LOG"; }
p4="par par par par"

# a large computer: all 12 ready steps at the same time (no fixed 8), each registered with its own process
# shellcheck disable=SC2086  # tags
fit_repo fl $p4 $p4 $p4
fit_run FIT_GO="$T/fl.go" & run=$!
waitfor 100 fit_started 12; up=$?
sleep 2   # each worker names its own process
jobs="$(cat "$T"/capacity/jobs/* | grep -c '^kind=worker')"; pids="$(sed -n 's/^pid=//p' "$T"/capacity/jobs/* | sort -u | wc -l | tr -d ' ')"
: >"$T/fl.go"; wait "$run"; rc=$?
fit_check "fit: 12 ready steps run at the same time on a large computer, each in the register ($(fit_most) at once, $jobs jobs, $pids processes, rc=$rc)" bash -c "[ $rc = 0 ] && [ $up = 0 ] && [ $jobs = 12 ] && [ $pids = 12 ]"
fit_check "fit: the log says how many fit, once: $(fit_lines)" bash -c "[ '$(fit_lines)' = 'parallel steps run; automatic: 148 fit now, then the processors are busy' ]"
fl_end() { fit_done 12 && fit_empty && met 'all(type(x["parallel"]) is int and x["parallel"] > 1 for x in r if x.get("worker"))'; }
met() { python3 -c "import glob,json,sys; r=[json.loads(l) for f in glob.glob('loopster/archive/*/metrics.jsonl') for l in open(f) if l.strip()]; sys.exit(0 if ($1) else 1)"; }
fit_check "fit: all 12 done and merged, the register is empty, the metrics hold whole numbers" fl_end

# room for three, for one, and figures that cannot be read
cap_use 8 1.0 15474 4700
# shellcheck disable=SC2086
fit_repo f3 $p4 $p4; fit_run FIT_SECS=6; rc=$?
f3_ok() { [ "$rc" = 0 ] && [ "$(fit_most)" = 3 ] && fit_done 8 && fit_empty && [ "$(fit_lines)" = 'parallel steps run; automatic: 3 fit now, then memory allows no more' ]; }
fit_check "fit: room for three: never more than 3 at once, all 8 done ($(fit_most) at once, rc=$rc; $(fit_lines))" f3_ok
cap_use 8 1.0 15474 3300
fit_repo f1 par par par; fit_run FIT_SECS=4; rc=$?
f1_ok() { [ "$rc" = 0 ] && [ "$(fit_most)" = 1 ] && fit_done 3 && fit_empty && [ "$(fit_lines)" = "parallel steps run; automatic: $1" ]; }
fit_check "fit: a full computer runs one step at a time ($(fit_most) at once, rc=$rc; $(fit_lines))" f1_ok 'one at a time for now: memory allows no more'
echo '{}' >"$T/figures.json"
fit_repo f0 par par par; fit_run FIT_SECS=4; rc=$?
fit_check "fit: figures that cannot be read: one at a time ($(fit_most) at once, rc=$rc; $(fit_lines))" f1_ok "this computer's figures cannot be read, so one at a time"
# a computer that has no answer at all (capacity.py fails) counts as one whose figures cannot be read
fit_repo fx par par; printf 'import sys\nsys.exit(4)\n' >loopster/engine/capacity.py; git commit -qm broken -- loopster/engine/capacity.py
fit_run FIT_SECS=4; rc=$?
fx_ok() { [ "$rc" = 0 ] && [ "$(fit_most)" = 1 ] && fit_done 2; }
fit_check "fit: without an answer about room: one at a time ($(fit_most) at once, rc=$rc)" fx_ok

# the figures get worse while steps run: nobody is stopped and nothing starts; better again: the rest starts
cap_use 32 3.0 131072 110000
fit_repo fs par par after:S001 after:S001 after:S001
fit_run FIT_GO="$T/fs.go" & run=$!
waitfor 60 fit_started 2; cap_use 8 1.0 15474 3300; : >"$T/fs.go.S001"
waitfor 60 grep -q 'no more steps start for now' "$FL"; sleep 7
held="$(tr '\n' ' ' <"$FIT_LOG")"
cap_use 32 3.0 131072 110000; waitfor 60 fit_started 5; : >"$T/fs.go"; wait "$run"; rc=$?
fit_check "fit: worse figures stop no worker and start none ($held)" test "$held" = '+ S001 + S002 - S001 '
fs_ok() { [ "$rc" = 0 ] && fit_done 5 && fit_empty && ! grep -q 'killed' "$FL" && [ "$(fit_lines)" = 'parallel steps run; automatic: 148 fit now, then the processors are busy|no more steps start for now: memory allows no more (1 running)|room again: steps start as they become ready (1 running)' ]; }
fit_check "fit: one log line per change; with room again the rest runs (rc=$rc; $(fit_lines))" fs_ok

# auto with steps that follow each other: the main tree, as at 1; the same two logs, apart from times and commits
fit_repo fc par after:S001 after:S002; fit_run; rc=$?
plain() { sed -E 's/^\[[^]]*\] //; s#archive/[0-9]+-[0-9]+-#archive/N-#; s/[0-9]+s/Ns/g; s/\b[0-9a-f]{7,40}\b/SHA/g; s/pid [0-9]+/pid N/g' "$1" | grep -v '^Running\|^ok'; }
plain "$FL" | sed "s/\bfc\b/P/g; s#$T/fc#R#g" >"$T/fc.log"; fc1="$(tr '\n' ' ' <"$FIT_LOG")"
fc_ok() { [ "$rc" = 0 ] && [ "$fc1" = 'main S001 main S002 main S003 ' ] && fit_done 3 && fit_empty && [ ! -e loopster/.worktrees ] && [ -z "$(fit_lines)" ]; }
fit_check "fit: in auto a chain of steps runs on the main tree, without a worktree or a line about room (rc=$rc)" fc_ok
fit_repo fo par par par; fit_run LOOPSTER_PARALLEL=1; rc=$?; fc1="$(tr '\n' ' ' <"$FIT_LOG")"
fit_check "fit: at 1 independent steps run one by one on the main tree (rc=$rc)" fc_ok
plain "$FL" | sed "s/\bfo\b/P/g; s#$T/fo#R#g" >"$T/fo.log"
diff "$T/fc.log" "$T/fo.log" >"$T/fc.diff"
check "fit: a chain in auto writes the same log as at 1 ($(head -c 400 "$T/fc.diff" | tr '\n' ' '))" test ! -s "$T/fc.diff"

# a number above 8 is a limit, not a wish
# shellcheck disable=SC2086
fit_repo fn $p4 $p4 $p4; fit_run FIT_GO="$T/fn.go" LOOPSTER_PARALLEL=10 & run=$!
waitfor 100 fit_started 10; sleep 3; most="$(fit_most)"; : >"$T/fn.go"; wait "$run"; rc=$?
fn_ok() { [ "$rc" = 0 ] && [ "$most" = 10 ] && fit_done 12 && fit_empty && [ "$(fit_lines)" = 'parallel steps run; at most 10 at once: 10 fit now, then your setting allows no more' ]; }
fit_check "fit: a number above 8 works and is the most ($most at once, rc=$rc; $(fit_lines))" fn_ok

# the runner is killed while three steps run. The next one ends the workers it left, frees their places and finishes
# the program: S001 is done already and is merged, not run again
fit_repo fk par par par
FIT_GO="$T/fk.go" LOOPSTER_CLAUDE_BIN="$T/bin/fit-claude" loopster/runner.sh >/dev/null 2>&1 & run=$!
waitfor 60 fit_started 3; sleep 2; kill -9 "$run" 2>/dev/null; wait "$run" 2>/dev/null
left="$(ls "$T/capacity/jobs" | wc -l | tr -d ' ')"; : >"$T/fk.go.S001"; waitfor 20 grep -qx -- '- S001' "$FIT_LOG"; sleep 1
fit_run; rc=$?
fk_ok() { [ "$rc" = 0 ] && [ "$left" = 3 ] && fit_done 3 && fit_empty && [ "$(grep -c 'killed orphan worker' "$FL")" = 2 ] && grep -q 'recover: S001 merged' "$FL" && [ "$(grep -c S001 "$FIT_LOG")" = 2 ] && [ "$(ps -A -o args= | grep -c '[f]it-claude')" = 0 ]; }
fit_check "fit: after a killed runner the next one ends its workers, merges what was done and finishes ($left jobs left by the kill, rc=$rc)" fk_ok
# the same with one step left, already done in its worktree: merged, not run again
fit_repo fr par after:S001
(W="$(python3 -B loopster/engine/worktrees.py create --repo . --step S001)" && cd "$W" && echo S001 >out-S001.txt && git add out-S001.txt && git commit -qm 'feat: S001 [S001]' && mkdir -p loopster/.state/handoff \
  && printf 'status: DONE\nmarker: STEP_DONE S001\n--- progress\n### S001 — DONE — 2026-12-05 10:12 UTC\n- Did: out-S001.txt\n- Verified: true\n- Commit: see git log\n- Handoff: none\n' >loopster/.state/handoff/S001.md)
fit_run; rc=$?
fr_ok() { [ "$rc" = 0 ] && grep -q 'recover: S001 merged' "$FL" && [ "$(cat "$FIT_LOG")" = 'main S002' ] && fit_done 2; }
fit_check "fit: in auto a step finished before a crash is merged, not run again, also when it is the only one ready (rc=$rc)" fr_ok

# no disk space for a worktree: the steps go on one by one on the main tree
printf '{"cpus": 32, "load1": 3.0, "mem_total_mb": 131072, "mem_free_mb": 110000, "disk_free_mb": 100}\n' >"$T/figures.json"
fit_repo fd par par; fit_run LOOPSTER_MIN_FREE_MB=200; rc=$?
fd_ok() { [ "$rc" = 0 ] && [ "$(tr '\n' ' ' <"$FIT_LOG")" = 'main S001 main S002 ' ] && fit_done 2 && fit_empty && [ "$(fit_lines)" = 'no more steps start for now: disk space allows no more (0 running)' ]; }
fit_check "fit: without disk space for a copy the steps run on the main tree (rc=$rc; $(fit_lines))" fd_ok
cap_use 32 3.0 131072 110000

# a step begun on the main tree is finished there before others run beside each other; parked work comes back there too
fit_repo fb par par par; printf '# program=fb step=S001\n# started=1\n' >loopster/.state/baseline.dirty
fit_run; rc=$?
fb_ok() { [ "$rc" = 0 ] && [ "$(head -n 1 "$FIT_LOG")" = 'main S001' ] && grep -qx '+ S002' "$FIT_LOG" && grep -qx '+ S003' "$FIT_LOG" && fit_done 3; }
fit_check "fit: a step begun on the main tree is finished there first (rc=$rc)" fb_ok
fit_repo fp par par par; git branch loopster/parked/S002; fit_run; rc=$?
fp_ok() { [ "$rc" = 0 ] && grep -qx 'main S002' "$FIT_LOG" && ! grep -qx '+ S002' "$FIT_LOG" && grep -qx '+ S001' "$FIT_LOG" && grep -qx '+ S003' "$FIT_LOG" && fit_done 3; }
fit_check "fit: a step with parked work runs on the main tree, the others beside each other (rc=$rc)" fp_ok

# the machine policy wins when it is stricter, and counts the steps of every project
echo '{"version": 1, "max_active_workers": 2}' >"$T/fit-policy.json"
cap() { python3 -B "$KIT/engine/capacity.py" "$@"; }
sleep 300 & other=$!
for i in 1 2; do cap take --repo "$T/c/app" --step "S90$i" --pid "$other" --always | sed -n 's/^id=//p' >"$T/other.$i"; done
fit_repo fq par par par par
fit_run FIT_SECS=4 LOOPSTER_POLICY="$T/fit-policy.json" & run=$!
waitfor 60 grep -qsx 'reason=the machine policy allows no more' loopster/.state/wait; cp loopster/.state/wait "$T/fq.wait" 2>/dev/null
sleep 6; held="$(cat "$FIT_LOG")"
for i in 1 2; do cap done --job "$(cat "$T/other.$i")"; done; kill "$other" 2>/dev/null; wait "$run"; rc=$?
fq_ok() { [ "$rc" = 0 ] && grep -qx kind=slot "$T/fq.wait" && [ -z "$held" ] && [ "$(fit_most)" = 2 ] && fit_done 4 && fit_empty && [ ! -e loopster/.state/wait ]; }
fit_check "fit: the machine policy counts other projects' steps and wins: waits, then at most 2 ($(fit_most) at once, rc=$rc; $(fit_lines))" fq_ok
echo '{"version": 1, "max_active_workers": 1}' >"$T/fit-policy.json"
fit_repo fw par par; fit_run LOOPSTER_POLICY="$T/fit-policy.json"; rc=$?; fc1="$(tr '\n' ' ' <"$FIT_LOG")"
fw_ok() { [ "$rc" = 0 ] && [ "$fc1" = 'main S001 main S002 ' ] && fit_done 2 && fit_empty; }
fit_check "fit: in auto a policy of one step for the whole computer needs no separate copies (rc=$rc)" fw_ok
cd "$T" || exit 1
}

st_section "$SECTION"
