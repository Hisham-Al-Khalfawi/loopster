#!/usr/bin/env bash
# Remove Loopster (the autonomous loop kit) from THIS machine (Linux, macOS; Windows: uninstall.ps1).
#
#   ./uninstall.sh          list what goes, ask, then remove it
#   ./uninstall.sh --yes    remove without asking (also the kit's CLAUDE.md backups and config.env)
#
# Removes: <claude home>/loop-kit/ (kit, web dashboard, config.env), <claude home>/skills/loop-program/ and
# skills/loop-status/, and the block between <!-- loop-kit:begin --> and <!-- loop-kit:end --> in
# <claude home>/CLAUDE.md (everything else in that file is kept; the file is removed only when setup created it and
# nothing else is left). <claude home> = $CLAUDE_CONFIG_DIR or ~/.claude.
# Keeps: every project's loop/ folder (its runner, tasks, progress and autostart entry keep working on their own copy).
# Asks separately before removing config.env (your settings) and the CLAUDE.md.bak-loopkit-* backups.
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
KIT="$CLAUDE_HOME/loop-kit"
MD="$CLAUDE_HOME/CLAUDE.md"
HEADER='# Standing instructions (all projects on this machine)'
SKILLS=(loop-program loop-status)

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
if [ -f "$MD" ] && grep -q '^<!-- loop-kit:begin -->$' "$MD"; then has_block=1; items+=("CLAUDE.md block: $MD (loop-kit:begin … loop-kit:end)"); fi
backups=()
for f in "$MD".bak-loopkit-*; do [ -e "$f" ] && backups+=("$f"); done

if [ ${#items[@]} -eq 0 ] && [ ${#backups[@]} -eq 0 ]; then
  echo "Loopster: nothing installed under $CLAUDE_HOME"; exit 0
fi
if [ "$yes" -eq 0 ] && [ ! -t 0 ]; then
  echo "uninstall needs a confirmation: run it in a terminal, or with --yes" >&2; exit 64
fi

keep_cfg=0
if [ ${#items[@]} -gt 0 ]; then
  echo "This removes:"; printf '  %s\n' "${items[@]}"
  echo "It keeps every project's loop/ folder."
  if [ -f "$KIT/web/state/loop-web.pid" ]; then
    echo "note: a 'loop web' server may be running from the kit; stop it first (loop_web.py stop)" >&2
  fi
  ask "Remove Loopster?" || { echo "nothing removed"; exit 1; }
  if [ -f "$KIT/config.env" ] && ! ask "Also remove your machine settings $KIT/config.env?"; then keep_cfg=1; fi

  # the loop-kit PATH link that setup made in LOOP_BIN_DIR (only a link that points into the kit)
  bindir="${LOOP_BIN_DIR:-}"
  [ -n "$bindir" ] || bindir="$(sed -n 's/^LOOP_BIN_DIR=//p' "$KIT/config.env" 2>/dev/null | tail -n 1 | tr -d "\"'")"
  [ -n "$bindir" ] || bindir="$HOME/.local/bin"
  case "$bindir" in "~/"*) bindir="$HOME/${bindir#"~/"}" ;; esac
  if [ -L "$bindir/loop-kit" ]; then
    case "$(readlink "$bindir/loop-kit")" in "$KIT"/*) rm -f -- "$bindir/loop-kit"; echo "removed $bindir/loop-kit" ;; esac
  fi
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
    awk '/^<!-- loop-kit:begin -->$/ { skip = 1; next }
         /^<!-- loop-kit:end -->$/   { skip = 0; next }
         !skip { buf[++n] = $0 }
         END { while (n > 0 && buf[n] ~ /^[ \t\r]*$/) n--; for (i = 1; i <= n; i++) print buf[i] }' "$MD" >"$MD.loopkit.tmp"
    if [ ! -s "$MD.loopkit.tmp" ] || [ "$(cat "$MD.loopkit.tmp")" = "$HEADER" ]; then
      rm -f -- "$MD.loopkit.tmp" "$MD"; echo "removed $MD (it held only the loop kit block)"
    else
      mv "$MD.loopkit.tmp" "$MD"; echo "removed the loop kit block from $MD (the rest is kept)"
    fi
  fi
fi

if [ ${#backups[@]} -gt 0 ]; then
  if ask "Remove ${#backups[@]} CLAUDE.md backup(s) the kit wrote ($MD.bak-loopkit-*)?"; then
    rm -f -- "${backups[@]}"; echo "removed ${#backups[@]} CLAUDE.md backup(s)"
  fi
fi
echo "Loopster removed. Project loops stay in each repository's loop/ folder: stop a runner with loop/start.sh --stop" \
     "and turn off its restart at boot with loop/autostart.sh disable before deleting that folder."
