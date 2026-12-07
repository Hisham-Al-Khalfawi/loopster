#!/usr/bin/env bash
# Install (or upgrade) the autonomous loop kit into a git repository's loop/ directory.
#
#   ~/.claude/loop-kit/install.sh [dir]     dir defaults to the current directory
#
# Copies the generic scripts/prompt/templates (overwriting older kit copies = upgrade), creates
# loop/RULES.md from the template only when it is missing (the first program's S000 step fills its
# project-specific section), adds the runtime files to .gitignore, and commits exactly those paths.
# Never ships or overwrites loop/on_boot.sh / on_boot.ps1 (platform-owned hooks of the watchdog's boot run).
# Also copies the PowerShell set (kit 4.0) and adds `loop/** text eol=lf` to .gitattributes.
# Refuses while a runner is active in that repo, outside a git repo, in $HOME or /, and when loop/
# already exists for something else.
set -euo pipefail

KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
target="${1:-$PWD}"

repo="$(git -C "$target" rev-parse --show-toplevel 2>/dev/null)" \
  || { echo "not inside a git repository: $target (create one first: git init + an initial commit)" >&2; exit 2; }
case "$repo" in "$HOME" | "/") echo "refusing to install into $repo" >&2; exit 2 ;; esac

loop="$repo/loop"
if [ -d "$loop" ] && [ -n "$(ls -A "$loop" 2>/dev/null)" ] && [ ! -f "$loop/run_loop.sh" ]; then
  echo "$loop exists and is not a loop kit — not touching it" >&2; exit 3
fi
LOOP_DIR="$loop"; REPO_ROOT="$repo"
# shellcheck source=/dev/null
. "$KIT/lib.sh"
# The start lock keeps the watchdog (or a hand-run start.sh) from starting a runner from half-copied scripts.
start_lock 30 || { echo "a loop start is in progress in $repo — try again" >&2; exit 4; }
trap start_unlock EXIT
if loop_runner_active; then
  echo "a loop runner is active in $repo — upgrade after it stops (scripts must not change under a running bash)" >&2; exit 4
fi

# Segregation: one loop per platform. A repository nested inside another platform's repository
# (or a platform's loop/ folder) gets its own git repo first; never share a parent's loop.
parent="$(git -C "$repo/.." rev-parse --show-toplevel 2>/dev/null || true)"
if [ -n "$parent" ] && [ -f "$parent/loop/run_loop.sh" ]; then
  echo "note: $repo sits inside $parent, which has its own loop — this platform gets a separate loop/" >&2
fi

mkdir -p "$loop"
files=(lib.sh run_loop.sh start.sh watchdog.sh autostart.sh new_program.sh detach.sh waitpid.sh turn_budget.sh loop_guard.sh loop_metrics.py loop_os.py lean_settings.py status.py dashboard.py controls.py loop_config.py upgrade_helper.sh PROMPT.md PROGRESS.template.md
       TASKS.template.md models.conf.template engine/__init__.py engine/common.py engine/sandbox.py engine/verify.py engine/plan_lint.py engine/needs.py engine/signin.py engine/testlevel.py engine/fulltest.py engine/pitfalls.py engine/guard.py engine/plan_review.py engine/schedule.py engine/deps.py engine/gates.py engine/connectivity.py engine/blocked.py engine/parking.py engine/problems.py engine/worktrees.py engine/fallback.py engine/notify.py engine/scheduled.py engine/brief.py engine/knowledge.py engine/readwork.py engine/attempts.py engine/accounts.py engine/people.py engine/overview.py engine/prices.py engine/activity.py engine/warns.py engine/step_report.py engine/tiers.py tiers.conf.template
       engine/agents/__init__.py engine/agents/base.py engine/agents/claude.py engine/agents/cli.py engine/agents/codex.py engine/agents/gemini.py engine/agents/qwen.py engine/agents/custom.py VERIFY_PROMPT.md)
execs=(run_loop.sh start.sh watchdog.sh autostart.sh new_program.sh detach.sh waitpid.sh turn_budget.sh loop_guard.sh loop_metrics.py loop_os.py lean_settings.py status.py dashboard.py controls.py loop_config.py upgrade_helper.sh)
# Installed kit version (kit 3.7): the version gate of the controls reads it. The installed kit holds
# VERSION next to this script; the source tree holds it one level up.
kv=""
for v in "$KIT/VERSION" "$KIT/../VERSION"; do [ -f "$v" ] && { kv="$v"; break; }; done
# Stage first (kit 3.7, CONTROLS § 4): every file is copied into loop/.state/kit-new/ and only then renamed
# into place, so a copy that fails (a missing or unreadable kit file) leaves the old kit whole.
stage="$loop/.state/kit-new"
trap 'rm -rf "$stage"; start_unlock' EXIT
rm -rf "$stage"; mkdir -p "$stage/engine/agents" "$loop/engine/agents"
for f in "${files[@]}"; do cp "$KIT/$f" "$stage/$f"; done
for f in "${execs[@]}"; do chmod +x "$stage/$f"; done
# The PowerShell set (kit 4.0, WINDOWS.md 2.1): one loop/ serves every OS. Installed kit: next to this script;
# source tree: kit/win/. A kit home without it (set up by an older setup.sh) installs the bash set only.
ps1s=(lib.ps1 run_loop.ps1 start.ps1 new_program.ps1 detach.ps1 waitpid.ps1 turn_budget.ps1 loop_guard.ps1 autostart.ps1 watchdog.ps1 upgrade_helper.ps1)
psdir=""
for d in "$KIT" "$KIT/win"; do [ -f "$d/run_loop.ps1" ] && { psdir="$d"; break; }; done
if [ -n "$psdir" ]; then
  for f in "${ps1s[@]}"; do cp "$psdir/$f" "$stage/$f"; done
  files+=("${ps1s[@]}")
fi
[ -n "$kv" ] && cp "$kv" "$stage/KIT_VERSION"
for f in "${files[@]}"; do mv -f "$stage/$f" "$loop/$f"; done
[ -n "$kv" ] && mv -f "$stage/KIT_VERSION" "$loop/KIT_VERSION"
rm -rf "$stage"
paths=()
for f in "${files[@]}"; do paths+=("loop/$f"); done
[ -n "$kv" ] && paths+=("loop/KIT_VERSION")

# Per-platform model ladder: created once, never overwritten (the platform may tune it).
if [ ! -f "$loop/models.conf" ]; then
  cp "$KIT/models.conf.template" "$loop/models.conf"
  echo "created loop/models.conf (model ladder; default rung opus-medium)"
fi
paths+=("loop/models.conf")
# Per-platform tier map (kit 4.8, FEATURES § 21.3): created once, never overwritten (the platform may add vendors).
if [ ! -f "$loop/tiers.conf" ]; then
  cp "$KIT/tiers.conf.template" "$loop/tiers.conf"
  echo "created loop/tiers.conf (tier map; Claude only)"
fi
paths+=("loop/tiers.conf")
command -v python3 >/dev/null 2>&1 || echo "note: python3 not found — the loop runs, but without metrics or loop/status.py" >&2

if [ ! -f "$loop/RULES.md" ]; then
  sed "s|<project name>|$(basename "$repo")|" "$KIT/RULES.template.md" >"$loop/RULES.md"
  echo "created loop/RULES.md (project specifics pending: the first program's S000 fills them)"
fi
paths+=("loop/RULES.md")

gi="$repo/.gitignore"
if ! grep -qs '^# --- autonomous loop runtime files ---$' "$gi" && ! grep -qs '^/loop/\.lock$' "$gi"; then
  {
    [ -s "$gi" ] && [ -n "$(tail -c1 "$gi")" ] && echo
    printf '%s\n' '# --- autonomous loop runtime files ---' '/loop/*.log' '/loop/*.pid' '/loop/.lock' '/loop/.lock.d/' '/loop/.pushguard' '/loop/queue/'
  } >>"$gi"
fi
# Kit 2.0 runtime files (added to older installs too; kit 4.1 adds the worktrees of parallel steps). Archived programs keep their metrics.jsonl in git.
for entry in '/loop/metrics.jsonl' '/loop/.state/' '/loop/__pycache__/' '/loop/.worktrees/'; do
  if ! grep -qxF "$entry" "$gi"; then
    { [ -s "$gi" ] && [ -n "$(tail -c1 "$gi")" ] && echo; printf '%s\n' "$entry"; } >>"$gi"
  fi
done
paths+=(".gitignore")
# Every loop file is LF, also in a Windows checkout with core.autocrlf=true (WINDOWS.md 3.8). gitattributes has
# no trailing comments, so the marker is a comment line of its own.
ga="$repo/.gitattributes"
if ! grep -qxF 'loop/** text eol=lf' "$ga" 2>/dev/null; then
  { [ -s "$ga" ] && [ -n "$(tail -c1 "$ga")" ] && echo; printf '%s\n' '# loop-kit: loop files are LF on every OS' 'loop/** text eol=lf'; } >>"$ga"
fi
paths+=(".gitattributes")

git -C "$repo" add -- "${paths[@]}"
if git -C "$repo" diff --cached --quiet -- "${paths[@]}"; then
  echo "loop kit already up to date in $repo"
else
  git -C "$repo" commit -q -m "chore(loop): install autonomous loop kit" -- "${paths[@]}"
  echo "loop kit installed in $repo ($(git -C "$repo" log --format=%h -1))"
fi
