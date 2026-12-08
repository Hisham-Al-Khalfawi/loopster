#!/usr/bin/env bash
# Hand a new program (a steps file) to the autonomous loop, then make sure the runner is going.
#
#   loopster/new_program.sh <slug> <steps-file> [--no-start] [--brief <file>]
#   loopster/new_program.sh --check <steps-file> [--brief <file>]     (kit 3.7: validate only; installs and queues nothing)
#
# <slug>        kebab-case program name (archive folder name, commit messages)
# <steps-file>  markdown in the loopster/TASKS.template.md format (header + `- [ ] **S001** …` steps)
#
# No active program (or the active one is finished): the file becomes loopster/TASKS.md with a fresh
# loopster/PROGRESS.md, committed. Otherwise it is queued in loopster/queue/ and starts automatically
# when the programs before it finish. Then loopster/start.sh runs unless --no-start.
# --brief <file> (kit 4.2): the program's brief, checked by loopster/engine/brief.py check; it goes
# to loopster/briefs/<slug>.md (queued: loopster/queue/briefs/<slug>.md) and a `Brief:` line into the TASKS header.
set -uo pipefail

LOOPSTER_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=loopster/lib.sh
. "$LOOPSTER_DIR/lib.sh"

usage() { echo "usage: loopster/new_program.sh <slug> <steps-file> [--no-start] [--brief <file>] | --check <steps-file> [--brief <file>]" >&2; exit 64; }
[ $# -ge 2 ] || usage
check=0; start=1; brief=""; pos=()
while [ $# -gt 0 ]; do
  case "$1" in
    --check) [ "${#pos[@]}" -eq 0 ] && [ "$check" -eq 0 ] || usage; check=1 ;;
    --no-start) start=0 ;;
    --brief) [ $# -ge 2 ] && [ -z "$brief" ] || usage; brief="$2"; shift ;;
    --brief=*) [ -z "$brief" ] || usage; brief="${1#--brief=}"; [ -n "$brief" ] || usage ;;
    *) pos+=("$1") ;;
  esac
  shift
done
if [ "$check" -eq 1 ]; then
  [ "${#pos[@]}" -eq 1 ] && [ "$start" -eq 1 ] || usage
  slug="check"; src="${pos[0]}"; start=0
else
  [ "${#pos[@]}" -eq 2 ] || usage
  slug="${pos[0]}"; src="${pos[1]}"
fi

[[ "$slug" =~ ^[a-z0-9][a-z0-9-]{1,60}$ ]] || { echo "slug must be kebab-case (a-z, 0-9, -)" >&2; exit 65; }
[ -f "$src" ] || { echo "no such file: $src" >&2; exit 66; }

# Validate the steps file.
grep -q '^## Context loading' "$src" || { echo "$src: missing '## Context loading' header section" >&2; exit 65; }
grep -q '^- \[ \] \*\*S[0-9]' "$src" || { echo "$src: no unchecked steps ('- [ ] **S001** …')" >&2; exit 65; }
dups="$(grep -o '^- \[[ x~]\] \*\*S[0-9a-z]*\*\*' "$src" | grep -o 'S[0-9a-z]*' | sort | uniq -d)"
[ -z "$dups" ] || { echo "$src: duplicate step ids: $dups" >&2; exit 65; }
noverify="$(grep '^- \[ \] \*\*S' "$src" | grep -v 'Verify:' | grep -vE '\{([^}]* )?gate( [^}]*)?\}' | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*' | tr '\n' ' ')"
[ -z "$noverify" ] || { echo "$src: steps without a 'Verify:' clause: $noverify" >&2; exit 65; }

# Model ladder (kit 2.0): every {rung:…} tag must name a rung on this platform's ladder (max effort never is);
# untagged steps run on LOOPSTER_DEFAULT_RUNG, which is only a warning.
LOOPSTER_LADDER="haiku-low sonnet-medium sonnet-high sonnet-xhigh opus-medium opus-high opus-xhigh fable-high"; LOOPSTER_DEFAULT_RUNG="opus-medium"
# shellcheck source=/dev/null
[ -f "$LOOPSTER_DIR/models.conf" ] && eval "$(loopster_conf_text "$LOOPSTER_DIR/models.conf")"
badrung=""
while IFS= read -r r; do
  case " $LOOPSTER_LADDER " in *" $r "*) ;; *) badrung="$badrung $r" ;; esac
done < <(grep '^- \[ \] \*\*S' "$src" | sed -nE 's/.*\{[^}]*rung:[[:space:]]*([A-Za-z0-9._:/@+-]+)[^}]*\}.*/\1/p')
[ -z "$badrung" ] || { echo "$src: rung(s) not on the ladder ($LOOPSTER_LADDER):$badrung" >&2; exit 65; }
untagged="$(grep '^- \[ \] \*\*S' "$src" | grep -vE '\{[^}]*(rung|tier):' | grep -vE '\{([^}]* )?gate( [^}]*)?\}' | grep -o '\*\*S[0-9a-z]*\*\*' | tr -d '*' | tr '\n' ' ')"
[ -z "$untagged" ] || echo "note: steps without a {rung:…} tag run on $LOOPSTER_DEFAULT_RUNG: $untagged" >&2
# Plan checker (kit 4.0, FEATURES § 3): the rules above keep their 3.x messages; plan_lint adds the rest
# (E1 E2 E6 E7 errors exit 65; warnings only print). Untagged steps stay a note (--allow-untagged).
if command -v python3 >/dev/null 2>&1 && [ -f "$LOOPSTER_DIR/engine/plan_lint.py" ]; then
  python3 -B "$LOOPSTER_DIR/engine/plan_lint.py" check "$src" --ladder "$LOOPSTER_LADDER" --loop-dir "$LOOPSTER_DIR" --allow-untagged >&2 \
    || { echo "$src: plan_lint found errors" >&2; exit 65; }
fi
# Stage gates (kit 4.7, OWNER-UX § 6.2): a loop older than 4.7 would hand a gate step to a worker session.
if grep -qE '^- \[.\] \*\*S[0-9a-z]+\*\*.*\{([^}]* )?gate( [^}]*)?\}' "$src"; then
  kv="$(tr -d ' \r\n' <"$LOOPSTER_DIR/KIT_VERSION" 2>/dev/null)"
  if [ ! -f "$LOOPSTER_DIR/engine/gates.py" ] || { [ -n "$kv" ] && [ "$(printf '4.7\n%s\n' "$kv" | sort -V | head -n 1)" != 4.7 ]; }; then
    echo "$src: stage gate steps ({gate}) need Loopster kit 4.7 or newer; this project's Loopster has ${kv:-an older kit}. Upgrade Loopster first, or plan without gates." >&2
    exit 65
  fi
fi
# The brief (kit 4.2, FEATURES § 15.3): brief.py check against the steps file must pass, and its title must name
# the slug; errors install nothing (exit 65, like plan_lint).
if [ -n "$brief" ]; then
  [ -f "$brief" ] || { echo "no such file: $brief" >&2; exit 66; }
  brief="$(cd "$(dirname "$brief")" && pwd)/$(basename "$brief")"
  if ! command -v python3 >/dev/null 2>&1 || [ ! -f "$LOOPSTER_DIR/engine/brief.py" ]; then
    echo "$brief: --brief needs python3 and loopster/engine/brief.py" >&2; exit 65
  fi
  python3 -B "$LOOPSTER_DIR/engine/brief.py" check "$brief" --steps "$src" --repo "$REPO_ROOT" >&2 \
    || { echo "$brief: brief check found errors" >&2; exit 65; }
  bslug="$(sed -n 's/^# Brief:[[:space:]]*//p' "$brief" | head -n 1 | tr -d '[:space:]')"
  [ "$check" -eq 1 ] || [ "$bslug" = "$slug" ] \
    || { echo "$brief: its title '# Brief: $bslug' does not name the program $slug" >&2; exit 65; }
fi
# --check (kit 3.7, used by controls.py append-step): the validation above is the whole job.
[ "$check" -eq 1 ] && { echo "ok: $src"; exit 0; }

# Stamp the program slug on line 1, and who queued it on line 2 (FEATURES § 20.4): LOOPSTER_CONTROLS_ACTOR when valid
# (a web request's audit actor), else the OS user; a source that already has a Queued-by: line keeps it.
queued_by="${LOOPSTER_CONTROLS_ACTOR:-}"
[[ "$queued_by" =~ ^[A-Za-z0-9_.:@-]{1,64}$ ]] || queued_by="$(id -un 2>/dev/null)"
[[ "$queued_by" =~ ^[A-Za-z0-9_.:@-]{1,64}$ ]] || queued_by=unknown
tmp="$(mktemp)"
{ echo "<!-- program: $slug -->"; grep -q '^Queued-by:' "$src" || echo "Queued-by: $queued_by"
  grep -v '^<!-- program: .* -->$' "$src"; } >"$tmp"
[ -n "$brief" ] && brief_line_set "$tmp" "loopster/briefs/$slug.md"
# Optional plan review (kit 4.0, FEATURES § 3.4): LOOPSTER_PLAN_REVIEW=on (models.conf or environment) inserts
# `## T0 — Plan review` with step S000r before the first step, once. off (default) leaves the file as 3.x.
if [ "${LOOPSTER_PLAN_REVIEW:-off}" = on ]; then
  pr_rung="${LOOPSTER_PLAN_REVIEW_RUNG:-opus-high}"
  case " $LOOPSTER_LADDER " in *" $pr_rung "*) ;; *) echo "note: LOOPSTER_PLAN_REVIEW_RUNG '$pr_rung' is not on the ladder; using opus-high" >&2; pr_rung=opus-high ;; esac
  if command -v python3 >/dev/null 2>&1 && [ -f "$LOOPSTER_DIR/engine/plan_review.py" ]; then
    python3 -B "$LOOPSTER_DIR/engine/plan_review.py" insert "$tmp" --rung "$pr_rung" >&2 \
      || echo "note: plan review step not inserted (plan_review.py failed)" >&2
  else
    echo "note: plan review step not inserted (needs python3 and loopster/engine/plan_review.py)" >&2
  fi
fi
# Scheduled full test (kit 4.7, OWNER-UX § 6n.1 item 5): LOOPSTER_TESTS_FINAL=program|build inserts one "Full test"
# step S<n>ft before the docs or release topic (else at the end); build only while no program waits in the queue.
if [ "${LOOPSTER_TESTS_FINAL:-off}" = program ] || [ "${LOOPSTER_TESTS_FINAL:-off}" = build ]; then
  ft_rung="${LOOPSTER_TESTS_FINAL_RUNG:-opus-high}"
  case " $LOOPSTER_LADDER " in *" $ft_rung "*) ;; *) echo "note: LOOPSTER_TESTS_FINAL_RUNG '$ft_rung' is not on the ladder; using opus-high" >&2; ft_rung=opus-high ;; esac
  if command -v python3 >/dev/null 2>&1 && [ -f "$LOOPSTER_DIR/engine/fulltest.py" ]; then
    python3 -B "$LOOPSTER_DIR/engine/fulltest.py" insert "$tmp" --mode "$LOOPSTER_TESTS_FINAL" --rung "$ft_rung" --queue-dir "$QUEUE_DIR" >&2 \
      || echo "note: full test step not inserted (fulltest.py failed)" >&2
  else
    echo "note: full test step not inserted (needs python3 and loopster/engine/fulltest.py)" >&2
  fi
fi

cd "$REPO_ROOT" || exit 1
mkdir -p "$QUEUE_DIR"

# queue_brief: a queued program's brief waits in loopster/queue/briefs/<slug>.md (keyed by slug, § 15.1)
queue_brief() {
  [ -n "$brief" ] || return 0
  mkdir -p "$QUEUE_DIR/briefs" && cp "$brief" "$QUEUE_DIR/briefs/$slug.md" && brief_snapshot "$QUEUE_DIR/briefs/$slug.md"
}
# adopt_work <program file>: what adoption would do at its start (adopt.py plan, FEATURES § 22.1), else nothing.
# LOOPSTER_ADOPT=off, no python3 or no adopt.py: nothing, without a Python call.
adopt_work() {
  [ "${LOOPSTER_ADOPT:-on}" != off ] && command -v python3 >/dev/null 2>&1 && [ -f "$LOOPSTER_DIR/engine/adopt.py" ] || return 0
  python3 -B "$LOOPSTER_DIR/engine/adopt.py" plan --repo "$REPO_ROOT" --program-file "$1" 2>/dev/null \
    | sed -n -e 's/^knowledge: needed .*/knowledge files first/p' -e 's/^brief: needed .*/brief step S000b/p' | head -n 1
}
if [ -f "$TASKS_FILE" ] && [ "$(unchecked_in "$TASKS_FILE")" -gt 0 ]; then
  dest="$QUEUE_DIR/$(date -u +%Y%m%d%H%M%S)-$slug.md"
  queue_brief
  mv "$tmp" "$dest"
  loop_log "queued program $slug ($(unchecked_in "$dest") steps) behind $(program_slug "$TASKS_FILE")"
  echo "queued: $dest (starts after $(program_slug "$TASKS_FILE") and $(($(ls "$QUEUE_DIR"/*.md | wc -l) - 1)) other queued program(s))"
elif loop_runner_active; then
  # A runner is between programs; let it promote from the queue to avoid racing its commits.
  dest="$QUEUE_DIR/$(date -u +%Y%m%d%H%M%S)-$slug.md"
  queue_brief
  mv "$tmp" "$dest"
  echo "queued: $dest (the running Loopster picks it up next)"
elif adopt_why="$(adopt_work "$tmp")" && [ -n "$adopt_why" ]; then
  # kit 4.10 (FEATURES § 22.1): adoption will change this program, so only the runner installs it
  dest="$QUEUE_DIR/$(date -u +%Y%m%d%H%M%S)-$slug.md"
  queue_brief
  mv "$tmp" "$dest"
  echo "queued: $dest (Loopster adopts it when the runner starts it: $adopt_why)"
else
  archive_active_program
  install_program "$tmp" "$brief" || { rm -f "$tmp"; echo "could not install program" >&2; exit 1; }
  rm -f "$tmp"
  echo "installed as loopster/TASKS.md ($(unchecked_in "$TASKS_FILE") steps)"
fi

if [ "$start" -eq 1 ] && [ -e "$STOP_FILE" ]; then
  echo "stop flag set: run loopster/start.sh to resume"
  exit 0
fi
[ "$start" -eq 1 ] && exec "$LOOPSTER_DIR/start.sh"
exit 0
