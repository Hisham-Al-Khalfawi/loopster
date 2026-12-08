# Screenshots

How the images in `docs/images/` are made (list and sizes: the screenshot list in the release plan). They show only
the demo's fictional platforms (`acme-shop`, `acme-api`).

Needs Python 3, Node.js and Playwright (`npm i playwright` in a scratch directory, then `npx playwright install
chromium`; point `NODE_PATH` at that `node_modules`). `pngquant` and `optipng` are optional.

```bash
demo=$(mktemp -d)/demo; work=$(mktemp -d)
python3 -B tools/demo/make_demo.py --out "$demo"
python3 -B kit/demo/make_demo.py run --loop "$demo/acme-shop/loopster" --interval 3600 &   # stand-in runner holds S014
bash tools/screenshots/terms.sh "$demo" "$work"                                         # terminal pages
NODE_PATH=<node_modules with playwright> node tools/screenshots/shots.mjs \
  --demo "$demo" --out "$work/out" --term "$work" [--brand <dir with lobster.png and wordmark.png>]
kill %1
for f in "$work"/out/*.png; do
  pngquant --quality=70-95 --strip --force --output "docs/images/$(basename "$f")" "$f"
  optipng -quiet -o2 -strip all "docs/images/$(basename "$f")"
done
```

- `shots.mjs` starts `loopster web` on port 8799 with a temporary state directory; it reads the write token from the
  server's output at run time and never writes it anywhere. `--only web-tree,term-status` redoes single images.
- A demo built with `--version 4.10.0` carries its own kit copy in `<demo>/.kit`: pass `--kit "$demo/.kit"` so the
  server runs from it and the header and About show that version. Start the stand-in runner without the `LOOP_*`
  variables of a worker session.
- Feature images part 2 (`--only web-settings,…`): `web-editor` needs `--editor <demo built with --state editor>`
  and `web-hub` needs `--hub <demo built with --state hub>` (both with the same `--version`); the script restarts the
  server on those demos. For `web-docs`, the demo kit copy needs the public pages: copy the `docs/*.md` files that
  `tools/export_manifest.txt` lists, and `docs/images/`, into `<demo>/.kit/docs/`. For `web-live`, the stand-in runner
  rewrites `loopster/.state/current` without its `out=` line: append
  `out=<demo>/acme-shop/loopster/.state/claude-loop-iter.demoS016` after starting it.
- Emoji (🔒, ⚙) need a colour emoji font. Without one installed, write a `fonts.conf` that includes
  `/etc/fonts/fonts.conf` and adds a `<dir>` holding one (for example Twemoji), and run with `FONTCONFIG_FILE=<it>`.
- Terminal images are the commands' real output, run in a pseudo-terminal so the colours stay, rendered by
  `ansi2html.py` (dark theme, `--theme light` for the light dashboard, `--theme campbell` for Windows) in a terminal
  window frame with the command on its prompt line, and captioned "rendered". `terms.sh` writes one page per image
  (`term-*.html`, `cli-*.html`, 100 columns, `cli-help` wider) from a demo built with `--version`, using its kit copy;
  `shots.mjs --term <work dir>` shoots every page there. The `loopster <subcommand>` images run in work copies of the
  demo platforms (a git repository; one with a knowledge entry made stale, one without knowledge files for the
  adoption notice), with a stand-in Claude sign-in file for `doctor` and paths shown as `/home/demo`.
- Every new or changed image must be opened and checked before it is exported (privacy review list).
- Windows images (`docs/images/windows/`) come from the `workflow_dispatch` workflow `.github/workflows/screenshots.yml`
  on `windows-latest`: `gh workflow run screenshots.yml`, then `gh run download <run id> -n windows-screenshots`, and
  compress them as above. It copies `kit/win/*.ps1` into the demo platforms, runs the stand-in runner in the same step as
  the captures (Windows ends a step's background processes), and renders `start.ps1 -Status`, `-Table` and
  `dashboard.py --once` with `ansi2html.py --theme campbell`.
