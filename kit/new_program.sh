#!/usr/bin/env bash
# Hand a new program (a steps file) to the autonomous loop, then make sure the runner is going.
#
#   loop/new_program.sh <slug> <steps-file> [--no-start]
#   loop/new_program.sh --check <steps-file>     (kit 3.7: validate only; installs and queues nothing)
#
# <slug>        kebab-case program name (archive folder name, commit messages)
# <steps-file>  markdown in the loop/TASKS.template.md format (header + `- [ ] **S001** …` steps)
#
# No active program (or the active one is finished): the file becomes loop/TASKS.md with a fresh
# loop/PROGRESS.md, committed. Otherwise it is queued in loop/queue/ and starts automatically
# when the programs before it finish. Then loop/start.sh runs unless --no-start.
set -uo pipefail

LOOP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=loop/lib.sh
. "$LOOP_DIR/lib.sh"

usage() { echo "usage: loop/new_program.sh <slug> <steps-file> [--no-start] | --check <steps-file>" >&2; exit 64; }
[ $# -ge 2 ] || usage
check=0
if [ "$1" = "--check" ]; then
  [ $# -eq 2 ] || usage
  check=1; slug="check"; src="$2"; start=0
else
  slug="$1"; src="$2"; start=1
  [ "${3:-}" = "--no-start" ] && start=0
fi

[[ "$slug" =~ ^[a-z0-9][a-z0-9-]{1,60}$ ]] || { echo "slug must be kebab-case (a-z, 0-9, -)" >&2; exit 65; }
[ -f "$src" ] || { echo "no such file: $src" >&2; exit 66; }

# Validate the steps file.
grep -q '^## Context loading' "$src" || { echo "$src: missing '## Context loading' header section" >&2; exit 65; }
grep -q '^- \[ \] \*\*S[0-9]' "$src" || { echo "$src: no unchecked steps ('- [ ] **S001** …')" >&2; exit 65; }
dups="$(grep -o '^- \[[ x~]\] \*\*S[0-9a-z]*\*\*' "$src" | grep -o 'S[0-9a-z]*' | sort | uniq -d)"
[ -z "$dups" ] || { echo "$src: duplicate step ids: $dups" >&2; exit 65; }
noverify="$(grep '^- \[ \] \*\*S' "$src" | grep -v 'Verify:' | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*' | tr '\n' ' ')"
[ -z "$noverify" ] || { echo "$src: steps without a 'Verify:' clause: $noverify" >&2; exit 65; }

# Model ladder (kit 2.0): every {rung:…} tag must name a rung on this platform's ladder (max effort never is);
# untagged steps run on LOOP_DEFAULT_RUNG, which is only a warning.
LOOP_LADDER="haiku-low sonnet-medium sonnet-high sonnet-xhigh opus-medium opus-high opus-xhigh fable-high"; LOOP_DEFAULT_RUNG="opus-medium"
# shellcheck source=/dev/null
[ -f "$LOOP_DIR/models.conf" ] && . "$LOOP_DIR/models.conf"
badrung=""
while IFS= read -r r; do
  case " $LOOP_LADDER " in *" $r "*) ;; *) badrung="$badrung $r" ;; esac
done < <(grep '^- \[ \] \*\*S' "$src" | sed -nE 's/.*\{[^}]*rung:[[:space:]]*([A-Za-z0-9._:/@+-]+)[^}]*\}.*/\1/p')
[ -z "$badrung" ] || { echo "$src: rung(s) not on the ladder ($LOOP_LADDER):$badrung" >&2; exit 65; }
untagged="$(grep '^- \[ \] \*\*S' "$src" | grep -v '{[^}]*rung:' | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*' | tr '\n' ' ')"
[ -z "$untagged" ] || echo "note: steps without a {rung:…} tag run on $LOOP_DEFAULT_RUNG: $untagged" >&2
# Plan checker (kit 4.0, FEATURES § 3): the rules above keep their 3.x messages; plan_lint adds the rest
# (E1 E2 E6 E7 errors exit 65; warnings only print). Untagged steps stay a note (--allow-untagged).
if command -v python3 >/dev/null 2>&1 && [ -f "$LOOP_DIR/engine/plan_lint.py" ]; then
  python3 -B "$LOOP_DIR/engine/plan_lint.py" check "$src" --ladder "$LOOP_LADDER" --loop-dir "$LOOP_DIR" --allow-untagged >&2 \
    || { echo "$src: plan_lint found errors" >&2; exit 65; }
fi
# --check (kit 3.7, used by controls.py append-step): the validation above is the whole job.
[ "$check" -eq 1 ] && { echo "ok: $src"; exit 0; }

# Stamp the program slug on line 1.
tmp="$(mktemp)"
{ echo "<!-- program: $slug -->"; grep -v '^<!-- program: .* -->$' "$src"; } >"$tmp"
# Optional plan review (kit 4.0, FEATURES § 3.4): LOOP_PLAN_REVIEW=on (models.conf or environment) inserts
# `## T0 — Plan review` with step S000r before the first step, once. off (default) leaves the file as 3.x.
if [ "${LOOP_PLAN_REVIEW:-off}" = on ]; then
  pr_rung="${LOOP_PLAN_REVIEW_RUNG:-opus-high}"
  case " $LOOP_LADDER " in *" $pr_rung "*) ;; *) echo "note: LOOP_PLAN_REVIEW_RUNG '$pr_rung' is not on the ladder; using opus-high" >&2; pr_rung=opus-high ;; esac
  if command -v python3 >/dev/null 2>&1 && [ -f "$LOOP_DIR/engine/plan_review.py" ]; then
    python3 -B "$LOOP_DIR/engine/plan_review.py" insert "$tmp" --rung "$pr_rung" >&2 \
      || echo "note: plan review step not inserted (plan_review.py failed)" >&2
  else
    echo "note: plan review step not inserted (needs python3 and loop/engine/plan_review.py)" >&2
  fi
fi

cd "$REPO_ROOT" || exit 1
mkdir -p "$QUEUE_DIR"

if [ -f "$TASKS_FILE" ] && [ "$(unchecked_in "$TASKS_FILE")" -gt 0 ]; then
  dest="$QUEUE_DIR/$(date -u +%Y%m%d%H%M%S)-$slug.md"
  mv "$tmp" "$dest"
  loop_log "queued program $slug ($(unchecked_in "$dest") steps) behind $(program_slug "$TASKS_FILE")"
  echo "queued: $dest (starts after $(program_slug "$TASKS_FILE") and $(($(ls "$QUEUE_DIR"/*.md | wc -l) - 1)) other queued program(s))"
elif loop_runner_active; then
  # A runner is between programs; let it promote from the queue to avoid racing its commits.
  dest="$QUEUE_DIR/$(date -u +%Y%m%d%H%M%S)-$slug.md"
  mv "$tmp" "$dest"
  echo "queued: $dest (the running loop picks it up next)"
else
  archive_active_program
  install_program "$tmp" || { rm -f "$tmp"; echo "could not install program" >&2; exit 1; }
  rm -f "$tmp"
  echo "installed as loop/TASKS.md ($(unchecked_in "$TASKS_FILE") steps)"
fi

if [ "$start" -eq 1 ] && [ -e "$STOP_FILE" ]; then
  echo "stop flag set: run loop/start.sh to resume"
  exit 0
fi
[ "$start" -eq 1 ] && exec "$LOOP_DIR/start.sh"
exit 0
