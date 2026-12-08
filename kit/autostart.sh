#!/usr/bin/env bash
# Start this repository's loop at boot and keep it running (kit 3.0): manage this repo's lines in
# the user crontab. A platform opts in; install.sh never enables it.
#
#   loopster/autostart.sh enable    add (or refresh) our two cron lines and write loopster/.state/env:
#                                 @reboot     → loopster/watchdog.sh --boot (after 60 s)
#                                 every 5 min → loopster/watchdog.sh
#   loopster/autostart.sh disable   remove our cron lines (loopster/.state/env stays; it is harmless)
#   loopster/autostart.sh status    print `autostart: enabled|disabled` and our lines
#
# Our lines end with `# loopster <path hash> <repo path>`; a line is ours only when hash AND exact
# path match, so another platform's lines and every other line stay byte for byte. Idempotent. Lines with the
# 4.x tag `# loop-kit <hash> <path>` count as ours too until 5.0 (enable replaces them, disable removes them).  # names: old
# loopster/.state/env holds only PATH (directories of claude, git, tmux, python3, node, flock, timeout,
# then the enabling shell's PATH, then the system dirs; prepended to the PATH of whoever sources it)
# and HOME: cron has a minimal environment. Never a secret.
# Exit: 0 ok, 2 repo path unusable in cron (contains ', % or a newline), 3 no crontab command,
# 1 crontab could not be read or written, 64 usage. LOOPSTER_CRONTAB_BIN overrides the command (tests).
set -uo pipefail

LOOPSTER_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=loopster/lib.sh
. "$LOOPSTER_DIR/lib.sh"

cmd="${1:-}"
case "$cmd" in
  enable | disable | status) ;;
  *) echo "usage: loopster/autostart.sh enable|disable|status" >&2; exit 64 ;;
esac

case "$REPO_ROOT" in
  *"'"* | *%* | *$'\n'*)
    echo "autostart: refusing $REPO_ROOT — a path with ', % or a newline cannot be used in a crontab line (cron turns % into a newline). Move the repository to a plain path." >&2
    exit 2 ;;
esac

CRONTAB="${LOOPSTER_CRONTAB_BIN:-crontab}"
if ! command -v "$CRONTAB" >/dev/null 2>&1; then
  cat >&2 <<'EOF'
autostart: no `crontab` command on this machine, so Loopster cannot be started at boot.
  Install cron and enable its service, e.g.:
    Debian/Ubuntu:  sudo apt install cron && sudo systemctl enable --now cron
    Fedora/RHEL:    sudo dnf install cronie && sudo systemctl enable --now crond
    Arch:           sudo pacman -S cronie && sudo systemctl enable --now cronie
  Then run loopster/autostart.sh enable again. (Without cron, a systemd user timer only runs at boot
  after `loginctl enable-linger $USER`.) Meanwhile loopster/watchdog.sh can be run by hand.
EOF
  exit 3
fi

TAG="# loopster $(path_hash "$REPO_ROOT") $REPO_ROOT"
OLD_TAG="# loop-kit $(path_hash "$REPO_ROOT") $REPO_ROOT"  # names: old
WD="'$LOOPSTER_DIR/watchdog.sh'"
LINE_BOOT="@reboot sleep 60 && $WD --boot >/dev/null 2>&1 $TAG"
LINE_TICK="*/5 * * * * $WD >/dev/null 2>&1 $TAG"

tmp="$(mktemp -d "${TMPDIR:-/tmp}/loop-autostart.XXXXXX")" || exit 1
trap 'rm -rf "$tmp"' EXIT

# Current crontab into $tmp/cur. "No crontab" is an empty one; any other failure stops us (never
# overwrite a crontab we could not read).
if ! "$CRONTAB" -l >"$tmp/cur" 2>"$tmp/err"; then
  if grep -qi 'no crontab' "$tmp/err"; then : >"$tmp/cur"
  else echo "autostart: cannot read the crontab: $(head -n 1 "$tmp/err")" >&2; exit 1; fi
fi

# Every line that is not ours (exact suffix match on the tag; ENVIRON: no escape processing).
others() { TAG="$TAG" OTAG="$OLD_TAG" awk 'BEGIN { t = ENVIRON["TAG"]; m = length(t); o = ENVIRON["OTAG"]; k = length(o) }
  { n = length($0); if ((n >= m && substr($0, n - m + 1) == t) || (n >= k && substr($0, n - k + 1) == o)) next; print }' "$1"; }
ours() { TAG="$TAG" OTAG="$OLD_TAG" awk 'BEGIN { t = ENVIRON["TAG"]; m = length(t); o = ENVIRON["OTAG"]; k = length(o) }
  { n = length($0); if ((n >= m && substr($0, n - m + 1) == t) || (n >= k && substr($0, n - k + 1) == o)) print }' "$1"; }

install_crontab() {
  "$CRONTAB" "$1" 2>"$tmp/err" || { echo "autostart: cannot write the crontab: $(head -n 1 "$tmp/err")" >&2; exit 1; }
}

sq() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"; }

write_env() {
  local dirs="" d t p
  for t in claude git tmux python3 node flock timeout; do
    if p="$(command -v "$t" 2>/dev/null)" && [ "${p#/}" != "$p" ]; then
      d="$(dirname "$p")"
      case ":$dirs:" in *":$d:"*) ;; *) dirs="${dirs:+$dirs:}$d" ;; esac
    else
      case "$t" in claude | git | python3) echo "autostart: warning: \`$t\` not found on PATH — cron will not find it either" >&2 ;; esac
    fi
  done
  # Then every absolute directory on the enabling shell's PATH (project toolchains: go, cargo,
  # ~/.local/bin, …), then the system dirs.
  local rest="$PATH:/usr/local/bin:/usr/bin:/bin"
  while [ -n "$rest" ]; do
    d="${rest%%:*}"; if [ "$d" = "$rest" ]; then rest=""; else rest="${rest#*:}"; fi
    [ "${d#/}" != "$d" ] || continue
    case ":$dirs:" in *":$d:"*) ;; *) dirs="${dirs:+$dirs:}$d" ;; esac
  done
  mkdir -p "$STATE_DIR" || exit 1
  {
    echo "# written by loopster/autostart.sh enable on $(date -u '+%Y-%m-%d %H:%M UTC'); sourced by loopster/watchdog.sh and loopster/runner.sh"
    # Prepended, not replacing: a runner started by hand keeps its own PATH dirs after them.
    echo "export PATH=$(sq "$dirs")\"\${PATH:+:\$PATH}\""
    echo "export HOME=$(sq "$HOME")"
  } >"$STATE_DIR/env.tmp" && mv "$STATE_DIR/env.tmp" "$STATE_DIR/env"
  if [ -n "${ANTHROPIC_API_KEY:-}" ]; then
    echo "autostart: warning: ANTHROPIC_API_KEY is set in this shell, but cron will not have it (it is never copied). Log the account in with \`claude login\` so the credentials file is used." >&2
  fi
}

case "$cmd" in
  enable)
    { others "$tmp/cur"; printf '%s\n' "$LINE_BOOT" "$LINE_TICK"; } >"$tmp/new"
    install_crontab "$tmp/new"
    write_env
    echo "autostart: enabled for $REPO_ROOT (at boot and every 5 minutes: loopster/watchdog.sh; env in loopster/.state/env)"
    ;;
  disable)
    if [ -n "$(ours "$tmp/cur")" ]; then
      others "$tmp/cur" >"$tmp/new"
      install_crontab "$tmp/new"
    fi
    echo "autostart: disabled for $REPO_ROOT"
    ;;
  status)
    mine="$(ours "$tmp/cur")"
    if [ -z "$mine" ]; then echo "autostart: disabled"
    elif [ "$(printf '%s\n' "$mine" | grep -cxF -e "$LINE_BOOT" -e "$LINE_TICK")" -eq 2 ]; then echo "autostart: enabled"
    else echo "autostart: enabled (lines differ from this kit's; run loopster/autostart.sh enable to refresh)"; fi
    [ -n "$mine" ] && printf '%s\n' "$mine"
    ;;
esac
exit 0
