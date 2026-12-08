# names: old-file — twin of kit/engine/aliases.py; drop at 5.0. Sourced by bash code that cannot import Python.
# Each table is a space-separated list of old=new pairs; kit/web/tests/test_aliases.py checks it matches the Python one.
LOOPSTER_ALIAS_COMMANDS="loop-kit=loopster loop-kit.ps1=loopster.ps1 loop-kit.cmd=loopster.cmd"
LOOPSTER_ALIAS_PATHS="loop-kit=loopster"
# settings: the rule LOOP_<NAME> -> LOOPSTER_<NAME>; this table lists its exceptions (RENAME.md § 4)
LOOPSTER_ALIAS_SETTINGS="LOOP_KIT_HOME=LOOPSTER_HOME"
LOOPSTER_ALIAS_MARKERS="LOOP_ENV_FAULT=LOOPSTER_ENV_FAULT LOOP_STUCK=LOOPSTER_STUCK LOOP_BLOCKED=LOOPSTER_BLOCKED"

# loopster_alias_new <table> <old>: prints the new name for <old>, nothing when it has none
loopster_alias_new() {
  local pair
  for pair in $1; do
    if [ "${pair%%=*}" = "$2" ]; then printf '%s\n' "${pair#*=}"; return 0; fi
  done
  return 1
}

# loopster_setting_new <old>: the new name of an old LOOP_* setting or environment variable (exit 1: not an old name)
loopster_setting_new() {
  loopster_alias_new "$LOOPSTER_ALIAS_SETTINGS" "$1" && return 0
  case "$1" in LOOP_?*) printf 'LOOPSTER_%s\n' "${1#LOOP_}" ;; *) return 1 ;; esac
}

# loopster_setting_old <new>: the old name of a LOOPSTER_* name (exit 1: none)
loopster_setting_old() {
  local pair
  for pair in $LOOPSTER_ALIAS_SETTINGS; do
    if [ "${pair#*=}" = "$1" ]; then printf '%s\n' "${pair%%=*}"; return 0; fi
  done
  case "$1" in LOOPSTER_?*) printf 'LOOP_%s\n' "${1#LOOPSTER_}" ;; *) return 1 ;; esac
}

# loopster_env_compat [log file]: every exported old LOOP_* variable whose new LOOPSTER_* name is not set is
# exported under the new name (the new one wins when both are set; the old one is then ignored without a
# notice). One notice per old name and day (engine/aliases.py), on stderr or appended to the log file.
loopster_env_compat() {
  local old new pairs=() here py
  while IFS= read -r old; do
    new="$(loopster_setting_new "$old")" || continue
    [ -n "${!new+x}" ] && continue
    export "$new=${!old}"
    pairs+=("$old" "$new")
  done < <(compgen -e | grep '^LOOP_')
  [ "${#pairs[@]}" -gt 0 ] || return 0
  here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; py="$here/engine/aliases.py"
  if [ -f "$py" ] && command -v python3 >/dev/null 2>&1; then
    if [ -n "${1:-}" ]; then python3 -B "$py" notice "${pairs[@]}" >>"$1" 2>&1
    else python3 -B "$py" notice "${pairs[@]}" >&2; fi
  fi
  return 0
}

# loopster_old_env NAME=VALUE...: sets LOOPSTER_OLD_ENV to the same assignments under the old names (until 5.0 the
# runner gives workers and hooks every LOOPSTER_* variable under its old name too)
loopster_old_env() {
  local x old
  LOOPSTER_OLD_ENV=()
  for x in "$@"; do
    old="$(loopster_setting_old "${x%%=*}")" || continue
    LOOPSTER_OLD_ENV+=("$old=${x#*=}")
  done
}

# loopster_conf_text <file>: the text of a shell-syntax settings file (models.conf) with every old LOOP_* key
# assignment renamed to its LOOPSTER_* name; when the file assigns the new name too, the old line is dropped
# (new wins). Used as `eval "$(loopster_conf_text <file>)"` where the file used to be sourced.
loopster_conf_text() {
  [ -f "$1" ] || return 0
  awk -v ex="$LOOPSTER_ALIAS_SETTINGS" '
    function keyof(l) { sub(/^[ \t]*(export[ \t]+)?/, "", l); sub(/=.*/, "", l); return l }
    function newof(k,   i, n, p) { n = split(ex, p, " "); for (i = 1; i <= n; i++) if (index(p[i], k "=") == 1) return substr(p[i], length(k) + 2); return "LOOPSTER_" substr(k, 6) }
    FNR == NR { if ($0 ~ /^[ \t]*(export[ \t]+)?LOOPSTER_[A-Za-z0-9_]+=/) seen[keyof($0)] = 1; next }
    $0 ~ /^[ \t]*(export[ \t]+)?LOOP_[A-Za-z0-9_]+=/ {
      k = keyof($0); n = newof(k)
      if (n in seen) { print "# (" k ": its new name " n " is set in this file) " $0; next }
      i = index($0, k "="); print substr($0, 1, i - 1) n substr($0, i + length(k)); next
    }
    { print }' "$1" "$1"
}
