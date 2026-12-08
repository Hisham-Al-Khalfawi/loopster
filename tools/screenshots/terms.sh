#!/usr/bin/env bash
# Capture the terminal outputs of the demo with their ANSI colours and render them as HTML pages
# (tools/screenshots/ansi2html.py) for shots.mjs --term <work dir>: one page per image, named like the image.
# Usage: tools/screenshots/terms.sh <demo dir> <work dir>
# The demo should carry its kit copy in <demo>/.kit (make_demo.py --version, or serve); else the source kit runs.
# Each command runs in a pseudo-terminal (colours on), 100 columns, LOOPSTER_TZ=UTC, with a clean environment:
# a fresh HOME and Claude config under the work dir, no settings of the session that runs the script. The
# `loopster <subcommand>` images run in work copies of the demo platforms (git repositories, as a real project is).
set -euo pipefail
demo=$(cd "$1" && pwd -P); mkdir -p "$2"; work=$(cd "$2" && pwd -P); here=$(cd "$(dirname "$0")" && pwd -P)
kit="$demo/.kit"; [ -d "$kit" ] || kit=$(cd "$here/../../kit" && pwd -P)
home="$work/home"; cfg="$work/claude"; mkdir -p "$home" "$cfg"
[ -f "$cfg/.credentials.json" ] || echo '{}' > "$cfg/.credentials.json"   # a stand-in sign-in for `doctor` (no secret)
# Work copies for the states the demo does not hold: a project without knowledge files (the adoption notice) and a
# project with one knowledge entry gone stale (a source file changed since it was stamped).
rm -rf "$work/acme-api" "$work/acme-shop"
cp -r "$demo/acme-api" "$work/acme-api"; rm -rf "$work/acme-api/loopster/knowledge" "$work/acme-api/loopster/archive/"*knowledge-files*
cp -r "$demo/acme-shop" "$work/acme-shop"; printf '\n# cart totals now round per line (demo change)\n' >> "$work/acme-shop/services/cart/cart.py"
git -C "$work/acme-shop" init -q   # `loopster <subcommand>` works in a git repository (the notice needs none)
echo "*" > "$work/acme-shop/.git/info/exclude"   # its files are not "changes Loopster did not make"
run() { # <name> <dir> <theme> <shown command> <command…>: run it in <dir>, render it as <name>.html
  # (COLS=<n> before `run`: a wider terminal for output whose lines are longer than 100 columns)
  local name=$1 dir=$2 theme=$3 shown=$4 cols=${COLS:-100}; shift 4
  (cd "$dir" && env -i PATH="$PATH" HOME="$home" TERM=xterm-256color COLORTERM=truecolor LANG=C.UTF-8 \
    LOOPSTER_HOME="$kit" LOOPSTER_TZ=UTC CLAUDE_CONFIG_DIR="$cfg" COLUMNS=$cols LINES=50 \
    script -qc "stty cols $cols rows 50 2>/dev/null; $*" /dev/null) > "$work/$name.ans" 2>&1 || true
  python3 -B "$here/ansi2html.py" --theme "$theme" --frame "$shown" --cols "$([ "$cols" = 100 ] && echo 0 || echo "$cols")" --title "Terminal output, rendered (demo data)" \
    --replace "$cfg=/home/demo/.claude" --replace "$work=/home/demo" --replace "$demo=/home/demo" \
    --replace "$kit=/home/demo/.claude/loopster" < "$work/$name.ans" > "$work/$name.html"
}
shop="$demo/acme-shop"; lp="bash $kit/bin/loopster"
# The four images of the terminal-dashboard page (kept names)
run term-dashboard "$shop" dark "python3 loopster/dashboard.py --once" "python3 -B loopster/dashboard.py --once --tz UTC"
run term-status "$shop" dark "python3 loopster/status.py" "python3 -B loopster/status.py"
run term-steps "$shop" dark "python3 loopster/status.py --steps" "python3 -B loopster/status.py --steps"
run term-controls "$shop" dark "python3 loopster/controls.py show" "python3 -B loopster/controls.py show"
# The CLI images (release plan, screenshot list: CLI images)
COLS=172 run cli-help "$work/acme-shop" dark "loopster --help" "$lp --help"
run cli-doctor "$work/acme-shop" dark "loopster doctor" "$lp doctor"
run cli-steps "$work/acme-shop" dark "loopster steps" "$lp steps"
run cli-status "$work/acme-shop" dark "loopster status" "$lp status"
run cli-step "$shop" dark "python3 loopster/status.py --step S007" "python3 -B loopster/status.py --step S007"
run cli-dashboard-dark "$shop" dark "python3 loopster/dashboard.py --once --theme dark" "python3 -B loopster/dashboard.py --once --tz UTC --theme dark"
run cli-dashboard-light "$shop" light "python3 loopster/dashboard.py --once --theme light" "python3 -B loopster/dashboard.py --once --tz UTC --theme light"
run cli-controls-show "$shop" dark "python3 loopster/controls.py show" "python3 -B loopster/controls.py show"
run cli-controls-explain "$shop" dark "python3 loopster/controls.py explain LOOPSTER_LIVE_VIEW" "python3 -B loopster/controls.py explain LOOPSTER_LIVE_VIEW"
run cli-knowledge-stale "$work/acme-shop" dark "loopster knowledge stale" "$lp knowledge stale"
run cli-brief-gain "$work/acme-shop" dark "loopster brief gain" "$lp brief gain"
run cli-gate-list "$work/acme-shop" dark "loopster gate list" "$lp gate list --color always"
run cli-adopt-notice "$work/acme-api" dark "loopster adopt plan --notice" "python3 -B loopster/engine/adopt.py plan --notice --repo ."
run cli-adopt-log "$demo/acme-api" dark "grep adopt: loopster/loopster.log" "grep --color=always 'adopt:' loopster/loopster.log"
run cli-problems "$work/acme-shop" dark "loopster problems" "$lp problems"
echo "terms: $(ls "$work"/*.html | wc -l) pages in $work"
