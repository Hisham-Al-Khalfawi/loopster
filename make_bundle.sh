#!/usr/bin/env bash
# Build the self-contained bundles from the committed tree (git HEAD): dist/loopster-<version>.tar.gz and .zip (+ .sha256).
# Both hold the same files (bash, Python and the PowerShell set), so one bundle serves every OS.
# Linux/macOS:  tar xzf loopster-<version>.tar.gz && cd loopster-<version> && ./setup.sh        (remove: ./uninstall.sh)
# Windows:      Expand-Archive loopster-<version>.zip .; cd loopster-<version>; pwsh -NoProfile -File setup.ps1   (remove: uninstall.ps1)
set -euo pipefail
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SRC"
[ -z "$(git status --short)" ] || echo "note: uncommitted changes are NOT in the bundle (it is built from HEAD)" >&2
version="$(git show HEAD:VERSION)"
name="loopster-$version"
mkdir -p dist
git archive --format=tar.gz --prefix="$name/" -o "dist/$name.tar.gz" HEAD
git archive --format=zip --prefix="$name/" -o "dist/$name.zip" HEAD
for b in "$name.tar.gz" "$name.zip"; do
  ( cd dist && { sha256sum "$b" 2>/dev/null || shasum -a 256 "$b"; } >"$b.sha256" )
  echo "dist/$b ($(wc -c <"dist/$b") bytes), sha256 $(cut -d' ' -f1 "dist/$b.sha256")"
done
