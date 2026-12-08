#!/usr/bin/env bash
# Install or update Loopster for Claude Code on THIS machine, from this repository or an unpacked bundle.
#
#   ./setup.sh               install/update ~/.claude (or $CLAUDE_CONFIG_DIR), then run the kit self-test
#   ./setup.sh --no-test     skip the self-test
#   ./setup.sh --repo DIR    also install/upgrade the kit in a project repository (repeatable; refused while its runner runs)
#   ./setup.sh --dry-run     write nothing: print the config.env it would write and the CLAUDE.md block diff
#   ./setup.sh --from-plugin everything except the skills, which the Claude Code plugin provides (run by /loopster:setup)
#
# Writes: <claude home>/loopster/ (kit, the Windows .ps1 set, uninstall.sh/.ps1, web/ dashboard with its chart module charts.js + VERSION), <claude home>/skills/loopster-program/ and skills/loopster-status/ (plus the old-name redirect skills until 5.0), and the
# block between <!-- loopster:begin --> and <!-- loopster:end --> (an older Loopster block is replaced) in <claude home>/CLAUDE.md (everything else in that
# file is kept; a backup is written first). Idempotent. Remove it all with uninstall.sh (Windows: install with setup.ps1, remove with uninstall.ps1). Nothing here is specific to one machine, user or project.
# Machine config (kit 4.0): <claude home>/loopster/config.env is never overwritten. An upgrade from a 3.x kit
# that has none gets one (mode 0600) holding only the 3.x defaults that 4.0 changes; a fresh install gets none.
# Kit home (4.9): LOOPSTER_HOME (or its old name), else <claude home>/loopster. An old
# kit home folder from before 4.9 is moved there once and left as a link (the old path works until Loopster 5.0).
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLAUDE_HOME="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
KIT="${LOOPSTER_HOME:-${LOOP_KIT_HOME:-$CLAUDE_HOME/loopster}}"  # names: old
OLD_KIT="$CLAUDE_HOME/loop-kit"  # names: old
move_old=0
if [ "$KIT" = "$CLAUDE_HOME/loopster" ] && [ -d "$OLD_KIT" ] && [ ! -L "$OLD_KIT" ]; then
  if [ -e "$KIT" ]; then echo "note: $OLD_KIT and $KIT both exist: $OLD_KIT is left alone (copy what you need from it, then delete it)" >&2
  else move_old=1; fi
fi
run_test=1; repos=(); dry_run=0; from_plugin=0
while [ $# -gt 0 ]; do
  case "$1" in
    --no-test) run_test=0 ;;
    --dry-run) dry_run=1 ;;
    --from-plugin) from_plugin=1 ;;
    --repo) [ $# -ge 2 ] || { echo "--repo needs a directory" >&2; exit 64; }; repos+=("$2"); shift ;;
    -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 64 ;;
  esac
  shift
done

for t in bash git sed awk; do command -v "$t" >/dev/null 2>&1 || { echo "required tool missing: $t" >&2; exit 1; }; done
command -v claude >/dev/null 2>&1 || echo "warning: the claude CLI is not on PATH; Loopster needs it to run workers" >&2
command -v python3 >/dev/null 2>&1 || echo "warning: python3 not found — Loopster runs, but without metrics or the status table" >&2
for t in tmux flock timeout; do command -v "$t" >/dev/null 2>&1 || echo "note: optional tool missing: $t (a fallback is used)" >&2; done

version="$(cat "$SRC/VERSION")"
if [ "$move_old" -eq 1 ] && [ "$dry_run" -eq 0 ]; then
  mv "$OLD_KIT" "$KIT" && ln -s loopster "$OLD_KIT"
  echo "moved $OLD_KIT to $KIT (the old path is a link to it until Loopster 5.0)"
fi
cur_kit="$KIT"; [ "$move_old" -eq 1 ] && [ "$dry_run" -eq 1 ] && cur_kit="$OLD_KIT"
old="$(cat "$cur_kit/VERSION" 2>/dev/null || echo none)"
block="$SRC/claude-md/loopster-block.md"
md="$CLAUDE_HOME/CLAUDE.md"

# 3.x -> 4.0 (GENERALIZE § 3.1): an upgrade keeps the 3.x behaviour, a fresh install gets the generic defaults.
cfg="$cur_kit/config.env"; cfg_text=""
case "$old" in
  [0-3]|[0-3].*)
    [ -e "$cfg" ] || cfg_text="$(printf '%s\n' "# written by setup $version: keeps the 3.x behaviour; edit or delete freely" \
      "# 3.x showed every time in GMT+3; 4.0 shows the system zone unless LOOPSTER_TZ is set." 'LOOPSTER_TZ=+3')" ;;
esac

if [ "$dry_run" -eq 1 ]; then
  echo "setup --dry-run: Loopster $version over $old in $KIT; nothing is written."
  [ "$move_old" -eq 0 ] || echo "kit home: would move $OLD_KIT to $KIT and leave a link at the old path"
  if [ -n "$cfg_text" ]; then printf 'config.env: would write %s (mode 0600):\n%s\n' "$cfg" "$cfg_text"
  elif [ -e "$cfg" ]; then echo "config.env: kept: $cfg"
    grep -qE '^[[:space:]]*(export[[:space:]]+)?LOOP_[A-Za-z0-9_]+=' "$cfg" && echo "config.env: would rename its old LOOP_* keys to LOOPSTER_*"
  else echo "config.env: none written (fresh install or kit 4.0 or later; see $KIT/config.env.example)"; fi
  cur="$(mktemp "${TMPDIR:-/tmp}/loopster-block.XXXXXX")"
  [ -f "$md" ] && awk '/^<!-- (loopster|loop-kit):begin -->$/ { on = 1 } on { print } /^<!-- (loopster|loop-kit):end -->$/ { on = 0 }' "$md" >"$cur"  # names: old
  if cmp -s "$cur" "$block"; then echo "CLAUDE.md block: unchanged ($md)"
  else echo "CLAUDE.md block diff ($md):"; diff -u --label "installed block" --label "new block" "$cur" "$block" || true; fi
  rm -f "$cur"
  exit 0
fi

mkdir -p "$KIT" "$CLAUDE_HOME/skills"
for f in "$SRC"/kit/*; do if [ -f "$f" ]; then cp "$f" "$KIT/"; fi; done
# web dashboard: files only, so kit/web/tests stays out; an existing web/state/ (pid, log) is kept
mkdir -p "$KIT/web"
for f in "$SRC"/kit/web/*; do if [ -f "$f" ]; then cp "$f" "$KIT/web/"; fi; done
# brand images (logo layers, favicon; OWNER-UX § 6c), served from web/brand/
mkdir -p "$KIT/web/brand"
for f in "$SRC"/kit/web/brand/*; do if [ -f "$f" ]; then cp "$f" "$KIT/web/brand/"; fi; done
# shared engine modules (kit 4.0): files only, kit/engine/tests and __pycache__ stay out
mkdir -p "$KIT/engine"
for f in "$SRC"/kit/engine/*.py; do if [ -f "$f" ]; then cp "$f" "$KIT/engine/"; fi; done
# agent adapters (kit 4.1, FEATURES § 6.2)
mkdir -p "$KIT/engine/agents"
for f in "$SRC"/kit/engine/agents/*.py; do if [ -f "$f" ]; then cp "$f" "$KIT/engine/agents/"; fi; done
# the preview channel server (kit 4.1, FEATURES § 12.9; off until the policy key `channel` is on)
mkdir -p "$KIT/engine/channel"
for f in "$SRC"/kit/engine/channel/*.py; do if [ -f "$f" ]; then cp "$f" "$KIT/engine/channel/"; fi; done
# the demo generator, the loopster command (kit 4.0: `loopster demo`) and the templates library (kit 4.1), files only
for d in demo bin templates; do
  if [ -d "$SRC/kit/$d" ]; then mkdir -p "$KIT/$d"; for f in "$SRC/kit/$d"/*; do if [ -f "$f" ]; then cp "$f" "$KIT/$d/"; fi; done; fi
done
[ -f "$KIT/bin/loopster" ] && chmod +x "$KIT/bin/loopster" "$KIT/bin/loop-kit" "$KIT/demo/make_demo.py"  # names: old
# Windows (PowerShell 7) set, flat beside the bash set, so one bundle serves every OS: install.sh copies it into
# each project's loopster/, and upgrade_helper.ps1 calls <kit home>/install.ps1
if [ -d "$SRC/kit/win" ]; then for f in "$SRC"/kit/win/*.ps1; do if [ -f "$f" ]; then cp "$f" "$KIT/"; fi; done; fi
for f in uninstall.sh uninstall.ps1; do if [ -f "$SRC/$f" ]; then cp "$SRC/$f" "$KIT/$f"; fi; done
cp "$SRC/VERSION" "$KIT/VERSION"
# the docs for the web dashboard's Docs viewer (OWNER-UX § 6g): the public pages (the export allowlist's
# `+ docs/<page>.md` lines when this is the source tree; every docs/*.md in a public tree) and docs/images/, never
# docs/release, docs/web or docs/reviews; installed fresh so a page removed upstream goes too
if [ -d "$SRC/docs" ]; then
  rm -rf "$KIT/docs"; mkdir -p "$KIT/docs/images"
  if [ -f "$SRC/tools/export_manifest.txt" ]; then
    docpages="$(sed -n 's|^+ docs/\([A-Za-z0-9_-]*\)\.md$|\1|p' "$SRC/tools/export_manifest.txt")"
  else
    docpages="$(for f in "$SRC"/docs/*.md; do if [ -f "$f" ]; then basename "$f" .md; fi; done)"
  fi
  for p in $docpages; do if [ -f "$SRC/docs/$p.md" ]; then cp "$SRC/docs/$p.md" "$KIT/docs/$p.md"; fi; done
  for f in "$SRC"/docs/images/* "$SRC"/docs/images/*/*; do
    case "$f" in
      *.png|*.jpg|*.jpeg|*.gif|*.webp)
        if [ -f "$f" ]; then rel="${f#"$SRC"/docs/images/}"; mkdir -p "$KIT/docs/images/$(dirname "$rel")"; cp "$f" "$KIT/docs/images/$rel"; fi ;;
    esac
  done
fi
chmod +x "$KIT"/*.sh "$KIT"/*.py
# A web server started before 4.9 (web/state/loop-web.pid) runs again as `loopster-web`, with the same port, roots  # names: old
# and read-only choice and a new token (RENAME.md § 6.2 item 7); nothing runs: nothing happens.
if [ -f "${LOOPSTER_WEB_STATE:-$KIT/web/state}/loop-web.pid" ]; then  # names: old (until 5.0)
  python3 -B "$KIT/web/server.py" --restart-renamed \
    || echo "web: the running web server could not be restarted as loopster-web; run: loopster web stop; loopster web start" >&2
fi
# Old setting names (RENAME.md § 6.2): LOOP_* keys in config.env become LOOPSTER_* (the key only; when the file
# also sets the new name, the old line is commented out). The file before the change is kept as config.env.bak.
if [ -f "$KIT/config.env" ] && grep -qE '^[[:space:]]*(export[[:space:]]+)?LOOP_[A-Za-z0-9_]+=' "$KIT/config.env"; then
  # shellcheck source=kit/aliases.sh
  . "$SRC/kit/aliases.sh"
  cp -p "$KIT/config.env" "$KIT/config.env.bak"
  loopster_conf_text "$KIT/config.env.bak" >"$KIT/config.env"
  echo "config.env: old LOOP_* keys renamed to LOOPSTER_* (before: $KIT/config.env.bak)"
fi
# the loopster command (FEATURES § 8.1): <kit home>/SOURCE for `loopster update`, and a link in LOOPSTER_BIN_DIR
# (environment, then config.env, default ~/.local/bin); an existing file there that is not a link is left alone.
# An old `loop-kit` link there (an earlier install) now points at the alias launcher, until Loopster 5.0. # names: old
printf '%s\n' "$SRC" >"$KIT/SOURCE"
bindir="${LOOPSTER_BIN_DIR:-${LOOP_BIN_DIR:-}}"  # names: old (the old name works until 5.0)
[ -n "$bindir" ] || bindir="$( { sed -n 's/^LOOPSTER_BIN_DIR=//p' "$KIT/config.env" 2>/dev/null || true; } | tail -n 1 | tr -d "\"'")"  # no config.env yet: fresh install
[ -n "$bindir" ] || bindir="$HOME/.local/bin"
case "$bindir" in "~/"*) bindir="$HOME/${bindir#"~/"}" ;; esac
path_note=""
if [ -e "$bindir/loopster" ] && [ ! -L "$bindir/loopster" ]; then
  echo "note: $bindir/loopster exists and is not a link: left alone; run the command as $KIT/bin/loopster" >&2
elif mkdir -p "$bindir" 2>/dev/null && ln -sfn "$KIT/bin/loopster" "$bindir/loopster" 2>/dev/null; then
  case ":$PATH:" in
    *":$bindir:"*) ;;
    *) rc="$HOME/.bashrc"; case "${SHELL:-}" in */zsh) rc="$HOME/.zshrc" ;; esac
       [ "$(uname -s)" = Darwin ] && [ "$rc" = "$HOME/.bashrc" ] && rc="$HOME/.bash_profile"
       path_note="loopster is in $bindir, which is not on your PATH. Add it, then open a new terminal:
  echo 'export PATH=\"$bindir:\$PATH\"' >> $rc" ;;
  esac
else
  echo "note: could not link loopster into $bindir; run the command as $KIT/bin/loopster" >&2
fi
[ -L "$bindir/loop-kit" ] && ln -sfn "$KIT/bin/loop-kit" "$bindir/loop-kit" 2>/dev/null || true  # names: old
skills_note="skills: loopster-program loopster-status (old names redirect until 5.0)"
for d in "$SRC"/skills/*/; do
  name="$(basename "$d")"
  # skills/program/ and skills/status/ install as loopster-program and loopster-status (`name:` line rewritten); the
  # old-name redirect skills (skills/loop-*/) install under their own names until Loopster 5.0
  case "$name" in loop-*) inst="$name" ;; *) inst="loopster-$name" ;; esac
  if [ "$from_plugin" -eq 1 ]; then
    # the plugin provides the skills (loopster:<name>); a copy left by an earlier script install would trigger twice
    if [ -f "$CLAUDE_HOME/skills/$inst/SKILL.md" ]; then
      rm -f "$CLAUDE_HOME/skills/$inst/SKILL.md"; rmdir "$CLAUDE_HOME/skills/$inst" 2>/dev/null || true
      echo "removed the script-installed skill $CLAUDE_HOME/skills/$inst (the plugin provides loopster:$name)"
    fi
    continue
  fi
  mkdir -p "$CLAUDE_HOME/skills/$inst"
  sed "1,5s/^name: $name\$/name: $inst/" "$d/SKILL.md" >"$CLAUDE_HOME/skills/$inst/SKILL.md"
done
[ "$from_plugin" -eq 1 ] && skills_note="skills: from the plugin"

if [ -n "$cfg_text" ]; then
  (umask 077; printf '%s\n' "$cfg_text" >"$cfg")
  echo "wrote $cfg (keeps the 3.x behaviour): $(grep -v '^#' "$cfg" | tr '\n' ' ')"
fi

if [ -f "$md" ]; then cp "$md" "$md.bak-loopster-$(date -u +%Y%m%d%H%M%S)"; fi
if [ -f "$md" ] && grep -qE '^<!-- (loopster|loop-kit):begin -->$' "$md"; then  # names: old (a 4.x block is replaced)
  awk -v bf="$block" 'BEGIN { while ((getline l < bf) > 0) blk = blk l "\n" }
       /^<!-- (loopster|loop-kit):begin -->$/ { if (!done) printf "%s", blk; done = 1; skip = 1; next }  # names: old
       /^<!-- (loopster|loop-kit):end -->$/   { skip = 0; next }  # names: old
       !skip { print }' "$md" >"$md.loopster.tmp" && mv "$md.loopster.tmp" "$md"
elif [ -f "$md" ]; then
  { printf '\n'; cat "$block"; } >>"$md"
else
  { printf '# Standing instructions (all projects on this machine)\n\n'; cat "$block"; } >"$md"
fi
# old skill names outside the block (or in the rest of the file) are never edited: say what to change instead
md_notes="$(python3 -B "$KIT/engine/aliases.py" claude-md "$md" 2>/dev/null || true)"
# keep at most 3 backups
{ ls -1t "$md".bak-loopster-* "$md".bak-loopkit-* 2>/dev/null || true; } | tail -n +4 | while IFS= read -r f; do rm -f "$f"; done  # names: old (4.x backups)

# bootstrap.sh embeds the script-installed skills; a plugin install has none, so it gets no bootstrap
[ "$from_plugin" -eq 1 ] || "$KIT/make_bootstrap.sh" >/dev/null
cat <<'LOGO'
   /===\     _    ___   ___  ___  ___ _____ ___ ___
  / (o) \   | |  / _ \ / _ \| _ \/ __|_   _| __| _ \
 |   |   |  | |_| (_) | (_) |  _/\__ \ | | | _||   /
  \  v  /   |____\___/ \___/|_|  |___/ |_| |___|_|_\
   \===/
LOGO
echo "Loopster $version installed in $KIT (was: $old); $skills_note; CLAUDE.md block updated."
[ -z "$path_note" ] || echo "$path_note"
[ -z "$md_notes" ] || printf 'CLAUDE.md names old skill names outside the Loopster block (left as they are; they work until 5.0):\n%s\n' "$md_notes"

if [ "$run_test" -eq 1 ]; then
  "$KIT/selftest.sh" 2>/dev/null | tail -n 1
fi

for r in ${repos[@]+"${repos[@]}"}; do
  "$KIT/install.sh" "$r"
done
[ ${#repos[@]} -gt 0 ] || echo "Upgrade a project's Loopster (while its runner is idle): $KIT/install.sh <repo>"
