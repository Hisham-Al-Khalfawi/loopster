#!/usr/bin/env bash
# Remove Loopster from THIS machine (Linux, macOS; Windows: uninstall.ps1).
#
#   ./uninstall.sh          list what goes, ask, then remove it
#   ./uninstall.sh --yes    remove without asking (also the kit's CLAUDE.md backups and config.env)
#
# Removes: <claude home>/loopster/ (kit, its old-path link, web dashboard, config.env), <claude home>/skills/loopster-program/,
# skills/loopster-status/ and the old-name redirect skills, and the block between <!-- loopster:begin --> and <!-- loopster:end --> in
# <claude home>/CLAUDE.md (everything else in that file is kept; the file is removed only when setup created it and
# nothing else is left). <claude home> = $CLAUDE_CONFIG_DIR or ~/.claude.
# Keeps: every project's loopster/ folder (its runner, tasks, progress and autostart entry keep working on their own copy).
# Asks separately before removing config.env (your settings) and the CLAUDE.md.bak-loopster-* backups (and those of older kits).
set -euo pipefail

yes=0
while [ $# -gt 0 ]; do
  case "$1" in
    --yes|-y) yes=1 ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 64 ;;
  esac
  shift
done

CLAUDE_HOME="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
KIT="${LOOPSTER_HOME:-$CLAUDE_HOME/loopster}"
OLD_KIT="$CLAUDE_HOME/loop-kit"  # names: old (a link to the kit home until 5.0, or a kit setup has not moved yet)
[ -d "$KIT" ] || { [ -d "$OLD_KIT" ] && [ ! -L "$OLD_KIT" ] && KIT="$OLD_KIT"; } || true
MD="$CLAUDE_HOME/CLAUDE.md"
HEADER='# Standing instructions (all projects on this machine)'
SKILLS=(loopster-program loopster-status loop-program loop-status)  # names: old (the redirect skills until 5.0)

ask() {  # ask "question": 0 = yes
  [ "$yes" -eq 1 ] && return 0
  local a=""
  printf '%s [y/N] ' "$1"
  read -r a || true
  case "$a" in y|Y|yes|YES|Yes) return 0 ;; *) return 1 ;; esac
}

items=()
[ -d "$KIT" ] && items+=("kit: $KIT ($(cat "$KIT/VERSION" 2>/dev/null || echo 'unknown version'))")
for s in "${SKILLS[@]}"; do [ -d "$CLAUDE_HOME/skills/$s" ] && items+=("skill: $CLAUDE_HOME/skills/$s"); done
has_block=0
if [ -f "$MD" ] && grep -qE '^<!-- (loopster|loop-kit):begin -->$' "$MD"; then has_block=1; items+=("CLAUDE.md block: $MD (loopster:begin … loopster:end)"); fi  # names: old
backups=()
for f in "$MD".bak-loopster-* "$MD".bak-loopkit-*; do [ -e "$f" ] && backups+=("$f"); done  # names: old

if [ ${#items[@]} -eq 0 ] && [ ${#backups[@]} -eq 0 ]; then
  echo "Loopster: nothing installed under $CLAUDE_HOME"; exit 0
fi
if [ "$yes" -eq 0 ] && [ ! -t 0 ]; then
  echo "uninstall needs a confirmation: run it in a terminal, or with --yes" >&2; exit 64
fi

keep_cfg=0
if [ ${#items[@]} -gt 0 ]; then
  echo "This removes:"; printf '  %s\n' "${items[@]}"
  echo "It keeps every project's loopster/ folder."
  if [ -f "$KIT/web/state/loopster-web.pid" ] || [ -f "$KIT/web/state/loop-web.pid" ]; then  # names: old (a 4.8 server)
    echo "note: a 'loopster web' server may be running from the kit; stop it first (loopster web stop)" >&2
  fi
  ask "Remove Loopster?" || { echo "nothing removed"; exit 1; }
  if [ -f "$KIT/config.env" ] && ! ask "Also remove your machine settings $KIT/config.env?"; then keep_cfg=1; fi

  # the loopster PATH links that setup made in LOOPSTER_BIN_DIR (only links that point into the kit)
  bindir="${LOOPSTER_BIN_DIR:-${LOOP_BIN_DIR:-}}"  # names: old (the old name works until 5.0)
  [ -n "$bindir" ] || bindir="$(sed -n -E 's/^LOOP(STER)?_BIN_DIR=//p' "$KIT/config.env" 2>/dev/null | tail -n 1 | tr -d "\"'")"
  [ -n "$bindir" ] || bindir="$HOME/.local/bin"
  case "$bindir" in "~/"*) bindir="$HOME/${bindir#"~/"}" ;; esac
  for c in loopster loop-kit; do  # names: old
    if [ -L "$bindir/$c" ]; then
      case "$(readlink "$bindir/$c")" in "$KIT"/*|"$OLD_KIT"/*) rm -f -- "$bindir/$c"; echo "removed $bindir/$c" ;; esac
    fi
  done
  if [ -L "$OLD_KIT" ]; then rm -f -- "$OLD_KIT"; echo "removed the link $OLD_KIT"; fi
  if [ -d "$KIT" ]; then
    if [ "$keep_cfg" -eq 1 ]; then
      find "$KIT" -mindepth 1 -maxdepth 1 ! -name config.env -exec rm -rf -- {} +
      echo "removed $KIT (kept config.env)"
    else
      rm -rf -- "$KIT"; echo "removed $KIT"
    fi
  fi
  for s in "${SKILLS[@]}"; do
    if [ -d "$CLAUDE_HOME/skills/$s" ]; then rm -rf -- "$CLAUDE_HOME/skills/$s"; echo "removed skill $s"; fi
  done
  rmdir "$CLAUDE_HOME/skills" 2>/dev/null || true
  if [ "$has_block" -eq 1 ]; then
    # drop the block, then the blank lines it leaves at the end of the file
    awk '/^<!-- (loopster|loop-kit):begin -->$/ { skip = 1; next }  # names: old
         /^<!-- (loopster|loop-kit):end -->$/   { skip = 0; next }  # names: old
         !skip { buf[++n] = $0 }
         END { while (n > 0 && buf[n] ~ /^[ \t\r]*$/) n--; for (i = 1; i <= n; i++) print buf[i] }' "$MD" >"$MD.loopster.tmp"
    if [ ! -s "$MD.loopster.tmp" ] || [ "$(cat "$MD.loopster.tmp")" = "$HEADER" ]; then
      rm -f -- "$MD.loopster.tmp" "$MD"; echo "removed $MD (it held only the Loopster block)"
    else
      mv "$MD.loopster.tmp" "$MD"; echo "removed the Loopster block from $MD (the rest is kept)"
    fi
  fi
fi

if [ ${#backups[@]} -gt 0 ]; then
  if ask "Remove ${#backups[@]} CLAUDE.md backup(s) the kit wrote ($MD.bak-loopster-*)?"; then
    rm -f -- "${backups[@]}"; echo "removed ${#backups[@]} CLAUDE.md backup(s)"
  fi
fi
echo "Loopster removed. Each project's Loopster stays in its repository's loopster/ folder: stop a runner with loopster/start.sh --stop" \
     "and turn off its restart at boot with loopster/autostart.sh disable before deleting that folder."
