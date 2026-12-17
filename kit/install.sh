#!/usr/bin/env bash
# Install (or upgrade) the autonomous loop kit into a git repository's loopster/ directory.
#
#   ~/.claude/loopster/install.sh [dir]     dir defaults to the current directory
#
# Copies the generic scripts/prompt/templates (overwriting older kit copies = upgrade), creates
# loopster/RULES.md from the template only when it is missing (the first program's first step fills its
# project-specific section), adds the runtime files to .gitignore, and commits exactly those paths.
# Never ships or overwrites loopster/on_boot.sh / on_boot.ps1 (platform-owned hooks of the watchdog's boot run).
# Also copies the PowerShell set (kit 4.0) and adds `loopster/** text eol=lf` to .gitattributes.
# Refuses while a runner is active in that repo, outside a git repo, in $HOME or /, and when loopster/
# already exists for something else.
set -euo pipefail

KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
target="${1:-$PWD}"

repo="$(git -C "$target" rev-parse --show-toplevel 2>/dev/null)" \
  || { echo "not inside a git repository: $target (create one first: git init + an initial commit)" >&2; exit 2; }
case "$repo" in "$HOME" | "/") echo "refusing to install into $repo" >&2; exit 2 ;; esac

loop="$repo/loopster"
# A 4.x platform (RENAME.md § 6.1) first moves its folder loop/ to loopster/ (engine/migrate.py: tree check, move,  # names: old
# old-named kit files, .gitignore/.gitattributes, setting keys, parked branches), refused while its runner is
# active; the kit files below land in the moved folder, one commit records both, then the `loop` link and
# autostart under the new names. An interrupted migration resumes; a migrated platform finds nothing to do.
old="$repo/loop"  # names: old
migrating=0
# An upgrade (the repository had a loop before) ends with the read-only adoption notice (FEATURES § 22.7).
upgrade=0
{ [ -f "$loop/KIT_VERSION" ] || [ -f "$old/KIT_VERSION" ]; } && upgrade=1  # names: old
if { [ -d "$old" ] && [ ! -L "$old" ]; } || [ -f "$loop/.state/migration.json" ]; then
  if ! command -v python3 >/dev/null 2>&1; then
    if [ -f "$old/KIT_VERSION" ] || [ -f "$old/run_loop.sh" ]; then  # names: old
      echo "Loopster: python3 is needed to move loop/ to loopster/; install it, then run install again." >&2; exit 5  # names: old
    fi
  elif why="$(python3 -B "$KIT/engine/migrate.py" needed --repo "$repo")"; then
    if [ -d "$old" ] && [ ! -L "$old" ] && (
      LOOPSTER_DIR="$old"; REPO_ROOT="$repo"
      # shellcheck source=/dev/null
      . "$KIT/lib.sh"
      # A leftover tmux window of a runner that already finished does not count (tmux_runner_live).
      loop_runner_active || pid_runs "$(cat "$LOOPSTER_DIR/.lock.d/pid" 2>/dev/null || true)" run_loop.sh ||  # names: old
        tmux_runner_live "$(runner_session "$repo" loop)"  # names: old
    ); then
      echo "Loopster: stop the runner first (loop/start.sh --stop), then run install again." >&2; exit 4  # names: old
    fi
    echo "migration: $why"
    python3 -B "$KIT/engine/migrate.py" pre --repo "$repo" || exit $?
    migrating=1
  fi
fi
if [ "$migrating" = 0 ] && [ -d "$loop" ] && [ -n "$(ls -A "$loop" 2>/dev/null)" ] && [ ! -f "$loop/runner.sh" ]; then
  echo "$loop exists and is not a Loopster kit — not touching it" >&2; exit 3
fi
LOOPSTER_DIR="$loop"; REPO_ROOT="$repo"
# shellcheck source=/dev/null
. "$KIT/lib.sh"
# The start lock keeps the watchdog (or a hand-run start.sh) from starting a runner from half-copied scripts.
start_lock 30 || { echo "a Loopster start is in progress in $repo — try again" >&2; exit 4; }
trap start_unlock EXIT
if loop_runner_active; then
  echo "a Loopster runner is active in $repo — upgrade after it stops (scripts must not change under a running bash)" >&2; exit 4
fi

# Segregation: one loop per platform. A repository nested inside another platform's repository
# (or a platform's loopster/ folder) gets its own git repo first; never share a parent's loop.
parent="$(git -C "$repo/.." rev-parse --show-toplevel 2>/dev/null || true)"
if [ -n "$parent" ] && [ -f "$parent/loopster/runner.sh" ]; then
  echo "note: $repo sits inside $parent, which has its own Loopster — this platform gets a separate loopster/" >&2
fi

mkdir -p "$loop"
files=(lib.sh aliases.sh runner.sh start.sh watchdog.sh autostart.sh new_program.sh detach.sh waitpid.sh heavy.sh turn_budget.sh guard.sh metrics.py os_compat.py lean_settings.py status.py dashboard.py controls.py config.py upgrade_helper.sh PROMPT.md PROGRESS.template.md
       TASKS.template.md models.conf.template engine/__init__.py engine/common.py engine/aliases.py engine/sandbox.py engine/verify.py engine/plan_lint.py engine/needs.py engine/signin.py engine/testlevel.py engine/fulltest.py engine/pitfalls.py engine/guard.py engine/plan_review.py engine/schedule.py engine/deps.py engine/gates.py engine/connectivity.py engine/blocked.py engine/parking.py engine/problems.py engine/worktrees.py engine/fallback.py engine/notify.py engine/scheduled.py engine/brief.py engine/knowledge.py engine/adopt.py engine/readwork.py engine/attempts.py engine/accounts.py engine/people.py engine/overview.py engine/prices.py engine/activity.py engine/warns.py engine/health.py engine/capacity.py engine/step_report.py engine/termcolor.py engine/nesting.py engine/worktime.py engine/stepstate.py engine/tiers.py tiers.conf.template
       engine/agents/__init__.py engine/agents/base.py engine/agents/claude.py engine/agents/cli.py engine/agents/codex.py engine/agents/gemini.py engine/agents/qwen.py engine/agents/custom.py VERIFY_PROMPT.md)
execs=(runner.sh start.sh watchdog.sh autostart.sh new_program.sh detach.sh waitpid.sh heavy.sh turn_budget.sh guard.sh metrics.py os_compat.py lean_settings.py status.py dashboard.py controls.py config.py upgrade_helper.sh)
# Installed kit version (kit 3.7): the version gate of the controls reads it. The installed kit holds
# VERSION next to this script; the source tree holds it one level up.
kv=""
for v in "$KIT/VERSION" "$KIT/../VERSION"; do [ -f "$v" ] && { kv="$v"; break; }; done
# Stage first (kit 3.7, CONTROLS § 4): every file is copied into loopster/.state/kit-new/ and only then renamed
# into place, so a copy that fails (a missing or unreadable kit file) leaves the old kit whole.
stage="$loop/.state/kit-new"
trap 'rm -rf "$stage"; start_unlock' EXIT
rm -rf "$stage"; mkdir -p "$stage/engine/agents" "$loop/engine/agents"
for f in "${files[@]}"; do cp "$KIT/$f" "$stage/$f"; done
for f in "${execs[@]}"; do chmod +x "$stage/$f"; done
# The PowerShell set (kit 4.0, WINDOWS.md 2.1): one loopster/ serves every OS. Installed kit: next to this script;
# source tree: kit/win/. A kit home without it (set up by an older setup.sh) installs the bash set only.
ps1s=(lib.ps1 aliases.ps1 runner.ps1 start.ps1 new_program.ps1 detach.ps1 waitpid.ps1 heavy.ps1 turn_budget.ps1 guard.ps1 autostart.ps1 watchdog.ps1 upgrade_helper.ps1)
psdir=""
for d in "$KIT" "$KIT/win"; do [ -f "$d/runner.ps1" ] && { psdir="$d"; break; }; done
if [ -n "$psdir" ]; then
  for f in "${ps1s[@]}"; do cp "$psdir/$f" "$stage/$f"; done
  files+=("${ps1s[@]}")
fi
[ -n "$kv" ] && cp "$kv" "$stage/KIT_VERSION"
# A gate for heavy jobs the project wrote itself (CAPACITY.md § 5.7) is kept under another name, once, and committed.
kept=()
for f in heavy.sh heavy.ps1; do
  [ -f "$stage/$f" ] && [ -f "$loop/$f" ] && ! head -n 5 "$loop/$f" | grep -q '^# Loopster kit file: heavy' || continue
  n=""; own="heavy.project.${f##*.}"
  while [ -e "$loop/$own" ] && ! cmp -s "$loop/$f" "$loop/$own"; do n=$((${n:-1} + 1)); own="heavy.project.$n.${f##*.}"; done
  [ -e "$loop/$own" ] || cp -p "$loop/$f" "$loop/$own"
  kept+=("loopster/$f" "loopster/$own")
  echo "kept your own loopster/$f as loopster/$own; Loopster's $f replaces it (same command form)"
done
# Automatic steps at once came with 4.13 (CAPACITY.md § 9): did the Loopster that is replaced know it?
new_auto=0
[ "$upgrade" = 1 ] && ! grep -q '"auto_int"' "$loop/controls.py" 2>/dev/null && new_auto=1
for f in "${files[@]}"; do mv -f "$stage/$f" "$loop/$f"; done
[ -n "$kv" ] && mv -f "$stage/KIT_VERSION" "$loop/KIT_VERSION"
rm -rf "$stage"
paths=()
for f in "${files[@]}"; do paths+=("loopster/$f"); done
[ -n "$kv" ] && paths+=("loopster/KIT_VERSION")

# Per-platform model ladder: created once, never overwritten (the platform may tune it).
if [ ! -f "$loop/models.conf" ]; then
  cp "$KIT/models.conf.template" "$loop/models.conf"
  echo "created loopster/models.conf (model ladder; default rung opus-medium)"
fi
paths+=("loopster/models.conf")
# Per-platform tier map (kit 4.8, FEATURES § 21.3): created once, never overwritten (the platform may add vendors).
if [ ! -f "$loop/tiers.conf" ]; then
  cp "$KIT/tiers.conf.template" "$loop/tiers.conf"
  echo "created loopster/tiers.conf (tier map; Claude only)"
fi
paths+=("loopster/tiers.conf")
command -v python3 >/dev/null 2>&1 || echo "note: python3 not found — Loopster runs, but without metrics or loopster/status.py" >&2

if [ ! -f "$loop/RULES.md" ]; then
  sed "s|<project name>|$(basename "$repo")|" "$KIT/RULES.template.md" >"$loop/RULES.md"
  echo "created loopster/RULES.md (project specifics pending: the first program's S000 fills them)"
fi
paths+=("loopster/RULES.md")

gi="$repo/.gitignore"
if ! grep -qs '^# --- Loopster runtime files ---$' "$gi" && ! grep -qs '^/loopster/\.lock$' "$gi"; then
  {
    [ -s "$gi" ] && [ -n "$(tail -c1 "$gi")" ] && echo
    printf '%s\n' '# --- Loopster runtime files ---' '/loopster/*.log' '/loopster/*.pid' '/loopster/.lock' '/loopster/.lock.d/' '/loopster/.pushguard' '/loopster/queue/'
  } >>"$gi"
fi
# Kit 2.0 runtime files (added to older installs too; kit 4.1 adds the worktrees of parallel steps). Archived programs keep their metrics.jsonl in git.
for entry in '/loopster/metrics.jsonl' '/loopster/.state/' '/loopster/__pycache__/' '/loopster/.worktrees/'; do
  if ! grep -qxF "$entry" "$gi"; then
    { [ -s "$gi" ] && [ -n "$(tail -c1 "$gi")" ] && echo; printf '%s\n' "$entry"; } >>"$gi"
  fi
done
paths+=(".gitignore")
# Every Loopster file is LF, also in a Windows checkout with core.autocrlf=true (WINDOWS.md 3.8). gitattributes has
# no trailing comments, so the marker is a comment line of its own.
ga="$repo/.gitattributes"
if ! grep -qxF 'loopster/** text eol=lf' "$ga" 2>/dev/null; then
  { [ -s "$ga" ] && [ -n "$(tail -c1 "$ga")" ] && echo; printf '%s\n' '# loopster: Loopster files are LF on every OS' 'loopster/** text eol=lf'; } >>"$ga"
fi
paths+=(".gitattributes")

if [ ${#kept[@]} -gt 0 ]; then paths+=("${kept[@]}"); git -C "$repo" add -f -- "${kept[@]}"; fi   # also when it was ignored
git -C "$repo" add -- "${paths[@]}"
if [ "$migrating" = 1 ]; then
  # One commit: the move (old paths gone, moved paths), the new kit files, .gitignore and .gitattributes. The
  # old folder is named only while HEAD still has it (a resumed or cloned migration may have none).
  mpaths=(loopster .gitignore .gitattributes)
  [ -n "$(git -C "$repo" ls-tree --name-only HEAD -- loop 2>/dev/null)" ] && mpaths+=(loop)  # names: old
  if git -C "$repo" diff --quiet HEAD -- "${mpaths[@]}" && git -C "$repo" diff --cached --quiet HEAD -- "${mpaths[@]}"; then
    echo "Loopster already up to date in $repo"
  else
    git -C "$repo" commit -q -m "chore(loopster): move loop/ to loopster/" -- "${mpaths[@]}"  # names: old
    echo "Loopster installed in $repo, loop/ moved to loopster/ ($(git -C "$repo" log --format=%h -1))"  # names: old
  fi
  python3 -B "$KIT/engine/migrate.py" post --repo "$repo" || exit $?
  # Autostart under the new names: the old crontab lines count as ours, so enable replaces them.
  if bash "$loop/autostart.sh" status 2>/dev/null | head -n 1 | grep -q '^autostart: enabled'; then
    bash "$loop/autostart.sh" enable || echo "note: autostart could not be rewritten; run loopster/autostart.sh enable" >&2
  fi
elif git -C "$repo" diff --cached --quiet -- "${paths[@]}"; then
  echo "Loopster already up to date in $repo"
else
  git -C "$repo" commit -q -m "chore(loopster): install Loopster" -- "${paths[@]}"
  echo "Loopster installed in $repo ($(git -C "$repo" log --format=%h -1))"
fi
# Said once, at the upgrade that brings it, and only to a project without a number of its own.
if [ "$new_auto" = 1 ] && command -v python3 >/dev/null 2>&1 \
  && [ "$(cd "$repo" && python3 -B loopster/controls.py get LOOPSTER_PARALLEL 2>/dev/null)" = auto ]; then
  echo "Steps that do not depend on each other now run side by side when this computer has room. To keep one at a time: python3 loopster/controls.py set LOOPSTER_PARALLEL 1"
fi
# Adoption notice (FEATURES § 22.7): upgrade only; adopt.py plan is read-only (writes nothing, takes no lock) and
# prints nothing when adoption is off or nothing would be adopted at the next program start.
if [ "$upgrade" = 1 ] && command -v python3 >/dev/null 2>&1 && [ -f "$loop/engine/adopt.py" ]; then
  python3 -B "$loop/engine/adopt.py" plan --notice --repo "$repo" 2>/dev/null || true
fi
