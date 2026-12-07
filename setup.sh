#!/usr/bin/env bash
# Install or update Loopster (the autonomous loop kit for Claude Code) on THIS machine, from this repository or an unpacked bundle.
#
#   ./setup.sh               install/update ~/.claude (or $CLAUDE_CONFIG_DIR), then run the kit self-test
#   ./setup.sh --no-test     skip the self-test
#   ./setup.sh --repo DIR    also install/upgrade the kit in a project repository (repeatable; refused while its runner runs)
#   ./setup.sh --dry-run     write nothing: print the config.env it would write and the CLAUDE.md block diff
#   ./setup.sh --from-plugin everything except the skills, which the Claude Code plugin provides (run by /loopster:setup)
#
# Writes: <claude home>/loop-kit/ (kit, the Windows .ps1 set, uninstall.sh/.ps1, web/ dashboard with its chart module charts.js + VERSION), <claude home>/skills/loop-program/ and skills/loop-status/, and the
# block between <!-- loop-kit:begin --> and <!-- loop-kit:end --> in <claude home>/CLAUDE.md (everything else in that
# file is kept; a backup is written first). Idempotent. Remove it all with uninstall.sh (Windows: install with setup.ps1, remove with uninstall.ps1). Nothing here is specific to one machine, user or project.
# Machine config (kit 4.0): <claude home>/loop-kit/config.env is never overwritten. An upgrade from a 3.x kit
# that has none gets one (mode 0600) holding only the 3.x defaults that 4.0 changes; a fresh install gets none.
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLAUDE_HOME="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
KIT="$CLAUDE_HOME/loop-kit"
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
command -v claude >/dev/null 2>&1 || echo "warning: the claude CLI is not on PATH; the loop needs it to run workers" >&2
command -v python3 >/dev/null 2>&1 || echo "warning: python3 not found — loops run, but without metrics or the status table" >&2
for t in tmux flock timeout; do command -v "$t" >/dev/null 2>&1 || echo "note: optional tool missing: $t (a fallback is used)" >&2; done

version="$(cat "$SRC/VERSION")"
old="$(cat "$KIT/VERSION" 2>/dev/null || echo none)"
block="$SRC/claude-md/loop-kit-block.md"
md="$CLAUDE_HOME/CLAUDE.md"

# 3.x -> 4.0 (GENERALIZE § 3.1): an upgrade keeps the 3.x behaviour, a fresh install gets the generic defaults.
cfg="$KIT/config.env"; cfg_text=""
case "$old" in
  [0-3]|[0-3].*)
    [ -e "$cfg" ] || cfg_text="$(printf '%s\n' "# written by setup $version: keeps the 3.x behaviour; edit or delete freely" \
      "# 3.x showed every time in GMT+3; 4.0 shows the system zone unless LOOP_TZ is set." 'LOOP_TZ=+3')" ;;
esac

if [ "$dry_run" -eq 1 ]; then
  echo "setup --dry-run: Loopster $version over $old in $KIT; nothing is written."
  if [ -n "$cfg_text" ]; then printf 'config.env: would write %s (mode 0600):\n%s\n' "$cfg" "$cfg_text"
  elif [ -e "$cfg" ]; then echo "config.env: kept: $cfg"
  else echo "config.env: none written (fresh install or kit 4.0 or later; see $KIT/config.env.example)"; fi
  cur="$(mktemp "${TMPDIR:-/tmp}/loopkit-block.XXXXXX")"
  [ -f "$md" ] && awk '/^<!-- loop-kit:begin -->$/ { on = 1 } on { print } /^<!-- loop-kit:end -->$/ { on = 0 }' "$md" >"$cur"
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
# the demo generator, the loop-kit command (kit 4.0: `loop-kit demo`) and the templates library (kit 4.1), files only
for d in demo bin templates; do
  if [ -d "$SRC/kit/$d" ]; then mkdir -p "$KIT/$d"; for f in "$SRC/kit/$d"/*; do if [ -f "$f" ]; then cp "$f" "$KIT/$d/"; fi; done; fi
done
[ -f "$KIT/bin/loop-kit" ] && chmod +x "$KIT/bin/loop-kit" "$KIT/demo/make_demo.py"
# Windows (PowerShell 7) set, flat beside the bash set, so one bundle serves every OS: install.sh copies it into
# each project's loop/, and upgrade_helper.ps1 calls <kit home>/install.ps1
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
# the loop-kit command (FEATURES § 8.1): <kit home>/SOURCE for `loop-kit update`, and a link in LOOP_BIN_DIR
# (environment, then config.env, default ~/.local/bin); an existing file there that is not a link is left alone
printf '%s\n' "$SRC" >"$KIT/SOURCE"
bindir="${LOOP_BIN_DIR:-}"
[ -n "$bindir" ] || bindir="$( { sed -n 's/^LOOP_BIN_DIR=//p' "$KIT/config.env" 2>/dev/null || true; } | tail -n 1 | tr -d "\"'")"  # no config.env yet: fresh install
[ -n "$bindir" ] || bindir="$HOME/.local/bin"
case "$bindir" in "~/"*) bindir="$HOME/${bindir#"~/"}" ;; esac
path_note=""
if [ -e "$bindir/loop-kit" ] && [ ! -L "$bindir/loop-kit" ]; then
  echo "note: $bindir/loop-kit exists and is not a link: left alone; run the command as $KIT/bin/loop-kit" >&2
elif mkdir -p "$bindir" 2>/dev/null && ln -sfn "$KIT/bin/loop-kit" "$bindir/loop-kit" 2>/dev/null; then
  case ":$PATH:" in
    *":$bindir:"*) ;;
    *) rc="$HOME/.bashrc"; case "${SHELL:-}" in */zsh) rc="$HOME/.zshrc" ;; esac
       [ "$(uname -s)" = Darwin ] && [ "$rc" = "$HOME/.bashrc" ] && rc="$HOME/.bash_profile"
       path_note="loop-kit is in $bindir, which is not on your PATH. Add it, then open a new terminal:
  echo 'export PATH=\"$bindir:\$PATH\"' >> $rc" ;;
  esac
else
  echo "note: could not link loop-kit into $bindir; run the command as $KIT/bin/loop-kit" >&2
fi
skills_note="skills: $(ls "$SRC/skills" | tr '\n' ' ')"
for d in "$SRC"/skills/*/; do
  name="$(basename "$d")"
  if [ "$from_plugin" -eq 1 ]; then
    # the plugin provides the skills (loopster:<name>); a copy left by an earlier script install would trigger twice
    if [ -f "$CLAUDE_HOME/skills/$name/SKILL.md" ]; then
      rm -f "$CLAUDE_HOME/skills/$name/SKILL.md"; rmdir "$CLAUDE_HOME/skills/$name" 2>/dev/null || true
      echo "removed the script-installed skill $CLAUDE_HOME/skills/$name (the plugin provides loopster:$name)"
    fi
    continue
  fi
  mkdir -p "$CLAUDE_HOME/skills/$name"
  cp "$d/SKILL.md" "$CLAUDE_HOME/skills/$name/SKILL.md"
done
[ "$from_plugin" -eq 1 ] && skills_note="skills: from the plugin"

if [ -n "$cfg_text" ]; then
  (umask 077; printf '%s\n' "$cfg_text" >"$cfg")
  echo "wrote $cfg (keeps the 3.x behaviour): $(grep -v '^#' "$cfg" | tr '\n' ' ')"
fi

if [ -f "$md" ]; then cp "$md" "$md.bak-loopkit-$(date -u +%Y%m%d%H%M%S)"; fi
if [ -f "$md" ] && grep -q '^<!-- loop-kit:begin -->$' "$md"; then
  awk -v bf="$block" 'BEGIN { while ((getline l < bf) > 0) blk = blk l "\n" }
       /^<!-- loop-kit:begin -->$/ { printf "%s", blk; skip = 1; next }
       /^<!-- loop-kit:end -->$/   { skip = 0; next }
       !skip { print }' "$md" >"$md.loopkit.tmp" && mv "$md.loopkit.tmp" "$md"
elif [ -f "$md" ]; then
  { printf '\n'; cat "$block"; } >>"$md"
else
  { printf '# Standing instructions (all projects on this machine)\n\n'; cat "$block"; } >"$md"
fi
# keep at most 3 backups
{ ls -1t "$md".bak-loopkit-* 2>/dev/null || true; } | tail -n +4 | while IFS= read -r f; do rm -f "$f"; done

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

if [ "$run_test" -eq 1 ]; then
  "$KIT/selftest.sh" 2>/dev/null | tail -n 1
fi

for r in ${repos[@]+"${repos[@]}"}; do
  "$KIT/install.sh" "$r"
done
[ ${#repos[@]} -gt 0 ] || echo "Upgrade a project's loop (while its runner is idle): $KIT/install.sh <repo>"
