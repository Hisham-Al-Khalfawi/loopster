#!/usr/bin/env bash
# Capture the terminal outputs of the demo with their ANSI colours and render them as HTML pages
# (tools/screenshots/ansi2html.py) for shots.mjs --term <work dir>.
# Usage: tools/screenshots/terms.sh <demo dir> <work dir>
set -euo pipefail
demo=$(cd "$1" && pwd -P); work=$2; here=$(cd "$(dirname "$0")" && pwd -P)
mkdir -p "$work"
run() { # <name> <command…>: run in a pseudo-terminal (colours on) with a clean loop environment
  local name=$1; shift
  (cd "$demo/acme-shop" && env -u LOOP_TURN_BUDGET -u LOOP_TURN_STATE -u LOOP_STEP_ID LOOP_TZ=UTC COLUMNS=110 LINES=45 \
    script -qc "$*" /dev/null) > "$work/$name.ans" 2>&1 || true
  python3 -B "$here/ansi2html.py" --title "Terminal output, rendered (demo data)" --replace "$demo=/home/demo" \
    < "$work/$name.ans" > "$work/$name.html"
}
run dash "python3 -B loop/dashboard.py --once --tz UTC"
run status "python3 -B loop/status.py"
run steps "python3 -B loop/status.py --steps"
run controls "python3 -B loop/controls.py show"
echo "terms: $(ls "$work"/*.html | wc -l) pages in $work"
